#!/usr/bin/env python3
"""Derive a current-knowledge crosswalk from the frozen W16 register.

This is deliberately not a corpus rescan. It only reclassifies a historical
unknown ASS root when its exact root is now present in the reviewed ASS tag
DB. The v1 source register is never modified and all scope counts are retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from ass_tags_database import ASS_TAG_DATABASE
DEFAULT_SOURCE = ROOT / 'docs' / 'subtitle-intelligence' / 'research' / 'W16_CODE_SIGNATURE_REGISTER_V1.jsonl'
DEFAULT_OUTPUT = ROOT / 'docs' / 'subtitle-intelligence' / 'research' / 'W16_CODE_SIGNATURE_RECONCILIATION_V2.jsonl'
FAMILIES = ROOT / 'data' / 'subtitle_code_families.json'
UNKNOWN_ASS = re.compile(r'^<UNKNOWN_ASS_TAG:([A-Za-z][A-Za-z0-9]*)>$')


def reconcile(source: Path = DEFAULT_SOURCE, output: Path = DEFAULT_OUTPUT) -> dict[str, Any]:
    rows = [json.loads(line) for line in source.read_text(encoding='utf-8').splitlines()]
    if not rows or rows[0].get('type') != 'meta':
        raise ValueError('W16 source register must begin with a meta row')
    family_data = json.loads(FAMILIES.read_text(encoding='utf-8'))
    families = {item['id']: item for item in family_data['runtime_families']}
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    promoted = []
    result_rows = [dict(rows[0])]

    for original in rows[1:]:
        row = dict(original)
        match = UNKNOWN_ASS.match(str(row.get('canonical_pattern', '')))
        root = '\\' + match.group(1) if match else None
        if (row.get('review_state') == 'quarantined_candidate' and
                row.get('format_detected') == 'ass_ssa' and root in ASS_TAG_DATABASE):
            info = ASS_TAG_DATABASE[root]
            family = families['ass.position_animation_clip_style']
            row.update({
                'canonical_pattern': root,
                'classification': 'identified_code',
                'kind': 'ass_tag',
                'logical_feature': str(info.get('category', 'unknown')),
                'family_id': 'ass.position_animation_clip_style',
                'mechanical_action': 'opaque_preserve',
                'review_state': 'known_family_observation',
                'runtime_entrypoint': family['runtime_entrypoint'],
                'runtime_status': family['runtime_status'],
                'signature_runtime_effect': 'existing_family_behavior',
                'candidate_safety_guidance': None,
            })
            signature_key = (row['format_detected'], row['classification'],
                             row['kind'], row['canonical_pattern'])
            row['signature_id'] = hashlib.sha256('\x1f'.join(signature_key).encode('utf-8')).hexdigest()
            promoted.append(root)
        result_rows.append(row)

    if len({row['signature_id'] for row in result_rows[1:]}) != len(result_rows) - 1:
        raise ValueError('Reconciliation creates duplicate normalized signatures')
    meta = result_rows[0]
    meta.update({
        'type': 'meta',
        'reconciliation_only_not_rescan': True,
        'derived_from': source.name,
        'source_register_sha256': source_hash,
        'resolved_historical_ass_candidates': sorted(promoted),
        'remaining_historical_candidate_count': sum(
            row.get('review_state') == 'quarantined_candidate' for row in result_rows[1:]),
        'known_family_observation_count': sum(
            row.get('review_state') == 'known_family_observation' for row in result_rows[1:]),
        'runtime_promotion': 'none; mappings use existing opaque-preserve family actions',
    })
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(''.join(json.dumps(row, ensure_ascii=False, sort_keys=True) + '\n'
                                for row in result_rows), encoding='utf-8')
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=DEFAULT_SOURCE)
    parser.add_argument('--out', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    meta = reconcile(args.source, args.out)
    print('RESOLVED=' + ','.join(meta['resolved_historical_ass_candidates']) +
          f" REMAINING_CANDIDATES={meta['remaining_historical_candidate_count']} OUT={args.out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
