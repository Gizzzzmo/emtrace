"""The ``version`` command: package versions plus the commit it was built from."""

from __future__ import annotations

from typing import Any

import emtrace_core

from .. import provenance


def version_text() -> str:
    """The full ``version`` output; also shown by the top-level ``--version`` flag."""
    return (
        f"emtrace {provenance.__version__}\n"
        f"emtrace-core:     {emtrace_core.__version__}\n"
        f"commit:           {provenance.build_commit()}"
    )


def cmd_version(args: Any) -> int:
    """Print the emtrace version, emtrace-core version, and build commit."""
    _ = args  # no options; present for the uniform subcommand dispatch signature
    print(version_text())
    return 0
