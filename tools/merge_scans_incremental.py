#!/usr/bin/env python3
"""Incremental scan aggregator (v11+ protocol).

Merges NEW wave batch JSONLs into the EXISTING base ledger + pattern catalog
without rebuilding from scratch (older wave batch files may no longer exist).

Dedup key: sha256 (file) + (kind, pattern) (signature).
- sha already in base ledger          -> skip row+findings (unless batch marked
                                         rescan=True: findings re-merge after an
                                         empty-findings base row is verified)
- signature already in base catalog   -> occurrences/files_seen/examples updated
- new signature                       -> rule resolved via base family map or
                                         KIND_DEFAULTS (fail-closed on unknown)

Outputs (overwrites in place; previous versions live on Drive):
  SCANNED_FILES_LEDGER.jsonl, PATTERN_CATALOG_DEDUPED.jsonl,
  CHECKED_MANIFEST.jsonl, PATTERN_SUMMARY_GROUPED.md,
  WAVE13/14/15_REVIEWER_RECORD.jsonl, RETRO_REVIEWER_RECORD.jsonl
"""
from __future__ import annotations

import collections
import datetime
import hashlib
import json
import os
import re
import sys

LEDGER = 'docs/subtitle_scan/SCANNED_FILES_LEDGER.jsonl'
CATALOG = 'docs/subtitle_scan/PATTERN_CATALOG_DEDUPED.jsonl'
MANIFEST = 'docs/subtitle_scan/CHECKED_MANIFEST.jsonl'
SUMMARY = 'docs/subtitle_scan/PATTERN_SUMMARY_GROUPED.md'

