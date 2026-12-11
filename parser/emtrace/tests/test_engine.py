"""Tests for the file- and section-aware `emtrace.engine.emtrace` entry point."""

from __future__ import annotations

import json
import struct
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

import emtrace_core
from emtrace.engine import RunReport, emtrace
from emtrace.loading import TraceInfoFormat
from emtrace_core._testing import (
    build_mgic_record,
    build_phdr_record,
    build_section,
    build_trce_record,
    encode_delta_pointer,
    encode_pointer,
    leaf,
    record_offsets,
)
from emtrace_core.errors import Issue
from emtrace_core.section.export import export_section
from emtrace_core.section.records import MGIC_FLAG_PACKET_HEADER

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
        return encode_pointer(self.offsets[index], PTR, self.alignment_power)

    def absolute_pointer(self, index: int, section_address: int) -> bytes:
        address = section_address + self.offsets[index]
        return (address >> self.alignment_power).to_bytes(PTR, "little")

    def delta_pointer(self, index: int) -> bytes:
        return encode_delta_pointer(
            self.offsets[index], self.offsets[0], self.alignment_power
        )


def run(
    tmp_path: Path,
    section: Section,
    stream: bytes,
    reader: Callable[[BytesIO], Callable[[int], bytes]] = lambda s: s.read,
    file_format: TraceInfoFormat = "binary",
    trace_info: Path | None = None,
    **kwargs: Any,
) -> tuple[RunReport, str, list[Issue]]:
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
    return report, out.decode(), sunk


def raw_stream(section: Section, *events: bytes) -> bytes:
    return section.pointer(0) + b"".join(events)


INT_RECORD = build_trce_record("{0} and {1}\n", args=[leaf("int", 4), leaf("int", 4)])
STRING_RECORD = build_trce_record(
    "<{0}>\n", args=[leaf("string", 1, "null_terminated")]
)


def test_raw_binary_file(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD)
    stream = raw_stream(
        section,
        section.pointer(1) + struct.pack("<ii", 1, -2),
        section.pointer(2) + b"hey\x00",
    )
    report, out, issues = run(tmp_path, section, stream)
    assert report.ok, report.errors
    assert issues == []
    assert out == "1 and -2\n<hey>\n"
    assert report.records == 2


def test_json_file_round_trip(tmp_path: Path):
    section = Section(INT_RECORD, STRING_RECORD)
    exported = export_section(section.data)
    assert exported.ok and exported.output is not None
    json_path = tmp_path / "trace.json"
    _ = json_path.write_text(json.dumps(exported.output), encoding="utf-8")
    stream = raw_stream(section, section.pointer(2) + b"json\x00")
    report, out, _ = run(
        tmp_path, section, stream, file_format="json", trace_info=json_path
    )
    assert report.ok, report.errors
    assert out == "<json>\n"


def test_json_file_of_other_core_version_is_rejected(tmp_path: Path):
    section = Section(INT_RECORD)
    exported = export_section(section.data)
    assert exported.output is not None
    exported.output["emtrace_core_version"] = emtrace_core.__version__ + ".other"
    json_path = tmp_path / "trace.json"
    _ = json_path.write_text(json.dumps(exported.output), encoding="utf-8")
    report, out, _ = run(
        tmp_path, section, raw_stream(section), file_format="json", trace_info=json_path
    )
    assert out == ""
    assert any("Re-export" in e.message for e in report.errors)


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
        tmp_path, section, stream, file_format="json", trace_info=trace_info
    )
    assert report.ok, report.errors
    assert out == "5 and 6\n"


def test_v2_absolute_pointers_pie_json_load_offset(tmp_path: Path):
    section = Section(INT_RECORD, mgic_version=(2, 0), ptr_encoding_id=1)
    section_address = 0x40_0000
    load_offset = 0x10_0000
    exported = export_section(
        section.data, section_address=section_address, position_independent=True
    )
    assert exported.output is not None
    trace_info = tmp_path / "trace.json"
    _ = trace_info.write_text(json.dumps(exported.output), encoding="utf-8")

    stream_no_slide = section.absolute_pointer(1, section_address) + struct.pack(
        "<ii", 5, 6
    )
    report_err, out_err, _ = run(
        tmp_path, section, stream_no_slide, file_format="json", trace_info=trace_info
    )
    assert out_err == ""
    assert any("position-independent" in issue.message for issue in report_err.errors)

    stream_with_slide = section.absolute_pointer(
        1, section_address + load_offset
    ) + struct.pack("<ii", 5, 6)
    report_ok, out_ok, _ = run(
        tmp_path,
        section,
        stream_with_slide,
        file_format="json",
        trace_info=trace_info,
        load_offset=load_offset,
    )
    assert report_ok.ok, report_ok.errors
    assert out_ok == "5 and 6\n"


def test_packet_header_meta_file_json_and_whole_file_fallback(tmp_path: Path):
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])
    section = Section(
        INT_RECORD,
        mgic_version=(3, 0),
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
    )
    stream = struct.pack("<I", 42) + section.delta_pointer(1) + struct.pack("<ii", 7, 8)

    # Explicit meta_file alongside raw section file
    meta_path = tmp_path / "meta.bin"
    _ = meta_path.write_bytes(phdr)
    report_meta, out_meta, _ = run(tmp_path, section, stream, meta_file=meta_path)
    assert report_meta.ok, report_meta.errors
    assert out_meta == "[42] 7 and 8\n"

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


def test_test_mode_captures_output_and_reads_expected_file(tmp_path: Path):
    section = Section(INT_RECORD)
    stream = raw_stream(section, section.pointer(1) + struct.pack("<ii", 3, 4))
    expected_file = tmp_path / "expected.txt"
    _ = expected_file.write_bytes(b"3 and 4\n\x00\x00")

    report, out, _ = run(
        tmp_path, section, stream, test_section_name=str(expected_file)
    )
    assert report.ok, report.errors
    assert out == ""  # captured instead of forwarded to ostream
    assert report.captured == b"3 and 4\n"
    assert report.expected == b"3 and 4\n"
