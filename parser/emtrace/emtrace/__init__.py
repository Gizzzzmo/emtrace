"""emtrace: high-level executable/section-aware library and CLI for emtrace.

The command-line interface lives in :mod:`emtrace.cli` and is intentionally
*not* imported here, so ``import emtrace`` stays lightweight and free of
CLI side effects.

Pure-Python record parsing and in-memory stream decoding live in the
``emtrace-core`` package (:mod:`emtrace_core`), whose key types and functions
are re-exported here for convenience.

Modules & subpackages:

- :mod:`emtrace.loading`: loading section bytes or JSON exports from files/executables
- :mod:`emtrace.inspector`: checking, exporting, and inspecting executables, objects, and archives
- :mod:`emtrace.engine`: high-level :func:`emtrace` stream processor
- :mod:`emtrace.exe`: reading and editing executables (``strip``, ``nonload``)
- :mod:`emtrace.cli`: command-line interface
"""

from emtrace_core.errors import Issue, Report
from emtrace_core.section.export import ExportReport, export_section, load_export
from emtrace_core.section.inspector import CheckReport, check_section
from emtrace_core.section.records import (
    MgicRecord,
    PacketHeaderRecord,
    ParsedRecord,
    TraceRecord,
    iter_records,
)
from emtrace_core.section.type_tree import Size, TypeNode
from emtrace_core.stream.decoding import (
    DecodeContext,
    Decoder,
    TypeRegistry,
    default_registry,
)
from emtrace_core.stream.engine import PacketHeaderMode, StreamReport, process_stream
from emtrace_core.stream.framing import ByteNode
from emtrace_core.stream.values import MyDict, MyList, Placeholder

from ._version import __version__
from .engine import RunReport, emtrace
from .exe.edit import nonload_binary, strip_binary
from .exe.exemod import (
    ExeError,
    ExeImage,
    NonloadReport,
    NotSupportedError,
    SectionNotFoundError,
    StripReport,
)
from .inspector import (
    ArchiveDetails,
    BinaryDetails,
    InspectReport,
    PathCheckReport,
    PathExportReport,
    RawDetails,
    check_path,
    export_path,
    inspect_path,
)
from .loading import (
    FormatInfoResult,
    LoadedSection,
    TraceInfoFormat,
    load_format_info,
    load_section,
)

__all__ = [
    "__version__",
    "ArchiveDetails",
    "BinaryDetails",
    "ByteNode",
    "CheckReport",
    "DecodeContext",
    "Decoder",
    "ExeError",
    "ExeImage",
    "ExportReport",
    "FormatInfoResult",
    "InspectReport",
    "Issue",
    "LoadedSection",
    "MgicRecord",
    "MyDict",
    "MyList",
    "NonloadReport",
    "NotSupportedError",
    "PacketHeaderMode",
    "PacketHeaderRecord",
    "ParsedRecord",
    "PathCheckReport",
    "PathExportReport",
    "Placeholder",
    "RawDetails",
    "Report",
    "RunReport",
    "SectionNotFoundError",
    "Size",
    "StreamReport",
    "StripReport",
    "TraceInfoFormat",
    "TraceRecord",
    "TypeNode",
    "TypeRegistry",
    "check_path",
    "check_section",
    "default_registry",
    "emtrace",
    "export_path",
    "export_section",
    "inspect_path",
    "iter_records",
    "load_export",
    "load_format_info",
    "load_section",
    "nonload_binary",
    "process_stream",
    "strip_binary",
]
