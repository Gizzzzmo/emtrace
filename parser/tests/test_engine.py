"""Tests of the run engine with synthetic sections and streams."""

from __future__ import annotations

import json
import struct
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from emtrace import __version__
from emtrace.errors import Issue
from emtrace.section.export import export_section
from emtrace.section.loading import TraceInfoFormat
from emtrace.section.records import MGIC_FLAG_PACKET_HEADER
from emtrace.stream.engine import PacketHeaderMode, RunReport, emtrace

from .builders import (
    Entry,
    build_mgic_record,
    build_phdr_record,
    build_section,
    build_trce_record,
    cobs_encode,
    composite,
    encode_delta_pointer,
    encode_pointer,
    leaf,
    leb128,
    record_offsets,
)

PTR = 4


class Section:
    """A section with an MGIC record followed by the given TRCE records."""

    def __init__(
        self,
        *records: bytes,
        encoding_id: int = 0,
        alignment_power: int = 2,
        mgic_version: tuple[int, int] = (1, 0),
        ptr_encoding_id: int = 1,
        ptr_size: int = PTR,
        flags: int = 0,
    ) -> None:
        mgic = build_mgic_record(
            ptr_size=ptr_size,
            encoding_id=encoding_id,
            alignment_power=alignment_power,
            ptr_encoding_id=ptr_encoding_id,
            flags=flags,
            magic_version=mgic_version,
        )
        self.records: list[bytes] = [mgic, *records]
        self.alignment_power: int = alignment_power
        self.ptr_encoding_id: int = ptr_encoding_id
        self.data: bytes = build_section(self.records, alignment_power)
        self.offsets: list[int] = record_offsets(self.records, alignment_power)

    def pointer(self, index: int) -> bytes:
        """The record pointer of record *index* (0 is the MGIC record)."""
        return encode_pointer(self.offsets[index], PTR, self.alignment_power)

    def absolute_pointer(self, index: int, section_address: int) -> bytes:
        """An absolute pointer to record *index* for a section at *section_address*."""
        address = section_address + self.offsets[index]
        return (address >> self.alignment_power).to_bytes(PTR, "little")

    def delta_pointer(self, index: int) -> bytes:
        """An MGIC-relative pointer to record *index*."""
        return encode_delta_pointer(
            self.offsets[index], self.offsets[0], self.alignment_power
        )


def run_bytes(
    tmp_path: Path,
    section: Section,
    stream: bytes,
    reader: Callable[[BytesIO], Callable[[int], bytes]] = lambda s: s.read,
    file_format: TraceInfoFormat = "binary",
    trace_info: Path | None = None,
    **kwargs: Any,
) -> tuple[RunReport, bytes, list[Issue]]:
    if trace_info is None:
        trace_info = tmp_path / "section.bin"
        _ = trace_info.write_bytes(section.data)
    out = bytearray()
    sunk: list[Issue] = []
    report = emtrace(
        trace_info,
        file_format,
        istream=reader(BytesIO(stream)),
        ostream=out.extend,
        issue_sink=sunk.append,
        **kwargs,
    )
    return report, bytes(out), sunk


def run(
    tmp_path: Path,
    section: Section,
    stream: bytes,
    reader: Callable[[BytesIO], Callable[[int], bytes]] = lambda s: s.read,
    file_format: TraceInfoFormat = "binary",
    trace_info: Path | None = None,
    **kwargs: Any,
) -> tuple[RunReport, str, list[Issue]]:
    report, out, sunk = run_bytes(
        tmp_path, section, stream, reader, file_format, trace_info, **kwargs
    )
    return report, out.decode(), sunk


def raw_stream(section: Section, *events: bytes) -> bytes:
    return section.pointer(0) + b"".join(events)


def cobs_stream(section: Section, *events: bytes) -> bytes:
    return b"".join(cobs_encode(e) for e in (section.pointer(0), *events))


def runtime_pointer(section_offset: int, aslr: int) -> bytes:
    """Encode *section_offset* as an absolute runtime address with *aslr*."""
    return ((section_offset + aslr) >> 2).to_bytes(PTR, "little")


INT_RECORD = build_trce_record("{0} and {1}\n", args=[leaf("int", 4), leaf("int", 4)])
STRING_RECORD = build_trce_record(
    "<{0}>\n", args=[leaf("string", 1, "null_terminated")]
)


def test_raw_stream(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 1, -2),
        section.pointer(2) + b"hey\x00",
        section.pointer(1) + struct.pack("<ii", 3, 4),
    )
    report, out, issues = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert issues == []
    assert out == "1 and -2\n<hey>\n3 and 4\n"
    assert report.records == 3