# (batch_path, source_zip, expected_rows, rescan)
BATCHES = [
    # wave13
    ('/tmp/scan_w13_batch1.jsonl', '52_w13_gh_fansubs_part1of3_280subs.zip', 280, False),
    ('/tmp/scan_w13_batch2.jsonl', '52_w13_gh_fansubs_part2of3_319subs.zip', 319, False),
    ('/tmp/scan_w13_batch3.jsonl', '52_w13_gh_fansubs_part3of3_85subs.zip', 85, False),
    ('/tmp/scan_w13_batch4.jsonl', '53_w13_archive_subrip_vtt_133subs.zip', 133, False),
    ('/tmp/scan_w13_batch5.jsonl', '54_w13_subtitlecat_webdl_775subs.zip', 775, False),
    ('/tmp/scan_w13_batch6.jsonl', '54_w13_subtitlecat_bluray_711subs.zip', 711, False),
    ('/tmp/scan_w13_batch7.jsonl', '54_w13_subtitlecat_anime_222subs.zip', 222, False),
    ('/tmp/scan_w13_batch8.jsonl', '55_w13_fresh_movies_en_700subs.zip', 700, False),
    ('/tmp/scan_w13_batch9.jsonl', '55_w13_fresh_gestdown_en_700subs.zip', 700, False),
    ('/tmp/scan_w13_batch10.jsonl', '55_w13_jimaku_fresh_600subs.zip', 600, False),
    # wave14
    ('/tmp/scan_w14_batch1.jsonl', '56_w14_gh_ass_vtt_fx_720subs.zip', 720, False),
    ('/tmp/scan_w14_batch2.jsonl', '57_w14_sc_anime_groups_227subs.zip', 227, False),
    ('/tmp/scan_w14_batch3.jsonl', '57_w14_sc_scene_hi_cc_599subs.zip', 599, False),
    ('/tmp/scan_w14_batch4.jsonl', '57_w14_sc_platforms_b_900subs.zip', 900, False),
    ('/tmp/scan_w14_batch5.jsonl', '57_w14_sc_platforms_a_774subs.zip', 774, False),
    ('/tmp/scan_w14_batch6.jsonl', '58_w14_fresh_gestdown_en_900subs.zip', 900, False),
    ('/tmp/scan_w14_batch7.jsonl', '58_w14_fresh_movies_en_b_673subs.zip', 673, False),
    ('/tmp/scan_w14_batch8.jsonl', '58_w14_fresh_movies_en_a_700subs.zip', 700, False),
    ('/tmp/scan_w14_batch9.jsonl', '59_w14_jimaku_fresh_2_800subs.zip', 800, False),
    ('/tmp/scan_w14_batch10.jsonl', '59_w14_jimaku_fresh_1_800subs.zip', 800, False),
    # wave15
    ('/tmp/scan_w15_batch1.jsonl', '60_w15_gh_broadcast_imsc_12subs.zip', 12, False),
    ('/tmp/scan_w15_batch2.jsonl', '61_w15_sc_2024_2026_hits_647subs.zip', 647, False),
    ('/tmp/scan_w15_batch3.jsonl', '61_w15_sc_web_groups_25_900subs.zip', 900, False),
    ('/tmp/scan_w15_batch4.jsonl', '61_w15_sc_remux_private_709subs.zip', 709, False),
    ('/tmp/scan_w15_batch5.jsonl', '61_w15_sc_docu_standup_uk_434subs.zip', 434, False),
    ('/tmp/scan_w15_batch6.jsonl', '62_w15_gestdown_deep_s5_1000subs.zip', 1000, False),
    ('/tmp/scan_w15_batch7.jsonl', '62_w15_fresh_movies_en_b_647subs.zip', 647, False),
    ('/tmp/scan_w15_batch8.jsonl', '62_w15_fresh_movies_en_a_625subs.zip', 625, False),
    ('/tmp/scan_w15_batch9.jsonl', '63_w15_jimaku_fresh_2_800subs.zip', 800, False),
    ('/tmp/scan_w15_batch10.jsonl', '63_w15_jimaku_fresh_1_800subs.zip', 800, False),
    # retro fixes (targeted extensions only)
    ('/tmp/scan_retro_f19scc.jsonl', '19_w4_github_dev_177subs.zip', 8, True),
    ('/tmp/scan_retro_f22stl.jsonl', '22_wave5_exotic_broadcast_pro_72subs.zip', 4, False),
    ('/tmp/scan_retro_f24ytt.jsonl', '24_wave5_ytt_imsc_vtt_xml_144subs.zip', 30, False),
    ('/tmp/scan_retro_f27scc.jsonl', '27_w6_vtt_engines_104subs.zip', 1, True),
    # wave16
    ('/tmp/scan_w16_batch1.jsonl', '64_w16_ytssubs_en_a_584subs.zip', 584, False),
    ('/tmp/scan_w16_batch2.jsonl', '64_w16_ytssubs_en_b_675subs.zip', 675, False),
    ('/tmp/scan_w16_batch3.jsonl', '65_w16_sc_anime_muxes_342subs.zip', 342, False),
    ('/tmp/scan_w16_batch4.jsonl', '65_w16_sc_boutique_bluray_277subs.zip', 277, False),
    ('/tmp/scan_w16_batch5.jsonl', '65_w16_sc_niche_platforms_478subs.zip', 478, False),
    ('/tmp/scan_w16_batch6.jsonl', '66_w16_fresh_movies_os_tsdb_610subs.zip', 610, False),
    ('/tmp/scan_w16_batch7.jsonl', '66_w16_gestdown_deep_s8_1000subs.zip', 1000, False),
    ('/tmp/scan_w16_batch8.jsonl', '67_w16_jimaku_fresh_1_800subs.zip', 800, False),
    ('/tmp/scan_w16_batch9.jsonl', '67_w16_jimaku_fresh_2_800subs.zip', 800, False),
]

