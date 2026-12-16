from __future__ import annotations

import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import pre_release  # noqa: E402
import publish_headers  # noqa: E402

CLANG_FORMAT_CONFIG = ROOT / "c" / ".clang-format"
BUILD_MACRO_SCRIPT = ROOT / "c" / "header-generator" / "build_macro.py"


def test_check_license_year(tmp_path: Path) -> None:
    license_path = tmp_path / "LICENSE"
    _ = license_path.write_text("Copyright 2026 Jonas Beyer\n", encoding="utf-8")

    publish_headers.check_license_year(license_path, current_year=2026)

    with pytest.raises(
        SystemExit, match="copyright year is 2026, but the current year is 2027"
    ):
        publish_headers.check_license_year(license_path, current_year=2027)

    _ = license_path.write_text("No copyright notice\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="could not find a Copyright YEAR notice"):
        publish_headers.check_license_year(license_path, current_year=2026)


def test_parse_previous_tag_filters_non_header_tags_and_sorts_semver() -> None:
    ls_remote = "\n".join(
        [
            "32573bb7004a2b4cf900df489728f708cd742cde\trefs/tags/c_v0.3.0",
            "b515d1395b529674afd7e115eafd3ebba5723a6c\trefs/tags/c_v0.4.0",
            "3d2eb4124034f342527ec08947fca06363eca7e1\trefs/tags/c_v0.4.0^{}",
            "e2634938e3fa08a8f98be843584e44ac65bc114e\trefs/tags/c_v0.5.0",
            "180c64dcadf178698179557b235b5e5b93b3aa2d\trefs/tags/c_v0.5.0^{}",
            "a6e8d8f4c8ab6f71e59dc4623c2d200cbd25bc80\trefs/tags/docs_v0.1.0",
            "66d40c2923834186476bedbe60ee23088fcba54c\trefs/tags/parser_v0.4.0",
            "32573bb7004a2b4cf900df489728f708cd742cde\trefs/tags/rust_v0.3.0",
        ]
    )

    assert publish_headers.parse_previous_tag(ls_remote, (0, 6, 0)) == "c_v0.5.0"
    assert publish_headers.parse_previous_tag(ls_remote, (0, 5, 0)) == "c_v0.4.0"
    assert publish_headers.parse_previous_tag(ls_remote, (0, 4, 1)) == "c_v0.4.0"
    assert publish_headers.parse_previous_tag(ls_remote, (0, 4, 0)) == "c_v0.3.0"
    assert publish_headers.parse_previous_tag(ls_remote, (0, 3, 0)) is None

    semver_order = "\n".join(
        [
            "aaa\trefs/tags/c_v0.9.0",
            "bbb\trefs/tags/c_v0.10.0",
            "ccc\trefs/tags/c_v0.10.0^{}",
        ]
    )
    assert publish_headers.parse_previous_tag(semver_order, (0, 11, 0)) == "c_v0.10.0"

    docs_only = "aaa\trefs/tags/docs_v0.9.0\n"
    assert publish_headers.parse_previous_tag(docs_only, (0, 1, 0)) is None


def test_load_changelog_validates_presence_and_content(tmp_path: Path) -> None:
    missing = tmp_path / "changelog-v0.6.0.md"
    with pytest.raises(SystemExit) as exc_missing:
        _ = publish_headers.load_changelog(missing, "c_v0.5.0")
    assert "not found" in str(exc_missing.value)
    assert "git log c_v0.5.0..HEAD -- c/" in str(exc_missing.value)

    empty = tmp_path / "changelog-v0.6.0.md"
    _ = empty.write_text("   \n\n  ", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_empty:
        _ = publish_headers.load_changelog(empty, None)
    assert "is empty" in str(exc_empty.value)

    _ = empty.write_text(
        "\n- Added packet headers\n- Fixed COBS framing\n\n", encoding="utf-8"
    )
    assert publish_headers.load_changelog(empty, "c_v0.5.0") == (
        "- Added packet headers\n- Fixed COBS framing"
    )


def test_compose_release_notes() -> None:
    notes = publish_headers.compose_release_notes(
        "- Added packet headers\n",
        "https://github.com/Gizzzzmo/emtrace",
        "c_v0.5.0",
        "c_v0.6.0",
    )
    assert notes == (
        "- Added packet headers\n\n"
        "**Full Changelog**: https://github.com/Gizzzzmo/emtrace/compare/c_v0.5.0...c_v0.6.0"
    )

    first_notes = publish_headers.compose_release_notes(
        "- Initial release",
        "https://github.com/Gizzzzmo/emtrace",
        None,
        "c_v0.1.0",
    )
    assert first_notes == "- Initial release"


@pytest.mark.parametrize(
    ("extra_args", "checked_in", "guard", "filename"),
    [
        ([], publish_headers.CHECKED_IN_C_HEADER, "EMTRACE_EMTRACE_H", "emtrace.h"),
        (
            ["--cpp"],
            publish_headers.CHECKED_IN_CPP_HEADER,
            "EMTRACE_EMTRACE_HPP",
            "emtrace.hpp",
        ),
    ],
)
def test_build_macro_release_mode(
    tmp_path: Path,
    extra_args: list[str],
    checked_in: Path,
    guard: str,
    filename: str,
) -> None:
    out = tmp_path / filename
    res = subprocess.run(
        [
            sys.executable,
            str(BUILD_MACRO_SCRIPT),
            "--release",
            *extra_args,
            str(out),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stderr

    text = out.read_text(encoding="utf-8")
    assert text.startswith("// SPDX-License-Identifier: Apache-2.0\n// Copyright ")
    assert "Licensed under the Apache License, Version 2.0" in text
    assert "DO NOT MODIFY DIRECTLY!" not in text
    assert "Script arguments were:" not in text

    publish_headers.verify_release_header(out, checked_in, guard)

    fmt = subprocess.run(
        [
            "clang-format",
            f"--style=file:{CLANG_FORMAT_CONFIG}",
            "--dry-run",
            "-Werror",
            str(out),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert fmt.returncode == 0, fmt.stderr


def test_stage_release_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Packaging must not need a compiler or inherit a redirected install root.
    monkeypatch.setenv("CC", "emtrace-nonexistent-c-compiler")
    monkeypatch.setenv("CXX", "emtrace-nonexistent-cxx-compiler")
    monkeypatch.setenv("DESTDIR", str(tmp_path / "unexpected-destdir"))
    monkeypatch.setenv("CMAKE_INSTALL_MODE", "ABS_SYMLINK")
    originals = [
        publish_headers.CHECKED_IN_C_HEADER,
        publish_headers.CHECKED_IN_CPP_HEADER,
    ]
    before = [
        (header.read_bytes(), header.stat().st_mtime_ns, header.stat().st_mode)
        for header in originals
    ]
    version = pre_release.read_version(publish_headers.VERSION_FILE, None)
    staged = publish_headers.stage_release_artifacts(tmp_path, version)
    assert [
        (header.read_bytes(), header.stat().st_mtime_ns, header.stat().st_mode)
        for header in originals
    ] == before
    assert not (tmp_path / "unexpected-destdir").exists()
    cache = (tmp_path / "cmake-build/CMakeCache.txt").read_text(encoding="utf-8")
    assert "CMAKE_C_COMPILER:FILEPATH=" not in cache
    assert "CMAKE_CXX_COMPILER:FILEPATH=" not in cache

    prefix = f"emtrace-c-{version}"
    expected_files = {
        f"{prefix}/LICENSE",
        f"{prefix}/include/emtrace/emtrace.h",
        f"{prefix}/include/emtrace/emtrace.hpp",
    }

    with tarfile.open(staged.tarball, "r:gz") as tar:
        tar_files = {m.name for m in tar.getmembers() if m.isfile()}
        assert tar_files == expected_files
        lic_member = tar.extractfile(f"{prefix}/LICENSE")
        assert lic_member is not None
        assert lic_member.read() == publish_headers.LICENSE_FILE.read_bytes()
        h_member = tar.extractfile(f"{prefix}/include/emtrace/emtrace.h")
        assert h_member is not None
        assert h_member.read() == staged.c_header.read_bytes()

    with zipfile.ZipFile(staged.zipfile, "r") as zf:
        assert set(zf.namelist()) == expected_files
        assert zf.read(f"{prefix}/LICENSE") == publish_headers.LICENSE_FILE.read_bytes()
        assert (
            zf.read(f"{prefix}/include/emtrace/emtrace.hpp")
            == staged.cpp_header.read_bytes()
        )

    cmake_prefix = f"emtrace-c-cmake-{version}"
    cmake_files = {
        f"{cmake_prefix}/LICENSE",
        f"{cmake_prefix}/include/emtrace/emtrace.h",
        f"{cmake_prefix}/include/emtrace/emtrace.hpp",
        f"{cmake_prefix}/lib/cmake/emtrace/emtrace-config.cmake",
        f"{cmake_prefix}/lib/cmake/emtrace/emtrace-config-version.cmake",
    }
    expected_content = {
        "LICENSE": publish_headers.LICENSE_FILE.read_bytes(),
        "include/emtrace/emtrace.h": staged.c_header.read_bytes(),
        "include/emtrace/emtrace.hpp": staged.cpp_header.read_bytes(),
    }
    with tarfile.open(staged.cmake_tarball, "r:gz") as tar:
        assert {
            member.name for member in tar.getmembers() if member.isfile()
        } == cmake_files
        for path, content in expected_content.items():
            member = tar.extractfile(f"{cmake_prefix}/{path}")
            assert member is not None
            assert member.read() == content

    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(staged.cmake_zipfile, "r") as zf:
        assert set(zf.namelist()) == cmake_files
        for path, content in expected_content.items():
            assert zf.read(f"{cmake_prefix}/{path}") == content
        zf.extractall(extracted)

    # The relocatable package can be found with a version requirement even by a
    # consumer that has no compiler installed.
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    _ = (consumer / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.27)\n"
        "project(consumer NONE)\n"
        f"find_package(emtrace {version} EXACT CONFIG REQUIRED)\n"
        "get_target_property(include_dirs emtrace::emtrace INTERFACE_INCLUDE_DIRECTORIES)\n"
        "list(GET include_dirs 0 dir)\n"
        'if(NOT EXISTS "${dir}/emtrace/emtrace.h" OR NOT EXISTS "${dir}/emtrace/emtrace.hpp")\n'
        '  message(FATAL_ERROR "Missing installed headers in ${dir}")\n'
        "endif()\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [
            "cmake",
            "-S",
            str(consumer),
            "-B",
            str(tmp_path / "consumer-build"),
            f"-DCMAKE_PREFIX_PATH={extracted / cmake_prefix}",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_stage_release_rejects_stale_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stale = tmp_path / "stale.h"
    original = publish_headers.CHECKED_IN_C_HEADER.read_text(encoding="utf-8")
    _ = stale.write_text(original + "// stale\n", encoding="utf-8")
    monkeypatch.setattr(publish_headers, "CHECKED_IN_C_HEADER", stale)
    version = pre_release.read_version(publish_headers.VERSION_FILE, None)
    with pytest.raises(SystemExit, match="body differs from checked-in"):
        _ = publish_headers.stage_release_artifacts(tmp_path, version)
    assert stale.read_text(encoding="utf-8") == original + "// stale\n"


def _noop_check_repository(_tag: str) -> None:
    pass


def _prev_tag_0_4_0(_version: publish_headers.SemVer) -> str | None:
    return "c_v0.4.0"


def _fake_repo_url() -> str:
    return "https://github.com/Gizzzzmo/emtrace"


def test_main_aborts_before_tagging_when_user_declines(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    version = pre_release.read_version(publish_headers.VERSION_FILE, None)
    changelog = tmp_path / f"changelog-v{version}.md"
    _ = changelog.write_text("- Test changelog entry\n", encoding="utf-8")

    def decline(_prompt: str = "") -> str:
        return "n"

    monkeypatch.setattr(publish_headers, "CHANGELOG_DIR", tmp_path)
    monkeypatch.setattr(pre_release, "check_repository", _noop_check_repository)
    monkeypatch.setattr(publish_headers, "find_previous_tag", _prev_tag_0_4_0)
    monkeypatch.setattr(publish_headers, "get_repo_url", _fake_repo_url)
    monkeypatch.setattr("builtins.input", decline)

    tag_called = False

    def fail_if_tagged(_tag: str, _annotation: str) -> None:
        nonlocal tag_called
        tag_called = True

    monkeypatch.setattr(pre_release, "create_tag", fail_if_tagged)

    with pytest.raises(SystemExit) as exc:
        publish_headers.main([])

    assert str(exc.value) == "Aborted."
    assert not tag_called

    captured = capsys.readouterr()
    assert "- Test changelog entry" in captured.out
    assert f"compare/c_v0.4.0...c_v{version}" in captured.out


def test_main_does_not_tag_if_cmake_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    version = pre_release.read_version(publish_headers.VERSION_FILE, None)
    _ = (tmp_path / f"changelog-v{version}.md").write_text("- Test\n", encoding="utf-8")
    monkeypatch.setattr(publish_headers, "CHANGELOG_DIR", tmp_path)
    monkeypatch.setattr(pre_release, "check_repository", _noop_check_repository)
    monkeypatch.setattr(publish_headers, "find_previous_tag", _prev_tag_0_4_0)
    monkeypatch.setattr(publish_headers, "get_repo_url", _fake_repo_url)

    def confirm(_prompt: str) -> str:
        return "y"

    monkeypatch.setattr("builtins.input", confirm)

    tags: list[str] = []

    def record_tag(tag: str, _message: str) -> None:
        tags.append(tag)

    monkeypatch.setattr(pre_release, "create_tag", record_tag)

    def fail_cmake(cmd: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        assert cmd[0] == "cmake"
        return subprocess.CompletedProcess(cmd, 1, "", "configure failed")

    monkeypatch.setattr(subprocess, "run", fail_cmake)
    with pytest.raises(SystemExit, match="CMake configure failed: configure failed"):
        publish_headers.main([])
    assert not tags


def test_main_publishes_staged_release_on_confirmation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    version = pre_release.read_version(publish_headers.VERSION_FILE, None)
    changelog = tmp_path / f"changelog-v{version}.md"
    _ = changelog.write_text(
        "## Highlights\n\n- Added packet headers\n", encoding="utf-8"
    )

    def confirm(_prompt: str = "") -> str:
        return "y"

    monkeypatch.setattr(publish_headers, "CHANGELOG_DIR", tmp_path)
    monkeypatch.setattr(pre_release, "check_repository", _noop_check_repository)
    monkeypatch.setattr(publish_headers, "find_previous_tag", _prev_tag_0_4_0)
    monkeypatch.setattr(publish_headers, "get_repo_url", _fake_repo_url)
    monkeypatch.setattr("builtins.input", confirm)

    created_tags: list[tuple[str, str]] = []

    def record_tag(tag: str, annotation: str) -> None:
        created_tags.append((tag, annotation))

    monkeypatch.setattr(pre_release, "create_tag", record_tag)

    real_run = subprocess.run
    gh_calls: list[list[str]] = []
    captured_notes: list[str] = []
    captured_c_header_starts: list[str] = []
    captured_cpp_header_starts: list[str] = []

    def fake_run(
        cmd: list[str],
        *args: Any,
        **kwargs: Any,
    ) -> subprocess.CompletedProcess[Any]:
        if cmd and cmd[0] == "gh":
            gh_calls.append(cmd)
            notes_idx = cmd.index("--notes-file") + 1
            captured_notes.append(Path(cmd[notes_idx]).read_text(encoding="utf-8"))
            c_hdr = next(Path(a) for a in cmd if a.endswith("emtrace.h"))
            cpp_hdr = next(Path(a) for a in cmd if a.endswith("emtrace.hpp"))
            captured_c_header_starts.append(c_hdr.read_text(encoding="utf-8")[:40])
            captured_cpp_header_starts.append(cpp_hdr.read_text(encoding="utf-8")[:40])
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", fake_run)

    publish_headers.main(["--draft"])

    expected_tag = f"c_v{version}"
    assert created_tags == [(expected_tag, f"C/C++ headers v{version}")]
    assert len(gh_calls) == 1
    gh_cmd = gh_calls[0]
    assert "--generate-notes" not in gh_cmd
    assert "--verify-tag" in gh_cmd
    assert "--draft" in gh_cmd
    for name in (
        f"emtrace-c-{version}.tar.gz",
        f"emtrace-c-{version}.zip",
        f"emtrace-c-cmake-{version}.tar.gz",
        f"emtrace-c-cmake-{version}.zip",
    ):
        assert any(Path(arg).name == name for arg in gh_cmd)
    assert str(publish_headers.CHECKED_IN_C_HEADER) not in gh_cmd
    assert str(publish_headers.CHECKED_IN_CPP_HEADER) not in gh_cmd
    assert captured_c_header_starts == ["// SPDX-License-Identifier: Apache-2.0\n/"]
    assert captured_cpp_header_starts == ["// SPDX-License-Identifier: Apache-2.0\n/"]
    assert captured_notes == [
        "## Highlights\n\n- Added packet headers\n\n"
        f"**Full Changelog**: https://github.com/Gizzzzmo/emtrace/compare/c_v0.4.0...{expected_tag}\n"
    ]
