"""Unit tests for pure-bytes section checking, summarizing, and JSON export."""

from __future__ import annotations

import emtrace_core
import pytest
from emtrace_core._testing import (
    build_mgic_record,
    build_phdr_record,
    build_trce_record,
    leaf,
)
from emtrace_core.section.export import export_section, load_export
from emtrace_core.section.inspector import check_section, summarize_records
from emtrace_core.section.records import (
    MGIC_FLAG_PACKET_HEADER,
    PTR_ENCODING_MGIC_DELTA,
)


def run_check(
    data: bytes,
    *,
    meta_data: bytes | None = None,
    error_on_minor: bool = False,
) -> tuple[list[str], list[str]]:
    report = check_section(data, meta_data=meta_data, error_on_minor=error_on_minor)
    return (
        [issue.describe() for issue in report.warnings],
        [issue.describe() for issue in report.errors],
    )


def aligned_section(alignment_power: int = 0) -> bytes:
    """A valid section: MGIC followed by a TRCE record at an aligned offset."""
    mgic = build_mgic_record(alignment_power=alignment_power)
    trce = build_trce_record(fmt_string="{0}", args=[("int", 4, 0, [])])
    if alignment_power == 0:
        return mgic + trce
    step = 2**alignment_power
    pad_len = (-len(mgic)) % step
    return mgic + b"\x00" * pad_len + trce


def test_check_valid_section():
    warnings, errors = run_check(aligned_section())
    assert errors == []
    assert warnings == []


def test_check_valid_section_with_alignment():
    warnings, errors = run_check(aligned_section(alignment_power=3))
    assert errors == []
    assert warnings == []


def test_check_no_mgic():
    _, errors = run_check(build_trce_record())
    assert any("No MGIC record found." in e for e in errors)


def test_check_duplicate_mgic():
    data = build_mgic_record() + build_mgic_record()
    _, errors = run_check(data)
    assert any("exactly one" in e for e in errors)


def test_check_trce_major_version_mismatch():
    data = build_mgic_record() + build_trce_record(trace_version=(255, 0))
    _, errors = run_check(data)
    assert any("unsupported record version 255.0" in e for e in errors)


def test_check_mgic_major_version_mismatch():
    data = build_mgic_record(magic_version=(255, 0))
    _, errors = run_check(data)
    assert any("unsupported record version 255.0" in e for e in errors)


def test_check_minor_version_ignored_by_default():
    data = build_mgic_record() + build_trce_record(trace_version=(1, 9))
    _, errors = run_check(data)
    assert errors == []


def test_check_unknown_record_type_errors():
    unknown = bytearray(build_trce_record())
    unknown[10:14] = b"BLUB"
    data = build_mgic_record() + bytes(unknown)
    _, errors = run_check(data)
    assert any("unknown record type b'BLUB'" in issue for issue in errors)


def test_check_misaligned_record():
    data = build_mgic_record(alignment_power=3) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "declares alignment power 3" in e
        and "only conform to an alignment power of 0" in e
        for e in errors
    )


