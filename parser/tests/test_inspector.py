"""Unit tests for section checking, exporting, and inspection."""

from __future__ import annotations

import struct
from pathlib import Path

import emtrace
import pytest
from emtrace.cli import read_cmds
from emtrace.section.export import export_section, load_export
from emtrace.section.inspector import (
    _detect_input_type,
    _parse_archive,
    _parse_member_elf,
    check_section,
    inspect_path,
    summarize_records,
)
from emtrace.section.records import MGIC_FLAG_PACKET_HEADER, PTR_ENCODING_MGIC_DELTA

from .builders import build_mgic_record, build_phdr_record, build_trce_record, leaf

# ─────────────────────────────────────────────────────────────────────────────
# _check
# ─────────────────────────────────────────────────────────────────────────────


def run_check(
    data: bytes,
    *,
    meta_data: bytes | None = None,
    error_on_minor: bool = False,
) -> tuple[list[str], list[str]]:
    report = check_section(data, meta_data=meta_data, error_on_minor=error_on_minor)
    return (
        [issue.describe() for issue in report.warnings],
        [issue.describe() for issue in report.errors],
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


def test_check_valid_section():
    warnings, errors = run_check(aligned_section())
    assert errors == []
    assert warnings == []


def test_check_valid_section_with_alignment():
    warnings, errors = run_check(aligned_section(alignment_power=3))
    assert errors == []
    assert warnings == []


def test_check_no_mgic():
    _, errors = run_check(build_trce_record())
    assert any("No MGIC record found." in e for e in errors)


def test_check_duplicate_mgic():
    data = build_mgic_record() + build_mgic_record()
    _, errors = run_check(data)
    assert any("exactly one" in e for e in errors)


def test_check_trce_major_version_mismatch():
    data = build_mgic_record() + build_trce_record(trace_version=(255, 0))
    _, errors = run_check(data)
    assert any("unsupported record version 255.0" in e for e in errors)


def test_check_mgic_major_version_mismatch():
    data = build_mgic_record(magic_version=(255, 0))
    _, errors = run_check(data)
    assert any("unsupported record version 255.0" in e for e in errors)


def test_check_minor_version_ignored_by_default():
    data = build_mgic_record() + build_trce_record(trace_version=(1, 9))
    _, errors = run_check(data)
    assert errors == []


def test_check_unknown_record_type_errors():
    unknown = bytearray(build_trce_record())
    unknown[10:14] = b"BLUB"
    data = build_mgic_record() + bytes(unknown)
    _, errors = run_check(data)
    assert any("unknown record type b'BLUB'" in issue for issue in errors)


def test_check_misaligned_record():
    # Force an unaligned record: MGIC declares alignment power 3, but the TRCE
    # record follows immediately (at a non-8-aligned offset).
    data = build_mgic_record(alignment_power=3) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "declares alignment power 3" in e
        and "only conform to an alignment power of 0" in e
        for e in errors
    )


