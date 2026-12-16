"""Pure-Python trace-stream processing engine.

Decodes a runtime trace stream given raw section bytes (or a pre-loaded
:class:`LoadedTrace` / JSON export dict) and an input stream (callable or byte
buffer), writing formatted traces through an output sink.

Each event is decoded in two stages: its bytes are first split into a byte
tree according to the type tree of its trace record
(:mod:`emtrace_core.stream.framing`), which is then turned into Python values
by the decoders registered for the type ids (:mod:`emtrace_core.stream.decoding`).

All failures are returned as :class:`StreamReport` issues (and optionally
passed to an *issue_sink* as they occur) — this module never touches files or
executables and never raises for input problems.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Generator
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from typing import Any, Literal, override

from ..errors import Issue, Report
from ..hexdump import context_hexdump
from ..section.export import load_export
from ..section.records import (
    KNOWN_MGIC_FLAGS,
    PTR_ENCODING_ABSOLUTE,
    PTR_ENCODING_CALIBRATED,
    PTR_ENCODING_MGIC_DELTA,
    BytesLike,
    FormattedRecord,
    MgicRecord,
    PacketHeaderRecord,
    ParsedRecord,
    TraceRecord,
    find_mgic,
    parse_record,
    resolve_packet_header,
)
from .decoding import DecodedArgs, TypeRegistry, default_registry
from .formatters import FORMATTERS
from .framing import (
    CobsFrameReader,
    FramedEvent,
    FrameReader,
    RawFrameReader,
    dump_byte_tree,
    frame_args,
)
from .pointers import (
    MgicDeltaPointerDecoder,
    PointerDecodeError,
    PointerDecoder,
    ShiftedPointerDecoder,
    calibrate_pointer_decoder,
)

__all__ = [
    "IssueSink",
    "LoadedTrace",
    "PacketHeaderMode",
    "StreamReport",
    "TraceInfo",
    "decode_to_events",
    "default_ostream",
    "process_stream",
]

IssueSink = Callable[[Issue], None]
PacketHeaderMode = Literal["line", "always", "never"]


@dataclass
class StreamReport(Report):
    """Outcome of processing a runtime trace stream (Tier 2)."""

    #: Number of traces written to the output.
    records: int = 0
    #: Number of traces not written because they contained undecodable values.
    dropped: int = 0


def default_ostream(b: bytes) -> None:
    """Write *b* to stdout (the default output sink)."""
    _ = sys.stdout.buffer.write(b)
    return sys.stdout.buffer.flush()


def _read_fully(read: Callable[[int], bytes]) -> Callable[[int], bytes]:
    """Wrap *read* so that it only returns fewer than n bytes at the end of input.

    Some sources (e.g. sockets) return fewer bytes than requested whenever
    less data is available at the moment.
    """

    def wrapped(n: int) -> bytes:
        chunks: list[bytes] = []
        got = 0
        while got < n:
            chunk = read(n - got)
            if not chunk:
                break
            chunks.append(chunk)
            got += len(chunk)
        return b"".join(chunks)

    return wrapped


def _describe_record(record: FormattedRecord) -> str:
    kind = "packet header" if isinstance(record, PacketHeaderRecord) else "trace point"
    return f"{kind} {record.fmt_string!r} at {record.location}"


def _record_dedup_tag(record: FormattedRecord) -> str:
    kind = "phdr" if isinstance(record, PacketHeaderRecord) else "trce"
    return f"{kind}:{record.record_start}"


class TraceInfo:
    """On-demand access to the trace records in section bytes or a JSON export."""

    def __init__(
        self,
        section: BytesLike | None,
        records: dict[int, TraceRecord] | None = None,
    ) -> None:
        self._section: bytes | None = bytes(section) if section is not None else None
        self._exported: dict[int, TraceRecord] | None = records
        self._parsed: dict[int, ParsedRecord] = {}

    def lookup(self, section_offset: int) -> TraceRecord | list[Issue]:
        """The trace record at *section_offset*, or the issues preventing its use."""
        where = f"record at section offset {section_offset:#x}"
        if self._exported is not None:
            record = self._exported.get(section_offset)
            if record is None:
                return [Issue.error(f"no trace point in the JSON export at {where}")]
            return record

        assert self._section is not None
        if not 0 <= section_offset < len(self._section):
            return [
                Issue.error(
                    f"{where} is outside of the section (size {len(self._section):#x})"
                )
            ]

        parsed = self._parsed.get(section_offset)

        if parsed is None:
            parsed = parse_record(self._section, section_offset)
            self._parsed[section_offset] = parsed

        if not isinstance(parsed.value, TraceRecord):
            if parsed.framing is not None and parsed.ok:
                return [Issue.error(f"{parsed.label} is not a trace record")]
            return parsed.errors or [Issue.error(f"no trace record at {where}")]

        if not parsed.ok:
            return parsed.errors

        return parsed.value


def _mgic_issues(mgic: MgicRecord) -> list[Issue]:
    """Problems with MGIC metadata that prevent decoding a stream."""
    issues: list[Issue] = []
    valid_encodings = (
        (PTR_ENCODING_ABSOLUTE, PTR_ENCODING_MGIC_DELTA)
        if mgic.version[0] >= 2
        else (PTR_ENCODING_CALIBRATED,)
    )
    if mgic.ptr_encoding_id not in valid_encodings:
        issues.append(Issue.error(f"Unknown pointer encoding: {mgic.ptr_encoding_id}"))
    elif mgic.ptr_size == 0 and mgic.ptr_encoding_id != PTR_ENCODING_MGIC_DELTA:
        issues.append(Issue.error("MGIC record: sizeof(emt_ptr_t) is 0."))
    if mgic.encoding_id not in (0, 1, 2):
        issues.append(Issue.error(f"Unknown encoding: {mgic.encoding_id}"))
    unknown_flags = mgic.flags & ~KNOWN_MGIC_FLAGS
    if mgic.version[0] >= 3 and unknown_flags:
        issues.append(
            Issue.error(
                f"Unknown MGIC flags: {mgic.flags:#x} "
                f"(unsupported flag bits {unknown_flags:#x})"
            )
        )
    return issues


@dataclass
class LoadedTrace:
    """The MGIC record plus the trace records and optional packet header."""

    mgic: MgicRecord
    trces: TraceInfo
    packet_header: PacketHeaderRecord | None = None
    section_address: int | None = None
    position_independent: bool | None = None

    @staticmethod
    def from_bytes(
        payload: BytesLike,
        meta_payload: BytesLike | None = None,
        *,
        meta_from_fallback: bool = False,
        section_address: int | None = None,
        position_independent: bool | None = None,
    ) -> LoadedTrace | list[Issue]:
        """Load trace from section bytes (and optional ``.emtmeta`` bytes)."""
        issues: list[Issue] = []
        section = bytes(payload)
        parsed = find_mgic(section)

        if parsed is None or not isinstance(parsed.value, MgicRecord):
            issues.append(
                Issue.error("Failed to find or parse MGIC record in section data.")
            )
            if parsed is not None:
                issues.extend(parsed.errors)
            return issues
        if not parsed.ok:
            issues.extend(parsed.errors)
            return issues

        mgic = parsed.value
        issues.extend(_mgic_issues(mgic))
        if issues:
            return issues

        packet_header, phdr_errors = resolve_packet_header(
            mgic, section, meta_payload, meta_from_fallback=meta_from_fallback
        )
        if phdr_errors:
            issues.extend(phdr_errors)
            return issues

        return LoadedTrace(
            mgic,
            TraceInfo(section, None),
            packet_header,
            section_address=section_address,
            position_independent=position_independent,
        )

    @staticmethod
    def from_dict(payload: dict[str, Any]) -> LoadedTrace | list[Issue]:
        """Load trace from a JSON export dict."""
        issues: list[Issue] = []
        loaded = load_export(payload)
        issues.extend(loaded.errors)

        if loaded.mgic is None:
            return issues
        mgic, records = loaded.mgic, loaded.records
        issues.extend(_mgic_issues(mgic))
        if issues:
            return issues

        return LoadedTrace(
            mgic,
            TraceInfo(None, records),
            loaded.packet_header,
            section_address=loaded.section_address,
            position_independent=loaded.position_independent,
        )


class _Output:
    """Writes formatted traces, optionally prefixed with source location and header."""

    def __init__(
        self,
        ostream: Callable[[bytes], Any],
        with_src_loc: Literal["none", "absolute", "relative"],
        packet_header_mode: PacketHeaderMode = "line",
    ) -> None:
        self.ostream: Callable[[bytes], Any] = ostream
        self.with_src_loc: Literal["none", "absolute", "relative"] = with_src_loc
        self.packet_header_mode: PacketHeaderMode = packet_header_mode
        self.min_path_length: int = 0
        self.at_line_start: bool = True

    def should_emit_header(self) -> bool:
        if self.packet_header_mode == "always":
            return True
        if self.packet_header_mode == "line":
            return self.at_line_start
        return False

    def write_raw(self, data: bytes) -> None:
        """Write raw passthrough bytes and keep line-start state in sync."""
        if not data:
            return
        _ = self.ostream(data)
        self.at_line_start = data.endswith(b"\n")

    def write(self, formatted: str, record: TraceRecord, header: str = "") -> None:
        prefix = header if (header and self.should_emit_header()) else ""
        combined = prefix + formatted
        if self.with_src_loc == "none":
            if combined:
                _ = self.ostream(combined.encode("utf-8"))
                self.at_line_start = combined.endswith("\n")
            return
        if self.with_src_loc == "absolute":
            path = record.file
        else:
            path = os.path.relpath(record.file, os.getcwd())

        location_string = f"{path}:{record.line}"
        self.min_path_length = max(self.min_path_length, len(location_string))
        location_string = location_string.ljust(self.min_path_length)
        if self.at_line_start:
            _ = self.ostream(f"{location_string}: ".encode())
            location_missing = False
        else:
            location_missing = True

        lines = combined.split("\n")
        self.at_line_start = False
        if lines[-1] == "":
            lines = lines[:-1]
            self.at_line_start = True

        for i, line in enumerate(lines):
            if i == 0:
                pass
            elif location_missing and i == 1:
                _ = self.ostream(f"\n{location_string}: ".encode())
            else:
                _ = self.ostream(("\n" + " " * (2 + self.min_path_length)).encode())
            _ = self.ostream(line.encode("utf-8"))

        if self.at_line_start:
            _ = self.ostream(b"\n")


class _Issues:
    """Reports issues, collapsing repetitions of the same issue."""

    def __init__(self, report: Report, sink: IssueSink | None) -> None:
        self.report: Report = report
        self.sink: IssueSink | None = sink
        self.seen: dict[tuple[str, str], int] = {}

    def emit(self, issue: Issue, dedup_key: str | None = None) -> None:
        if dedup_key is not None:
            key = (issue.severity, dedup_key)
            count = self.seen.get(key, 0)
            self.seen[key] = count + 1
            if count:
                return
        self.report.add(issue)
        if self.sink is not None:
            self.sink(issue)

    def fail(self, message: str) -> None:
        self.emit(Issue.error(message))

    def extend(self, issues: list[Issue]) -> None:
        for issue in issues:
            self.emit(issue)

    def finish(self) -> None:
        repeated = sum(count - 1 for count in self.seen.values() if count > 1)
        if repeated:
            self.emit(
                Issue.warning(
                    f"{repeated} repetition(s) of the issues above were not shown."
                )
            )


def _resolve_section_base(
    mgic: MgicRecord,
    section_address: int | None,
    position_independent: bool | None,
    load_offset: int | None,
) -> tuple[int | None, Issue | None]:
    """Resolve the runtime address of section offset 0 for absolute pointers."""
    if section_address is None:
        return None, Issue.error(
            "The MGIC record uses absolute record pointers, but the section's "
            "link-time address is unknown; pass section_address "
            "(--section-address)."
        )

    if load_offset is None:
        if position_independent is False:
            load_offset = 0
        elif position_independent is True:
            return None, Issue.error(
                "The MGIC record uses absolute record pointers and the image is "
                "position-independent; pass load_offset (--load-offset), the "
                "runtime ASLR slide."
            )
        else:
            return None, Issue.error(
                "The MGIC record uses absolute record pointers and it cannot be "
                "verified that the image is not position-independent; pass "
                "load_offset (--load-offset) explicitly."
            )

    base = section_address + load_offset
    step = 1 << mgic.alignment_power
    if base % step != 0:
        return None, Issue.error(
            f"The runtime section base {base:#x} is not aligned to "
            f"2^{mgic.alignment_power} ({step:#x}); absolute record pointers "
            f"cannot be decoded losslessly."
        )
    return base, None


class _BufferFrameReader(FrameReader):
    """Single-frame in-memory :class:`FrameReader` for validating candidate frames."""

    def __init__(self, data: bytes) -> None:
        super().__init__(bytearray(data))

    @override
    def next_frame(self, skip_remaining: bool = False) -> tuple[bytes, bool | Issue]:
        return b"", False

    @property
    @override
    def bounded(self) -> bool:
        return True

    @property
    @override
    def remaining(self) -> int:
        return len(self.buffer) - self.pos

    @override
    def ensure(self, n: int) -> bool:
        return self.pos + n <= len(self.buffer)

    @override
    def available(self) -> int:
        return len(self.buffer) - self.pos


def _validate_emtrace_frame(
    frame_bytes: bytes,
    pointers: PointerDecoder,
    trace_info: TraceInfo,
    packet_header: PacketHeaderRecord | None = None,
) -> bool:
    """Return whether *frame_bytes* decodes cleanly as a complete trace event."""
    probe = _BufferFrameReader(frame_bytes)
    if packet_header is not None:
        header_event = frame_args(packet_header, probe)
        if header_event.error is not None:
            return False
    try:
        section_offset = pointers.read(probe)
    except PointerDecodeError:
        return False
    if section_offset is None:
        return False
    record = trace_info.lookup(section_offset)
    if isinstance(record, list):
        return False
    event = frame_args(record, probe)
    return event.error is None and probe.remaining == 0


def _prepare_pointers(
    reader: FrameReader,
    mgic: MgicRecord,
    section_address: int | None,
    position_independent: bool | None,
    load_offset: int | None,
    trace: Callable[..., None],
    issues: _Issues,
) -> tuple[PointerDecoder | None, bytes]:
    """Build the pointer decoder for *mgic* and consume any setup frame."""
    if mgic.ptr_encoding_id == PTR_ENCODING_CALIBRATED:
        return _read_mgic_pointer(reader, mgic, trace, issues)

    if mgic.ptr_encoding_id == PTR_ENCODING_MGIC_DELTA:
        return (
            MgicDeltaPointerDecoder(mgic.record_start, 1 << mgic.alignment_power),
            b"",
        )

    if mgic.ptr_encoding_id == PTR_ENCODING_ABSOLUTE:
        base, issue = _resolve_section_base(
            mgic, section_address, position_independent, load_offset
        )
        if issue is not None:
            issues.emit(issue)
            return None, b""
        assert base is not None
        return ShiftedPointerDecoder.absolute(mgic, base), b""

    issues.emit(
        Issue.error(
            f"Unknown pointer encoding id {mgic.ptr_encoding_id} in the MGIC record."
        )
    )
    return None, b""


def _read_mgic_pointer(
    reader: FrameReader,
    mgic: MgicRecord,
    trace: Callable[..., None],
    issues: _Issues,
) -> tuple[PointerDecoder | None, bytes]:
    """Advance past the MGIC-pointer frame and return a calibrated decoder."""
    passed_through = bytearray()
    prev_validator: Callable[[bytes], bool] | None = None
    if isinstance(reader, CobsFrameReader):
        prev_validator = reader.validate_frame
        if prev_validator is None:
            reader.validate_frame = lambda frame: len(frame) == mgic.ptr_size

    try:
        skip = False
        while True:
            pt, status = reader.next_frame(skip_remaining=skip)
            skip = False
            passed_through.extend(pt)
            if isinstance(status, Issue):
                issues.emit(status)
                if reader.bounded:
                    continue
                return None, bytes(passed_through)
            if not status:
                issues.emit(
                    Issue.error(
                        "Stream ended before the address of the MGIC record was read."
                    )
                )
                return None, bytes(passed_through)
            if reader.bounded:
                trace(f"COBS frame: {reader.buffer.hex(' ')}")

            pointers = calibrate_pointer_decoder(reader, mgic)
            if pointers is None:
                issues.emit(
                    Issue.error(
                        f"Stream ended in the middle of the address of the MGIC record "
                        f"(got {reader.buffer.hex(' ')})."
                    )
                )
                if reader.bounded:
                    skip = True
                    continue
                return None, bytes(passed_through)
            return pointers, bytes(passed_through)
    finally:
        if isinstance(reader, CobsFrameReader):
            reader.validate_frame = prev_validator


def decode_to_events(
    reader: FrameReader,
    pointers: PointerDecoder,
    trace_info: TraceInfo,
    report: Report | None,
    issue_sink: IssueSink | None = None,
    trace: Callable[..., None] = lambda *args: None,
    *,
    packet_header: PacketHeaderRecord | None = None,
) -> Generator[bytes | tuple[int, FramedEvent, TraceRecord]]:
    """
    Returns an iterator over all the events read by the given `reader`.
    An event is either a sequence of passed-through bytes,
    or a tuple consisting of the event's 1-based index, a `FramedEvent`,
    and the associated `TraceRecord`, from which it was generated.
    When *packet_header* is set, each yielded `FramedEvent` carries the
    framed header arguments on ``event.header``.
    Issues found while decoding are dumped into the `issue_sink`.

    The reader must already be positioned at the first event, and *pointers*
    must be configured for the stream.
    """

    if report is None:
        report = StreamReport()

    issues = _Issues(report, issue_sink)

    if isinstance(reader, CobsFrameReader) and reader.validate_frame is None:
        reader.validate_frame = partial(
            _validate_emtrace_frame,
            pointers=pointers,
            trace_info=trace_info,
            packet_header=packet_header,
        )

    event_index = 0
    skip = False
    while True:
        passed_through, status = reader.next_frame(skip_remaining=skip)
        skip = False
        if len(passed_through) != 0:
            yield passed_through

        if isinstance(status, Issue):
            # A bounded reader can attempt to resynchronize on subsequent
            # frames. An unbounded reader reports that it cannot resynchronize
            # after a broken frame, which is expected: the error that made us
            # skip was already reported.
            if reader.bounded:
                issues.emit(status)
                continue
            trace(f"Frame reader: {status.describe()}")
            trace("End of stream reached")
            issues.finish()
            return

        if not status:
            trace("End of stream reached")
            issues.finish()
            return

        if reader.bounded:
            trace(f"COBS frame: {reader.buffer.hex(' ')}")

        event_index += 1
        where = f"event {event_index}"

        header_event: FramedEvent | None = None
        if packet_header is not None:
            header_event = frame_args(packet_header, reader)
            if header_event.error is not None:
                issues.emit(_framing_issue(where, packet_header, header_event))
                skip = True
                continue

        try:
            section_offset = pointers.read(reader)
        except PointerDecodeError as error:
            issues.emit(Issue.error(f"{where}: invalid record pointer: {error}"))
            skip = True
        else:
            if section_offset is None:
                issues.emit(
                    Issue.error(
                        f"{where}: stream ended in the middle of a record pointer "
                        f"(got {reader.buffer.hex(' ')})."
                    )
                )
                skip = True
            else:
                record = trace_info.lookup(section_offset)
                if isinstance(record, list):
                    for issue in record:
                        issues.emit(
                            Issue.error(
                                f"{where}: cannot decode the trace at section offset "
                                f"{section_offset:#x}: {issue.describe()}"
                            ),
                            dedup_key=f"{section_offset}:{issue.describe()}",
                        )
                    skip = True
                else:
                    event = frame_args(record, reader)

                    if event.error is not None:
                        issues.emit(_framing_issue(where, record, event))
                        skip = True
                    else:
                        if reader.bounded and reader.remaining:
                            leftover = bytes(reader.buffer[reader.pos :])
                            issues.emit(
                                Issue.error(
                                    f"{where}: {len(leftover)} leftover byte(s) in the COBS frame "
                                    f"after decoding {_describe_record(record)}: "
                                    f"{leftover.hex(' ')}"
                                ),
                                dedup_key=f"leftover:{record.record_start}",
                            )
                            skip = True
                        event.header = header_event
                        yield (event_index, event, record)


def _format_record(
    record: FormattedRecord, values: list[Any], issues: _Issues
) -> str | None:
    formatter = FORMATTERS.get(record.formatter)
    try:
        if formatter is None:
            raise ValueError(f"unknown formatter id {record.formatter}")
        return formatter(record.fmt_string, values)
    except Exception as e:  # noqa: BLE001  # format strings are arbitrary input
        issues.emit(
            Issue.error(
                f"Failed to format {_describe_record(record)} with arguments "
                f"{values!r}: {type(e).__name__}: {e}"
            ),
            dedup_key=f"format:{_record_dedup_tag(record)}:{type(e).__name__}:{e}",
        )
        return None


def _make_trace(
    debug_script: bool, trace_sink: Callable[[str], Any] | None
) -> Callable[..., None]:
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

    return trace


def process_stream(
    trace_info: LoadedTrace | BytesLike | dict[str, Any],
    istream: Callable[[int], bytes] | BytesLike = sys.stdin.buffer.read,
    ostream: Callable[[bytes], Any] = default_ostream,
    *,
    meta_data: BytesLike | None = None,
    meta_from_fallback: bool = False,
    section_address: int | None = None,
    position_independent: bool | None = None,
    load_offset: int | None = None,
    with_src_loc: Literal["none", "absolute", "relative"] = "none",
    packet_header_mode: PacketHeaderMode = "line",
    registry: TypeRegistry | None = None,
    drop_undecodable: bool = False,
    issue_sink: IssueSink | None = None,
    debug_script: bool = False,
    trace_sink: Callable[[str], Any] | None = None,
    report: StreamReport | None = None,
) -> StreamReport:
    """Process a runtime trace stream from in-memory section metadata (Tier 2).

    *trace_info* is either raw ``.emtrace`` section bytes
    (``bytes | bytearray | memoryview``), a JSON export dict (from
    :func:`~emtrace_core.section.export.export_section`), or a pre-loaded
    :class:`LoadedTrace`. *istream* is either a ``read(n) -> bytes`` callable
    or raw stream bytes (``bytes | bytearray | memoryview``).
    """
    if report is None:
        report = StreamReport()
    issues = _Issues(report, issue_sink)
    if registry is None:
        registry = default_registry()
    trace = _make_trace(debug_script, trace_sink)

    if isinstance(trace_info, LoadedTrace):
        loaded_trace: LoadedTrace | list[Issue] = trace_info
    elif isinstance(trace_info, dict):
        loaded_trace = LoadedTrace.from_dict(trace_info)
    else:
        loaded_trace = LoadedTrace.from_bytes(
            trace_info,
            meta_data,
            meta_from_fallback=meta_from_fallback,
            section_address=section_address,
            position_independent=position_independent,
        )

    if isinstance(loaded_trace, list):
        issues.extend(loaded_trace)
        return report

    effective_address = (
        section_address if section_address is not None else loaded_trace.section_address
    )
    effective_pie = (
        position_independent
        if position_independent is not None
        else loaded_trace.position_independent
    )

    mgic = loaded_trace.mgic
    records = loaded_trace.trces
    packet_header = loaded_trace.packet_header
    trace(
        f"MGIC: version={mgic.version[0]}.{mgic.version[1]} ptr_size={mgic.ptr_size} "
        f"alignment_power={mgic.alignment_power} encoding_id={mgic.encoding_id} "
        f"ptr_encoding_id={mgic.ptr_encoding_id} flags={mgic.flags:#x} "
        f"record_start={mgic.record_start:#x}"
    )
    if packet_header is not None:
        trace(f"PHDR: {_describe_record(packet_header)}")

    output = _Output(ostream, with_src_loc, packet_header_mode)
    if isinstance(istream, (bytes, bytearray, memoryview)):
        read_fn: Callable[[int], bytes] = BytesIO(istream).read
    else:
        read_fn = istream
    read = _read_fully(read_fn)

    encoding = mgic.encoding_id
    reader: FrameReader = (
        CobsFrameReader(read, encoding == 2) if encoding else RawFrameReader(read)
    )

    pointers, passed_through = _prepare_pointers(
        reader, mgic, effective_address, effective_pie, load_offset, trace, issues
    )
    if len(passed_through) != 0:
        output.write_raw(passed_through)
    if pointers is None:
        issues.finish()
        return report

    event_iterator = decode_to_events(
        reader,
        pointers,
        records,
        report,
        issue_sink,
        trace,
        packet_header=packet_header,
    )

    for item in event_iterator:
        if isinstance(item, bytes):
            output.write_raw(item)
            continue

        event_index, event, record = item
        where = f"event {event_index}"

        decoded_header: DecodedArgs | None = None
        header_formatted: str | None = ""
        if packet_header is not None and event.header is not None:
            trace(f"{_describe_record(packet_header)}")
            for line in dump_byte_tree(event.header):
                trace(f"  {line}")
            decoded_header = registry.decode_args(event.header, packet_header)
            trace(f"{where}: header values {decoded_header.values!r}")
            _report_decode_problems(issues, packet_header, decoded_header)
            if packet_header_mode != "never":
                header_formatted = _format_record(
                    packet_header, decoded_header.values, issues
                )

        trace(f"{_describe_record(record)}")
        for line in dump_byte_tree(event):
            trace(f"  {line}")

        if event.error is not None:
            issues.emit(_framing_issue(where, record, event))
            if reader.bounded:
                continue
            break

        decoded = registry.decode_args(event, record)
        trace(f"{where}: values {decoded.values!r}")
        _report_decode_problems(issues, record, decoded)

        formatted = _format_record(record, decoded.values, issues)

        if (
            formatted is not None
            and header_formatted is not None
            and record.formatter != 3
        ):
            header_placeholders = (
                output.should_emit_header()
                and decoded_header is not None
                and decoded_header.has_placeholders
            )
            if drop_undecodable and (decoded.has_placeholders or header_placeholders):
                report.dropped += 1
            else:
                output.write(formatted, record, header_formatted)
                report.records += 1

    issues.finish()
    return report


def _framing_issue(where: str, record: FormattedRecord, event: FramedEvent) -> Issue:
    error = event.error
    assert error is not None
    lines = [
        f"{where}: the bytes of {_describe_record(record)} don't match its trace "
        f"record: {' › '.join(error.path)}: {error.message}"
    ]
    if event.args:
        lines.append(f"  successfully split arguments: {len(event.args)}")
    lines += context_hexdump(event.data, error.offset, error.length, indent="  ")
    return Issue.error("\n".join(lines))


def _report_decode_problems(
    issues: _Issues, record: FormattedRecord, decoded: DecodedArgs
) -> None:
    for problem in decoded.problems:
        suffix = " (shown as placeholder)" if problem.placeholder else ""
        issues.emit(
            Issue.warning(
                f"{_describe_record(record)} › {' › '.join(problem.path)}: "
                f"{problem.message} (type id {problem.type_id!r}){suffix}"
            ),
            dedup_key=(
                f"decode:{_record_dedup_tag(record)}:{problem.path}:{problem.message}"
            ),
        )
