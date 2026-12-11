"""Unit tests for the frame readers used by the runtime engine."""

from __future__ import annotations

from collections.abc import Callable
from io import BytesIO

from emtrace_core._testing import cobs_encode
from emtrace_core.errors import Issue
from emtrace_core.stream.cobs import (
    MISSING_TERMINATOR_ERROR,
    cobs_decode,
    cobs_get_frame,
)
from emtrace_core.stream.framing import CobsFrameReader, RawFrameReader


def raw_reader(data: bytes, chunk: int | None = None) -> RawFrameReader:
    stream = BytesIO(data)
    if chunk is None:
        return RawFrameReader(stream.read)
    return RawFrameReader(lambda n: stream.read(min(n, chunk)))


def cobs_reader(
    data: bytes,
    *,
    passthrough: bool = False,
    validate_frame: Callable[[bytes], bool] | None = None,
    max_resync_buffer: int = 1 << 20,
) -> CobsFrameReader:
    return CobsFrameReader(
        BytesIO(data).read,
        passthrough,
        validate_frame=validate_frame,
        max_resync_buffer=max_resync_buffer,
    )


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
    # A zero inside a block terminates the broken frame at the 0x00 delimiter
    # without consuming bytes of the following frame.
    reader = cobs_reader(b"\x05a\x00" + cobs_encode(b"bc"))
    passed, status = reader.next_frame()
    assert passed == b""
    assert isinstance(status, Issue)
    assert "zero in block" in status.message
    assert "decoded frame until error: 61" in status.message
    # An Issue leaves no current frame behind.
    assert bytes(reader.buffer) == b""
    assert reader.pos == 0
    assert reader.remaining == 0
    # The next frame was not swallowed and decodes cleanly.
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"bc"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_incomplete_frame_without_content():
    reader = cobs_reader(b"\x05")
    _, status = reader.next_frame()
    assert isinstance(status, Issue)
    assert "frame incomplete" in status.message


def test_cobs_reader_incomplete_block_with_partial_content():
    reader = cobs_reader(b"\x05ab")
    _, status = reader.next_frame()
    assert isinstance(status, Issue)
    assert "frame incomplete" in status.message
    assert "61 62" in status.message
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_missing_terminator_at_eof_delivers_frame_then_issue():
    # Complete COBS blocks missing only the trailing 0x00 at EOF: the decoded
    # frame is still delivered, followed by an Issue reporting the missing 0x00.
    reader = cobs_reader(cobs_encode(b"ab")[:-1])
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"ab"
    passed, status = reader.next_frame()
    assert passed == b""
    assert isinstance(status, Issue)
    assert MISSING_TERMINATOR_ERROR in status.message
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_recovers_after_leading_zero():
    reader = cobs_reader(b"\x00" + cobs_encode(b"ok"))
    _, status = reader.next_frame()
    assert isinstance(status, Issue)
    assert "zero byte at start of frame" in status.message
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"ok"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_skip_remaining_discards_the_current_frame():
    reader = cobs_reader(cobs_encode(b"abcdef") + cobs_encode(b"next"))
    assert reader.next_frame() == (b"", True)
    assert take(reader, 2) == b"ab"
    assert reader.next_frame(skip_remaining=True) == (b"", True)
    assert bytes(reader.buffer) == b"next"


# ─────────────────────────────────────────────────────────────────────────────
# cobs_decode & cobs_get_frame edge cases
# ─────────────────────────────────────────────────────────────────────────────


def test_cobs_decode_254_byte_blocks():
    payload_254 = bytes(range(1, 255))
    # C emitter format (no trailing 0x01 after full 0xFF block)
    assert cobs_decode(b"\xff" + payload_254) == (payload_254, None)
    # builders.py format (trailing 0x01 after full 0xFF block)
    assert cobs_decode(cobs_encode(payload_254)[:-1]) == (payload_254, None)
    # 254 non-zero bytes followed by a zero byte
    payload_254_zero = payload_254 + b"\x00"
    assert cobs_decode(cobs_encode(payload_254_zero)[:-1]) == (payload_254_zero, None)


def test_cobs_get_frame_does_not_overread_past_zero():
    stream = BytesIO(b"\x05a\x00" + cobs_encode(b"ok"))
    assert cobs_get_frame(stream.read) == (b"a", b"", "zero in block")
    assert cobs_get_frame(stream.read) == (b"ok", b"", None)
    assert cobs_get_frame(stream.read) == (None, b"", None)


def test_cobs_get_frame_missing_terminator_at_eof():
    assert cobs_get_frame(BytesIO(b"\x03ab").read) == (
        b"ab",
        b"",
        MISSING_TERMINATOR_ERROR,
    )


# ─────────────────────────────────────────────────────────────────────────────
# CobsFrameReader passthrough & resynchronization
# ─────────────────────────────────────────────────────────────────────────────


def test_cobs_reader_passthrough_escaped_nulls():
    stream = (
        b"a\x00\x00b\x00"
        + cobs_encode(b"f1")
        + b"\x00\x00\x00"
        + cobs_encode(b"f2")
        + b"end\x00\x00"
    )
    reader = cobs_reader(stream, passthrough=True)
    assert reader.next_frame() == (b"a\x00b", True)
    assert bytes(reader.buffer) == b"f1"
    assert reader.next_frame() == (b"\x00", True)
    assert bytes(reader.buffer) == b"f2"
    assert reader.next_frame() == (b"end\x00", False)


