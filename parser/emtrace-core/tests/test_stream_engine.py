"""In-memory tests of the pure-Python stream processing engine."""

from __future__ import annotations

import struct
from collections.abc import Callable
from io import BytesIO
from typing import Any

import pytest
from emtrace_core import __version__
from emtrace_core._testing import (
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
from emtrace_core.errors import Issue
from emtrace_core.section.export import export_section
from emtrace_core.section.records import MGIC_FLAG_PACKET_HEADER
from emtrace_core.stream.engine import (
    LoadedTrace,
    PacketHeaderMode,
    StreamReport,
    process_stream,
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
    section: Section | dict[str, Any] | LoadedTrace,
    stream: bytes,
    reader: Callable[[BytesIO], Callable[[int], bytes]] = lambda s: s.read,
    **kwargs: Any,
) -> tuple[StreamReport, bytes, list[Issue]]:
    trace_info: bytes | dict[str, Any] | LoadedTrace = (
        section.data if isinstance(section, Section) else section
    )
    out = bytearray()
    sunk: list[Issue] = []
    report = process_stream(
        trace_info,
        istream=reader(BytesIO(stream)),
        ostream=out.extend,
        issue_sink=sunk.append,
        **kwargs,
    )
    return report, bytes(out), sunk


def run(
    section: Section | dict[str, Any] | LoadedTrace,
    stream: bytes,
    reader: Callable[[BytesIO], Callable[[int], bytes]] = lambda s: s.read,
    **kwargs: Any,
) -> tuple[StreamReport, str, list[Issue]]:
    report, out, sunk = run_bytes(section, stream, reader, **kwargs)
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


def test_raw_stream():
    section = Section(INT_RECORD, STRING_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 1, -2),
        section.pointer(2) + b"hey\x00",
        section.pointer(1) + struct.pack("<ii", 3, 4),
    )
    report, out, issues = run(section, stream)
    assert report.ok, report.errors
    assert issues == []
    assert out == "1 and -2\n<hey>\n3 and 4\n"
    assert report.records == 3


def test_process_stream_accepts_preloaded_trace_and_raw_bytes_istream():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    loaded = LoadedTrace.from_bytes(memoryview(section.data))
    assert isinstance(loaded, LoadedTrace)
    stream = section.delta_pointer(1) + struct.pack("<ii", 10, 20)
    out = bytearray()
    report = process_stream(loaded, memoryview(stream), ostream=out.extend)
    assert report.ok, report.errors
    assert out == b"10 and 20\n"


def test_nonzero_aslr_offset():
    section = Section(INT_RECORD)
    aslr = 0x1000
    stream = (
        runtime_pointer(section.offsets[0], aslr)
        + runtime_pointer(section.offsets[1], aslr)
        + struct.pack("<ii", 5, 6)
    )
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_with_section_base():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    load_offset = 0x10_0000
    base = section_address + load_offset
    stream = section.absolute_pointer(1, base) + struct.pack("<ii", 5, 6)
    report, out, _ = run(
        section,
        stream,
        section_address=section_address,
        load_offset=load_offset,
    )
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_need_a_load_offset_for_raw_input():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(section, stream, section_address=0x40_0000)
    assert out == ""
    assert any("load_offset" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_use_export_dict_metadata():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=False
    )
    assert exported.output is not None
    stream = section.absolute_pointer(1, section_address) + struct.pack("<ii", 5, 6)
    report, out, _ = run(exported.output, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_require_load_offset_for_pie_export():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=True
    )
    assert exported.output is not None
    stream = section.absolute_pointer(1, section_address) + struct.pack("<ii", 5, 6)
    report, out, _ = run(exported.output, stream)
    assert out == ""
    assert any("position-independent" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_accept_a_load_offset_for_pie_export():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    load_offset = 0x10_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=True
    )
    assert exported.output is not None
    stream = section.absolute_pointer(1, section_address + load_offset) + struct.pack(
        "<ii", 5, 6
    )
    report, out, _ = run(exported.output, stream, load_offset=load_offset)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_need_a_section_address():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(section, stream, load_offset=0)
    assert out == ""
    assert any("section_address" in issue.message for issue in report.errors)


def test_v2_absolute_pointers_require_an_aligned_base():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    stream = section.absolute_pointer(1, 0x40_0000) + struct.pack("<ii", 5, 6)
    report, out, _ = run(section, stream, section_address=0x40_0001, load_offset=0)
    assert out == ""
    assert any("not aligned" in issue.message for issue in report.errors)


