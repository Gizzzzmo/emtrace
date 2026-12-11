from __future__ import annotations

from collections.abc import Callable

#: Error message returned by :func:`cobs_decode` when all COBS blocks are
#: complete, but the stream ended before the trailing ``0x00`` delimiter.
MISSING_TERMINATOR_ERROR = "missing terminating zero byte"


def cobs_decode(
    raw: bytes | bytearray | memoryview, *, terminated: bool = True
) -> tuple[bytes, str | None]:
    """Decode a raw COBS frame body (without the trailing ``0x00`` delimiter).

    Returns ``(decoded_bytes, error)``. On error, ``decoded_bytes`` contains
    all payload bytes decoded before the error was detected.

    When *terminated* is ``True``, *raw* ended at a ``0x00`` delimiter, so a
    block extending past the end of *raw* is reported as ``"zero in block"``.
    When *terminated* is ``False``, *raw* ended at EOF without a delimiter: a
    block extending past *raw* is reported as ``"frame incomplete"``, whereas a
    body whose blocks all completed cleanly is returned together with
    :data:`MISSING_TERMINATOR_ERROR`.
    """
    length = len(raw)
    if length == 0:
        if terminated:
            return b"", "zero byte at start of frame"
        return b"", "frame incomplete"

    data = bytes(raw) if isinstance(raw, memoryview) else raw
    out = bytearray()
    pos = 0
    while pos < length:
        prefix = data[pos]
        if prefix == 0:
            return bytes(out), "zero in block"
        pos += 1

        block_size = 254 if prefix == 0xFF else prefix - 1
        end = pos + block_size
        if end > length:
            chunk = data[pos:]
            zero_idx = chunk.find(0)
            if zero_idx >= 0:
                out.extend(chunk[:zero_idx])
                return bytes(out), "zero in block"
            out.extend(chunk)
            return bytes(out), "zero in block" if terminated else "frame incomplete"

        chunk = data[pos:end]
        zero_idx = chunk.find(0)
        if zero_idx >= 0:
            out.extend(chunk[:zero_idx])
            return bytes(out), "zero in block"

        out.extend(chunk)
        pos = end
        if pos < length and prefix != 0xFF:
            out.append(0)

    if not terminated:
        return bytes(out), MISSING_TERMINATOR_ERROR
    return bytes(out), None


def cobs_get_frame(
    istream: Callable[[int], bytes], passthrough: bool = False
) -> tuple[bytes | None, bytes, str | None]:
    """
    Decodes and returns the next COBS frame in the given input stream.
    The stream is queried until a full COBS frame was received or the stream is empty.
    Returns the frame, the bytes that were passed through, and an error message.
    A ``None`` frame without an error signals the end of the stream; an empty
    bytes object is a valid COBS frame with an empty payload.
    Optionally set *passthrough* to decode according to COBS "passthrough" rules.
    In that case frames have to start with a null-byte as well as ending in one,
    and any bytes before the first null-byte, are "passed through".
    Since a COBS frame cannot consist of just a single null-byte,
    a pair of null-bytes (which would otherwise mean starting and immediately ending a frame)
    is interpreted as an escaped null-byte in the passthrough stream.
    """
    data = istream(1)
    passed_through = bytearray()

    if passthrough:
        while len(data) != 0:
            if data[0] == 0:
                data = istream(1)
                if len(data) == 0:
                    return None, bytes(passed_through), None
                # Two successive null-bytes in input are interpreted as an
                # escaped null-byte in the passthrough stream.
                if data[0] != 0:
                    break
            passed_through.extend(data)
            data = istream(1)

    if len(data) == 0:
        return None, bytes(passed_through), None
    if data[0] == 0:
        return b"", bytes(passed_through), "zero byte at start of frame"

    raw = bytearray(data)
    terminated = False
    while True:
        chunk = istream(1)
        if len(chunk) == 0:
            break
        if chunk[0] == 0:
            terminated = True
            break
        raw.append(chunk[0])

    decoded, err = cobs_decode(raw, terminated=terminated)
    return decoded, bytes(passed_through), err