def test_check_alignment_power_within_common_alignment():
    mgic = build_mgic_record(alignment_power=4)
    data = mgic + b"\x00" * (80 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert not any("alignment power" in e for e in errors)


def test_check_alignment_power_above_common_alignment():
    mgic = build_mgic_record(alignment_power=5)
    data = mgic + b"\x00" * (80 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "declares alignment power 5" in e
        and "only conform to an alignment power of 4" in e
        for e in errors
    )
    assert any("Records not 2^5-aligned" in e for e in errors)


def test_check_alignment_unconstrained_single_record():
    data = build_mgic_record(alignment_power=8)
    _, errors = run_check(data)
    assert not any("alignment power" in e for e in errors)


def test_check_address_representable():
    mgic = build_mgic_record(ptr_size=1, alignment_power=0)
    data = mgic + b"\x00" * (256 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert any(
        "cannot be represented in a 1-byte emt_ptr_t with alignment power 0" in e
        for e in errors
    )


def test_check_address_representable_ok():
    mgic = build_mgic_record(ptr_size=1, alignment_power=0)
    trce = build_trce_record()
    data = mgic + trce
    _, errors = run_check(data)
    assert not any("cannot be represented" in e for e in errors)


def test_check_address_uniqueness_includes_mgic():
    data = build_mgic_record(ptr_size=2, alignment_power=0) + build_trce_record()
    _, errors = run_check(data)
    assert not any("emt_ptr_t" in e for e in errors)


def test_check_framing_overlap():
    data = bytearray(build_mgic_record() + build_trce_record(fmt_string="x"))
    trce_start = len(build_mgic_record())
    data[trce_start + 5] = 14
    _, errors = run_check(bytes(data))
    assert any("overlap" in e or "inside the 14-byte framing" in e for e in errors)


def test_check_mgic_bad_encoding():
    data = bytearray(build_mgic_record(encoding_id=5))
    _, errors = run_check(bytes(data))
    assert any("unknown encoding_id=5" in e for e in errors)


def test_check_mgic_v2_bad_pointer_encoding():
    data = build_mgic_record(ptr_encoding_id=0, magic_version=(2, 0))
    _, errors = run_check(data)
    assert any("unknown ptr_encoding_id=0" in e for e in errors)


def test_check_delta_pointers_have_no_pointer_width_bound():
    mgic = build_mgic_record(
        ptr_size=1,
        alignment_power=0,
        ptr_encoding_id=2,
        magic_version=(2, 0),
    )
    data = mgic + b"\x00" * (300 - len(mgic)) + build_trce_record()
    _, errors = run_check(data)
    assert not any("cannot be represented" in e for e in errors)


def test_check_trce_invalid_flag():
    data = build_mgic_record() + build_trce_record(
        fmt_string="{0}", args=[("int", 4, 7, [])]
    )
    _, errors = run_check(data)
    assert any("invalid flag=7" in e for e in errors)


def test_check_trce_bad_formatter():
    data = build_mgic_record() + build_trce_record(formatter_id=9)
    _, errors = run_check(data)
    assert any("unknown formatter_id=9" in e for e in errors)


def test_check_v3_without_packet_header():
    mgic = build_mgic_record(
        alignment_power=0,
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    data = mgic + build_trce_record()
    _, errors = run_check(data)
    assert errors == []
    _, errors_empty_meta = run_check(data, meta_data=b"")
    assert errors_empty_meta == []


def test_check_v3_with_valid_packet_header_ignores_meta_alignment_and_ptr_bound():
    mgic = build_mgic_record(
        ptr_size=1,
        alignment_power=8,
        ptr_encoding_id=1,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    meta = b"\x00" * 513 + build_phdr_record(args=[leaf("uint32_t", 4)])
    _, errors = run_check(mgic, meta_data=meta)
    assert errors == []


def test_check_v3_packet_header_consistency_errors():
    mgic_with_hdr = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    mgic_no_hdr = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    phdr = build_phdr_record(args=[leaf("uint32_t", 4)])

    _, errors = run_check(mgic_with_hdr, meta_data=None)
    assert any("no metadata section" in e for e in errors)

    _, errors = run_check(mgic_with_hdr, meta_data=b"")
    assert any("no PHDR record was found" in e for e in errors)

    _, errors = run_check(mgic_with_hdr, meta_data=phdr + phdr)
    assert any("Found 2 PHDR records" in e for e in errors)

    _, errors = run_check(mgic_no_hdr, meta_data=phdr)
    assert any("does not declare a packet header" in e for e in errors)


def test_check_rejects_records_in_wrong_section():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=0,
        magic_version=(3, 0),
    )
    phdr = build_phdr_record(args=[leaf("uint32_t", 4)])
    trce = build_trce_record()

    _, errors = run_check(mgic + phdr)
    assert any("belongs in the metadata section" in e for e in errors)

    _, errors = run_check(mgic, meta_data=trce)
    assert any("belongs in the trace section" in e for e in errors)


def test_check_phdr_bad_formatter_and_error_on_minor():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    bad_fmt = build_phdr_record(formatter_id=99)
    _, errors = run_check(mgic, meta_data=bad_fmt)
    assert any(".emtmeta" in e and "unknown formatter_id=99" in e for e in errors)

    newer_minor = build_phdr_record(phdr_version=(1, 2))
    _, default_errors = run_check(mgic, meta_data=newer_minor)
    _, strict_errors = run_check(mgic, meta_data=newer_minor, error_on_minor=True)
    assert default_errors == []
    assert any(".emtmeta" in e and "version 1.2 is newer" in e for e in strict_errors)


def test_export_and_load_with_packet_header():
    mgic = build_mgic_record(
        ptr_encoding_id=PTR_ENCODING_MGIC_DELTA,
        flags=MGIC_FLAG_PACKET_HEADER,
        magic_version=(3, 0),
    )
    trce = build_trce_record(fmt_string="msg {0}", args=[leaf("int", 4)])
    phdr = build_phdr_record(fmt_string="[{0}] ", args=[leaf("uint32_t", 4)])

    report = export_section(mgic + trce, meta_data=phdr)
    assert report.ok, report.errors
    assert report.output is not None
    assert report.output["packet_header"] is not None

    loaded = load_export(report.output)
    assert loaded.ok, loaded.errors
    assert loaded.mgic is not None and loaded.mgic.has_packet_header
    assert loaded.packet_header is not None
    assert loaded.packet_header.fmt_string == "[{0}] "
    assert len(loaded.records) == 1

    missing = export_section(mgic + trce)
    assert not missing.ok
    assert any("no metadata section" in e.message for e in missing.errors)

    bad_doc = dict(report.output)
    bad_doc["packet_header"] = None
    bad_loaded = load_export(bad_doc)
    assert not bad_loaded.ok
    assert any("'packet_header' is missing" in e.message for e in bad_loaded.errors)


def test_summarize_valid_section():
    summary = summarize_records(aligned_section())
    assert summary.record_counts == {"MGIC": 1, "TRCE": 1}
    assert summary.versions["MGIC"]["1.0"] == 1
    assert summary.versions["TRCE"]["3.0"] == 1
    assert summary.mgic is not None
    assert summary.num_trace_points == 1
    assert summary.size_t_sizes == {8}
    assert summary.byteorders == {"little"}


def test_summarize_common_alignment():
    mgic = build_mgic_record()
    trce = build_trce_record()
    pad = b"\x00" * (256 - len(mgic))
    summary = summarize_records(mgic + pad + trce)
    assert summary.common_alignment_power == 8


def test_summarize_common_alignment_single_record_at_zero():
    summary = summarize_records(build_trce_record())
    assert summary.common_alignment_power is None


def test_error_on_minor_rejects_newer_minor_only_when_requested():
    data = build_mgic_record() + build_trce_record(trace_version=(3, 1))
    _, default_errors = run_check(data)
    _, strict_errors = run_check(data, error_on_minor=True)
    assert default_errors == []
    assert any("version 3.1 is newer" in issue for issue in strict_errors)


def test_check_reports_junk_emt_between_valid_records():
    data = build_mgic_record() + b"EMT" + bytes(11) + build_trce_record()
    _, errors = run_check(data)
    assert any("size_t width is 0" in issue for issue in errors)


def test_check_accepts_v3_padding():
    data = build_mgic_record() + build_trce_record(args=[leaf("int", 4, padding=5)])
    _, errors = run_check(data)
    assert errors == []


def test_check_debug_trace_receives_annotated_record_dumps():
    lines: list[str] = []
    report = check_section(aligned_section(), debug_trace=lines.append)
    assert report.ok
    assert any("format string" in line for line in lines)
    assert any("MGIC record" in line for line in lines)


def test_summarize_records_counts_record_errors():
    section = build_mgic_record() + build_trce_record(args=[("int", 4, 17, [])])
    summary = summarize_records(section)
    assert summary.num_errors == 1


def test_export_has_version_and_round_trips_records():
    section = build_mgic_record() + build_trce_record(
        fmt_string="export {0}", args=[("int", 4, 0, [])]
    )
    report = export_section(
        section, section_address=0x40_0000, position_independent=False
    )
    assert report.ok
    assert report.output is not None
    assert report.output["emtrace_core_version"] == emtrace_core.__version__
    loaded = load_export(report.output)
    assert loaded.ok
    assert loaded.mgic is not None
    assert loaded.section_address == 0x40_0000
    assert loaded.position_independent is False
    assert len(loaded.records) == 1
    assert next(iter(loaded.records.values())).fmt_string == "export {0}"


@pytest.mark.parametrize(
    ("document", "expected"),
    [
        ({}, "no 'emtrace_core_version'"),
        ({"emtrace_core_version": "other"}, "exported by emtrace-core other"),
        (
            {"emtrace_core_version": emtrace_core.__version__},
            "Malformed JSON export",
        ),
    ],
)
def test_load_export_rejects_missing_different_or_malformed_documents(
    document: dict[str, object], expected: str
):
    report = load_export(document)
    assert not report.ok
    assert expected in report.errors[0].message
