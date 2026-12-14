#!/usr/bin/env python3
"""Compile per-scan signature inventories into one deduplicated, actionable register.

The register has one row per normalized (format, classification, kind, pattern)
signature. Counts are explicitly archive-scope sums: if the same source hash was
scanned in multiple archives, per-archive inventories cannot prove a unique-file
count. No source paths, member names, titles, or subtitle lines are emitted.

This compiler links each observation to an existing closed runtime family and
its tested entrypoint. It does not turn candidates into executable rules.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from ass_tags_database import ASS_TAG_DATABASE
except Exception:
    ASS_TAG_DATABASE = {}

FAMILY_FILE = ROOT / 'data' / 'subtitle_code_families.json'
_UNKNOWN_FAMILY = 'unknown_or_ambiguous_candidate'


def _load_families(path: Path) -> tuple[int, dict[str, dict[str, Any]]]:
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('schema_version') != 1 or not isinstance(data.get('runtime_families'), list):
        raise ValueError('Unsupported family registry')
    families = {}
    for row in data['runtime_families']:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str) or row['id'] in families:
            raise ValueError('Invalid or duplicate family id')
        families[row['id']] = row
    return data.get('registry_version', 1), families


def _signature_family(fmt: str, kind: str, pattern: str) -> tuple[str, str]:
    """Return (closed family id, logical feature) for a normalized scanner row."""
    fmt = str(fmt or 'legacy_unspecified')
    if fmt == 'srt' and kind in {'srt_ass_alignment', 'srt_ass_override_candidate'}:
        return 'srt.braced_ass_control', kind
    if fmt == 'srt' and kind == 'srt_inline_timestamp_candidate':
        return 'srt.inline_timestamp_candidate', 'webvtt_timestamp_shape_in_srt_payload'
    if kind in {'ass_tag', 'ass_escape'}:
        root = pattern if pattern.startswith('\\') else ''
        if root in {r'\N', r'\n', r'\h'}:
            return 'ass.text_escape', 'line_or_hard_space_separator'
        if root in {r'\k', r'\K', r'\kf', r'\ko', r'\kt'}:
            return 'ass.karaoke_timing', 'timed_karaoke'
        if root == r'\p':
            return 'ass.drawing_mode', 'vector_drawing_mode'
        tag_info = ASS_TAG_DATABASE.get(root, {})
        category = str(tag_info.get('category', ''))
        if kind == 'ass_tag' and tag_info:
            return 'ass.position_animation_clip_style', category or 'ass_override_control'
        return _UNKNOWN_FAMILY, 'unknown_ass_token_candidate'
    if kind == 'ass_override_block':
        return 'ass.override_block', 'balanced_ass_override_container'
    if fmt == 'srt' and kind in {
            'srt_cue_boundary_candidate', 'srt_malformed_timing_candidate',
            'srt_timing_suffix_candidate'}:
        return 'srt.timing_anomaly', kind
    if kind in {'cue_timestamp', 'cue_identifier', 'webvtt_header', 'webvtt_metadata_block',
                'vtt_inline_timestamp', 'physical_line_boundary'}:
        return 'srt.vtt.sbv.cue_structure', kind
    if kind.startswith('ass_'):
        if 'karaoke' in kind:
            return 'ass.karaoke_timing', kind
        if 'drawing' in kind:
            return 'ass.drawing_mode', kind
        if 'event' in kind or 'format' in kind:
            return 'ass.event_record', kind
        return 'ass.override_block', kind
    if kind == 'semantic_line_separator':
        if fmt == 'microdvd':
            return 'microdvd.frame_controls', 'pipe_line_separator'
        if fmt == 'subviewer2':
            return 'subviewer2.timing_controls', 'br_line_separator'
    if kind in {'markup_tag', 'unknown_markup_tag', 'unclosed_markup_candidate',
                'encoded_text_entity', 'xml_tag', 'xml_caption_text',
                'xml_entity_reference', 'xml_declaration_or_comment'}:
        if fmt == 'ttml_dfxp':
            return 'ttml.xml_timing_structure', kind
        if fmt == 'sami':
            return 'sami.xml_structure', kind
        return 'inline.markup_entities', kind
    if kind.startswith(('microdvd_',)):
        return 'microdvd.frame_controls', kind
    if kind.startswith(('subviewer_',)):
        return 'subviewer2.timing_controls', kind
    if kind.startswith(('lrc_', 'elrc_')):
        return 'lrc.elrc.timing', kind
    if fmt.startswith('unknown') or kind.startswith(('unknown_', 'unclosed_')):
        return _UNKNOWN_FAMILY, kind
    if kind == 'scc_encoded_caption_record':
        return 'broadcast_binary_or_unimplemented', 'encoded_caption_payload'
    if kind.startswith(('cue_', 'webvtt_', 'srt_')) or 'timestamp' in kind:
        return 'srt.vtt.sbv.cue_structure', kind
    return _UNKNOWN_FAMILY, kind


def _candidate_safety_guidance(fmt: str, kind: str) -> str:
    """Return conservative next-step guidance, never an approval decision."""
    if kind == 'ass_unbalanced_brace':
        return 'retain_entire_cue_until_balanced_override_fixture_passes'
    if kind == 'malformed_ass_event':
        return 'fail_closed_before_provider_until_event_field_boundary_is_validated'
    if kind == 'unknown_ass_tag':
        return 'preserve_inside_balanced_override; do_not_create_tag_specific_rule_without_dialect_evidence'
    if kind == 'srt_ass_override_candidate':
        return 'preserve_balanced_brace_block_opaque; fail_closed_if_unbalanced'
    if kind == 'srt_inline_timestamp_candidate':
        return 'fail_closed_entire_srt_cue_until_inline_timestamp_dialect_is_supported'
    if kind == 'unclosed_markup_candidate':
        return 'retain_entire_cue_until_markup_boundary_is_validated'
    if kind == 'unknown_markup_tag':
        return 'keep_opaque_or_fail_closed_until_lexeme_and_adjacent_text_are_reviewed'
    if fmt.startswith('unknown') or kind == 'unknown_candidate':
        return 'keep_file_unclassified_until_format_and_delimiter_grammar_are_validated'
    return 'candidate_only; no_signature_specific_behavior_until_review_and_tests_pass'


def _inventory_meta(path: Path) -> dict[str, Any]:
    with path.open('r', encoding='utf-8') as stream:
        line = stream.readline()
    try:
        meta = json.loads(line)
    except json.JSONDecodeError as exc:
        raise ValueError(f'{path}: invalid first JSON record') from exc
    if not isinstance(meta, dict) or meta.get('type') != 'meta':
        raise ValueError(f'{path}: missing first type=meta record')
    return meta


def _inventory_rows(path: Path):
    with path.open('r', encoding='utf-8') as stream:
        next(stream, None)
        for line_no, line in enumerate(stream, 2):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f'{path}:{line_no}: invalid JSON') from exc
            if not isinstance(row, dict):
                raise ValueError(f'{path}:{line_no}: expected JSON object')
            if row.get('type') == 'signature':
                yield row


def compile_registry(inputs: list[Path], output: Path,
                     families_path: Path = FAMILY_FILE) -> dict[str, Any]:
    version, families = _load_families(families_path)
    aggregate: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    input_hashes = []
    files_scanned_sum = 0
    unique_hash_sum = 0
    archive_occurrences = 0
    scan_coverage = []
    single_inventory = len(inputs) == 1
    for path in inputs:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        input_hashes.append(digest)
        meta = _inventory_meta(path)
        files_scanned = int(meta.get('files_scanned', 0) or 0)
        unique_hashes = int(meta.get('unique_source_hashes', files_scanned) or 0)
        files_scanned_sum += files_scanned
        unique_hash_sum += unique_hashes
        scan_coverage.append(str(meta.get('coverage_status', 'unknown')))
        row_count = 0
        for row in _inventory_rows(path):
            fmt = str(row.get('format_detected') or 'legacy_unspecified')
            classification = str(row.get('classification') or 'candidate_code')
            kind = str(row.get('kind') or 'unknown_candidate')
            pattern = str(row.get('canonical_pattern') or '')
            if not pattern or len(pattern) > 160:
                raise ValueError(f'{path}: empty/oversized normalized pattern')
            occurrences = row.get('occurrences', 0)
            files_seen = row.get('files_seen', 0)
            if (isinstance(occurrences, bool) or not isinstance(occurrences, int) or occurrences < 0 or
                    isinstance(files_seen, bool) or not isinstance(files_seen, int) or files_seen < 0):
                raise ValueError(f'{path}: invalid count for signature')
            key = (fmt, classification, kind, pattern)
            family_id, feature = _signature_family(fmt, kind, pattern)
            if family_id not in families:
                raise ValueError(f'No runtime-family definition for {family_id}')
            entry = aggregate.get(key)
            if entry is None:
                family = families[family_id]
                is_candidate = (classification == 'candidate_code' or family_id == _UNKNOWN_FAMILY)
                entry = {
                    'type': 'signature',
                    'signature_id': hashlib.sha256('\x1f'.join(key).encode('utf-8')).hexdigest(),
                    'format_detected': fmt,
                    'classification': classification,
                    'kind': kind,
                    'canonical_pattern': pattern,
                    'family_id': family_id,
                    'logical_feature': feature,
                    'review_state': 'quarantined_candidate' if is_candidate else 'known_family_observation',
                    'mechanical_action': family['translation_action'],
                    'runtime_status': family['runtime_status'],
                    'runtime_entrypoint': family['runtime_entrypoint'],
                    'signature_runtime_effect': (
                        'generic_fail_closed_only' if family_id == _UNKNOWN_FAMILY else
                        'candidate_not_promoted; existing_family_behavior_only' if is_candidate else
                        'existing_family_behavior'),
                    'candidate_safety_guidance': (
                        _candidate_safety_guidance(fmt, kind) if is_candidate else None),
                    'observed_occurrences_in_scope': 0,
                    'files_seen_in_scope': 0,
                    'count_scope': ('unique_source_hashes_within_single_scan' if single_inventory
                                    else 'sum_of_input_inventory_scopes'),
                    'inventory_files_contributing': 0,
                }
                aggregate[key] = entry
            entry['observed_occurrences_in_scope'] += occurrences
            entry['files_seen_in_scope'] += files_seen
            entry['inventory_files_contributing'] += 1
            archive_occurrences += occurrences
            row_count += 1
        if row_count != int(meta.get('unique_signatures', row_count)):
            raise ValueError(f'{path}: signature count disagrees with metadata')

    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(output.suffix + '.tmp')
    meta = {
        'type': 'meta',
        'schema_version': 1,
        'family_registry_version': version,
        'unique_normalized_signatures': len(aggregate),
        'inventory_files': len(inputs),
        'files_scanned_input_scope_sum': files_scanned_sum,
        'unique_source_hashes_input_scope_sum': unique_hash_sum,
        'occurrences_input_scope_sum': archive_occurrences,
        'source_file_deduplication': (
            'sha256-deduplicated across all archives within one scan invocation'
            if single_inventory and files_scanned_sum == unique_hash_sum
            else 'not proven across multiple inventory inputs; input scopes are summed'),
        'scan_coverage_statuses': sorted(set(scan_coverage)),
        'signature_deduplication': 'exact on format_detected, classification, kind, canonical_pattern',
        'input_inventory_sha256': sorted(input_hashes),
        'runtime_promotion': 'none; candidates remain quarantined and family actions are closed-code mappings',
        'contains_raw_dialogue': False,
        'contains_member_filenames': False,
    }
    try:
        with tmp.open('w', encoding='utf-8', newline='\n') as stream:
            stream.write(json.dumps(meta, ensure_ascii=False, sort_keys=True) + '\n')
            for key in sorted(aggregate):
                stream.write(json.dumps(aggregate[key], ensure_ascii=False, sort_keys=True) + '\n')
            stream.flush()
        tmp.replace(output)
    finally:
        if tmp.exists():
            tmp.unlink()
    return meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventories', nargs='+', type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--families', type=Path, default=FAMILY_FILE)
    args = parser.parse_args()
    try:
        meta = compile_registry(args.inventories, args.out, args.families)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"UNIQUE_SIGNATURES={meta['unique_normalized_signatures']} "
          f"INVENTORY_FILES={meta['inventory_files']} OUT={args.out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
