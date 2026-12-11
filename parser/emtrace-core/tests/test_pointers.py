"""Unit tests for decoding runtime-stream pointers into section offsets."""

from __future__ import annotations

from io import BytesIO
from typing import override

import pytest
from emtrace_core._testing import encode_delta_pointer, zigzag
from emtrace_core.section.records import MgicRecord
from emtrace_core.stream.framing import FrameReader, RawFrameReader
from emtrace_core.stream.pointers import (
    FixedSizePointerDecoder,
    MgicDeltaPointerDecoder,
    PointerDecodeError,
    PointerDecoder,
    ShiftedPointerDecoder,
    calibrate_pointer_decoder,
)


def mgic(
    ptr_size: int = 4,
    alignment_power: int = 2,
    record_start: int = 0x1000,
    ptr_encoding_id: int = 0,
    version: tuple[int, int] = (1, 0),
) -> MgicRecord:
    return MgicRecord(
        record_start=record_start,
        magic_offset=0,
        size_t_size=8,
        byteorder="little",
        version=version,
        ptr_size=ptr_size,
        alignment_power=alignment_power,
        encoding_id=0,
        ptr_encoding_id=ptr_encoding_id,
    )


def runtime_pointer(address: int, ptr_size: int, alignment_power: int) -> bytes:
    """The encoded runtime pointer for an absolute *address*."""
    return (address >> alignment_power).to_bytes(ptr_size, "little")


def reader_for(data: bytes) -> FrameReader:
    reader = RawFrameReader(BytesIO(data).read)
    assert reader.next_frame() == (b"", True)
    return reader


@pytest.mark.parametrize(
    ("ptr_size", "alignment_power"),
    [(3, 0), (4, 0), (4, 2), (8, 2)],
)
def test_calibrates_and_decodes_section_offsets(ptr_size: int, alignment_power: int):
    record = mgic(ptr_size, alignment_power)
    runtime_mgic, runtime_trce = 0x2000, 0x2234
    stream = runtime_pointer(runtime_mgic, ptr_size, alignment_power) + runtime_pointer(
        runtime_trce, ptr_size, alignment_power
    )

    reader = reader_for(stream)
    decoder = calibrate_pointer_decoder(reader, record)
    assert decoder is not None
    assert decoder.read(reader) == 0x1234


def test_truncated_mgic_address_returns_no_decoder():
    reader = reader_for(b"\x01\x02")
    assert calibrate_pointer_decoder(reader, mgic(ptr_size=4)) is None


def test_shifted_decoder_with_an_explicit_base():
    decoder = ShiftedPointerDecoder(size=4, scale=4, base=-0x1000)
    assert decoder.decode(memoryview((0x88D).to_bytes(4, "little"))) == 0x1234


def test_absolute_pointer_decoder():
    record = mgic(ptr_size=4, alignment_power=2, ptr_encoding_id=1, version=(2, 0))
    section_base = 0x2_0000
    decoder = ShiftedPointerDecoder.absolute(record, section_base)
    stream = runtime_pointer(section_base + 0x1234, 4, 2)
    assert decoder.read(reader_for(stream)) == 0x1234


@pytest.mark.parametrize(
    ("delta", "alignment_power"),
    [(0, 0), (0x1234, 0), (-0x80, 0), (0x1000, 2), (-0x1000, 2)],
)
def test_mgic_delta_pointer_decoder(delta: int, alignment_power: int):
    mgic_offset = 0x2000
    decoder = MgicDeltaPointerDecoder(mgic_offset, 1 << alignment_power)
    stream = encode_delta_pointer(mgic_offset + delta, mgic_offset, alignment_power)
    assert decoder.read(reader_for(stream)) == mgic_offset + delta


def test_mgic_delta_decoder_reads_multiple_pointers():
    decoder = MgicDeltaPointerDecoder(0x1000, 1)
    stream = b"".join(
        encode_delta_pointer(offset, 0x1000) for offset in (0x1000, 0x1200, 0x0800)
    )
    reader = reader_for(stream)
    assert [decoder.read(reader) for _ in range(3)] == [0x1000, 0x1200, 0x0800]


def test_truncated_delta_pointer_returns_none():
    decoder = MgicDeltaPointerDecoder(0x1000, 1)
    assert decoder.read(reader_for(b"\x80")) is None


def test_overlong_delta_pointer_is_rejected():
    decoder = MgicDeltaPointerDecoder(0x1000, 1)
    with pytest.raises(PointerDecodeError):
        _ = decoder.read(reader_for(b"\x80" * 21))


def test_zigzag_round_trip():
    for value in (0, 1, -1, 0x1234, -0x1234):
        encoded = zigzag(value)
        assert (encoded >> 1) ^ -(encoded & 1) == value


class PlainPointerDecoder(FixedSizePointerDecoder):
    """A fixed-size decoder that needs no calibration (for testing the base class)."""

    @property
    @override
    def size(self) -> int:
        return 4

    @override
    def decode(self, raw: memoryview) -> int:
        return int.from_bytes(raw, "little")


def test_alternate_fixed_decoder():
    decoder: PointerDecoder = PlainPointerDecoder()
    assert decoder.read(reader_for(b"\x34\x12\x00\x00")) == 0x1234


class SingleBytePointerDecoder(PointerDecoder):
    """A variable-length decoder (for testing the ABC without a fixed size)."""

    @override
    def read(self, reader: FrameReader) -> int | None:
        raw = reader.take(1)
        if raw is None:
            return None
        value = raw[0]
        del raw
        return value


def test_alternate_variable_length_decoder():
    decoder: PointerDecoder = SingleBytePointerDecoder()
    assert decoder.read(reader_for(b"\x07")) == 7
