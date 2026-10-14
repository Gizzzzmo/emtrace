"""Shared configuration for the end-to-end tests.

The tests import the parser packages directly so that the CLI can be invoked
in-process (see ``_e2e.invoke_cli``). Adding the package roots here makes
``import emtrace`` work before the test modules are imported.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_PARSER_DIR = Path(__file__).resolve().parent.parent / "parser"
for _package_root in (_PARSER_DIR / "emtrace-core", _PARSER_DIR / "emtrace"):
    _path = str(_package_root)
    if _path not in sys.path:
        sys.path.insert(0, _path)


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("emtrace end-to-end")
    group.addoption(
        "--c-build-dir",
        action="append",
        default=[],
        metavar="DIR",
        help=(
            "C/C++ CMake build directory to test (repeatable). Relative paths "
            "are resolved against the current directory. Without this option or "
            "EMTRACE_C_BUILD_DIRS, tests/build_dirs.json is used if present, "
            "else the 'binaryDir' of the selected profile in "
            "c/profiles/cc.json; without either, the run fails."
        ),
    )
    group.addoption(
        "--rust-build-dir",
        action="append",
        default=[],
        metavar="DIR",
        help=(
            "Directory containing the Rust example binaries, e.g. "
            "rust/target/debug/examples (repeatable). Relative paths are "
            "resolved against the current directory."
        ),
    )
