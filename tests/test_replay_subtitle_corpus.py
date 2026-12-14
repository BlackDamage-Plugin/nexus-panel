"""The corpus replay tool must exercise production code without leaking data."""
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REPLAYER = ROOT / "tools" / "replay_subtitle_corpus.py"
PYTHON = Path(sys.executable)


def test_replay_uses_fake_translator_and_writes_metadata_only_report(tmp_path):
    source = tmp_path / "PRIVATE-MOVIE-TITLE.srt"
    source.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\nHello there.\n",
        encoding="utf-8",
    )
    report = tmp_path / "replay.jsonl"
    env = os.environ.copy()
    env["NEXUS_USER_DIR"] = str(tmp_path / "isolated-profile")

    completed = subprocess.run(
        [str(PYTHON), str(REPLAYER), "--report-jsonl", str(report), str(source)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    row = json.loads(report.read_text(encoding="utf-8").splitlines()[0])
    assert summary["success"] == 1
    assert summary["provider_calls"] > 0
    assert summary["report_contains_raw_subtitle_text"] is False
    assert row["status"] == "success"
    assert row["source_unchanged"] is True
    assert "PRIVATE-MOVIE-TITLE" not in report.read_text(encoding="utf-8")
    assert "Hello there" not in report.read_text(encoding="utf-8")


def test_replay_accepts_source_hash_manifest_without_claiming_line_review(tmp_path):
    source = tmp_path / "sample.srt"
    data = b"1\n00:00:01,000 --> 00:00:02,000\nHello there.\n"
    source.write_bytes(data)
    import hashlib
    manifest = tmp_path / "source-hashes.jsonl"
    manifest.write_text(json.dumps({
        "status": "SOURCE_SHA256_RECONCILED",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }) + "\n", encoding="utf-8")
    report = tmp_path / "replay.jsonl"
    env = os.environ.copy()
    env["NEXUS_USER_DIR"] = str(tmp_path / "isolated-profile")

    completed = subprocess.run(
        [str(PYTHON), str(REPLAYER), "--manifest", str(manifest),
         "--require-manifest", "--report-jsonl", str(report), str(source)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    row = json.loads(report.read_text(encoding="utf-8").splitlines()[0])
    assert summary["manifest_hash_matches"] == 1
    assert summary["manifest_source_sha256_reconciled"] == 1
    assert row["manifest_record_status"] == "SOURCE_SHA256_RECONCILED"
    assert row["status"] == "success"


def test_replay_deduplicates_identical_zip_members(tmp_path):
    archive = tmp_path / "tiny_corpus.zip"
    content = b"1\n00:00:01,000 --> 00:00:02,000\nHello there.\n"
    with zipfile.ZipFile(archive, "w") as target:
        target.writestr("one.srt", content)
        target.writestr("two.srt", content)
    report = tmp_path / "replay.jsonl"
    env = os.environ.copy()
    env["NEXUS_USER_DIR"] = str(tmp_path / "isolated-profile")

    completed = subprocess.run(
        [str(PYTHON), str(REPLAYER), "--report-jsonl", str(report), str(archive)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
    )

    assert completed.returncode == 0, completed.stderr
    summary = json.loads(completed.stdout)
    rows = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
    assert summary["source_members"] == 2
    assert summary["unique_sources"] == 1
    assert summary["duplicate_members"] == 1
    assert summary["replayed"] == 1
    assert {row["status"] for row in rows} == {"success", "duplicate_sha256"}
    assert all("one.srt" not in json.dumps(row) and "two.srt" not in json.dumps(row)
               for row in rows)
