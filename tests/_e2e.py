"""Helpers for the ``tests/test_emtrace.py`` end-to-end tests.

The CLI is invoked in-process: starting a fresh Python interpreter for every
``check``/``export``/``run`` call dominated the runtime of this suite. The
target executables still run as subprocesses (that is what is being tested).
"""

from __future__ import annotations

import functools
import io
import json
import os
import shutil
import signal
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import lief
import pytest

Impl = Literal["c", "cpp", "rust"]

TESTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_DIR.parent


@dataclass(frozen=True)
class Case:
    """One (implementation, build directory, executable) test case."""

    impl: Impl
    executable: Path
    ident: str


@dataclass(frozen=True)
class CliResult:
    """Result of an in-process CLI invocation."""

    returncode: int
    stdout: bytes
    stderr: bytes

    @property
    def stdout_text(self) -> str:
        return self.stdout.decode(errors="replace")

    @property
    def stderr_text(self) -> str:
        return self.stderr.decode(errors="replace")


def _resolve_cli_dir(value: str) -> Path:
    return Path(value).expanduser().resolve()


def _option_dirs(config: pytest.Config, option: str) -> list[Path]:
    values = config.getoption(option) or []
    return [_resolve_cli_dir(value) for value in values]


def _env_dirs(name: str) -> list[Path] | None:
    value = os.environ.get(name)
    if not value:
        return None
    return [_resolve_cli_dir(part) for part in value.split(os.pathsep) if part]


