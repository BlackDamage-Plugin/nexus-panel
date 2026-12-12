#!/usr/bin/env python3
"""Build a sanitized, deduplicated syntax inventory from a V10 scan catalogue.

This transforms scanner observations into a reviewable inventory. It strips
example paths/snippets, retains normalized pattern shapes and exact aggregate
counts, links each signature to a reviewed runtime family where possible, and
keeps unknown/collision-prone observations quarantined. It does not create or
activate translation rules.

Example:
  python tools/build_subtitle_code_inventory.py \\
    google_drive/NEXUS_PATTERN_CATALOG_FINAL_30367files_v10.jsonl \\
    --manifest google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl \\
    --out google_drive/NEXUS_CODE_INVENTORY_FINAL_V10.jsonl
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from ass_tags_database import ASS_TAG_DATABASE
except Exception:  # Inventory generation still works with all ASS tags quarantined.
    ASS_TAG_DATABASE = {}

FAMILY_BY_KIND = {
    'srt_time': ('srt.vtt.sbv.cue_structure', 'opaque_preserve'),
    'vtt_time': ('srt.vtt.sbv.cue_structure', 'opaque_preserve'),
    'microdvd_frame': ('microdvd.frame_controls', 'preserve_controls_translate_payload_segments'),
    'subviewer_time': ('subviewer2.timing_controls', 'preserve_controls_translate_payload_segments'),
    'sami_sync': ('sami.xml_structure', 'preserve_markup_translate_allowed_text_nodes'),
    'lrc_timestamp': ('lrc.elrc.timing', 'preserve_timing_translate_approved_lyric_text'),
    'elrc_word_timestamp': ('lrc.elrc.timing', 'preserve_timing_translate_approved_lyric_text'),
    'ass_dialogue_line': ('ass.event_record', 'translate_text_field_only'),
    'ass_comment_line': ('ass.event_record', 'preserve_non_dialogue_event'),
    'positioning': ('ass.position_animation_clip_style', 'opaque_preserve'),
    'animation_transform': ('ass.position_animation_clip_style', 'opaque_preserve'),
    'clip_mask': ('ass.position_animation_clip_style', 'opaque_preserve'),
    'drawing_mode': ('ass.drawing_mode', 'preserve_cue_fail_closed'),
    'karaoke_timing': ('ass.karaoke_timing', 'preserve_cue_fail_closed'),
    'music_symbol': ('content.music_symbols', 'content_policy_not_code_protection'),
}

KNOWN_MARKUP = {
    'b', 'i', 'u', 's', 'font', 'br', 'ruby', 'rt', 'rp', 'c', 'v', 'lang',
    'span', 'p', 'div', 'body', 'head', 'sami', 'sync', 'style', 'tt', 'metadata',
    'layout', 'region', 'xml', 'a', 'em', 'strong', 'small', 'big', 'sub', 'sup',
}
ASS_ESCAPE_ROOTS = {r'\N', r'\n', r'\h'}
ASS_KARAOKE_ROOTS = {r'\k', r'\K', r'\kf', r'\ko', r'\kt'}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def _jsonl(path: Path):
    with path.open('r', encoding='utf-8') as stream:
        for line_no, line in enumerate(stream, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f'{path}:{line_no}: invalid JSON') from exc
            if not isinstance(row, dict):
                raise ValueError(f'{path}:{line_no}: expected object')
            yield line_no, row


def _load_families(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('runtime_families'), list):
        raise ValueError('Unsupported subtitle code family registry')
    families = {}
    for item in data['runtime_families']:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str):
            raise ValueError('Invalid runtime family entry')
        if item['id'] in families:
            raise ValueError(f'Duplicate runtime family id: {item["id"]}')
        families[item['id']] = item
    return families


def _ass_root(pattern: str) -> str | None:
    if not isinstance(pattern, str) or not pattern.startswith('\\'):
        return None
    candidates = sorted(ASS_TAG_DATABASE, key=len, reverse=True)
    for tag in candidates:
        if pattern.startswith(tag):
            return tag
    # Standard text-control escapes may not be modeled in tag database.
    for tag in (r'\N', r'\n', r'\h'):
        if pattern.startswith(tag):
            return tag
    return None

def _classify(row: dict[str, Any]) -> dict[str, Any]:
    kind = str(row.get('kind', 'unknown'))
    pattern = str(row.get('pattern', ''))
    family, action = FAMILY_BY_KIND.get(
        kind, ('unknown_or_ambiguous_candidate', 'preserve_in_recognized_container_or_fail_closed_outside'))
    status = 'candidate'
    confidence = 'low'
    reason = 'No reviewed family mapping for this scanner category.'

    if kind == 'ass_tag':
        root = _ass_root(pattern)
        if root in ASS_ESCAPE_ROOTS:
            family, action = 'ass.text_escape', 'preserve_separator_and_translate_adjacent_text'
            status, confidence = 'recognized_prefix_with_text_collision_check', 'high'
            reason = 'A two-character ASS escape prefix is recognized; catalogued suffix may be adjacent dialogue, not code.'
        elif root in ASS_KARAOKE_ROOTS:
            family, action = 'ass.karaoke_timing', 'preserve_cue_fail_closed'
            status, confidence = 'recognized_family_signature', 'high'
            reason = 'Known ASS karaoke tag root; runtime preserves the complete cue pending a dedicated rebuilder.'
        elif root == r'\p':
            family, action = 'ass.drawing_mode', 'preserve_cue_fail_closed'
            status, confidence = 'recognized_family_signature', 'high'
            reason = 'Known ASS drawing-mode root; drawing payload is not dialogue.'
        elif root:
            family, action = 'ass.override_block', 'opaque_preserve'
            status, confidence = 'recognized_family_signature', 'high'
            reason = 'Tag root is in the curated ASS tag database; runtime preserves its complete override block.'
        else:
            family, action = 'unknown_or_ambiguous_candidate', 'preserve_in_recognized_container_or_fail_closed_outside'
            reason = 'ASS-shaped token root is absent from curated tag database.'
    elif kind == 'unknown_or_rare_ass_token':
        root = _ass_root(pattern)
        if re.fullmatch(r'\\[Nn][A-Za-z][A-Za-z0-9]*', pattern):
            family, action = 'ass.text_escape', 'preserve_separator_and_translate_adjacent_text'
            status, confidence = 'collision_candidate', 'high'
            reason = 'Likely ASS newline escape concatenated with ordinary text; the full pattern must not be treated as a code token.'
        elif root in ASS_KARAOKE_ROOTS:
            family, action = 'ass.karaoke_timing', 'preserve_cue_fail_closed'
            status, confidence = 'recognized_parameter_variant', 'high'
            reason = 'Known karaoke tag with an observed parameter suffix.'
        elif root == r'\p':
            family, action = 'ass.drawing_mode', 'preserve_cue_fail_closed'
            status, confidence = 'recognized_parameter_variant', 'high'
            reason = 'Known drawing-mode tag with an observed mode value.'
        elif root:
            family, action = 'ass.override_block', 'opaque_preserve'
            status, confidence = 'recognized_parameter_variant', 'high'
            reason = 'Known ASS tag with an observed parameter; preserve the whole containing block.'
        else:
            reason = 'Catalogue category is explicitly unknown/rare; do not promote without review.'
    elif kind == 'angle_tag':
        match = re.match(r'^<\s*/?([A-Za-z][A-Za-z0-9_.:-]*)\b', pattern)
        if match and match.group(1).lower() in KNOWN_MARKUP:
            family, action = 'inline.markup_entities', 'opaque_preserve_or_fail_closed'
            status, confidence = 'recognized_markup_family_signature', 'medium'
            reason = 'Tag name is in the bounded markup vocabulary; dialect/context still governs interpretation.'
        else:
            reason = 'Unknown, malformed, or speaker/text-shaped markup candidate; no runtime rule is implied.'
    elif kind in {'ass_dialogue_line', 'ass_comment_line'}:
        status, confidence = 'recognized_structural_signature', 'high'
        reason = 'ASS event record prefix is structural, not translatable text.'
    elif kind in {'srt_time', 'vtt_time', 'microdvd_frame', 'subviewer_time', 'sami_sync',
                  'lrc_timestamp', 'elrc_word_timestamp', 'positioning', 'animation_transform',
                  'clip_mask', 'drawing_mode', 'karaoke_timing'}:
        status, confidence = 'recognized_family_signature', 'high'
        reason = 'Observed signature maps to a supported structure family; parser context remains required.'
    elif kind == 'music_symbol':
        status, confidence = 'content_not_syntax', 'high'
        reason = 'Music-note glyph is content evidence, not a control code by itself.'

    runtime_entrypoint = None
    family_entry = _FAMILY_REGISTRY.get(family)
    if family_entry:
        runtime_entrypoint = family_entry.get('runtime_entrypoint')
    # Candidate records never become their own runtime rules. The referenced
    # entrypoint is only the generic container-aware preserve/fail-closed path.
    return {
        'source_kind': kind,
        'observed_pattern': pattern,
        'pattern_sha256': hashlib.sha256(pattern.encode('utf-8')).hexdigest(),
        'family_id': family,
        'classification': status,
        'confidence': confidence,
        'runtime_action': action,
        'runtime_entrypoint': runtime_entrypoint,
        'occurrences': row.get('occurrences', 0),
        'files_seen': row.get('files_seen', 0),
        'evidence_note': reason,
    }


_FAMILY_REGISTRY: dict[str, dict[str, Any]] = {}


def _first_meta(path: Path) -> dict[str, Any]:
    for line_no, row in _jsonl(path):
        if row.get('type') == 'meta':
            return row
        if line_no > 1:
            break
    raise ValueError(f'{path}: missing first type=meta record')


def build_inventory(catalog_path: Path, manifest_path: Path, output_path: Path,
                    family_path: Path) -> dict[str, Any]:
    global _FAMILY_REGISTRY
    _FAMILY_REGISTRY = _load_families(family_path)
    catalog_meta = _first_meta(catalog_path)
    manifest_meta = _first_meta(manifest_path)
    catalog_hash = _sha256_file(catalog_path)
    manifest_hash = _sha256_file(manifest_path)
    seen: set[tuple[str, str]] = set()
    counts: Counter[str] = Counter()
    classifications: Counter[str] = Counter()
    occurrence_sum = 0
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = output_path.with_suffix(output_path.suffix + '.tmp')
    final_tmp = output_path.with_suffix(output_path.suffix + '.final.tmp')
    try:
        with tmp.open('w', encoding='utf-8', newline='\n') as out:
            for line_no, row in _jsonl(catalog_path):
                if row.get('type') == 'meta':
                    continue
                kind, pattern = row.get('kind'), row.get('pattern')
                if not isinstance(kind, str) or not isinstance(pattern, str):
                    raise ValueError(f'{catalog_path}:{line_no}: missing kind/pattern')
                key = (kind, pattern)
                if key in seen:
                    raise ValueError(f'{catalog_path}:{line_no}: duplicate kind/pattern row')
                seen.add(key)
                record = _classify(row)
                if record['family_id'] not in _FAMILY_REGISTRY:
                    raise ValueError(f'No family registry entry for {record["family_id"]}')
                occurrences = record['occurrences']
                if not isinstance(occurrences, int) or isinstance(occurrences, bool) or occurrences < 0:
                    raise ValueError(f'{catalog_path}:{line_no}: invalid occurrence count')
                counts[kind] += 1
                classifications[record['classification']] += 1
                occurrence_sum += occurrences
                # Do not persist source paths, example snippets, titles, or IDs.
                out.write(json.dumps({'type': 'signature', **record}, ensure_ascii=False) + '\n')
            out.flush()
        if catalog_meta.get('total_unique_patterns') != len(seen):
            raise ValueError('Catalog pattern-row count does not match metadata')
        if catalog_meta.get('total_pattern_occurrences') != occurrence_sum:
            raise ValueError('Catalog occurrence sum does not match metadata')
        meta = {
            'type': 'meta', 'schema_version': 1,
            'dataset_id': 'NEXUS_V10_SUBTITLE_SYNTAX_INVENTORY',
            'checked_subtitle_files': manifest_meta.get('checked_line_by_line_count'),
            'signature_rows': len(seen), 'occurrences': occurrence_sum,
            'source_catalog_sha256': catalog_hash,
            'source_manifest_sha256': manifest_hash,
            'source_catalog': catalog_path.name,
            'source_manifest': manifest_path.name,
            'runtime_rule_promotion': 'forbidden_without_review',
            'contains_source_paths': False,
            'contains_full_subtitle_lines': False,
            'candidate_patterns_may_contain_dialogue_or_personal_text': True,
            'classification_counts': dict(sorted(classifications.items())), 
            'source_kind_counts': dict(sorted(counts.items())),
            'warning': 'Scanner-derived observations are not proof of exhaustive detection; candidates and collisions are not runtime rules.'
        }
        with final_tmp.open('w', encoding='utf-8', newline='\n') as out:
            out.write(json.dumps(meta, ensure_ascii=False) + '\n')
            with tmp.open('r', encoding='utf-8') as source:
                for block in iter(lambda: source.read(1024 * 1024), ''):
                    out.write(block)
            out.flush()
        final_tmp.replace(output_path)
        return meta
    finally:
        for path in (tmp, final_tmp):
            if path.exists():
                path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('catalog', type=Path)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--families', type=Path,
                        default=ROOT / 'data' / 'subtitle_code_families.json')
    args = parser.parse_args()
    try:
        meta = build_inventory(args.catalog, args.manifest, args.out, args.families)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"SIGNATURE_ROWS={meta['signature_rows']} OCCURRENCES={meta['occurrences']} "
          f"CANDIDATES={sum(v for k, v in meta['classification_counts'].items() if 'candidate' in k)} "
          f"OUT={args.out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