def test_nonzero_aslr_offset(tmp_path: Path):
    section = Section(INT_RECORD)
    aslr = 0x1000
    stream = (
        runtime_pointer(section.offsets[0], aslr)
        + runtime_pointer(section.offsets[1], aslr)
        + struct.pack("<ii", 5, 6)
    )
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_with_section_base(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    load_offset = 0x10_0000
    base = section_address + load_offset
    stream = section.absolute_pointer(1, base) + struct.pack("<ii", 5, 6)
    report, out, _ = run(
        tmp_path,
        section,
        stream,
        section_address=section_address,
        load_offset=load_offset,
    )
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_need_a_load_offset_for_raw_input(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(tmp_path, section, stream, section_address=0x40_0000)
    assert out == ""
    assert any("load_offset" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_use_json_section_metadata(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=False
    )
    assert exported.output is not None
    trace_info = tmp_path / "trace.json"
    _ = trace_info.write_text(json.dumps(exported.output), encoding="utf-8")
    stream = section.absolute_pointer(1, section_address) + struct.pack("<ii", 5, 6)
    report, out, _ = run(
        tmp_path,
        section,
        stream,
        file_format="json",
        trace_info=trace_info,
    )
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_require_load_offset_for_pie_json(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=True
    )
    assert exported.output is not None
    trace_info = tmp_path / "trace.json"
    _ = trace_info.write_text(json.dumps(exported.output), encoding="utf-8")
    stream = section.absolute_pointer(1, section_address) + struct.pack("<ii", 5, 6)
    report, out, _ = run(
        tmp_path,
        section,
        stream,
        file_format="json",
        trace_info=trace_info,
    )
    assert out == ""
    assert any("position-independent" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_accept_a_load_offset_for_pie_json(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    load_offset = 0x10_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=True
    )
    assert exported.output is not None
    trace_info = tmp_path / "trace.json"
    _ = trace_info.write_text(json.dumps(exported.output), encoding="utf-8")
    stream = section.absolute_pointer(1, section_address + load_offset) + struct.pack(
        "<ii", 5, 6
    )
    report, out, _ = run(
        tmp_path,
        section,
        stream,
        file_format="json",
        trace_info=trace_info,
        load_offset=load_offset,
    )
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_need_a_section_address(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(tmp_path, section, stream, load_offset=0)
    assert out == ""
    assert any("section_address" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_require_an_aligned_base(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(
        tmp_path,
        section,
        stream,
        section_address=0x40_0001,
        load_offset=0,
    )
    assert out == ""
    assert any("not aligned" in issue.message for issue in report.errors)


def test_v2_mgic_delta_pointers_do_not_need_calibration(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    stream = (
        section.delta_pointer(1)
        + struct.pack("<ii", 5, 6)
        + section.delta_pointer(2)
        + b"hey\x00"
    )
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n<hey>\n"


def test_v2_mgic_delta_pointers_in_cobs_frames(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    stream = cobs_encode(section.delta_pointer(1) + struct.pack("<ii", 5, 6))
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_mgic_delta_stream_may_be_empty(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    report, out, _ = run(tmp_path, section, b"")
    assert report.ok, report.errors
    assert out == ""


def test_v2_mgic_delta_truncated_varint(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    report, out, _ = run(tmp_path, section, b"\x80")
    assert out == ""
    assert any("record pointer" in issue.message for issue in report.errors)


def test_partial_reads_like_sockets(tmp_path: Path):
    section = Section(INT_RECORD)
    stream = raw_stream(section, section.pointer(1) + struct.pack("<ii", 5, 6))
    report, out, _ = run(
        tmp_path, section, stream, reader=lambda s: lambda n: s.read(1)
    )
    assert report.ok
    assert out == "5 and 6\n"


def test_cobs_stream(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 0, 256),
        section.pointer(2) + b"\x00",
    )
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "0 and 256\n<>\n"


def test_big_endian_record_with_little_endian_pointers(tmp_path: Path):
    be_record = build_trce_record(
        "{0}\n", args=[leaf("int", 4)], size_t_size=4, byteorder="big"
    )
    mgic = build_mgic_record(
        ptr_size=PTR, byteorder="big", size_t_size=4, alignment_power=2
    )
    data = build_section([mgic, be_record], 2)
    offsets = record_offsets([mgic, be_record], 2)
    section = Section()
    section.data, section.offsets, section.alignment_power = data, offsets, 2
    stream = raw_stream(section, section.pointer(1) + struct.pack(">i", -7))
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "-7\n"


def test_unknown_type_id_placeholder_and_deduplicated_warning(tmp_path: Path):
    rec = build_trce_record("{0}|{1:08x}\n", args=[leaf("int", 4), leaf("frob", 2)])
    section = Section(rec)
    event = section.pointer(1) + struct.pack("<i", 1) + b"\xab\xcd"
    report, out, issues = run(
        tmp_path, section, raw_stream(section, event, event, event)
    )
    assert report.ok
    assert out == "1|<frob: unknown type id: ab cd>\n" * 3
    warnings = [i.message for i in issues if i.severity == "warning"]
    assert len(warnings) == 2
    assert (
        "arg 1: unknown type id (type id 'frob') (shown as placeholder)" in warnings[0]
    )
    assert "2 repetition(s)" in warnings[1]


def test_drop_undecodable(tmp_path: Path):
    rec = build_trce_record("{0}\n", args=[leaf("frob", 2)])
    section = Section(rec, INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + b"\x01\x02",
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, issues = run(tmp_path, section, stream, drop_undecodable=True)
    assert report.ok
    assert out == "1 and 2\n"
    assert report.dropped == 1
    assert report.records == 1
    assert any(i.severity == "warning" for i in issues)


def test_c_formatter_with_placeholder(tmp_path: Path):
    rec = build_trce_record(
        "%d %x\n", formatter_id=2, args=[leaf("int", 4), leaf("frob", 1)]
    )
    section = Section(rec)
    report, out, _ = run(
        tmp_path, section, raw_stream(section, section.pointer(1) + bytes(4) + b"\x05")
    )
    assert report.ok
    assert out == "0 <frob: unknown type id: 05>\n"


def test_format_error_is_reported_and_decoding_continues(tmp_path: Path):
    bad = build_trce_record("{5}\n", args=[leaf("int", 4)])
    section = Section(bad, INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + bytes(4),
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "1 and 2\n"
    assert any("Failed to format" in e.message for e in report.errors)


def test_truncated_raw_stream(tmp_path: Path):
    section = Section(INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 1, 2),
        section.pointer(1) + b"\x01",
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "1 and 2\n"
    assert len(report.errors) == 1
    message = report.errors[0].message
    assert "event 2" in message and "arg 0" in message
    assert "^^" in message  # hexdump of the event


def test_truncated_cobs_frame_continues_with_next_frame(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + b"\x01",
        section.pointer(1) + struct.pack("<ii", 3, 4),
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\n"
    assert len(report.errors) == 1


def test_leftover_bytes_in_cobs_frame(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section, section.pointer(1) + struct.pack("<ii", 3, 4) + b"\x09"
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\n"
    assert any("leftover" in e.message for e in report.errors)


def test_cobs_passthrough_stream(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=2)
    stream = (
        b"noise"
        + b"\x00"
        + cobs_encode(section.pointer(0))
        + b"\x00"
        + cobs_encode(section.pointer(1) + struct.pack("<ii", 1, 2))
    )
    report, out, _ = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == "noise1 and 2\n"


def test_empty_cobs_frame_is_an_error_not_eof(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        b"",
        section.pointer(1) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "1 and 2\n"
    assert any("record pointer" in e.message for e in report.errors)


def test_pointer_to_invalid_record(tmp_path: Path):
    broken = build_trce_record("{0}\n", args=[Entry("int", 4, 7)])
    section = Section(broken, INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + bytes(4),
        encode_pointer(len(section.data) + 64 & ~3, PTR, 2),
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == "1 and 2\n"
    messages = [e.message for e in report.errors]
    assert any("invalid flag=7" in m for m in messages)
    assert any("outside of the section" in m for m in messages)


def test_raw_stream_stops_at_undecodable_record(tmp_path: Path):
    section = Section(INT_RECORD)
    stream = raw_stream(
        section,
        encode_pointer(len(section.data) + 64 & ~3, PTR, 2),
        section.pointer(1) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(tmp_path, section, stream)
    assert out == ""
    assert len(report.errors) == 1


def test_length_prefixed_and_nested_values(tmp_path: Path):
    rec = build_trce_record(
        "{0:,*d} {1}\n",
        args=[
            composite("list", 0, [leaf("int", 2)], "length_prefixed"),
            composite(
                "list", 2, [composite("list", 0, [leaf("char", 1)], "length_prefixed")]
            ),
        ],
    )
    section = Section(rec)
    event = (
        section.pointer(1)
        + leb128(3)
        + struct.pack("<3h", 1, -2, 3)
        + leb128(1)
        + b"a"
        + leb128(0)
    )
    report, out, _ = run(tmp_path, section, raw_stream(section, event))
    assert report.ok, report.errors
    assert out == "1,-2,3 [[char(0x61)], []]\n"


def test_structs_and_dicts(tmp_path: Path):
    point = composite("struct", 1, [leaf("int", 4, name="x"), leaf("int", 4, name="y")])
    counts = composite(
        "dict",
        0,
        [leaf("string", 1, "null_terminated"), leaf("unsigned", 2)],
        "length_prefixed",
    )
    rec = build_trce_record("{0.x}/{0[y]} {0} {1:, *=*}\n", args=[point, counts])
    section = Section(rec)
    event = (
        section.pointer(1)
        + struct.pack("<ii", 3, -4)
        + leb128(2)
        + b"a\x00"
        + struct.pack("<H", 1)
        + b"b\x00"
        + struct.pack("<H", 2)
    )
    report, out, _ = run(tmp_path, section, raw_stream(section, event))
    assert report.ok, report.errors
    assert out == "3/-4 {x: 3, y: -4} a=1, b=2\n"


def test_json_export_round_trip(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD)
    exported = export_section(section.data)
    assert exported.ok and exported.output is not None
    json_path = tmp_path / "trace.json"
    _ = json_path.write_text(json.dumps(exported.output))
    stream = raw_stream(section, section.pointer(2) + b"json\x00")
    report, out, _ = run(
        tmp_path, section, stream, file_format="json", trace_info=json_path
    )
    assert report.ok, report.errors
    assert out == "<json>\n"


def test_json_export_of_other_version_is_rejected(tmp_path: Path):
    section = Section(INT_RECORD)
    exported = export_section(section.data)
    assert exported.output is not None
    exported.output["emtrace_version"] = __version__ + ".other"
    json_path = tmp_path / "trace.json"
    _ = json_path.write_text(json.dumps(exported.output))
    report, out, _ = run(
        tmp_path, section, raw_stream(section), file_format="json", trace_info=json_path
    )
    assert out == ""
    assert any("Re-export" in e.message for e in report.errors)


@pytest.mark.parametrize("encoding_id", [0, 1, 2])
def test_empty_stream(tmp_path: Path, encoding_id: int):
    report, out, _ = run(tmp_path, Section(encoding_id=encoding_id), b"")
    assert out == ""
    assert any("MGIC" in e.message for e in report.errors)


def test_debug_script_dumps_byte_trees(tmp_path: Path):
    section = Section(INT_RECORD)
    lines: list[str] = []
    report, _, _ = run(
        tmp_path,
        section,
        raw_stream(section, section.pointer(1) + struct.pack("<ii", 1, 2)),
        debug_script=True,
        trace_sink=lines.append,
    )
    assert report.ok
    text = "\n".join(lines)
    assert "arg 1: 'int'" in text
    assert "values [1, 2]" in text


# ─────────────────────────────────────────────────────────────────────────────
# COBS and COBS passthrough resynchronization (pathological cases)
# ─────────────────────────────────────────────────────────────────────────────


def _v2_passthrough_section(*records: bytes) -> Section:
    return Section(*records, encoding_id=2, mgic_version=(2, 0), ptr_encoding_id=2)


def _pt_frame(payload: bytes) -> bytes:
    """One COBS passthrough frame on the wire: leading 0x00 + COBS body + trailing 0x00."""
    return b"\x00" + cobs_encode(payload)


def _int_event(section: Section, a: int, b: int) -> bytes:
    return section.delta_pointer(1) + struct.pack("<ii", a, b)


def test_cobs_recovers_after_dropped_byte_inside_frame(tmp_path: Path):
    # Plain COBS: a dropped byte inside a multi-byte COBS block causes a
    # premature 0x00 in the block; decoding must stop at the 0x00 and still
    # decode frame 2.
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    f1 = cobs_encode(_int_event(section, 0x01020304, 0x05060708))
    f2 = cobs_encode(_int_event(section, 3, 4))
    # Drop the last non-zero byte inside f1's final COBS block.
    corrupted_f1 = f1[:-2] + b"\x00"
    report, out, _ = run(tmp_path, section, corrupted_f1 + f2)
    assert out == "3 and 4\n"
    assert any("zero in block" in e.message for e in report.errors)


def test_cobs_recovers_after_spurious_zero_byte(tmp_path: Path):
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    f1 = cobs_encode(_int_event(section, 1, 2))
    f2 = cobs_encode(_int_event(section, 3, 4))
    report, out, _ = run(tmp_path, section, b"\x00" + f1 + b"\x00" + f2)
    assert out == "1 and 2\n3 and 4\n"
    assert len(report.errors) == 2
    assert all("zero byte at start of frame" in e.message for e in report.errors)


@pytest.mark.parametrize("encoding_id", [1, 2])
def test_cobs_missing_terminator_at_eof_logs_event_and_reports_error(
    tmp_path: Path, encoding_id: int
):
    section = Section(
        INT_RECORD, encoding_id=encoding_id, mgic_version=(2, 0), ptr_encoding_id=2
    )
    frame = cobs_encode(_int_event(section, 7, 8))[:-1]  # strip trailing 0x00
    stream = (b"hi\x00" + frame) if encoding_id == 2 else frame
    report, out, _ = run(tmp_path, section, stream)
    expected = "hi7 and 8\n" if encoding_id == 2 else "7 and 8\n"
    assert out == expected
    assert any("missing terminating zero byte" in e.message for e in report.errors)


def test_cobs_passthrough_dropped_closing_zero_before_passthrough_and_frame(
    tmp_path: Path,
):
    # Pathological A1: F1 loses its tail + closing 0x00 before "hello\n" + F2.
    # The 0x00 opening F2 terminates the broken F1+"hello\n" run, leaving F2
    # in what normal OUT mode would treat as passthrough.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1[:-3] + b"hello\n" + f2 + b"world\n" + f3
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\nworld\n5 and 6\n"
    assert not report.ok


def test_cobs_passthrough_dropped_zero_from_escaped_null(tmp_path: Path):
    # Pathological A2: dropping one 0x00 from an escaped null 0x00 0x00 turns
    # "b" into a broken frame ending at F1's opening 0x00, placing F1 into
    # what would otherwise be passthrough.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"a\x00b" + f1 + b"c" + f2
    report, out, _ = run(tmp_path, section, stream)
    assert out == "a1 and 2\nc3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_spurious_zero_in_passthrough_text(tmp_path: Path):
    # Pathological A3: a spurious 0x00 in passthrough text flips parity so
    # "world\n" is tried as a frame and F1 lands in OUT mode.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"hello\x00world\n" + f1 + b"after\n" + f2
    report, out, _ = run(tmp_path, section, stream)
    assert out == "hello1 and 2\nafter\n3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_dropped_opening_zero_of_first_frame(tmp_path: Path):
    # Pathological A4: opening 0x00 of F1 is dropped; F1 is passed through,
    # then "hello\n" triggers a frame error at F2's opening 0x00, and F2
    # (sitting in what would otherwise be passthrough) resynchronizes the stream.
    section = _v2_passthrough_section(INT_RECORD)
    f1_body = cobs_encode(_int_event(section, 1, 2))  # missing leading 0x00
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1_body + b"hello\n" + f2 + b"world\n" + f3
    report, out, _ = run_bytes(tmp_path, section, stream)
    assert out.endswith(b"3 and 4\nworld\n5 and 6\n")
    assert not report.ok


def test_cobs_passthrough_spurious_zero_in_frame_followed_by_consecutive_frames(
    tmp_path: Path,
):
    # Pathological B1: a spurious 0x00 splits F1 into F1_a and F1_b, followed
    # by consecutive frames F2 and F3 (separated by 0x00 0x00, which looks like
    # an escaped null). Resync must treat 0x00 0x00 as a possible frame start,
    # recover F2 and F3, and NOT dump F1_b to stdout as passthrough.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    split = len(f1) // 2
    corrupted_f1 = f1[:split] + b"\x00" + f1[split:]
    stream = corrupted_f1 + f2 + f3
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\n5 and 6\n"
    assert len(report.errors) == 2


def test_cobs_passthrough_spurious_zero_in_frame_followed_by_passthrough_and_frame(
    tmp_path: Path,
):
    # Pathological B2: backward parity deduction distinguishes F1's broken tail
    # (deduced as IN -> reported as error, not stdout) from real passthrough
    # "hello\n" (deduced as OUT -> emitted cleanly) before F2.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    split = len(f1) // 2
    corrupted_f1 = f1[:split] + b"\x00" + f1[split:]
    stream = corrupted_f1 + b"hello\n" + f2
    report, out, _ = run(tmp_path, section, stream)
    assert out == "hello\n3 and 4\n"
    assert len(report.errors) == 2


def test_cobs_passthrough_two_corrupted_frames_before_valid_frames(tmp_path: Path):
    # Pathological B3: F1 and F2 both suffer COBS "zero in block" drops
    # back-to-back, followed by F3 behind a 0x00 0x00 boundary.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 0x11121314, 0x15161718))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = (f1[:-2] + b"\x00") + (f2[:-2] + b"\x00") + f3
    report, out, _ = run(tmp_path, section, stream)
    assert out == "5 and 6\n"
    assert len(report.errors) == 2
    assert all("zero in block" in e.message for e in report.errors)


def test_cobs_passthrough_valid_cobs_bad_pointer_between_corrupted_and_valid(
    tmp_path: Path,
):
    # F1 has a COBS error, F2 is valid COBS with a bad record pointer, and F3
    # is valid — all separated by 0x00 0x00. Backward deduction routes F2 to
    # emtrace so its pointer error is reported instead of dumping bytes.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2_bad_ptr = _pt_frame(b"\x7f\x7f\x7f\x7f")
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = (f1[:-2] + b"\x00") + f2_bad_ptr + f3
    report, out, _ = run(tmp_path, section, stream)
    assert out == "5 and 6\n"
    assert any("zero in block" in e.message for e in report.errors)
    assert any("cannot decode the trace" in e.message for e in report.errors)


def test_cobs_passthrough_cobs_valid_decoy_after_dropped_zero(tmp_path: Path):
    # Pathological C1: after a dropped 0x00, b"\x03ab" is valid COBS (decodes
    # to b"ab"), so only emtrace detects the invalid record pointer and triggers
    # desync via skip_remaining=True; F1 immediately after recovers.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"a\x00\x03ab" + f1 + b"c" + f2
    report, out, _ = run(tmp_path, section, stream)
    assert out == "a1 and 2\nc3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_binary_decoy_in_passthrough_preserved_while_desynced(
    tmp_path: Path,
):
    # Pathological C2: while desynced after F1_bad, legitimate binary
    # passthrough b"\x03AB\x00CD" contains valid COBS bytes b"\x03AB" and an
    # escaped null 0x00 0x00. Because resync validates candidate frames at the
    # emtrace layer, b"\x03AB" is NOT falsely treated as a frame.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + b"\x03AB\x00\x00CD" + f2
    report, out, _ = run_bytes(tmp_path, section, stream)
    assert out == b"\x03AB\x00CD3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_leftover_bytes_triggers_desync_and_recovers(tmp_path: Path):
    # Pathological C3: F1 loses its closing 0x00 before COBS-valid passthrough
    # b"\x03xy", creating a single valid COBS frame with leftover bytes whose
    # trailing 0x00 is actually F2's opening 0x00. F1 must still be logged,
    # leftover bytes reported, and F2 + "after\n" + F3 recovered.
    section = _v2_passthrough_section(INT_RECORD)
    f1_no_close = _pt_frame(_int_event(section, 1, 2))[:-1]
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1_no_close + b"\x03xy" + f2 + b"after\n" + f3
    report, out, _ = run(tmp_path, section, stream)
    assert out == "1 and 2\n3 and 4\nafter\n5 and 6\n"
    assert any("leftover" in e.message for e in report.errors)


def test_cobs_passthrough_one_byte_drop_before_consecutive_frame(tmp_path: Path):
    # Pathological C4: dropping 1 byte inside F1's COBS block immediately
    # before F2.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + f2
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_escaped_null_immediately_after_corrupted_frame(
    tmp_path: Path,
):
    # Pathological C10: corrupted F1 followed by an escaped null + "hi\n" + F2
    # preserves the literal null byte in passthrough.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + b"\x00\x00hi\n" + f2
    report, out, _ = run_bytes(tmp_path, section, stream)
    assert out == b"\x00hi\n3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_missing_terminator_at_eof_after_resync(tmp_path: Path):
    # Desynced stream whose only intact frame is at EOF missing its trailing 0x00:
    # still logs the final trace and reports both the earlier error and the
    # missing terminator.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2_no_zero = _pt_frame(_int_event(section, 3, 4))[:-1]
    stream = f1[:-3] + b"hello\n" + f2_no_zero
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\n"
    assert any("missing terminating zero byte" in e.message for e in report.errors)


def test_cobs_passthrough_strictly_reactive_preserves_binary_passthrough(
    tmp_path: Path,
):
    # While synchronized, valid binary passthrough containing 0x00 0x00 +
    # bytes identical to a real encoded trace event + 0x00 0x00 must NOT be
    # misinterpreted as a trace event.
    section = _v2_passthrough_section(INT_RECORD)
    event_body = cobs_encode(_int_event(section, 9, 10))[:-1]
    f1 = _pt_frame(_int_event(section, 1, 2))
    stream = b"bin\x00\x00" + event_body + b"\x00\x00end" + f1
    report, out, _ = run_bytes(tmp_path, section, stream)
    assert report.ok, report.errors
    assert out == b"bin\x00" + event_body + b"\x00end1 and 2\n"


def test_cobs_passthrough_double_corruption_still_recovers_tail(tmp_path: Path):
    # Two separate 0x00 drops in the same stream still recover all intact frames
    # that follow.
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1[:-3] + b"one\n" + f2[:-3] + b"two\n" + f3 + b"tail\n"
    report, out, _ = run(tmp_path, section, stream)
    assert out.endswith("5 and 6\ntail\n")
    assert not report.ok


def test_cobs_passthrough_v1_calibrated_recovers_before_and_after_calibration(
    tmp_path: Path,
):
    # v1 calibrated pointers: corrupted frame before calibration AND corrupted
    # frame with dropped closing 0x00 after calibration both recover.
    section = Section(INT_RECORD, encoding_id=2)
    cal = _pt_frame(section.pointer(0))
    f1 = _pt_frame(section.pointer(1) + struct.pack("<ii", 1, 2))
    f2 = _pt_frame(section.pointer(1) + struct.pack("<ii", 3, 4))
    stream = b"\x00\x05bad\x00" + cal + f1[:-3] + b"text\n" + f2 + b"ok\n"
    report, out, _ = run(tmp_path, section, stream)
    assert out == "3 and 4\nok\n"
    assert not report.ok


# ─────────────────────────────────────────────────────────────────────────────
# Packet headers (MGIC v3 + PHDR in .emtmeta)
# ─────────────────────────────────────────────────────────────────────────────


def _run_with_meta(
    tmp_path: Path,
    section: Section,
    meta: bytes | None,
    stream: bytes,
    *,
    file_format: TraceInfoFormat = "binary",
    **kwargs: Any,
) -> tuple[RunReport, str, list[Issue]]:
    meta_file: Path | None = None
    if meta is not None:
        meta_file = tmp_path / "meta.bin"
        _ = meta_file.write_bytes(meta)
    return run(
        tmp_path,
        section,
        stream,
        file_format=file_format,
        meta_file=meta_file,
        **kwargs,
    )


def test_packet_header_with_independent_formatters_and_indexed_placeholders(
    tmp_path: Path,
):
    # Demonstrates both core motivations:
    # 1. Traces can use NO_FORMAT, C_STYLE_FORMAT, or PY_FORMAT independently.
    # 2. Indexed placeholders {0}/{1} still index the trace's own arguments.
    phdr = build_phdr_record(
        fmt_string="[{0:03d} {1:.1f}s] ",
        formatter_id=0,
        args=[leaf("uint32_t", 4), leaf("double", 8)],
    )
    raw_trace = build_trce_record("literal {not a placeholder}\n", formatter_id=1)
    c_trace = build_trce_record("c=%d\n", formatter_id=2, args=[leaf("int", 4)])
    py_indexed = build_trce_record(
        "py={1},{0}\n", formatter_id=0, args=[leaf("int", 4), leaf("int", 4)]
    )
    section = Section(
        raw_trace,
        c_trace,
        py_indexed,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = (
        struct.pack("<Id", 1, 0.5)
        + section.delta_pointer(1)
        + struct.pack("<Id", 2, 1.5)
        + section.delta_pointer(2)
        + struct.pack("<i", 99)
        + struct.pack("<Id", 3, 2.5)
        + section.delta_pointer(3)
        + struct.pack("<ii", 10, 20)
    )
    report, out, issues = _run_with_meta(tmp_path, section, phdr, stream)
    assert report.ok, report.errors
    assert issues == []
    assert out == (
        "[001 0.5s] literal {not a placeholder}\n[002 1.5s] c=99\n[003 2.5s] py=20,10\n"
    )


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("line", "[001] a b c\n[004] d\n"),
        ("always", "[001] a [002] b [003] c\n[004] d\n"),
        ("never", "a b c\nd\n"),
    ],
)
def test_packet_header_modes_on_partial_lines(
    tmp_path: Path, mode: PacketHeaderMode, expected: str
):
    phdr = build_phdr_record(fmt_string="[{0:03d}] ", args=[leaf("uint32_t", 4)])
    part_a = build_trce_record("a ", formatter_id=1)
    part_b = build_trce_record("b ", formatter_id=1)
    part_c = build_trce_record("c\n", formatter_id=1)
    line_d = build_trce_record("d\n", formatter_id=1)
    section = Section(
        part_a,
        part_b,
        part_c,
        line_d,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = (
        struct.pack("<I", 1)
        + section.delta_pointer(1)
        + struct.pack("<I", 2)
        + section.delta_pointer(2)
        + struct.pack("<I", 3)
        + section.delta_pointer(3)
        + struct.pack("<I", 4)
        + section.delta_pointer(4)
    )
    report, out, _ = _run_with_meta(
        tmp_path, section, phdr, stream, packet_header_mode=mode
    )
    assert report.ok, report.errors
    assert out == expected


def test_packet_header_with_src_loc_puts_location_before_header(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[{0:02d}] ", args=[leaf("uint32_t", 4)])
    part_a = build_trce_record("a ", formatter_id=1, file="/app/main.c", line=10)
    part_b = build_trce_record("b\n", formatter_id=1, file="/app/main.c", line=11)
    multi = build_trce_record("l1\nl2\n", formatter_id=1, file="/app/main.c", line=12)
    section = Section(
        part_a,
        part_b,
        multi,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = (
        struct.pack("<I", 1)
        + section.delta_pointer(1)
        + struct.pack("<I", 2)
        + section.delta_pointer(2)
        + struct.pack("<I", 3)
        + section.delta_pointer(3)
    )

    report_line, out_line, _ = _run_with_meta(
        tmp_path,
        section,
        phdr,
        stream,
        with_src_loc="absolute",
        packet_header_mode="line",
    )
    assert report_line.ok, report_line.errors
    assert out_line == (
        "/app/main.c:10: [01] a b\n/app/main.c:12: [03] l1\n                l2\n"
    )

    report_always, out_always, _ = _run_with_meta(
        tmp_path,
        section,
        phdr,
        stream,
        with_src_loc="absolute",
        packet_header_mode="always",
    )
    assert report_always.ok, report_always.errors
    assert out_always == (
        "/app/main.c:10: [01] a [02] b\n/app/main.c:12: [03] l1\n                l2\n"
    )

    report_never, out_never, _ = _run_with_meta(
        tmp_path,
        section,
        phdr,
        stream,
        with_src_loc="absolute",
        packet_header_mode="never",
    )
    assert report_never.ok, report_never.errors
    assert out_never == (
        "/app/main.c:10: a b\n/app/main.c:12: l1\n                l2\n"
    )


def test_packet_header_variable_length_and_mixed_endianness(tmp_path: Path):
    # Big-endian PHDR with a null-terminated tag + uint16 seq, paired with a
    # little-endian TRCE record.
    phdr = build_phdr_record(
        fmt_string="[{0}#{1}] ",
        args=[leaf("string", 1, "null_terminated"), leaf("uint16_t", 2)],
        size_t_size=4,
        byteorder="big",
    )
    trce = build_trce_record("val={0}\n", args=[leaf("int", 4)], byteorder="little")
    section = Section(
        trce,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = (
        b"ISR\x00"
        + struct.pack(">H", 7)
        + section.delta_pointer(1)
        + struct.pack("<i", -42)
    )
    report, out, _ = _run_with_meta(tmp_path, section, phdr, stream)
    assert report.ok, report.errors
    assert out == "[ISR#7] val=-42\n"


def test_packet_header_zero_args_static_prefix(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[NODE0] ", formatter_id=1, args=[])
    trce = build_trce_record("ok\n", formatter_id=1)
    section = Section(
        trce,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = section.delta_pointer(1)
    report, out, _ = _run_with_meta(tmp_path, section, phdr, stream)
    assert report.ok, report.errors
    assert out == "[NODE0] ok\n"


def test_packet_header_cobs_passthrough_tracks_line_start_and_resyncs(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        encoding_id=2,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    f1 = _pt_frame(
        struct.pack("<I", 1) + section.delta_pointer(1) + struct.pack("<ii", 1, 2)
    )
    f2 = _pt_frame(
        struct.pack("<I", 2) + section.delta_pointer(1) + struct.pack("<ii", 3, 4)
    )
    f3 = _pt_frame(
        struct.pack("<I", 3) + section.delta_pointer(1) + struct.pack("<ii", 5, 6)
    )

    # Passthrough without newline suppresses header in 'line' mode; passthrough
    # ending in newline starts a fresh line so header IS printed.
    clean_stream = b"mid " + f1 + b"fresh\n" + f2
    report, out, _ = _run_with_meta(
        tmp_path, section, phdr, clean_stream, packet_header_mode="line"
    )
    assert report.ok, report.errors
    assert out == "mid 1 and 2\nfresh\n[2] 3 and 4\n"

    report_always, out_always, _ = _run_with_meta(
        tmp_path, section, phdr, clean_stream, packet_header_mode="always"
    )
    assert report_always.ok, report_always.errors
    assert out_always == "mid [1] 1 and 2\nfresh\n[2] 3 and 4\n"

    # Dropped closing zero on f1 followed by passthrough + f2 + f3 resynchronizes
    # through _validate_emtrace_frame with packet_header!
    corrupted_stream = f1[:-3] + b"hello\n" + f2 + b"world\n" + f3
    report_resync, out_resync, _ = _run_with_meta(
        tmp_path, section, phdr, corrupted_stream
    )
    assert out_resync == "[2] 3 and 4\nworld\n[3] 5 and 6\n"
    assert not report_resync.ok


def test_packet_header_json_export_and_whole_file_fallback(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = struct.pack("<I", 42) + section.delta_pointer(1) + struct.pack("<ii", 7, 8)

    # JSON export round-trip
    exported = export_section(section.data, meta_data=phdr)
    assert exported.ok and exported.output is not None
    json_path = tmp_path / "trace.json"
    _ = json_path.write_text(json.dumps(exported.output), encoding="utf-8")
    report_json, out_json, _ = run(
        tmp_path, section, stream, file_format="json", trace_info=json_path
    )
    assert report_json.ok, report_json.errors
    assert out_json == "[42] 7 and 8\n"

    # Whole-file fallback (file_format="auto" with concatenated raw bytes)
    combined = tmp_path / "combined.bin"
    _ = combined.write_bytes(section.data + b"\xde\xad\xbe\xef" + phdr)
    report_auto, out_auto, _ = run(
        tmp_path, section, stream, file_format="auto", trace_info=combined
    )
    assert report_auto.ok, report_auto.errors
    assert out_auto == "[42] 7 and 8\n"


def test_packet_header_errors_and_drop_undecodable(tmp_path: Path):
    # 1. Missing meta_file when MGIC requires a header
    section = Section(
        INT_RECORD,
        encoding_id=1,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    report_missing, out_missing, _ = _run_with_meta(tmp_path, section, None, b"")
    assert out_missing == ""
    assert any("no metadata section" in e.message for e in report_missing.errors)

    # 2. Truncated packet header in COBS recovers on next frame
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    good_event = (
        struct.pack("<I", 2) + section.delta_pointer(1) + struct.pack("<ii", 3, 4)
    )
    stream = cobs_encode(b"\x01\x02") + cobs_encode(good_event)
    report_trunc, out_trunc, _ = _run_with_meta(tmp_path, section, phdr, stream)
    assert out_trunc == "[2] 3 and 4\n"
    assert any("packet header" in e.message for e in report_trunc.errors)

    # 3. Unknown type id in packet header: placeholder, drop_undecodable, and 'never'
    bad_type_phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("frob", 2)])
    ev = cobs_encode(b"\xab\xcd" + section.delta_pointer(1) + struct.pack("<ii", 1, 2))
    report_ph, out_ph, _ = _run_with_meta(tmp_path, section, bad_type_phdr, ev)
    assert report_ph.ok
    assert out_ph == "[<frob: unknown type id: ab cd>] 1 and 2\n"

    report_drop, out_drop, _ = _run_with_meta(
        tmp_path, section, bad_type_phdr, ev, drop_undecodable=True
    )
    assert report_drop.ok
    assert out_drop == ""
    assert report_drop.dropped == 1

    report_never, out_never, _ = _run_with_meta(
        tmp_path,
        section,
        bad_type_phdr,
        ev,
        drop_undecodable=True,
        packet_header_mode="never",
    )
    assert report_never.ok
    assert out_never == "1 and 2\n"
    assert report_never.dropped == 0

    # 4. Bad format string in PHDR fails in 'line', succeeds in 'never'
    bad_fmt_phdr = build_phdr_record(fmt_string="{99} ", args=[leaf("uint32_t", 4)])
    ev_fmt = cobs_encode(
        struct.pack("<I", 1) + section.delta_pointer(1) + struct.pack("<ii", 5, 6)
    )
    report_badfmt, out_badfmt, _ = _run_with_meta(
        tmp_path, section, bad_fmt_phdr, ev_fmt
    )
    assert out_badfmt == ""
    assert any(
        "Failed to format packet header" in e.message for e in report_badfmt.errors
    )

    report_badfmt_never, out_badfmt_never, _ = _run_with_meta(
        tmp_path,
        section,
        bad_fmt_phdr,
        ev_fmt,
        packet_header_mode="never",
    )
    assert report_badfmt_never.ok
    assert out_badfmt_never == "5 and 6\n"


def test_packet_header_debug_script_dumps_header_tree(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = struct.pack("<I", 9) + section.delta_pointer(1) + struct.pack("<ii", 1, 2)
    lines: list[str] = []
    report, out, _ = _run_with_meta(
        tmp_path, section, phdr, stream, debug_script=True, trace_sink=lines.append
    )
    assert report.ok
    assert out == "[9] 1 and 2\n"
    text = "\n".join(lines)
    assert "PHDR:" in text
    assert "header values [9]" in text
    assert "values [1, 2]" in text
