"""Decoding the pointers of a runtime trace stream into section offsets.

Addresses use an encoding-specific representation; a :class:`PointerDecoder`
hides it. The calibrated encoding starts with the runtime address of the
``MGIC`` record and uses it as the ASLR base for every following pointer. The
absolute encoding has no such prefix and needs the section's runtime base. The
``MGIC``-delta encoding stores each pointer as a zigzag varint relative to the
``MGIC`` record, so it needs neither an initial frame nor a base.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import override

from ..section.records import MgicRecord
from .framing import FrameReader

__all__ = [
    "FixedSizePointerDecoder",
    "MgicDeltaPointerDecoder",
    "PointerDecodeError",
    "PointerDecoder",
    "ShiftedPointerDecoder",
    "calibrate_pointer_decoder",
]

#: Longest accepted LEB128 pointer varint (fits 128-bit deltas).
_MAX_VARINT_BYTES = 20


class PointerDecodeError(Exception):
    """A pointer is malformed in a way that prevents decoding it."""


class PointerDecoder(ABC):
    """Decodes the encoded pointers of a runtime stream into section offsets."""

    @abstractmethod
    def read(self, reader: FrameReader) -> int | None:
        """Read one pointer and return its section offset.

        Returns ``None`` when the frame ends in the middle of a pointer.
        Raises :class:`PointerDecodeError` for malformed pointers.
        """


class FixedSizePointerDecoder(PointerDecoder, ABC):
    """A pointer decoder whose encoded pointers all have the same width."""

    @property
    @abstractmethod
    def size(self) -> int:
        """Number of bytes of one encoded pointer."""

    @abstractmethod
    def decode(self, raw: memoryview) -> int:
        """Decode one pointer into a section offset."""

    @override
    def read(self, reader: FrameReader) -> int | None:
        raw = reader.take(self.size)
        if raw is None:
            return None
        value = self.decode(raw)
        del raw
        return value


class ShiftedPointerDecoder(FixedSizePointerDecoder):
    """Little-endian ``address >> alignment_power`` plus a `base` offset."""

    def __init__(self, size: int, scale: int, base: int) -> None:
        self._size: int = size
        self._scale: int = scale
        self._base: int = base

    @property
    @override
    def size(self) -> int:
        return self._size

    @override
    def decode(self, raw: memoryview) -> int:
        return int.from_bytes(raw, "little") * self._scale + self._base

    @classmethod
    def calibrate(cls, mgic: MgicRecord, first: memoryview) -> ShiftedPointerDecoder:
        """Create a decoder from the runtime address of the MGIC record."""
        scale = 1 << mgic.alignment_power
        base = mgic.record_start - int.from_bytes(first, "little") * scale
        return cls(mgic.ptr_size, scale, base)

    @classmethod
    def absolute(cls, mgic: MgicRecord, section_base: int) -> ShiftedPointerDecoder:
        """Create a decoder for ``address >> alignment_power`` pointers.

        *section_base* is the runtime address of section offset 0.
        """
        return cls(mgic.ptr_size, 1 << mgic.alignment_power, -section_base)


class MgicDeltaPointerDecoder(PointerDecoder):
    """Zigzag-varint pointers relative to the runtime address of the ``MGIC`` record."""

    def __init__(self, mgic_offset: int, scale: int) -> None:
        self._mgic_offset: int = mgic_offset
        self._scale: int = scale

    @override
    def read(self, reader: FrameReader) -> int | None:
        raw = _read_varint(reader)
        if raw is None:
            return None
        delta = (raw >> 1) ^ -(raw & 1)
        return self._mgic_offset + delta * self._scale


def _read_varint(reader: FrameReader) -> int | None:
    """Read an unsigned LEB128 value; ``None`` if the frame ends mid-value."""
    value = 0
    shift = 0
    for _ in range(_MAX_VARINT_BYTES):
        raw = reader.take(1)
        if raw is None:
            return None
        byte = raw[0]
        del raw
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value
        shift += 7
    raise PointerDecodeError(f"pointer varint is longer than {_MAX_VARINT_BYTES} bytes")


def calibrate_pointer_decoder(
    reader: FrameReader, mgic: MgicRecord
) -> PointerDecoder | None:
    """Read the MGIC address and return the calibrated pointer decoder.

    Returns ``None`` when the address is truncated.
    """
    first = reader.take(mgic.ptr_size)
    if first is None:
        return None
    decoder = ShiftedPointerDecoder.calibrate(mgic, first)
    del first
    return decoder
