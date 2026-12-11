# emtrace

Command-line tool and higher-level Python library for working with `emtrace`
executables, object files, static archives, JSON exports, and runtime trace
streams.

Built on [`emtrace-core`](https://pypi.org/project/emtrace-core/) (which handles
all raw-byte record parsing and stream decoding with zero third-party
dependencies) and [`lief`](https://lief.re/) (for ELF, PE, and Mach-O section
extraction and binary editing).

## CLI Usage

```bash
emtrace run ./a.out
emtrace check ./a.out
emtrace inspect ./libfoo.a
emtrace export ./a.out -o trace_data.json
emtrace nonload ./a.out
emtrace strip ./a.out
```

## Library Usage

```python
from pathlib import Path
import emtrace

# Decode a binary's trace output directly:
report = emtrace.emtrace(Path("a.out"), istream=stream.read, ostream=out.extend)

# Check, inspect, export, or edit executables:
check = emtrace.check_path(Path("a.out"))
info = emtrace.inspect_path(Path("a.out"))
exported = emtrace.export_path(Path("a.out"))
nonloaded = emtrace.nonload_binary(Path("a.out"))
stripped = emtrace.strip_binary(Path("a.out"))
```

If you only need pure-Python record parsing and stream decoding on raw bytes or
`memoryview` objects without `lief` or a CLI, use `emtrace-core` directly.
