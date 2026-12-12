#!/usr/bin/env python3
"""Cross-check supplied subtitle scan JSONL reports without reading source media.

This checks report-internal arithmetic and identity consistency only. It cannot
prove that the original files were fully inspected or that the scanner's
classifications are correct.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(item, dict):
                raise ValueError(f"{path}:{line_no}: expected a JSON object")
            rows.append(item)
    return rows


def audit_reports(manifest_path: Path, ledger_path: Path,
                  catalog_path: Path) -> dict[str, Any]:
    manifest_rows = _read_jsonl(manifest_path)
    ledger_rows = _read_jsonl(ledger_path)
    catalog_rows = _read_jsonl(catalog_path)
    if not manifest_rows or manifest_rows[0].get("type") != "meta":
        raise ValueError("Manifest must start with a type=meta record")
    if not catalog_rows or catalog_rows[0].get("type") != "meta":
        raise ValueError("Catalog must start with a type=meta record")

    manifest_meta = manifest_rows[0]
    catalog_meta = catalog_rows[0]
    checked = [r for r in manifest_rows[1:]
               if r.get("status") == "CHECKED_LINE_BY_LINE"]
    blocked = [r for r in manifest_rows[1:]
               if r.get("status") != "CHECKED_LINE_BY_LINE"]
    patterns = catalog_rows[1:]

    checked_hashes = [r.get("sha256") for r in checked]
    ledger_hashes = [r.get("sha256") for r in ledger_rows]
    invalid_hashes = sum(not isinstance(h, str) or not _SHA256.fullmatch(h)
                         for h in checked_hashes + ledger_hashes)
    checked_hash_set = set(checked_hashes)
    ledger_hash_set = set(ledger_hashes)
    duplicates_checked = len(checked_hashes) - len(checked_hash_set)
    duplicates_ledger = len(ledger_hashes) - len(ledger_hash_set)

    ledger_by_hash = {r.get("sha256"): r for r in ledger_rows}
    compared_fields = ("file", "bytes", "lines", "format_detected",
                       "encoding_detected", "lines_with_findings")
    field_mismatches = 0
    for row in checked:
        ledger = ledger_by_hash.get(row.get("sha256"))
        if ledger is not None and any(row.get(key) != ledger.get(key)
                                      for key in compared_fields):
            field_mismatches += 1

    occurrence_sum = sum(r.get("occurrences", 0) for r in patterns
                         if isinstance(r.get("occurrences"), int))
    malformed_occurrences = sum(
        not isinstance(r.get("occurrences"), int) or r.get("occurrences", -1) < 0
        for r in patterns)
    non_false_send = sum(r.get("send_to_ai") is not False for r in patterns)
    suspected_newline_concatenations = [
        r for r in patterns
        if r.get("kind") == "unknown_or_rare_ass_token"
        and isinstance(r.get("pattern"), str)
        and re.fullmatch(r"\\N[A-Za-z][A-Za-z0-9]*", r["pattern"])
    ]
    unknown_text_entries = [
        r for r in checked
        if isinstance(r.get("format_detected"), str)
        and r["format_detected"].startswith("unknown(")
        and Path(str(r.get("file", ""))).suffix.lower() in {".txt", ".json", ".xml"}
    ]

    errors: list[str] = []
    warnings: list[str] = []
    declared_checked = manifest_meta.get("checked_line_by_line_count")
    if declared_checked != len(checked):
        errors.append("manifest checked count does not match checked rows")
    if catalog_meta.get("total_files_scanned") != len(ledger_rows):
        errors.append("catalog file count does not match ledger rows")
    if catalog_meta.get("total_unique_patterns") != len(patterns):
        errors.append("catalog unique-pattern count does not match rows")
    if catalog_meta.get("total_pattern_occurrences") != occurrence_sum:
        errors.append("catalog occurrence total does not match row sum")
    if invalid_hashes:
        errors.append("one or more checked/ledger hashes are missing or malformed")
    if duplicates_checked or duplicates_ledger:
        errors.append("duplicate hashes found in checked manifest or ledger")
    if checked_hash_set != ledger_hash_set:
        errors.append("checked-manifest and ledger SHA256 sets differ")
    if field_mismatches:
        errors.append("checked-manifest metadata differs from the ledger")
    if malformed_occurrences:
        errors.append("catalog has malformed occurrence counts")
    if non_false_send:
        warnings.append("catalog contains signatures not explicitly marked send_to_ai=false")
    if suspected_newline_concatenations:
        warnings.append(
            "unknown ASS signatures include likely \\N-plus-word concatenations; "
            "these are scanner over-classifications, not evidence that the escapes are unknown"
        )
    if unknown_text_entries:
        warnings.append(
            "checked manifest includes unknown text-file formats; review these before "
            "calling every checked row a subtitle file"
        )
    if blocked:
        warnings.append("blocked/non-subtitle rows are separate from the checked count")

    formats = Counter(str(r.get("format_detected", "(missing)")) for r in checked)
    return {
        "report_internal_consistency": "pass" if not errors else "fail",
        "independent_source_scan_verification": False,
        "declared_checked_count": declared_checked,
        "checked_manifest_rows": len(checked),
        "unique_checked_sha256": len(checked_hash_set),
        "ledger_rows": len(ledger_rows),
        "unique_ledger_sha256": len(ledger_hash_set),
        "blocked_manifest_rows": len(blocked),
        "manifest_ledger_hash_sets_equal": checked_hash_set == ledger_hash_set,
        "manifest_ledger_metadata_mismatches": field_mismatches,
        "catalog_pattern_rows": len(patterns),
        "catalog_occurrences_sum": occurrence_sum,
        "catalog_suspected_ass_newline_concatenation_patterns": len(suspected_newline_concatenations),
        "catalog_suspected_ass_newline_concatenation_occurrences": sum(
            r["occurrences"] for r in suspected_newline_concatenations
            if isinstance(r.get("occurrences"), int)),
        "unknown_text_file_entries": [
            {"file": r.get("file"), "format_detected": r.get("format_detected"),
             "sha256": r.get("sha256")}
            for r in unknown_text_entries
        ],
        "formats": dict(sorted(formats.items())),
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("--output", type=Path,
                        help="optional JSON output path; otherwise print to stdout")
    args = parser.parse_args()
    try:
        result = audit_reports(args.manifest, args.ledger, args.catalog)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if result["report_internal_consistency"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
