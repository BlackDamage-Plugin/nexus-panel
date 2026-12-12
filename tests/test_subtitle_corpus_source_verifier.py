import hashlib
import json
import zipfile

from tools.verify_subtitle_corpus_sources import verify_sources


def test_source_verifier_matches_archive_hash_bytes_and_line_count(tmp_path):
    content = b"1\r\n00:00:01,000 --> 00:00:02,000\r\nHello\r\n"
    digest = hashlib.sha256(content).hexdigest()
    row = {
        "status": "CHECKED_LINE_BY_LINE",
        "sha256": digest,
        "file": "source.srt",
        "bytes": len(content),
        "lines": len(content.decode("utf-8").splitlines()),
        "encoding_detected": "utf-8",
    }
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps(row) + "\n", encoding="utf-8")
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/source.srt", content)

    result = verify_sources(manifest, [archive_path])

    assert result["source_hash_verification"] == "pass"
    assert result["distinct_hashes_matched"] == 1
    assert result["distinct_hashes_missing"] == 0
    assert result["byte_size_mismatches"] == []
    assert result["line_count_mismatches"] == []


def test_source_verifier_includes_enhanced_lrc_archive_members(tmp_path):
    content = b"[00:12.34]<00:12.34>Hello\n"
    digest = hashlib.sha256(content).hexdigest()
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({
        "status": "CHECKED_LINE_BY_LINE", "sha256": digest,
        "file": "song.elrc", "bytes": len(content), "lines": 1,
        "encoding_detected": "utf-8",
    }) + "\n", encoding="utf-8")
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/song.elrc", content)

    result = verify_sources(manifest, [archive_path])

    assert result["source_hash_verification"] == "pass"
    assert result["distinct_hashes_matched"] == 1
    assert result["subtitle_like_members_examined"] == 1


def test_source_verifier_includes_ytt_archive_members(tmp_path):
    content = b'<transcript><text start="0.0" dur="1.0">hello</text></transcript>'
    digest = hashlib.sha256(content).hexdigest()
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({
        "status": "CHECKED_LINE_BY_LINE", "sha256": digest,
        "file": "source.ytt", "bytes": len(content), "lines": 1,
        "encoding_detected": "utf-8",
    }) + "\n", encoding="utf-8")
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("nested/source.ytt", content)

    result = verify_sources(manifest, [archive_path])

    assert result["source_hash_verification"] == "pass"
    assert result["distinct_hashes_matched"] == 1
    assert result["subtitle_like_members_examined"] == 1


def test_source_verifier_flags_bom_conflict_and_line_count_disagreement(tmp_path):
    content = b"\xef\xbb\xbfA\r\nB\xff"
    digest = hashlib.sha256(content).hexdigest()
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({
        "status": "CHECKED_LINE_BY_LINE", "sha256": digest,
        "file": "ambiguous.ssa", "bytes": len(content), "lines": 1,
        "encoding_detected": "utf-16",
    }) + "\n", encoding="utf-8")
    archive_path = tmp_path / "ambiguous.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("ambiguous.ssa", content)

    result = verify_sources(manifest, [archive_path])

    assert result["distinct_hashes_matched"] == 1
    assert result["source_hash_verification"] == "fail"
    assert len(result["encoding_mismatches"]) == 1
    assert len(result["line_count_mismatches"]) == 1
    assert "ambiguous.ssa" not in json.dumps(result)
    assert "ambiguous.zip" not in json.dumps(result)


def test_source_verifier_reports_missing_hash_without_extracting_archive(tmp_path):
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({
        "status": "CHECKED_LINE_BY_LINE", "sha256": "a" * 64,
        "file": "missing.srt", "bytes": 1, "lines": 1,
        "encoding_detected": "utf-8",
    }) + "\n", encoding="utf-8")
    archive_path = tmp_path / "source.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("../../outside.srt", b"different")

    result = verify_sources(manifest, [archive_path])

    assert result["source_hash_verification"] == "fail"
    assert result["distinct_hashes_missing"] == 1
    assert not (tmp_path.parent / "outside.srt").exists()