def test_v2_mgic_delta_pointers_do_not_need_calibration():
    section = Section(INT_RECORD, STRING_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    stream = (
        section.delta_pointer(1)
        + struct.pack("<ii", 5, 6)
        + section.delta_pointer(2)
        + b"hey\x00"
    )
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n<hey>\n"


def test_v2_mgic_delta_pointers_in_cobs_frames():
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    stream = cobs_encode(section.delta_pointer(1) + struct.pack("<ii", 5, 6))
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_mgic_delta_stream_may_be_empty():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    report, out, _ = run(section, b"")
    assert report.ok, report.errors
    assert out == ""


def test_v2_mgic_delta_truncated_varint():
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=2)
    report, out, _ = run(section, b"\x80")
    assert out == ""
    assert any("record pointer" in issue.message for issue in report.errors)


def test_partial_reads_like_sockets():
    section = Section(INT_RECORD)
    stream = raw_stream(section, section.pointer(1) + struct.pack("<ii", 5, 6))
    report, out, _ = run(section, stream, reader=lambda s: lambda n: s.read(1))
    assert report.ok
    assert out == "5 and 6\n"


def test_cobs_stream():
    section = Section(INT_RECORD, STRING_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 0, 256),
        section.pointer(2) + b"\x00",
    )
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "0 and 256\n<>\n"


def test_big_endian_record_with_little_endian_pointers():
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
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "-7\n"


def test_unknown_type_id_placeholder_and_deduplicated_warning():
    rec = build_trce_record("{0}|{1:08x}\n", args=[leaf("int", 4), leaf("frob", 2)])
    section = Section(rec)
    event = section.pointer(1) + struct.pack("<i", 1) + b"\xab\xcd"
    report, out, issues = run(section, raw_stream(section, event, event, event))
    assert report.ok
    assert out == "1|<frob: unknown type id: ab cd>\n" * 3
    warnings = [i.message for i in issues if i.severity == "warning"]
    assert len(warnings) == 2
    assert (
        "arg 1: unknown type id (type id 'frob') (shown as placeholder)" in warnings[0]
    )
    assert "2 repetition(s)" in warnings[1]


def test_drop_undecodable():
    rec = build_trce_record("{0}\n", args=[leaf("frob", 2)])
    section = Section(rec, INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + b"\x01\x02",
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, issues = run(section, stream, drop_undecodable=True)
    assert report.ok
    assert out == "1 and 2\n"
    assert report.dropped == 1
    assert report.records == 1
    assert any(i.severity == "warning" for i in issues)


def test_c_formatter_with_placeholder():
    rec = build_trce_record(
        "%d %x\n", formatter_id=2, args=[leaf("int", 4), leaf("frob", 1)]
    )
    section = Section(rec)
    report, out, _ = run(
        section, raw_stream(section, section.pointer(1) + bytes(4) + b"\x05")
    )
    assert report.ok
    assert out == "0 <frob: unknown type id: 05>\n"


def test_format_error_is_reported_and_decoding_continues():
    bad = build_trce_record("{5}\n", args=[leaf("int", 4)])
    section = Section(bad, INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + bytes(4),
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(section, stream)
    assert out == "1 and 2\n"
    assert any("Failed to format" in e.message for e in report.errors)


def test_truncated_raw_stream():
    section = Section(INT_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 1, 2),
        section.pointer(1) + b"\x01",
    )
    report, out, _ = run(section, stream)
    assert out == "1 and 2\n"
    assert len(report.errors) == 1
    message = report.errors[0].message
    assert "event 2" in message and "arg 0" in message
    assert "^^" in message


def test_truncated_cobs_frame_continues_with_next_frame():
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + b"\x01",
        section.pointer(1) + struct.pack("<ii", 3, 4),
    )
    report, out, _ = run(section, stream)
    assert out == "3 and 4\n"
    assert len(report.errors) == 1


def test_leftover_bytes_in_cobs_frame():
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section, section.pointer(1) + struct.pack("<ii", 3, 4) + b"\x09"
    )
    report, out, _ = run(section, stream)
    assert out == "3 and 4\n"
    assert any("leftover" in e.message for e in report.errors)


def test_cobs_passthrough_stream():
    section = Section(INT_RECORD, encoding_id=2)
    stream = (
        b"noise"
        + b"\x00"
        + cobs_encode(section.pointer(0))
        + b"\x00"
        + cobs_encode(section.pointer(1) + struct.pack("<ii", 1, 2))
    )
    report, out, _ = run(section, stream)
    assert report.ok, report.errors
    assert out == "noise1 and 2\n"


