"""Exporting the trace information of a section as JSON, and loading it back.

Exports are tied to the emtrace-core version that created them: loading an
export of a different version is an error (the format is not stable before 1.0).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .._version import __version__
from ..errors import Report
from ..provenance import build_commit
from .records import (
    BytesLike,
    MgicRecord,
    PacketHeaderRecord,
    TraceRecord,
    dump_record,
    find_mgic,
    iter_records,
    resolve_packet_header,
)

__all__ = ["ExportReport", "LoadedExport", "export_section", "load_export"]


@dataclass
class ExportReport(Report):
    """Outcome of exporting trace-point metadata as JSON data (Tier 2)."""

    trace_points: int = 0
    output: dict[str, Any] | None = None


@dataclass
class LoadedExport(Report):
    """Outcome of loading a JSON export (Tier 2)."""

    mgic: MgicRecord | None = None
    packet_header: PacketHeaderRecord | None = None
    records: dict[int, TraceRecord] = field(default_factory=dict)
    section_address: int | None = None
    position_independent: bool | None = None


def export_section(
    data: BytesLike,
    *,
    meta_data: BytesLike | None = None,
    meta_from_fallback: bool = False,
    section_address: int | None = None,
    position_independent: bool | None = None,
    debug_trace: Callable[[str], None] | None = None,
) -> ExportReport:
    """Export all trace-point metadata from section bytes (Tier 2).

    Records with errors are skipped with a warning. *meta_data* holds the
    optional ``.emtmeta`` section bytes (required when the MGIC record
    declares a packet header). *section_address* and *position_independent*
    describe the source image, when known; they are needed to decode absolute
    pointers from the export.
    """
    report = ExportReport()
    raw = bytes(data)

    mgic = find_mgic(raw)
    if mgic is None or not isinstance(mgic.value, MgicRecord):
        report.fail("Failed to find or parse MGIC record in section data.")
        if mgic is not None:
            report.errors.extend(mgic.errors)
        return report
    if not mgic.ok:
        report.errors.extend(mgic.errors)
        return report

    packet_header, phdr_errors = resolve_packet_header(
        mgic.value,
        raw,
        meta_data,
        meta_from_fallback=meta_from_fallback,
        debug_trace=debug_trace,
    )
    if phdr_errors:
        report.errors.extend(phdr_errors)
        return report

    traces: dict[int, TraceRecord] = {}
    for record in iter_records(raw):
        if debug_trace is not None:
            for line in dump_record(raw, record):
                debug_trace(line)
        if record.ok:
            if isinstance(record.value, TraceRecord):
                traces[record.start] = record.value
            continue
        if record.framing is not None and record.framing.record_type == b"MGIC":
            continue
        first = record.errors[0].describe() if record.errors else "unknown problem"
        report.warn(
            f"skipping {record.label}: {first} (run `emtrace check` for all details)"
        )

    report.trace_points = len(traces)
    report.output = {
        "emtrace_core_version": __version__,
        "commit": build_commit(),
        "section_address": section_address,
        "position_independent": position_independent,
        "mgic": mgic.value.to_dict(),
        "packet_header": packet_header.to_dict() if packet_header is not None else None,
        "trace_points": {
            str(offset): record.to_dict() for offset, record in traces.items()
        },
    }
    return report


def load_export(document: dict[str, Any]) -> LoadedExport:
    """Load a JSON export created by :func:`export_section` (Tier 2)."""
    result = LoadedExport()
    version = document.get("emtrace_core_version")
    if version is None:
        result.fail(
            f"The JSON file has no 'emtrace_core_version'; it was exported by an "
            f"older version of emtrace. Re-export it with this version ({__version__})."
        )
        return result
    if version != __version__:
        result.fail(
            f"The JSON file was exported by emtrace-core {version}, but this is "
            f"emtrace-core {__version__}. Re-export it with this version."
        )
        return result
    try:
        mgic = MgicRecord.from_dict(document["mgic"])
        raw_phdr = document.get("packet_header")
        packet_header = (
            PacketHeaderRecord.from_dict(raw_phdr) if raw_phdr is not None else None
        )
        records = {
            int(offset): TraceRecord.from_dict(record, int(offset))
            for offset, record in document["trace_points"].items()
        }
        address = document.get("section_address")
        section_address = (
            address
            if isinstance(address, int) and not isinstance(address, bool)
            else None
        )
        pie = document.get("position_independent")
        position_independent = pie if isinstance(pie, bool) else None
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError) as e:
        result.mgic = None
        result.packet_header = None
        result.records = {}
        result.fail(f"Malformed JSON export: {type(e).__name__}: {e}")
        return result

    if mgic.has_packet_header and packet_header is None:
        result.fail(
            "Malformed JSON export: MGIC record declares a packet header, but "
            "'packet_header' is missing."
        )
        return result
    if not mgic.has_packet_header and packet_header is not None:
        result.fail(
            "Malformed JSON export: 'packet_header' is present, but the MGIC "
            "record does not declare a packet header."
        )
        return result

    result.mgic = mgic
    result.packet_header = packet_header
    result.records = records
    result.section_address = section_address
    result.position_independent = position_independent
    return result
