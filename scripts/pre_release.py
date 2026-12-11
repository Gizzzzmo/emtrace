"""Read a component's version, check that it may be released, and tag it.

Run from the repository root, for example:

    python scripts/pre_release.py --version-file rust/Cargo.toml \
        --tag-prefix rust_v --message "emtrace Rust crate v{version}"

The version is read from `--version-file`: TOML files via `tomllib` (key from
`--version-key`, default `package.version`), Python files via `runpy` (key
default `__version__`), and everything else as the trimmed file contents. The
resolved version is printed to stdout, progress and errors go to stderr.

The tag is created and pushed only when the worktree is clean, the tag exists
neither locally nor on *origin* (an existing tag means that version was already
released, so the version has to be bumped), and, when `--dist-dir` is given, that
directory only holds artifacts of the current version.
"""

from __future__ import annotations

import argparse
import runpy
import subprocess
import sys
import tomllib
from pathlib import Path


def git(*args: str, capture: bool = False) -> subprocess.CompletedProcess[str]:
    """Run a git command, capturing its output only when asked to."""
    return subprocess.run(
        ["git", *args],
        check=False,
        capture_output=capture,
        text=True,
    )


def read_version(path: Path, key: str | None) -> str:
    """Return the version stored in *path*, read according to its file type."""
    if not path.is_file():
        raise SystemExit(f"error: {path}: no such file")

    if path.suffix == ".toml":
        data: object = tomllib.loads(path.read_text(encoding="utf-8"))
        version = str(_toml_lookup(data, key or "package.version", path))
    elif path.suffix == ".py":
        namespace = runpy.run_path(str(path))
        name = key or "__version__"
        if name not in namespace:
            raise SystemExit(f"error: {path}: does not define {name}")
        version = str(namespace[name])
    else:
        version = path.read_text(encoding="utf-8").strip()

    if not version or any(character.isspace() for character in version):
        raise SystemExit(f"error: {path}: could not read a version from it")
    return version


def _toml_lookup(data: object, key: str, path: Path) -> object:
    """Follow a dotted *key* into a decoded TOML document."""
    current = data
    for part in key.split("."):
        if not isinstance(current, dict) or part not in current:
            raise SystemExit(f"error: {path}: does not define {key}")
        current = current[part]
    return current


def check_dist(directory: Path, version: str, prefix: str = "emtrace") -> None:
    """Require *directory* to hold artifacts of *version*, and only those."""
    if not directory.is_dir():
        raise SystemExit(f"error: {directory}: no such directory")
    artifacts = sorted(directory.iterdir())
    if not artifacts:
        raise SystemExit(f"error: {directory}: no artifacts, build them first")
    foreign = [
        artifact.name
        for artifact in artifacts
        if not artifact.name.startswith(f"{prefix}-{version}")
    ]
    if foreign:
        raise SystemExit(
            f"error: {directory} holds artifacts that do not match {prefix} v{version}: "
            + ", ".join(foreign)
        )


def check_repository(tag: str) -> None:
    """Require a clean worktree and a tag name that is not taken yet."""
    status = git("status", "--porcelain", capture=True)
    if status.returncode != 0:
        raise SystemExit("error: `git status` failed")
    if status.stdout.strip():
        raise SystemExit(
            "error: worktree is dirty, commit everything before releasing:\n"
            + status.stdout.rstrip()
        )

    local = git("rev-parse", "-q", "--verify", f"refs/tags/{tag}", capture=True)
    if local.returncode == 0:
        raise SystemExit(
            f"error: tag {tag} already exists locally: that version was already released"
        )

    remote = git("ls-remote", "--tags", "origin", f"refs/tags/{tag}", capture=True)
    if remote.returncode != 0:
        raise SystemExit("error: cannot reach origin")
    if remote.stdout.strip():
        raise SystemExit(
            f"error: tag {tag} already exists on origin: that version was already released"
        )


def create_tag(tag: str, annotation: str) -> None:
    """Create the annotated *tag* and push it to origin."""
    print(f"tagging {tag}", file=sys.stderr)
    if git("tag", "-a", tag, "-m", annotation).returncode != 0:
        raise SystemExit(f"error: could not create tag {tag}")
    print(f"pushing {tag} to origin", file=sys.stderr)
    if git("push", "origin", tag).returncode != 0:
        raise SystemExit(f"error: could not push tag {tag} to origin")


def parse_args() -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--version-file",
        type=Path,
        required=True,
        help="file to read the version from (see the description)",
    )
    _ = parser.add_argument(
        "--version-key",
        help="key holding the version in a TOML or Python file",
    )
    tag_name = parser.add_mutually_exclusive_group(required=True)
    _ = tag_name.add_argument("--tag-prefix", help="prefix of the tag, e.g. rust_v")
    _ = tag_name.add_argument("--tag", help="the complete tag")
    _ = parser.add_argument(
        "--message",
        help="annotation of the tag, with {version} replaced (default: the tag)",
    )
    _ = parser.add_argument(
        "--dist-dir",
        type=Path,
        help="directory whose artifacts must all match the version",
    )
    _ = parser.add_argument(
        "--dist-prefix",
        default="emtrace",
        help="expected filename prefix of artifacts in --dist-dir (default: emtrace)",
    )
    return parser.parse_args()


def main() -> None:
    """Resolve the version, validate the release, and tag it."""
    args = parse_args()
    version: str = read_version(args.version_file, args.version_key)
    print(version, flush=True)

    if args.dist_dir is not None:
        check_dist(args.dist_dir, version, prefix=args.dist_prefix)

    tag_prefix: str = args.tag_prefix or ""
    tag: str = args.tag if args.tag is not None else tag_prefix + version
    annotation: str = (args.message if args.message is not None else tag).replace(
        "{version}", version
    )

    check_repository(tag)
    create_tag(tag, annotation)


if __name__ == "__main__":
    main()
