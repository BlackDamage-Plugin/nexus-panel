#!/usr/bin/env python3
"""Validate that every ASS/SSA signature in a source register has a disposition."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT = ROOT / 'docs/subtitle-intelligence/research/ASS_REVIEW_CHECKPOINT.json'
V12_WORKLIST = ROOT / 'docs/subtitle-intelligence/research/ASS_V12_FULL_CATALOG_WORKLIST_V1.jsonl.gz'
FILE16_REPLAY = ROOT / 'docs/subtitle-intelligence/research/ASS_V12_FILE16_RUNTIME_REPLAY_V1.jsonl'
V12_CONTEXT_DISPOSITIONS = ROOT / 'docs/subtitle-intelligence/research/ASS_V12_ORDERED_CONTEXT_DISPOSITIONS_V1.jsonl'


def validate_v12_worklist() -> tuple[int, int]:
    if not V12_WORKLIST.is_file() or not FILE16_REPLAY.is_file():
        raise SystemExit('V12 ASS worklist or file-level replay record is missing.')
    states: Counter[str] = Counter()
    scopes: Counter[str] = Counter()
    ids: set[str] = set()
    ordinals: set[int] = set()
    forbidden = {'observed_pattern', 'pattern', 'example_locations', 'file', 'source_text', 'raw'}
    with gzip.open(V12_WORKLIST, 'rt', encoding='utf-8') as stream:
        first = json.loads(next(stream))
        if first.get('type') != 'meta' or first.get('contains_raw_patterns_or_source_names') is not False:
            raise SystemExit('V12 worklist metadata missing or privacy contract invalid.')
        expected = first.get('catalog_rows')
        for line_no, line in enumerate(stream, 2):
            row = json.loads(line)
            if forbidden.intersection(row):
                raise SystemExit(f'V12 worklist row {line_no} contains a forbidden source field.')
            signature_id = row.get('signature_id')
            ordinal = row.get('ordinal_in_full_catalog')
            if (not isinstance(signature_id, str) or not re.fullmatch(r'[0-9a-f]{64}', signature_id) or
                    not isinstance(ordinal, int) or ordinal in ordinals or signature_id in ids):
                raise SystemExit(f'V12 worklist row {line_no} has an invalid or duplicate stable key.')
            ids.add(signature_id)
            ordinals.add(ordinal)
            states[row.get('review_state', 'missing')] += 1
            scopes[row.get('scope', 'missing')] += 1
    if expected != len(ids) or ordinals != set(range(1, expected + 1)):
        raise SystemExit('V12 worklist count/order does not match catalog metadata.')
    dispositions = [json.loads(line) for line in V12_CONTEXT_DISPOSITIONS.read_text(encoding='utf-8').splitlines()]
    if (len(dispositions) != 4 or dispositions[0].get('reviewed_records') != 3 or
            dispositions[0].get('contains_raw_patterns_or_source_names') is not False or
            hashlib.sha256(V12_CONTEXT_DISPOSITIONS.read_bytes()).hexdigest() != first.get('review_disposition_sha256')):
        raise SystemExit('Ordered V12 context disposition record or digest is invalid.')
    review_rows = dispositions[1:]
    if ([row.get('catalog_ordinal') for row in review_rows] != [270, 271, 272] or
            len({row.get('signature_id') for row in review_rows}) != 3 or
            any(row.get('type') != 'disposition' for row in review_rows)):
        raise SystemExit('Ordered V12 context disposition cursor or stable keys are invalid.')
    test_hash = hashlib.sha256((ROOT / 'tests/test_subtitle_safety.py').read_bytes()).hexdigest()
    if (review_rows[0].get('decision') != 'covered_by_existing_ass_override_block_opaque_preservation' or
            review_rows[0].get('runtime_test_sha256') != test_hash or
            review_rows[1].get('decision') != 'covered_by_existing_ass_rotation_family_and_opaque_override_preservation' or
            review_rows[1].get('control_boundary_test_sha256') != test_hash or
            review_rows[1].get('provider_fragments_on_inspected_members') != 0 or
            review_rows[2].get('decision') != 'covered_by_existing_ass_font_size_family_and_opaque_override_preservation' or
            review_rows[2].get('runtime_test_sha256') != test_hash or
            review_rows[2].get('all_observed_occurrences_inside_balanced_override_blocks') is not True):
        raise SystemExit('Ordered V12 context disposition is incomplete or a linked test changed.')
    manual_rows = [json.loads(line) for line in gzip.open(V12_WORKLIST, 'rt', encoding='utf-8')
                   if 'manual_review_record' in line]
    by_id = {row.get('signature_id'): row for row in manual_rows}
    if (len(by_id) != 3 or set(by_id) != {row.get('signature_id') for row in review_rows} or
            by_id[review_rows[0]['signature_id']].get('review_state') != 'reviewed_existing_generic_opaque_override_mechanic' or
            by_id[review_rows[1]['signature_id']].get('review_state') != 'reviewed_existing_ass_rotation_family_opaque_preservation' or
            by_id[review_rows[2]['signature_id']].get('review_state') != 'reviewed_existing_ass_font_size_family_opaque_preservation'):
        raise SystemExit('V12 worklist does not point to both exact reviewed dispositions.')

    replay_rows = [json.loads(line) for line in FILE16_REPLAY.read_text(encoding='utf-8').splitlines()]
    if not replay_rows or replay_rows[0].get('type') != 'meta':
        raise SystemExit('File16 replay metadata missing.')
    meta, members = replay_rows[0], replay_rows[1:]
    if (meta.get('members_in_archive') != 107 or meta.get('members_hash_matched') != 107 or
            meta.get('ass_ssa_members') != 29 or len(members) != meta.get('ass_ssa_members') or
            meta.get('replayed_success') + meta.get('failed_closed') != len(members) or
            meta.get('provider_code_fragments') != 0 or
            meta.get('source_member_filenames_included') is not False or
            meta.get('raw_subtitle_text_included') is not False):
        raise SystemExit('File16 replay coverage or privacy assertions failed.')
    member_hashes = [row.get('member_sha256') for row in members]
    if len(set(member_hashes)) != 29 or any(not re.fullmatch(r'[0-9a-f]{64}', h or '') for h in member_hashes):
        raise SystemExit('File16 replay member hashes are missing or duplicated.')
    for row in members:
        if row.get('provider_code_fragments') != 0:
            raise SystemExit('ASS code reached a provider fragment in file16 replay record.')
        if row.get('review_status') == 'runtime_replay_pass' and not (
                row.get('event_count_preserved') and row.get('control_spans_preserved')):
            raise SystemExit('A successful file16 replay lacks event/control preservation checks.')
        if row.get('review_status') == 'failed_closed' and (row.get('provider_calls') or row.get('provider_fragments')):
            raise SystemExit('A fail-closed file16 member was submitted to the provider.')
    file15 = ROOT / 'docs/subtitle-intelligence/research/ASS_V12_FILE15_RUNTIME_REPLAY_V1.jsonl'
    if file15.is_file():
        rows = [json.loads(line) for line in file15.read_text(encoding='utf-8').splitlines()]
        if not rows or rows[0].get('type') != 'meta':
            raise SystemExit('File15 replay metadata missing.')
        meta15, members15 = rows[0], rows[1:]
        if (meta15.get('members_in_archive') != 150 or meta15.get('members_hash_matched') != 150 or
                meta15.get('ass_ssa_members') != 89 or len(members15) != 89 or
                meta15.get('replayed_success') != 69 or meta15.get('failed_closed') != 20 or
                meta15.get('provider_code_fragments') != 0 or
                meta15.get('source_member_filenames_included') is not False or
                meta15.get('raw_subtitle_text_included') is not False):
            raise SystemExit('File15 replay coverage or privacy assertions failed.')
        by_hash = {row.get('member_sha256'): row for row in members15}
        if len(by_hash) != 89 or any(row.get('provider_code_fragments') != 0 for row in members15):
            raise SystemExit('File15 replay member hashes or provider-control assertions failed.')
        for row in members15:
            if row.get('review_status') == 'runtime_replay_pass' and not (
                    row.get('event_count_preserved') and row.get('control_spans_preserved')):
                raise SystemExit('A successful file15 replay lacks event/control preservation checks.')
            if row.get('review_status') == 'failed_closed' and (row.get('provider_calls') or row.get('provider_fragments')):
                raise SystemExit('A fail-closed file15 member was submitted to the provider.')
    return len(ids), len(members)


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
    v12_rows, file16_members = validate_v12_worklist()
    print(f"ASS signature dispositions valid: W16 {len(dispositions)}/{len(ass_rows)}; "
          f"V12 visible priority excerpt={v12_count}; full V12 worklist={v12_rows}; "
          f"file16 ASS/SSA runtime records={file16_members}; pending W16 runtime traces={len(unresolved)}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
