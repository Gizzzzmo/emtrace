"""Generate the pixi CMake toolchain fragment and default profile wrapper.

This is called by ``scripts/activate-pixi.bat`` on Windows and
``scripts/activate-pixi.sh`` on macOS on every pixi environment activation, and
can be run manually with ``just init-pixi``. Select the generated profile with
``just switch pixi_clang cc``.

- ``c/profiles/generated/pixi_clang.json`` is written unconditionally and only
  contains the machine-specific ``cc_toolchain`` preset (the clang/clang++
  paths).
- ``c/profiles/pixi_clang.cc.json`` is the user-editable wrapper. It is written
  only when it does not exist yet, so local flag changes are preserved.

No standard-library flags are needed: the conda ``clang++`` already searches its
own libc++ headers in ``$CONDA_PREFIX/include/c++/v1``, which the ``clangxx``
package installs next to the compiler.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

SCHEMA_URL = (
    "https://cmake.org/cmake/help/v3.28/_downloads/"
    "3e2d73bff478d88a7de0de736ba5e361/schema.json"
)
PROFILES_DIR = Path(__file__).resolve().parent.parent / "c/profiles"
TOOLCHAIN_PATH = PROFILES_DIR / "generated/pixi_clang.json"
WRAPPER_PATH = PROFILES_DIR / "pixi_clang.cc.json"
WINDOWS = os.name == "nt"


def _is_pixi_prefix(prefix: Path) -> bool:
    if any(key.startswith("PIXI_") for key in os.environ):
        return True
    return ".pixi" in prefix.resolve().parts


def _is_under(path: Path, prefix: Path) -> bool:
    try:
        _ = path.resolve().relative_to(prefix.resolve())
    except ValueError:
        return os.path.normcase(str(path)).startswith(
            os.path.normcase(str(prefix)) + os.sep
        )
    return True


def _find_tool(prefix: Path, name: str) -> Path | None:
    """Find *name* in the pixi environment, not just anywhere on PATH.

    The path is not canonicalized: the clang driver selects C or C++ mode from
    the name it is invoked as (``clang`` vs ``clang++``), and the conda packages
    ship both as symlinks to the same ``clang-<version>`` binary.
    """
    found = shutil.which(name)
    if found is not None:
        candidate = Path(found)
        if _is_under(candidate, prefix):
            return candidate.absolute()

    names = [name, f"{name}.exe"] if WINDOWS else [name]
    directories = [prefix / "bin", prefix / "Library" / "bin", prefix / "Scripts"]
    for directory in directories:
        for candidate_name in names:
            candidate = directory / candidate_name
            if candidate.is_file() and (WINDOWS or os.access(candidate, os.X_OK)):
                return candidate.absolute()
    return None


def _build_toolchain(cc: Path, cxx: Path) -> dict[str, Any]:
    return {
        "version": 8,
        "configurePresets": [
            {
                "name": "cc_toolchain",
                "hidden": True,
                "cacheVariables": {
                    "CMAKE_C_COMPILER": cc.as_posix(),
                    "CMAKE_CXX_COMPILER": cxx.as_posix(),
                },
            }
        ],
    }


def _build_wrapper(*, windows: bool) -> dict[str, Any]:
    flags = "-fdiagnostics-color=always"
    if windows:
        flags += " -fansi-escape-codes"
    return {
        "$schema": SCHEMA_URL,
        "version": 8,
        "include": ["common.json", "generated/pixi_clang.json"],
        "configurePresets": [
            {
                "name": "cc",
                "hidden": True,
                "inherits": [
                    "clang-flags-windows" if windows else "gnu-flags",
                    "cc_toolchain",
                ],
                "binaryDir": "build/@BUILD_DIR@/pixi_clang/${presetName}",
                "cacheVariables": {
                    "CMAKE_C_FLAGS": flags,
                    "CMAKE_CXX_FLAGS": flags,
                },
            }
        ],
    }


def _write_if_changed(path: Path, text: str) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    _ = temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
    return True


def _json_text(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=4) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--quiet",
        action="store_true",
        help="Only report problems (used from pixi activation hooks).",
    )
    _ = parser.add_argument(
        "--force",
        action="store_true",
        help="Generate the profile even when the environment does not look like pixi.",
    )
    args = parser.parse_args(argv)

    prefix_value = os.environ.get("CONDA_PREFIX")
    if not prefix_value:
        if not args.quiet:
            print(
                "pixi_profile: no active pixi environment (CONDA_PREFIX is unset)",
                file=sys.stderr,
            )
        return 0

    prefix = Path(prefix_value)
    if not args.force and not _is_pixi_prefix(prefix):
        if not args.quiet:
            print(
                f"pixi_profile: {prefix} does not look like a pixi environment",
                file=sys.stderr,
            )
        return 0

    cc = _find_tool(prefix, "clang")
    if cc is None:
        print(f"pixi_profile: clang not found in {prefix}", file=sys.stderr)
        return 1
    cxx = _find_tool(prefix, "clang++")
    if cxx is None:
        print(
            f"pixi_profile: clang++ not found in {prefix}; using clang for C++",
            file=sys.stderr,
        )
        cxx = cc

    if (
        _write_if_changed(TOOLCHAIN_PATH, _json_text(_build_toolchain(cc, cxx)))
        and not args.quiet
    ):
        print(f"pixi_profile: wrote {TOOLCHAIN_PATH}")
    if not WRAPPER_PATH.exists():
        _ = _write_if_changed(WRAPPER_PATH, _json_text(_build_wrapper(windows=WINDOWS)))
        if not args.quiet:
            print(f"pixi_profile: wrote {WRAPPER_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
