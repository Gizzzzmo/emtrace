"""The ``check``, ``export``, and ``inspect`` commands (rendering only)."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from ..section import export, inspector, loading
from ..section.inspector import SectionSummary
from ..section.loading import DEFAULT_META_SECTION
from ..section.records import PTR_ENCODING_NAMES
from .output import debug_trace, print_issue


def _fmt_count(counter: Counter[str]) -> str:
    return ", ".join(f"{name}×{count}" for name, count in sorted(counter.items()))


def _print_section_summary(
    summary: SectionSummary, indent: str = "  ", *, show_mgic: bool = True
) -> None:
    counts = summary.record_counts
    print(f"{indent}records:          {_fmt_count(counts) or 'none'}")
    version_parts = [
        f"{rec} ({', '.join(f'{v}x{c}' for v, c in sorted(vers.items()))})"
        for rec, vers in sorted(summary.versions.items())
    ]
    print(f"{indent}versions:         {'; '.join(version_parts) or 'none'}")
    if summary.size_t_sizes:
        print(f"{indent}size_t widths:    {sorted(summary.size_t_sizes)}")
    if summary.byteorders:
        print(f"{indent}endianness:       {sorted(summary.byteorders)}")
    if show_mgic:
        if summary.mgic is not None:
            m = summary.mgic
            encoding = PTR_ENCODING_NAMES.get(m.ptr_encoding_id, "unknown")
            flags_str = ""
            if m.version[0] >= 3:
                hdr_note = " (packet header)" if m.has_packet_header else ""
                flags_str = f", flags {m.flags:#x}{hdr_note}"
            print(
                f"{indent}mgic:             version {m.version[0]}.{m.version[1]}, "
                f"size_t width {m.size_t_size} ({m.byteorder}), ptr width {m.ptr_size}, "
                f"alignment power {m.alignment_power}, encoding id {m.encoding_id}, "
                f"pointer encoding {m.ptr_encoding_id} ({encoding}){flags_str}"
            )
        else:
            print(f"{indent}mgic:             none")
    if summary.packet_header is not None:
        ph = summary.packet_header
        print(
            f"{indent}packet header:    version {ph.version[0]}.{ph.version[1]}, "
            f"fmt {ph.fmt_string!r}, formatter {ph.formatter}, "
            f"{len(ph.args)} arg(s) ({ph.location})"
        )
    if summary.num_errors:
        print(
            f"{indent}problems:         {summary.num_errors} error(s) in the records "
            f"(run `emtrace check` for details)"
        )


def _load(args: Any) -> loading.LoadedSection | None:
    """Load the section bytes for *args*, printing issues on failure."""
    path = Path(args.input).resolve()
    meta_file_arg = getattr(args, "meta_file", None)
    loaded = loading.load_section(
        path,
        args.format,
        args.section_name,
        meta_section_name=getattr(args, "meta_section_name", DEFAULT_META_SECTION),
        meta_file=Path(meta_file_arg) if meta_file_arg is not None else None,
    )
    for issue in loaded.warnings:
        print_issue(issue)
    if loaded.data is None:
        for issue in loaded.errors:
            print_issue(issue)
        return None
    return loaded


def _issue_bytes(issue: Any, data: bytes, meta_data: bytes | None) -> bytes | None:
    if issue.path and issue.path[0] == ".emtmeta":
        return meta_data
    return data


def cmd_check(args: Any) -> int:
    """Check that an emtrace section conforms to the trace format spec."""
    loaded = _load(args)
    if loaded is None or loaded.data is None:
        return 1
    data = loaded.data

    report = inspector.check_section(
        data,
        meta_data=loaded.meta_data,
        error_on_minor=args.error_on_minor,
        debug_trace=debug_trace(getattr(args, "debug_script", False)),
    )
    for issue in report.warnings:
        print_issue(issue, _issue_bytes(issue, data, loaded.meta_data))
    for issue in report.errors:
        print_issue(issue, _issue_bytes(issue, data, loaded.meta_data))

    if report.errors:
        print(
            f"check failed: {len(report.errors)} error(s), "
            f"{len(report.warnings)} warning(s).",
            file=sys.stderr,
        )
        return 1

    if report.warnings:
        print(
            f"check passed with {len(report.warnings)} warning(s).",
            file=sys.stderr,
        )
    else:
        print("check passed.", file=sys.stderr)
    return 0


def cmd_export(args: Any) -> int:
    """Export all trace-point metadata from an emtrace section as JSON."""
    loaded = _load(args)
    if loaded is None or loaded.data is None:
        return 1

    report = export.export_section(
        loaded.data,
        meta_data=loaded.meta_data,
        meta_from_fallback=loaded.meta_from_fallback,
        section_address=loaded.section_address,
        position_independent=loaded.position_independent,
        debug_trace=debug_trace(args.debug_script),
    )
    if not report.ok:
        for issue in report.errors:
            print_issue(issue, _issue_bytes(issue, loaded.data, loaded.meta_data))
        return 1

    assert report.output is not None
    for w in report.warnings:
        print_issue(w)
    out_text = json.dumps(report.output, indent=2)

    if args.output == "-":
        print(out_text)
    else:
        out_path = Path(args.output)
        _ = out_path.write_text(out_text, encoding="utf-8")
        print(
            f"Wrote {report.trace_points} trace point(s) to '{out_path}'.",
            file=sys.stderr,
        )

    return 0


def cmd_inspect(args: Any) -> int:
    """Summarize the emtrace data of an archive, object file, or executable."""
    report = inspector.inspect_path(
        Path(args.input),
        args.section_name,
        debug_trace(args.debug_script),
        meta_section_name=getattr(args, "meta_section_name", DEFAULT_META_SECTION),
    )
    for issue in report.errors:
        print_issue(issue)
    for issue in report.warnings:
        # A raw-bytes fallback is informational, not a failure.
        print(f"note:             {issue.message}")
    if not report.ok:
        return 1

    assert report.path is not None
    print(f"input:            {report.path}")
    print(f"type:             {report.input_type}")

    if report.archive is not None:
        _render_archive(report.archive)
    elif report.binary is not None:
        _render_binary(report.binary, args.section_name)
    elif report.raw is not None:
        _render_raw(report.raw)
    return 0


def _render_archive(details: inspector.ArchiveDetails) -> None:
    with_emtrace = details.with_emtrace
    print(
        f"members:          {details.members_total} total, "
        f"{len(with_emtrace)} with '{details.section_name}'"
    )
    if with_emtrace:
        print()
        print(
            f"  {'member':<20} {'sh_addralign':>12} {'rec align':>9} "
            f"{'effective':>9} {'mgic':>4}  records"
        )
        for entry in with_emtrace:
            align_str = str(entry.alignment) if entry.alignment is not None else "?"
            rec_str = str(entry.rec_power) if entry.rec_power is not None else "-"
            eff_str = str(entry.member_power) if entry.member_power is not None else "?"
            summary = entry.summary
            problems = f" ({summary.num_errors} error(s))" if summary.num_errors else ""
            print(
                f"  {entry.name:<20} {align_str:>12} {rec_str:>9} "
                f"{eff_str:>9} {'yes' if summary.mgic is not None else 'no':>4}  "
                f"{_fmt_count(summary.record_counts) or 'none'}{problems}"
            )

        print()
        if details.best_power is not None:
            print(
                f"highest possible alignment power: {details.best_power} "
                f"(constrained by: {', '.join(details.constrainers)})"
            )
            if details.unknown_alignment:
                print(
                    f"excluded from the minimum (unknown section alignment): "
                    f"{', '.join(details.unknown_alignment)}"
                )
        else:
            print("highest possible alignment power: unknown (no alignment info)")

    if details.with_meta:
        print()
        print(
            f"metadata ({details.meta_section_name}): {len(details.with_meta)} member(s)"
        )
        for name, summary in details.with_meta:
            problems = f" ({summary.num_errors} error(s))" if summary.num_errors else ""
            print(
                f"  {name:<20} {_fmt_count(summary.record_counts) or 'none'}{problems}"
            )


def _render_binary(details: inspector.BinaryDetails, section_name: str) -> None:
    if details.elf_type is not None:
        linked = details.linked if details.linked is not None else False
        print(
            f"elf type:         {details.elf_type} "
            f"({'linked' if linked else 'unlinked object'})"
        )

    if details.summary is not None:
        alignment = details.alignment
        align_str = (
            f"sh_addralign {alignment}"
            if alignment is not None
            else "alignment unknown"
        )
        print(
            f"section:          {section_name}, size {details.content_len} bytes, {align_str}"
        )
        if alignment is not None and alignment > 0:
            print(
                f"                  (sh_addralign power {alignment.bit_length() - 1})"
            )
        _print_section_summary(details.summary)

        if details.summary.mgic is not None:
            print("alignment:        " + "; ".join(details.notes))
    else:
        print(f"section:          {section_name} (absent)")

    if details.meta_summary is not None:
        print(
            f"meta section:     {details.meta_section_name}, "
            f"size {details.meta_content_len} bytes"
        )
        _print_section_summary(details.meta_summary, show_mgic=False)


def _render_raw(details: inspector.RawDetails) -> None:
    assert details.summary is not None
    _print_section_summary(details.summary)
    if details.summary.mgic is not None and details.notes:
        print("alignment:        " + "; ".join(details.notes))
