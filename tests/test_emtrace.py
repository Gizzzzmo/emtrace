"""End-to-end tests for the C, C++, and Rust implementations.

Select one implementation with the markers registered in ``pytest.ini``::

    just eetest -m c
    just eetest -m cpp
    just eetest -m rust

The same selection works through the implementation prefix in the parameter
IDs, for example ``just eetest -k 'c:'``.

The C/C++ build directories are explicit. Override them with
``--c-build-dir`` (repeatable), ``EMTRACE_C_BUILD_DIRS`` (path-separated), or
``tests/build_dirs.json`` (paths relative to this directory). The Rust example
directories follow ``--rust-build-dir``, ``EMTRACE_RUST_BUILD_DIRS``,
``CARGO_TARGET_DIR``, or ``rust/target/{debug,release}/examples``.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import lief
import pytest
from _e2e import (
    Case,
    Impl,
    build_cases,
    c_build_dirs,
    edit_build_dir,
    invoke_cli,
    is_elf,
    is_macho,
    objcopy_path,
    parameterize,
    parse_executable,
    parser_env,
    require,
    run_executable,
    rust_build_dirs,
    section_bytes,
)

# Add paths to test executables here.
# These executables have to have a .emt_exp section
# with the expected output of emtrace.py.
# If a binary specified here does not exist, the test is skipped.
# `just build_all` should build all binaries.
C_TEST_EXECUTABLES = [
    "examples/test_basic",
    "examples/test_basic_cobs",
    "examples/test_integers",
    "examples/test_integers_cobs",
    "examples/test_strings",
    "examples/test_strings_cobs",
    "examples/test_doubles",
    "examples/test_doubles_cobs",
    "examples/test_mixed",
    "examples/test_mixed_cobs",
    "examples/test_edge_cases",
    "examples/test_edge_cases_cobs",
    "examples/test_large_numbers",
    "examples/test_large_numbers_cobs",
    "examples/test_arr",
    "examples/test_arr_cobs",
    "examples/test_packet_header",
    "examples/test_packet_header_cobs",
    "examples/interop_c_host",
]

CPP_TEST_EXECUTABLES = [
    "examples/test_basic_cpp",
    "examples/test_basic_cobs_cpp",
    "examples/test_integers_cpp",
    "examples/test_integers_cobs_cpp",
    "examples/test_strings_cpp",
    "examples/test_strings_cobs_cpp",
    "examples/test_doubles_cpp",
    "examples/test_doubles_cobs_cpp",
    "examples/test_mixed_cpp",
    "examples/test_mixed_cobs_cpp",
    "examples/test_edge_cases_cpp",
    "examples/test_edge_cases_cobs_cpp",
    "examples/test_large_numbers_cpp",
    "examples/test_large_numbers_cobs_cpp",
    "examples/test_arr_cpp",
    "examples/test_arr_cobs_cpp",
    "examples/test_ranges_cpp",
    "examples/test_ranges_cobs_cpp",
    "examples/test_vec_cpp",
    "examples/test_vec_cobs_cpp",
    "examples/test_bool_cpp",
    "examples/test_bool_cobs_cpp",
    "examples/test_f32_cpp",
    "examples/test_f32_cobs_cpp",
    "examples/test_int128_cpp",
    "examples/test_int128_cobs_cpp",
    "examples/test_alignment_cpp",
    "examples/test_alignment_cobs_cpp",
    "examples/test_structs_cpp",
    "examples/test_structs_cobs_cpp",
    "examples/test_no_fmt_cpp",
    "examples/test_no_fmt_cobs_cpp",
    "examples/test_packet_header_cpp",
    "examples/test_packet_header_cobs_cpp",
    "examples/test_custom_sink_cpp",
    "examples/test_global_sink_cpp",
    "examples/test_global_sink_factory_cpp",
]

# Executables that are expected to FAIL `emtrace check`: they deliberately
# declare more records than their emt_ptr_t can address (a 1-byte emt_ptr_t
# with alignment power 8 can only represent addresses below 2^16 bytes, but
# the .emtrace section is larger).
# These must not be added to C_TEST_EXECUTABLES: the generic tests expect
# check to pass, and the runtime tests need a .emt_exp section.
C_TEST_EXECUTABLES_EXPECT_CHECK_FAILURE = [
    "examples/test_too_many_records",
    "examples/test_too_many_records_cobs",
]

RUST_TEST_EXECUTABLES: list[str] = [
    "test_basic",
    "test_bool",
    "test_f32",
    "test_integers",
    "test_strings",
    "test_doubles",
    "test_mixed",
    "test_edge_cases",
    "test_large_numbers",
    "test_vec",
    "demo_cobs",
    "interop_rust_host",
    "interop_combined",
]

PACKET_HEADER_C_EXECUTABLES = [
    "examples/test_packet_header",
    "examples/test_packet_header_cobs",
]

PACKET_HEADER_CPP_EXECUTABLES = [
    "examples/test_packet_header_cpp",
    "examples/test_packet_header_cobs_cpp",
]


def _generic_cases(config: pytest.Config) -> list[Case]:
    return (
        build_cases("c", c_build_dirs(config), C_TEST_EXECUTABLES)
        + build_cases("cpp", c_build_dirs(config), CPP_TEST_EXECUTABLES)
        + build_cases("rust", rust_build_dirs(config), RUST_TEST_EXECUTABLES)
    )


def _edit_cases(
    config: pytest.Config, impl: Impl, executables: list[str]
) -> list[Case]:
    build_dir = edit_build_dir(config)
    if build_dir is None:
        return []
    return build_cases(impl, [build_dir], executables)


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """Build the implementation-specific test cases from the configured builds."""
    config = metafunc.config
    fixture_names = metafunc.fixturenames

    if "case" in fixture_names:
        parameterize(metafunc, "case", _generic_cases(config))
    elif "overflow_case" in fixture_names:
        parameterize(
            metafunc,
            "overflow_case",
            build_cases(
                "c",
                c_build_dirs(config),
                C_TEST_EXECUTABLES_EXPECT_CHECK_FAILURE,
            ),
        )
    elif "edit_case" in fixture_names:
        parameterize(
            metafunc,
            "edit_case",
            _edit_cases(config, "c", C_TEST_EXECUTABLES)
            + _edit_cases(config, "cpp", CPP_TEST_EXECUTABLES),
        )
    elif "objcopy_case" in fixture_names:
        parameterize(
            metafunc,
            "objcopy_case",
            _edit_cases(config, "c", C_TEST_EXECUTABLES[:1]),
        )
    elif "cpp_case" in fixture_names:
        parameterize(
            metafunc,
            "cpp_case",
            build_cases("cpp", c_build_dirs(config), ["examples/test_section_cpp"]),
        )
    elif "rust_case" in fixture_names:
        parameterize(
            metafunc,
            "rust_case",
            build_cases("rust", rust_build_dirs(config), ["test_section"]),
        )
    elif "packet_case" in fixture_names:
        build_dir = edit_build_dir(config)
        cases = (
            build_cases("c", [build_dir], PACKET_HEADER_C_EXECUTABLES)
            + build_cases("cpp", [build_dir], PACKET_HEADER_CPP_EXECUTABLES)
            if build_dir is not None
            else []
        )
        parameterize(metafunc, "packet_case", cases)


def test_check_on_executable(case: Case) -> None:
    """
    Runs emtrace check on the .emtrace section of each test executable and
    verifies it passes conformance without errors.
    """
    executable = require(case)
    result = invoke_cli(["check", str(executable)])
    assert result.returncode == 0, (
        f"emtrace check failed for {executable} with exit code "
        f"{result.returncode}:\nSTDOUT:\n{result.stdout_text}\n"
        f"STDERR:\n{result.stderr_text}"
    )


def test_check_address_overflow(overflow_case: Case) -> None:
    """
    Runs emtrace check on executables that deliberately declare more records
    than their emt_ptr_t can address, and verifies that check fails with the
    address-representability error.
    """
    executable = require(overflow_case)
    result = invoke_cli(["check", str(executable)])
    assert result.returncode == 1, (
        f"emtrace check unexpectedly returned {result.returncode} for "
        f"{executable}:\nSTDOUT:\n{result.stdout_text}\nSTDERR:\n"
        f"{result.stderr_text}"
    )
    assert "cannot be represented" in result.stderr_text
    assert "1-byte emt_ptr_t" in result.stderr_text


def test_emtrace_json_roundtrip(case: Case) -> None:
    """
    Exports the .emtrace section of an executable to JSON via emtrace export, runs the
    executable to capture its raw trace output, extracts the .emt_exp expected output
    from the ELF, then feeds the JSON and raw input into emtrace run in --test mode,
    comparing against the .emt_exp section (the same reference used by test_emtrace_on_executable).
    """
    executable = require(case)

    with tempfile.TemporaryDirectory() as tmpdir:
        json_path = Path(tmpdir) / "format.json"
        raw_path = Path(tmpdir) / "raw.bin"
        expected_path = Path(tmpdir) / "expected.bin"

        # Step 1: export .emtrace section to JSON.
        exported = invoke_cli(["export", str(executable), "--output", str(json_path)])
        assert exported.returncode == 0, (
            f"emtrace export failed for {executable} with exit code "
            f"{exported.returncode}:\nSTDOUT:\n{exported.stdout_text}\n"
            f"STDERR:\n{exported.stderr_text}"
        )

        # Step 2: run the executable to capture its raw trace output.
        process = run_executable(executable)
        assert process.returncode == 0, (
            f"Executable {executable} exited with {process.returncode}."
        )
        _ = raw_path.write_bytes(process.stdout)

        # Step 3: extract .emt_exp section from the executable using lief.
        expected_bytes = section_bytes(executable, ".emt_exp")
        if expected_bytes is None:
            pytest.skip(f"No .emt_exp section in {executable}")
        _ = expected_path.write_bytes(expected_bytes)

        # Step 4: decode using emtrace run with JSON format info, raw input, and --test.
        decoded = invoke_cli(
            [
                "run",
                str(json_path),
                "--input",
                f"file://{raw_path}",
                "--test",
                str(expected_path),
            ]
        )
        assert decoded.returncode == 0, (
            f"emtrace (JSON --test) failed for {executable} with exit code "
            f"{decoded.returncode}:\nSTDOUT:\n{decoded.stdout_text}\n"
            f"STDERR:\n{decoded.stderr_text}"
        )


def test_emtrace_on_executable(case: Case) -> None:
    """
    Runs an executable, captures its trace output, and then runs emtrace run
    in test mode to verify its output against the expected output embedded
    in the executable's .emt_exp section.
    """
    executable = require(case)
    result = invoke_cli(["run", str(executable), "--test", "--debug-script"])
    assert result.returncode == 0, (
        f"emtrace.py failed for {executable} with exit code "
        f"{result.returncode}:\nSTDOUT:\n{result.stdout_text}\n"
        f"STDERR:\n{result.stderr_text}"
    )


def test_nonload_on_executable(edit_case: Case) -> None:
    """
    Writes a copy of each test executable with `emtrace nonload` (the (INFO)
    linker-script effect: the .emtrace section stays in the file but is
    marked non-loadable) and verifies that the copy still runs, that
    `emtrace run --test` still decodes its output against .emt_exp, that
    `emtrace check` still passes, and that the section really lost its
    loadable flag and its address.

    Skips non-ELF images: clearing the loadable flag and the section address
    is an ELF-only concept (PE and Mach-O have no equivalent).
    """
    executable = require(edit_case)
    if not is_elf(executable):
        pytest.skip(f"nonload is ELF-only; {executable.name} is not an ELF image")

    with tempfile.TemporaryDirectory() as tmpdir:
        copy_path = Path(tmpdir) / "nonloaded"

        result = invoke_cli(["nonload", str(executable), "--output", str(copy_path)])
        assert result.returncode == 0, (
            f"emtrace nonload failed for {executable}:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )
        assert "loadable flag cleared" in result.stdout_text

        result = invoke_cli(["run", str(copy_path), "--test"])
        assert result.returncode == 0, (
            f"emtrace run --test failed on the nonloaded copy of "
            f"{executable}:\nSTDOUT:\n{result.stdout_text}\n"
            f"STDERR:\n{result.stderr_text}"
        )

        result = invoke_cli(["check", str(copy_path)])
        assert result.returncode == 0, (
            f"emtrace check failed on the nonloaded copy of {executable}:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )

        parsed = lief.ELF.parse(str(copy_path))
        assert parsed is not None
        sec = parsed.get_section(".emtrace")
        assert sec is not None
        assert not sec.has(lief.ELF.Section.FLAGS.ALLOC)
        assert int(sec.virtual_address) == 0


def test_strip_on_executable(edit_case: Case) -> None:
    """
    Writes a copy of each test executable with `emtrace strip` (the .emtrace
    section entry removed and its content cleared) and verifies that the copy
    still runs, that `emtrace check` fails because the section is gone, and
    that no trace data remains in the file.
    """
    executable = require(edit_case)

    with tempfile.TemporaryDirectory() as tmpdir:
        copy_path = Path(tmpdir) / "stripped"

        result = invoke_cli(["strip", str(executable), "--output", str(copy_path)])
        assert result.returncode == 0, (
            f"emtrace strip failed for {executable}:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )
        assert "removed the .emtrace section entry" in result.stdout_text

        result = subprocess.run([str(copy_path)], capture_output=True, timeout=5)
        assert result.returncode == 0, (
            f"The stripped copy of {executable} does not run anymore:\n"
            f"STDOUT:\n{result.stdout.decode()}\nSTDERR:\n"
            f"{result.stderr.decode()}"
        )

        result = invoke_cli(["check", str(copy_path)])
        assert result.returncode == 1, (
            f"emtrace check unexpectedly passed on the stripped copy of "
            f"{executable}:\nSTDOUT:\n{result.stdout_text}\nSTDERR:\n"
            f"{result.stderr_text}"
        )
        assert "error" in result.stderr_text

        parsed = parse_executable(copy_path)
        assert parsed is not None
        assert parsed.get_section(".emtrace") is None
        assert b"MGIC" not in copy_path.read_bytes()


def test_strip_experimental_be_on_real_binary() -> None:
    """
    Strips a real big-endian binary with --experimental-be and verifies the
    section is gone, the traces no longer parse, and the binary still runs
    (under qemu when available).

    Fixture: tests/data/mips-be-emtrace, a static big-endian MIPS32
    executable with a .emtrace section.  Built with:
      clang --target=mips-linux-gnu -nostdlib -static \\
        -fuse-ld=<ld.lld> -Wl,-e,_start mips.c -o mips-be-emtrace
    from a freestanding _start (MIPS exit syscall, code 42) plus a used
    .emtrace section holding marker bytes.
    """
    executable = Path(__file__).parent / "data" / "mips-be-emtrace"
    if not executable.exists():
        pytest.skip("BE fixture binary not found.")

    with tempfile.TemporaryDirectory() as tmpdir:
        copy_path = Path(tmpdir) / "stripped"

        result = invoke_cli(["strip", str(executable)])
        assert result.returncode == 1, (
            f"emtrace strip unexpectedly accepted a BE binary without the flag:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )
        assert "big-endian" in result.stderr_text

        result = invoke_cli(
            [
                "strip",
                "--experimental-be",
                str(executable),
                "--output",
                str(copy_path),
            ]
        )
        assert result.returncode == 0, (
            f"emtrace strip --experimental-be failed:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )

        parsed = lief.ELF.parse(str(copy_path))
        assert parsed is not None
        assert parsed.get_section(".emtrace") is None
        assert b"TRACE_MARKER_" not in copy_path.read_bytes()

        result = invoke_cli(["check", str(copy_path)])
        assert result.returncode == 1, (
            f"emtrace check unexpectedly passed on the stripped BE binary:\n"
            f"STDOUT:\n{result.stdout_text}\nSTDERR:\n{result.stderr_text}"
        )

        if shutil.which("qemu-mips") is None:
            pytest.skip("qemu-mips not installed; skipping execution checks.")
        for path, label in ((executable, "original"), (copy_path, "stripped")):
            result = subprocess.run(
                ["qemu-mips", str(path)], capture_output=True, timeout=30
            )
            assert result.returncode == 42, (
                f"The {label} BE binary does not run anymore under qemu-mips "
                f"(exit {result.returncode})."
            )


_OBJCOPY = objcopy_path()


@pytest.mark.skipif(
    _OBJCOPY is None, reason="neither objcopy nor llvm-objcopy is installed"
)
def test_strip_matches_objcopy(objcopy_case: Case) -> None:
    """
    Differential test against `objcopy --remove-section .emtrace`: both tools
    must produce a binary with no .emtrace section whose traces no longer
    parse.  (Only behavioral parity is asserted; the rebuilt bytes legitimately
    differ.)  Uses GNU `objcopy` when present, else `llvm-objcopy`.

    Removing a non-final section from a PE image leaves an unmapped page hole
    between the remaining sections, which the Windows loader rejects; LIEF's
    `emtrace strip` absorbs that gap into the preceding section instead.  The
    "still runs" parity assertion therefore only applies to ELF images.
    Mach-O images are skipped: neither GNU nor LLVM ``objcopy`` can remove a
    section from them, so there is nothing to compare against.
    """
    executable = require(objcopy_case)
    if is_macho(executable):
        pytest.skip("objcopy cannot remove sections from Mach-O images")
    objcopy = _OBJCOPY
    assert objcopy is not None  # guaranteed by the skipif marker above

    with tempfile.TemporaryDirectory() as tmpdir:
        oc_path = Path(tmpdir) / "oc-stripped"
        result = subprocess.run(
            [objcopy, "--remove-section", ".emtrace", str(executable), str(oc_path)],
            capture_output=True,
            timeout=30,
        )
        assert result.returncode == 0, (
            f"{objcopy} --remove-section failed:\nSTDERR:\n{result.stderr.decode()}"
        )

        em_path = Path(tmpdir) / "em-stripped"
        result = invoke_cli(["strip", str(executable), "--output", str(em_path)])
        assert result.returncode == 0, (
            f"emtrace strip failed:\nSTDOUT:\n{result.stdout_text}\n"
            f"STDERR:\n{result.stderr_text}"
        )

        for path in (oc_path, em_path):
            parsed = parse_executable(path)
            assert parsed is not None
            assert parsed.get_section(".emtrace") is None
            assert b"MGIC" not in path.read_bytes()
            check = invoke_cli(["check", str(path)])
            assert check.returncode == 1, f"check passed on {path}"

        # `emtrace strip` must always leave a runnable binary.
        run = subprocess.run([str(em_path)], capture_output=True, timeout=5)
        assert run.returncode == 0, (
            f"The emtrace-stripped copy of {executable} does not run anymore:\n"
            f"STDOUT:\n{run.stdout.decode()}\nSTDERR:\n{run.stderr.decode()}"
        )

        if is_elf(executable):
            run = subprocess.run([str(oc_path)], capture_output=True, timeout=5)
            assert run.returncode == 0, (
                f"The objcopy-stripped copy of {executable} does not run anymore:\n"
                f"STDOUT:\n{run.stdout.decode()}\nSTDERR:\n{run.stderr.decode()}"
            )


# Must match the `.section` of rust/examples/test_section.rs and
# c/examples/cpp/test_section.cpp.
CUSTOM_SECTION = ".emtsec"
CUSTOM_SECTION_OUTPUT = "Custom section works: 7\nCustom section works: done\n"


def _check_custom_section(example_binary: Path, raw_path: Path, tmpdir: Path) -> None:
    """Decodes *raw_path*, the output of *example_binary*, using ``--section-name``.

    The binary has to host its single magic, and all its records in `CUSTOM_SECTION`.
    """
    # When the binary has no `.emtrace` section, a default export must still
    # succeed: load_format_info degrades to scanning the whole file for the
    # MGIC record. Locks in that fallback. Some linkers (notably MSVC) keep an
    # empty `.emtrace` placeholder section even though every record was moved
    # to the custom section; there `auto` selects `.emtrace` by design, so
    # there is no fallback to exercise.
    parsed = parse_executable(example_binary)
    has_default_section = (
        parsed is not None and parsed.get_section(".emtrace") is not None
    )
    if not has_default_section:
        default_export = invoke_cli(["export", str(example_binary)])
        assert default_export.returncode == 0, (
            f"whole-file fallback export failed: {default_export.stderr_text}"
        )

    fmt_json = tmpdir / "format.json"
    exported = invoke_cli(
        [
            "export",
            "--section-name",
            CUSTOM_SECTION,
            str(example_binary),
            "--output",
            str(fmt_json),
        ]
    )
    assert exported.returncode == 0, f"emtrace export failed: {exported.stderr_text}"

    decoded = invoke_cli(["run", str(fmt_json), "--input", f"file://{raw_path}"])
    assert decoded.returncode == 0, f"emtrace run failed: {decoded.stderr_text}"
    assert decoded.stdout_text == CUSTOM_SECTION_OUTPUT

    # And the custom section passes conformance checking under its own name.
    check = invoke_cli(["check", "--section-name", CUSTOM_SECTION, str(example_binary)])
    assert check.returncode == 0, f"check failed: {check.stderr_text}"


def test_custom_section(rust_case: Case) -> None:
    """Verifies `magic!`'s `.section` option end to end.

    ``test_section`` hosts its single magic with ``.section = ".emtsec"`` and passes
    the matching ``.section`` to every ``traceln!``: the MGIC record and the TRCE
    statics land in ``.emtsec``. This binary is therefore deliberately NOT in the
    generic executable lists (those read the default ``.emtrace`` section); this test
    drives the parser with ``--section-name`` instead, exercising that flag's
    non-default path.
    """
    executable = require(rust_case)
    process = run_executable(executable)
    assert process.returncode == 0, f"example failed: {process.stderr.decode()}"

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_path = Path(tmpdir) / "raw.bin"
        _ = raw_path.write_bytes(process.stdout)
        _check_custom_section(executable, raw_path, Path(tmpdir))


def test_custom_section_cpp(cpp_case: Case) -> None:
    """The C++ counterpart of `test_custom_section`.

    ``test_section_cpp`` overrides ``EMT_DEFAULT_SEC_ATTR`` so that the MGIC record and
    the records of all ``MTRACE`` calls land in ``.emtsec``. Like its Rust counterpart it
    is deliberately NOT in the generic executable lists.
    """
    executable = require(cpp_case)
    process = run_executable(executable)
    assert process.returncode == 0, f"example failed: {process.stderr.decode()}"

    with tempfile.TemporaryDirectory() as tmpdir:
        raw_path = Path(tmpdir) / "raw.bin"
        _ = raw_path.write_bytes(process.stdout)
        _check_custom_section(executable, raw_path, Path(tmpdir))


def test_packet_header_modes_inspect_and_edit_on_real_binary(
    packet_case: Case,
) -> None:
    """End-to-end verification of packet headers on compiled C and C++ binaries.

    Checks `--packet-header always` / `never`, `--with-src-loc` ordering
    (source location before header), `emtrace inspect` showing `.emtmeta` +
    `PHDR`, and `nonload`/`strip` acting on `.emtmeta` alongside `.emtrace`.
    The `nonload` part only runs for ELF images (PE and Mach-O have no
    loadable-flag equivalent).
    """
    executable = require(packet_case)
    tag = packet_case.impl

    always = invoke_cli(["run", str(executable), "--packet-header", "always"])
    assert always.returncode == 0, f"emtrace run failed: {always.stderr_text}"
    assert always.stdout_text == (
        f"[001 {tag}] literal {{not a placeholder}}\n"
        f"[002 {tag}] indexed: second=20, first=10\n"
        f"[003 {tag}] c-style: 99 ok\n"
        f"[004 {tag}] part1 [005 {tag}] part2 [006 {tag}] part3\n"
        f"[007 {tag}] line1\n"
        f"line2\n"
    )

    never = invoke_cli(["run", str(executable), "--packet-header", "never"])
    assert never.returncode == 0, f"emtrace run failed: {never.stderr_text}"
    assert never.stdout_text == (
        "literal {not a placeholder}\n"
        "indexed: second=20, first=10\n"
        "c-style: 99 ok\n"
        "part1 part2 part3\n"
        "line1\n"
        "line2\n"
    )

    src_loc = invoke_cli(["run", str(executable), "--with-src-loc", "relative"])
    assert src_loc.returncode == 0, f"emtrace run failed: {src_loc.stderr_text}"
    first_line = src_loc.stdout_text.splitlines()[0]
    assert f": [001 {tag}] literal {{not a placeholder}}" in first_line

    inspect = invoke_cli(["inspect", str(executable)])
    assert inspect.returncode == 0, f"emtrace inspect failed: {inspect.stderr_text}"
    inspect_out = inspect.stdout_text
    assert "meta section:     .emtmeta" in inspect_out
    assert "PHDR×1" in inspect_out
    assert "flags 0x1 (packet header)" in inspect_out

    with tempfile.TemporaryDirectory() as tmpdir:
        if is_elf(executable):
            nonloaded = Path(tmpdir) / "nonloaded"
            result = invoke_cli(
                ["nonload", str(executable), "--output", str(nonloaded)]
            )
            assert result.returncode == 0, (
                f"emtrace nonload failed: {result.stderr_text}"
            )
            parsed_nl = parse_executable(nonloaded)
            assert parsed_nl is not None
            for sec_name in (".emtrace", ".emtmeta"):
                sec = parsed_nl.get_section(sec_name)
                assert sec is not None
                assert not sec.has(lief.ELF.Section.FLAGS.ALLOC)
                assert int(sec.virtual_address) == 0

        stripped = Path(tmpdir) / "stripped"
        result = invoke_cli(["strip", str(executable), "--output", str(stripped)])
        assert result.returncode == 0, f"emtrace strip failed: {result.stderr_text}"
        parsed_st = parse_executable(stripped)
        assert parsed_st is not None
        assert parsed_st.get_section(".emtrace") is None
        assert parsed_st.get_section(".emtmeta") is None
        assert b"PHDR" not in stripped.read_bytes()


@pytest.mark.parametrize(
    ("label", "command"),
    [
        ("module", [sys.executable, "-m", "emtrace", "version"]),
        (
            "script",
            [
                sys.executable,
                str(Path(__file__).parent.parent / "parser/emtrace.py"),
                "version",
            ],
        ),
    ],
)
def test_cli_entry_points(label: str, command: list[str]) -> None:
    """The in-process tests bypass these two entry points; smoke-test them."""
    result = subprocess.run(
        command,
        capture_output=True,
        timeout=30,
        env=parser_env(),
    )
    assert result.returncode == 0, (
        f"{label} entry point failed:\nSTDOUT:\n{result.stdout.decode()}\n"
        f"STDERR:\n{result.stderr.decode()}"
    )
    assert result.stdout
