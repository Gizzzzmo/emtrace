"""File, executable, and archive inspection, checking, and exporting.

All entry points return report objects carrying ``errors``/``warnings`` —
this module never prints. Rendering lives in :mod:`emtrace.cli.read_cmds`.

Raw-byte record validation and summarization live in
:mod:`emtrace_core.section.inspector`; this module layers file-format
detection, static archive parsing, and LIEF-backed executable section
extraction on top.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from emtrace_core.errors import Report
from emtrace_core.section.export import ExportReport, export_section
from emtrace_core.section.inspector import (
    CheckReport,
    DebugTrace,
    SectionSummary,
    check_section,
    summarize_records,
)
from emtrace_core.section.records import DEFAULT_META_SECTION, DEFAULT_TRACE_SECTION

from .exe._lief import HAS_LIEF, lief_missing_error, parse_binary
from .loading import TraceInfoFormat, load_section

__all__ = [
    "ArchiveDetails",
    "ArchiveMemberEntry",
    "BinaryDetails",
    "CheckReport",
    "DebugTrace",
    "InspectReport",
    "PathCheckReport",
    "PathExportReport",
    "RawDetails",
    "SectionSummary",
    "check_path",
    "check_section",
    "export_path",
    "inspect_path",
    "summarize_records",
]


@dataclass
class PathCheckReport(CheckReport):
    """Outcome of validating an executable or file against the format spec (Tier 2)."""

    #: Raw ``.emtrace`` section bytes loaded from the input, if reading succeeded.
    data: bytes | None = None
    #: Raw ``.emtmeta`` section bytes loaded from the input, if present.
    meta_data: bytes | None = None


@dataclass
class PathExportReport(ExportReport):
    """Outcome of exporting trace-point metadata from an executable or file (Tier 2)."""

    #: Raw ``.emtrace`` section bytes loaded from the input, if reading succeeded.
    data: bytes | None = None
    #: Raw ``.emtmeta`` section bytes loaded from the input, if present.
    meta_data: bytes | None = None


def check_path(
    path: Path,
    file_format: TraceInfoFormat = "auto",
    section_name: str = DEFAULT_TRACE_SECTION,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
    meta_file: Path | None = None,
    error_on_minor: bool = False,
    debug_trace: DebugTrace | None = None,
) -> PathCheckReport:
    """Load section bytes from *path* and validate them against the format spec."""
    report = PathCheckReport()
    loaded = load_section(
        path.resolve(),
        file_format,
        section_name,
        meta_section_name=meta_section_name,
        meta_file=meta_file,
    )
    report.warnings.extend(loaded.warnings)
    if loaded.data is None:
        report.errors.extend(loaded.errors)
        return report

    report.data = loaded.data
    report.meta_data = loaded.meta_data
    checked = check_section(
        loaded.data,
        meta_data=loaded.meta_data,
        error_on_minor=error_on_minor,
        debug_trace=debug_trace,
    )
    report.errors.extend(checked.errors)
    report.warnings.extend(checked.warnings)
    return report


def export_path(
    path: Path,
    file_format: TraceInfoFormat = "auto",
    section_name: str = DEFAULT_TRACE_SECTION,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
    meta_file: Path | None = None,
    debug_trace: DebugTrace | None = None,
) -> PathExportReport:
    """Load section bytes from *path* and export all trace-point metadata as JSON."""
    report = PathExportReport()
    loaded = load_section(
        path.resolve(),
        file_format,
        section_name,
        meta_section_name=meta_section_name,
        meta_file=meta_file,
    )
    report.warnings.extend(loaded.warnings)
    if loaded.data is None:
        report.errors.extend(loaded.errors)
        return report

    report.data = loaded.data
    report.meta_data = loaded.meta_data
    exported = export_section(
        loaded.data,
        meta_data=loaded.meta_data,
        meta_from_fallback=loaded.meta_from_fallback,
        section_address=loaded.section_address,
        position_independent=loaded.position_independent,
        debug_trace=debug_trace,
    )
    report.errors.extend(exported.errors)
    report.warnings.extend(exported.warnings)
    report.trace_points = exported.trace_points
    report.output = exported.output
    return report


# ─────────────────────────────────────────────────────────────────────────────
# Command: inspect
# ─────────────────────────────────────────────────────────────────────────────


def _detect_input_type(path: Path) -> str:
    """Detect the input file type from its magic bytes."""
    with path.open("rb") as f:
        magic = f.read(8)
    if magic.startswith(b"!<arch>\n"):
        return "archive"
    if magic.startswith(b"\x7fELF"):
        return "elf"
    if magic.startswith(b"MZ"):
        return "pe"
    if magic[:4] in (
        b"\xfe\xed\xfa\xce",
        b"\xfe\xed\xfa\xcf",
        b"\xce\xfa\xed\xfe",
        b"\xcf\xfa\xed\xfe",
        b"\xca\xfe\xba\xbe",
    ):
        return "macho"
    return "raw"


def _parse_archive(path: Path) -> list[tuple[str, bytes]]:
    """Parse a unix ar archive (GNU and BSD style) into (name, content) pairs.

    Symbol table members (``/``, ``__.SYMDEF``) and the long-name table
    (``//``) are resolved or skipped.
    """
    data = path.read_bytes()
    if data[:8] != b"!<arch>\n":
        raise ValueError(f"{path} is not an ar archive.")

    members: list[tuple[str, bytes]] = []
    long_names = b""
    pos = 8
    while pos + 60 <= len(data):
        header = data[pos : pos + 60]
        raw_name = header[0:16].decode("ascii", "replace").rstrip()
        fmag = header[58:60]
        if fmag != b"`\n":
            break
        try:
            size = int(header[48:58].decode("ascii", "replace").strip())
        except ValueError:
            break
        content = data[pos + 60 : pos + 60 + size]
        pos += 60 + size
        if size % 2 == 1:
            pos += 1

        if raw_name == "/":
            continue  # GNU symbol index
        if raw_name == "//":
            long_names = content  # GNU long-name table
            continue
        if raw_name.startswith("__.SYMDEF"):
            continue  # BSD symbol index
        if raw_name.startswith("/") and raw_name[1:].isdigit():
            idx = int(raw_name[1:])
            end = long_names.find(b"\n", idx)
            if end == -1:
                end = len(long_names)
            name = long_names[idx:end].decode("utf-8", "replace").rstrip("/")
        elif raw_name.startswith("#1/") and raw_name[3:].isdigit():
            # BSD: the name is embedded at the start of the content.
            name_len = int(raw_name[3:])
            name = content[:name_len].rstrip(b"\x00").decode("utf-8", "replace")
            content = content[name_len:]
        else:
            name = raw_name.rstrip("/")
        members.append((name, content))
    return members


def _parse_member_elf(content: bytes) -> Any | None:
    """Parse an ELF object file from its raw bytes (via a temp file)."""
    if not HAS_LIEF:
        return None
    if not content.startswith(b"\x7fELF"):
        return None
    with tempfile.NamedTemporaryFile(suffix=".o", delete=False) as f:
        _ = f.write(content)
        tmp_path = f.name
    try:
        return parse_binary("elf", Path(tmp_path))
    except (AttributeError, TypeError, ValueError):
        return None
    finally:
        tmp = Path(tmp_path)
        _ = tmp.unlink(missing_ok=True)


def _binary_sections(binary: Any) -> list[tuple[str, Any]]:
    """Best-effort section list from a lief binary."""
    try:
        return [(s.name, s) for s in binary.sections]
    except AttributeError:
        return []


def _section_alignment(section: Any) -> int | None:
    """Best-effort section alignment (sh_addralign) from a lief section."""
    alignment = getattr(section, "alignment", None)
    if alignment is None:
        return None
    try:
        return int(alignment)
    except (TypeError, ValueError):
        return None


def _section_content(section: Any) -> bytes | None:
    try:
        return bytes(section.content)
    except (AttributeError, TypeError):
        return None


@dataclass
class ArchiveMemberEntry:
    """One archive member containing the inspected section."""

    name: str
    alignment: int | None
    summary: SectionSummary
    section_power: int | None
    rec_power: int | None
    member_power: int | None


@dataclass
class ArchiveDetails:
    """Summary data for inspecting a static archive."""

    members_total: int
    section_name: str
    with_emtrace: list[ArchiveMemberEntry] = field(default_factory=list)
    best_power: int | None = None
    constrainers: list[str] = field(default_factory=list)
    unknown_alignment: list[str] = field(default_factory=list)
    meta_section_name: str = DEFAULT_META_SECTION
    with_meta: list[tuple[str, SectionSummary]] = field(default_factory=list)


@dataclass
class BinaryDetails:
    """Summary data for inspecting a linked/unlinked binary."""

    elf_type: str | None = None
    linked: bool | None = None
    alignment: int | None = None
    content_len: int = 0
    summary: SectionSummary | None = None
    notes: list[str] = field(default_factory=list)
    meta_section_name: str | None = None
    meta_content_len: int | None = None
    meta_summary: SectionSummary | None = None


@dataclass
class RawDetails:
    """Summary data for inspecting raw section bytes."""

    summary: SectionSummary | None = None
    notes: list[str] = field(default_factory=list)


@dataclass
class InspectReport(Report):
    """Outcome of inspecting an archive, binary, or raw bytes (Tier 2)."""

    path: Path | None = None
    input_type: str = ""
    archive: ArchiveDetails | None = None
    binary: BinaryDetails | None = None
    raw: RawDetails | None = None


def inspect_path(
    path: Path,
    section_name: str = DEFAULT_TRACE_SECTION,
    debug_trace: DebugTrace | None = None,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
) -> InspectReport:
    """Summarize the emtrace data in *path* (Tier 2).

    Auto-detects archives, executables/object files, and raw section bytes.
    Executable inputs require the ``lief`` package.
    """
    report = InspectReport(path=path)
    resolved = path.resolve()
    report.path = resolved
    if not resolved.is_file():
        report.fail(f"{resolved} does not exist.")
        return report

    input_type = _detect_input_type(resolved)
    report.input_type = input_type

    if input_type == "archive":
        report.archive = _inspect_archive_data(
            resolved, section_name, meta_section_name, report, debug_trace
        )
    elif input_type in ("elf", "pe", "macho"):
        report.binary = _inspect_binary_data(
            resolved, input_type, section_name, meta_section_name, report, debug_trace
        )
    else:
        report.raw = _inspect_raw_data(resolved, section_name, report, debug_trace)
    return report


def _inspect_archive_data(
    path: Path,
    section_name: str,
    meta_section_name: str,
    report: InspectReport,
    debug_trace: DebugTrace | None = None,
) -> ArchiveDetails | None:
    try:
        members = _parse_archive(path)
    except ValueError as e:
        report.fail(str(e))
        return None

    details = ArchiveDetails(
        members_total=len(members),
        section_name=section_name,
        meta_section_name=meta_section_name,
    )
    for name, content in members:
        elf = _parse_member_elf(content)
        if elf is None:
            continue
        for sec_name, section in _binary_sections(elf):
            if sec_name == section_name:
                content_bytes = _section_content(section)
                if content_bytes is None:
                    continue
                if debug_trace is not None:
                    debug_trace(f"archive member {name}:")
                summary = summarize_records(content_bytes, debug_trace)
                alignment = _section_alignment(section)
                sec_power = (
                    alignment.bit_length() - 1
                    if alignment is not None and alignment > 0
                    else None
                )
                rec_power = summary.common_alignment_power
                if sec_power is not None and rec_power is not None:
                    member_power = min(sec_power, rec_power)
                else:
                    member_power = sec_power if sec_power is not None else rec_power
                details.with_emtrace.append(
                    ArchiveMemberEntry(
                        name=name,
                        alignment=alignment,
                        summary=summary,
                        section_power=sec_power,
                        rec_power=rec_power,
                        member_power=member_power,
                    )
                )
            elif sec_name == meta_section_name:
                meta_bytes = _section_content(section)
                if meta_bytes is None:
                    continue
                if debug_trace is not None:
                    debug_trace(f"archive member {name} ({meta_section_name}):")
                details.with_meta.append(
                    (name, summarize_records(meta_bytes, debug_trace))
                )

    effective = [
        (e.member_power, e.name)
        for e in details.with_emtrace
        if e.member_power is not None and e.section_power is not None
    ]
    details.unknown_alignment = [
        e.name for e in details.with_emtrace if e.section_power is None
    ]
    if effective:
        best_power, _ = min(effective)
        details.best_power = best_power
        details.constrainers = sorted(n for p, n in effective if p == best_power)
    return details


def _inspect_binary_data(
    path: Path,
    input_type: str,
    section_name: str,
    meta_section_name: str,
    report: InspectReport,
    debug_trace: DebugTrace | None = None,
) -> BinaryDetails | None:
    if not HAS_LIEF:
        report.fail(lief_missing_error(f"parsing {input_type} executables"))
        return None
    binary = parse_binary(input_type, path)

    if binary is None:
        report.fail(f"Unable to parse '{path}' as {input_type} (is lief installed?).")
        return None

    section = None
    meta_section = None
    for sec_name, sec in _binary_sections(binary):
        if sec_name == section_name and section is None:
            section = sec
        elif sec_name == meta_section_name and meta_section is None:
            meta_section = sec
    if section is None and meta_section is None:
        report.fail(f"No '{section_name}' section found in {path}.")
        return None

    details = BinaryDetails()
    if section is not None:
        content = _section_content(section)
        if content is None:
            report.fail(f"Unable to read section content of '{section_name}'.")
            return None
        details.summary = summarize_records(content, debug_trace)
        details.alignment = _section_alignment(section)
        details.content_len = len(content)

    if meta_section is not None:
        meta_content = _section_content(meta_section)
        if meta_content is None:
            report.fail(f"Unable to read section content of '{meta_section_name}'.")
            return None
        if debug_trace is not None:
            debug_trace(f"section {meta_section_name}:")
        details.meta_section_name = meta_section_name
        details.meta_content_len = len(meta_content)
        details.meta_summary = summarize_records(meta_content, debug_trace)

    if input_type == "elf":
        try:
            file_type = getattr(binary.header, "file_type", None)
            type_name = str(file_type).split(".")[-1]
            details.elf_type = type_name
            details.linked = type_name in ("EXEC", "DYN")
        except AttributeError:
            pass

    if details.summary is None or details.summary.mgic is None:
        return details
    mgic = details.summary.mgic

    power = mgic.alignment_power
    step = 2**power
    alignment = details.alignment
    if alignment is not None:
        if alignment >= step:
            details.notes.append(
                f"section alignment OK (sh_addralign {alignment} >= 2^{power})"
            )
        else:
            details.notes.append(
                f"SECTION ALIGNMENT TOO LOW (sh_addralign {alignment} < 2^{power})"
            )
    misaligned = [s for s in details.summary.record_starts if s % step != 0]
    if not misaligned:
        details.notes.append(
            f"all {len(details.summary.record_starts)} records start at "
            f"2^{power}-aligned offsets"
        )
    else:
        details.notes.append(
            f"MISALIGNED RECORDS (not 2^{power}-aligned): {misaligned}"
        )
    if details.summary.common_alignment_power is not None:
        details.notes.append(
            f"all records conform to an alignment power of "
            f"{details.summary.common_alignment_power}"
        )
    else:
        details.notes.append(
            "record alignment unconstrained (no non-trivial common alignment)"
        )
    return details


def _inspect_raw_data(
    path: Path,
    section_name: str,
    report: InspectReport,
    debug_trace: DebugTrace | None = None,
) -> RawDetails:
    """Inspect a raw binary file that is assumed to contain section bytes."""
    report.warn(
        f"input is neither an archive nor a known executable format; "
        f"interpreting it as raw '{section_name}' section bytes."
    )
    data = path.read_bytes()
    summary = summarize_records(data, debug_trace)
    details = RawDetails(summary=summary)
    mgic = summary.mgic
    if mgic is not None:
        power = mgic.alignment_power
        misaligned = [s for s in summary.record_starts if s % 2**power != 0]
        if summary.common_alignment_power is not None:
            details.notes.append(
                f"all records conform to an alignment power of "
                f"{summary.common_alignment_power}; "
                + (
                    f"all {len(summary.record_starts)} records start at "
                    f"2^{power}-aligned offsets"
                    if not misaligned
                    else f"MISALIGNED RECORDS (not 2^{power}-aligned): {misaligned}"
                )
            )
    return details