def test_check_alignment_power_within_common_alignment():
    """A declared power equal to the records' common alignment is accepted."""
    # MGIC (75 bytes) + padding + TRCE at offset 80 → common power 4.
    mgic = build_mgic_record(alignment_power=4)
    data = mgic + b"\x00" * (80 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert not any("alignment power" in e for e in errors)


def test_check_alignment_power_above_common_alignment():
    """A declared power above the records' common alignment is an error."""
    # MGIC (75 bytes) + padding + TRCE at offset 80 → common power 4,
    # but the MGIC declares power 5 (32-byte alignment).
    mgic = build_mgic_record(alignment_power=5)
    data = mgic + b"\x00" * (80 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "declares alignment power 5" in e
        and "only conform to an alignment power of 4" in e
        for e in errors
    )
    # The offending records are listed in the error.
    assert any("Records not 2^5-aligned" in e for e in errors)


def test_check_alignment_unconstrained_single_record():
    """A single record at offset 0 conforms to any declared alignment power."""
    data = build_mgic_record(alignment_power=8)
    _, errors = run_check(data)
    assert not any("alignment power" in e for e in errors)


def test_check_address_representable():
    """A 1-byte emt_ptr_t with alignment power 0 can address 256 bytes; a
    record at offset 256 is not representable."""
    mgic = build_mgic_record(ptr_size=1, alignment_power=0)
    data = mgic + b"\x00" * (256 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "cannot be represented in a 1-byte emt_ptr_t with alignment power 0" in e
        for e in errors
    )


def test_check_address_representable_ok():
    """Records within the emt_ptr_t address space are accepted."""
    mgic = build_mgic_record(ptr_size=1, alignment_power=0)
    trce = build_trce_record()
    # Last record ends well below the 256-byte modulus.
    data = mgic + trce
    _, errors = run_check(data)
    assert not any("cannot be represented" in e for e in errors)


def test_check_address_uniqueness_includes_mgic():
    """The check is not triggered by a normal, representable section."""
    data = build_mgic_record(ptr_size=2, alignment_power=0) + build_trce_record()
    _, errors = run_check(data)
    assert not any("emt_ptr_t" in e for e in errors)


def test_check_framing_overlap():
    # Make the payload offset point into the record_size piece.
    data = bytearray(build_mgic_record() + build_trce_record(fmt_string="x"))
    trce_start = len(build_mgic_record())
    # framing bytes of the TRCE record: [3]=10 type, [4]=size, [5]=payload,
    # [6]=endianness. Point payload at the record_size piece (offset 14).
    data[trce_start + 5] = 14
    _, errors = run_check(bytes(data))
    assert any("overlap" in e or "inside the 14-byte framing" in e for e in errors)


def test_check_mgic_bad_encoding():
    data = bytearray(build_mgic_record(encoding_id=5))
    _, errors = run_check(bytes(data))
    assert any("unknown encoding_id=5" in e for e in errors)


def test_check_mgic_v2_bad_pointer_encoding():
    data = build_mgic_record(ptr_encoding_id=0, magic_version=(2, 0))
    _, errors = run_check(data)
    assert any("unknown ptr_encoding_id=0" in e for e in errors)


def test_check_delta_pointers_have_no_pointer_width_bound():
    mgic = build_mgic_record(
        ptr_size=1,
        alignment_power=0,
        ptr_encoding_id=2,
        magic_version=(2, 0),
    )
    data = mgic + b"\x00" * (300 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert not any("cannot be represented" in e for e in errors)


def test_check_trce_invalid_flag():
    data = build_mgic_record() + build_trce_record(
        fmt_string="{0}", args=[("int", 4, 7, [])]
    )
    _, errors = run_check(data)
    assert any("invalid flag=7" in e for e in errors)


def test_check_trce_bad_formatter():
    data = build_mgic_record() + build_trce_record(formatter_id=9)
    _, errors = run_check(data)
    assert any("unknown formatter_id=9" in e for e in errors)


def test_check_v3_without_packet_header():
    mgic = build_mgic_record(
        alignment_power=0,
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    data = mgic + build_trce_record()
    _, errors = run_check(data)
    assert errors == []
    _, errors_empty_meta = run_check(data, meta_data=b"")
    assert errors_empty_meta == []


def test_check_v3_with_valid_packet_header_ignores_meta_alignment_and_ptr_bound():
    mgic = build_mgic_record(
        ptr_size=1,
        alignment_power=8,
        ptr_encoding_id=1,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    # .emtmeta record starts at an unaligned offset well past the 1-byte ptr bound:
    # must pass because .emtmeta is never pointer-addressed.
    meta = b"\x00" * 513 + build_phdr_record(args=[leaf("uint32_t", 4)])
    _, errors = run_check(mgic, meta_data=meta)
    assert errors == []


def test_check_v3_packet_header_consistency_errors():
    mgic_with_hdr = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    mgic_no_hdr = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    phdr = build_phdr_record(args=[leaf("uint32_t", 4)])

    _, errors = run_check(mgic_with_hdr, meta_data=None)
    assert any("no metadata section" in e for e in errors)

    _, errors = run_check(mgic_with_hdr, meta_data=b"")
    assert any("no PHDR record was found" in e for e in errors)

    _, errors = run_check(mgic_with_hdr, meta_data=phdr + phdr)
    assert any("Found 2 PHDR records" in e for e in errors)

    _, errors = run_check(mgic_no_hdr, meta_data=phdr)
    assert any("does not declare a packet header" in e for e in errors)


def test_check_rejects_records_in_wrong_section():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    phdr = build_phdr_record(args=[leaf("uint32_t", 4)])
    trce = build_trce_record()

    _, errors = run_check(mgic + phdr)
    assert any("belongs in the metadata section" in e for e in errors)

    _, errors = run_check(mgic, meta_data=trce)
    assert any("belongs in the trace section" in e for e in errors)


def test_check_phdr_bad_formatter_and_error_on_minor():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    bad_fmt = build_phdr_record(formatter_id=99)
    _, errors = run_check(mgic, meta_data=bad_fmt)
    assert any(".emtmeta" in e and "unknown formatter_id=99" in e for e in errors)

    newer_minor = build_phdr_record(phdr_version=(1, 2))
    _, default_errors = run_check(mgic, meta_data=newer_minor)
    _, strict_errors = run_check(mgic, meta_data=newer_minor, error_on_minor=True)
    assert default_errors == []
    assert any(".emtmeta" in e and "version 1.2 is newer" in e for e in strict_errors)


def test_export_and_load_with_packet_header():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce = build_trce_record(fmt_string="msg {0}", args=[leaf("int", 4)])
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])

    report = export_section(mgic + trce, meta_data=phdr)
    assert report.ok, report.errors
    assert report.output is not None
    assert report.output["packet_header"] is not None

    loaded = load_export(report.output)
    assert loaded.ok, loaded.errors
    assert loaded.mgic is not None and loaded.mgic.has_packet_header
    assert loaded.packet_header is not None
    assert loaded.packet_header.fmt_string == "[{0}] "
    assert len(loaded.records) == 1

    # Missing meta_data when MGIC requires a header fails export.
    missing = export_section(mgic + trce)
    assert not missing.ok
    assert any("no metadata section" in e.message for e in missing.errors)

    # Inconsistent JSON export is rejected by load_export.
    bad_doc = dict(report.output)
    bad_doc["packet_header"] = None
    bad_loaded = load_export(bad_doc)
    assert not bad_loaded.ok
    assert any("'packet_header' is missing" in e.message for e in bad_loaded.errors)


# ─────────────────────────────────────────────────────────────────────────────
# summarize_records
# ─────────────────────────────────────────────────────────────────────────────


def test_summarize_valid_section():
    summary = summarize_records(aligned_section())
    assert summary.record_counts == {"MGIC": 1, "TRCE": 1}
    assert summary.versions["MGIC"]["1.0"] == 1
    assert summary.versions["TRCE"]["3.0"] == 1
    assert summary.mgic is not None
    assert summary.num_trace_points == 1
    assert summary.size_t_sizes == {8}
    assert summary.byteorders == {"little"}


def test_summarize_common_alignment():
    # Records at offsets 0 and 256 → common alignment power 8.
    mgic = build_mgic_record()
    trce = build_trce_record()
    pad = b"\x00" * (256 - len(mgic))
    summary = summarize_records(mgic + pad + trce)
    assert summary.common_alignment_power == 8


def test_summarize_common_alignment_single_record_at_zero():
    summary = summarize_records(build_trce_record())
    assert summary.common_alignment_power is None


def test_error_on_minor_rejects_newer_minor_only_when_requested():
    data = build_mgic_record() + build_trce_record(trace_version=(3, 1))
    _, default_errors = run_check(data)
    _, strict_errors = run_check(data, error_on_minor=True)
    assert default_errors == []
    assert any("version 3.1 is newer" in issue for issue in strict_errors)


def test_check_reports_junk_emt_between_valid_records():
    data = build_mgic_record() + b"EMT" + bytes(11) + build_trce_record()
    _, errors = run_check(data)
    assert any("size_t width is 0" in issue for issue in errors)


def test_check_accepts_v3_padding():
    data = build_mgic_record() + build_trce_record(args=[leaf("int", 4, padding=5)])
    _, errors = run_check(data)
    assert errors == []


def test_check_debug_trace_receives_annotated_record_dumps():
    lines: list[str] = []
    report = check_section(aligned_section(), debug_trace=lines.append)
    assert report.ok
    assert any("format string" in line for line in lines)
    assert any("MGIC record" in line for line in lines)


def test_summarize_records_counts_record_errors():
    section = build_mgic_record() + build_trce_record(args=[("int", 4, 17, [])])
    summary = summarize_records(section)
    assert summary.num_errors == 1


def test_export_has_version_and_round_trips_records():
    section = build_mgic_record() + build_trce_record(
        fmt_string="export {0}", args=[("int", 4, 0, [])]
    )
    report = export_section(
        section, section_address=0x40_0000, position_independent=False
    )
    assert report.ok
    assert report.output is not None
    assert report.output["emtrace_version"] == emtrace.__version__
    loaded = load_export(report.output)
    assert loaded.ok
    assert loaded.mgic is not None
    assert loaded.section_address == 0x40_0000
    assert loaded.position_independent is False
    assert len(loaded.records) == 1
    assert next(iter(loaded.records.values())).fmt_string == "export {0}"


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({}, "no 'emtrace_version'"),
        ({"emtrace_version": "other"}, "exported by emtrace other"),
        ({"emtrace_version": emtrace.__version__}, "Malformed JSON export"),
    ],
)
def test_load_export_rejects_missing_different_or_malformed_documents(
    document: dict[str, object], expected: str
):
    report = load_export(document)
    assert not report.ok
    assert expected in report.errors[0].message