KIND_DEFAULTS = {
    'stl_control_code': (
        'OPAQUE_PRESERVE', False,
        'Keep control byte run exactly (incl. 0x8F fill and C0/C1 codes)',
        'Re-emit identical control bytes at same offsets in the 112-byte text field',
        'Never send to AI. EBU STL teletext/positioning control codes are format machinery; strip for analysis, re-emit byte-identical on rebuild.'),
    'stl_text_timecode': (
        'OPAQUE_PRESERVE', False,
        'Keep HH:MM:SS:FF in/out pair exactly',
        'Never modify',
        'Never send to AI. stl_text cue timing boundary.'),
    'stl_text_config': (
        'OPAQUE_PRESERVE', False,
        'Keep $Var = value header line exactly',
        'Never modify',
        'Never send to AI. File header configuration, not dialogue.'),
    'stl_text_row_break': (
        'SEMANTIC_SEPARATOR', False,
        'Keep | row separator',
        'Reinsert at same position; translate rows independently and rejoin with |',
        'Do not send separator to AI. Split rows around it; translate each row span; rejoin with same |.'),
    'scc_timecode': (
        'OPAQUE_PRESERVE', False,
        'Keep timecode token exactly',
        'Never modify',
        'Never send to AI. SCC cue boundary.'),
    'scc_control_pair': (
        'OPAQUE_PRESERVE', False,
        'Keep 4-hex CEA-608 control pair exactly',
        'Re-emit same pair at same position',
        'Never send to AI. Preamble/mid-row/command pairs are machine codes (colors, cursors, modes).'),
    'scc_char_pair': (
        'SPECIAL_PIPELINE_OR_SKIP', False,
        'Keep hex pair structure; decode only inside dedicated SCC pipeline',
        'Re-encode translated text back to 4-hex pairs with original control pairs untouched',
        'Never send raw hex to AI. Decode pairs to text, translate decoded text in the SCC pipeline, re-encode; control pairs pass through unchanged.'),
}

# batches were scanned before the scanner aligned lrc/elrc values with the
# base catalog's template conventions; normalize keys at merge time.
KEY_NORMALIZE = {
    ('lrc_timestamp', 'timestamp'): ('lrc_timestamp', '[mm:ss.xx]'),
    ('elrc_word_timestamp', 'word_timestamp'): ('elrc_word_timestamp', '<mm:ss.xx>'),
}

_ANGLE_HMS_RE = re.compile(r'^<\d{1,2}:\d{2}:\d{2}(?:[.:]\d{1,3})?>$')
_ANGLE_MS_RE = re.compile(r'^<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>$')
_HEX_RE = re.compile(r'#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})')
_QUOTED_D_RE = re.compile(r'"[^"]*"')
_QUOTED_S_RE = re.compile(r"'[^']*'")
_DIGITS_RE = re.compile(r'\d+')
_ANGLE_NAME_RE = re.compile(r'^(</?)([A-Za-z_][A-Za-z0-9_:-]*)')


def norm_angle(p: str) -> str:
    """Template-normalize an angle_tag pattern.

    Keeps the tag name (rule family key) and structure; collapses volatile
    attribute values (colors, style ids, numbers) and timestamp-like tags so
    the catalog groups by construct instead of per-occurrence strings.
    """
    if _ANGLE_HMS_RE.match(p):
        return '<hh:mm:ss.mmm>'
    if _ANGLE_MS_RE.match(p):
        return '<mm:ss.xx>'
    m = _ANGLE_NAME_RE.match(p)
    if m:
        rest = p[m.end():]
        rest = _HEX_RE.sub('#RRGGBB', rest)
        rest = _QUOTED_D_RE.sub('"_"', rest)
        rest = _QUOTED_S_RE.sub("'_'", rest)
        rest = _DIGITS_RE.sub('N', rest)
        return m.group(1) + m.group(2) + rest
    q = _HEX_RE.sub('#RRGGBB', p)
    q = _DIGITS_RE.sub('N', q)
    return q

ASS_GROUP_REFS = [
    (set('k K kf ko kt'.split()), ['\\k', '\\kf', '\\K', '\\ko']),
    (set(['N', 'n', 'h']), ['\\N', '\\n', '\\h']),
    (set('c 1c 2c 3c 4c alpha 1a 2a 3a 4a'.split()), ['\\1c', '\\alpha', '\\c', '\\4a']),
    (set('pos move org'.split()), ['\\pos', '\\move', '\\org']),
    (set('clip iclip'.split()), ['\\clip', '\\iclip']),
    (set(['t']), ['\\t']),
    (set('fn fs fscx fscy fe fsp'.split()), ['\\fn', '\\fs', '\\fscx']),
    (set('an a'.split()), ['\\an', '\\a']),
    (set('b i u s bord xbord ybord shad xshad yshad be blur q pbo frx fry frz fr fax fay fad fade r p'.split()),
     ['\\b', '\\i', '\\blur', '\\fad', '\\be', '\\q', '\\r', '\\frz']),
]


