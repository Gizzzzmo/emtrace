"""Stage, confirm, tag, and publish a GitHub release of the C and C++ headers.

Run from the repository root (normally via `just publish_headers`):

    python scripts/publish_headers.py [--draft] [...]

Unrecognized arguments are forwarded to `gh release create`.

Before creating or pushing the git tag, this script validates the repository
state, locates the previous `c_v*` tag on *origin*, loads the release changelog
from `c/build/changelog-v<version>.md`, previews the complete release notes
(including the compare link against the previous headers tag), asks for
interactive confirmation, and stages/verifies the release-mode headers (with
copyright and Apache 2.0 license headers instead of the local auto-generated
warning).

The headers are installed by CMake from an isolated source copy. Both header-only
and CMake-package tar.gz and zip archives are published alongside the individual
headers. CMake, a build tool, and Python are required; a C/C++ compiler is not.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pre_release

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "c" / "VERSION"
LICENSE_FILE = ROOT / "LICENSE"
CHECKED_IN_C_HEADER = ROOT / "c" / "include" / "c" / "include" / "emtrace" / "emtrace.h"
CHECKED_IN_CPP_HEADER = (
    ROOT / "c" / "include" / "cxx" / "include" / "emtrace" / "emtrace.hpp"
)
CHANGELOG_DIR = ROOT / "c" / "build"

TAG_PREFIX = "c_v"
SemVer = tuple[int, int, int]

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_COPYRIGHT_YEAR_RE = re.compile(r"^\s*Copyright\s+(\d{4})\b", re.MULTILINE)


@dataclass(frozen=True)
class StagedRelease:
    """Paths to the staged artifacts ready for `gh release create`."""

    tarball: Path
    zipfile: Path
    cmake_tarball: Path
    cmake_zipfile: Path
    c_header: Path
    cpp_header: Path


def parse_semver(version: str) -> SemVer:
    """Parse a strict `MAJOR.MINOR.PATCH` version string."""
    match = _SEMVER_RE.match(version)
    if match is None:
        raise SystemExit(f"error: expected MAJOR.MINOR.PATCH version, got {version!r}")
    return (int(match[1]), int(match[2]), int(match[3]))


def check_license_year(license_path: Path, current_year: int | None = None) -> None:
    """Require the copyright year in *license_path* to match the current year."""
    if current_year is None:
        current_year = datetime.date.today().year

    license_text = license_path.read_text(encoding="utf-8")
    match = _COPYRIGHT_YEAR_RE.search(license_text)
    if match is None:
        raise SystemExit(
            f"error: {license_path}: could not find a Copyright YEAR notice"
        )

    license_year = int(match[1])
    if license_year != current_year:
        raise SystemExit(
            f"error: {license_path}: copyright year is {license_year}, but the current year is "
            f"{current_year}; update the copyright year before publishing headers"
        )


def parse_previous_tag(
    ls_remote_output: str,
    current_version: SemVer,
    tag_prefix: str = TAG_PREFIX,
) -> str | None:
    """Return the highest `<tag_prefix>X.Y.Z` tag strictly older than *current_version*."""
    pattern = re.compile(rf"^refs/tags/({re.escape(tag_prefix)}(\d+)\.(\d+)\.(\d+))$")
    candidates: list[tuple[SemVer, str]] = []
    for line in ls_remote_output.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        ref = parts[1].strip()
        if ref.endswith("^{}"):
            continue
        match = pattern.match(ref)
        if match is None:
            continue
        semver: SemVer = (int(match[2]), int(match[3]), int(match[4]))
        if semver < current_version:
            candidates.append((semver, match[1]))
    if not candidates:
        return None
    return max(candidates)[1]


def find_previous_tag(current_version: SemVer) -> str | None:
    """Query *origin* for the previous C/C++ headers release tag."""
    remote = pre_release.git(
        "ls-remote", "--tags", "origin", f"refs/tags/{TAG_PREFIX}*", capture=True
    )
    if remote.returncode != 0:
        raise SystemExit("error: cannot list tags on origin")
    return parse_previous_tag(remote.stdout, current_version)


def load_changelog(changelog_path: Path, prev_tag: str | None) -> str:
    """Read and validate the changelog markdown file, failing if missing or empty."""
    display_path = (
        changelog_path.relative_to(ROOT)
        if changelog_path.is_relative_to(ROOT)
        else changelog_path
    )
    hint = f"\nHint: git log {prev_tag}..HEAD -- c/" if prev_tag is not None else ""
    if not changelog_path.is_file():
        raise SystemExit(
            f"error: changelog file {display_path} not found\n"
            f"Write the release changelog there before running `just publish_headers`.{hint}"
        )
    content = changelog_path.read_text(encoding="utf-8").strip()
    if not content:
        raise SystemExit(
            f"error: changelog file {display_path} is empty\n"
            f"Write the release changelog there before running `just publish_headers`.{hint}"
        )
    return content


def get_repo_url() -> str:
    """Return the repository's canonical HTTPS URL via `gh`."""
    result = subprocess.run(
        ["gh", "repo", "view", "--json", "url", "--jq", ".url"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        detail = result.stderr.strip() or "gh repo view returned empty output"
        raise SystemExit(f"error: could not determine GitHub repository URL: {detail}")
    return result.stdout.strip().rstrip("/")


def compose_release_notes(
    changelog: str,
    repo_url: str,
    prev_tag: str | None,
    tag: str,
) -> str:
    """Combine the textual changelog with a compare link against *prev_tag*."""
    body = changelog.strip()
    if prev_tag is None:
        return body
    return f"{body}\n\n**Full Changelog**: {repo_url}/compare/{prev_tag}...{tag}"


def confirm_release(
    title: str,
    tag: str,
    changelog_path: Path,
    prev_tag: str | None,
    release_notes: str,
    gh_args: list[str],
) -> bool:
    """Echo the release metadata and notes, and ask for explicit confirmation."""
    display_path = (
        changelog_path.relative_to(ROOT)
        if changelog_path.is_relative_to(ROOT)
        else changelog_path
    )
    print(f"Release:   {title}")
    print(f"Tag:       {tag}")
    print(f"Changelog: {display_path}")
    if prev_tag is not None:
        print(f"Compare:   {prev_tag} -> {tag}")
    else:
        print("Compare:   (first C/C++ headers release)")
    if gh_args:
        print(f"gh args:   {' '.join(gh_args)}")
    print()
    print("--- Release notes ---")
    print(release_notes)
    print("---------------------")
    print()

    try:
        answer = input(f"Create tag {tag} and publish GitHub release? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer.strip().lower() in {"y", "yes"}


def _run_cmake(args: list[str], step: str) -> None:
    """Keep inherited install settings from redirecting or symlinking artifacts."""
    env = os.environ.copy()
    _ = env.pop("DESTDIR", None)
    _ = env.pop("CMAKE_INSTALL_MODE", None)
    try:
        result = subprocess.run(
            ["cmake", *args],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
    except OSError as exc:
        raise SystemExit(f"error: could not run CMake for {step}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise SystemExit(f"error: CMake {step} failed: {detail}")


def verify_release_header(
    release_header: Path,
    checked_in_header: Path,
    guard: str,
) -> None:
    """Ensure *release_header* differs from *checked_in_header* only in its preamble."""
    release_text = release_header.read_text(encoding="utf-8")
    checked_in_text = checked_in_header.read_text(encoding="utf-8")

    if not release_text.startswith("// SPDX-License-Identifier: Apache-2.0\n"):
        raise SystemExit(f"error: {release_header}: missing SPDX license header")
    if "DO NOT MODIFY DIRECTLY!" in release_text:
        raise SystemExit(
            f"error: {release_header}: still contains auto-generated warning"
        )

    marker = f"#ifndef {guard}\n"
    rel_idx = release_text.find(marker)
    chk_idx = checked_in_text.find(marker)
    if rel_idx < 0 or chk_idx < 0:
        raise SystemExit(f"error: could not locate {marker.strip()!r} in header")
    if release_text[rel_idx:] != checked_in_text[chk_idx:]:
        raise SystemExit(
            f"error: {release_header} body differs from checked-in {checked_in_header}"
        )


def _archive_directory(stage_dir: Path) -> tuple[Path, Path]:
    """Create tar.gz and zip archives with *stage_dir* as their top-level directory."""
    archive_name = stage_dir.name
    tarball_path = stage_dir.parent / f"{archive_name}.tar.gz"
    with tarfile.open(tarball_path, "w:gz") as tar:
        tar.add(stage_dir, arcname=archive_name)

    zip_path = stage_dir.parent / f"{archive_name}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(stage_dir.rglob("*")):
            if path.is_file():
                zf.write(path, arcname=path.relative_to(stage_dir.parent).as_posix())
    return tarball_path, zip_path


def stage_release_artifacts(work_dir: Path, version: str) -> StagedRelease:
    """Install release headers using CMake and assemble both archive variants."""
    if pre_release.read_version(VERSION_FILE, None) != version:
        raise SystemExit(
            f"error: requested release version {version} does not match {VERSION_FILE}"
        )
    work_dir = work_dir.resolve()
    source = work_dir / "source"
    source.mkdir()
    # CMake's build target refreshes generated headers. Work on a copy so a stale
    # checkout is detected by verification rather than silently modified.
    _ = shutil.copytree(
        ROOT / "c",
        source / "c",
        ignore=shutil.ignore_patterns("build", "__pycache__"),
        symlinks=True,
    )
    _ = shutil.copy2(LICENSE_FILE, source / "LICENSE")

    build_dir = work_dir / "cmake-build"
    cmake_stage = work_dir / f"emtrace-c-cmake-{version}"
    _run_cmake(
        [
            "-S",
            str(source / "c"),
            "-B",
            str(build_dir),
            "-DEMTRACE_ENABLE_EXAMPLES=OFF",
            "-DEMTRACE_ENABLE_TESTS=OFF",
            "-DEMTRACE_ENABLE_CXX=ON",
            f"-DPython3_EXECUTABLE={sys.executable}",
            f"-DCMAKE_INSTALL_PREFIX={cmake_stage}",
            "-DCMAKE_INSTALL_INCLUDEDIR=include",
            "-DCMAKE_INSTALL_LIBDIR=lib",
        ],
        "configure",
    )
    _run_cmake(["--build", str(build_dir), "--target", "install"], "install")

    installed_include = cmake_stage / "include" / "emtrace"
    for name in ("emtrace-config.cmake", "emtrace-config-version.cmake"):
        if not (cmake_stage / "lib" / "cmake" / "emtrace" / name).is_file():
            raise SystemExit(f"error: CMake install did not produce {name}")
    verify_release_header(
        installed_include / "emtrace.h", CHECKED_IN_C_HEADER, "EMTRACE_EMTRACE_H"
    )
    verify_release_header(
        installed_include / "emtrace.hpp", CHECKED_IN_CPP_HEADER, "EMTRACE_EMTRACE_HPP"
    )

    _ = shutil.copy2(LICENSE_FILE, cmake_stage / "LICENSE")
    stage_dir = work_dir / f"emtrace-c-{version}"
    stage_dir.mkdir()
    _ = shutil.copytree(cmake_stage / "include", stage_dir / "include")
    _ = shutil.copy2(LICENSE_FILE, stage_dir / "LICENSE")
    c_header = stage_dir / "include" / "emtrace" / "emtrace.h"
    cpp_header = stage_dir / "include" / "emtrace" / "emtrace.hpp"

    tarball_path, zip_path = _archive_directory(stage_dir)
    cmake_tarball_path, cmake_zip_path = _archive_directory(cmake_stage)

    return StagedRelease(
        tarball=tarball_path,
        zipfile=zip_path,
        cmake_tarball=cmake_tarball_path,
        cmake_zipfile=cmake_zip_path,
        c_header=c_header,
        cpp_header=cpp_header,
    )


def parse_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    """Parse CLI arguments, returning known args and extra flags for `gh release create`."""
    parser = argparse.ArgumentParser(description=__doc__)
    args, gh_args = parser.parse_known_args(argv)
    if gh_args and gh_args[0] == "--":
        gh_args = gh_args[1:]
    return args, gh_args


def main(argv: list[str] | None = None) -> None:
    """Run preflight checks, confirm release notes, stage artifacts, tag, and publish."""
    _, gh_args = parse_args(argv)

    version = pre_release.read_version(VERSION_FILE, None)
    semver = parse_semver(version)
    tag = f"{TAG_PREFIX}{version}"
    title = f"C/C++ headers v{version}"

    check_license_year(LICENSE_FILE)
    pre_release.check_repository(tag)
    prev_tag = find_previous_tag(semver)

    changelog_path = CHANGELOG_DIR / f"changelog-v{version}.md"
    changelog = load_changelog(changelog_path, prev_tag)
    repo_url = get_repo_url()
    release_notes = compose_release_notes(changelog, repo_url, prev_tag, tag)

    if not confirm_release(
        title, tag, changelog_path, prev_tag, release_notes, gh_args
    ):
        raise SystemExit("Aborted.")

    with tempfile.TemporaryDirectory() as tmp:
        work_dir = Path(tmp)
        staged = stage_release_artifacts(work_dir, version)
        notes_path = work_dir / "release-notes.md"
        _ = notes_path.write_text(release_notes + "\n", encoding="utf-8")

        pre_release.create_tag(tag, title)

        cmd = [
            "gh",
            "release",
            "create",
            tag,
            "--verify-tag",
            "--title",
            title,
            "--notes-file",
            str(notes_path),
            str(staged.tarball),
            str(staged.zipfile),
            str(staged.cmake_tarball),
            str(staged.cmake_zipfile),
            str(staged.c_header),
            str(staged.cpp_header),
            *gh_args,
        ]
        result = subprocess.run(cmd, check=False)
        if result.returncode != 0:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
