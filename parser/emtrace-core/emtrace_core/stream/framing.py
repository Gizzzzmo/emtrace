"""Stage 1 of decoding the runtime stream: splitting event bytes into byte trees.

How the bytes of a trace event are split up is fully determined by the type
tree of its ``TRCE`` record — sizes, size flags, padding, and children — and
by the runtime data version. Type ids play no role here (see
``docs/trace_format.md``); they are only used in stage 2
(:mod:`emtrace_core.stream.decoding`) to turn the byte tree into Python values.

The framer is a pure function of a type tree and a byte source — a
:class:`ByteReader` for bytes that have already been framed, or a
:class:`FrameReader` for a stream or COBS frames — so it can equally be
applied to a stream, a COBS frame, or a byte range that has already been
framed (e.g. to re-interpret it with a different type tree).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, NoReturn, override

from ..errors import Issue
from ..section.records import MAX_NESTING_DEPTH, FormattedRecord
from ..section.type_tree import TypeNode
from .cobs import MISSING_TERMINATOR_ERROR, cobs_decode

__all__ = [
    "ByteNode",
    "ByteReader",
    "CobsFrameReader",
    "FrameReader",
    "FramedEvent",
    "FramingError",
    "RawFrameReader",
    "dump_byte_tree",
    "frame_args",
    "frame_value",
]

#: Upper bound for single reads from a stream (garbage sizes must not cause
#: huge allocations up front).
_MAX_CHUNK = 1 << 16
#: LEB128 length prefixes longer than this are rejected (fits 128-bit sizes).
_MAX_LEB128_BYTES = 20
#: Length prefixes of the runtime data version 1.0 wider than this are rejected.
_MAX_V1_PREFIX_WIDTH = 16
#: Element counts above this are rejected for elements that may consume no
#: bytes at all (they could otherwise never be bounded by the input size).
_MAX_ZERO_SIZE_ELEMENTS = 1 << 16
#: Upper bound for the number of values per event that consume no bytes
#: (nested repetitions of those could otherwise multiply without bound).
_MAX_ZERO_SIZE_VALUES = 1 << 16
#: Upper bound on raw bytes buffered while scanning for resynchronization in
#: COBS passthrough mode before flushing the oldest segments forward.
_MAX_RESYNC_BUFFER = 1 << 20


class FramingError(Exception):
    """The event's bytes don't match its type tree (or ended prematurely)."""

    def __init__(
        self, message: str, offset: int, length: int, path: tuple[str, ...]
    ) -> None:
        super().__init__(message)
        self.message: str = message
        self.offset: int = offset
        self.length: int = length
        self.path: tuple[str, ...] = path

    def to_issue(self, base_path: tuple[str, ...] = ()) -> Issue:
        return Issue.error(
            self.message, self.offset, self.length, (*base_path, *self.path)
        )


class FrameReader(ABC):
    """A cursor over the bytes of one frame at a time.

    Subclasses decide where the frames come from (a raw stream, COBS, ...),
    while the framer only relies on the cursor API (:meth:`ensure`,
    :meth:`take`, :attr:`pos`, :attr:`buffer`, :attr:`bounded`,
    :attr:`remaining`).

    After :meth:`next_frame` returns:

    - ``True``: :attr:`pos` is 0 and :attr:`buffer` holds the new frame.
    - ``False``: there are no more frames; the buffer is empty and
      :meth:`take` returns ``None``.
    - an :class:`Issue`: there is no current frame; the buffer is empty,
      ``pos`` is 0, :meth:`ensure` returns ``False`` and the caller must not
      call :meth:`take`. Bounded readers may be advanced again to attempt to
      recover; unbounded readers are at their end.
    """

    def __init__(self, initial_buffer: bytearray) -> None:
        super().__init__()
        self.pos: int = 0
        self.buffer: bytearray = initial_buffer

    @abstractmethod
    def next_frame(self, skip_remaining: bool = False) -> tuple[bytes, bool | Issue]:
        """Advance to the next frame.

        Returns any bytes that were passed through before the frame (``b""``
        if none) and either a bool or an :class:`Issue`:

        - ``False``: there are no more frames.
        - ``True``: the reader is positioned at the next frame.
        - an :class:`Issue`: the reader could not be advanced to a frame.

        *skip_remaining* tells the reader that the current frame's payload is
        unusable, so whatever is left of it should be skipped. Readers that
        cannot resynchronize (e.g. a raw stream) return an :class:`Issue`.
        """

    @property
    @abstractmethod
    def bounded(self) -> bool:
        """Whether the total number of bytes for the current frame is known up front."""

    @property
    @abstractmethod
    def remaining(self) -> int | None:
        """Number of unread bytes, or ``None`` when reading from a stream."""

    @abstractmethod
    def ensure(self, n: int) -> bool:
        """Make ``n`` bytes after :attr:`pos` available; False if impossible."""

    @abstractmethod
    def available(self) -> int:
        """Number of bytes after :attr:`pos` that have been read so far."""

    def take(self, n: int) -> memoryview | None:
        """Consume and return ``n`` bytes as a view, or ``None`` if short.

        The view aliases :attr:`buffer`; copy it if it must outlive the next
        :meth:`next_frame` or :meth:`ensure` call.
        """
        if not self.ensure(n):
            return None
        data = memoryview(self.buffer)[self.pos : self.pos + n]
        self.pos += n
        return data


class RawFrameReader(FrameReader):
    """Reads unframed events: the type tree alone determines their length.

    The *istream* must only return fewer than *n* bytes at its end (see
    ``_read_fully`` in :mod:`emtrace_core.stream.engine`). One byte is polled in
    :meth:`next_frame` to detect the end of the stream.
    """

    def __init__(self, istream: Callable[[int], bytes]) -> None:
        super().__init__(bytearray())
        self._istream: Callable[[int], bytes] = istream
        self._eof: bool = False
        self._begun: bool = False

    @override
    def next_frame(self, skip_remaining: bool = False) -> tuple[bytes, bool | Issue]:
        self.buffer.clear()
        self.pos: int = 0
        self._begun = True

        if self._eof:
            return b"", False
        if skip_remaining:
            # Without frame boundaries there is no way to find the next event.
            self._eof = True
            return b"", Issue.error(
                "Raw Frame Reader can't resynchronize to skip remaining bytes in a frame."
            )
        if not self.ensure(1):
            return b"", False
        return b"", True

    @property
    @override
    def bounded(self) -> bool:
        return False

    @property
    @override
    def remaining(self) -> None:
        return None

    @override
    def ensure(self, n: int) -> bool:
        if not self._begun:
            return False

        missing = self.pos + n - len(self.buffer)
        while missing > 0 and not self._eof:
            chunk = self._istream(min(missing, _MAX_CHUNK))
            if not chunk:
                self._eof = True
                break
            self.buffer.extend(chunk)
            missing -= len(chunk)
        return self.pos + n <= len(self.buffer)

    @override
    def available(self) -> int:
        if not self._begun:
            return 0
        return len(self.buffer) - self.pos


class CobsFrameReader(FrameReader):
    """Reads one COBS frame at a time from *istream*.

    Like :class:`RawFrameReader`, the *istream* must only return fewer than
    *n* bytes at its end (see ``_read_fully`` in
    :mod:`emtrace_core.stream.engine`).

    In plain COBS mode, every ``0x00`` byte terminates a frame, so the reader
    never consumes bytes past a ``0x00`` delimiter and recovers immediately on
    the following frame after any COBS error.

    In COBS passthrough mode (*passthrough* = ``True``), a dropped or inserted
    ``0x00`` can invert the reader's inside-frame / passthrough parity. Once
    an error occurs — either a COBS syntax error or the caller signalling
    *skip_remaining* = ``True`` — the reader enters a reactive
    resynchronization mode that tests every subsequent ``0x00``-delimited
    non-zero run (whether it would normally be interpreted as passthrough or
    appears after an escaped null ``0x00 0x00``) as a candidate COBS frame.
    Supplying *validate_frame* lets the caller require that a candidate also
    passes higher-level validation (e.g. valid emtrace record pointer and exact
    argument framing) before resynchronization succeeds.
    """

    def __init__(
        self,
        istream: Callable[[int], bytes],
        passthrough: bool = False,
        validate_frame: Callable[[bytes], bool] | None = None,
        *,
        max_resync_buffer: int = _MAX_RESYNC_BUFFER,
    ) -> None:
        super().__init__(bytearray())
        self._istream: Callable[[int], bytes] = istream
        self._passthrough: bool = passthrough
        self.validate_frame: Callable[[bytes], bool] | None = validate_frame
        self._max_resync_buffer: int = max_resync_buffer
        self._peeked: int | None = None
        self._eof: bool = False
        self._desynced: bool = False
        self._last_was_frame_zero: bool = False
        self._desync_prev_state: int = 0
        self._desync_prefix_pt: bytearray = bytearray()
        # Each entry is (passed_through, payload):
        # - bytes: decoded frame payload
        # - Issue: frame error
        # - None: trailing passthrough at EOF
        self._pending: deque[tuple[bytes, bytes | Issue | None]] = deque()

    @property
    def passthrough(self) -> bool:
        """Whether the reader decodes COBS passthrough framing."""
        return self._passthrough

    @staticmethod
    def _cobs_issue(err: str, partial: bytes) -> Issue:
        return Issue.error(
            f"COBS decoding error: {err}. decoded frame until error: {partial.hex(' ')}"
        )

    def _read_byte(self) -> int | None:
        if self._peeked is not None:
            byte = self._peeked
            self._peeked = None
            return byte
        if self._eof:
            return None
        chunk = self._istream(1)
        if not chunk:
            self._eof = True
            return None
        return chunk[0]

    def _unread_byte(self, byte: int) -> None:
        assert self._peeked is None
        self._peeked = byte

    def _read_zeros(self) -> int:
        """Consume all consecutive ``0x00`` bytes and return how many there were."""
        count = 0
        while True:
            byte = self._read_byte()
            if byte is None:
                return count
            if byte != 0:
                self._unread_byte(byte)
                return count
            count += 1

    def _read_nonzero(self) -> tuple[bytes, bool]:
        """Read non-zero bytes until ``0x00`` or EOF without consuming the ``0x00``."""
        buf = bytearray()
        while True:
            byte = self._read_byte()
            if byte is None:
                return bytes(buf), False
            if byte == 0:
                self._unread_byte(0)
                return bytes(buf), True
            buf.append(byte)

    def _pop_pending(self) -> tuple[bytes, bool | Issue]:
        passed_through, item = self._pending.popleft()
        if item is None:
            return passed_through, False
        if isinstance(item, Issue):
            return passed_through, item
        self.buffer.extend(item)
        return passed_through, True

    def _next_plain_frame(self) -> tuple[bytes, bool | Issue]:
        byte = self._read_byte()
        if byte is None:
            return b"", False
        if byte == 0:
            return b"", self._cobs_issue("zero byte at start of frame", b"")

        self._unread_byte(byte)
        raw, terminated = self._read_nonzero()
        if terminated:
            delim = self._read_byte()
            assert delim == 0

        decoded, err = cobs_decode(raw, terminated=terminated)
        if err == MISSING_TERMINATOR_ERROR:
            self.buffer.extend(decoded)
            self._pending.append((b"", self._cobs_issue(err, decoded)))
            return b"", True
        if err is not None:
            return b"", self._cobs_issue(err, decoded)

        self.buffer.extend(decoded)
        return b"", True

    def _next_passthrough_frame(self) -> tuple[bytes, bool | Issue]:
        passed_through = bytearray()
        while True:
            chunk, stopped_at_zero = self._read_nonzero()
            passed_through.extend(chunk)
            if not stopped_at_zero:
                return bytes(passed_through), False

            zeros = self._read_zeros()
            assert zeros >= 1
            next_byte = self._read_byte()
            if next_byte is None:
                passed_through.extend(b"\x00" * (zeros // 2))
                return bytes(passed_through), False
            self._unread_byte(next_byte)

            if zeros % 2 == 0:
                passed_through.extend(b"\x00" * (zeros // 2))
                continue

            passed_through.extend(b"\x00" * ((zeros - 1) // 2))
            break

        raw, terminated = self._read_nonzero()
        if terminated:
            delim = self._read_byte()
            assert delim == 0
            self._last_was_frame_zero = True
        else:
            self._last_was_frame_zero = False

        decoded, err = cobs_decode(raw, terminated=terminated)
        if err == MISSING_TERMINATOR_ERROR:
            self.buffer.extend(decoded)
            self._pending.append((b"", self._cobs_issue(err, decoded)))
            return bytes(passed_through), True
        if err is not None:
            if terminated:
                self._desynced = True
                self._desync_prev_state = 1
                self._desync_prefix_pt.clear()
            return bytes(passed_through), self._cobs_issue(err, decoded)

        self.buffer.extend(decoded)
        return bytes(passed_through), True

    def _is_valid_candidate(self, raw: bytes) -> bytes | None:
        decoded, err = cobs_decode(raw, terminated=True)
        if err is not None:
            return None
        if self.validate_frame is not None and not self.validate_frame(decoded):
            return None
        return decoded

    def _enqueue_failed_in_segment(
        self, pt: bytearray, raw: bytes, *, terminated: bool
    ) -> None:
        decoded, err = cobs_decode(raw, terminated=terminated)
        if err == MISSING_TERMINATOR_ERROR:
            self._pending.append((bytes(pt), decoded))
            self._pending.append((b"", self._cobs_issue(err, decoded)))
        elif err is not None:
            self._pending.append((bytes(pt), self._cobs_issue(err, decoded)))
        else:
            self._pending.append((bytes(pt), decoded))

    def _enqueue_resynced(
        self,
        prefix_pt: bytearray,
        segments: list[tuple[int, bytes]],
        final_zeros: int,
        decoded: bytes,
    ) -> None:
        """Resolve buffered desync *segments* backward from the valid frame *decoded*.

        In COBS passthrough, every zero run of length *k* transitions between
        passthrough (0) and frame (1) as ``s_next = s_prev ^ (k & 1)`` with
        ``(k - s_prev - s_next) // 2`` escaped null bytes. Since *decoded* is
        known to be a frame (1), we deduce the parity of every preceding
        segment in *segments* backward.
        """
        pt = bytearray(prefix_pt)
        if not segments:
            pt.extend(b"\x00" * (max(0, final_zeros - 1) // 2))
            self._pending.append((bytes(pt), decoded))
            return

        states = [0] * len(segments)
        s_next = 1
        k_next = final_zeros
        for i in range(len(segments) - 1, -1, -1):
            s_i = s_next ^ (k_next & 1)
            states[i] = s_i
            s_next = s_i
            k_next = segments[i][0]

        pt.extend(b"\x00" * (max(0, segments[0][0] - states[0]) // 2))
        for i, (_, raw) in enumerate(segments):
            s_i = states[i]
            if s_i == 0:
                pt.extend(raw)
            else:
                self._enqueue_failed_in_segment(pt, raw, terminated=True)
                pt.clear()
            s_after = states[i + 1] if i + 1 < len(segments) else 1
            k_between = segments[i + 1][0] if i + 1 < len(segments) else final_zeros
            pt.extend(b"\x00" * (max(0, k_between - s_i - s_after) // 2))

        self._pending.append((bytes(pt), decoded))

    def _flush_segments_forward(
        self,
        prefix_pt: bytearray,
        segments: list[tuple[int, bytes]],
        s_prev: int,
        *,
        last_terminated: bool,
    ) -> tuple[bytearray, int]:
        """Resolve *segments* forward from assumed state *s_prev*."""
        pt = bytearray(prefix_pt)
        last_index = len(segments) - 1
        for i, (k_i, raw) in enumerate(segments):
            s_i = s_prev ^ (k_i & 1)
            pt.extend(b"\x00" * (max(0, k_i - s_prev - s_i) // 2))
            if s_i == 0:
                pt.extend(raw)
            else:
                terminated = True if i < last_index else last_terminated
                self._enqueue_failed_in_segment(pt, raw, terminated=terminated)
                pt.clear()
            s_prev = s_i
        return pt, s_prev

    def _resync_passthrough(self) -> tuple[bytes, bool | Issue]:
        leading_zeros = 1 if self._last_was_frame_zero else 0
        self._last_was_frame_zero = False
        prefix_pt = bytearray(self._desync_prefix_pt)
        self._desync_prefix_pt.clear()
        s_start = self._desync_prev_state

        segments: list[tuple[int, bytes]] = []
        buffered_bytes = 0
        trailing_zeros = 0
        last_terminated = True

        while True:
            zeros = leading_zeros + self._read_zeros()
            leading_zeros = 0

            raw, stopped_at_zero = self._read_nonzero()
            if not raw:
                trailing_zeros = zeros
                break

            if stopped_at_zero:
                if zeros >= 1:
                    decoded = self._is_valid_candidate(raw)
                    if decoded is not None:
                        delim = self._read_byte()
                        assert delim == 0
                        self._last_was_frame_zero = True
                        self._desynced = False
                        self._enqueue_resynced(prefix_pt, segments, zeros, decoded)
                        return self._pop_pending()

                segments.append((zeros, raw))
                buffered_bytes += zeros + len(raw)

                if buffered_bytes > self._max_resync_buffer:
                    prefix_pt, s_start = self._flush_segments_forward(
                        prefix_pt, segments, s_start, last_terminated=True
                    )
                    segments.clear()
                    buffered_bytes = 0
                    if self._pending:
                        self._desync_prefix_pt = prefix_pt
                        self._desync_prev_state = s_start
                        return self._pop_pending()
            else:
                # EOF right after `raw` (no trailing 0x00). If we have a
                # higher-level frame validator and `raw` is a complete COBS
                # frame missing only its trailing 0x00, resynchronize on it
                # so the final message is still logged alongside the error.
                if zeros >= 1 and self.validate_frame is not None:
                    decoded, err = cobs_decode(raw, terminated=False)
                    if err == MISSING_TERMINATOR_ERROR and self.validate_frame(decoded):
                        self._last_was_frame_zero = False
                        self._desynced = False
                        self._enqueue_resynced(prefix_pt, segments, zeros, decoded)
                        self._pending.append((b"", self._cobs_issue(err, decoded)))
                        return self._pop_pending()

                segments.append((zeros, raw))
                last_terminated = False
                trailing_zeros = 0
                break

        # Reached EOF without finding a valid resynchronization frame.
        self._desynced = False
        self._last_was_frame_zero = False
        pt, s_end = self._flush_segments_forward(
            prefix_pt, segments, s_start, last_terminated=last_terminated
        )
        pt.extend(b"\x00" * (max(0, trailing_zeros - s_end) // 2))
        if pt:
            self._pending.append((bytes(pt), None))
        if self._pending:
            return self._pop_pending()
        return b"", False

    @override
    def next_frame(self, skip_remaining: bool = False) -> tuple[bytes, bool | Issue]:
        self.buffer.clear()
        self.pos: int = 0

        if self._pending:
            return self._pop_pending()

        if not self._passthrough:
            return self._next_plain_frame()

        if skip_remaining and not self._desynced:
            self._desynced = True
            self._desync_prev_state = 1 if self._last_was_frame_zero else 0
            self._desync_prefix_pt.clear()

        if self._desynced:
            return self._resync_passthrough()

        return self._next_passthrough_frame()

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
        """Number of bytes after :attr:`pos` that have been read so far."""
        return len(self.buffer) - self.pos


class ByteReader:
    """Reads the bytes of one event, keeping all of them in :attr:`buffer`.

    *source* is either the complete bytes of the event (e.g. a COBS frame),
    or a ``read(n)`` callable of a stream, which must only return fewer than
    *n* bytes at the end of the stream. Bytes are only requested from a
    stream when they are needed, so no bytes of the following event are
    consumed — except when the current event is malformed.
    """

    def __init__(
        self, source: bytes | bytearray | memoryview | Callable[[int], bytes]
    ) -> None:
        self._read: Callable[[int], bytes] | None
        if isinstance(source, (bytes, bytearray, memoryview)):
            self.buffer: bytearray = bytearray(source)
            self._read = None
        else:
            self.buffer = bytearray()
            self._read = source
        self.pos: int = 0
        self._eof: bool = False

    @property
    def bounded(self) -> bool:
        """Whether the total number of bytes is known up front."""
        return self._read is None

    @property
    def remaining(self) -> int | None:
        """Number of unread bytes, or ``None`` when reading from a stream."""
        return len(self.buffer) - self.pos if self._read is None else None

    def ensure(self, n: int) -> bool:
        """Make ``n`` bytes after :attr:`pos` available; False if impossible."""
        missing = self.pos + n - len(self.buffer)
        while missing > 0 and self._read is not None and not self._eof:
            chunk = self._read(min(missing, _MAX_CHUNK))
            if not chunk:
                self._eof = True
                break
            self.buffer += chunk
            missing -= len(chunk)
        return self.pos + n <= len(self.buffer)

    def available(self) -> int:
        """Number of bytes after :attr:`pos` that have been read so far."""
        return len(self.buffer) - self.pos

    def take(self, n: int) -> bytes | None:
        """Consume and return ``n`` bytes, or ``None`` when there are fewer."""
        if not self.ensure(n):
            return None
        data = bytes(self.buffer[self.pos : self.pos + n])
        self.pos += n
        return data


#: A byte source for the framer: pre-framed bytes (:class:`ByteReader`) or a
#: stream/frame reader (:class:`FrameReader`).
Reader = ByteReader | FrameReader


@dataclass
class ByteNode:
    """The bytes of one value, split according to its :class:`TypeNode`.

    Offsets are relative to the start of the event. ``[start, content_start)``
    holds the length prefix (if any), ``[content_start, content_end)`` the
    content, followed by the null terminator (if any) and the padding up to
    ``end``. Leaves carry their content in ``data``; composites carry one
    list of child nodes per element in ``elements``.
    """

    type: TypeNode
    start: int
    content_start: int
    content_end: int
    end: int
    data: bytes | None = None
    elements: list[list[ByteNode]] | None = None

    @property
    def is_leaf(self) -> bool:
        return self.elements is None


@dataclass
class FramedEvent:
    """The byte trees of all arguments of one event.

    ``data`` holds all bytes of the event read so far (starting with the
    packet header if any, followed by the record pointer and trace arguments).
    When framing failed, ``error`` is set and ``args`` contains the arguments
    that were framed before the failure. When a packet header is configured,
    ``header`` holds the framed header arguments of the same event.
    """

    data: bytes
    args: list[ByteNode]
    error: FramingError | None = None
    header: FramedEvent | None = None


class _Framer:
    def __init__(
        self,
        reader: Reader,
        runtime_data_version: tuple[int, int],
        byteorder: Literal["little", "big"],
    ) -> None:
        self.r: Reader = reader
        self.v1_prefix: bool = runtime_data_version < (2, 0)
        self.byteorder: Literal["little", "big"] = byteorder
        self.path: list[str] = []
        self._min_sizes: dict[int, int] = {}
        self._zero_size_values: int = 0

    def fail(self, message: str, offset: int, length: int) -> NoReturn:
        raise FramingError(message, offset, length, tuple(self.path))

    def _where(self) -> str:
        return "the frame" if self.r.bounded else "the stream"

    def read(self, n: int, what: str) -> int:
        """Consume *n* bytes; returns the offset of the first one."""
        start = self.r.pos
        if not self.r.ensure(n):
            available = self.r.available()
            self.fail(
                f"{what} needs {n} byte(s), but {self._where()} ends after "
                f"{available} more byte(s)",
                start,
                available,
            )
        self.r.pos += n
        return start

    def count_prefix(self, node: TypeNode) -> int:
        start = self.r.pos
        if self.v1_prefix:
            width = node.size.size
            if width > _MAX_V1_PREFIX_WIDTH:
                self.fail(
                    f"length prefix width {width} is unreasonably large", start, 0
                )
            pos = self.read(width, "length prefix")
            return int.from_bytes(self.r.buffer[pos : pos + width], self.byteorder)
        value = 0
        for i in range(_MAX_LEB128_BYTES):
            byte = self.r.buffer[self.read(1, "length prefix")]
            value |= (byte & 0x7F) << (7 * i)
            if byte & 0x80 == 0:
                return value
        self.fail(
            f"LEB128 length prefix is longer than {_MAX_LEB128_BYTES} bytes",
            start,
            _MAX_LEB128_BYTES,
        )

    def min_size(self, node: TypeNode) -> int:
        """The minimum number of bytes a value of type *node* occupies."""
        key = id(node)
        cached = self._min_sizes.get(key)
        if cached is not None:
            return cached
        kind, size = node.size.kind, node.size.size
        if kind == "null_terminated":
            result = size
        elif kind == "length_prefixed":
            result = size if self.v1_prefix else 1
        elif node.is_leaf:
            result = size
        else:
            result = size * self.element_min_size(node)
        result += node.padding
        self._min_sizes[key] = result
        return result

    def element_min_size(self, node: TypeNode) -> int:
        return sum(self.min_size(child) for child in node.children)

    def check_count(self, count: int, node: TypeNode, offset: int) -> None:
        element_size = self.element_min_size(node)
        remaining = self.r.remaining
        if element_size == 0 and count > _MAX_ZERO_SIZE_ELEMENTS:
            self.fail(
                f"refusing to decode {count} elements that may each consume 0 bytes",
                offset,
                self.r.pos - offset,
            )
        if remaining is not None and count * element_size > remaining:
            self.fail(
                f"{count} element(s) of at least {element_size} byte(s) each don't "
                f"fit into the {remaining} byte(s) left in the frame",
                offset,
                self.r.pos - offset,
            )

    def terminator_at_pos(self, n: int, what: str) -> bool:
        if not self.r.ensure(n):
            available = self.r.available()
            self.fail(
                f"{what} has no {n}-byte null terminator before the end of "
                f"{self._where()}",
                self.r.pos,
                available,
            )
        return not any(self.r.buffer[self.r.pos : self.r.pos + n])

    def leaf_until_terminator(self, n: int) -> tuple[int, int]:
        """Content of a null-terminated leaf (terminator aligned to *n* bytes)."""
        start = self.r.pos
        if self.r.bounded and n == 1:
            end = self.r.buffer.find(0, start)
            if end < 0:
                self.fail(
                    "value has no null terminator before the end of the frame",
                    start,
                    len(self.r.buffer) - start,
                )
            self.r.pos = end + 1
            return start, end
        while not self.terminator_at_pos(n, "value"):
            self.r.pos += n
        end = self.r.pos
        self.r.pos += n
        return start, end

    def node(self, t: TypeNode, depth: int) -> ByteNode:
        start = self.r.pos
        if depth > MAX_NESTING_DEPTH:
            self.fail(
                f"type tree is nested deeper than {MAX_NESTING_DEPTH} levels", start, 0
            )
        kind, size = t.size.kind, t.size.size
        if t.is_leaf:
            if kind == "fixed":
                content_start = self.read(size, "value")
                content_end = content_start + size
            elif kind == "length_prefixed":
                n = self.count_prefix(t)
                content_start = self.read(n, f"{n}-byte value")
                content_end = content_start + n
            else:
                if size == 0:
                    self.fail("null terminator length is 0", start, 0)
                content_start, content_end = self.leaf_until_terminator(size)
            data = bytes(self.r.buffer[content_start:content_end])
            elements = None
        else:
            data = None
            elements: list[list[ByteNode]] | None = []
            if kind == "null_terminated":
                if size == 0:
                    self.fail("null terminator length is 0", start, 0)
                content_start = self.r.pos
                while not self.terminator_at_pos(size, "sequence"):
                    element_start = self.r.pos
                    elements.append(self.element(t, len(elements), depth))
                    if self.r.pos == element_start:
                        self.fail(
                            "null-terminated sequence of elements that consume 0 bytes",
                            element_start,
                            0,
                        )
                content_end = self.r.pos
                self.r.pos += size
            else:
                count = self.count_prefix(t) if kind == "length_prefixed" else size
                self.check_count(count, t, start)
                content_start = self.r.pos
                for i in range(count):
                    elements.append(self.element(t, i, depth))
                content_end = self.r.pos
        if t.padding:
            _ = self.read(t.padding, "padding")
        if self.r.pos == start:
            self._zero_size_values += 1
            if self._zero_size_values > _MAX_ZERO_SIZE_VALUES:
                self.fail(
                    f"refusing to decode more than {_MAX_ZERO_SIZE_VALUES} values that "
                    f"consume 0 bytes",
                    start,
                    0,
                )
        return ByteNode(
            t, start, content_start, content_end, self.r.pos, data, elements
        )

    def element(self, t: TypeNode, index: int, depth: int) -> list[ByteNode]:
        self.path.append(f"[{index}]")
        nodes: list[ByteNode] = []
        for j, child in enumerate(t.children):
            label = child.name or f"child {j}"
            if len(t.children) > 1:
                self.path.append(label)
            nodes.append(self.node(child, depth + 1))
            if len(t.children) > 1:
                _ = self.path.pop()
        _ = self.path.pop()
        return nodes


def frame_value(
    node: TypeNode,
    reader: Reader,
    runtime_data_version: tuple[int, int],
    byteorder: Literal["little", "big"],
) -> ByteNode:
    """Frame a single value of type *node*; raises :class:`FramingError`."""
    return _Framer(reader, runtime_data_version, byteorder).node(node, 0)


def frame_args(record: FormattedRecord, reader: Reader) -> FramedEvent:
    """Frame all arguments of *record* from *reader* (never raises)."""
    framer = _Framer(reader, record.runtime_data_version, record.byteorder)
    args: list[ByteNode] = []
    error: FramingError | None = None
    try:
        for i, arg in enumerate(record.args):
            framer.path = [f"arg {i}"]
            args.append(framer.node(arg, 0))
    except FramingError as e:
        error = e
    return FramedEvent(bytes(reader.buffer), args, error)


def _describe_node(node: ByteNode) -> str:
    t = node.type
    span = f"[{node.start:#x}..{node.end:#x}]"
    if node.data is not None:
        shown = node.data[:16].hex(" ") + (" …" if len(node.data) > 16 else "")
        return f"{t.type_id!r} {span} {len(node.data)} byte(s): {shown}"
    assert node.elements is not None
    return f"{t.type_id!r} {span} {len(node.elements)} element(s)"


def dump_byte_tree(event: FramedEvent) -> list[str]:
    """An indented listing of the byte trees of an event (for debugging)."""
    lines: list[str] = []
    stack: list[tuple[str, ByteNode, int]] = [
        (f"arg {i}", node, 0) for i, node in reversed(list(enumerate(event.args)))
    ]
    while stack:
        label, node, depth = stack.pop()
        lines.append(f"{'  ' * depth}{label}: {_describe_node(node)}")
        if node.elements is not None:
            for i, element in reversed(list(enumerate(node.elements))):
                for j, child in reversed(list(enumerate(element))):
                    name = (
                        f"[{i}]"
                        if len(element) == 1
                        else f"[{i}].{child.type.name or j}"
                    )
                    stack.append((name, child, depth + 1))
    if event.error is not None:
        lines.append(f"error: {event.error.to_issue().describe()}")
    return lines
