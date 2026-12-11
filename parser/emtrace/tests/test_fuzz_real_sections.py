"""Property-based fuzz test over corrupted `.emtrace` sections of real binaries."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import pytest
from emtrace.exe._lief import HAS_LIEF, find_section_bytes, parse_binary
from emtrace_core.errors import Issue
from emtrace_core.section.export import export_section
from emtrace_core.section.inspector import check_section, summarize_records
from emtrace_core.section.records import dump_record, find_mgic, iter_records
from hypothesis import given
from hypothesis import strategies as st


@cache
def _real_sections() -> list[bytes]:
    """.emtrace sections of built example binaries, when available."""
    if not HAS_LIEF:
        return []
    root = Path(__file__).resolve().parents[3]
    candidates = [
        root / "c/build/clang/rel/examples/test_mixed",
        root / "c/build/clang/rel/examples/test_arr_cobs",
        root / "c/build/clang/rel/examples/test_strings",
        root / "rust/target/debug/examples/test_mixed",
    ]
    sections: list[bytes] = []
    for path in candidates:
        if path.is_file():
            data = find_section_bytes(
                path, ".emtrace", lambda p: parse_binary("exe", p)
            )
            if data:
                sections.append(data)
    return sections


@st.composite
def _corrupted(draw: st.DrawFn, data: bytes) -> bytes:
    out = bytearray(data)
    for _ in range(draw(st.integers(1, 8))):
        if not out:
            break
        pos = draw(st.integers(0, len(out) - 1))
        op = draw(st.sampled_from(["set", "insert", "delete", "truncate", "emt"]))
        if op == "set":
            out[pos] = draw(st.integers(0, 255))
        elif op == "insert":
            out[pos:pos] = draw(st.binary(min_size=1, max_size=8))
        elif op == "delete":
            del out[pos : pos + draw(st.integers(1, 8))]
        elif op == "truncate":
            del out[pos:]
        else:
            out[pos:pos] = b"EMT"
    return bytes(out)


def _check_issue_bounds(issue: Issue, size: int) -> None:
    if issue.offset is not None:
        assert 0 <= issue.offset <= size, issue
        assert issue.length >= 0
        assert issue.offset + issue.length <= size, issue


@given(st.data())
def test_parsing_corrupted_real_sections_is_total(data: st.DataObject) -> None:
    real = _real_sections()
    if not real:
        pytest.skip("no built example binaries available (or lief not installed)")
    blob = data.draw(_corrupted(data.draw(st.sampled_from(real))))
    previous = -1
    for record in iter_records(blob):
        assert record.start > previous
        assert record.next_offset > record.start
        previous = record.start
        for issue in record.issues:
            _check_issue_bounds(issue, len(blob))
        for span in record.spans:
            assert 0 <= span.start <= span.end <= len(blob)
        _ = dump_record(blob, record)
    _ = find_mgic(blob)
    report = check_section(blob, error_on_minor=True, debug_trace=lambda _line: None)
    for issue in [*report.errors, *report.warnings]:
        _check_issue_bounds(issue, len(blob))
    _ = summarize_records(blob)
    _ = export_section(blob)
