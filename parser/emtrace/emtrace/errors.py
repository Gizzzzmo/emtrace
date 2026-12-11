"""Error and report types for the emtrace library.

Core diagnostic types (:class:`Issue`, :class:`Report`, :data:`Severity`) are
re-exported from :mod:`emtrace_core.errors`. Executable-editing exceptions are
defined here.
"""

from __future__ import annotations

from emtrace_core.errors import Issue, Report, Severity

__all__ = [
    "ExeError",
    "Issue",
    "NotSupportedError",
    "Report",
    "SectionNotFoundError",
    "Severity",
]


class ExeError(Exception):
    """Raised when a file cannot be edited as a supported executable."""


class SectionNotFoundError(ExeError):
    """Raised when the requested section does not exist in the image."""


class NotSupportedError(ExeError):
    """Raised when an operation is not supported for the image or format."""
