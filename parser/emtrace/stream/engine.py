"""Trace-processing engine (the ``run`` command's library core).

Reads the trace information (MGIC record plus trace records) from an
executable section, a JSON export, or raw section bytes, then decodes a
stream of trace events read through the injected *istream* callable and
writes the formatted traces through the injected *ostream* callable.

Each event is decoded in two stages: its bytes are first split into a byte
tree according to the type tree of its trace record
(:mod:`emtrace.stream.framing`), which is then turned into Python values by
the decoders registered for the type ids (:mod:`emtrace.stream.decoding`).

All failures are returned as :class:`RunReport` issues (and optionally passed
to an *issue_sink* as they occur) — this module never prints and never raises
for input problems.
"""

from __future__ import annotations

import enum
import os
import sys
from collections.abc import Callable, Generator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Literal, override

from ..errors import Issue, Report
from ..exe._lief import find_section_bytes, parse_binary
from ..hexdump import context_hexdump
from ..section.export import load_export
from ..section.loading import FormatInfoResult, TraceInfoFormat, load_format_info
from ..section.records import (
    PTR_ENCODING_ABSOLUTE,
    PTR_ENCODING_CALIBRATED,
    PTR_ENCODING_MGIC_DELTA,
    MgicRecord,
    ParsedRecord,
    TraceRecord,
    find_mgic,
    parse_record,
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

__all__ = ["IssueSink", "RunReport", "default_ostream", "emtrace"]

IssueSink = Callable[[Issue], None]


@dataclass
class RunReport(Report):
    """Outcome of processing a trace stream (Tier 2)."""

    #: Number of traces written to the output.
    records: int = 0
    #: Number of traces not written because they contained undecodable values.
    dropped: int = 0
    #: Captured output (only in test mode, when *test_section_name* is set).
    captured: bytes | None = None
    #: Expected output (only in test mode).
    expected: bytes | None = None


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


def _describe_record(record: TraceRecord) -> str:
    return f"trace point {record.fmt_string!r} at {record.location}"


class DecodeError(enum.Enum):
    BadPointer = enum.auto()


class TraceInfo:
    """On-demand access to the trace records in a section or JSON export."""

    def __init__(
        self,
        section: bytes | None,
        records: dict[int, TraceRecord] | None = None,
    ) -> None:
        self._section: bytes | None = section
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
    return issues


@dataclass
class LoadedTrace:
    """The MGIC record plus the trace records it points into."""

    mgic: MgicRecord
    trces: TraceInfo

    @staticmethod
    def from_bytes(payload: bytes) -> LoadedTrace | list[Issue]:
        """Load trace from section bytes."""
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

        mgic, records = parsed.value, None
        issues.extend(_mgic_issues(mgic))
        if issues:
            return issues

        return LoadedTrace(mgic, TraceInfo(section, records))

    @staticmethod
    def from_dict(payload: dict[str, Any]) -> LoadedTrace | list[Issue]:
        """Load trace from a JSON export."""
        issues: list[Issue] = []
        loaded = load_export(payload)
        issues.extend(loaded.errors)

        if loaded.mgic is None:
            return issues
        mgic, section, records = loaded.mgic, None, loaded.records
        issues.extend(_mgic_issues(mgic))
        if issues:
            return issues

        return LoadedTrace(mgic, TraceInfo(section, records))


class _Output:
    """Writes formatted traces, optionally prefixed with their source location."""

    def __init__(
        self,
        ostream: Callable[[bytes], Any],
        with_src_loc: Literal["none", "absolute", "relative"],
    ) -> None:
        self.ostream: Callable[[bytes], Any] = ostream
        self.with_src_loc: Literal["none", "absolute", "relative"] = with_src_loc
        self.min_path_length: int = 0
        self.new_line_missing: bool = True

    def write(self, formatted: str, record: TraceRecord) -> None:
        if self.with_src_loc == "none":
            _ = self.ostream(formatted.encode("utf-8"))
            return
        if self.with_src_loc == "absolute":
            path = record.file
        else:
            path = os.path.relpath(record.file, os.getcwd())

        location_string = f"{path}:{record.line}"
        self.min_path_length = max(self.min_path_length, len(location_string))
        location_string = location_string.ljust(self.min_path_length)
        if self.new_line_missing:
            _ = self.ostream(f"{location_string}: ".encode())
            location_missing = False
        else:
            location_missing = True

        lines = formatted.split("\n")
        self.new_line_missing = False
        if lines[-1] == "":
            lines = lines[:-1]
            self.new_line_missing = True

        for i, line in enumerate(lines):
            if i == 0:
                pass
            elif location_missing and i == 1:
                _ = self.ostream(f"\n{location_string}: ".encode())
            else:
                _ = self.ostream(("\n" + " " * (2 + self.min_path_length)).encode())
            _ = self.ostream(line.encode("utf-8"))

        if self.new_line_missing:
            _ = self.ostream(b"\n")


class _Issues:
    """Reports issues, collapsing repetitions of the same issue."""

    def __init__(self, report: RunReport, sink: IssueSink | None) -> None:
        self.report: RunReport = report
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
    loaded: FormatInfoResult,
    load_offset: int | None,
    section_address: int | None,
) -> tuple[int | None, Issue | None]:
    """Resolve the runtime address of section offset 0 for absolute pointers."""
    address = section_address if section_address is not None else loaded.section_address
    if address is None:
        return None, Issue.error(
            "The MGIC record uses absolute record pointers, but the section's "
            "link-time address is unknown; pass section_address "
            "(--section-address)."
        )

    if load_offset is None:
        if loaded.position_independent is False:
            load_offset = 0
        elif loaded.position_independent is True:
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

    base = address + load_offset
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
) -> bool:
    """Return whether *frame_bytes* decodes cleanly as a complete trace event."""
    probe = _BufferFrameReader(frame_bytes)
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
    loaded: FormatInfoResult,
    load_offset: int | None,
    section_address: int | None,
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
        base, issue = _resolve_section_base(mgic, loaded, load_offset, section_address)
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
    report: RunReport | None,
    issue_sink: IssueSink | None = None,
    trace: Callable[..., None] = lambda *args: None,
) -> Generator[bytes | tuple[int, FramedEvent, TraceRecord]]:
    """
    Returns an iterator over all the events read by the given `reader`.
    An event is either a sequence of passed-through bytes,
    or a tuple consisting of the event's 1-based index, a `FramedEvent`,
    and the associated `TraceRecord`, from which it was generated.
    Issues found while decoding are dumped into the `issue_sink`.

    The reader must already be positioned at the first event, and *pointers*
    must be configured for the stream.
    """

    if report is None:
        report = RunReport()

    issues = _Issues(report, issue_sink)

    if isinstance(reader, CobsFrameReader) and reader.validate_frame is None:
        reader.validate_frame = partial(
            _validate_emtrace_frame, pointers=pointers, trace_info=trace_info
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
                        yield (event_index, event, record)


def emtrace(
    trace_info_file: Path,
    file_format: TraceInfoFormat = "auto",
    istream: Callable[[int], bytes] = sys.stdin.buffer.read,
    ostream: Callable[[bytes], Any] = default_ostream,
    section_name: str = ".emtrace",
    with_src_loc: Literal["none", "absolute", "relative"] = "none",
    src_hyperlinks: bool = False,
    debug_script: bool = False,
    test_section_name: str | None = None,
    trace_sink: Callable[[str], Any] | None = None,
    *,
    load_offset: int | None = None,
    section_address: int | None = None,
    registry: TypeRegistry | None = None,
    drop_undecodable: bool = False,
    issue_sink: IssueSink | None = None,
) -> RunReport:
    """Process a trace stream; return a :class:`RunReport` (Tier 2).

    *trace_sink* receives internal debug lines when *debug_script* is set
    (defaults to writing them to stderr). *registry* holds the decoders used
    for the type ids (defaults to :func:`default_registry`). Traces containing
    values that could not be decoded are written with placeholders in place
    of those values, or skipped entirely when *drop_undecodable* is set.
    *issue_sink* receives every issue as soon as it occurs (repetitions of an
    issue are collapsed).

    *load_offset* is the runtime ASLR slide of the traced image. It is only
    needed for MGIC records that use absolute pointers; when omitted, it
    defaults to 0 for non-PIE executables and is required otherwise.
    *section_address* overrides the section's link-time virtual address, which
    is otherwise read from the executable or JSON export.
    """
    report = RunReport()
    issues = _Issues(report, issue_sink)
    if registry is None:
        registry = default_registry()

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
        f"Main args: {trace_info_file=} {section_name=} {with_src_loc=} "
        f"{src_hyperlinks=} {test_section_name=} {drop_undecodable=} "
        f"{load_offset=} {section_address=}"
    )

    loaded = load_format_info(trace_info_file, file_format, section_name)
    issues.extend(loaded.errors)
    issues.extend(loaded.warnings)

    if loaded.payload is None:
        if not report.errors:
            issues.fail(
                f"Unable to get section {section_name} from file {trace_info_file} "
                f"as {file_format}."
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
            issues.fail(f"Section '{test_section_name}' not found in {trace_info_file}")
            return report

    output = _Output(ostream, with_src_loc)
    if isinstance(loaded.payload, dict):
        loaded_trace = LoadedTrace.from_dict(loaded.payload)
    else:
        loaded_trace = LoadedTrace.from_bytes(loaded.payload)

    if isinstance(loaded_trace, list):
        issues.extend(loaded_trace)
        return report

    mgic = loaded_trace.mgic
    trace_info = loaded_trace.trces
    trace(
        f"MGIC: version={mgic.version[0]}.{mgic.version[1]} ptr_size={mgic.ptr_size} "
        f"alignment_power={mgic.alignment_power} encoding_id={mgic.encoding_id} "
        f"ptr_encoding_id={mgic.ptr_encoding_id} "
        f"record_start={mgic.record_start:#x}"
    )

    read = _read_fully(istream)
    encoding = mgic.encoding_id
    reader: FrameReader = (
        CobsFrameReader(read, encoding == 2) if encoding else RawFrameReader(read)
    )

    pointers, passed_through = _prepare_pointers(
        reader, mgic, loaded, load_offset, section_address, trace, issues
    )
    if len(passed_through) != 0:
        _ = ostream(passed_through)
    if pointers is None:
        issues.finish()
        return report

    event_iterator = decode_to_events(
        reader, pointers, trace_info, report, issue_sink, trace
    )

    for item in event_iterator:
        if isinstance(item, bytes):
            _ = ostream(item)
            continue

        event_index, event, record = item

        trace(f"{_describe_record(record)}")
        for line in dump_byte_tree(event):
            trace(f"  {line}")

        where = f"event {event_index}"
        if event.error is not None:
            issues.emit(_framing_issue(where, record, event))
            if reader.bounded:
                continue
            break

        decoded = registry.decode_args(event, record)
        trace(f"{where}: values {decoded.values!r}")
        _report_decode_problems(issues, record, decoded)

        formatter = FORMATTERS.get(record.formatter)
        try:
            if formatter is None:
                raise ValueError(f"unknown formatter id {record.formatter}")
            formatted = formatter(record.fmt_string, decoded.values)
        except Exception as e:  # noqa: BLE001  # format strings are arbitrary input
            issues.emit(
                Issue.error(
                    f"Failed to format {_describe_record(record)} with arguments "
                    f"{decoded.values!r}: {type(e).__name__}: {e}"
                ),
                dedup_key=f"format:{record.record_start}:{type(e).__name__}:{e}",
            )
            formatted = None

        if formatted is not None:
            if drop_undecodable and decoded.has_placeholders:
                report.dropped += 1
            else:
                output.write(formatted, record)
                report.records += 1

    issues.finish()
    if test_section_name is not None:
        assert expected_output is not None
        assert captured_output is not None
        report.captured = bytes(captured_output)
        report.expected = expected_output

    return report


def _framing_issue(where: str, record: TraceRecord, event: FramedEvent) -> Issue:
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
    issues: _Issues, record: TraceRecord, decoded: DecodedArgs
) -> None:
    for problem in decoded.problems:
        suffix = " (shown as placeholder)" if problem.placeholder else ""
        issues.emit(
            Issue.warning(
                f"{_describe_record(record)} › {' › '.join(problem.path)}: "
                f"{problem.message} (type id {problem.type_id!r}){suffix}"
            ),
            dedup_key=f"decode:{record.record_start}:{problem.path}:{problem.message}",
        )
