#!/usr/bin/env python3
"""Independently verify wave ZIP reviewer summaries against source bytes and ledger.

The reviewer record uses SHA-256 of newline-joined, sorted member hashes (not a
cryptographic Merkle tree). Reports contain ZIP basenames and aggregate counts,
never member paths or subtitle text.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

_SUBTITLE_EXTENSIONS = {
    ".srt", ".ass", ".ssa", ".vtt", ".webvtt", ".sub", ".smi", ".sami",
    ".ttml", ".dfxp", ".xml", ".sbv", ".lrc", ".elrc", ".scc", ".txt",
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = []
    with path.open("r", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON") from exc
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            rows.append(row)
    return rows


def audit_reviewer_record(reviewer_path: Path, ledger_path: Path,
                          archives: Iterable[Path], *,
                          record_type: str = "wave11_zip_verification") -> dict[str, Any]:
    reviewer_rows = [row for row in _read_jsonl(reviewer_path)
                     if row.get("type") == record_type]
    if not reviewer_rows:
        raise ValueError("reviewer record contains no wave11_zip_verification rows")
    by_zip: dict[str, dict[str, Any]] = {}
    for row in reviewer_rows:
        name = row.get("zip")
        if not isinstance(name, str) or not name or name in by_zip:
            raise ValueError("reviewer record has missing or duplicate ZIP names")
        by_zip[name] = row

    ledger: dict[str, dict[str, Any]] = {}
    for row in _read_jsonl(ledger_path):
        digest = row.get("sha256")
        if not isinstance(digest, str):
            raise ValueError("ledger row has no SHA-256")
        digest = digest.lower()
        if digest in ledger:
            raise ValueError("ledger contains duplicate SHA-256 values")
        ledger[digest] = row

    archive_paths = list(archives)
    paths_by_name = {path.name: path for path in archive_paths}
    if len(paths_by_name) != len(archive_paths):
        raise ValueError("source ZIP basenames must be unique")
    if set(paths_by_name) != set(by_zip):
        missing = sorted(set(by_zip) - set(paths_by_name))
        extra = sorted(set(paths_by_name) - set(by_zip))
        raise ValueError(f"source/reviewer ZIP sets differ (missing={len(missing)}, extra={len(extra)})")

    results: list[dict[str, Any]] = []
    all_hashes: Counter[str] = Counter()
    for name in sorted(by_zip):
        expected = by_zip[name]
        hashes: list[str] = []
        total_lines = 0
        present_in_ledger = 0
        line_count_match = 0
        missing_in_ledger = 0
        line_count_mismatch = 0
        byte_size_mismatch = 0
        decode_errors = 0
        member_duplicates = 0
        crc_error = False
        archive = paths_by_name[name]
        try:
            with zipfile.ZipFile(archive) as source:
                crc_error = source.testzip() is not None
                for info in source.infolist():
                    if info.is_dir() or Path(info.filename).suffix.lower() not in _SUBTITLE_EXTENSIONS:
                        continue
                    data = source.read(info)
                    digest = hashlib.sha256(data).hexdigest()
                    hashes.append(digest)
                    all_hashes[digest] += 1
                    row = ledger.get(digest)
                    if row is None or row.get("source_zip") != name:
                        missing_in_ledger += 1
                        continue
                    present_in_ledger += 1
                    if row.get("bytes") != len(data):
                        byte_size_mismatch += 1
                    encoding = row.get("encoding_detected")
                    try:
                        if not isinstance(encoding, str):
                            raise LookupError("missing encoding")
                        actual_lines = len(data.decode(encoding).splitlines())
                    except (LookupError, UnicodeDecodeError):
                        decode_errors += 1
                        continue
                    total_lines += actual_lines
                    if row.get("lines") == actual_lines:
                        line_count_match += 1
                    else:
                        line_count_mismatch += 1
        except (OSError, RuntimeError, zipfile.BadZipFile):
            crc_error = True

        ordered = sorted(hashes)
        hash_join_digest = hashlib.sha256("\n".join(ordered).encode("ascii")).hexdigest()
        duplicate_count = len(hashes) - len(set(hashes))
        member_duplicates += duplicate_count
        checks = {
            "files": len(hashes) == expected.get("files"),
            "total_lines": total_lines == expected.get("total_lines"),
            "hash_join_digest": hash_join_digest == expected.get("sha256_set_merkle"),
            "first_hash": (ordered[0] if ordered else None) == expected.get("first_sha"),
            "last_hash": (ordered[-1] if ordered else None) == expected.get("last_sha"),
            "ledger_count": present_in_ledger == expected.get("present_in_ledger"),
            "ledger_line_count": line_count_match == expected.get("line_count_match"),
            "ledger_missing": missing_in_ledger == expected.get("missing_in_ledger"),
            "ledger_line_mismatch": line_count_mismatch == expected.get("line_count_mismatch"),
            "ledger_mapping": missing_in_ledger == 0,
            "byte_size": byte_size_mismatch == 0,
            "decode": decode_errors == 0,
            "archive_crc": not crc_error,
            "no_duplicate_members": member_duplicates == 0,
            "reviewer_verdict": expected.get("verdict") == "PASS",
        }
        results.append({
            "zip": name,
            "files": len(hashes),
            "total_lines": total_lines,
            "ledger_matched": present_in_ledger,
            "ledger_missing": missing_in_ledger,
            "line_count_mismatch": line_count_mismatch,
            "byte_size_mismatch": byte_size_mismatch,
            "decode_errors": decode_errors,
            "duplicate_members": member_duplicates,
            "hash_join_sha256": hash_join_digest,
            "result": "PASS" if all(checks.values()) else "FAIL",
            "failed_checks": [key for key, passed in checks.items() if not passed],
        })

    duplicates_across_archives = sum(count - 1 for count in all_hashes.values() if count > 1)
    return {
        "reviewer_rows": len(reviewer_rows),
        "source_archives": len(archive_paths),
        "zip_pass_count": sum(row["result"] == "PASS" for row in results),
        "zip_fail_count": sum(row["result"] != "PASS" for row in results),
        "total_members": sum(row["files"] for row in results),
        "total_lines": sum(row["total_lines"] for row in results),
        "duplicate_occurrences_across_archives": duplicates_across_archives,
        "report_contains_member_paths": False,
        "report_contains_subtitle_text": False,
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reviewer_record", type=Path)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--record-type", default="wave11_zip_verification",
                        help="reviewer JSONL record type, e.g. wave12_zip_verification")
    parser.add_argument("archives", type=Path, nargs="+")
    parser.add_argument("--output", type=Path,
                        help="optional JSON report path; otherwise print to stdout")
    args = parser.parse_args()
    try:
        result = audit_reviewer_record(args.reviewer_record, args.ledger, args.archives,
                                       record_type=args.record_type)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if result["zip_fail_count"] == 0 and result["duplicate_occurrences_across_archives"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
