#!/usr/bin/env python3
"""Validate that every ASS/SSA signature in a source register has a disposition."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / 'docs/subtitle-intelligence/research/ASS_REVIEW_CHECKPOINT.json'


def main() -> int:
    checkpoint = json.loads(CHECKPOINT.read_text(encoding='utf-8'))
    source = ROOT / checkpoint['source_register']
    review = ROOT / checkpoint['review_record']
    source_bytes = source.read_bytes()
    review_bytes = review.read_bytes()
    if hashlib.sha256(source_bytes).hexdigest() != checkpoint['source_sha256']:
        raise SystemExit('Source register hash changed; regenerate/review from the new source.')
    if hashlib.sha256(review_bytes).hexdigest() != checkpoint['review_record_sha256']:
        raise SystemExit('Review file hash changed; update checkpoint after intentional review edits.')

    source_rows = [json.loads(line) for line in source_bytes.decode('utf-8').splitlines()]
    review_rows = [json.loads(line) for line in review_bytes.decode('utf-8').splitlines()]
    ass_rows = [(line_no, row) for line_no, row in enumerate(source_rows, 1)
                if row.get('type') == 'signature' and row.get('format_detected') == 'ass_ssa']
    dispositions = review_rows[1:]
    source_ids = [row['signature_id'] for _, row in ass_rows]
    review_ids = [row['signature_id'] for row in dispositions]
    if len(source_ids) != len(set(source_ids)):
        raise SystemExit('Source ASS signatures are not unique by signature_id.')
    if len(review_ids) != len(set(review_ids)):
        raise SystemExit('Review file contains duplicate signature_id rows.')
    if set(source_ids) != set(review_ids):
        missing = sorted(set(source_ids) - set(review_ids))
        extra = sorted(set(review_ids) - set(source_ids))
        raise SystemExit(f'Signature coverage mismatch: missing={missing}, extra={extra}')
    expected_lines = {row['signature_id']: line_no for line_no, row in ass_rows}
    if any(row['source_line'] != expected_lines[row['signature_id']] for row in dispositions):
        raise SystemExit('Review source line cursor does not match source register.')
    if len(dispositions) != checkpoint['reviewed_ass_signatures']:
        raise SystemExit('Checkpoint reviewed count does not match disposition rows.')
    statuses = Counter(row['implementation_status'] for row in dispositions)
    if dict(sorted(statuses.items())) != checkpoint['dispositions_by_status']:
        raise SystemExit('Checkpoint disposition status counts do not match review rows.')
    unresolved = [row for row in dispositions
                  if row['implementation_status'].startswith('reviewed_pending_')]
    if sorted(row['signature_id'] for row in unresolved) != sorted(
            checkpoint['pending_runtime_trace_signature_ids']):
        raise SystemExit('Checkpoint pending signature list does not match review rows.')
    v12 = checkpoint.get('v12_priority_review')
    v12_count = 0
    if v12:
        v12_path = ROOT / v12['disposition_file']
        v12_bytes = v12_path.read_bytes()
        if hashlib.sha256(v12_bytes).hexdigest() != v12['disposition_sha256']:
            raise SystemExit('V12 priority disposition hash changed; update checkpoint after review.')
        v12_rows = [json.loads(line) for line in v12_bytes.decode('utf-8').splitlines()]
        v12_items = v12_rows[1:]
        patterns = [row.get('canonical_pattern') for row in v12_items]
        if (len(v12_items) != v12['reviewed_patterns'] or
                len(patterns) != len(set(patterns)) or
                len(v12_items) != 17):
            raise SystemExit('V12 priority excerpt row count or unique pattern check failed.')
        if 'not the complete catalog' not in v12_rows[0].get('source_scope', ''):
            raise SystemExit('V12 priority excerpt must retain its partial-scope warning.')
        v12_count = len(v12_items)
    print(f"ASS signature dispositions valid: W16 {len(dispositions)}/{len(ass_rows)}; "
          f"V12 visible priority excerpt={v12_count}; source cursor after line "
          f"{checkpoint['cursor_after_source_line']}; pending runtime traces={len(unresolved)}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
