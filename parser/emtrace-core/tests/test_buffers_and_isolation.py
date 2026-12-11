"""Tests for uniform buffer support (bytes/bytearray/memoryview) and zero deps."""

from __future__ import annotations

import array
import importlib
import pkgutil
import struct
import sys
from collections.abc import Callable

import emtrace_core
import pytest
from emtrace_core._testing import (
    build_mgic_record,
    build_phdr_record,
    build_section,
    build_trce_record,
    cobs_encode,
    encode_delta_pointer,
    leaf,
    record_offsets,
)
from emtrace_core.section.records import (
    MGIC_FLAG_PACKET_HEADER,
    BytesLike,
    MgicRecord,
    TraceRecord,
    detect_byteorder,
    dump_record,
    find_mgic,
    find_phdr,
    iter_records,
    parse_record,
    resolve_packet_header,
)
from emtrace_core.stream.cobs import cobs_decode
from emtrace_core.stream.engine import LoadedTrace, TraceInfo, process_stream
from emtrace_core.stream.framing import ByteReader, frame_args


def _sliced_memoryview(data: bytes) -> memoryview:
    padded = b"\xff\xee\xdd" + data + b"\xcc\xbb"
    return memoryview(padded)[3 : 3 + len(data)]


def _typed_memoryview(data: bytes) -> memoryview:
    # Align length to 4 bytes in an array('I') and slice back to exact length.
    pad = (-len(data)) % 4
    arr = array.array("I")
    arr.frombytes(data + bytes(pad))
    return memoryview(arr).cast("B")[: len(data)]


BUFFER_FACTORIES: list[Callable[[bytes], BytesLike]] = [
    bytes,
    bytearray,
    memoryview,
    _sliced_memoryview,
    _typed_memoryview,
]


@pytest.mark.parametrize("make_buf", BUFFER_FACTORIES)
def test_all_core_record_apis_accept_bytes_bytearray_and_memoryview(
    make_buf: Callable[[bytes], BytesLike],
) -> None:
    mgic_bytes = build_mgic_record(
        alignment_power=2,
        ptr_encoding_id=2,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce_bytes = build_trce_record("x={0}\n", args=[leaf("int", 4)])
    phdr_bytes = build_phdr_record("[{0}] ", args=[leaf("uint32_t", 4)])

    section_raw = build_section([mgic_bytes, trce_bytes], alignment_power=2)
    offsets = record_offsets([mgic_bytes, trce_bytes], alignment_power=2)

    section_buf = make_buf(section_raw)
    meta_buf = make_buf(phdr_bytes)

    assert detect_byteorder(make_buf(b"\x00\x01\x02\x03")) == "little"
    assert detect_byteorder(make_buf(b"\x03\x02\x01\x00")) == "big"

    parsed_mgic = parse_record(section_buf, offsets[0])
    assert parsed_mgic.ok and isinstance(parsed_mgic.value, MgicRecord)
    assert dump_record(section_buf, parsed_mgic)

    parsed_trce = parse_record(section_buf, offsets[1])
    assert parsed_trce.ok and isinstance(parsed_trce.value, TraceRecord)
    assert parsed_trce.value.fmt_string == "x={0}\n"

    all_records = list(iter_records(section_buf))
    assert len(all_records) == 2

    found_mgic = find_mgic(section_buf)
    assert found_mgic is not None and found_mgic.ok

    found_phdr = find_phdr(meta_buf)
    assert len(found_phdr) == 1 and found_phdr[0].ok

    phdr_val, phdr_errs = resolve_packet_header(
        parsed_mgic.value, section_buf, meta_buf
    )
    assert phdr_val is not None and not phdr_errs

    check = emtrace_core.check_section(section_buf, meta_data=meta_buf)
    assert check.ok, check.errors

    summary = emtrace_core.summarize_records(section_buf)
    assert summary.record_counts == {"MGIC": 1, "TRCE": 1}

    exported = emtrace_core.export_section(section_buf, meta_data=meta_buf)
    assert exported.ok and exported.trace_points == 1

    ti = TraceInfo(section_buf)
    assert isinstance(ti.lookup(offsets[1]), TraceRecord)

    loaded = LoadedTrace.from_bytes(section_buf, meta_buf)
    assert isinstance(loaded, LoadedTrace)

    # Stream decoding with buffer objects for section, meta, and stream.
    stream_raw = (
        struct.pack("<I", 7)
        + encode_delta_pointer(offsets[1], offsets[0], 2)
        + struct.pack("<i", -99)
    )
    out = bytearray()
    report = process_stream(
        section_buf,
        make_buf(stream_raw),
        ostream=out.extend,
        meta_data=meta_buf,
    )
    assert report.ok, report.errors
    assert out == b"[7] x=-99\n"

    # ByteReader & cobs_decode on buffer objects.
    framed = frame_args(parsed_trce.value, ByteReader(make_buf(struct.pack("<i", 42))))
    assert framed.error is None
    assert len(framed.args) == 1

    cobs_wire = cobs_encode(b"\x00abc\x00")[:-1]
    assert cobs_decode(make_buf(cobs_wire)) == (b"\x00abc\x00", None)


def test_detect_byteorder_rejects_oversized_memoryview_without_copy() -> None:
    big = memoryview(bytes(1024))
    assert detect_byteorder(big) is None


def test_emtrace_core_has_no_lief_or_emtrace_imports() -> None:
    """Importing every module in emtrace_core must not pull in lief or emtrace."""
    for module_info in pkgutil.walk_packages(
        emtrace_core.__path__, prefix=f"{emtrace_core.__name__}."
    ):
        _ = importlib.import_module(module_info.name)

    assert "lief" not in sys.modules
    assert "emtrace" not in sys.modules