def test_cobs_reader_passthrough_resync_into_passthrough_content():
    # Dropping F1's closing 0x00 leaves F2 immediately after the 0x00 that
    # terminated the broken F1+text run (where normal OUT mode would treat F2
    # as passthrough).
    f2 = cobs_encode(b"F2")
    f3 = cobs_encode(b"F3")
    stream = b"\x00\x05ahello\x00" + f2 + b"world\x00" + f3
    reader = cobs_reader(
        stream, passthrough=True, validate_frame=lambda b: b in (b"F2", b"F3")
    )

    passed, status = reader.next_frame()
    assert passed == b""
    assert isinstance(status, Issue)

    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"F2"
    assert reader.next_frame() == (b"world", True)
    assert bytes(reader.buffer) == b"F3"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_resync_across_escaped_null():
    # A spurious 0x00 inside F1 leaves F1's tail followed by 0x00 0x00 <F2> 0x00.
    # Once desynchronized, the 0x00 0x00 (which looks like an escaped null) must
    # be considered as a possible frame boundary, and backward parity deduction
    # identifies F1's tail as a broken frame rather than passthrough.
    f2 = cobs_encode(b"F2")
    f3 = cobs_encode(b"F3")
    stream = b"\x00\x05a\x00\x05b\x00\x00" + f2 + b"\x00" + f3
    reader = cobs_reader(
        stream, passthrough=True, validate_frame=lambda b: b in (b"F2", b"F3")
    )

    _, s1 = reader.next_frame()
    assert isinstance(s1, Issue)
    # Deduced broken tail of F1 is reported as an Issue, NOT emitted as passthrough.
    pt2, s2 = reader.next_frame()
    assert pt2 == b""
    assert isinstance(s2, Issue)
    # Resynchronized on F2, then F3 decodes normally.
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"F2"
    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"F3"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_resync_ignores_cobs_valid_decoy_in_passthrough():
    # Binary passthrough containing b"\x03AB" (valid COBS!) followed by an
    # escaped null 0x00 0x00 and b"CD" before valid frame F2.
    f2 = cobs_encode(b"VALID")
    stream = b"\x00\x05bad\x00\x03AB\x00\x00CD\x00" + f2
    reader = cobs_reader(
        stream, passthrough=True, validate_frame=lambda b: b == b"VALID"
    )

    _, status = reader.next_frame()
    assert isinstance(status, Issue)

    assert reader.next_frame() == (b"\x03AB\x00CD", True)
    assert bytes(reader.buffer) == b"VALID"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_resync_triggered_by_skip_remaining():
    # Valid COBS frame rejected by the caller via skip_remaining=True must
    # enter desync mode so a following frame without its own opening 0x00
    # recovers immediately.
    f2 = cobs_encode(b"GOOD")
    stream = b"\x00" + cobs_encode(b"BAD") + f2
    reader = cobs_reader(
        stream, passthrough=True, validate_frame=lambda b: b == b"GOOD"
    )

    assert reader.next_frame() == (b"", True)
    assert bytes(reader.buffer) == b"BAD"
    assert reader.next_frame(skip_remaining=True) == (b"", True)
    assert bytes(reader.buffer) == b"GOOD"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_is_strictly_reactive():
    # While synchronized, valid binary passthrough containing 0x00 0x00
    # followed by bytes that happen to look like a valid frame MUST stay
    # passthrough and never be hijacked.
    f_body = cobs_encode(b"VALID")[:-1]
    stream = b"pre\x00\x00" + f_body + b"\x00\x00post"
    reader = cobs_reader(
        stream, passthrough=True, validate_frame=lambda b: b == b"VALID"
    )

    assert reader.next_frame() == (b"pre\x00" + f_body + b"\x00post", False)


def test_cobs_reader_passthrough_resync_buffer_cap():
    # Even when desynced across passthrough larger than max_resync_buffer,
    # the reader flushes safely and still resynchronizes when a valid frame arrives.
    f2 = cobs_encode(b"GOOD")
    big_pt = b"A" * 64
    stream = b"\x00\x05bad\x00" + big_pt + b"\x00\x00mid\x00" + f2
    reader = cobs_reader(
        stream,
        passthrough=True,
        validate_frame=lambda b: b == b"GOOD",
        max_resync_buffer=16,
    )

    _, status = reader.next_frame()
    assert isinstance(status, Issue)

    assert reader.next_frame() == (big_pt + b"\x00mid", True)
    assert bytes(reader.buffer) == b"GOOD"
    assert reader.next_frame() == (b"", False)


def test_cobs_reader_passthrough_eof_while_desynced_preserves_trailing_passthrough():
    stream = b"\x00\x05bad\x00goodbye\x00\x00"
    reader = cobs_reader(stream, passthrough=True, validate_frame=lambda _b: False)

    _, status = reader.next_frame()
    assert isinstance(status, Issue)
    assert reader.next_frame() == (b"goodbye\x00", False)
