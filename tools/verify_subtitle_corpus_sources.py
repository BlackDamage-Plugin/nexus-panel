#!/usr/bin/env python3
"""Verify checked-manifest hashes and line counts against source files/ZIPs.

ZIP members are inspected in place and never extracted. This validates only the
source paths supplied to the command; it cannot prove that Drive contains no
additional, unlisted corpus files.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

try:  # Support both `python tools/...py` and `from tools import ...`.
    from .scan_subtitle_codes import decode_bytes
except ImportError:  # pragma: no cover - exercised by direct script execution
    from scan_subtitle_codes import decode_bytes

_SUBTITLE_EXTENSIONS = {
    ".srt", ".ass", ".ssa", ".vtt", ".webvtt", ".sub", ".smi", ".sami",
    ".ttml", ".dfxp", ".xml", ".sbv", ".lrc", ".elrc", ".scc", ".txt", ".ytt",
}
_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")


def _manifest(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict) or row.get("status") != "CHECKED_LINE_BY_LINE":
                continue
            digest = row.get("sha256")
            if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                raise ValueError(f"{path}:{line_no}: invalid SHA-256")
            if digest in rows:
                raise ValueError(f"{path}:{line_no}: duplicate checked SHA-256")
            rows[digest] = row
    return rows


def _candidate_files(inputs: Iterable[Path]) -> list[Path]:
    found: set[Path] = set()
    for item in inputs:
        if item.is_dir():
            paths = item.rglob("*")
        else:
            paths = (item,)
        for path in paths:
            if not path.is_file():
                continue
            if path.suffix.lower() == ".zip" or path.suffix.lower() in _SUBTITLE_EXTENSIONS:
                found.add(path.resolve())
    return sorted(found)


def verify_sources(manifest_path: Path, source_paths: Iterable[Path], *,
                   max_member_bytes: int = 64 * 1024 * 1024) -> dict[str, Any]:
    expected = _manifest(manifest_path)
    matched: set[str] = set()
    source_matches: Counter[str] = Counter()
    size_mismatches: list[dict[str, Any]] = []
    line_mismatches: list[dict[str, Any]] = []
    decode_errors: list[dict[str, Any]] = []
    encoding_mismatches: list[dict[str, Any]] = []
    source_files = _candidate_files(source_paths)
    archive_count = 0
    examined_members = 0
    oversized_members: list[dict[str, Any]] = []

    def check(data: bytes, source_kind: str) -> None:
        digest = hashlib.sha256(data).hexdigest()
        row = expected.get(digest)
        if row is None:
            return
        source_matches[digest] += 1
        if len(data) != row.get("bytes"):
            size_mismatches.append({"sha256": digest, "source_kind": source_kind,
                                    "expected": row.get("bytes"), "actual": len(data)})
        expected_encoding = row.get("encoding_detected", row.get("encoding", "utf-8"))
        try:
            text, actual_encoding = decode_bytes(data, expected_encoding)
            actual_lines = len(text.splitlines())
            if actual_encoding != expected_encoding:
                encoding_mismatches.append({"sha256": digest, "source_kind": source_kind,
                                            "expected": expected_encoding,
                                            "actual": actual_encoding})
            expected_lines = row.get("lines", row.get("line_count"))
            if actual_lines != expected_lines:
                line_mismatches.append({"sha256": digest, "source_kind": source_kind,
                                        "expected": expected_lines, "actual": actual_lines})
        except (LookupError, UnicodeDecodeError) as exc:
            decode_errors.append({"sha256": digest, "source_kind": source_kind,
                                  "encoding": expected_encoding,
                                  "error_type": type(exc).__name__})
        matched.add(digest)

    for path in source_files:
        if path.suffix.lower() == ".zip":
            archive_count += 1
            try:
                with zipfile.ZipFile(path) as archive:
                    for info in archive.infolist():
                        if info.is_dir() or Path(info.filename).suffix.lower() not in _SUBTITLE_EXTENSIONS:
                            continue
                        examined_members += 1
                        if info.flag_bits & 1:
                            decode_errors.append({"source_kind": "archive_member",
                                                  "error_type": "encrypted_zip_entry"})
                            continue
                        if info.file_size > max_member_bytes:
                            oversized_members.append({"source_kind": "archive_member",
                                                      "size": info.file_size,
                                                      "limit": max_member_bytes})
                            continue
                        data = archive.read(info)  # reads and CRC-checks; does not extract
                        check(data, "archive_member")
            except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
                decode_errors.append({"source_kind": "archive", "error_type": type(exc).__name__})
        else:
            examined_members += 1
            try:
                if path.stat().st_size > max_member_bytes:
                    oversized_members.append({"source_kind": "standalone_file",
                                              "size": path.stat().st_size,
                                              "limit": max_member_bytes})
                    continue
                check(path.read_bytes(), "standalone_file")
            except OSError as exc:
                decode_errors.append({"source_kind": "standalone_file",
                                      "error_type": type(exc).__name__})

    missing = sorted(set(expected) - matched)
    clean = not (missing or size_mismatches or line_mismatches or encoding_mismatches
                 or decode_errors or oversized_members)
    return {
        "source_hash_verification": "pass" if clean else "fail",
        "scope_note": "Only the provided paths were searched; additional unlisted Drive files are not ruled out.",
        "manifest_checked_rows": len(expected),
        "distinct_hashes_matched": len(matched),
        "distinct_hashes_missing": len(missing),
        "source_files_examined": len(source_files),
        "archives_read": archive_count,
        "subtitle_like_members_examined": examined_members,
        "duplicate_source_occurrences_for_matched_hashes": sum(max(0, n - 1) for n in source_matches.values()),
        "byte_size_mismatches": size_mismatches,
        "line_count_mismatches": line_mismatches,
        "encoding_mismatches": encoding_mismatches,
        "decode_or_archive_errors": decode_errors,
        "oversized_members": oversized_members,
        "missing_hash_samples": missing[:20],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("sources", type=Path, nargs="+",
                        help="source files, ZIP archives, or directories to search")
    parser.add_argument("--max-member-bytes", type=int, default=64 * 1024 * 1024)
    args = parser.parse_args()
    if args.max_member_bytes < 1:
        parser.error("--max-member-bytes must be positive")
    try:
        result = verify_sources(args.manifest, args.sources,
                                max_member_bytes=args.max_member_bytes)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["source_hash_verification"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
