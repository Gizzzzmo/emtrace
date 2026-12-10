"""Sole adapter for the optional ``lief`` dependency.

``lief`` is a default install dependency of the ``emtrace`` package, but the
library also works without it: anything that does not need to parse an
executable (raw ``binary`` and ``json`` inputs, record-level helpers) keeps
working, while executable-based operations report a clear "lief is not
installed" issue instead of failing at import time.

This module is the only place that touches ``lief`` availability:

- ``HAS_LIEF`` tells callers whether the dependency is present.
- ``parse_binary()`` / ``find_section_bytes()`` are defined exactly once
  (typing-only imports under ``TYPE_CHECKING`` keep type checkers happy
  without requiring the package at runtime).
- :func:`lief_missing_error` builds the standard issue message so every
  command refuses identically.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import lief as _lief
except ImportError:
    _lief = None  # type: ignore[assignment]

#: Whether the optional ``lief`` dependency is installed.
HAS_LIEF: bool = _lief is not None


def lief_missing_error(operation: str) -> str:
    """The standard message for refusing *operation* without lief installed."""
    return (
        f"{operation} requires the 'lief' package, which is not installed "
        f"(install the default 'emtrace' dependencies to enable it)"
    )


def parse_binary(kind: str, path: Path) -> Any | None:
    """Parse *path* as a binary of *kind* (Tier 1: ``None`` when unavailable).

    *kind* is one of ``"exe"``, ``"elf"``, ``"pe"``, ``"macho"`` or ``"oat"``.
    Returns ``None`` when lief is not installed, when the file is not of the
    requested kind, or when parsing fails.
    """
    if _lief is None:
        return None
    if kind == "exe":
        return _lief.parse(path)
    if kind == "elf":
        return _lief.ELF.parse(path)
    if kind == "pe":
        return _lief.PE.parse(path)
    if kind == "macho":
        return _lief.parse(path) if _lief.is_macho(path) else None
    if kind == "oat":
        return _lief.OAT.parse(path)
    raise ValueError(f"unknown binary kind: {kind!r}")


def find_section_bytes(
    trace_info_file: Path, section_name: str, parse: Callable[[Path], Any | None]
) -> bytes | None:
    """Extract section bytes via *parse* (Tier 1: ``None`` when absent)."""
    info = find_section_info(trace_info_file, section_name, parse)
    return info.content if info is not None else None


@dataclass(frozen=True)
class SectionInfo:
    """Section bytes plus the metadata needed to decode absolute pointers."""

    content: bytes
    #: Link-time virtual address of the section's first byte, when known.
    address: int | None
    #: Whether the image can be loaded at an arbitrary address, when known.
    position_independent: bool | None
    #: Raw bytes of the optional metadata section (e.g. ``.emtmeta``), if present.
    meta_content: bytes | None = None


def _section_address(binary: Any, section: Any) -> int | None:
    """The link-time address of *section* in *binary*, when available."""
    address = getattr(section, "virtual_address", None)
    if address is None:
        return None
    try:
        if _lief is not None and isinstance(binary, _lief.PE.Binary):
            imagebase = binary.optional_header.imagebase
            return int(imagebase) + int(address)
        return int(address)
    except (AttributeError, TypeError, ValueError):
        return None


def find_section_info(
    trace_info_file: Path,
    section_name: str,
    parse: Callable[[Path], Any | None],
    meta_section_name: str | None = None,
) -> SectionInfo | None:
    """Extract section bytes and address metadata via *parse*.

    Returns ``None`` when the file cannot be parsed or has no *section_name*.
    When *meta_section_name* is given, that section's bytes are also extracted
    into :attr:`SectionInfo.meta_content` if present in the binary.
    """
    exe = parse(trace_info_file)
    if exe is None:
        return None
    section = exe.get_section(section_name)
    if section is None:
        return None
    meta_content: bytes | None = None
    if meta_section_name is not None:
        meta_sec = exe.get_section(meta_section_name)
        if meta_sec is not None:
            meta_content = bytes(meta_sec.content)
    pie = getattr(exe, "is_pie", None)
    return SectionInfo(
        content=bytes(section.content),
        address=_section_address(exe, section),
        position_independent=pie if isinstance(pie, bool) else None,
        meta_content=meta_content,
    )
