"""Unit tests for the frame readers used by the runtime engine."""

from __future__ import annotations

from io import BytesIO

from emtrace.errors import Issue
from emtrace.stream.cobs import cobs_get_frame
from emtrace.stream.framing import CobsFrameReader, RawFrameReader

from .builders import cobs_encode


def raw_reader(data: bytes, chunk: int | None = None) -> RawFrameReader:
    stream = BytesIO(data)
    if chunk is None:
        return RawFrameReader(stream.read)
    return RawFrameReader(lambda n: stream.read(min(n, chunk)))


def cobs_reader(data: bytes, *, passthrough: bool = False) -> CobsFrameReader:
    return CobsFrameReader(BytesIO(data).read, passthrough)


def take(reader: RawFrameReader | CobsFrameReader, n: int) -> bytes:
    data = reader.take(n)
    assert data is not None
    return bytes(data)


# ─────────────────────────────────────────────────────────────────────────────
# cobs_get_frame end-of-stream signalling
# ─────────────────────────────────────────────────────────────────────────────


def test_cobs_get_frame_signals_eof_with_none():
    assert cobs_get_frame(BytesIO(b"").read) == (None, b"", None)


def test_cobs_get_frame_empty_frame_is_not_eof():
    assert cobs_get_frame(BytesIO(b"\x01\x00").read) == (b"", b"", None)


# ─────────────────────────────────────────────────────────────────────────────
# RawFrameReader
# ─────────────────────────────────────────────────────────────────────────────


def test_raw_reader_empty_stream():
    reader = raw_reader(b"")
    assert reader.next_frame() == (b"", False)
    assert not reader.bounded
    assert reader.remaining is None
    assert reader.available() == 0


def test_raw_reader_frames_are_byte_ranges():
    reader = raw_reader(b"abcd", chunk=1)
    assert reader.next_frame() == (b"", True)
    assert take(reader, 2) == b"ab"
    assert reader.available() == 0
    assert reader.next_frame() == (b"", True)
    assert take(reader, 2) == b"cd"
    assert reader.next_frame() == (b"", False)


def test_raw_reader_buffer_is_reset_between_frames():
    reader = raw_reader(b"abc")
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"a"
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"b"


def test_raw_reader_ensure_stops_at_end_of_stream():
    reader = raw_reader(b"ab")
    assert reader.next_frame() == (b"", True)
    assert not reader.ensure(3)
    assert reader.available() == 2


def test_raw_reader_cannot_skip_remaining():
    reader = raw_reader(b"abc")
    assert reader.next_frame() == (b"", True)
    passed, status = reader.next_frame(skip_remaining=True)
    assert passed == b""
    assert isinstance(status, Issue)
    assert "resynchronize" in status.message
    # An Issue leaves no current frame behind.
    assert bytes(reader.buffer) == b""
    assert reader.pos == 0
    assert reader.available() == 0
    assert reader.next_frame() == (b"", False)


# ─────────────────────────────────────────────────────────────────────────────
# CobsFrameReader
# ─────────────────────────────────────────────────────────────────────────────


def test_cobs_reader_reads_consecutive_frames():
    reader = cobs_reader(cobs_encode(b"hello") + cobs_encode(b"world"))
    assert reader.bounded
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"hello"
    assert reader.remaining == 5
    assert take(reader, 2) == b"he"
    assert reader.remaining == 3
    assert reader.next_frame() == (b"", True)
    assert take(reader, 5) == b"world"
    assert reader.next_frame() == (b"", False)
    assert bytes(reader.buffer) == b""
    assert reader.remaining == 0


def test_cobs_reader_empty_frame_is_not_eof():
    reader = cobs_reader(cobs_encode(b"") + cobs_encode(b"x"))
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b""
    assert reader.remaining == 0
    assert reader.take(1) is None
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"x"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_bytes():
    reader = cobs_reader(b"junk\x00" + cobs_encode(b"frame"), passthrough=True)
    assert reader.next_frame() == (b"junk", True)
    assert bytes(reader.buffer) == b"frame"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_at_eof():
    reader = cobs_reader(b"tail\x00", passthrough=True)
    assert reader.next_frame() == (b"tail", False)


def test_cobs_reader_error_reports_the_partial_frame():
    # A zero inside a block is a decoding error; the message must contain the
    # bytes decoded so far rather than literal format placeholders.
    reader = cobs_reader(b"\x05a\x00bc\x00")
    passed, status = reader.next_frame()
    assert passed == b""
    assert isinstance(status, Issue)
    assert "zero in block" in status.message
    assert "61 00 62 63" in status.message
    # An Issue leaves no current frame behind.
    assert bytes(reader.buffer) == b""
    assert reader.pos == 0
    assert reader.remaining == 0


def test_cobs_reader_incomplete_frame_without_content():
    reader = cobs_reader(b"\x05")
    _, status = reader.next_frame()
    assert isinstance(status, Issue)
    assert "frame incomplete" in status.message


def test_cobs_reader_skip_remaining_discards_the_current_frame():
    reader = cobs_reader(cobs_encode(b"abcdef") + cobs_encode(b"next"))
    assert reader.next_frame() == (b"", True)
    assert take(reader, 2) == b"ab"
    assert reader.next_frame(skip_remaining=True) == (b"", True)
    assert bytes(reader.buffer) == b"next"
