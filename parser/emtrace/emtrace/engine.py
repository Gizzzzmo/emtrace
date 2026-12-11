"""High-level, executable- and section-aware trace-processing engine.

Loads trace metadata from an executable (ELF/PE/Mach-O/OAT), a JSON export
file, or a raw binary section dump via :mod:`emtrace.loading`, optionally
extracts an expected-output test section, and delegates stream decoding and
formatting to :func:`emtrace_core.stream.engine.process_stream`.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal

from emtrace_core.errors import Issue
from emtrace_core.section.records import DEFAULT_META_SECTION, DEFAULT_TRACE_SECTION
from emtrace_core.stream.decoding import TypeRegistry
from emtrace_core.stream.engine import (
    IssueSink,
    PacketHeaderMode,
    StreamReport,
    default_ostream,
    process_stream,
)

from .exe._lief import find_section_bytes, parse_binary
from .loading import TraceInfoFormat, load_format_info

__all__ = [
    "IssueSink",
    "PacketHeaderMode",
    "RunReport",
    "default_ostream",
    "emtrace",
]


@dataclass
class RunReport(StreamReport):
    """Outcome of processing a trace stream from a file or executable (Tier 2)."""

    #: Captured output (only in test mode, when *test_section_name* is set).
    captured: bytes | None = None
    #: Expected output (only in test mode).
    expected: bytes | None = None


def emtrace(
    trace_info_file: Path,
    file_format: TraceInfoFormat = "auto",
    istream: Callable[[int], bytes] = sys.stdin.buffer.read,
    ostream: Callable[[bytes], Any] = default_ostream,
    section_name: str = DEFAULT_TRACE_SECTION,
    with_src_loc: Literal["none", "absolute", "relative"] = "none",
    src_hyperlinks: bool = False,
    debug_script: bool = False,
    test_section_name: str | None = None,
    trace_sink: Callable[[str], Any] | None = None,
    *,
    meta_section_name: str = DEFAULT_META_SECTION,
    meta_file: Path | None = None,
    packet_header_mode: PacketHeaderMode = "line",
    load_offset: int | None = None,
    section_address: int | None = None,
    registry: TypeRegistry | None = None,
    drop_undecodable: bool = False,
    issue_sink: IssueSink | None = None,
) -> RunReport:
    """Process a trace stream using metadata from *trace_info_file* (Tier 2).

    *trace_sink* receives internal debug lines when *debug_script* is set
    (defaults to writing them to stderr). *registry* holds the decoders used
    for the type ids (defaults to :func:`emtrace_core.default_registry`).
    Traces containing values that could not be decoded are written with
    placeholders in place of those values, or skipped entirely when
    *drop_undecodable* is set. *issue_sink* receives every issue as soon as
    it occurs (repetitions of an issue are collapsed).

    *meta_section_name* names the optional metadata section (default
    ``.emtmeta``) holding packet headers and other global metadata; *meta_file*
    supplies raw metadata section bytes when *trace_info_file* is a raw binary
    dump. *packet_header_mode* controls when a configured packet header is
    prepended to output: ``"line"`` (default, only when starting on a fresh
    line), ``"always"`` (on every packet), or ``"never"`` (never printed).

    *load_offset* is the runtime ASLR slide of the traced image. It is only
    needed for MGIC records that use absolute pointers; when omitted, it
    defaults to 0 for non-PIE executables and is required otherwise.
    *section_address* overrides the section's link-time virtual address, which
    is otherwise read from the executable or JSON export.
    """
    report = RunReport()

    def emit(issue: Issue) -> None:
        report.add(issue)
        if issue_sink is not None:
            issue_sink(issue)

    def trace(*args: Any) -> None:
        if debug_script:
            text = " ".join(
                "\n".join("[trace] " + line for line in str(arg).split("\n"))
                for arg in args
            )
            if trace_sink is not None:
                trace_sink(text)
            else:
                print(text, file=sys.stderr)

    captured_output: bytearray | None = None
    if test_section_name is not None:
        captured_output = bytearray()
        ostream = captured_output.extend

    expected_output_from_file: bytes | None = None
    if test_section_name is not None and Path(test_section_name).is_file():
        expected_output_from_file = Path(test_section_name).read_bytes().rstrip(b"\x00")

    trace(
        f"Main args: {trace_info_file=} {section_name=} {meta_section_name=} "
        f"{with_src_loc=} {packet_header_mode=} {src_hyperlinks=} "
        f"{test_section_name=} {drop_undecodable=} {load_offset=} "
        f"{section_address=}"
    )

    loaded = load_format_info(
        trace_info_file,
        file_format,
        section_name,
        meta_section_name=meta_section_name,
        meta_file=meta_file,
    )
    for issue in loaded.errors:
        emit(issue)
    for issue in loaded.warnings:
        emit(issue)

    if loaded.payload is None:
        if not report.errors:
            emit(
                Issue.error(
                    f"Unable to get section {section_name} from file "
                    f"{trace_info_file} as {file_format}."
                )
            )
        return report

    expected_output: bytes | None = None
    if test_section_name is not None:
        if expected_output_from_file is not None:
            expected_output = expected_output_from_file
        else:
            section_bytes = find_section_bytes(
                trace_info_file, test_section_name, partial(parse_binary, "exe")
            )
            if section_bytes is not None:
                expected_output = section_bytes.rstrip(b"\x00")
        trace(f"Expected test output: {expected_output}")
        if expected_output is None:
            emit(
                Issue.error(
                    f"Section '{test_section_name}' not found in {trace_info_file}"
                )
            )
            return report

    effective_address = (
        section_address if section_address is not None else loaded.section_address
    )
    _ = process_stream(
        loaded.payload,
        istream,
        ostream,
        meta_data=loaded.meta_payload,
        meta_from_fallback=loaded.meta_from_fallback,
        section_address=effective_address,
        position_independent=loaded.position_independent,
        load_offset=load_offset,
        with_src_loc=with_src_loc,
        packet_header_mode=packet_header_mode,
        registry=registry,
        drop_undecodable=drop_undecodable,
        issue_sink=issue_sink,
        debug_script=debug_script,
        trace_sink=trace_sink,
        report=report,
    )

    if test_section_name is not None:
        assert expected_output is not None
        assert captured_output is not None
        report.captured = bytes(captured_output)
        report.expected = expected_output

    return report
