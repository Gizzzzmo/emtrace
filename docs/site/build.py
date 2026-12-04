"""Build helpers for the emtrace documentation site.

Two steps are needed on top of `typst compile`, neither of which typst's
(experimental) HTML export can do by itself:

* `inject-css` inserts the `<link rel="stylesheet">` tag into a rendered page;
* `landing` fills the version table of the landing page template from the
  versioned document directories of a site checkout.

Both are driven by the `render_docs` and `publish_docs` recipes in the justfile.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REPO_URL = "https://github.com/Gizzzzmo/emtrace"
VERSIONS_MARKER = "<!-- VERSIONS -->"
STYLESHEET_LINK = '<link rel="stylesheet" href="{}">'

#: A released document set: its version tuple and its directory name (`docs_v...`).
VersionDir = tuple[tuple[int, int, int], str]

_VERSION_DIR_RE = re.compile(r"^docs_v(\d+)\.(\d+)\.(\d+)$")


def inject_css(html_path: Path, href: str) -> None:
    """Insert a stylesheet link into the `<head>` of *html_path*, in place."""
    html = html_path.read_text(encoding="utf-8")
    if STYLESHEET_LINK.format(href) in html:
        return
    head_end = html.find("</head>")
    if head_end < 0:
        raise SystemExit(f"{html_path}: no </head> to insert the stylesheet into")
    html = html[:head_end] + STYLESHEET_LINK.format(href) + html[head_end:]
    _ = html_path.write_text(html, encoding="utf-8")


def version_dirs(docs_dir: Path) -> list[VersionDir]:
    """Return the released document directories under *docs_dir*, newest first."""
    versions: list[VersionDir] = []
    if not docs_dir.is_dir():
        return versions
    for entry in docs_dir.iterdir():
        match = _VERSION_DIR_RE.match(entry.name)
        if match is None or not (entry / "index.html").is_file():
            continue
        semver = (int(match[1]), int(match[2]), int(match[3]))
        versions.append((semver, entry.name))
    return sorted(versions, reverse=True)


def versions_table(docs_dir: Path) -> str:
    """Build the HTML table listing every released document set."""
    rows: list[str] = []
    for index, (semver, name) in enumerate(version_dirs(docs_dir)):
        label = ".".join(str(part) for part in semver)
        latest = ' <span class="latest">latest</span>' if index == 0 else ""
        rows.append(
            "        <tr>\n"
            f"          <td>{label}{latest}</td>\n"
            "          <td>\n"
            f'            <a href="docs/{name}/">HTML</a>\n'
            f'            · <a href="docs/{name}/trace_format.md">Markdown</a>\n'
            f'            · <a href="docs/{name}/trace_format.pdf">PDF</a>\n'
            "          </td>\n"
            f'          <td><a href="{REPO_URL}/releases/tag/{name}">{name}</a></td>\n'
            "        </tr>"
        )
    if not rows:
        return "      <p>Nothing published yet.</p>"
    return "\n".join(
        [
            '      <table class="versions">',
            "        <thead>",
            "          <tr><th>Version</th><th>Documents</th><th>Release</th></tr>",
            "        </thead>",
            "        <tbody>",
            *rows,
            "        </tbody>",
            "      </table>",
        ]
    )


def build_landing(template: Path, site_dir: Path, out: Path) -> None:
    """Fill the landing page *template* for the site checkout *site_dir*."""
    html = template.read_text(encoding="utf-8")
    if VERSIONS_MARKER not in html:
        raise SystemExit(f"{template}: missing {VERSIONS_MARKER!r} marker")
    html = html.replace(VERSIONS_MARKER, versions_table(site_dir / "docs"))
    _ = out.write_text(html, encoding="utf-8")


def main() -> None:
    """Dispatch to the requested build step."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    inject = commands.add_parser("inject-css", help="insert a stylesheet link")
    _ = inject.add_argument("html", type=Path, help="page to modify in place")
    _ = inject.add_argument("href", help="stylesheet href, as seen from the page")

    landing = commands.add_parser("landing", help="generate the landing page")
    _ = landing.add_argument("template", type=Path)
    _ = landing.add_argument("site", type=Path, help="site checkout with a docs/ dir")
    _ = landing.add_argument("out", type=Path)

    args = parser.parse_args()
    if args.command == "inject-css":
        inject_css(args.html, args.href)
    else:
        build_landing(args.template, args.site, args.out)


if __name__ == "__main__":
    main()
