"""Exact source_zip pointers must resolve to the claimed bytes, not any archive."""
import hashlib
import json
import zipfile
from pathlib import Path

from tools.verify_subtitle_source_provenance import verify_provenance


def test_ledger_hash_is_verified_against_its_declared_zip(tmp_path):
    content = b"1\n00:00:01,000 --> 00:00:02,000\nHello\n"
    source = tmp_path / "source.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("private_member.srt", content)
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({
        "file": "/transient/path/source.srt",
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "lines": 3,
        "encoding_detected": "utf-8",
        "source_zip": source.name,
    }) + "\n", encoding="utf-8")

    result = verify_provenance(ledger, [tmp_path], repo_root=tmp_path)

    assert result["source_provenance_verification"] == "pass"
    assert result["distinct_hashes_matched_to_declared_source"] == 1
    assert result["rows_missing_exact_source_match"] == 0
    assert result["report_contains_member_paths"] is False


def test_hash_found_in_other_zip_does_not_satisfy_wrong_source_reference(tmp_path):
    content = b"1\n00:00:01,000 --> 00:00:02,000\nHello\n"
    with zipfile.ZipFile(tmp_path / "actual.zip", "w") as archive:
        archive.writestr("member.srt", content)
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({
        "file": "/transient/path/source.srt",
        "sha256": hashlib.sha256(content).hexdigest(),
        "bytes": len(content),
        "lines": 3,
        "encoding_detected": "utf-8",
        "source_zip": "different.zip",
    }) + "\n", encoding="utf-8")

    result = verify_provenance(ledger, [tmp_path], repo_root=tmp_path)

    assert result["source_provenance_verification"] == "fail"
    assert result["rows_missing_exact_source_match"] == 1
    assert result["errors"]["source_reference_missing"] == 1
