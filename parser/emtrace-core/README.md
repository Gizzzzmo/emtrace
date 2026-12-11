# emtrace-core

Pure-Python core library for parsing `emtrace` metadata records (`.emtrace` and
`.emtmeta` section bytes) and decoding runtime trace streams according to the
[emtrace trace format specification](https://gizzzzmo.github.io/emtrace/docs/).

`emtrace-core` has **no third-party dependencies** and **no CLI interface**. All
functions operate directly on byte objects (`bytes`, `bytearray`, or
`memoryview`), streams, and JSON export dicts.

For executable parsing (ELF/PE/Mach-O), section extraction, binary editing
(`strip` / `nonload`), and the `emtrace` command-line tool, see the companion
[`emtrace`](https://pypi.org/project/emtrace/) package.

## Usage

```python
import emtrace_core

# Parse records from raw .emtrace section bytes (or bytearray / memoryview):
for parsed in emtrace_core.iter_records(section_bytes):
    if parsed.ok:
        print(parsed.value)

# Validate section bytes against the trace format specification:
check = emtrace_core.check_section(section_bytes, meta_data=meta_bytes)
assert check.ok, check.errors

# Decode a runtime trace stream in memory:
out = bytearray()
report = emtrace_core.process_stream(
    section_bytes,
    runtime_stream_bytes,
    ostream=out.extend,
    meta_data=meta_bytes,
)
print(out.decode("utf-8"))
```
