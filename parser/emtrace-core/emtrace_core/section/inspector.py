"""Validation and summarization of raw emtrace section bytes.

All entry points take raw byte objects (``bytes``, ``bytearray``, or
``memoryview``) and return report/summary dataclasses — this module never
touches the filesystem, executables, or stdout/stderr.

Rules about a single record are enforced by :mod:`emtrace_core.section.records`;
this module adds the rules that concern the section as a whole (exactly one
``MGIC`` record, alignment, representable addresses, ``PHDR`` consistency) and
those that need knowledge beyond the spec (known formatters).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from math import gcd

from ..errors import Issue, Report
from ..stream.formatters import FORMATTERS
from .records import (
    KNOWN_VERSIONS,
    MAX_ALIGNMENT_POWER,
    META_SECTION_TYPES,
    PTR_ENCODING_MGIC_DELTA,
    TRACE_SECTION_TYPES,
    BytesLike,
    MgicRecord,
    PacketHeaderRecord,
    ParsedRecord,
    TraceRecord,
    dump_record,
    iter_records,
)

__all__ = [
    "CheckReport",
    "DebugTrace",
    "SectionSummary",
    "check_section",
    "common_alignment_power",
    "summarize_records",
]

DebugTrace = Callable[[str], None]


@dataclass
class CheckReport(Report):
    """Outcome of validating a section against the format spec (Tier 2)."""


def common_alignment_power(offsets: list[int]) -> int | None:
    """Largest power of two that every offset in *offsets* is a multiple of.

    Returns ``None`` when there is no constraint (no offsets, or all offsets
    are zero — a record at offset 0 is aligned to anything).
    """
    if not offsets:
        return None
    g = 0
    for offset in offsets:
        g = gcd(g, offset)
    if g == 0:
        return None
    return (g & -g).bit_length() - 1


def _parse_all(data: bytes, debug_trace: DebugTrace | None) -> list[ParsedRecord]:
    records: list[ParsedRecord] = []
    for record in iter_records(data):
        if debug_trace is not None:
            for line in dump_record(data, record):
                debug_trace(line)
        records.append(record)
    return records


def _first_mgic(records: list[ParsedRecord]) -> MgicRecord | None:
    for record in records:
        if isinstance(record.value, MgicRecord):
            return record.value
    return None


def _first_phdr(records: list[ParsedRecord]) -> PacketHeaderRecord | None:
    for record in records:
        if isinstance(record.value, PacketHeaderRecord):
            return record.value
    return None


def _span_offset(record: ParsedRecord, label: str) -> tuple[int | None, int]:
    for span in record.spans:
        if span.label == label:
            return span.start, span.end - span.start
    return None, 0


def _check_record_common(
    record: ParsedRecord,
    report: CheckReport,
    *,
    error_on_minor: bool,
    path_prefix: tuple[str, ...] = (),
) -> None:
    for issue in record.issues:
        if path_prefix:
            report.add(
                Issue(
                    issue.severity,
                    issue.message,
                    issue.offset,
                    issue.length,
                    (*path_prefix, *issue.path),
                )
            )
        else:
            report.add(issue)
    framing = record.framing
    if framing is None:
        return
    base_path = (*path_prefix, record.label)
    if error_on_minor and framing.newer_minor_than_known:
        report.add(
            Issue.error(
                f"record version {framing.major}.{framing.minor} is newer than "
                f"the versions known to this version of emtrace",
                record.start + 8,
                2,
                base_path,
            )
        )
    value = record.value
    if (
        isinstance(value, (TraceRecord, PacketHeaderRecord))
        and value.formatter not in FORMATTERS
    ):
        offset, length = _span_offset(record, "formatter id")
        report.add(
            Issue.error(
                f"unknown formatter_id={value.formatter} (expected one of "
                f"{sorted(FORMATTERS)})",
                offset,
                length,
                base_path,
            )
        )


def check_section(
    data: BytesLike,
    *,
    meta_data: BytesLike | None = None,
    error_on_minor: bool = False,
    debug_trace: DebugTrace | None = None,
) -> CheckReport:
    """Validate section bytes against the trace format spec (Tier 2)."""
    report = CheckReport()
    raw = bytes(data)
    records = _parse_all(raw, debug_trace)

    for record in records:
        _check_record_common(record, report, error_on_minor=error_on_minor)
        framing = record.framing
        if framing is not None and framing.record_type in META_SECTION_TYPES:
            report.add(
                Issue.error(
                    f"{framing.type_name} record belongs in the metadata section "
                    f"(.emtmeta), not in the trace section (.emtrace)",
                    framing.type_offset,
                    4,
                    (record.label,),
                )
            )

    meta_records: list[ParsedRecord] = []
    if meta_data is not None:
        meta_bytes = bytes(meta_data)
        if debug_trace is not None:
            debug_trace("metadata section:")
        meta_records = _parse_all(meta_bytes, debug_trace)
        for record in meta_records:
            _check_record_common(
                record, report, error_on_minor=error_on_minor, path_prefix=(".emtmeta",)
            )
            framing = record.framing
            if framing is not None and framing.record_type in TRACE_SECTION_TYPES:
                report.add(
                    Issue.error(
                        f"{framing.type_name} record belongs in the trace section "
                        f"(.emtrace), not in the metadata section (.emtmeta)",
                        framing.type_offset,
                        4,
                        (".emtmeta", record.label),
                    )
                )

    mgic_records = [
        r for r in records if r.framing is not None and r.framing.record_type == b"MGIC"
    ]
    if not mgic_records:
        report.fail("No MGIC record found.")
    elif len(mgic_records) > 1:
        report.fail(
            f"Found {len(mgic_records)} MGIC records (at offsets "
            f"{[hex(r.start) for r in mgic_records]}), but the spec demands exactly one."
        )

    mgic = _first_mgic(records)
    phdr_records = [
        r
        for r in meta_records
        if r.framing is not None and r.framing.record_type == b"PHDR"
    ]
    if mgic is not None:
        if mgic.has_packet_header:
            if meta_data is None:
                report.fail(
                    "MGIC record declares a packet header, but no metadata section "
                    "(.emtmeta) was found."
                )
            elif not phdr_records:
                report.fail(
                    "MGIC record declares a packet header, but no PHDR record was "
                    "found in the metadata section."
                )
            elif len(phdr_records) > 1:
                report.fail(
                    f"Found {len(phdr_records)} PHDR records in the metadata section "
                    f"(at offsets {[hex(r.start) for r in phdr_records]}), but the "
                    f"spec demands at most one."
                )
        elif phdr_records:
            report.fail(
                f"Found {len(phdr_records)} PHDR record(s) in the metadata section "
                f"(at offsets {[hex(r.start) for r in phdr_records]}), but the MGIC "
                f"record does not declare a packet header."
            )

    if mgic is None or mgic.alignment_power > MAX_ALIGNMENT_POWER:
        return report

    # Alignment conformance: the MGIC record's declared alignment power must
    # not exceed the alignment power that all records in the section actually
    # conform to (see docs/trace_format.md).
    power = mgic.alignment_power
    record_starts = [r.start for r in records if r.framing is not None]
    common = common_alignment_power(record_starts)
    if common is not None and power > common:
        misaligned = [s for s in record_starts if s % 2**power != 0]
        report.fail(
            f"MGIC record declares alignment power {power} (2^{power} = {2**power} "
            f"bytes), but the records in the section only conform to an alignment "
            f"power of {common}. Records not 2^{power}-aligned: "
            f"{[hex(s) for s in misaligned]}."
        )

    # Address uniqueness: the runtime stores each record's address as an
    # emt_ptr_t value right-shifted by the alignment power. With a
    # ptr_size-byte emt_ptr_t, only addresses below
    # 2^(8*ptr_size + alignment_power) are representable; records at or above
    # it lose bits when shifted and can no longer be told apart from other
    # records. MGIC-delta pointers are varints and do not have this bound.
    if mgic.ptr_encoding_id != PTR_ENCODING_MGIC_DELTA and mgic.ptr_size > 0:
        address_modulus = 2 ** (8 * mgic.ptr_size + power)
        for start in record_starts:
            if start >= address_modulus:
                report.fail(
                    f"Record at offset {start:#x} cannot be represented in a "
                    f"{mgic.ptr_size}-byte emt_ptr_t with alignment power {power}: "
                    f"addresses of {address_modulus} bytes and above lose bits when "
                    f"shifted."
                )
    return report


@dataclass
class SectionSummary:
    """Aggregate information about all records in a section."""

    record_counts: Counter[str]
    versions: dict[str, Counter[str]]
    size_t_sizes: set[int]
    byteorders: set[str]
    mgic: MgicRecord | None
    record_starts: list[int]
    num_trace_points: int
    # Highest power of two that all record start offsets conform to
    # (None when there is no constraint, e.g. a single record at offset 0).
    common_alignment_power: int | None
    #: Number of errors found in the records (details via ``check_section``).
    num_errors: int = 0
    #: First parsed PHDR record in the section, if any.
    packet_header: PacketHeaderRecord | None = None


def summarize_records(
    data: BytesLike, debug_trace: DebugTrace | None = None
) -> SectionSummary:
    """Walk all records in *data* and aggregate summary information."""
    raw = bytes(data)
    records = _parse_all(raw, debug_trace)

    record_counts: Counter[str] = Counter()
    versions: dict[str, Counter[str]] = {}
    size_t_sizes: set[int] = set()
    byteorders: set[str] = set()
    record_starts: list[int] = []
    num_trace_points = 0
    num_errors = 0

    for record in records:
        num_errors += len(record.errors)
        framing = record.framing
        if framing is None:
            continue
        name = framing.type_name
        if framing.record_type not in KNOWN_VERSIONS:
            name = f"unknown({name})"
        record_counts[name] += 1
        versions.setdefault(name, Counter())[f"{framing.major}.{framing.minor}"] += 1
        size_t_sizes.add(framing.size_t_size)
        byteorders.add(framing.byteorder)
        record_starts.append(record.start)
        if framing.record_type == b"TRCE":
            num_trace_points += 1

    return SectionSummary(
        record_counts=record_counts,
        versions=versions,
        size_t_sizes=size_t_sizes,
        byteorders=byteorders,
        mgic=_first_mgic(records),
        record_starts=record_starts,
        num_trace_points=num_trace_points,
        common_alignment_power=common_alignment_power(record_starts),
        num_errors=num_errors,
        packet_header=_first_phdr(records),
    )
