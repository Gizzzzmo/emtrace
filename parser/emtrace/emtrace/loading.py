"""Loading trace information (section bytes or a JSON export) from files."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal

from emtrace_core.errors import Report
from emtrace_core.section.records import DEFAULT_META_SECTION, DEFAULT_TRACE_SECTION

from .exe._lief import (
    HAS_LIEF,
    find_section_info,
    lief_missing_error,
    parse_binary,
)

__all__ = [
    "DEFAULT_META_SECTION",
    "DEFAULT_TRACE_SECTION",
    "FormatInfoResult",
    "LoadedSection",
    "TraceInfoFormat",
    "load_format_info",
    "load_section",
]

#: Accepted values for the ``file_format`` parameter of the entry points.
TraceInfoFormat = Literal["auto", "exe", "elf", "pe", "macho", "oat", "json", "binary"]

_EXECUTABLE_FORMATS: frozenset[str] = frozenset(["exe", "elf", "pe", "macho", "oat"])


@dataclass
class FormatInfoResult(Report):
    """Outcome of loading format information (Tier 2).

    ``payload`` is the loaded data: a JSON-derived dict, or raw section
    bytes. ``None`` with errors set means loading failed.

    ``meta_payload`` holds the bytes of the metadata section (``.emtmeta``)
    when present or explicitly supplied via *meta_file*. ``meta_from_fallback``
    is ``True`` when ``auto`` degraded to reading the entire file as raw bytes
    (no section table available), so callers may scan ``payload`` for metadata
    records as a fallback.

    ``section_address`` is the link-time virtual address of the section's
    first byte and ``position_independent`` says whether the image may be
    loaded at an arbitrary address. Both are ``None`` when the input cannot
    provide them (e.g. raw section bytes).
    """

    payload: dict[str, Any] | bytes | None = None
    meta_payload: bytes | None = None
    meta_from_fallback: bool = False
    section_address: int | None = None
    position_independent: bool | None = None


@dataclass
class LoadedSection(Report):
    """Outcome of loading raw section bytes (Tier 2)."""

    data: bytes | None = None
    meta_data: bytes | None = None
    meta_from_fallback: bool = False
    section_address: int | None = None
    position_independent: bool | None = None


def _json_address(document: dict[str, Any]) -> int | None:
    value = document.get("section_address")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _json_pie(document: dict[str, Any]) -> bool | None:
    value = document.get("position_independent")
    return value if isinstance(value, bool) else None


def _set_json_metadata(result: FormatInfoResult, document: dict[str, Any]) -> None:
    result.payload = document
    result.section_address = _json_address(document)
    result.position_independent = _json_pie(document)


def _set_section_metadata(
    result: FormatInfoResult,
    path: Path,
    section_name: str,
    file_format: str,
    meta_section_name: str | None,
    explicit_meta: bytes | None,
) -> bool:
    info = find_section_info(
        path,
        section_name,
        partial(parse_binary, file_format),
        meta_section_name=None if explicit_meta is not None else meta_section_name,
    )
    if info is None:
        return False
    result.payload = info.content
    result.meta_payload = (
        explicit_meta if explicit_meta is not None else info.meta_content
    )
    result.section_address = info.address
    result.position_independent = info.position_independent
    return True


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return None
    return loaded if isinstance(loaded, dict) else None


def load_format_info(
    trace_info_file: Path,
    file_format: TraceInfoFormat,
    section_name: str,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
    meta_file: Path | None = None,
) -> FormatInfoResult:
    """Load format information from *trace_info_file* (Tier 2).

    ``auto`` tries JSON, then the embedded executable section, then raw
    binary — degrading gracefully when lief is not installed.
    """
    result = FormatInfoResult()

    def unable() -> FormatInfoResult:
        result.fail(
            f"Unable to get section {section_name} from file {trace_info_file} "
            f"as {file_format}."
        )
        return result

    explicit_meta: bytes | None = None
    if meta_file is not None:
        try:
            explicit_meta = meta_file.read_bytes()
        except OSError:
            result.fail(f"Unable to read metadata file '{meta_file}'.")
            return result

    try:
        if file_format == "auto":
            loaded = _read_json(trace_info_file)
            if loaded is not None:
                if explicit_meta is not None:
                    result.warn(
                        f"Metadata file '{meta_file}' is ignored for JSON input."
                    )
                _set_json_metadata(result, loaded)
                return result
            if _set_section_metadata(
                result,
                trace_info_file,
                section_name,
                "exe",
                meta_section_name,
                explicit_meta,
            ):
                return result
            result.payload = trace_info_file.read_bytes()
            if explicit_meta is not None:
                result.meta_payload = explicit_meta
            else:
                result.meta_from_fallback = True
            return result

        if file_format == "json":
            loaded = _read_json(trace_info_file)
            if loaded is None:
                return unable()
            if explicit_meta is not None:
                result.warn(f"Metadata file '{meta_file}' is ignored for JSON input.")
            _set_json_metadata(result, loaded)
            return result

        if file_format == "binary":
            result.payload = trace_info_file.read_bytes()
            result.meta_payload = explicit_meta
            return result
    except OSError:
        return unable()

    if str(file_format) not in _EXECUTABLE_FORMATS:
        result.fail(f"Unknown format: {file_format}.")
        return result
    if not HAS_LIEF:
        result.fail(lief_missing_error(f"reading {file_format} executables"))
        return result
    if not _set_section_metadata(
        result,
        trace_info_file,
        section_name,
        file_format,
        meta_section_name,
        explicit_meta,
    ):
        return unable()
    return result


def load_section(
    path: Path,
    file_format: TraceInfoFormat,
    section_name: str,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
    meta_file: Path | None = None,
) -> LoadedSection:
    """Load raw section bytes from *path* (Tier 2)."""
    result = LoadedSection()
    loaded = load_format_info(
        path,
        file_format,
        section_name,
        meta_section_name=meta_section_name,
        meta_file=meta_file,
    )
    result.errors.extend(loaded.errors)
    result.warnings.extend(loaded.warnings)
    result.section_address = loaded.section_address
    result.position_independent = loaded.position_independent
    payload = loaded.payload
    if payload is None:
        if result.ok:
            result.fail(f"Unable to read section '{section_name}' from '{path}'.")
        return result
    if isinstance(payload, dict):
        result.fail("JSON input is not supported for this command.")
        return result
    result.data = bytes(payload)
    result.meta_data = loaded.meta_payload
    result.meta_from_fallback = loaded.meta_from_fallback
    return result