# ─────────────────────────────────────────────────────────────────────────────
# Archive / ELF parsing for `inspect`
# ─────────────────────────────────────────────────────────────────────────────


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

    # The long-name table member's raw name is exactly "//" (no trailing slash).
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
        + b"\n"  # odd-size padding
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
    # Records at offsets {0, 256} → common record alignment power 8,
    # section alignment 256 (power 8) → effective power 8.
    section_a = mgic_rec + b"\x00" * ((256 - len(mgic_rec) % 256) % 256) + trce_rec
    # Records at offsets {0, 80} → common record alignment power 4,
    # section alignment 8 (power 3) → effective power 3 (section binds).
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
    # The record-level alignment of loose.o (power 4) and its section
    # alignment (power 3) cap the overall achievable alignment.
    assert "highest possible alignment power: 3 (constrained by: loose.o)" in out


def test_inspect_archive_record_constrained(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """A member's *records* can cap the alignment despite a well-aligned section."""
    mgic_rec = build_mgic_record()
    trce_rec = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    # Records at offsets {0, 84}: gcd 84 = 4·21 → common record alignment
    # power 2, while the section itself is 256-aligned (power 8) → effective 2.
    section_wide = mgic_rec + b"\x00" * (84 - len(mgic_rec)) + trce_rec
    # Records at offsets {0, 80} → power 4, section alignment 8 → effective 3.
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
    # Despite the 256-aligned section, wide_records.o's records only conform
    # to power 2 — and that is what caps the archive.
    assert "highest possible alignment power: 2 (constrained by: wide_records.o)" in out


def test_inspect_archive_unconstrained_member(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    """A member with a single record at offset 0 does not constrain alignment."""
    mgic_rec = build_mgic_record()
    trce_rec = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    # Single record at offset 0 → unconstrained → effective = section power 8.
    section_magic_only = mgic_rec
    # Records at offsets {0, 80} → power 4, section alignment 8 → effective 3.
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
    # The unconstrained member's record alignment is reported as "-".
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

    # An object containing only .emtmeta (no .emtrace) also inspects cleanly.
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
