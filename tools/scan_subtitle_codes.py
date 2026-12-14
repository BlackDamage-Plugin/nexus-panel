#!/usr/bin/env python3
"""Format-aware subtitle code/text partitioner and deduplicated inventory builder.

The scanner emits a complete offset partition for each file:
  * identified_code: syntax recognized in an explicit format context
  * candidate_code: code-shaped but unresolved; never silently called dialogue
  * translatable_text: visible payload inside a successfully detected structure
  * visible_text_special: visible text tied to karaoke/timing/drawing policy
  * unclassified_text: no safe parser decision; never auto-translated by this tool
  * document_separator: physical line/cue boundary

It does not change translation rules. Unknown syntax is recorded as a candidate;
only reviewed parser families in the application determine runtime behavior.
The manifest mode scans only checked SHA-256 members, de-duplicates source files,
and reports missing hashes instead of implying coverage.

Example:
  python tools/scan_subtitle_codes.py google_drive/ tests/fixtures/ \\
    --manifest google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl \\
    --report-out google_drive/NEXUS_SPAN_REPORT_V10.jsonl \\
    --inventory-out google_drive/NEXUS_CODE_TEXT_INVENTORY_V10.jsonl

Raw text and matched source strings are omitted by default. Explicit opt-ins are
available for approved local research only; such outputs may contain copyrighted
subtitle text or personal data.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import bisect
import gzip
import heapq
import hashlib
import json
import re
import shutil
import sys
import tempfile
import time
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Iterator

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
try:
    from ass_tags_database import ASS_TAG_DATABASE
except Exception:
    ASS_TAG_DATABASE = {}
ASS_TAG_ROOTS = tuple(sorted(ASS_TAG_DATABASE, key=len, reverse=True))

SUB_EXTS = {
    '.srt', '.ass', '.ssa', '.vtt', '.webvtt', '.sub', '.smi', '.sami',
    '.ttml', '.dfxp', '.xml', '.sbv', '.lrc', '.elrc', '.scc', '.mpl', '.tmp',
    '.txt', '.cap', '.stl', '.itt', '.ebu', '.pac', '.ytt',
}

SRT_TIME_TOKEN = r'\d{2,}:\d{2}:\d{2}[,.]\d{1,3}'
VTT_TIME_TOKEN = r'(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}'
SRT_TIMING_ARROW = re.compile(
    r'^\s*' + SRT_TIME_TOKEN + r'[ \t]*-->[ \t]*' + SRT_TIME_TOKEN +
    r'(?:[ \t]+[^\r\n]*)?$')
VTT_TIMING_ARROW = re.compile(
    r'^\s*' + VTT_TIME_TOKEN + r'[ \t]*-->[ \t]*' + VTT_TIME_TOKEN +
    r'(?:[ \t]+[^\r\n]*)?$')
SRT_CUEISH_ARROW = re.compile(r'^\s*\d{2,}:\d{2}:[^\s]*\s*-->\s*.*$')
# Backwards-compatible alias for callers/tests that used the scanner constant.
TIMESTAMP_ARROW = SRT_TIMING_ARROW
# SRT coordinate suffix: "X1:10 X2:20 Y1:30 Y2:40" after end time (SubRip extension).
SRT_COORD_SUFFIX = re.compile(
    r'\s+X1:\d+\s+X2:\d+\s+Y1:\d+\s+Y2:\d+\s*$')
# WebVTT cue settings after end time: vertical/line/position/size/align/region.
VTT_CUE_SETTING = re.compile(
    r'(?P<name>vertical|line|position|size|align|region):(?P<value>[^\s]+)')
CUE_TIMING_PARTS = re.compile(
    r'^\s*(?P<start>(?:\d{2,}:)?\d{2}:\d{2}[,.]\d{1,3})\s*-->\s*'
    r'(?P<end>(?:\d{2,}:)?\d{2}:\d{2}[,.]\d{1,3})(?P<suffix>.*)$')

def _valid_vtt_setting(name: str, value: str) -> bool:
    def percentage(raw: str) -> bool:
        if not raw.endswith('%'):
            return False
        try:
            amount = float(raw[:-1])
        except ValueError:
            return False
        return 0 <= amount <= 100

    if name == 'vertical':
        return value in {'rl', 'lr'}
    if name == 'line':
        parts = value.split(',')
        if len(parts) > 2 or (len(parts) == 2 and parts[1] not in {'start', 'center', 'end'}):
            return False
        return (parts[0] == 'auto' or bool(re.fullmatch(r'-?\d+', parts[0])
                or (parts[0].endswith('%') and percentage(parts[0]))))
    if name == 'position':
        parts = value.split(',')
        return (len(parts) in (1, 2) and percentage(parts[0]) and
                (len(parts) == 1 or parts[1] in {'line-left', 'center', 'line-right'}))
    if name == 'size':
        return percentage(value)
    if name == 'align':
        return value in {'start', 'center', 'end', 'left', 'right'}
    if name == 'region':
        return bool(re.fullmatch(r'[A-Za-z0-9_-]+', value))
    return False

SBV_TIME = re.compile(
    r'^\s*\d{1,3}:\d{2}:\d{2}\.\d{3},\s*\d{1,3}:\d{2}:\d{2}\.\d{3}\s*$')
ASS_CLOCK = re.compile(r'^\s*\d+:\d{2}:\d{2}\.\d{2}\s*$')
SUBVIEWER_TIME = re.compile(
    r'^\s*\d{2}:\d{2}:\d{2}\.\d{2}\s*,\s*\d{2}:\d{2}:\d{2}\.\d{2}\s*$')
MICRODVD_PREFIX = re.compile(r'^\{\d+\}\{\d+\}')
LRC_TIME = re.compile(r'\[\d{1,3}:\d{2}(?:[.:]\d{1,3})?\]')
ELRC_TIME = re.compile(r'<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>')
VTT_INLINE_TIME = re.compile(r'<(?:\d{2}:)?\d{2}:\d{2}\.\d{3}>')
ASS_INLINE_TOKEN = re.compile(r'\\(?:[A-Za-z]+|\d+[A-Za-z]*)')
ASS_OVERRIDE_TAG = re.compile(r'\\(?:\d?[A-Za-z]+)')
MARKUP_START = re.compile(r'(?:/?[A-Za-z]|!--|!DOCTYPE|\?[A-Za-z])', re.I)
ENTITY = re.compile(r'&(?:#[xX][0-9a-fA-F]+|#\d+|[A-Za-z][A-Za-z0-9_-]*);')
ASS_ESCAPES = {'N', 'n', 'h'}
ASS_KARAOKE = {'k', 'K', 'kf', 'ko', 'kt'}
# MicroDVD controls (Wikipedia + Micro DVD Player docs):
# y/Y style (b/i/u/s), c/C color ($BBGGRR), f/F font, s/S size, P position,
# o coordinates, H charset (DEFAULT only). Uppercase = whole cue, lowercase = line.
MICRODVD_CONTROL_LETTERS = set('yYcCfFsSPoH')
def _microdvd_control_prefix(prefix: str) -> bool:
    cursor = 0
    while cursor < len(prefix):
        whitespace = re.match(r'\s*', prefix[cursor:]).end()
        cursor += whitespace
        if cursor == len(prefix):
            return True
        match = re.match(r'\{[A-Za-z]:[^{}]*\}', prefix[cursor:])
        if not match or not _is_valid_microdvd_control(match.group()):
            return False
        cursor += match.end()
    return True


def _is_valid_microdvd_control(token: str, *, default_line: bool = False) -> bool:
    # token like "{y:i}" or "{C:$FF0000}"
    m = re.fullmatch(r'\{([A-Za-z]):(.*)\}', token)
    if not m:
        return False
    letter, value = m.group(1), m.group(2)
    if letter not in MICRODVD_CONTROL_LETTERS:
        return False
    v = value.strip()
    if not v:
        return False
    if letter in ('y', 'Y'):
        # Only b/i/u/s letters, commas, spaces (case-insensitive).
        return bool(re.fullmatch(r'[bBiIuUsS,\s]+', v)) and any(c in 'bBiIuUsS' for c in v)
    if letter in ('c', 'C'):
        return bool(re.fullmatch(r'\$[0-9A-Fa-f]{6}', v))
    if letter in ('s', 'S'):
        return bool(re.fullmatch(r'\d{1,3}', v))
    if letter == 'P':
        return bool(re.fullmatch(r'(?:[01]|[+-]?\d+\s*,\s*[+-]?\d+)', v))
    if letter == 'o':
        return bool(re.fullmatch(r'[+-]?\d+\s*,\s*[+-]?\d+', v))
    if letter == 'H':
        return default_line and letter.isupper() and bool(re.fullmatch(r'[A-Za-z0-9_-]+', v))
    if letter in ('f', 'F'):
        # Font name: no braces, reasonable length.
        return len(v) <= 80 and '{' not in v and '}' not in v
    return False
MARKUP_NAMES = {
    'a', 'b', 'br', 'c', 'div', 'em', 'font', 'i', 'lang', 'p', 'rp', 'rt',
    'ruby', 's', 'small', 'span', 'strong', 'sub', 'sup', 'u', 'v',
}
XML_NAMES = {
    'sami', 'html', 'head', 'title', 'body', 'sync', 'p', 'br', 'style', 'tt',
    'div', 'span', 'font', 'b', 'i', 'u', 's', 'ruby', 'rt', 'rp', 'metadata',
    'layout', 'region', 'styling', 'initial', 'set', 'image',
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def decode_bytes(raw: bytes, encoding_hint: str | None = None) -> tuple[str, str]:
    """Decode conservatively; never accept arbitrary bytes as UTF-16 by accident.

    UTF-16 is attempted only with a BOM or a strong NUL-byte parity signature.
    A checked-manifest encoding hint is preferred after BOM handling, followed
    by strict UTF-8 and legacy single-byte subtitle encodings.
    """
    if raw.startswith(bytes((239, 187, 191))):
        try:
            return raw.decode('utf-8-sig'), 'utf-8-sig'
        except UnicodeDecodeError:
            # A BOM is only a hint, not proof that the rest of the byte stream
            # is valid UTF-8. Drop the invalid marker and continue through the
            # checked hint/strict fallback chain instead of aborting a corpus.
            raw = raw[3:]
    if raw.startswith((bytes((255, 254)), bytes((254, 255)))):
        try:
            return raw.decode('utf-16'), 'utf-16'
        except UnicodeDecodeError:
            # Likewise keep malformed BOM-prefixed input inspectable; format
            # probing and the downstream unknown-text policy remain fail-closed.
            raw = raw[2:]

    aliases = {
        'utf8': 'utf-8', 'utf-8-bom': 'utf-8-sig', 'utf8-bom': 'utf-8-sig',
        'windows-1254': 'cp1254', 'windows1254': 'cp1254', 'iso-8859-9': 'cp1254',
        'windows-1252': 'cp1252', 'windows1252': 'cp1252', 'iso-8859-1': 'latin-1',
        'latin1': 'latin-1', 'latin-1': 'latin-1',
    }
    hint = (encoding_hint or '').strip().lower().replace('_', '-')
    hinted_codec = aliases.get(hint, hint) if hint else None
    if hinted_codec:
        try:
            return raw.decode(hinted_codec), hinted_codec
        except (UnicodeDecodeError, LookupError):
            pass
    if len(raw) >= 8:
        even, odd = raw[0::2], raw[1::2]
        even_zero = even.count(0) / max(1, len(even))
        odd_zero = odd.count(0) / max(1, len(odd))
        try:
            if odd_zero > 0.30 and even_zero < 0.05:
                return raw.decode('utf-16-le'), 'utf-16-le'
            if even_zero > 0.30 and odd_zero < 0.05:
                return raw.decode('utf-16-be'), 'utf-16-be'
        except UnicodeDecodeError:
            pass

    try:
        return raw.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        pass

    for encoding in ('cp1254', 'cp1252', 'latin-1'):
        try:
            return raw.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode('latin-1', errors='replace'), 'latin-1-replace'


def detect_format(path: str | Path, text: str) -> str:
    name = Path(path).name
    suffix = Path(path).suffix.lower()
    lines = text.lstrip('\ufeff')[:65536].splitlines()[:100]
    head = '\n'.join(lines)
    if re.search(r'(?m)^\s*WEBVTT(?:\s|$)', head):
        return 'webvtt'
    if re.search(r'(?m)^\s*\[Script Info\]|^\s*\[Events\]|^\s*Dialogue:|^\s*Comment:', head):
        return 'ass_ssa'
    if re.search(r'(?is)<\s*SAMI\b|<\s*SYNC\b', head):
        return 'sami'
    if re.search(r'(?is)<\s*tt\b|<\s*dfxp\b', head):
        return 'ttml_dfxp'
    if suffix == '.ytt':
        try:
            if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.I):
                raise ValueError('DTD/entity declaration')
            import xml.etree.ElementTree as ET
            root = ET.fromstring(text)
            local = lambda tag: tag.split('}', 1)[-1].split(':')[-1].lower()
            children = list(root)
            if (local(root.tag) == 'transcript' and children and
                    all(local(child.tag) == 'text' and
                        {'start', 'dur'} <= set(child.attrib) for child in children)):
                return 'youtube_timedtext'
        except Exception:
            pass
    if re.search(r'(?m)^\s*\[INFORMATION\]|^\s*\[SUBTITLE\]', head):
        return 'subviewer2'
    if suffix == '.sub' and any(MICRODVD_PREFIX.match(line) for line in lines[:20]):
        return 'microdvd'
    if suffix in {'.lrc', '.elrc'} or re.search(r'(?m)^\s*\[(?:ar|ti|al|by|offset|re|ve):', head, re.I):
        return 'elrc' if suffix == '.elrc' or ELRC_TIME.search(head) else 'lrc'
    if any(SBV_TIME.fullmatch(line) for line in lines[:100]):
        return 'sbv'
    if suffix in {'.vtt', '.webvtt'} and any(
            VTT_TIMING_ARROW.fullmatch(line) for line in lines[:100]):
        return 'webvtt'
    if any(SRT_TIMING_ARROW.fullmatch(line) for line in lines[:100]):
        return 'srt'
    if suffix == '.srt' and any(SRT_CUEISH_ARROW.fullmatch(line) for line in lines[:100]):
        return 'srt'
    if any(VTT_TIMING_ARROW.fullmatch(line) for line in lines[:100]):
        return 'webvtt'
    if suffix == '.scc':
        return 'scc'
    if suffix in {'.stl', '.pac', '.itt', '.ebu'}:
        return 'broadcast_binary'
    if suffix == '.sub':
        return 'unknown_sub'
    return f'unknown({suffix or "no_extension"})'


def _line_records(text: str) -> list[tuple[int, int, str, int]]:
    rows = []
    offset = 0
    for number, raw_line in enumerate(text.splitlines(keepends=True), 1):
        content = raw_line.rstrip('\r\n')
        rows.append((offset, offset + len(content), content, number))
        offset += len(raw_line)
    if not text or (text and not text.endswith(('\n', '\r'))):
        if not rows:
            rows.append((0, len(text), text, 1))
    return rows


def _markup_end(text: str, start: int) -> int | None:
    quote = ''
    i = start + 1
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ''
        elif ch in ('"', "'"):
            quote = ch
        elif ch == '>':
            return i + 1
        elif ch == '<':
            return None
        i += 1
    return None


def _ass_tag_root(token: str) -> str | None:
    for tag in ASS_TAG_ROOTS:
        if token.startswith(tag):
            return tag
    for tag in (r'\N', r'\n', r'\h', r'\kt'):
        if token.startswith(tag):
            return tag
    return None


def _canonical(kind: str, surface: str, fmt: str) -> str:
    if kind in {'cue_timestamp', 'ass_timestamp', 'subviewer_timestamp', 'lrc_timestamp', 'elrc_timestamp', 'vtt_inline_timestamp'}:
        return '<TIMESTAMP>'
    if kind == 'ass_override_block':
        return '{<ASS_OVERRIDE_BLOCK>}'
    if kind in {'ass_tag', 'ass_escape'}:
        root = _ass_tag_root(surface)
        return root or '<ASS_TOKEN_CANDIDATE>'
    if kind in {'markup_tag', 'xml_tag', 'unknown_markup_tag'}:
        match = re.match(r'<\s*(/?)\s*([A-Za-z][A-Za-z0-9_.:-]*)', surface)
        if match:
            close = '/' if match.group(1) else ''
            prefix = 'UNKNOWN_TAG:' if kind == 'unknown_markup_tag' else 'TAG:'
            return f'<{close}{prefix}{match.group(2)}>'
        return '<UNCLASSIFIED_MARKUP>'
    if kind in {'unknown_ass_tag', 'unknown_ass_escape'}:
        match = re.match(r'\\([A-Za-z]+)', surface)
        return f'<UNKNOWN_ASS_TAG:{match.group(1)}>' if match else '<UNKNOWN_ASS_TAG>'
    if kind in {'unknown_microdvd_control', 'microdvd_control'}:
        m = re.match(r'\{([A-Za-z]):', surface)
        return '{' + m.group(1).lower() + ':…}' if m else '{unrecognized-microdvd-control}'
    if kind == 'unknown_candidate':
        if surface.startswith('\\'):
            return '<unrecognized-backslash-token>'
        if surface.startswith('<'):
            return '<unclassified-markup-candidate>'
        if surface.startswith('{'):
            return '{unclassified-brace-candidate}'
        return '<delimiter-candidate>'
    # Unreviewed structural surfaces can contain titles, cue identifiers, or
    # text-shaped fragments. The default inventory stores family labels only.
    return f'<{kind.upper()}>'


def _inline_labels(text: str, start: int, end: int, fmt: str,
                   payload_kind: str, findings: list[dict[str, Any]],
                   source_hash: str, line_no: int) -> None:
    """Add syntax spans over one already-identified visible payload range."""
    i = start
    ass_mode = fmt == 'ass_ssa'
    xml_mode = fmt in {'sami', 'ttml_dfxp'}
    while i < end:
        ch = text[i]
        if fmt == 'srt' and ch == '{':
            close = text.find('}', i + 1, end)
            nested = text.find('{', i + 1, close if close >= 0 else end)
            if close >= 0 and nested < 0:
                surface = text[i:close + 1]
                alignment_only = bool(re.fullmatch(
                    r'\{\\(?:an[1-9]|a(?:[1-9]|10|11))\}', surface))
                if alignment_only:
                    _push(findings, text, i, close + 1, 'identified_code',
                          'srt_ass_alignment', 'srt-braced-ass-alignment', source_hash, line_no)
                else:
                    _push(findings, text, i, close + 1, 'candidate_code',
                          'srt_ass_override_candidate', 'opaque-srt-braced-control',
                          source_hash, line_no)
                i = close + 1
                continue
            if close < 0 or nested >= 0:
                _push(findings, text, i, end, 'candidate_code',
                      'srt_ass_override_candidate', 'unbalanced-srt-braced-control',
                      source_hash, line_no)
                break
        if ass_mode and ch == '{':
            close = text.find('}', i + 1, end)
            nested = text.find('{', i + 1, close if close >= 0 else end)
            if close < 0 or nested >= 0:
                stop = end if close < 0 else close + 1
                _push(findings, text, i, stop, 'candidate_code', 'ass_unbalanced_brace',
                      'unbalanced-ass-brace', source_hash, line_no)
                i = stop
                continue
            surface = text[i:close + 1]
            _push(findings, text, i, close + 1, 'identified_code', 'ass_override_block',
                  'ass-brace-container', source_hash, line_no)
            _record_ass_tags(surface, i, findings, source_hash, line_no)
            i = close + 1
            continue
        if ass_mode and ch == '\\':
            if i + 1 < end and text[i + 1] in ASS_ESCAPES:
                _push(findings, text, i, i + 2, 'identified_code', 'ass_escape',
                      'ass-two-character-escape', source_hash, line_no)
                i += 2
                continue
            m = ASS_INLINE_TOKEN.match(text, i, end)
            if m:
                stop = i + len(m.group(0))
                _push(findings, text, i, stop, 'candidate_code', 'unknown_ass_escape',
                      'unbraced-or-unknown-ass-token', source_hash, line_no)
                i = stop
                continue
        if fmt == 'webvtt' and ch == '<':
            inline_time = VTT_INLINE_TIME.match(text, i, end)
            if inline_time:
                _push(findings, text, i, inline_time.end(), 'identified_code',
                      'vtt_inline_timestamp', 'webvtt-inline-timestamp', source_hash, line_no)
                i = inline_time.end()
                continue
        if fmt == 'srt' and ch == '<':
            # Inline timestamps are specified by WebVTT, not SubRip. Keep a
            # timestamp-shaped SRT payload visible to reviewers as unresolved
            # syntax; runtime protection independently rejects the whole cue.
            inline_time = VTT_INLINE_TIME.match(text, i, end)
            if inline_time:
                _push(findings, text, i, inline_time.end(), 'candidate_code',
                      'srt_inline_timestamp_candidate', 'unresolved-srt-inline-timestamp',
                      source_hash, line_no)
                i = inline_time.end()
                continue
        if ch == '<' and (xml_mode or _looks_markup(text, i, end)):
            stop = _markup_end(text, i)
            if stop is None or stop > end:
                _push(findings, text, i, end, 'candidate_code', 'unclosed_markup_candidate',
                      'unclosed-markup', source_hash, line_no)
                break
            surface = text[i:stop]
            name_match = re.match(r'<\s*/?\s*([A-Za-z][A-Za-z0-9_.:-]*)', surface)
            name = name_match.group(1).lower() if name_match else ''
            if xml_mode:
                recognized = name in XML_NAMES or fmt == 'ttml_dfxp'
                kind = 'xml_tag' if recognized else 'unknown_markup_tag'
                status = 'identified_code' if recognized else 'candidate_code'
            else:
                # WebVTT/SRT class spans use <c.class-name> to open and </c> to
                # close. The class-qualified closing form is not part of that
                # grammar, so keep it quarantined as an unknown tag.
                vtt_class_open = (fmt in ('webvtt', 'srt') and bool(re.fullmatch(
                    r'<c(?:\.[A-Za-z0-9_-]+)+\s*>', surface, re.IGNORECASE)))
                recognized = name in MARKUP_NAMES or vtt_class_open
                kind = 'markup_tag' if recognized else 'unknown_markup_tag'
                status = 'identified_code' if recognized else 'candidate_code'
            _push(findings, text, i, stop, status, kind,
                  'format-markup-lexeme', source_hash, line_no)
            i = stop
            continue
        if ch == '&':
            entity = ENTITY.match(text, i, end)
            if entity:
                _push(findings, text, i, entity.end(), 'visible_text_special', 'encoded_text_entity',
                      'entity-encoded-visible-character', source_hash, line_no)
                i = entity.end()
                continue
        if fmt in {'lrc', 'elrc'} and ch == '[':
            stamp = LRC_TIME.match(text, i, end)
            if stamp:
                _push(findings, text, i, stamp.end(), 'identified_code', 'lrc_timestamp',
                      'lrc-line-timestamp', source_hash, line_no)
                i = stamp.end()
                continue
        if fmt == 'elrc' and ch == '<':
            stamp = ELRC_TIME.match(text, i, end)
            if stamp:
                _push(findings, text, i, stamp.end(), 'identified_code', 'elrc_timestamp',
                      'elrc-word-timestamp', source_hash, line_no)
                i = stamp.end()
                continue
        if fmt == 'microdvd' and ch == '{':
            close = text.find('}', i + 1, end)
            if close >= 0:
                token = text[i:close + 1]
                line_start = max(text.rfind('|', start, i), start - 1) + 1
                at_control_prefix = _microdvd_control_prefix(text[line_start:i])
                if at_control_prefix and _is_valid_microdvd_control(token):
                    _push(findings, text, i, close + 1, 'identified_code', 'microdvd_control',
                          'microdvd-leading-control', source_hash, line_no)
                    i = close + 1
                    continue
                if re.match(r'\{[^{}]{1,80}\}', token):
                    _push(findings, text, i, close + 1, 'candidate_code', 'unknown_microdvd_control',
                          'unknown-microdvd-brace', source_hash, line_no)
                    i = close + 1
                    continue
        if fmt == 'microdvd' and ch == '|':
            _push(findings, text, i, i + 1, 'identified_code', 'semantic_line_separator',
                  'microdvd-pipe-separator', source_hash, line_no)
            i += 1
            continue
        if fmt == 'subviewer2' and text[i] == '[':
            m = re.match(r'\[(br|colf|style|size|font)\]', text[i:end], re.IGNORECASE)
            if m:
                if m.group(1).lower() == 'br':
                    _push(findings, text, i, i + m.end(), 'identified_code', 'semantic_line_separator',
                          'subviewer-br-separator', source_hash, line_no)
                else:
                    _push(findings, text, i, i + m.end(), 'identified_code', 'subviewer_style_control',
                          'subviewer-style-control', source_hash, line_no)
                i += m.end()
                continue
        i += 1


def _looks_markup(text: str, start: int, end: int) -> bool:
    if start + 1 >= end:
        return False
    return bool(MARKUP_START.match(text, start + 1, end))


@dataclass(slots=True)
class _Finding:
    """Compact internal span record; hashes and public dicts are materialized only at output."""
    start: int
    end: int
    line: int
    classification: str
    kind: str
    rule: str
    surface_sha256: str | None = None

    def __getitem__(self, key: str):
        return getattr(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        setattr(self, key, value)

    def get(self, key: str, default=None):
        return getattr(self, key, default)


def _push(findings: list[dict[str, Any]], text: str, start: int, end: int,
          classification: str, kind: str, rule: str, source_hash: str, line_no: int):
    if end <= start:
        return
    findings.append(_Finding(start, end, line_no, classification, kind, rule))


def _record_ass_tags(block: str, absolute_start: int, findings: list[dict[str, Any]],
                     source_hash: str, line_no: int):
    i = 1
    limit = len(block) - 1
    while i < limit:
        if block[i] != '\\':
            i += 1
            continue
        if i + 1 < limit and block[i + 1] in ASS_ESCAPES:
            tag = block[i:i + 2]
            findings.append(_Finding(absolute_start + i, absolute_start + i + 2,
                                     line_no, 'identified_code', 'ass_escape',
                                     'ass-two-character-escape-in-override'))
            i += 2
            continue
        m = ASS_OVERRIDE_TAG.match(block, i, limit)
        if not m:
            i += 1
            continue
        token = m.group(0)
        root = _ass_tag_root(token)
        kind = 'ass_tag' if root else 'unknown_ass_tag'
        classification = 'identified_code' if root else 'candidate_code'
        # Inventory the root only: numeric/font/color arguments stay inside the
        # opaque parent block and cannot become accidental tag-name variants.
        surface = root or token
        findings.append(_Finding(absolute_start + i, absolute_start + i + len(surface),
                                 line_no, classification, kind,
                                 'ass-tag-root-in-balanced-block'))
        i += len(token)


def _payload(findings, text, start, end, fmt, source_hash, line_no,
             *, special=False, include_structures=True):
    if end <= start:
        return
    base_class = 'visible_text_special' if special else 'translatable_text'
    findings.append({'start': start, 'end': end, 'line': line_no,
                     'classification': base_class, 'kind': 'payload_text',
                     'rule': 'format-payload-boundary',
                     'surface_sha256': sha256(text[start:end].encode('utf-8'))})
    if include_structures:
        _inline_labels(text, start, end, fmt, 'payload', findings, source_hash, line_no)


def _parse_ass(text, lines, findings, source_hash):
    fields = ['layer', 'start', 'end', 'style', 'name', 'marginl', 'marginr', 'marginv', 'effect', 'text']
    for start, end, line, number in lines:
        stripped = line.strip()
        if not line:
            continue
        match = re.match(r'^\s*Format\s*:\s*(.*)$', line, re.I)
        if match:
            fields = [part.strip().lower() for part in match.group(1).split(',')]
            _push(findings, text, start, end, 'identified_code', 'ass_format_declaration',
                  'ass-events-format-fields', source_hash, number)
            continue
        event = re.match(r'^\s*(Dialogue|Comment)\s*:\s*', line, re.I)
        if event:
            if event.group(1).lower() == 'comment':
                _push(findings, text, start, end, 'identified_code', 'ass_comment_record',
                      'ass-comment-not-dialogue', source_hash, number)
                continue
            text_index = fields.index('text') if 'text' in fields else len(fields) - 1
            if text_index != len(fields) - 1:
                _push(findings, text, start, end, 'candidate_code', 'ass_text_field_not_final',
                      'ass-text-field-map-not-lossless', source_hash, number)
                continue
            boundaries = []
            cursor = 0
            for _ in range(max(0, text_index)):
                comma = line.find(',', cursor)
                if comma < 0:
                    boundaries = []
                    break
                boundaries.append(comma)
                cursor = comma + 1
            if text_index < 1 or len(boundaries) != text_index:
                _push(findings, text, start, end, 'candidate_code', 'malformed_ass_event',
                      'ass-field-map-mismatch', source_hash, number)
                continue
            body_start = start + boundaries[-1] + 1
            _push(findings, text, start, body_start, 'identified_code', 'ass_event_metadata',
                  'ass-format-declared-fields', source_hash, number)
            special = bool(re.search(r'\\(?:k(?:f|o)?|K|kt)(?=\d|\b)|\\p\s*[1-9]', line[boundaries[-1] + 1:]))
            _payload(findings, text, body_start, end, 'ass_ssa', source_hash, number, special=special)
            continue
        # All non-event ASS rows are headers, styles, comments, or metadata.
        _push(findings, text, start, end, 'identified_code', 'ass_file_structure',
              'ass-non-event-line', source_hash, number)


def _block_groups(lines):
    groups = []
    current = []
    for item in lines:
        if not item[2].strip():
            if current:
                groups.append(current)
                current = []
        else:
            current.append(item)
    if current:
        groups.append(current)
    return groups


def _parse_timed_blocks(text, lines, findings, source_hash, fmt):
    time_re = {'sbv': SBV_TIME, 'webvtt': VTT_TIMING_ARROW,
               'srt': SRT_TIMING_ARROW}.get(fmt, TIMESTAMP_ARROW)
    for group in _block_groups(lines):
        if fmt == 'webvtt' and group and group[0][2].startswith('WEBVTT'):
            for start, end, _, number in group:
                _push(findings, text, start, end, 'identified_code', 'webvtt_header',
                      'webvtt-file-header', source_hash, number)
            continue
        if fmt == 'webvtt' and group and re.match(r'^(NOTE|STYLE|REGION)(?:\s|$)', group[0][2]):
            for start, end, _, number in group:
                _push(findings, text, start, end, 'identified_code', 'webvtt_metadata_block',
                      'webvtt-non-cue-block', source_hash, number)
            continue
        timing_idx = next((i for i, row in enumerate(group) if time_re.fullmatch(row[2])), None)
        if timing_idx is None:
            for start, end, line, number in group:
                if fmt == 'srt' and SRT_CUEISH_ARROW.fullmatch(line):
                    _push(findings, text, start, end, 'candidate_code',
                          'srt_malformed_timing_candidate',
                          'timestamp-shaped-arrow-row-fails-srt-grammar', source_hash, number)
                else:
                    _push(findings, text, start, end, 'unclassified_text', 'outside_cue_candidate',
                          'no-valid-cue-timing', source_hash, number)
            continue
        for start, end, _, number in group[:timing_idx]:
            _push(findings, text, start, end, 'identified_code', 'cue_identifier',
                  'cue-id-before-timing', source_hash, number)
        ts = group[timing_idx]
        _push(findings, text, ts[0], ts[1], 'identified_code', 'cue_timestamp',
              f'{fmt}-timing-line', source_hash, ts[3])
        # The timestamp line is never sent to translation. Inventory its optional
        # format-specific suffix independently so coordinates/settings are not
        # mistaken for dialogue and malformed suffixes remain quarantined.
        timing_parts = CUE_TIMING_PARTS.fullmatch(ts[2])
        if timing_parts:
            suffix = timing_parts.group('suffix')
            suffix_abs = ts[0] + timing_parts.start('suffix')
            if fmt == 'srt' and suffix.strip():
                if SRT_COORD_SUFFIX.fullmatch(suffix):
                    left = len(suffix) - len(suffix.lstrip())
                    right = len(suffix.rstrip())
                    if right > left:
                        _push(findings, text, suffix_abs + left, suffix_abs + right,
                              'identified_code', 'srt_coordinates', 'srt-coordinate-suffix',
                              source_hash, ts[3])
                else:
                    _push(findings, text, suffix_abs, ts[1], 'candidate_code',
                          'srt_timing_suffix_candidate', 'unrecognized-srt-timing-suffix',
                          source_hash, ts[3])
            elif fmt == 'webvtt' and suffix.strip():
                trimmed = suffix.strip()
                trim_offset = len(suffix) - len(suffix.lstrip())
                matches = list(VTT_CUE_SETTING.finditer(trimmed))
                tokens = trimmed.split()
                valid = (len(matches) == len(tokens) and len({m.group('name').lower() for m in matches}) == len(matches)
                         and all(_valid_vtt_setting(m.group('name').lower(), m.group('value'))
                                 for m in matches))
                if valid:
                    for setting in matches:
                        a = suffix_abs + trim_offset + setting.start()
                        b = suffix_abs + trim_offset + setting.end()
                        _push(findings, text, a, b, 'identified_code', 'webvtt_cue_setting',
                              'webvtt-cue-setting', source_hash, ts[3])
                else:
                    _push(findings, text, suffix_abs, ts[1], 'candidate_code',
                          'webvtt_cue_setting_candidate', 'unrecognized-webvtt-cue-setting',
                          source_hash, ts[3])
        for start, end, line, number in group[timing_idx + 1:]:
            if fmt == 'srt' and SRT_CUEISH_ARROW.fullmatch(line):
                valid_timing = SRT_TIMING_ARROW.fullmatch(line)
                kind = ('srt_cue_boundary_candidate' if valid_timing
                        else 'srt_malformed_timing_candidate')
                rule = ('missing-required-srt-cue-separator' if valid_timing
                        else 'timestamp-shaped-arrow-row-fails-srt-grammar')
                _push(findings, text, start, end, 'candidate_code', kind,
                      rule, source_hash, number)
            else:
                _payload(findings, text, start, end, fmt, source_hash, number)


def _parse_sbv(text, lines, findings, source_hash):
    _parse_timed_blocks(text, lines, findings, source_hash, 'sbv')


def _parse_webvtt(text, lines, findings, source_hash):
    _parse_timed_blocks(text, lines, findings, source_hash, 'webvtt')


def _parse_srt(text, lines, findings, source_hash):
    _parse_timed_blocks(text, lines, findings, source_hash, 'srt')


def _parse_lrc(text, lines, findings, source_hash, fmt):
    for start, end, line, number in lines:
        if not line:
            continue
        metadata = re.match(r'^\s*\[[A-Za-z][A-Za-z0-9_-]*:[^\]]*\]\s*$', line)
        if metadata:
            _push(findings, text, start, end, 'identified_code', 'lrc_metadata',
                  'lrc-metadata-line', source_hash, number)
            continue
        offset = start
        stamps = list(LRC_TIME.finditer(line))
        for stamp in stamps:
            _push(findings, text, offset + stamp.start(), offset + stamp.end(),
                  'identified_code', 'lrc_timestamp', 'lrc-line-timestamp', source_hash, number)
        if not stamps and fmt == 'lrc' and line.startswith('['):
            _push(findings, text, start, end, 'candidate_code', 'lrc_metadata_candidate',
                  'unrecognized-lrc-bracket-header', source_hash, number)
            continue
        special = fmt == 'elrc' and bool(ELRC_TIME.search(line))
        _payload(findings, text, start, end, fmt, source_hash, number, special=special)


def _parse_microdvd(text, lines, findings, source_hash):
    for start, end, line, number in lines:
        if not line:
            continue
        default = re.match(r'^\{DEFAULT\}', line, re.IGNORECASE)
        if default:
            _push(findings, text, start, start + default.end(), 'identified_code',
                  'microdvd_default_directive', 'microdvd-default-directive', source_hash, number)
            cursor = default.end()
            while cursor < len(line):
                token_match = re.match(r'\{[A-Za-z]:[^{}]*\}', line[cursor:])
                if not token_match:
                    if line[cursor:].strip():
                        _push(findings, text, start + cursor, end, 'candidate_code',
                              'unknown_microdvd_control', 'malformed-microdvd-default-control',
                              source_hash, number)
                    break
                token = token_match.group()
                if _is_valid_microdvd_control(token, default_line=True) and token[1].isupper():
                    _push(findings, text, start + cursor, start + cursor + len(token),
                          'identified_code', 'microdvd_control', 'microdvd-default-control',
                          source_hash, number)
                else:
                    _push(findings, text, start + cursor, start + cursor + len(token),
                          'candidate_code', 'unknown_microdvd_control',
                          'invalid-microdvd-default-control', source_hash, number)
                cursor += len(token)
            continue
        m = MICRODVD_PREFIX.match(line)
        if not m:
            # A lone FPS header is structural; other non-frame lines are uncertain.
            if re.fullmatch(r'\{\d+(?:\.\d+)?\}', line.strip()):
                _push(findings, text, start, end, 'identified_code', 'microdvd_fps_header',
                      'microdvd-fps-line', source_hash, number)
            else:
                _push(findings, text, start, end, 'candidate_code', 'microdvd_missing_frame_prefix',
                      'microdvd-no-frame-range', source_hash, number)
            continue
        _push(findings, text, start, start + m.end(), 'identified_code', 'microdvd_frame_range',
              'microdvd-frame-prefix', source_hash, number)
        _payload(findings, text, start + m.end(), end, 'microdvd', source_hash, number)


def _parse_subviewer(text, lines, findings, source_hash):
    in_payload = False
    for start, end, line, number in lines:
        stripped = line.strip()
        if not stripped:
            in_payload = False
            continue
        if stripped.upper() in {'[INFORMATION]', '[SUBTITLE]'}:
            _push(findings, text, start, end, 'identified_code', 'subviewer_section_header',
                  'subviewer-section', source_hash, number)
            in_payload = False
        elif SUBVIEWER_TIME.fullmatch(line):
            _push(findings, text, start, end, 'identified_code', 'subviewer_timestamp',
                  'subviewer-time-range', source_hash, number)
            in_payload = True
        elif in_payload:
            _payload(findings, text, start, end, 'subviewer2', source_hash, number)
        elif re.match(r'^\[(?:COLF|STYLE|SIZE|FONT)\]', stripped, re.IGNORECASE):
            _push(findings, text, start, end, 'identified_code', 'subviewer_style_control',
                  'subviewer-header-style-control', source_hash, number)
        else:
            _push(findings, text, start, end, 'identified_code', 'subviewer_metadata',
                  'subviewer-header-metadata', source_hash, number)


def _parse_scc(text, lines, findings, source_hash):
    # SCC contains encoded control words/data; do not pretend its payload is
    # ordinary dialogue without a dedicated decoder/re-encoder.
    for start, end, line, number in lines:
        if not line:
            continue
        _push(findings, text, start, end, 'visible_text_special', 'scc_encoded_caption_record',
              'scc-needs-dedicated-decoder', source_hash, number)


def _parse_xml(text, lines, findings, source_hash, fmt):
    if fmt == 'sami':
        # SAMI commonly uses HTML-like unquoted attributes; validate the tag
        # stream conservatively rather than rejecting it as strict XML.
        well_formed = True
    else:
        try:
            if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.I):
                raise ValueError('DTD/entity declarations are not accepted by the research scanner')
            import xml.etree.ElementTree as ET
            ET.fromstring(text)
            well_formed = True
        except Exception:
            well_formed = False
    stack: list[str] = []
    line_starts = [0]
    line_starts.extend(m.end() for m in re.finditer(r'\r\n|\r|\n', text))
    cursor = 0
    allowed = fmt == 'sami'
    while cursor < len(text):
        opening = text.find('<', cursor)
        if opening < 0:
            opening = len(text)
        if cursor < opening:
            content = text[cursor:opening]
            if fmt == 'ttml_dfxp':
                active = well_formed and ('p' in stack or 'span' in stack)
            elif fmt == 'youtube_timedtext':
                active = well_formed and 'text' in stack
            else:
                active = well_formed and 'p' in stack and 'head' not in stack and 'style' not in stack
            line_no = bisect.bisect_right(line_starts, cursor)
            _push(findings, text, cursor, opening,
                  'translatable_text' if active else 'unclassified_text',
                  'xml_caption_text' if active else 'xml_non_caption_text',
                  'validated-xml-text-node' if well_formed else 'malformed-xml-text-unclassified',
                  source_hash, line_no)
            if active:
                for entity in re.finditer(r'&(?:#[0-9]{1,7}|#x[0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{0,31});', content):
                    _push(findings, text, cursor + entity.start(), cursor + entity.end(),
                          'identified_code', 'xml_entity_reference',
                          'xml-entity-reference-preserved', source_hash, line_no)
        if opening >= len(text):
            break
        stop = _markup_end(text, opening)
        line_no = bisect.bisect_right(line_starts, opening)
        if stop is None:
            end = text.find('\n', opening)
            stop = len(text) if end < 0 else end
            _push(findings, text, opening, stop, 'candidate_code', 'malformed_xml_tag_candidate',
                  'malformed-xml-tag', source_hash, line_no)
            cursor = stop
            continue
        token = text[opening:stop]
        match = re.match(r'<\s*(/?)\s*([A-Za-z][A-Za-z0-9_.:-]*)', token)
        if not match:
            kind, classification = 'xml_declaration_or_comment', 'identified_code'
        else:
            name = match.group(2).split(':')[-1].lower()
            kind = 'xml_tag' if name in XML_NAMES or fmt in {'ttml_dfxp', 'youtube_timedtext'} else 'unknown_markup_tag'
            classification = 'identified_code' if kind == 'xml_tag' else 'candidate_code'
        _push(findings, text, opening, stop, classification, kind,
              'xml-tag-and-attributes', source_hash, line_no)
        if match:
            name = match.group(2).split(':')[-1].lower()
            closing = bool(match.group(1))
            self_closing = token.rstrip().endswith('/>') or (fmt == 'sami' and name in {'br', 'img', 'hr', 'meta', 'link'})
            if closing:
                if name in stack:
                    stack = stack[:len(stack) - 1 - stack[::-1].index(name)]
                elif fmt == 'sami':
                    well_formed = False
            elif not self_closing:
                stack.append(name)
        cursor = stop
    if fmt == 'sami' and stack:
        well_formed = False
    if not well_formed:
        # XML-like text from malformed files remains visible but uncertain.
        for item in findings:
            if item.get('kind') == 'xml_caption_text':
                item['classification'] = 'unclassified_text'
                item['rule'] = 'malformed-xml-no-translation'


def _parse_generic(text, lines, findings, source_hash, fmt):
    for start, end, line, number in lines:
        if not line:
            continue
        # Generic formats never earn a translatable-text label. Delimiters are
        # captured as candidates, while other text remains explicitly unknown.
        _push(findings, text, start, end, 'unclassified_text', 'unclassified_line',
              f'no-adapter:{fmt}', source_hash, number)
        for m in re.finditer(r'\\[A-Za-z][A-Za-z0-9]*|</?[^<>\s]{1,120}(?:\s[^<>]{0,160})?/?>|\{[^{}\r\n]{1,200}\}', line):
            _push(findings, text, start + m.start(), start + m.end(), 'candidate_code',
                  'unknown_candidate', 'generic-code-shaped-span', source_hash, number)


def _add_document_separators(text: str, findings: list[dict[str, Any]], source_hash: str):
    line_no = 1
    for m in re.finditer(r'\r\n|\r|\n', text):
        findings.append(_Finding(m.start(), m.end(), line_no, 'document_separator',
                                 'physical_line_boundary', 'physical-source-line-boundary'))
        line_no += 1


def _segments(text: str, findings: list[dict[str, Any]], include_text: bool,
              include_hashes: bool = True, compact: bool = False) -> list[dict[str, Any]]:
    """Build the complete offset partition with a bounded-memory sweep.

    Findings are ordered by start offset. A min-heap tracks only currently
    active spans, avoiding the multi-million-entry boundary/event maps that
    exhausted memory on very large ASS documents. Compact corpus reports do
    not need per-segment hashes, so adjacent equal labels are coalesced there.
    """
    if not text:
        return []
    priorities = {
        'candidate_code': 6, 'identified_code': 5, 'visible_text_special': 4,
        'translatable_text': 3, 'document_separator': 2, 'unclassified_text': 1,
    }
    labels = {value: key for key, value in priorities.items()}
    starts = [0]
    starts.extend(match.end() for match in re.finditer(r'\r\n|\r|\n', text))
    active: dict[int, Counter[str]] = {}
    endings: list[tuple[int, int, str]] = []
    result: list[dict[str, Any]] = []
    finding_index = 0
    position = 0

    while position < len(text):
        while endings and endings[0][0] <= position:
            _, priority, kind = heapq.heappop(endings)
            counter = active.get(priority)
            if counter is not None:
                counter[kind] -= 1
                if counter[kind] <= 0:
                    counter.pop(kind, None)
                if not counter:
                    active.pop(priority, None)

        while finding_index < len(findings) and findings[finding_index]['start'] <= position:
            item = findings[finding_index]
            finding_index += 1
            end = item['end']
            if end <= position:
                continue
            priority = priorities.get(item['classification'], 0)
            kind = item['kind']
            active.setdefault(priority, Counter())[kind] += 1
            heapq.heappush(endings, (end, priority, kind))

        next_start = (findings[finding_index]['start']
                      if finding_index < len(findings) else len(text))
        next_end = endings[0][0] if endings else len(text)
        end = min(len(text), next_start, next_end)
        if end <= position:
            # Defensive guard for malformed overlapping/zero-width findings.
            end = min(len(text), position + 1)

        if active:
            priority = max(active)
            classification = labels.get(priority, 'unclassified_text')
            kinds = sorted(active[priority])
        else:
            classification, kinds = 'unclassified_text', ['uncovered_text']

        if compact:
            compact_kinds = kinds[0] if len(kinds) == 1 else kinds
            if (not include_hashes and not include_text and result and
                    result[-1][1] == position and result[-1][2] == classification and
                    result[-1][3] == compact_kinds):
                result[-1][1] = end
            else:
                result.append([position, end, classification, compact_kinds])
        elif (not include_hashes and not include_text and result and
              result[-1]['end'] == position and
              result[-1]['classification'] == classification and
              result[-1]['kinds'] == kinds):
            result[-1]['end'] = end
        else:
            item = {'start': position, 'end': end,
                    'line': bisect.bisect_right(starts, position),
                    'classification': classification, 'kinds': kinds}
            if include_hashes or include_text:
                surface = text[position:end]
                if include_hashes:
                    item['surface_sha256'] = sha256(surface.encode('utf-8'))
                if include_text:
                    item['text'] = surface
            result.append(item)
        position = end

    return result

def _compact_report(report: dict[str, Any], findings=None, text: str | None = None,
                    include_raw_code: bool = False,
                    compact_segments: bool = False) -> dict[str, Any]:
    """Encode repeated span keys as positional rows to keep corpus reports tractable.

    Findings rows: [start, end, line, classification, kind, rule, surface_sha256, optional_surface]
    Segment rows: [start, end, line, classification, kind_or_kinds, optional_text]
    """
    compact = {key: value for key, value in report.items() if key not in {'findings', 'segments'}}
    compact['schema_version'] = 4
    compact['span_columns'] = ['start', 'end', 'line', 'classification', 'kind', 'rule', 'surface_sha256', 'surface?']
    compact['finding_scope'] = 'identified_code_and_candidate_code_only; counts include all classes'
    compact['segment_columns'] = ['start', 'end', 'classification', 'kind_or_kinds', 'text?']
    if findings is None:
        compact['findings'] = [
            [item['start'], item['end'], item['line'], item['classification'], item['kind'],
             item['rule'], item['surface_sha256']] + ([item['surface']] if 'surface' in item else [])
            for item in report['findings']
            if item['classification'] in {'identified_code', 'candidate_code'}
        ]
    else:
        compact['findings'] = []
        for item in findings:
            if item['classification'] not in {'identified_code', 'candidate_code'}:
                continue
            surface = text[item['start']:item['end']]
            row = [item['start'], item['end'], item['line'], item['classification'],
                   item['kind'], item['rule'], sha256(surface.encode('utf-8'))]
            if include_raw_code:
                row.append(surface)
            compact['findings'].append(row)
    if compact_segments:
        compact['segments'] = report['segments']
    else:
        compact['segments'] = [
            [item['start'], item['end'], item['classification'],
             item['kinds'][0] if len(item['kinds']) == 1 else item['kinds']]
            + ([item['text']] if 'text' in item else [])
            for item in report['segments']
        ]
    return compact


def _inventory_key(fmt: str, finding: dict[str, Any], text: str) -> tuple[str, str, str, str]:
    """Group occurrences into privacy-safe syntax families.

    Exact per-occurrence surface hashes and locations remain in the span report;
    keeping those hashes as in-memory keys made large-corpus scans unbounded.
    """
    canonical = _canonical(finding['kind'], text[finding['start']:finding['end']], fmt)
    return fmt, finding['classification'], finding['kind'], canonical


def scan_bytes(raw: bytes, name: str, *, include_text: bool = False,
               include_raw_code: bool = False,
               include_segment_hashes: bool = True,
               include_public_findings: bool = True,
               compact_spans: bool = False,
               encoding_hint: str | None = None) -> dict[str, Any]:
    invalid_bom = False
    bom_present = raw.startswith((bytes((239, 187, 191)), bytes((255, 254)), bytes((254, 255))))
    if raw.startswith(bytes((239, 187, 191))):
        try:
            raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            invalid_bom = True
    elif raw.startswith((bytes((255, 254)), bytes((254, 255)))):
        try:
            raw.decode('utf-16')
        except UnicodeDecodeError:
            invalid_bom = True
    text, encoding = decode_bytes(raw, encoding_hint)
    file_hash = sha256(raw)
    detected_fmt = detect_format(name, text)
    # Never classify or expose translatable text when the declared BOM cannot
    # decode the byte stream. The fallback decode is only for a complete,
    # privacy-safe partition; syntax and dialogue remain unresolved.
    fmt = (f'unknown(encoding_conflict:{detected_fmt})'
           if invalid_bom else detected_fmt)
    lines = _line_records(text)
    findings: list[dict[str, Any]] = []
    if fmt == 'ass_ssa':
        _parse_ass(text, lines, findings, file_hash)
    elif fmt == 'srt':
        _parse_srt(text, lines, findings, file_hash)
    elif fmt == 'webvtt':
        _parse_webvtt(text, lines, findings, file_hash)
    elif fmt == 'sbv':
        _parse_sbv(text, lines, findings, file_hash)
    elif fmt == 'microdvd':
        _parse_microdvd(text, lines, findings, file_hash)
    elif fmt == 'subviewer2':
        _parse_subviewer(text, lines, findings, file_hash)
    elif fmt in {'lrc', 'elrc'}:
        _parse_lrc(text, lines, findings, file_hash, fmt)
    elif fmt in {'sami', 'ttml_dfxp', 'youtube_timedtext'}:
        _parse_xml(text, lines, findings, file_hash, fmt)
    elif fmt == 'scc':
        _parse_scc(text, lines, findings, file_hash)
    else:
        _parse_generic(text, lines, findings, file_hash, fmt)
    _add_document_separators(text, findings, file_hash)
    findings.sort(key=lambda x: (x['start'], x['end'], x['kind']))
    public_findings = []
    if include_public_findings:
        for item in findings:
            surface = text[item['start']:item['end']]
            clean = {
                'start': item['start'], 'end': item['end'], 'line': item['line'],
                'classification': item['classification'], 'kind': item['kind'],
                'rule': item['rule'],
                'surface_sha256': sha256(surface.encode('utf-8')),
            }
            if include_raw_code and item['classification'] in {'identified_code', 'candidate_code'}:
                clean['surface'] = surface
            public_findings.append(clean)
    counts = Counter(x['classification'] for x in findings)
    segments = _segments(text, findings, include_text, include_hashes=include_segment_hashes,
                         compact=compact_spans)
    if compact_spans:
        segment_counts = Counter(row[2] for row in segments)
        segment_characters = Counter({label: 0 for label in segment_counts})
        for start, end, classification, _ in segments:
            segment_characters[classification] += end - start
        partition_size = sum(max(0, row[1] - row[0]) for row in segments)
    else:
        segment_counts = Counter(x['classification'] for x in segments)
        segment_characters = Counter({label: 0 for label in segment_counts})
        for segment in segments:
            segment_characters[segment['classification']] += segment['end'] - segment['start']
        partition_size = sum(max(0, x['end'] - x['start']) for x in segments)
    report = {
        'schema_version': 2, 'file_sha256': file_hash, 'byte_count': len(raw),
        'character_count': len(text), 'line_count': len(text.splitlines()),
        'encoding_detected': encoding, 'encoding_hint': encoding_hint,
        'encoding_integrity': ('invalid_bom_fallback' if invalid_bom else
                                'valid_bom' if bom_present else 'no_bom'),
        'format_detected': fmt,
        'partition_complete': partition_size == len(text),
        'finding_counts': dict(sorted(counts.items())),
        'segment_counts': dict(sorted(segment_counts.items())),
        'segment_character_counts': dict(sorted(segment_characters.items())),
        'findings': public_findings, 'segments': segments,
    }
    return {'report': report, '_findings': findings, '_text': text, '_format': fmt}


def scan_file(path: Path, include_raw: bool = False) -> dict[str, Any]:
    result = scan_bytes(path.read_bytes(), str(path), include_raw_code=include_raw)
    return result['report']


def _manifest_hashes(paths: Iterable[Path]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    expected = {}
    status_counts: Counter[str] = Counter()
    meta = None
    for path in paths:
        with path.open('r', encoding='utf-8') as stream:
            for line_no, line in enumerate(stream, 1):
                row = json.loads(line)
                if row.get('type') == 'meta':
                    meta = row
                    continue
                status = row.get('status')
                if status not in {'CHECKED_LINE_BY_LINE', 'SOURCE_SHA256_RECONCILED'}:
                    continue
                status_counts[status] += 1
                digest = str(row.get('sha256', '')).lower()
                if not re.fullmatch(r'[0-9a-f]{64}', digest):
                    raise ValueError(f'Invalid manifest SHA-256 at {path}:{line_no}')
                if digest in expected:
                    raise ValueError(f'Duplicate checked hash in manifest at {path}:{line_no}')
                expected[digest] = row
    if not expected:
        raise ValueError('Manifest contains no supported checked/source-hash rows')
    manifest_meta = dict(meta or {})
    manifest_meta['accepted_status_counts'] = dict(status_counts)
    return expected, manifest_meta


def _iter_source_members(inputs: Iterable[Path], max_member_bytes: int):
    for root in inputs:
        if root.is_dir():
            for path in sorted(root.rglob('*')):
                if path.is_file():
                    if path.suffix.lower() == '.zip':
                        yield from _iter_zip(path, max_member_bytes)
                    elif path.suffix.lower() in SUB_EXTS:
                        try:
                            if path.stat().st_size <= max_member_bytes:
                                yield path.suffix.lower(), path.read_bytes(), None, sha256(str(path).encode())
                        except OSError:
                            continue
        elif root.suffix.lower() == '.zip':
            yield from _iter_zip(root, max_member_bytes)
        elif root.suffix.lower() in SUB_EXTS:
            try:
                if root.stat().st_size <= max_member_bytes:
                    yield root.suffix.lower(), root.read_bytes(), None, sha256(str(root).encode())
            except OSError:
                continue


def _iter_zip(path: Path, max_member_bytes: int):
    try:
        archive_digest = sha256_path(path)
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                if info.is_dir() or Path(info.filename).suffix.lower() not in SUB_EXTS:
                    continue
                if info.flag_bits & 1 or info.file_size > max_member_bytes:
                    yield Path(info.filename).suffix.lower(), b'', archive_digest, sha256(info.filename.encode())
                    continue
                try:
                    data = archive.read(info)
                except (OSError, RuntimeError, zipfile.BadZipFile):
                    continue
                yield Path(info.filename).suffix.lower(), data, archive_digest, sha256(info.filename.encode())
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return


def scan_inputs(inputs: list[Path], report_out: Path, inventory_out: Path, *,
                manifest: Path | None = None, max_files: int | None = None,
                max_member_bytes: int = 128 * 1024 * 1024,
                include_text: bool = False, include_raw_code: bool = False) -> dict[str, Any]:
    expected, manifest_meta = _manifest_hashes([manifest]) if manifest else ({}, {})
    seen: set[str] = set()
    scanned_hashes: set[str] = set()
    inventory: dict[tuple[str, str, str], dict[str, Any]] = {}
    format_counts: Counter[str] = Counter()
    encoding_counts: Counter[str] = Counter()
    segment_counts: Counter[str] = Counter()
    segment_character_counts: Counter[str] = Counter()
    finding_counts: Counter[str] = Counter()
    disposition_counts: Counter[str] = Counter()
    report_out.parent.mkdir(parents=True, exist_ok=True)
    inventory_out.parent.mkdir(parents=True, exist_ok=True)
    report_tmp = report_out.with_suffix(report_out.suffix + '.tmp')
    inventory_tmp = inventory_out.with_suffix(inventory_out.suffix + '.tmp')
    compressed_report = report_out.suffix.lower() == '.gz'
    scanned = 0
    scan_started = time.monotonic()
    try:
        report_writer = gzip.open if compressed_report else open
        report_open_kwargs = ({'compresslevel': 1} if compressed_report else {})
        with report_writer(report_tmp, 'wt', encoding='utf-8', newline='\n', **report_open_kwargs) as report_stream:
            for ext, raw, archive_hash, member_hash in _iter_source_members(inputs, max_member_bytes):
                if not raw:
                    disposition_counts['oversized_encrypted_or_unreadable'] += 1
                    continue
                digest = sha256(raw)
                if expected and digest not in expected:
                    disposition_counts['not_in_manifest'] += 1
                    continue
                if digest in seen:
                    disposition_counts['duplicate_sha256'] += 1
                    continue
                if max_files is not None and scanned >= max_files:
                    disposition_counts['limit_not_scanned'] += 1
                    continue
                seen.add(digest)
                scanned_hashes.add(digest)
                scanned += 1
                encoding_hint = expected.get(digest, {}).get('encoding') if expected else None
                result = scan_bytes(raw, 'member' + ext, include_text=include_text,
                                    include_raw_code=include_raw_code,
                                    include_segment_hashes=False, include_public_findings=False,
                                    compact_spans=True, encoding_hint=encoding_hint)
                report = result['report']
                report['archive_sha256'] = archive_hash
                report['member_name_sha256'] = member_hash
                report_stream.write(json.dumps(_compact_report(report, result['_findings'], result['_text'],
                                                             include_raw_code=include_raw_code,
                                                             compact_segments=True),
                                             ensure_ascii=False, separators=(',', ':')) + '\n')
                fmt = report['format_detected']
                format_counts[fmt] += 1
                encoding_counts[report['encoding_detected']] += 1
                segment_counts.update(report['segment_counts'])
                segment_character_counts.update(report['segment_character_counts'])
                finding_counts.update(report['finding_counts'])
                disposition_counts['scanned'] += 1
                if scanned % 100 == 0:
                    print(f'scan progress: {scanned} files; elapsed={time.monotonic() - scan_started:.1f}s',
                          file=sys.stderr, flush=True)
                per_file_keys = set()
                for finding in result['_findings']:
                    inventory_scope = (finding['classification'] in {'identified_code', 'candidate_code'} or
                                       (finding['classification'] == 'visible_text_special' and
                                        finding['kind'] in {'encoded_text_entity', 'scc_encoded_caption_record'}))
                    if not inventory_scope:
                        continue
                    key = _inventory_key(fmt, finding, result['_text'])
                    item = inventory.get(key)
                    if item is None:
                        item = {
                            'type': 'signature', 'format_detected': key[0],
                            'classification': key[1], 'kind': key[2],
                            'canonical_pattern': key[3],
                            'representative_surface_sha256': sha256(result['_text'][finding['start']:finding['end']].encode('utf-8')),
                            'pattern_sha256': sha256(key[3].encode('utf-8')),
                            'occurrences': 0, 'files_seen': 0, 'sample_provenance': [],
                        }
                        inventory[key] = item
                    item['occurrences'] += 1
                    if key not in per_file_keys:
                        item['files_seen'] += 1
                        per_file_keys.add(key)
                    if len(item['sample_provenance']) < 5:
                        prov = {'file_sha256': digest, 'line': finding['line'],
                                'offset': finding['start'], 'source_archive_sha256': archive_hash}
                        if prov not in item['sample_provenance']:
                            item['sample_provenance'].append(prov)
                    if include_raw_code:
                        item['surface'] = result['_text'][finding['start']:finding['end']]
                if scanned % 500 == 0:
                    report_stream.flush()
                    print(f'[scan] {scanned} files; {time.monotonic() - scan_started:.0f}s elapsed', flush=True)

        missing = sorted(set(expected) - scanned_hashes) if expected else []
        status_counts = manifest_meta.get('accepted_status_counts', {})
        checked_rows = status_counts.get('CHECKED_LINE_BY_LINE', 0)
        source_hash_rows = status_counts.get('SOURCE_SHA256_RECONCILED', 0)
        if missing:
            coverage_status = 'incomplete'
        elif source_hash_rows and checked_rows:
            coverage_status = 'mixed_evidence_complete'
        elif source_hash_rows:
            coverage_status = 'source_index_complete'
        elif expected:
            coverage_status = 'manifest_complete'
        else:
            coverage_status = 'unverified_inputs'
        meta = {
            'type': 'meta', 'schema_version': 4,
            'manifest_sha256': sha256(manifest.read_bytes()) if manifest else None,
            'manifest_expected_hash_count': len(expected) if expected else None,
            'manifest_checked_count': checked_rows,
            'manifest_source_hash_reconciled_count': source_hash_rows,
            'manifest_status_counts': dict(sorted(status_counts.items())),
            'manifest_declared_checked_count': manifest_meta.get('checked_line_by_line_count'),
            'files_scanned': scanned, 'unique_source_hashes': len(scanned_hashes),
            'missing_manifest_hashes': len(missing),
            'missing_hash_samples': missing[:25],
            'format_counts': dict(sorted(format_counts.items())),
            'encoding_counts': dict(sorted(encoding_counts.items())),
            'segment_counts': dict(sorted(segment_counts.items())),
            'segment_character_counts': dict(sorted(segment_character_counts.items())),
            'finding_counts': dict(sorted(finding_counts.items())),
            'dispositions': dict(sorted(disposition_counts.items())),
            'unique_signatures': len(inventory),
            'inventory_semantics': 'normalized privacy-safe signatures keyed by format, class and kind; markup names retain lexical identity; exact locations remain in per-file span findings',
            'runtime_rule_promotion': 'none; observations and candidates only',
            'raw_text_included': include_text,
            'raw_code_surfaces_included': include_raw_code,
            'archive_paths_and_member_names_included': False,
            'coverage_status': coverage_status,
        }
        with inventory_tmp.open('w', encoding='utf-8', newline='\n') as inv_stream:
            inv_stream.write(json.dumps(meta, ensure_ascii=False) + '\n')
            for key in sorted(inventory):
                inv_stream.write(json.dumps(inventory[key], ensure_ascii=False) + '\n')
        report_meta = {'type': 'meta', **meta}
        if compressed_report:
            # A second gzip member appends final coverage metadata without
            # decompressing/recompressing the large per-file report.
            with gzip.open(report_tmp, 'at', encoding='utf-8', newline='\n', compresslevel=1) as final_stream:
                final_stream.write(json.dumps(report_meta, ensure_ascii=False, separators=(',', ':')) + '\n')
            report_tmp.replace(report_out)
        else:
            # Prepend metadata to an uncompressed report without holding it in memory.
            report_final_tmp = report_out.with_suffix(report_out.suffix + '.final.tmp')
            with report_final_tmp.open('w', encoding='utf-8', newline='\n') as final_stream:
                final_stream.write(json.dumps(report_meta, ensure_ascii=False) + '\n')
                with report_tmp.open('r', encoding='utf-8') as source_stream:
                    shutil.copyfileobj(source_stream, final_stream, length=1024 * 1024)
            report_final_tmp.replace(report_out)
        inventory_tmp.replace(inventory_out)
        return meta
    finally:
        for path in (report_tmp, inventory_tmp, report_out.with_suffix(report_out.suffix + '.final.tmp')):
            if path.exists():
                path.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('paths', nargs='+', type=Path, help='files, directories, or ZIP archives')
    parser.add_argument('--manifest', type=Path,
                        help='JSONL SHA-256 manifest (CHECKED_LINE_BY_LINE or SOURCE_SHA256_RECONCILED); missing hashes are reported')
    parser.add_argument('--report-out', '--out', dest='report_out', type=Path, required=True,
                        help='per-file JSONL with code/text offset partitions')
    parser.add_argument('--inventory-out', type=Path, required=True,
                        help='deduplicated code/candidate pattern JSONL')
    parser.add_argument('--max-files', type=int)
    parser.add_argument('--max-member-bytes', type=int, default=128 * 1024 * 1024)
    parser.add_argument('--include-text', action='store_true',
                        help='include raw text segments in private local reports')
    parser.add_argument('--include-raw-code', action='store_true',
                        help='include exact code/candidate surfaces in private inventory')
    args = parser.parse_args()
    if args.max_files is not None and args.max_files < 1:
        parser.error('--max-files must be positive')
    if args.max_member_bytes < 1:
        parser.error('--max-member-bytes must be positive')
    try:
        meta = scan_inputs(args.paths, args.report_out, args.inventory_out,
                           manifest=args.manifest, max_files=args.max_files,
                           max_member_bytes=args.max_member_bytes,
                           include_text=args.include_text, include_raw_code=args.include_raw_code)
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        parser.error(str(exc))
    print(f"FILES_SCANNED={meta['files_scanned']} SIGNATURES={meta['unique_signatures']} "
          f"MISSING_MANIFEST_HASHES={meta['missing_manifest_hashes']} "
          f"COVERAGE={meta.get('coverage_status', 'unverified_inputs')}")
    return 0 if meta.get('coverage_status') in {
        'manifest_complete', 'source_index_complete', 'mixed_evidence_complete', 'unverified_inputs'
    } else 2


if __name__ == '__main__':
    raise SystemExit(main())
