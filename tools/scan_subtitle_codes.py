#!/usr/bin/env python3
"""Scan subtitle files line-by-line and report control/tag/code patterns.

Usage:
  python tools/scan_subtitle_codes.py <file-or-dir> [--out report.jsonl]

This does NOT modify subtitle files. It emits one JSON object per file plus
optional per-line findings. Raw subtitle text is NOT included in the report by
default (only hashes, line numbers, spans, and code tokens).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path

SUB_EXTS = {'.srt', '.ass', '.ssa', '.vtt', '.webvtt', '.sub', '.smi', '.sami',
            '.ttml', '.dfxp', '.xml', '.sbv', '.lrc', '.scc', '.mpl', '.tmp', '.txt',
            '.elrc', '.ytt', '.stl', '.cap', '.itt', '.ebu', '.pac'}

ASS_TAG_RE = re.compile(r'\\([A-Za-z]+|\d+)(?=[^A-Za-z]|$)')
LRC_TIME_RE = re.compile(r'\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]')
ELRC_WORD_RE = re.compile(r'<\d{1,2}:\d{2}(?:[.:]\d{1,3})?>')
ASS_BLOCK_RE = re.compile(r'\{[^}]*\}|\{[^}]*$')
HTML_TAG_RE = re.compile(r'<[^>\n]+>')
SRT_TIME_RE = re.compile(r'\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}')
VTT_TIME_RE = re.compile(r'(?:\d{2}:)?\d{2}:\d{2}\.\d{3}\s*-->\s*(?:\d{2}:)?\d{2}:\d{2}\.\d{3}')
MICRODVD_RE = re.compile(r'^\{(\d+)\}\{(\d+)\}')
SUBVIEWER_TIME_RE = re.compile(r'^\d{2}:\d{2}:\d{2}\.\d{2},\d{2}:\d{2}:\d{2}\.\d{2}$')
SAMI_SYNC_RE = re.compile(r'<SYNC\b', re.IGNORECASE)
MUSIC_RE = re.compile(r'[♪♬♫♩]')
STL_TEXT_TIME_RE = re.compile(r'\b\d{2}:\d{2}:\d{2}:\d{2}\b')
STL_TEXT_CONFIG_RE = re.compile(r'^\$[A-Za-z]+\s*=')
SCC_TIME_RE = re.compile(r'\b\d{2}:\d{2}:\d{2}[:;.]\d{2}\b')
SCC_HEX_RE = re.compile(r'\b[0-9a-fA-F]{4}\b')


def detect_format(path: Path, text: str) -> str:
    head = text[:4000].lstrip('\ufeff')
    name = path.suffix.lower()
    if name == '.elrc': return 'elrc'
    if name == '.ytt' or re.search(r'(?is)<timedtext\b', head): return 'ytt'
    if name == '.stl' and STL_TEXT_TIME_RE.search(head): return 'stl_text'
    if head.startswith('WEBVTT'): return 'webvtt'
    if re.search(r'(?m)^\[Events\]|^Dialogue:|^Comment:|^\[Script Info\]', head): return 'ass_ssa'
    if re.search(r'(?is)<sami\b|<sync\b', head): return 'sami'
    if re.search(r'(?is)<tt\b|<dfxp\b|</tt>|ttml', head): return 'ttml_dfxp'
    if re.search(r'(?m)^\[INFORMATION\]|^\[SUBTITLE\]', head): return 'subviewer'
    if MICRODVD_RE.search(head): return 'microdvd'
    if SRT_TIME_RE.search(head): return 'srt'
    if VTT_TIME_RE.search(head): return 'webvtt_like'
    if re.search(r'(?m)^\[\d{2}:\d{2}', head): return 'lrc'
    if name == '.scc': return 'scc'
    if name == '.sbv': return 'sbv'
    return f'unknown({name})'


def analyze_line(line: str, fmt: str) -> dict:
    findings = []
    for m in ASS_TAG_RE.finditer(line):
        findings.append({'kind': 'ass_tag', 'value': '\\' + m.group(1), 'col': m.start() + 1})
    for m in HTML_TAG_RE.finditer(line):
        tag = m.group(0)
        findings.append({'kind': 'angle_tag', 'value': tag[:80], 'col': m.start() + 1})
    if SRT_TIME_RE.search(line): findings.append({'kind': 'srt_time', 'value': 'timestamp', 'col': 1})
    if VTT_TIME_RE.search(line): findings.append({'kind': 'vtt_time', 'value': 'timestamp', 'col': 1})
    if MICRODVD_RE.search(line): findings.append({'kind': 'microdvd_frame', 'value': 'frame_range', 'col': 1})
    if SUBVIEWER_TIME_RE.search(line): findings.append({'kind': 'subviewer_time', 'value': 'timestamp', 'col': 1})
    if SAMI_SYNC_RE.search(line): findings.append({'kind': 'sami_sync', 'value': '<SYNC>', 'col': 1})
    if LRC_TIME_RE.search(line): findings.append({'kind': 'lrc_timestamp', 'value': '[mm:ss.xx]', 'col': 1})
    if ELRC_WORD_RE.search(line): findings.append({'kind': 'elrc_word_timestamp', 'value': '<mm:ss.xx>', 'col': 1})
    if fmt == 'stl_text':
        if STL_TEXT_TIME_RE.search(line): findings.append({'kind': 'stl_text_timecode', 'value': 'timecode', 'col': 1})
        if STL_TEXT_CONFIG_RE.search(line): findings.append({'kind': 'stl_text_config', 'value': '$Var=', 'col': 1})
        if '|' in line: findings.append({'kind': 'stl_text_row_break', 'value': '|', 'col': line.index('|') + 1})
    if fmt == 'scc':
        if SCC_TIME_RE.search(line): findings.append({'kind': 'scc_timecode', 'value': 'timecode', 'col': 1})
        for m in SCC_HEX_RE.finditer(line):
            tok = m.group(0)
            kind = 'scc_control_pair' if tok[0] in '89abcdefABCDEF' else 'scc_char_pair'
            findings.append({'kind': kind, 'value': tok.lower(), 'col': m.start() + 1})
    if MUSIC_RE.search(line): findings.append({'kind': 'music_symbol', 'value': 'music', 'col': 1})
    if line.strip().startswith('Comment:'): findings.append({'kind': 'ass_comment_line', 'value': 'Comment:', 'col': 1})
    if line.strip().startswith('Dialogue:'): findings.append({'kind': 'ass_dialogue_line', 'value': 'Dialogue:', 'col': 1})
    if re.search(r'\\p[1-9]', line): findings.append({'kind': 'drawing_mode', 'value': '\\pN', 'col': 1})
    if re.search(r'\\[kK][fo]?\d', line): findings.append({'kind': 'karaoke_timing', 'value': '\\k/K', 'col': 1})
    if re.search(r'\\(pos|move|org)\(', line): findings.append({'kind': 'positioning', 'value': 'pos/move/org', 'col': 1})
    if re.search(r'\\(clip|iclip)\(', line): findings.append({'kind': 'clip_mask', 'value': 'clip/iclip', 'col': 1})
    if re.search(r'\\t\(', line): findings.append({'kind': 'animation_transform', 'value': '\\t', 'col': 1})
    # unknown backslash token inside ASS block: looks like \word but not a common tag
    for m in re.finditer(r'\\([A-Za-z][A-Za-z0-9]*)', line):
        name = m.group(1)
        known = {'N','n','h','p','pos','move','org','an','a','fs','fscx','fscy','fsp','fn','fe',
                 'b','i','u','s','bord','xbord','ybord','shad','xshad','yshad','be','blur',
                 'c','1c','2c','3c','4c','alpha','1a','2a','3a','4a','fad','fade','t','r',
                 'clip','iclip','k','K','kf','ko','kt','q','pbo','frx','fry','frz','fr','fax','fay'}
        if name not in known and '{' in line and '}' in line:
            findings.append({'kind': 'unknown_or_rare_ass_token', 'value': '\\' + name, 'col': m.start() + 1})
    return {'line_no': None, 'n_findings': len(findings), 'findings': findings}


def parse_ebu_stl(raw: bytes):
    """Parse EBU Tech 3264 STL binary: 1024-byte GSI + 128-byte TTI blocks.

    TTI block: bytes[0:16] control (SN/EBN/TCI/TCO/VP/JC/CF/TF...),
    bytes[16:128] = 112-byte text field (0x8F fill, 0x0D/0x0A row breaks,
    other C0/C1 bytes = teletext/positioning control codes).

    Returns (lines, findings_by_line, meta) or None when not parseable.
    findings_by_line: {1-based line_no: [{'kind','value','col','run'}, ...]}
    Raw subtitle text bytes are converted but NOT stored beyond `lines`.
    """
    if len(raw) < 1024 + 16:
        return None
    gsi = raw[:1024]
    body = raw[1024:]
    stride = 128
    nblocks = len(body) // stride
    if nblocks == 0:
        return None
    # sanity: TTI block 0 should carry a plausible SN (bytes[0:2])
    b0 = body[:4]
    plausible = (b0[0] in (0x00, 0x01) or b0[1] == 0x01) or gsi[9:14] in (b'STL25', b'STL30', b'STL24', b'STL25.')
    if not plausible and b0[3] != 0xFF:
        return None
    lines = []
    findings_by_line = {}
    cur = []
    run_byte = None
    run_start = 0
    run_count = 0

    def end_run():
        nonlocal run_byte, run_count
        if run_byte is not None and run_count:
            lineno = len(lines) + 1
            findings_by_line.setdefault(lineno, []).append(
                {'kind': 'stl_control_code', 'value': f'0x{run_byte:02X}', 'col': run_start, 'run': run_count})
        run_byte = None
        run_count = 0

    for bi in range(nblocks):
        text_field = body[bi * stride + 16: bi * stride + 128]
        for idx, b in enumerate(text_field):
            if b in (0x0D, 0x0A):
                end_run()
                lines.append(''.join(cur))
                cur = []
            elif b < 0x20 or 0x80 <= b <= 0x9F:
                # control code (incl. 0x8F fill): catalog as run, drop from text
                if b == run_byte:
                    run_count += 1
                else:
                    end_run()
                    run_byte = b
                    run_start = len(cur) + 1
                    run_count = 1
            else:
                end_run()
                cur.append(chr(b))
        end_run()
        lines.append(''.join(cur))
        cur = []
    meta = {
        'gsi_dfc': gsi[3:11].decode('ascii', 'replace'),
        'gsi_cct': gsi[12:14].decode('ascii', 'replace'),
        'gsi_lc': gsi[14:16].decode('ascii', 'replace'),
        'tti_blocks': nblocks,
        'stride': stride,
        'trailing_bytes': len(body) - nblocks * stride,
    }
    return lines, findings_by_line, meta


def scan_file(path: Path) -> dict:
    raw = path.read_bytes()
    stl_result = None
    if path.suffix.lower() in ('.stl', '.ebu') and len(raw) >= 1040:
        stl_result = parse_ebu_stl(raw)
    if stl_result is not None:
        lines, stl_findings, stl_meta = stl_result
        encoding = 'binary-ebu-stl'
        fmt = 'ebu_stl'
        text = None
    else:
        stl_findings = {}
        stl_meta = None
        # encoding probe (simple)
        encoding = 'utf-8'
        text = None
        for enc in ('utf-8-sig', 'utf-8', 'utf-16', 'cp1254', 'cp1252', 'latin-1'):
            try:
                text = raw.decode(enc)
                encoding = enc
                break
            except Exception:
                continue
        if text is None:
            text = raw.decode('latin-1', errors='replace')
            encoding = 'latin-1-replace'
        lines = text.splitlines()
        fmt = detect_format(path, text)
    bom = raw.startswith(b'\xef\xbb\xbf') or raw.startswith(b'\xff\xfe') or raw.startswith(b'\xfe\xff')
    crlf = raw.count(b'\r\n')
    lf = raw.count(b'\n') - crlf
    line_reports = []
    tag_counts = {}
    kind_counts = {}
    for i, line in enumerate(lines, 1):
        rep = analyze_line(line, fmt)
        rep['line_no'] = i
        extra = stl_findings.get(i) if stl_findings else None
        if extra:
            rep['findings'].extend(extra)
            rep['n_findings'] = len(rep['findings'])
        if rep['n_findings']:
            line_reports.append(rep)
            for f in rep['findings']:
                tag_counts[f['value']] = tag_counts.get(f['value'], 0) + 1
                kind_counts[f['kind']] = kind_counts.get(f['kind'], 0) + 1
    return {
        'file': str(path),
        'sha256': hashlib.sha256(raw).hexdigest(),
        'bytes': len(raw),
        'lines': len(lines),
        'encoding_detected': encoding,
        'bom': bom,
        'crlf': crlf,
        'lf': lf,
        'format_detected': fmt,
        'lines_with_findings': len(line_reports),
        'kind_counts': dict(sorted(kind_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        'top_tokens': dict(sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:50]),
        'line_findings': line_reports,
        **({'stl_meta': stl_meta} if stl_meta else {}),
    }


def iter_files(root: Path):
    if root.is_file():
        yield root
        return
    for p in sorted(root.rglob('*')):
        if p.is_file() and p.suffix.lower() in SUB_EXTS:
            yield p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path')
    ap.add_argument('--out', help='write JSONL report here')
    args = ap.parse_args()
    root = Path(args.path)
    out = open(args.out, 'w', encoding='utf-8') if args.out else None
    total = 0
    for p in iter_files(root):
        rep = scan_file(p)
        total += 1
        line = json.dumps(rep, ensure_ascii=False)
        if out:
            out.write(line + '\n')
        else:
            # compact summary to stdout
            print(json.dumps({k: rep[k] for k in ('file','format_detected','lines','lines_with_findings','kind_counts')}, ensure_ascii=False))
    if out:
        out.close()
    print(f'SCANNED={total}')


if __name__ == '__main__':
    main()
