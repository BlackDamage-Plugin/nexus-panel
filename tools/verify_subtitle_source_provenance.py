#!/usr/bin/env python3
"""Match every source-ledger row to the exact referenced local source object.

ZIP members are read in place; nothing is extracted. The report exposes only
aggregate counts and source-reference basenames, not subtitle content/member paths.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

_SUBTITLE_EXTENSIONS = {
    ".srt", ".ass", ".ssa", ".vtt", ".webvtt", ".sub", ".smi", ".sami",
    ".ttml", ".dfxp", ".xml", ".sbv", ".lrc", ".elrc", ".scc", ".txt",
}


def _jsonl(path: Path) -> list[dict[str, Any]]:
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


def _index_files(roots: Iterable[Path]) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = defaultdict(list)
    seen: set[Path] = set()
    for root in roots:
        if root.is_file():
            paths = [root]
        elif root.is_dir():
            paths = root.rglob("*")
        else:
            continue
        for path in paths:
            if path.is_file():
                resolved = path.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    found[path.name].append(resolved)
    return found


def verify_provenance(ledger_path: Path, roots: Iterable[Path], *,
                      repo_root: Path = Path.cwd(),
                      max_member_bytes: int = 128 * 1024 * 1024) -> dict[str, Any]:
    if max_member_bytes < 1:
        raise ValueError("max_member_bytes must be positive")
    rows = _jsonl(ledger_path)
    by_ref: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen_hashes: set[str] = set()
    invalid_rows = 0
    for row in rows:
        digest = row.get("sha256")
        source_ref = row.get("source_zip")
        if not isinstance(digest, str) or len(digest) != 64 or not isinstance(source_ref, str) or not source_ref:
            invalid_rows += 1
            continue
        digest = digest.lower()
        if digest in seen_hashes:
            raise ValueError("ledger contains duplicate SHA-256 values")
        seen_hashes.add(digest)
        row["sha256"] = digest
        by_ref[source_ref].append(row)

    files_by_name = _index_files(roots)
    errors = Counter()
    matched_hashes: set[str] = set()
    source_refs_checked = 0
    archives_read = 0
    source_member_occurrences = 0
    duplicate_occurrences = 0

    def check_bytes(data: bytes, row: dict[str, Any]) -> None:
        nonlocal source_member_occurrences
        source_member_occurrences += 1
        digest = hashlib.sha256(data).hexdigest()
        if digest != row["sha256"]:
            errors["hash_mismatch"] += 1
            return
        matched_hashes.add(digest)
        if len(data) != row.get("bytes"):
            errors["byte_size_mismatch"] += 1
        encoding = row.get("encoding_detected")
        try:
            if not isinstance(encoding, str):
                raise LookupError("missing encoding")
            actual_lines = len(data.decode(encoding).splitlines())
        except (LookupError, UnicodeDecodeError):
            errors["decode_error"] += 1
            return
        if actual_lines != row.get("lines"):
            errors["line_count_mismatch"] += 1

    for source_ref, expected_rows in sorted(by_ref.items()):
        source_refs_checked += 1
        expected = {row["sha256"]: row for row in expected_rows}
        # Repo fixtures and individually stored Drive objects use each ledger row's
        # `file` field as the path; Drive IDs are references, not local basenames.
        is_zip_reference = source_ref.lower().endswith(".zip")
        if ":" in source_ref:
            is_zip_reference = source_ref.rsplit(":", 1)[-1].lower().endswith(".zip")
        if not is_zip_reference:
            for row in expected_rows:
                rel = Path(str(row.get("file", "")))
                candidate = rel if rel.is_absolute() else repo_root / rel
                if not candidate.is_file():
                    candidates = files_by_name.get(rel.name, [])
                    candidate = candidates[0] if len(candidates) == 1 else Path("/nonexistent")
                if not candidate.is_file():
                    errors["source_reference_missing"] += 1
                    continue
                try:
                    check_bytes(candidate.read_bytes(), row)
                except OSError:
                    errors["source_read_error"] += 1
            continue

        archive_name = source_ref.rsplit(":", 1)[-1]
        candidates = files_by_name.get(archive_name, [])
        if len(candidates) != 1:
            errors["source_reference_missing"] += len(expected_rows)
            continue
        archive_path = candidates[0]
        counts: Counter[str] = Counter()
        try:
            with zipfile.ZipFile(archive_path) as archive:
                archives_read += 1
                if archive.testzip() is not None:
                    errors["archive_crc_error"] += 1
                for info in archive.infolist():
                    if info.is_dir() or Path(info.filename).suffix.lower() not in _SUBTITLE_EXTENSIONS:
                        continue
                    if info.flag_bits & 1:
                        errors["encrypted_member"] += 1
                        continue
                    if info.file_size > max_member_bytes:
                        errors["oversized_member"] += 1
                        continue
                    try:
                        data = archive.read(info)
                    except (OSError, RuntimeError, zipfile.BadZipFile):
                        errors["archive_read_error"] += 1
                        continue
                    digest = hashlib.sha256(data).hexdigest()
                    row = expected.get(digest)
                    if row is None:
                        continue
                    counts[digest] += 1
                    check_bytes(data, row)
            duplicate_occurrences += sum(count - 1 for count in counts.values() if count > 1)
            for digest in expected:
                if counts[digest] == 0:
                    errors["hash_missing_from_declared_source"] += 1
        except (OSError, RuntimeError, zipfile.BadZipFile):
            errors["archive_read_error"] += 1
            errors["hash_missing_from_declared_source"] += len(expected_rows)

    missing = len(seen_hashes - matched_hashes)
    failed = invalid_rows > 0 or missing > 0 or any(errors.values()) or duplicate_occurrences > 0
    return {
        "source_provenance_verification": "fail" if failed else "pass",
        "ledger_rows": len(rows),
        "unique_hashes": len(seen_hashes),
        "source_references": source_refs_checked,
        "archives_read": archives_read,
        "source_member_occurrences": source_member_occurrences,
        "distinct_hashes_matched_to_declared_source": len(matched_hashes),
        "rows_missing_exact_source_match": missing,
        "duplicate_occurrences_within_declared_sources": duplicate_occurrences,
        "invalid_ledger_rows": invalid_rows,
        "errors": dict(sorted(errors.items())),
        "report_contains_subtitle_text": False,
        "report_contains_member_paths": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("source_roots", type=Path, nargs="+",
                        help="directories containing referenced ZIPs/Drive files")
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(),
                        help="root for repo-relative source file references")
    parser.add_argument("--max-member-bytes", type=int, default=128 * 1024 * 1024,
                        help="audit read cap only; does not alter production replay policy")
    parser.add_argument("--output", type=Path,
                        help="optional JSON output path; otherwise print to stdout")
    args = parser.parse_args()
    try:
        result = verify_provenance(args.ledger, args.source_roots,
                                   repo_root=args.repo_root,
                                   max_member_bytes=args.max_member_bytes)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if result["source_provenance_verification"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