def _load_build_dirs_json() -> list[Path] | None:
    """Build dirs from build_dirs.json if present (paths relative to tests/)."""
    build_dir_file = TESTS_DIR / "build_dirs.json"
    if not build_dir_file.is_file():
        return None

    try:
        loaded = json.loads(build_dir_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise pytest.UsageError(f"invalid {build_dir_file}: {exc}") from exc

    if not isinstance(loaded, list) or not all(isinstance(x, str) for x in loaded):
        raise pytest.UsageError(
            f"invalid {build_dir_file}: expected a JSON array of strings"
        )
    return [TESTS_DIR / value for value in loaded]


#: Build configurations whose executables the end-to-end tests look for.
_PRESET_CONFIGS = ("rel", "dbg", "opt-dbg")


def _preset_binary_dir(profile: dict[str, Any]) -> str | None:
    """The ``binaryDir`` of the profile's ``cc`` preset, following ``inherits``."""
    presets = profile.get("configurePresets")
    if not isinstance(presets, list):
        return None
    by_name = {
        preset.get("name"): preset
        for preset in presets
        if isinstance(preset, dict) and isinstance(preset.get("name"), str)
    }

    pending = ["cc"]
    seen: set[str] = set()
    while pending:
        name = pending.pop(0)
        if name in seen:
            continue
        seen.add(name)
        preset = by_name.get(name)
        if preset is None:
            continue
        binary_dir = preset.get("binaryDir")
        if isinstance(binary_dir, str):
            return binary_dir
        inherits = preset.get("inherits", [])
        if isinstance(inherits, str):
            inherits = [inherits]
        pending.extend(item for item in inherits if isinstance(item, str))
    return None


@functools.cache
def _profile_build_dirs() -> list[Path] | None:
    """Build dirs of the selected CMake profile, or None when undeterminable.

    The profile in ``c/profiles/cc.json`` is what CMake actually configured
    from, so its ``binaryDir`` names the build trees of the active toolchain
    (pixi, nix, a plain clang, or MSVC) without guessing from the environment.
    """
    profile_path = REPO_ROOT / "c/profiles/cc.json"
    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(profile, dict):
        return None

    binary_dir = _preset_binary_dir(profile)
    if binary_dir is None:
        return None
    # Preset macros: only ${sourceDir} and ${presetName} are understood.  A
    # leftover macro or an unsubstituted @...@ (the profile was never
    # materialized by `just switch`) makes the location undeterminable.
    template = binary_dir.replace("${sourceDir}", str(REPO_ROOT / "c"))

    dirs = []
    for config in _PRESET_CONFIGS:
        expanded = template.replace("${presetName}", config)
        if "$" in expanded or "@" in expanded:
            return None
        path = Path(expanded)
        dirs.append(path if path.is_absolute() else REPO_ROOT / "c" / path)
    return list(dict.fromkeys(dirs))


def c_build_dirs(config: pytest.Config) -> list[Path]:
    """The configured C/C++ build directories (explicit list, no discovery)."""
    explicit = _option_dirs(config, "c_build_dir")
    if explicit:
        return explicit

    env_dirs = _env_dirs("EMTRACE_C_BUILD_DIRS")
    if env_dirs is not None:
        return env_dirs

    json_dirs = _load_build_dirs_json()
    if json_dirs is not None:
        return json_dirs

    profile_dirs = _profile_build_dirs()
    if profile_dirs:
        return profile_dirs

    raise pytest.UsageError(
        "no C/C++ build directories: c/profiles/cc.json does not name a "
        "usable 'binaryDir' (select a profile with `just switch <profile> "
        "cc`). Pass --c-build-dir DIR, set EMTRACE_C_BUILD_DIRS, or create "
        "tests/build_dirs.json."
    )


def rust_build_dirs(config: pytest.Config) -> list[Path]:
    """The directories containing the Rust example binaries."""
    explicit = _option_dirs(config, "rust_build_dir")
    if explicit:
        return explicit

    env_dirs = _env_dirs("EMTRACE_RUST_BUILD_DIRS")
    if env_dirs is not None:
        return env_dirs

    cargo_target_dir = os.environ.get("CARGO_TARGET_DIR")
    if cargo_target_dir:
        target = Path(cargo_target_dir).expanduser()
        if not target.is_absolute():
            # `just cargo ...` runs with rust/ as its working directory.
            target = REPO_ROOT / "rust" / target
        return [target / "debug/examples", target / "release/examples"]

    return [
        REPO_ROOT / "rust/target/debug/examples",
        REPO_ROOT / "rust/target/release/examples",
    ]


def edit_build_dir(config: pytest.Config) -> Path | None:
    """The one build directory used by the binary-editing tests."""
    dirs = c_build_dirs(config)
    for directory in dirs:
        if (directory / "examples/test_basic").is_file():
            return directory
    return dirs[0] if dirs else None


def _build_label(impl: Impl, build_dir: Path) -> str:
    resolved = build_dir.resolve()
    if impl == "rust":
        # Rust build dirs point at <target>/<profile>/examples.
        if resolved.name == "examples":
            return resolved.parent.name
        return resolved.as_posix()

    try:
        return resolved.relative_to((REPO_ROOT / "c/build").resolve()).as_posix()
    except ValueError:
        try:
            return resolved.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return resolved.as_posix()


def build_cases(
    impl: Impl,
    build_dirs: list[Path],
    executables: list[str],
) -> list[Case]:
    """Create test cases for *executables* relative to each of *build_dirs*.

    C/C++ executables are relative to the CMake build directory
    (``examples/test_basic``); Rust executables are relative to the directory
    that contains them (``rust/target/debug/examples/test_basic``).
    """
    cases: list[Case] = []
    for build_dir in build_dirs:
        label = _build_label(impl, build_dir)
        for executable in executables:
            path = (build_dir / executable).resolve()
            if os.name == "nt":
                path = path.with_name(path.name + ".exe")
            cases.append(
                Case(
                    impl=impl,
                    executable=path,
                    ident=f"{impl}:{label}/{executable}",
                )
            )
    return cases


def parameterize(metafunc: pytest.Metafunc, name: str, cases: list[Case]) -> None:
    """Parametrize *name* with *cases*, tagging each with its implementation."""
    metafunc.parametrize(
        name,
        [
            pytest.param(case, id=case.ident, marks=getattr(pytest.mark, case.impl))
            for case in cases
        ],
    )


def require(case: Case) -> Path:
    """Return the case's executable, or skip when it has not been built."""
    if not case.executable.is_file():
        pytest.skip(
            f"Executable {case.executable} not found. Make sure it is built "
            "(see `just build_all`)."
        )
    return case.executable


def parse_executable(path: Path) -> Any | None:
    """Parse *path* as any supported executable format (ELF, PE, or Mach-O)."""
    return lief.parse(str(path))


def is_elf(executable: Path) -> bool:
    """Whether *executable* is an ELF image.

    ``nonload`` (clearing the loadable flag/address) only exists for ELF; the
    PE and Mach-O backends refuse it.
    """
    return bool(lief.is_elf(str(executable)))


def is_macho(executable: Path) -> bool:
    """Whether *executable* is a Mach-O image."""
    return bool(lief.is_macho(str(executable)))


_OBJCOPY_NAMES = ("objcopy", "llvm-objcopy")


def objcopy_path() -> str | None:
    """Path to a GNU or LLVM ``objcopy``, preferring ``objcopy``.

    LLVM installations usually only ship ``llvm-objcopy``; both understand the
    ``--remove-section`` form used by the differential strip test.
    """
    for name in _OBJCOPY_NAMES:
        path = shutil.which(name)
        if path is not None:
            return path
    return None


def invoke_cli(args: list[str]) -> CliResult:
    """Run the emtrace CLI in-process and capture its stdout/stderr."""
    from emtrace.cli.main import main

    stdout = io.BytesIO()
    stderr = io.BytesIO()
    stdout_wrapper = io.TextIOWrapper(stdout, encoding="utf-8", write_through=True)
    stderr_wrapper = io.TextIOWrapper(stderr, encoding="utf-8", write_through=True)

    # run_cmd sets SIGPIPE to SIG_DFL for CLI use; restore pytest's handler.
    previous_sigpipe = None
    if os.name == "posix":
        previous_sigpipe = signal.getsignal(signal.SIGPIPE)

    try:
        with redirect_stdout(stdout_wrapper), redirect_stderr(stderr_wrapper):
            returncode = main(args)
    finally:
        if previous_sigpipe is not None:
            _ = signal.signal(signal.SIGPIPE, previous_sigpipe)
        stdout_wrapper.flush()
        stderr_wrapper.flush()
        _ = stdout_wrapper.detach()
        _ = stderr_wrapper.detach()

    return CliResult(
        returncode=returncode,
        stdout=stdout.getvalue(),
        stderr=stderr.getvalue(),
    )


@functools.cache
def run_executable(executable: Path) -> subprocess.CompletedProcess[bytes]:
    """Run a traced executable once per test worker and cache its output."""
    return subprocess.run(
        [str(executable)],
        capture_output=True,
        timeout=30,
        check=False,
    )


@functools.cache
def section_bytes(executable: Path, section_name: str) -> bytes | None:
    """Read a section from *executable* once per test worker."""
    parsed = cast("Any", lief.parse(str(executable)))
    if parsed is None:
        return None
    section = parsed.get_section(section_name)
    if section is None:
        return None
    return bytes(section.content).rstrip(b"\x00")


def parser_env() -> dict[str, str]:
    """Subprocess environment with both parser packages on PYTHONPATH."""
    paths = [
        str(REPO_ROOT / "parser/emtrace"),
        str(REPO_ROOT / "parser/emtrace-core"),
    ]
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = os.pathsep.join(paths + ([existing] if existing else []))
    return env
