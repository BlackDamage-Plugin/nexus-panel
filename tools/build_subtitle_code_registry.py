#!/usr/bin/env python3
"""Generate the checked-in index of known subtitle code mechanics.

ASS token semantics are sourced from ASS_TAG_DATABASE and mapped to the closed
family actions in data/subtitle_code_families.json. Other entries describe
format grammars handled by existing parser entrypoints. This generates an
inventory/reference index, not dynamic executable rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ass_tags_database import ASS_TAG_DATABASE

DEFAULT_OUT = ROOT / 'data' / 'subtitle_code_registry.json'
DEFAULT_FAMILIES = ROOT / 'data' / 'subtitle_code_families.json'

# These are grammar families, not regex payloads. Recognition stays in the
# named, reviewed code entrypoint.
GRAMMAR_ENTRIES = (
    ('srt.cue_timing', 'srt_vtt_sbv', 'SRT cue identifiers, comma-or-period millisecond timestamp separators preserved verbatim, X1/X2/Y1/Y2 coordinates, blank-line boundaries and payload spans; WebVTT settings and SBV timing remain dialect-specific',
     'srt.vtt.sbv.cue_structure'),
    ('srt.timing_anomalies', 'srt', 'Malformed timestamp rows, missing cue separators and unknown nonblank timing suffixes remain quarantined; preserve the ambiguous cue and do not translate boundary-like rows',
     'srt.timing_anomaly'),
    ('srt.braced_ass_controls', 'srt', 'Balanced braced ASS-like SRT controls remain opaque while adjacent eligible text translates; unbalanced blocks fail closed',
     'srt.braced_ass_control'),
    ('srt.inline_timestamp_candidate', 'srt', 'WebVTT-style inline timestamps in SRT are ambiguous; preserve the entire affected cue fail closed',
     'srt.inline_timestamp_candidate'),
    ('vtt.cue_markup', 'webvtt', 'WEBVTT header and validated vertical/line/position/size/align/region settings, NOTE/STYLE/REGION blocks and inline tags',
     'srt.vtt.sbv.cue_structure'),
    ('inline.markup_entities', 'srt_vtt_ass', 'quoted markup tags, entities, comments and source-positioned controls',
     'inline.markup_entities'),
    ('sami.sync_markup', 'sami', 'SAMI document structure, SYNC timing, attributes and allowed text nodes',
     'sami.xml_structure'),
    ('ttml.timing_markup', 'ttml_dfxp_xml', 'validated TTML elements, time attributes, regions and text nodes',
     'ttml.xml_timing_structure'),
    ('microdvd.frame_controls', 'microdvd', 'frame ranges, style controls and semantic pipe separators',
     'microdvd.frame_controls'),
    ('subviewer2.controls', 'subviewer2', 'section headers, time ranges, [br] separators and [COLF]/[STYLE]/[SIZE]/[FONT] styling controls',
     'subviewer2.timing_controls'),
    ('lrc.elrc.timestamps', 'lrc_elrc', 'line/word timestamps and metadata; phrase text requires alignment policy',
     'lrc.elrc.timing'),
    ('unsupported.broadcast_binary', 'scc_stl_pac_itt_mpl_tmp', 'binary/encoded broadcast payload without a verified text adapter',
     'broadcast_binary_or_unimplemented'),
    ('unknown.ambiguous_candidate', 'multiple', 'unreviewed code-shaped or malformed input; preserve or fail closed',
     'unknown_or_ambiguous_candidate'),
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _load_families(path: Path) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    data = json.loads(path.read_text(encoding='utf-8'))
    rows = data.get('runtime_families')
    if data.get('schema_version') != 1 or not isinstance(rows, list):
        raise ValueError('Unsupported code family registry')
    families = {row['id']: row for row in rows if isinstance(row, dict) and isinstance(row.get('id'), str)}
    if len(families) != len(rows):
        raise ValueError('Invalid or duplicate runtime family')
    return data, families


def _family_for_ass_tag(tag: str, info: dict[str, Any]) -> tuple[str, str]:
    category = str(info.get('category', 'unknown'))
    if tag in {r'\N', r'\n', r'\h'}:
        return 'ass.text_escape', 'preserve_separator_and_translate_adjacent_text'
    if category == 'drawing':
        return 'ass.drawing_mode', 'preserve_cue_fail_closed'
    if category == 'karaoke':
        return 'ass.karaoke_timing', 'preserve_cue_fail_closed'
    return 'ass.position_animation_clip_style', 'opaque_preserve'


def _entry_id(scope: str, value: str) -> str:
    return hashlib.sha256((scope + '\0' + value).encode('utf-8')).hexdigest()[:16]


def build_registry(output: Path = DEFAULT_OUT,
                   family_path: Path = DEFAULT_FAMILIES) -> dict[str, Any]:
    family_data, families = _load_families(family_path)
    entries = []
    for tag, info in sorted(ASS_TAG_DATABASE.items()):
        family_id, action = _family_for_ass_tag(tag, info)
        family = families.get(family_id)
        if family is None:
            raise ValueError(f'Missing ASS tag family: {family_id}')
        entries.append({
            'id': 'ass.tag.' + _entry_id('ass', tag),
            'format': 'ass_ssa',
            'code': tag,
            'kind': 'ass_tag',
            'logical_feature': str(info.get('category', 'unknown')),
            'tag_class': str(info.get('class', '')),
            'database_name': str(info.get('name', '')),
            'database_description': str(info.get('description', '')),
            'database_translatable_flag': bool(info.get('translatable', False)),
            'database_visual_only': bool(info.get('visual_only', False)),
            'mechanical_action': action,
            'family_id': family_id,
            'runtime_status': family['runtime_status'],
            'runtime_entrypoint': family['runtime_entrypoint'],
            'parameter_values_are_code': True,
            'dynamic_rule': False,
        })
    for code_id, fmt, description, family_id in GRAMMAR_ENTRIES:
        family = families.get(family_id)
        if family is None:
            raise ValueError(f'Missing grammar family: {family_id}')
        entries.append({
            'id': code_id,
            'format': fmt,
            'code': None,
            'kind': 'grammar_family',
            'logical_feature': description,
            'mechanical_action': family['translation_action'],
            'family_id': family_id,
            'runtime_status': family['runtime_status'],
            'runtime_entrypoint': family['runtime_entrypoint'],
            'dynamic_rule': False,
        })
    ids = [row['id'] for row in entries]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate code registry ID')
    result = {
        'schema_version': 1,
        'registry_version': 4,
        'source_database_sha256': _sha256(ROOT / 'ass_tags_database.py'),
        'family_registry_sha256': _sha256(family_path),
        'known_ass_tag_count': len(ASS_TAG_DATABASE),
        'grammar_family_count': len(GRAMMAR_ENTRIES),
        'entry_count': len(entries),
        'candidate_policy': 'unknown observations are quarantined; this registry does not auto-promote patterns',
        'runtime_families': entries,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temp = output.with_suffix(output.suffix + '.tmp')
    try:
        temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temp.replace(output)
    finally:
        if temp.exists():
            temp.unlink()
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=DEFAULT_OUT)
    parser.add_argument('--families', type=Path, default=DEFAULT_FAMILIES)
    args = parser.parse_args()
    try:
        result = build_registry(args.out, args.families)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"KNOWN_ASS_TAGS={result['known_ass_tag_count']} GRAMMAR_FAMILIES={result['grammar_family_count']} "
          f"ENTRIES={result['entry_count']} OUT={args.out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