def rule_tuple(row):
    return (row['action'], row['send_to_ai'], row['preserve'], row['restore'],
            row['translation_handling'])


def load_jsonl(path):
    rows = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def main():
    t0 = datetime.datetime.now(datetime.timezone.utc)
    print('== load base ledger/catalog/manifest ==')
    base_ledger = load_jsonl(LEDGER)
    by_sha = {r['sha256']: r for r in base_ledger}
    assert len(by_sha) == len(base_ledger), 'base ledger sha dupes!'

    raw_rows = []
    base_meta = None
    with open(CATALOG, encoding='utf-8') as f:
        for line in f:
            r = json.loads(line)
            if r.get('type') == 'meta':
                base_meta = r
            else:
                raw_rows.append(r)

    # collapse base angle_tag rows to templates (one-time normalization so the
    # catalog groups by construct instead of per-occurrence tag strings)
    cat_rows = []
    angle_agg = {}
    for r in raw_rows:
        if r['kind'] != 'angle_tag':
            cat_rows.append(r)
            continue
        t = norm_angle(r['pattern'])
        a = angle_agg.get(t)
        if a is None:
            a = {'kind': 'angle_tag', 'pattern': t, '_tups': [], '_ex': [],
                 'occurrences': 0, 'files_seen': 0}
            angle_agg[t] = a
            cat_rows.append(a)
        a['occurrences'] += r['occurrences']
        a['files_seen'] += r['files_seen']
        a['_tups'].append(rule_tuple(r))
        a['_ex'].extend(r.get('example_locations') or [])
    for a in angle_agg.values():
        a.update(dict(zip(('action', 'send_to_ai', 'preserve', 'restore',
                           'translation_handling'),
                          collections.Counter(a.pop('_tups')).most_common(1)[0][0])))
        a['example_locations'] = a.pop('_ex')[:5]
    print(f'  angle_tag base collapse: {sum(1 for r in raw_rows if r["kind"] == "angle_tag")}'
          f' -> {len(angle_agg)} templates')

    cat = {(r['kind'], r['pattern']): r for r in cat_rows}
    assert len(cat) == len(cat_rows), 'base catalog key dupes!'
    base_kind_counts = collections.Counter(r['kind'] for r in cat_rows)

    man_rows = load_jsonl(MANIFEST)
    man_meta = man_rows[0]
    man_nonchecked = [r for r in man_rows[1:] if r.get('status') != 'CHECKED_LINE_BY_LINE']

    # ---- rule resolution maps from base ----
    ass_by_pattern = {}
    angle_family = {}
    unknown_fallback = None
    angle_opaque = None
    angle_sep = None
    for r in cat_rows:
        if r['kind'] == 'ass_tag':
            ass_by_pattern.setdefault(r['pattern'], rule_tuple(r))
        elif r['kind'] == 'angle_tag':
            m = re.match(r'</?([A-Za-z0-9]+)', r['pattern'])
            name = (m.group(1).lower() if m else r['pattern'])
            angle_family.setdefault(name, rule_tuple(r))
            if r['action'] == 'OPAQUE_PRESERVE' and angle_opaque is None:
                angle_opaque = rule_tuple(r)
            if r['action'] == 'SEMANTIC_SEPARATOR' and angle_sep is None:
                angle_sep = rule_tuple(r)
        elif r['kind'] == 'unknown_or_rare_ass_token' and unknown_fallback is None:
            unknown_fallback = rule_tuple(r)
    assert unknown_fallback and angle_opaque, 'base rule maps incomplete'

    def resolve(kind, pattern):
        if kind in KIND_DEFAULTS:
            return KIND_DEFAULTS[kind]
        if kind == 'ass_tag':
            if pattern in ass_by_pattern:
                return ass_by_pattern[pattern]
            name = pattern[1:] if pattern.startswith('\\') else pattern
            for group, refs in ASS_GROUP_REFS:
                if name in group:
                    for ref in refs:
                        if ref in ass_by_pattern:
                            return ass_by_pattern[ref]
            return unknown_fallback  # fail-closed
        if kind == 'angle_tag':
            m = re.match(r'</?([A-Za-z0-9]+)', pattern)
            name = m.group(1).lower() if m else ''
            if name in angle_family:
                return angle_family[name]
            if name in ('br', 'hr') and angle_sep:
                return angle_sep
            return angle_opaque
        if kind == 'unknown_or_rare_ass_token':
            return unknown_fallback
        raise SystemExit(f'UNHANDLED kind for new pattern: {kind!r} {pattern!r}')

    def make_row(kind, pattern):
        a, s, p, rs, th = resolve(kind, pattern)
        return {'kind': kind, 'pattern': pattern, 'action': a, 'send_to_ai': s,
                'preserve': p, 'restore': rs, 'translation_handling': th,
                'occurrences': 0, 'files_seen': 0, 'example_locations': []}

    # kinds not in base and not in KIND_DEFAULTS raise SystemExit in resolve()
    print('== merge batches ==')
    new_rows = {}
    ledger_new = []
    dup_skipped = 0
    rescan_applied = 0
    rescan_updated = 0
    wave_stats = collections.defaultdict(lambda: {
        'batches': 0, 'rows': 0, 'uniq': 0, 'missing': 0, 'dup_in_batch': 0,
        'expected': 0, 'pass': 0, 'details': []})

    def wave_of(path):
        if 'w13' in path:
            return 'WAVE13'
        if 'w14' in path:
            return 'WAVE14'
        if 'w15' in path:
            return 'WAVE15'
        if 'w16' in path:
            return 'WAVE16'
        return 'RETRO'

    for path, zipname, expected, rescan in BATCHES:
        wave = wave_of(path)
        ws = wave_stats[wave]
        shas = []
        rows_n = 0
        with open(path, encoding='utf-8') as f:
            for line in f:
                row = json.loads(line)
                rows_n += 1
                sha = row['sha256']
                shas.append(sha)
                if sha in by_sha:
                    if not rescan:
                        dup_skipped += 1
                        continue
                    lrow = by_sha[sha]
                    if lrow['kind_counts'] == row['kind_counts']:
                        rescan_applied += 1  # already merged in a previous run
                        continue
                    if lrow['kind_counts']:
                        raise SystemExit(
                            f'rescan row {sha} has base findings {lrow["kind_counts"]}; '
                            'refusing to double count')
                    lrow['kind_counts'] = row['kind_counts']
                    lrow['lines_with_findings'] = row['lines_with_findings']
                    rescan_updated += 1
                else:
                    lrow = {k: row[k] for k in (
                        'file', 'sha256', 'bytes', 'lines', 'encoding_detected',
                        'bom', 'crlf', 'lf', 'format_detected',
                        'lines_with_findings', 'kind_counts')}
                    lrow['source_zip'] = zipname
                    lrow['source_tag'] = None
                    by_sha[sha] = lrow
                    ledger_new.append(lrow)
                # findings merge
                first_occ = {}
                file_keys = collections.Counter()
                for lf in row.get('line_findings') or []:
                    for fd in lf['findings']:
                        if fd['kind'] == 'angle_tag':
                            key = ('angle_tag', norm_angle(fd['value']))
                        else:
                            key = KEY_NORMALIZE.get((fd['kind'], fd['value']),
                                                    (fd['kind'], fd['value']))
                        file_keys[key] += 1
                        if key not in first_occ:
                            first_occ[key] = (row['file'], lf['line_no'], fd.get('col', 1))
                for key, cnt in file_keys.items():
                    r = cat.get(key)
                    if r is None:
                        r = new_rows.get(key)
                        if r is None:
                            r = make_row(*key)
                            new_rows[key] = r
                    r['occurrences'] += cnt
                    r['files_seen'] += 1
                    if len(r['example_locations']) < 5 and key in first_occ:
                        fl, ln, cl = first_occ[key]
                        r['example_locations'].append({'file': fl, 'line': ln, 'col': cl})
        uniq = len(set(shas))
        missing = sum(1 for s in set(shas) if s not in by_sha)
        ws['batches'] += 1
        ws['rows'] += rows_n
        ws['uniq'] += uniq
        ws['missing'] += missing
        ws['dup_in_batch'] += rows_n - uniq
        ws['expected'] += expected
        ok = (rows_n == expected and missing == 0 and rows_n == uniq)
        ws['pass'] += 1 if ok else 0
        merkle = hashlib.sha256('\n'.join(sorted(set(shas))).encode()).hexdigest()
        ws['details'].append({
            'batch': os.path.basename(path), 'source_zip': zipname,
            'expected': expected, 'rows': rows_n, 'unique_shas': uniq,
            'missing_in_ledger': missing, 'dup_rows_in_batch': rows_n - uniq,
            'merkle_sha256_sorted_shas': merkle, 'pass': ok})
        print(f'  {wave} {os.path.basename(path)}: rows={rows_n} expected={expected} '
              f'uniq={uniq} missing={missing} {"PASS" if ok else "FAIL"}')

    # ---- final assembly ----
    final_ledger = base_ledger + ledger_new
    final_cat_rows = cat_rows + [new_rows[k] for k in new_rows]
    # aggregated angle templates may sum files_seen across pre-collapse
    # signatures; cap at the universe size (upper bound)
    for r in final_cat_rows:
        if r['kind'] == 'angle_tag' and r['files_seen'] > len(final_ledger):
            r['files_seen'] = len(final_ledger)

    formats = collections.Counter(r['format_detected'] for r in final_ledger)
    exts = collections.Counter(
        os.path.splitext(r['file'])[1].lower() or '(none)' for r in final_ledger)
    gkc = collections.Counter()
    for r in final_ledger:
        gkc.update(r.get('kind_counts') or {})
    total_occ = sum(r['occurrences'] for r in final_cat_rows)

    new_meta = {
        'type': 'meta',
        'total_files_scanned': len(final_ledger),
        'total_unique_patterns': len(final_cat_rows),
        'total_pattern_occurrences': total_occ,
        'formats': dict(sorted(formats.items(), key=lambda kv: (-kv[1], kv[0]))),
        'extensions': dict(sorted(exts.items(), key=lambda kv: (-kv[1], kv[0]))),
        'global_kind_counts': dict(sorted(gkc.items(), key=lambda kv: (-kv[1], kv[0]))),
    }

    print('== write outputs ==')
    with open(LEDGER, 'w', encoding='utf-8') as f:
        for r in final_ledger:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    with open(CATALOG, 'w', encoding='utf-8') as f:
        f.write(json.dumps(new_meta, ensure_ascii=False) + '\n')
        for r in final_cat_rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    # manifest
    zip_rows = sum(1 for r in final_ledger if (r.get('source_zip') or '').endswith('.zip'))
    local_rows = sum(1 for r in final_ledger if 'local repo' in (r.get('source_zip') or ''))
    e21_rows = len(final_ledger) - zip_rows - local_rows
    new_man_meta = dict(man_meta)
    new_man_meta['generated_at_utc'] = t0.isoformat()
    new_man_meta['checked_line_by_line_count'] = len(final_ledger)
    new_man_meta['not_subtitle_or_blocked_count'] = len(man_nonchecked)
    new_man_meta['source_coverage'] = (
        f'{len(final_ledger)}/{len(final_ledger)} rows have source_zip '
        f'({zip_rows} Drive zips incl. synthetic, {e21_rows} E21 Drive files, '
        f'{local_rows} local repo fixtures)')
    new_man_meta['reviewer_records'] = (
        'WAVE13_REVIEWER_RECORD.jsonl, WAVE14_REVIEWER_RECORD.jsonl, '
        'WAVE15_REVIEWER_RECORD.jsonl, WAVE16_REVIEWER_RECORD.jsonl, '
        'RETRO_REVIEWER_RECORD.jsonl')
    new_man_meta.pop('wave13_14_15_retro_reviewer_records', None)
    new_man_meta.pop('v11_delta', None)
    new_man_meta['last_merge_delta'] = (
        f'+{len(ledger_new)} new unique files, +{len(new_rows)} new signatures, '
        f'{dup_skipped} rows already in ledger skipped, '
        f'{rescan_applied} rescan rows already applied, {rescan_updated} rescan rows updated')
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        f.write(json.dumps(new_man_meta, ensure_ascii=False) + '\n')
        for r in final_ledger:
            f.write(json.dumps({
                'status': 'CHECKED_LINE_BY_LINE', 'sha256': r['sha256'],
                'file': r['file'], 'source_zip': r.get('source_zip'),
                'lines': r['lines'], 'bytes': r['bytes'],
                'format_detected': r['format_detected'],
                'encoding_detected': r['encoding_detected'],
                'lines_with_findings': r['lines_with_findings']}, ensure_ascii=False) + '\n')
        for r in man_nonchecked:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')

    # reviewer records
    for wave, ws in wave_stats.items():
        out = f'docs/subtitle_scan/{wave}_REVIEWER_RECORD.jsonl'
        with open(out, 'w', encoding='utf-8') as f:
            f.write(json.dumps({
                'type': 'meta', 'wave': wave,
                'batches': ws['batches'], 'expected_total': ws['expected'],
                'rows_total': ws['rows'], 'unique_total': ws['uniq'],
                'missing_total': ws['missing'], 'dup_rows_total': ws['dup_in_batch'],
                'pass': f"{ws['pass']}/{ws['batches']}",
                'generated_at_utc': t0.isoformat()}, ensure_ascii=False) + '\n')
            for d in ws['details']:
                f.write(json.dumps(d, ensure_ascii=False) + '\n')
        print(f'  {wave}: {ws["pass"]}/{ws["batches"]} PASS, rows {ws["rows"]}/{ws["expected"]}')

    # summary (grouped, same structure as v10)
    kind_order = sorted(
        {r['kind'] for r in final_cat_rows},
        key=lambda k: -sum(r['occurrences'] for r in final_cat_rows if r['kind'] == k))
    lines = []
    lines.append('# Subtitle Scan Summary (line-by-line, deduped)')
    lines.append('')
    lines.append(f'- Files scanned (unique by SHA256): **{len(final_ledger)}**')
    lines.append(f'- Unique pattern signatures: **{len(final_cat_rows)}**')
    lines.append(f'- Total pattern occurrences: **{total_occ}**')
    lines.append(f'- last merge delta: +{len(ledger_new)} new unique files '
                 f'(raw batch rows {sum(b[2] for b in BATCHES)} across {len(BATCHES)} batches, '
                 f'{dup_skipped} cross-wave dupes skipped), '
                 f'+{len(new_rows)} new signatures, {rescan_updated} rescan rows')
    lines.append('')
    lines.append('> Full per-pattern detail (every unique signature) is in `PATTERN_CATALOG_DEDUPED.jsonl`.')
    lines.append('> Per-file ledger (name/hash/lines/format/counts) is in `SCANNED_FILES_LEDGER.jsonl`.')
    lines.append('> Dedup key is SHA256. Re-scan can skip any file whose SHA256 is already in the ledger.')
    lines.append('> angle_tag patterns are template-normalized (tag name kept; colors/numbers/attrs collapsed; '
                 'stamps -> `<hh:mm:ss.mmm>`/`<mm:ss.xx>`); aggregated files_seen is an upper-bound sum for '
                 'pre-v11 rows, exact for v11+ rows (capped at file universe).')
    lines.append('')
    lines.append('## Formats')
    for k, v in new_meta['formats'].items():
        lines.append(f'- {k}: {v}')
    lines.append('')
    lines.append('## Extensions')
    for k, v in new_meta['extensions'].items():
        lines.append(f'- {k}: {v}')
    lines.append('')
    lines.append('## Global kind counts')
    for k, v in new_meta['global_kind_counts'].items():
        lines.append(f'- {k}: {v}')
    lines.append('')
    lines.append('## Grouped patterns and handling rules')
    lines.append('')
    lines.append('For every pattern: **send_to_ai = false** unless explicitly marked otherwise. Default is preserve/fail-closed.')
    for kind in kind_order:
        rows_k = sorted((r for r in final_cat_rows if r['kind'] == kind),
                        key=lambda r: -r['occurrences'])
        occ_k = sum(r['occurrences'] for r in rows_k)
        # majority rule tuple for default bullets
        tup = collections.Counter(rule_tuple(r) for r in rows_k).most_common(1)[0][0]
        a, s, p, rs, th = tup
        lines.append('')
        lines.append(f'### {kind} ({len(rows_k)} unique signatures, {occ_k} occurrences)')
        lines.append('')
        lines.append(f'- **Default action:** {a}')
        lines.append(f'- **Send to AI:** {s}')
        lines.append(f'- **Preserve:** {p}')
        lines.append(f'- **Restore:** {rs}')
        lines.append(f'- **Translation handling:** {th}')
        lines.append('')
        lines.append('| pattern | occurrences | files_seen | example (file:line:col) |')
        lines.append('|---|---:|---:|---|')
        for r in rows_k[:100]:
            ex = ''
            if r['example_locations']:
                e = r['example_locations'][0]
                ex = f"{os.path.basename(e['file'])}:{e['line']}:{e['col']}"
            pat = r['pattern'].replace('|', '\\|').replace('`', "'")
            lines.append(f"| `{pat}` | {r['occurrences']} | {r['files_seen']} | `{ex}` |")
        if len(rows_k) > 100:
            lines.append(f'| ... | ({len(rows_k) - 100} more signatures in catalog) | | |')
    with open(SUMMARY, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')

    # ---- verification ----
    print('== verify ==')
    led_shas = [r['sha256'] for r in final_ledger]
    assert len(led_shas) == len(set(led_shas)), 'LEDGER SHA DUPES'
    assert len(final_cat_rows) == len({(r['kind'], r['pattern']) for r in final_cat_rows}), 'CATALOG KEY DUPES'
    missing_src = sum(1 for r in final_ledger if not r.get('source_zip'))
    assert missing_src == 0, f'{missing_src} rows missing source_zip'
    angle_sigs = sum(1 for r in final_cat_rows if r['kind'] == 'angle_tag')
    assert angle_sigs < 25000, f'angle_tag not collapsed: {angle_sigs}'
    cat_size = os.path.getsize(CATALOG)
    assert cat_size < 100 * 1024 * 1024, f'catalog too big for Drive: {cat_size}'
    man_checked = len(final_ledger)
    stats = {
        'ledger_rows': len(final_ledger),
        'catalog_signatures': len(final_cat_rows),
        'total_occurrences': total_occ,
        'new_files_added': len(ledger_new),
        'new_signatures': len(new_rows),
        'dup_skipped': dup_skipped,
        'rescan_updated': rescan_updated,
        'missing_source_zip': missing_src,
        'manifest_checked': man_checked,
        'manifest_nonchecked': len(man_nonchecked),
        'angle_tag_signatures': angle_sigs,
        'catalog_bytes': cat_size,
        'elapsed_sec': round((datetime.datetime.now(datetime.timezone.utc) - t0).total_seconds(), 1),
    }
    print(json.dumps(stats, indent=2))
    assert stats['manifest_checked'] + stats['manifest_nonchecked'] == len(load_jsonl(MANIFEST)) - 1


if __name__ == '__main__':
    sys.exit(main())