def test_empty_cobs_frame_is_an_error_not_eof():
    section = Section(INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        b"",
        section.pointer(1) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(section, stream)
    assert out == "1 and 2\n"
    assert any("record pointer" in e.message for e in report.errors)


def test_pointer_to_invalid_record():
    broken = build_trce_record("{0}\n", args=[Entry("int", 4, 7)])
    section = Section(broken, INT_RECORD, encoding_id=1)
    stream = cobs_stream(
        section,
        section.pointer(1) + bytes(4),
        encode_pointer(len(section.data) + 64 & ~3, PTR, 2),
        section.pointer(2) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(section, stream)
    assert out == "1 and 2\n"
    messages = [e.message for e in report.errors]
    assert any("invalid flag=7" in m for m in messages)
    assert any("outside of the section" in m for m in messages)


def test_raw_stream_stops_at_undecodable_record():
    section = Section(INT_RECORD)
    stream = raw_stream(
        section,
        encode_pointer(len(section.data) + 64 & ~3, PTR, 2),
        section.pointer(1) + struct.pack("<ii", 1, 2),
    )
    report, out, _ = run(section, stream)
    assert out == ""
    assert len(report.errors) == 1


def test_length_prefixed_and_nested_values():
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
    report, out, _ = run(section, raw_stream(section, event))
    assert report.ok, report.errors
    assert out == "1,-2,3 [[char(0x61)], []]\n"


def test_structs_and_dicts():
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
    report, out, _ = run(section, raw_stream(section, event))
    assert report.ok, report.errors
    assert out == "3/-4 {x: 3, y: -4} a=1, b=2\n"


def test_export_dict_round_trip():
    section = Section(INT_RECORD, STRING_RECORD)
    exported = export_section(section.data)
    assert exported.ok and exported.output is not None
    stream = raw_stream(section, section.pointer(2) + b"json\x00")
    report, out, _ = run(exported.output, stream)
    assert report.ok, report.errors
    assert out == "<json>\n"


def test_export_dict_of_other_version_is_rejected():
    section = Section(INT_RECORD)
    exported = export_section(section.data)
    assert exported.output is not None
    exported.output["emtrace_core_version"] = __version__ + ".other"
    report, out, _ = run(exported.output, raw_stream(section))
    assert out == ""
    assert any("Re-export" in e.message for e in report.errors)


@pytest.mark.parametrize("encoding_id", [0, 1, 2])
def test_empty_stream(encoding_id: int):
    report, out, _ = run(Section(encoding_id=encoding_id), b"")
    assert out == ""
    assert any("MGIC" in e.message for e in report.errors)


def test_debug_script_dumps_byte_trees():
    section = Section(INT_RECORD)
    lines: list[str] = []
    report, _, _ = run(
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
    return b"\x00" + cobs_encode(payload)


def _int_event(section: Section, a: int, b: int) -> bytes:
    return section.delta_pointer(1) + struct.pack("<ii", a, b)


def test_cobs_recovers_after_dropped_byte_inside_frame():
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    f1 = cobs_encode(_int_event(section, 0x01020304, 0x05060708))
    f2 = cobs_encode(_int_event(section, 3, 4))
    corrupted_f1 = f1[:-2] + b"\x00"
    report, out, _ = run(section, corrupted_f1 + f2)
    assert out == "3 and 4\n"
    assert any("zero in block" in e.message for e in report.errors)


def test_cobs_recovers_after_spurious_zero_byte():
    section = Section(INT_RECORD, encoding_id=1, mgic_version=(2, 0), ptr_encoding_id=2)
    f1 = cobs_encode(_int_event(section, 1, 2))
    f2 = cobs_encode(_int_event(section, 3, 4))
    report, out, _ = run(section, b"\x00" + f1 + b"\x00" + f2)
    assert out == "1 and 2\n3 and 4\n"
    assert len(report.errors) == 2
    assert all("zero byte at start of frame" in e.message for e in report.errors)


@pytest.mark.parametrize("encoding_id", [1, 2])
def test_cobs_missing_terminator_at_eof_logs_event_and_reports_error(encoding_id: int):
    section = Section(
        INT_RECORD, encoding_id=encoding_id, mgic_version=(2, 0), ptr_encoding_id=2
    )
    frame = cobs_encode(_int_event(section, 7, 8))[:-1]
    stream = (b"hi\x00" + frame) if encoding_id == 2 else frame
    report, out, _ = run(section, stream)
    expected = "hi7 and 8\n" if encoding_id == 2 else "7 and 8\n"
    assert out == expected
    assert any("missing terminating zero byte" in e.message for e in report.errors)


def test_cobs_passthrough_dropped_closing_zero_before_passthrough_and_frame():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1[:-3] + b"hello\n" + f2 + b"world\n" + f3
    report, out, _ = run(section, stream)
    assert out == "3 and 4\nworld\n5 and 6\n"
    assert not report.ok


def test_cobs_passthrough_dropped_zero_from_escaped_null():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"a\x00b" + f1 + b"c" + f2
    report, out, _ = run(section, stream)
    assert out == "a1 and 2\nc3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_spurious_zero_in_passthrough_text():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"hello\x00world\n" + f1 + b"after\n" + f2
    report, out, _ = run(section, stream)
    assert out == "hello1 and 2\nafter\n3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_dropped_opening_zero_of_first_frame():
    section = _v2_passthrough_section(INT_RECORD)
    f1_body = cobs_encode(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1_body + b"hello\n" + f2 + b"world\n" + f3
    report, out, _ = run_bytes(section, stream)
    assert out.endswith(b"3 and 4\nworld\n5 and 6\n")
    assert not report.ok


def test_cobs_passthrough_spurious_zero_in_frame_followed_by_consecutive_frames():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    split = len(f1) // 2
    corrupted_f1 = f1[:split] + b"\x00" + f1[split:]
    stream = corrupted_f1 + f2 + f3
    report, out, _ = run(section, stream)
    assert out == "3 and 4\n5 and 6\n"
    assert len(report.errors) == 2


def test_cobs_passthrough_spurious_zero_in_frame_followed_by_passthrough_and_frame():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    split = len(f1) // 2
    corrupted_f1 = f1[:split] + b"\x00" + f1[split:]
    stream = corrupted_f1 + b"hello\n" + f2
    report, out, _ = run(section, stream)
    assert out == "hello\n3 and 4\n"
    assert len(report.errors) == 2


def test_cobs_passthrough_two_corrupted_frames_before_valid_frames():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 0x11121314, 0x15161718))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = (f1[:-2] + b"\x00") + (f2[:-2] + b"\x00") + f3
    report, out, _ = run(section, stream)
    assert out == "5 and 6\n"
    assert len(report.errors) == 2
    assert all("zero in block" in e.message for e in report.errors)


def test_cobs_passthrough_valid_cobs_bad_pointer_between_corrupted_and_valid():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2_bad_ptr = _pt_frame(b"\x7f\x7f\x7f\x7f")
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = (f1[:-2] + b"\x00") + f2_bad_ptr + f3
    report, out, _ = run(section, stream)
    assert out == "5 and 6\n"
    assert any("zero in block" in e.message for e in report.errors)
    assert any("cannot decode the trace" in e.message for e in report.errors)


def test_cobs_passthrough_cobs_valid_decoy_after_dropped_zero():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = b"a\x00\x03ab" + f1 + b"c" + f2
    report, out, _ = run(section, stream)
    assert out == "a1 and 2\nc3 and 4\n"
    assert not report.ok


def test_cobs_passthrough_binary_decoy_in_passthrough_preserved_while_desynced():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + b"\x03AB\x00\x00CD" + f2
    report, out, _ = run_bytes(section, stream)
    assert out == b"\x03AB\x00CD3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_leftover_bytes_triggers_desync_and_recovers():
    section = _v2_passthrough_section(INT_RECORD)
    f1_no_close = _pt_frame(_int_event(section, 1, 2))[:-1]
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1_no_close + b"\x03xy" + f2 + b"after\n" + f3
    report, out, _ = run(section, stream)
    assert out == "1 and 2\n3 and 4\nafter\n5 and 6\n"
    assert any("leftover" in e.message for e in report.errors)


def test_cobs_passthrough_one_byte_drop_before_consecutive_frame():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + f2
    report, out, _ = run(section, stream)
    assert out == "3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_escaped_null_immediately_after_corrupted_frame():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 0x01020304, 0x05060708))
    f2 = _pt_frame(_int_event(section, 3, 4))
    stream = (f1[:-2] + b"\x00") + b"\x00\x00hi\n" + f2
    report, out, _ = run_bytes(section, stream)
    assert out == b"\x00hi\n3 and 4\n"
    assert len(report.errors) == 1
    assert "zero in block" in report.errors[0].message


def test_cobs_passthrough_missing_terminator_at_eof_after_resync():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2_no_zero = _pt_frame(_int_event(section, 3, 4))[:-1]
    stream = f1[:-3] + b"hello\n" + f2_no_zero
    report, out, _ = run(section, stream)
    assert out == "3 and 4\n"
    assert any("missing terminating zero byte" in e.message for e in report.errors)


def test_cobs_passthrough_strictly_reactive_preserves_binary_passthrough():
    section = _v2_passthrough_section(INT_RECORD)
    event_body = cobs_encode(_int_event(section, 9, 10))[:-1]
    f1 = _pt_frame(_int_event(section, 1, 2))
    stream = b"bin\x00\x00" + event_body + b"\x00\x00end" + f1
    report, out, _ = run_bytes(section, stream)
    assert report.ok, report.errors
    assert out == b"bin\x00" + event_body + b"\x00end1 and 2\n"


def test_cobs_passthrough_double_corruption_still_recovers_tail():
    section = _v2_passthrough_section(INT_RECORD)
    f1 = _pt_frame(_int_event(section, 1, 2))
    f2 = _pt_frame(_int_event(section, 3, 4))
    f3 = _pt_frame(_int_event(section, 5, 6))
    stream = f1[:-3] + b"one\n" + f2[:-3] + b"two\n" + f3 + b"tail\n"
    report, out, _ = run(section, stream)
    assert out.endswith("5 and 6\ntail\n")
    assert not report.ok


def test_cobs_passthrough_v1_calibrated_recovers_before_and_after_calibration():
    section = Section(INT_RECORD, encoding_id=2)
    cal = _pt_frame(section.pointer(0))
    f1 = _pt_frame(section.pointer(1) + struct.pack("<ii", 1, 2))
    f2 = _pt_frame(section.pointer(1) + struct.pack("<ii", 3, 4))
    stream = b"\x00\x05bad\x00" + cal + f1[:-3] + b"text\n" + f2 + b"ok\n"
    report, out, _ = run(section, stream)
    assert out == "3 and 4\nok\n"
    assert not report.ok


# ─────────────────────────────────────────────────────────────────────────────
# Packet headers (MGIC v3 + PHDR in .emtmeta)
# ─────────────────────────────────────────────────────────────────────────────


def test_packet_header_with_independent_formatters_and_indexed_placeholders():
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
    report, out, issues = run(section, stream, meta_data=phdr)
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
def test_packet_header_modes_on_partial_lines(mode: PacketHeaderMode, expected: str):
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
    report, out, _ = run(section, stream, meta_data=phdr, packet_header_mode=mode)
    assert report.ok, report.errors
    assert out == expected


def test_packet_header_with_src_loc_puts_location_before_header():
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

    report_line, out_line, _ = run(
        section,
        stream,
        meta_data=phdr,
        with_src_loc="absolute",
        packet_header_mode="line",
    )
    assert report_line.ok, report_line.errors
    assert out_line == (
        "/app/main.c:10: [01] a b\n/app/main.c:12: [03] l1\n                l2\n"
    )

    report_always, out_always, _ = run(
        section,
        stream,
        meta_data=phdr,
        with_src_loc="absolute",
        packet_header_mode="always",
    )
    assert report_always.ok, report_always.errors
    assert out_always == (
        "/app/main.c:10: [01] a [02] b\n/app/main.c:12: [03] l1\n                l2\n"
    )

    report_never, out_never, _ = run(
        section,
        stream,
        meta_data=phdr,
        with_src_loc="absolute",
        packet_header_mode="never",
    )
    assert report_never.ok, report_never.errors
    assert out_never == (
        "/app/main.c:10: a b\n/app/main.c:12: l1\n                l2\n"
    )


def test_packet_header_variable_length_and_mixed_endianness():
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
    report, out, _ = run(section, stream, meta_data=phdr)
    assert report.ok, report.errors
    assert out == "[ISR#7] val=-42\n"


def test_packet_header_zero_args_static_prefix():
    phdr = build_phdr_record(fmt_string="[NODE0] ", formatter_id=1, args=[])
    trce = build_trce_record("ok\n", formatter_id=1)
    section = Section(
        trce,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = section.delta_pointer(1)
    report, out, _ = run(section, stream, meta_data=phdr)
    assert report.ok, report.errors
    assert out == "[NODE0] ok\n"


def test_packet_header_cobs_passthrough_tracks_line_start_and_resyncs():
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

    clean_stream = b"mid " + f1 + b"fresh\n" + f2
    report, out, _ = run(
        section, clean_stream, meta_data=phdr, packet_header_mode="line"
    )
    assert report.ok, report.errors
    assert out == "mid 1 and 2\nfresh\n[2] 3 and 4\n"

    report_always, out_always, _ = run(
        section, clean_stream, meta_data=phdr, packet_header_mode="always"
    )
    assert report_always.ok, report_always.errors
    assert out_always == "mid [1] 1 and 2\nfresh\n[2] 3 and 4\n"

    corrupted_stream = f1[:-3] + b"hello\n" + f2 + b"world\n" + f3
    report_resync, out_resync, _ = run(section, corrupted_stream, meta_data=phdr)
    assert out_resync == "[2] 3 and 4\nworld\n[3] 5 and 6\n"
    assert not report_resync.ok


def test_packet_header_export_dict_and_fallback_bytes():
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = struct.pack("<I", 42) + section.delta_pointer(1) + struct.pack("<ii", 7, 8)

    exported = export_section(section.data, meta_data=phdr)
    assert exported.ok and exported.output is not None
    report_json, out_json, _ = run(exported.output, stream)
    assert report_json.ok, report_json.errors
    assert out_json == "[42] 7 and 8\n"

    combined = section.data + b"\xde\xad\xbe\xef" + phdr
    out_fb = bytearray()
    report_fb = process_stream(
        combined,
        stream,
        ostream=out_fb.extend,
        meta_from_fallback=True,
    )
    assert report_fb.ok, report_fb.errors
    assert out_fb == b"[42] 7 and 8\n"


def test_packet_header_errors_and_drop_undecodable():
    section = Section(
        INT_RECORD,
        encoding_id=1,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    report_missing, out_missing, _ = run(section, b"")
    assert out_missing == ""
    assert any("no metadata section" in e.message for e in report_missing.errors)

    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    good_event = (
        struct.pack("<I", 2) + section.delta_pointer(1) + struct.pack("<ii", 3, 4)
    )
    stream = cobs_encode(b"\x01\x02") + cobs_encode(good_event)
    report_trunc, out_trunc, _ = run(section, stream, meta_data=phdr)
    assert out_trunc == "[2] 3 and 4\n"
    assert any("packet header" in e.message for e in report_trunc.errors)

    bad_type_phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("frob", 2)])
    ev = cobs_encode(b"\xab\xcd" + section.delta_pointer(1) + struct.pack("<ii", 1, 2))
    report_ph, out_ph, _ = run(section, ev, meta_data=bad_type_phdr)
    assert report_ph.ok
    assert out_ph == "[<frob: unknown type id: ab cd>] 1 and 2\n"

    report_drop, out_drop, _ = run(
        section, ev, meta_data=bad_type_phdr, drop_undecodable=True
    )
    assert report_drop.ok
    assert out_drop == ""
    assert report_drop.dropped == 1

    report_never, out_never, _ = run(
        section,
        ev,
        meta_data=bad_type_phdr,
        drop_undecodable=True,
        packet_header_mode="never",
    )
    assert report_never.ok
    assert out_never == "1 and 2\n"
    assert report_never.dropped == 0

    bad_fmt_phdr = build_phdr_record(fmt_string="{99} ", args=[leaf("uint32_t", 4)])
    ev_fmt = cobs_encode(
        struct.pack("<I", 1) + section.delta_pointer(1) + struct.pack("<ii", 5, 6)
    )
    report_badfmt, out_badfmt, _ = run(section, ev_fmt, meta_data=bad_fmt_phdr)
    assert out_badfmt == ""
    assert any(
        "Failed to format packet header" in e.message for e in report_badfmt.errors
    )

    report_badfmt_never, out_badfmt_never, _ = run(
        section,
        ev_fmt,
        meta_data=bad_fmt_phdr,
        packet_header_mode="never",
    )
    assert report_badfmt_never.ok
    assert out_badfmt_never == "5 and 6\n"


def test_packet_header_debug_script_dumps_header_tree():
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = struct.pack("<I", 9) + section.delta_pointer(1) + struct.pack("<ii", 1, 2)
    lines: list[str] = []
    report, out, _ = run(
        section, stream, meta_data=phdr, debug_script=True, trace_sink=lines.append
    )
    assert report.ok
    assert out == "[9] 1 and 2\n"
    text = "\n".join(lines)
    assert "PHDR:" in text
    assert "header values [9]" in text
    assert "values [1, 2]" in text
