"""Unit tests for emtrace.cli (rendering, exit codes, lief-missing errors).

Tests that do not need lief run in every environment; tests that build or
parse real executables skip themselves when lief is unavailable.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from emtrace import __version__, provenance
from emtrace.cli import edit_cmds, read_cmds, run_cmd, version_cmd
from emtrace.cli.main import build_parser

from .test_inspector import aligned_section, build_archive, build_minimal_elf_o


def _check_args(
    input: str, file_format: str = "binary", debug_script: bool = False
) -> SimpleNamespace:
    return SimpleNamespace(
        input=input,
        format=file_format,
        section_name=".emtrace",
        error_on_minor=False,
        debug_script=debug_script,
    )


def test_check_raw_bytes_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    section = tmp_path / "section.bin"
    _ = section.write_bytes(aligned_section())
    assert read_cmds.cmd_check(_check_args(str(section))) == 0
    assert "check passed." in capsys.readouterr().err


def test_check_raw_bytes_fails(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    section = tmp_path / "section.bin"
    _ = section.write_bytes(b"garbage" * 64)
    assert read_cmds.cmd_check(_check_args(str(section))) == 1
    assert "error" in capsys.readouterr().err


def test_check_debug_script_prints_trace_and_error_hexdump(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from emtrace_core._testing import build_mgic_record, build_trce_record

    section = bytearray(
        build_mgic_record() + build_trce_record(args=[("int", 4, 17, [])])
    )
    path = tmp_path / "bad-section.bin"
    _ = path.write_bytes(section)
    assert read_cmds.cmd_check(_check_args(str(path), debug_script=True)) == 1
    stderr = capsys.readouterr().err
    assert "[trace] TRCE record" in stderr
    assert "[trace]   " in stderr
    assert "^^" in stderr


def test_export_stdout(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    section = tmp_path / "section.bin"
    _ = section.write_bytes(aligned_section())
    args = SimpleNamespace(
        input=str(section),
        format="binary",
        section_name=".emtrace",
        output="-",
        debug_script=False,
    )
    assert read_cmds.cmd_export(args) == 0
    out = capsys.readouterr().out
    assert json.loads(out)["trace_points"]


def test_inspect_raw_bytes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    section = tmp_path / "section.bin"
    _ = section.write_bytes(aligned_section())
    args = SimpleNamespace(
        input=str(section), section_name=".emtrace", debug_script=False
    )
    assert read_cmds.cmd_inspect(args) == 0
    out = capsys.readouterr().out
    assert "type:             raw" in out
    assert "note:             input is neither an archive" in out


def test_run_check_available() -> None:
    assert run_cmd.cmd_run(SimpleNamespace(check_available=True)) == 0


def test_run_parser_accepts_pointer_address_options() -> None:
    args = build_parser().parse_args(
        [
            "run",
            "prog",
            "--load-offset",
            "0x1000",
            "--section-address",
            "4194304",
        ]
    )
    assert args.load_offset == 0x1000
    assert args.section_address == 4_194_304


def test_cli_parsers_accept_meta_and_packet_header_options() -> None:
    parser = build_parser()
    run_args = parser.parse_args(
        [
            "run",
            "prog",
            "--meta-section-name",
            ".mymeta",
            "--meta-file",
            "meta.bin",
            "--packet-header",
            "always",
        ]
    )
    assert run_args.meta_section_name == ".mymeta"
    assert run_args.meta_file == "meta.bin"
    assert run_args.packet_header == "always"

    default_run = parser.parse_args(["run", "prog"])
    assert default_run.meta_section_name == ".emtmeta"
    assert default_run.meta_file is None
    assert default_run.packet_header == "line"

    for cmd in ("check", "export"):
        parsed = parser.parse_args(
            [cmd, "prog", "--meta-section-name", ".m", "--meta-file", "m.bin"]
        )
        assert parsed.meta_section_name == ".m"
        assert parsed.meta_file == "m.bin"

    for cmd in ("inspect", "strip", "nonload"):
        parsed = parser.parse_args([cmd, "prog", "--meta-section-name", ".m"])
        assert parsed.meta_section_name == ".m"


def test_check_and_export_with_meta_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from emtrace_core._testing import (
        build_mgic_record,
        build_phdr_record,
        build_trce_record,
        leaf,
    )
    from emtrace_core.section.records import MGIC_FLAG_PACKET_HEADER

    mgic = build_mgic_record(
        ptr_encoding_id=2, flags=MGIC_FLAG_PACKET_HEADER, magic_version=(3, 0)
    )
    trce = build_trce_record("hi\n", formatter_id=1)
    phdr = build_phdr_record("[{0}] ", args=[leaf("uint32_t", 4)])

    sec_path = tmp_path / "emtrace.bin"
    meta_path = tmp_path / "emtmeta.bin"
    _ = sec_path.write_bytes(mgic + trce)
    _ = meta_path.write_bytes(phdr)

    check_args = SimpleNamespace(
        input=str(sec_path),
        format="binary",
        section_name=".emtrace",
        meta_section_name=".emtmeta",
        meta_file=str(meta_path),
        error_on_minor=False,
        debug_script=False,
    )
    assert read_cmds.cmd_check(check_args) == 0
    assert "check passed." in capsys.readouterr().err

    export_args = SimpleNamespace(
        input=str(sec_path),
        format="binary",
        section_name=".emtrace",
        meta_section_name=".emtmeta",
        meta_file=str(meta_path),
        output="-",
        debug_script=False,
    )
    assert read_cmds.cmd_export(export_args) == 0
    exported = json.loads(capsys.readouterr().out)
    assert exported["packet_header"]["fmt_string"] == "[{0}] "

    # An invalid PHDR in meta_file prints its hexdump against meta_file, not sec_path.
    bad_meta = tmp_path / "bad_meta.bin"
    _ = bad_meta.write_bytes(build_phdr_record(formatter_id=99))
    bad_check_args = SimpleNamespace(**{**vars(check_args), "meta_file": str(bad_meta)})
    assert read_cmds.cmd_check(bad_check_args) == 1
    stderr = capsys.readouterr().err
    assert ".emtmeta" in stderr
    assert "unknown formatter_id=99" in stderr
    assert "^^" in stderr


def test_check_exe_format_requires_lief(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("emtrace.loading.HAS_LIEF", False)
    section = tmp_path / "section.bin"
    _ = section.write_bytes(aligned_section())
    assert read_cmds.cmd_check(_check_args(str(section), "exe")) == 1
    assert "'lief' package" in capsys.readouterr().err


def test_inspect_binary_requires_lief(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("emtrace.inspector.HAS_LIEF", False)
    obj = tmp_path / "test.o"
    _ = obj.write_bytes(build_minimal_elf_o(aligned_section(), sh_addralign=8))
    args = SimpleNamespace(input=str(obj), section_name=".emtrace", debug_script=False)
    assert read_cmds.cmd_inspect(args) == 1
    assert "'lief' package" in capsys.readouterr().err


def test_strip_requires_lief(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("emtrace.exe.exemod.HAS_LIEF", False)
    blob = tmp_path / "blob.bin"
    _ = blob.write_bytes(b"not an executable" * 32)
    args = SimpleNamespace(
        input=str(blob), output=None, section_name=".emtrace", experimental_be=False
    )
    assert edit_cmds.cmd_strip(args) == 1
    assert "'lief' package" in capsys.readouterr().err
    assert edit_cmds.cmd_nonload(args) == 1
    assert "'lief' package" in capsys.readouterr().err


def test_inspect_archive_renders_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("lief")
    archive = tmp_path / "lib.a"
    _ = archive.write_bytes(
        build_archive(
            [("test.o", build_minimal_elf_o(aligned_section(), sh_addralign=8))]
        )
    )
    args = SimpleNamespace(
        input=str(archive), section_name=".emtrace", debug_script=False
    )
    assert read_cmds.cmd_inspect(args) == 0
    out = capsys.readouterr().out
    assert "type:             archive" in out
    assert "test.o" in out


def test_nonload_in_place_preserves_mode(tmp_path: Path) -> None:
    pytest.importorskip("lief")
    from emtrace import ExeImage

    from .test_exemod import build_test_exe

    exe = tmp_path / "exe"
    _ = exe.write_bytes(build_test_exe())
    _ = exe.chmod(0o755)

    args = SimpleNamespace(input=str(exe), output=None, section_name=".emtrace")
    assert edit_cmds.cmd_nonload(args) == 0

    assert ".emtrace" in ExeImage.open(exe).section_names()
    assert exe.stat().st_mode & 0o7777 == 0o755  # mode survives the atomic replace


def test_strip_output_flag_leaves_input_untouched(tmp_path: Path) -> None:
    pytest.importorskip("lief")
    from emtrace import ExeImage

    from .test_exemod import build_test_exe

    exe = tmp_path / "exe"
    _ = exe.write_bytes(build_test_exe())
    original = exe.read_bytes()

    out = tmp_path / "out"
    args = SimpleNamespace(input=str(exe), output=str(out), section_name=".emtrace")
    assert edit_cmds.cmd_strip(args) == 0

    assert exe.read_bytes() == original  # original untouched when -o is used
    assert not ExeImage.open(out).has_section(".emtrace")


def test_version_prefers_checkout_commit(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(provenance, "git_commit", lambda: ("a" * 40, True))
    monkeypatch.setattr(provenance, "baked_commit", lambda: ("b" * 40, False))
    assert version_cmd.cmd_version(SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert f"emtrace {__version__}" in out
    assert "a" * 40 in out and "(dirty)" in out
    assert "b" * 40 not in out


def test_version_falls_back_to_baked_commit(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(provenance, "git_commit", lambda: None)
    monkeypatch.setattr(provenance, "baked_commit", lambda: ("b" * 40, False))
    assert version_cmd.cmd_version(SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert "b" * 40 in out
    assert "(dirty)" not in out


def test_version_unknown_without_commit_info(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(provenance, "git_commit", lambda: None)
    monkeypatch.setattr(provenance, "baked_commit", lambda: None)
    assert version_cmd.cmd_version(SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert f"emtrace {__version__}" in out
    assert "commit:           unknown" in out


def test_version_live_output_shape(capsys: pytest.CaptureFixture[str]) -> None:
    """In a checkout the commit is the real HEAD (possibly dirty), else unknown."""
    import emtrace_core

    assert version_cmd.cmd_version(SimpleNamespace()) == 0
    out = capsys.readouterr().out
    assert f"emtrace-core:     {emtrace_core.__version__}" in out
    commit_line = next(line for line in out.splitlines() if line.startswith("commit:"))
    value = commit_line.removeprefix("commit:").strip()
    assert value == "unknown" or re.fullmatch(r"[0-9a-f]{40}( \(dirty\))?", value)


def test_dash_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        _ = build_parser().parse_args(["--version"])
    assert excinfo.value.code == 0
    assert f"emtrace {__version__}" in capsys.readouterr().out
