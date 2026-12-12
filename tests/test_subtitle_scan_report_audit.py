import json

from tools.audit_subtitle_scan_reports import audit_reports


def _write_jsonl(path, records):
    path.write_text("".join(json.dumps(row) + "\n" for row in records), encoding="utf-8")
    return path


def test_audit_checks_report_arithmetic_and_emits_scanner_review_warnings(tmp_path):
    digest = "a" * 64
    manifest = _write_jsonl(tmp_path / "manifest.jsonl", [
        {"type": "meta", "checked_line_by_line_count": 1},
        {"status": "CHECKED_LINE_BY_LINE", "sha256": digest,
         "file": "/scan/README.txt", "bytes": 12, "lines": 1,
         "format_detected": "unknown(.txt)", "encoding_detected": "utf-8",
         "lines_with_findings": 0},
    ])
    ledger = _write_jsonl(tmp_path / "ledger.jsonl", [
        {"sha256": digest, "file": "/scan/README.txt", "bytes": 12,
         "lines": 1, "format_detected": "unknown(.txt)",
         "encoding_detected": "utf-8", "lines_with_findings": 0},
    ])
    catalog = _write_jsonl(tmp_path / "catalog.jsonl", [
        {"type": "meta", "total_files_scanned": 1, "total_unique_patterns": 1,
         "total_pattern_occurrences": 2},
        {"kind": "unknown_or_rare_ass_token", "pattern": r"\NBeautiful",
         "occurrences": 2, "send_to_ai": False},
    ])

    result = audit_reports(manifest, ledger, catalog)

    assert result["report_internal_consistency"] == "pass"
    assert result["independent_source_scan_verification"] is False
    assert result["unique_checked_sha256"] == 1
    assert result["catalog_suspected_ass_newline_concatenation_occurrences"] == 2
    assert result["unknown_text_file_entries"][0]["file"].endswith("README.txt")
    assert any("over-classifications" in warning for warning in result["warnings"])
    assert any("unknown text-file formats" in warning for warning in result["warnings"])


def test_audit_fails_when_manifest_ledger_hash_sets_differ(tmp_path):
    manifest = _write_jsonl(tmp_path / "manifest.jsonl", [
        {"type": "meta", "checked_line_by_line_count": 1},
        {"status": "CHECKED_LINE_BY_LINE", "sha256": "a" * 64,
         "file": "a.srt", "bytes": 1, "lines": 1, "format_detected": "srt",
         "encoding_detected": "utf-8", "lines_with_findings": 0},
    ])
    ledger = _write_jsonl(tmp_path / "ledger.jsonl", [
        {"sha256": "b" * 64, "file": "a.srt", "bytes": 1, "lines": 1,
         "format_detected": "srt", "encoding_detected": "utf-8",
         "lines_with_findings": 0},
    ])
    catalog = _write_jsonl(tmp_path / "catalog.jsonl", [
        {"type": "meta", "total_files_scanned": 1, "total_unique_patterns": 0,
         "total_pattern_occurrences": 0},
    ])

    result = audit_reports(manifest, ledger, catalog)

    assert result["report_internal_consistency"] == "fail"
    assert "checked-manifest and ledger SHA256 sets differ" in result["errors"]
