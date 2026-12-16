"""Exercise header generation and CMake installation in an isolated source tree."""

import os
import shutil
import stat
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def source_tree(tmp_path: Path) -> Iterator[Path]:
    source = tmp_path / "source"
    source.mkdir()
    shutil.copy2(ROOT / "LICENSE", source / "LICENSE")
    shutil.copytree(
        ROOT / "c", source / "c", ignore=shutil.ignore_patterns("build", "__pycache__")
    )
    yield source
    # Windows cannot delete read-only files during temporary-directory cleanup.
    for header in tmp_path.rglob("emtrace.h*"):
        if header.is_file():
            header.chmod(stat.S_IREAD | stat.S_IWRITE)


def run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, text=True, capture_output=True, check=True)


def configure(
    source: Path, build: Path, *extra: str
) -> subprocess.CompletedProcess[str]:
    return run(
        "cmake",
        "-S",
        str(source / "c"),
        "-B",
        str(build),
        "-DEMTRACE_ENABLE_EXAMPLES=OFF",
        "-DEMTRACE_ENABLE_TESTS=OFF",
        *extra,
    )


def development_headers(source: Path) -> tuple[Path, Path]:
    include = source / "c/include"
    return (
        include / "c/include/emtrace/emtrace.h",
        include / "cxx/include/emtrace/emtrace.hpp",
    )


def assert_protected(path: Path) -> None:
    assert not path.stat().st_mode & stat.S_IWUSR


def test_build_refreshes_and_protects_headers(
    source_tree: Path, tmp_path: Path
) -> None:
    build = tmp_path / "build"
    headers = development_headers(source_tree)
    for header in headers:
        header.chmod(stat.S_IREAD | stat.S_IWRITE)

    configure(source_tree, build, f"-DPython3_EXECUTABLE={sys.executable}")
    for header in headers:
        assert_protected(header)

    run("cmake", "--build", str(build))
    before = [header.stat().st_mtime_ns for header in headers]
    run("cmake", "--build", str(build))
    assert [header.stat().st_mtime_ns for header in headers] == before

    # Replacing a generated file (as during checkout) must not bypass regeneration.
    headers[0].chmod(stat.S_IREAD | stat.S_IWRITE)
    headers[0].write_text("stale header\n", encoding="utf-8")
    run("cmake", "--build", str(build))
    assert "DO NOT MODIFY DIRECTLY!" in headers[0].read_text(encoding="utf-8")
    assert_protected(headers[0])

    common = source_tree / "c/header-generator/c/emtrace_common.h"
    with common.open("a", encoding="utf-8") as file:
        file.write("\n// generation test marker\n")
    run("cmake", "--build", str(build))
    for header in headers:
        assert "// generation test marker" in header.read_text(encoding="utf-8")
        assert_protected(header)


@pytest.mark.parametrize("cpp", [False, True])
def test_install_generates_release_headers(
    source_tree: Path, tmp_path: Path, cpp: bool
) -> None:
    build = tmp_path / "build"
    prefix = tmp_path / "prefix"
    configure(
        source_tree,
        build,
        f"-DPython3_EXECUTABLE={sys.executable}",
        f"-DEMTRACE_ENABLE_CXX={'ON' if cpp else 'OFF'}",
        f"-DCMAKE_INSTALL_PREFIX={prefix}",
    )
    # cmake --install does not run the build first.
    run("cmake", "--install", str(build))
    installed_dir = prefix / "include/emtrace"
    for development in development_headers(source_tree)[: 2 if cpp else 1]:
        installed = installed_dir / development.name
        release_text = installed.read_text(encoding="utf-8")
        development_text = development.read_text(encoding="utf-8")
        assert release_text.startswith("// SPDX-License-Identifier: Apache-2.0\n")
        assert "DO NOT MODIFY DIRECTLY!" not in release_text
        guard = "#ifndef EMTRACE_EMTRACE_H" + (
            "PP" if development.suffix == ".hpp" else ""
        )
        assert (
            release_text[release_text.index(guard) :]
            == development_text[development_text.index(guard) :]
        )
    if not cpp:
        assert not (installed_dir / "emtrace.hpp").exists()

    # Installation must use current inputs even if the build was not run again.
    common = source_tree / "c/header-generator/c/emtrace_common.h"
    with common.open("a", encoding="utf-8") as file:
        file.write("\n// install generation marker\n")
    run("cmake", "--install", str(build))
    for development in development_headers(source_tree)[: 2 if cpp else 1]:
        assert "// install generation marker" in (
            installed_dir / development.name
        ).read_text(encoding="utf-8")
        assert "// install generation marker" not in development.read_text(
            encoding="utf-8"
        )

    run("cmake", "--build", str(build), "--target", "install")
    assert (
        (installed_dir / "emtrace.h")
        .read_text(encoding="utf-8")
        .startswith("// SPDX-License-Identifier: Apache-2.0\n")
    )


def test_without_python_builds_but_install_fails(
    source_tree: Path, tmp_path: Path
) -> None:
    build = tmp_path / "build"
    result = configure(source_tree, build, "-DCMAKE_DISABLE_FIND_PACKAGE_Python3=TRUE")
    assert "will not be regenerated at build time" in " ".join(result.stderr.split())
    header = development_headers(source_tree)[0]
    header.chmod(stat.S_IREAD | stat.S_IWRITE)
    header.write_text("unchanged without Python\n", encoding="utf-8")
    run("cmake", "--build", str(build))
    assert header.read_text(encoding="utf-8") == "unchanged without Python\n"
    for header in development_headers(source_tree):
        assert_protected(header)
    result = subprocess.run(
        ["cmake", "--install", str(build), "--prefix", str(tmp_path / "prefix")],
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Python3 is required" in result.stderr
    assert not (tmp_path / "prefix").exists()


@pytest.mark.skipif(os.name == "nt", reason="DESTDIR is a Unix packaging convention")
def test_install_destdir_and_consumer(source_tree: Path, tmp_path: Path) -> None:
    build = tmp_path / "build"
    staging = tmp_path / "staging"
    configure(
        source_tree,
        build,
        f"-DPython3_EXECUTABLE={sys.executable}",
        "-DCMAKE_INSTALL_PREFIX=/opt/emtrace",
        "-DCMAKE_INSTALL_INCLUDEDIR=custom/include",
    )
    subprocess.run(
        ["cmake", "--install", str(build)],
        env={**os.environ, "DESTDIR": str(staging)},
        check=True,
        capture_output=True,
        text=True,
    )
    prefix = staging / "opt/emtrace"
    header = prefix / "custom/include/emtrace/emtrace.h"
    assert header.read_text(encoding="utf-8").startswith("// SPDX-License-Identifier:")

    consumer = tmp_path / "consumer"
    consumer.mkdir()
    (consumer / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.27)\n"
        "project(consumer C)\n"
        "find_package(emtrace CONFIG REQUIRED)\n"
        "add_executable(consumer main.c)\n"
        "target_link_libraries(consumer PRIVATE emtrace::emtrace)\n",
        encoding="utf-8",
    )
    (consumer / "main.c").write_text(
        "#include <emtrace/emtrace.h>\nint main(void) { return 0; }\n", encoding="utf-8"
    )
    consumer_build = tmp_path / "consumer-build"
    run(
        "cmake",
        "-S",
        str(consumer),
        "-B",
        str(consumer_build),
        f"-DCMAKE_PREFIX_PATH={prefix}",
    )
    run("cmake", "--build", str(consumer_build))
