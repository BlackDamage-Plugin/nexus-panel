"""The wave reviewer record must be reproducible from raw ZIP members."""
import hashlib
import json
import zipfile
from pathlib import Path

from tools.audit_wave11_reviewer_record import audit_reviewer_record


def _fixtures(tmp_path: Path):
    archive = tmp_path / "wave.zip"
    members = {
        "one.srt": b"1\n00:00:01,000 --> 00:00:02,000\nHello\n",
        "two.ass": b"[Events]\nFormat: Text\nDialogue: 0,0,Default,,0,0,0,,world\n",
    }
    with zipfile.ZipFile(archive, "w") as target:
        for name, content in members.items():
            target.writestr(name, content)

    hashes = sorted(hashlib.sha256(data).hexdigest() for data in members.values())
    total_lines = 0
    ledger_rows = []
    for name, content in members.items():
        digest = hashlib.sha256(content).hexdigest()
        lines = len(content.decode("utf-8").splitlines())
        total_lines += lines
        ledger_rows.append({
            "file": name,
            "sha256": digest,
            "bytes": len(content),
            "lines": lines,
            "encoding_detected": "utf-8",
            "source_zip": archive.name,
        })
    reviewer = {
        "type": "wave11_zip_verification",
        "zip": archive.name,
        "files": len(members),
        "total_lines": total_lines,
        "sha256_set_merkle": hashlib.sha256("\n".join(hashes).encode("ascii")).hexdigest(),
        "first_sha": hashes[0],
        "last_sha": hashes[-1],
        "present_in_ledger": len(members),
        "line_count_match": len(members),
        "missing_in_ledger": 0,
        "line_count_mismatch": 0,
        "verdict": "PASS",
    }
    reviewer_path = tmp_path / "reviewer.jsonl"
    reviewer_path.write_text(json.dumps(reviewer) + "\n", encoding="utf-8")
    ledger_path = tmp_path / "ledger.jsonl"
    ledger_path.write_text("".join(json.dumps(row) + "\n" for row in ledger_rows), encoding="utf-8")
    return reviewer_path, ledger_path, archive, reviewer


def test_reviewer_record_is_checked_against_archive_and_ledger(tmp_path):
    reviewer, ledger, archive, _ = _fixtures(tmp_path)

    result = audit_reviewer_record(reviewer, ledger, [archive])

    assert result["zip_pass_count"] == 1
    assert result["zip_fail_count"] == 0
    assert result["total_members"] == 2
    assert result["results"][0]["failed_checks"] == []
    assert result["report_contains_member_paths"] is False
    assert result["report_contains_subtitle_text"] is False


def test_wave12_record_type_is_supported(tmp_path):
    reviewer_path, ledger, archive, reviewer = _fixtures(tmp_path)
    reviewer["type"] = "wave12_zip_verification"
    reviewer_path.write_text(json.dumps(reviewer) + "\n", encoding="utf-8")

    result = audit_reviewer_record(reviewer_path, ledger, [archive],
                                   record_type="wave12_zip_verification")

    assert result["zip_pass_count"] == 1
    assert result["zip_fail_count"] == 0


def test_reviewer_hash_commitment_mismatch_fails_closed(tmp_path):
    reviewer_path, ledger, archive, reviewer = _fixtures(tmp_path)
    reviewer["sha256_set_merkle"] = "0" * 64
    reviewer_path.write_text(json.dumps(reviewer) + "\n", encoding="utf-8")

    result = audit_reviewer_record(reviewer_path, ledger, [archive])

    assert result["zip_fail_count"] == 1
    assert "hash_join_digest" in result["results"][0]["failed_checks"]
