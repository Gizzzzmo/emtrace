"""emtrace-core: pure-Python library for parsing emtrace records and streams.

This package has no third-party dependencies and no CLI interface; all
functions operate directly on byte buffers (``bytes``, ``bytearray``, or
``memoryview``), streams, and JSON export dicts according to the emtrace
format specification (``docs/trace_format.md``).

Subpackages:

- :mod:`emtrace_core.section`: parsing, checking, summarizing, and exporting
  records in raw section bytes (``MGIC``, ``TRCE``, ``PHDR``)
- :mod:`emtrace_core.stream`: COBS framing, pointer decoding, value decoding,
  formatting, and in-memory stream processing
"""

from ._version import __version__
from .errors import Issue, Report, Severity
from .hexdump import context_hexdump, hexdump
from .section.export import ExportReport, LoadedExport, export_section, load_export
from .section.inspector import (
    CheckReport,
    SectionSummary,
    check_section,
    common_alignment_power,
    summarize_records,
)
from .section.records import (
    DEFAULT_META_SECTION,
    DEFAULT_TRACE_SECTION,
    BytesLike,
    FormattedRecord,
    Framing,
    MgicRecord,
    PacketHeaderRecord,
    ParsedRecord,
    Span,
    TraceRecord,
    dump_record,
    find_mgic,
    find_phdr,
    iter_records,
    parse_record,
    resolve_packet_header,
)
from .section.type_tree import Size, SizeKind, TypeNode
from .stream.cobs import MISSING_TERMINATOR_ERROR, cobs_decode, cobs_get_frame
from .stream.decoding import (
    DecodeContext,
    DecodedArgs,
    DecodeProblem,
    Decoder,
    TypeRegistry,
    default_registry,
)
from .stream.engine import (
    IssueSink,
    LoadedTrace,
    PacketHeaderMode,
    StreamReport,
    TraceInfo,
    decode_to_events,
    default_ostream,
    process_stream,
)
from .stream.formatters import FORMATTERS, Formatter
from .stream.framing import (
    ByteNode,
    ByteReader,
    CobsFrameReader,
    FramedEvent,
    FrameReader,
    FramingError,
    RawFrameReader,
    frame_args,
    frame_value,
)
from .stream.pointers import (
    FixedSizePointerDecoder,
    MgicDeltaPointerDecoder,
    PointerDecodeError,
    PointerDecoder,
    ShiftedPointerDecoder,
    calibrate_pointer_decoder,
)
from .stream.values import Char, MyDict, MyList, Placeholder, SChar

__all__ = [
    "DEFAULT_META_SECTION",
    "DEFAULT_TRACE_SECTION",
    "FORMATTERS",
    "MISSING_TERMINATOR_ERROR",
    "__version__",
    "ByteNode",
    "ByteReader",
    "BytesLike",
    "Char",
    "CheckReport",
    "CobsFrameReader",
    "DecodeContext",
    "DecodeProblem",
    "DecodedArgs",
    "Decoder",
    "ExportReport",
    "FixedSizePointerDecoder",
    "FormattedRecord",
    "Formatter",
    "FrameReader",
    "FramedEvent",
    "Framing",
    "FramingError",
    "Issue",
    "IssueSink",
    "LoadedExport",
    "LoadedTrace",
    "MgicDeltaPointerDecoder",
    "MgicRecord",
    "MyDict",
    "MyList",
    "PacketHeaderMode",
    "PacketHeaderRecord",
    "ParsedRecord",
    "Placeholder",
    "PointerDecodeError",
    "PointerDecoder",
    "RawFrameReader",
    "Report",
    "SChar",
    "SectionSummary",
    "Severity",
    "ShiftedPointerDecoder",
    "Size",
    "SizeKind",
    "Span",
    "StreamReport",
    "TraceInfo",
    "TraceRecord",
    "TypeNode",
    "TypeRegistry",
    "calibrate_pointer_decoder",
    "check_section",
    "cobs_decode",
    "cobs_get_frame",
    "common_alignment_power",
    "context_hexdump",
    "decode_to_events",
    "default_ostream",
    "default_registry",
    "dump_record",
    "export_section",
    "find_mgic",
    "find_phdr",
    "frame_args",
    "frame_value",
    "hexdump",
    "iter_records",
    "load_export",
    "parse_record",
    "process_stream",
    "resolve_packet_header",
    "summarize_records",
]
