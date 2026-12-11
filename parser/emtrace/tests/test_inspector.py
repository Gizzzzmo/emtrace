"""Unit tests for file, executable, and archive inspection, checking, and exporting."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest
from emtrace.cli import read_cmds
from emtrace.inspector import (
    _detect_input_type,
    _parse_archive,
    _parse_member_elf,
    check_path,
    export_path,
    inspect_path,
)
from emtrace_core._testing import (
    build_mgic_record,
    build_phdr_record,
    build_trce_record,
    leaf,
)
from emtrace_core.section.records import (
    MGIC_FLAG_PACKET_HEADER,
    PTR_ENCODING_MGIC_DELTA,
)


def aligned_section(alignment_power: int = 0) -> bytes:
    """A valid section: MGIC followed by a TRCE record at an aligned offset."""
    mgic = build_mgic_record(alignment_power=alignment_power)
    trce = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    if alignment_power == 0:
        return mgic + trce
    step = 2**alignment_power
    pad_len = (-len(mgic)) % step
    return mgic + b"\x00" * pad_len + trce


def build_minimal_elf_o_sections(
    sections: list[tuple[str, bytes, int]],
) -> bytes:
    """Build a minimal 64-bit little-endian ET_REL ELF with the given sections."""
    shstrtab = bytearray(b"\x00")
    name_offsets: list[int] = []
    for name, _, _ in sections:
        name_offsets.append(len(shstrtab))
        shstrtab.extend(name.encode("ascii") + b"\x00")
    name_shstrtab = len(shstrtab)
    shstrtab.extend(b".shstrtab\x00")

    ehdr_size = 64
    shentsize = 64
    body = bytearray()
    sec_offsets: list[int] = []
    for _, content, _ in sections:
        pad = (-len(body)) % 8
        body.extend(b"\x00" * pad)
        sec_offsets.append(ehdr_size + len(body))
        body.extend(content)
    body.extend(b"\x00" * ((-len(body)) % 8))
    shstrtab_off = ehdr_size + len(body)
    body.extend(shstrtab)
    body.extend(b"\x00" * ((-len(body)) % 8))
    shoff = ehdr_size + len(body)
    shnum = 1 + len(sections) + 1  # null + user sections + .shstrtab

    ehdr = struct.pack(
        "<16sHHIQQQIHHHHHH",
        b"\x7fELF\x02\x01\x01\x00" + b"\x00" * 8,
        1,  # e_type = ET_REL
        0x3E,  # e_machine = EM_X86_64
        1,  # e_version
        0,  # e_entry
        0,  # e_phoff
        shoff,  # e_shoff
        0,  # e_flags
        ehdr_size,  # e_ehsize
        0,  # e_phentsize
        0,  # e_phnum
        shentsize,  # e_shentsize
        shnum,  # e_shnum
        shnum - 1,  # e_shstrndx
    )

    def shdr(
        name: int, stype: int, flags: int, off: int, size: int, align: int
    ) -> bytes:
        return struct.pack(
            "<IIQQQQIIQQ", name, stype, flags, 0, off, size, 0, 0, align, 0
        )

    shdrs = bytearray(shdr(0, 0, 0, 0, 0, 0))
    for name_off, (_, content, align), off in zip(
        name_offsets, sections, sec_offsets, strict=True
    ):
        shdrs.extend(shdr(name_off, 1, 0x2, off, len(content), align))
    shdrs.extend(shdr(name_shstrtab, 3, 0, shstrtab_off, len(shstrtab), 1))
    return ehdr + bytes(body) + bytes(shdrs)


def build_minimal_elf_o(emtrace_content: bytes, sh_addralign: int) -> bytes:
    """Build a minimal 64-bit little-endian ET_REL ELF with one .emtrace section."""
    return build_minimal_elf_o_sections([(".emtrace", emtrace_content, sh_addralign)])


def ar_member(name: str, content: bytes) -> bytes:
    """Wrap *content* in a GNU-style ar member header."""
    header = bytearray(60)
    header[0:16] = (name + "/").ljust(16).encode("ascii")
    header[48:58] = str(len(content)).ljust(10).encode("ascii")
    header[58:60] = b"`\n"
    pad = b"\n" if len(content) % 2 else b""
    return bytes(header) + content + pad


def build_archive(members: list[tuple[str, bytes]]) -> bytes:
    return b"!<arch>\n" + b"".join(
        ar_member(name, content) for name, content in members
    )


def test_check_path_and_export_path_on_raw_files(tmp_path: Path):
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce = build_trce_record("hi {0}\n", args=[leaf("int", 4)])
    phdr = build_phdr_record("[{0}] ", args=[leaf("uint32_t", 4)])

    sec_path = tmp_path / "emtrace.bin"
    meta_path = tmp_path / "emtmeta.bin"
    _ = sec_path.write_bytes(mgic + trce)
    _ = meta_path.write_bytes(phdr)

    check = check_path(sec_path, "binary", meta_file=meta_path)
    assert check.ok, check.errors
    assert check.data == mgic + trce
    assert check.meta_data == phdr

    exported = export_path(sec_path, "binary", meta_file=meta_path)
    assert exported.ok, exported.errors
    assert exported.trace_points == 1
    assert exported.output is not None
    assert exported.output["packet_header"]["fmt_string"] == "[{0}] "


def test_detect_input_type(tmp_path: Path):
    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(build_archive([("a.o", b"\x7fELFgarbage")]))
    elf = tmp_path / "b.o"
    _ = elf.write_bytes(build_minimal_elf_o(b"", 8))
    raw = tmp_path / "c.bin"
    _ = raw.write_bytes(b"\x00" * 32)
    assert _detect_input_type(archive) == "archive"
    assert _detect_input_type(elf) == "elf"
    assert _detect_input_type(raw) == "raw"


def test_parse_archive_gnu(tmp_path: Path):
    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(
        build_archive([("one.o", b"\x01\x02"), ("two.o", b"\x03\x04\x05")])
    )
    members = _parse_archive(archive)
    assert [name for name, _ in members] == ["one.o", "two.o"]
    assert members[0][1] == b"\x01\x02"
    assert members[1][1] == b"\x03\x04\x05"


def test_parse_archive_long_names(tmp_path: Path):
    long_name = "a-very-long-object-file-name.o"
    assert len(long_name) > 15
    names_blob = (long_name + "/\n").encode("ascii")

    names_header = bytearray(60)
    names_header[0:16] = b"//".ljust(16)
    names_header[48:58] = str(len(names_blob)).ljust(10).encode("ascii")
    names_header[58:60] = b"`\n"

    ref_header = bytearray(60)
    ref_header[0:16] = b"/0".ljust(16)
    ref_header[48:58] = str(len(b"data")).ljust(10).encode("ascii")
    ref_header[58:60] = b"`\n"

    data = (
        b"!<arch>\n"
        + bytes(names_header)
        + names_blob
        + (b"\n" if len(names_blob) % 2 else b"")
        + bytes(ref_header)
        + b"data"
        + b"\n"
    )
    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(data)
    members = _parse_archive(archive)
    assert members == [(long_name, b"data")]


def test_parse_archive_symbol_table_skipped(tmp_path: Path):
    data = (
        b"!<arch>\n"
        + ar_member("/", b"\x00\x00\x00\x00symdata")
        + ar_member("real.o", b"\x01")
    )
    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(data)
    members = _parse_archive(archive)
    assert members == [("real.o", b"\x01")]


lief = pytest.importorskip("lief", reason="member ELF parsing needs lief")


def test_parse_member_elf_minimal():
    elf = build_minimal_elf_o(b"section-bytes", sh_addralign=256)
    binary = _parse_member_elf(elf)
    assert binary is not None
    sections = {s.name: s for s in binary.sections}
    assert ".emtrace" in sections
    section = sections[".emtrace"]
    assert bytes(section.content) == b"section-bytes"
    assert int(section.alignment) == 256


def test_parse_member_elf_non_elf():
    assert _parse_member_elf(b"garbage") is None


def test_inspect_archive_summary(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """Full inspect flow over an archive with differently aligned members."""
    mgic_rec = build_mgic_record()
    trce_rec = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    section_a = mgic_rec + b"\x00" * ((256 - len(mgic_rec) % 256) % 256) + trce_rec
    section_b = mgic_rec + b"\x00" * (80 - len(mgic_rec)) + trce_rec

    archive = tmp_path / "libmix.a"
    _ = archive.write_bytes(
        build_archive(
            [
                ("aligned.o", build_minimal_elf_o(section_a, sh_addralign=256)),
                ("loose.o", build_minimal_elf_o(section_b, sh_addralign=8)),
            ]
        )
    )

    assert (
        read_cmds.cmd_inspect(
            type(
                "Args",
                (),
                {
                    "input": str(archive),
                    "section_name": ".emtrace",
                    "debug_script": False,
                },
            )()
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "type:             archive" in out
    assert "aligned.o" in out
    assert "loose.o" in out
    assert "highest possible alignment power: 3 (constrained by: loose.o)" in out


def test_inspect_archive_record_constrained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """A member's *records* can cap the alignment despite a well-aligned section."""
    mgic_rec = build_mgic_record()
    trce_rec = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    section_wide = mgic_rec + b"\x00" * (84 - len(mgic_rec)) + trce_rec
    section_loose = mgic_rec + b"\x00" * (80 - len(mgic_rec)) + trce_rec

    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(
        build_archive(
            [
                ("wide_records.o", build_minimal_elf_o(section_wide, sh_addralign=256)),
                ("loose.o", build_minimal_elf_o(section_loose, sh_addralign=8)),
            ]
        )
    )

    assert (
        read_cmds.cmd_inspect(
            type(
                "Args",
                (),
                {
                    "input": str(archive),
                    "section_name": ".emtrace",
                    "debug_script": False,
                },
            )()
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "highest possible alignment power: 2 (constrained by: wide_records.o)" in out


def test_inspect_archive_unconstrained_member(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """A member with a single record at offset 0 does not constrain alignment."""
    mgic_rec = build_mgic_record()
    trce_rec = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    section_magic_only = mgic_rec
    section_loose = mgic_rec + b"\x00" * (80 - len(mgic_rec)) + trce_rec

    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(
        build_archive(
            [
                (
                    "magic_only.o",
                    build_minimal_elf_o(section_magic_only, sh_addralign=256),
                ),
                ("loose.o", build_minimal_elf_o(section_loose, sh_addralign=8)),
            ]
        )
    )

    assert (
        read_cmds.cmd_inspect(
            type(
                "Args",
                (),
                {
                    "input": str(archive),
                    "section_name": ".emtrace",
                    "debug_script": False,
                },
            )()
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "highest possible alignment power: 3 (constrained by: loose.o)" in out
    lines = [
        line for line in out.splitlines() if line.strip().startswith("magic_only.o")
    ]
    assert len(lines) == 1
    assert " - " in lines[0]


def test_inspect_binary_with_emtmeta_and_meta_only_object(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    mgic = build_mgic_record(
        alignment_power=3,
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce = build_trce_record(fmt_string="hi")
    emtrace_sec = mgic + b"\x00" * ((-len(mgic)) % 8) + trce
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])

    both_obj = tmp_path / "both.o"
    _ = both_obj.write_bytes(
        build_minimal_elf_o_sections(
            [(".emtrace", emtrace_sec, 8), (".emtmeta", phdr, 1)]
        )
    )
    assert (
        read_cmds.cmd_inspect(
            type(
                "Args",
                (),
                {
                    "input": str(both_obj),
                    "section_name": ".emtrace",
                    "meta_section_name": ".emtmeta",
                    "debug_script": False,
                },
            )()
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "flags 0x1 (packet header)" in out
    assert "meta section:     .emtmeta" in out
    assert "PHDR×1" in out
    assert "packet header:" in out

    meta_only_obj = tmp_path / "meta_only.o"
    _ = meta_only_obj.write_bytes(build_minimal_elf_o_sections([(".emtmeta", phdr, 1)]))
    report = inspect_path(meta_only_obj, ".emtrace")
    assert report.ok
    assert report.binary is not None
    assert report.binary.summary is None
    assert report.binary.meta_summary is not None
    assert report.binary.meta_summary.record_counts == {"PHDR": 1}


def test_inspect_archive_emtmeta_does_not_constrain_alignment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    mgic = build_mgic_record(
        alignment_power=8,
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce = build_trce_record(fmt_string="hi")
    emtrace_sec = mgic + b"\x00" * ((-len(mgic)) % 256) + trce
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])

    archive = tmp_path / "libmeta.a"
    _ = archive.write_bytes(
        build_archive(
            [
                (
                    "with_meta.o",
                    build_minimal_elf_o_sections(
                        [(".emtrace", emtrace_sec, 256), (".emtmeta", phdr, 1)]
                    ),
                ),
            ]
        )
    )
    assert (
        read_cmds.cmd_inspect(
            type(
                "Args",
                (),
                {
                    "input": str(archive),
                    "section_name": ".emtrace",
                    "meta_section_name": ".emtmeta",
                    "debug_script": False,
                },
            )()
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "highest possible alignment power: 8" in out
    assert "metadata (.emtmeta): 1 member(s)" in out
    assert "PHDR×1" in out
