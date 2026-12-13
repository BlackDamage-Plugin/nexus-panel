"""Lossless same-format adapters for text subtitle formats.

SRT, WebVTT, SBV, MicroDVD/SubViewer, SAMI, LRC and TTML/DFXP each use strict
structure-specific routes. Source timing, metadata, inline syntax and document
layout remain local; unknown blocks/codes stay opaque or fail closed. Binary or
unimplemented formats never fall through to plain-text translation.
"""

from collections import Counter
import os
import re
import tempfile

from subtitle_safety import is_per_character_typesetting, protect_inline
from provider_guard import ProviderHalt, require_translator


# Treat CRLF as one newline; never split a block at a *single* CRLF.
_BLOCK_BREAK = re.compile(r'(?:\r\n|(?<!\r)\n|\r(?!\n)){2,}')
_SRT_TIME = r'\d{2,}:\d{2}:\d{2},\d{1,3}'
_VTT_TIME = r'(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}'
_SBV_TIME = r'\d{1,2}:\d{2}:\d{2}\.\d{3}'
_SRT_CUE = re.compile(r'^' + _SRT_TIME + r'[ \t]*-->[ \t]*' + _SRT_TIME + r'(?:[ \t]+[^\r\n]*)?$')
_VTT_CUE = re.compile(r'^' + _VTT_TIME + r'[ \t]*-->[ \t]*' + _VTT_TIME + r'(?:[ \t]+[^\r\n]*)?$')
_SBV_CUE = re.compile(r'^' + _SBV_TIME + r',[ \t]*' + _SBV_TIME + r'$')
_VTT_BLOCK = re.compile(r'^(?:NOTE|STYLE|REGION)(?:[ \t]|$)')


class SubtitleDocumentError(ValueError):
    """Unsupported encoding, format, or unsafe output target."""


def _read_document(path: str, dialect: str) -> tuple[str, str, bytes, bytes]:
    with open(path, 'rb') as file:
        data = file.read()
    if dialect == 'srt' and data.startswith(b'\xff\xfe'):
        encoding, bom = 'utf-16-le', b'\xff\xfe'
    elif dialect == 'srt' and data.startswith(b'\xfe\xff'):
        encoding, bom = 'utf-16-be', b'\xfe\xff'
    elif data.startswith(b'\xef\xbb\xbf'):
        encoding, bom = 'utf-8', b'\xef\xbb\xbf'
    else:
        encoding, bom = 'utf-8', b''
    try:
        text = data[len(bom):].decode(encoding)
    except UnicodeDecodeError as exc:
        if dialect not in ('srt', 'sub'):
            raise SubtitleDocumentError(f'{dialect.upper()} requires valid UTF-8') from exc
        # SRT has no official encoding. Prefer Turkish cp1254 for this app's
        # common legacy case, then accept cp1252 only when cp1254 is invalid
        # (for example, bytes 0x8E/0x9E). Ambiguous single-byte encodings cannot
        # be inferred here; unrepresentable output is upgraded to UTF-8 with BOM.
        try:
            encoding, bom = 'cp1254', b''
            text = data.decode(encoding)
        except UnicodeDecodeError:
            try:
                encoding, bom = 'cp1252', b''
                text = data.decode(encoding)
            except UnicodeDecodeError as cp_exc:
                raise SubtitleDocumentError('Unknown/ambiguous SRT encoding; input left untouched') from cp_exc
    return text, encoding, bom, data


def _blocks(text: str) -> list[list[str]]:
    """[block, exact blank-line separator], including last EOF block."""
    parts = []
    pos = 0
    for match in _BLOCK_BREAK.finditer(text):
        parts.append([text[pos:match.start()], match.group()])
        pos = match.end()
    parts.append([text[pos:], ''])
    return parts


def _physical_lines(block: str) -> list[str]:
    """Do not mistake Unicode line separators *inside text* for cue rows."""
    return [m.group() for m in re.finditer(r'.*?(?:\r\n|\n|\r|\Z)', block, re.DOTALL)
            if m.group()]


def _cue_payload(block: str, dialect: str) -> tuple[list[str], int] | None:
    lines = _physical_lines(block)
    if not lines:
        return None
    first = lines[0].rstrip('\r\n')
    if dialect == 'vtt' and (first.startswith('WEBVTT') or _VTT_BLOCK.match(first)):
        return None
    timing_re = {'vtt': _VTT_CUE, 'sbv': _SBV_CUE}.get(dialect, _SRT_CUE)
    # SBV has no separate cue identifier; other formats may have one.
    timing_idx = 0 if dialect == 'sbv' or timing_re.fullmatch(first) else 1
    if timing_idx >= len(lines):
        return None
    if dialect == 'srt' and timing_idx == 1 and not first.isdigit():
        return None
    if not timing_re.fullmatch(lines[timing_idx].rstrip('\r\n')):
        return None
    return lines, timing_idx + 1


def _translate_loose_srt_document(source_path: str, target_path: str, translator,
                                 text: str, encoding: str, bom: bytes, original_bytes: bytes,
                                 *, max_lines: int, max_bytes: int,
                                 require_translation: bool) -> dict | None:
    """Fallback for real-world SRTs with blank lines between every record row."""
    lines = _physical_lines(text)
    timing_indices = [idx for idx, line in enumerate(lines)
                      if _SRT_CUE.fullmatch(line.rstrip('\r\n'))]
    if not timing_indices:
        return None
    cue_rows: dict[int, list[tuple[int, str, object]]] = {}
    items = []
    locations = []
    skipped = 0
    reasons = Counter()
    cue_count = 0
    for cue_idx, timing_idx in enumerate(timing_indices):
        end = timing_indices[cue_idx + 1] if cue_idx + 1 < len(timing_indices) else len(lines)
        if cue_idx + 1 < len(timing_indices):
            prior = end - 1
            while prior > timing_idx and not lines[prior].strip():
                prior -= 1
            # If this is the conventional numeric cue ID, leave it and its
            # separators untouched rather than treating it as prior dialogue.
            if lines[prior].strip().isdigit():
                end = prior
        payload_rows = []
        for line_idx in range(timing_idx + 1, end):
            raw = lines[line_idx].rstrip('\r\n')
            if not raw.strip():
                continue
            payload_rows.append((line_idx, raw, protect_inline(raw, dialect='srt')))
        if not payload_rows:
            continue
        cue_count += 1
        unsafe = [item.reason for _, _, item in payload_rows if item.reason]
        if unsafe:
            skipped += 1
            reasons.update(unsafe)
            continue
        if is_per_character_typesetting([item for _, _, item in payload_rows]):
            skipped += 1
            reasons['per-character typesetting across cue rows'] += 1
            continue
        cue_rows[cue_idx] = payload_rows
        for line_idx, _, item in payload_rows:
            items.append(item)
            locations.append((cue_idx, line_idx))
    if cue_count == 0:
        return None
    outputs, result = _translate_protected_items(items, translator,
                                                 max_lines=max_lines, max_bytes=max_bytes)
    reasons.update(result['reasons'])
    answer_by_location = dict(zip(locations, outputs))
    translated = 0
    for cue_idx, rows in cue_rows.items():
        replacements = [(line_idx, raw, answer_by_location[(cue_idx, line_idx)])
                        for line_idx, raw, _ in rows]
        if any(item.chunks and output == raw
               for (_, raw, item), (_, _, output) in zip(rows, replacements)):
            skipped += 1
            reasons['unsafe or incomplete model output'] += 1
            continue
        if any(output != raw for _, raw, output in replacements):
            translated += 1
            for line_idx, _, output in replacements:
                newline = lines[line_idx][len(lines[line_idx].rstrip('\r\n')):]
                lines[line_idx] = output + newline
    stats = {'cues': cue_count, 'translated': translated, 'skipped': skipped,
             'reasons': dict(reasons)}
    if require_translation and translated == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No safe cue translation; output untouched')
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      ''.join(lines), encoding, bom, stats)


def translate_document(source_path: str, target_path: str, translator, *,
                       max_lines: int = 20, max_bytes: int = 1500,
                       require_translation: bool = False,
                       _allow_sub_srt: bool = False,
                       _allow_sub_vtt: bool = False) -> dict:
    """Translate SRT/WebVTT/SBV text; keep everything else byte-for-byte if possible.

    `translator.translate_batch()` receives only visible text fragments. If it
    cannot return the right count or invents markup, those cues retain source
    text. Unrecognized blocks never reach it. A VTT translation is escaped,
    while the original markup/entities remain byte-identical.
    """
    if max_lines < 1 or max_bytes < 1:
        raise ValueError('Batch limits must be positive')
    require_translator(translator)
    source_ext = os.path.splitext(source_path)[1].lower()
    target_ext = os.path.splitext(target_path)[1].lower()
    sub_alias = source_ext == '.sub' and (_allow_sub_srt or _allow_sub_vtt)
    if (source_ext not in ('.srt', '.vtt', '.sbv') and not sub_alias) or source_ext != target_ext:
        raise SubtitleDocumentError('Same-format SRT/VTT/SBV output required')
    # Same-path output is permitted: read fully first, then write atomically.
    dialect = ('vtt' if _allow_sub_vtt else 'srt') if sub_alias else source_ext[1:]
    text, encoding, bom, original_bytes = _read_document(source_path, dialect)
    if (dialect == 'vtt' and not _allow_sub_vtt and
            not re.match(r'^WEBVTT(?:[ \t]|\r|\n|$)', text)):
        raise SubtitleDocumentError('Missing WebVTT file signature')
    if dialect == 'srt' and text.startswith('WEBVTT'):
        raise SubtitleDocumentError('WebVTT file has .srt extension')
    blocks = _blocks(text)
    stats = {'cues': 0, 'translated': 0, 'skipped': 0, 'reasons': Counter()}
    # (block index, line index, protection, original newline, slot indices)
    cue_lines = []
    cue_group_blocks = {}
    pending: list[tuple[int, int, int, str]] = []

    def queue_cue(block_idx, prepared):
        if not prepared:
            return
        stats['cues'] += 1
        reasons = [protected.reason for _, protected, _ in prepared if protected.reason]
        if reasons:
            stats['skipped'] += 1
            stats['reasons'][reasons[0]] += 1
            return
        if dialect == 'srt' and is_per_character_typesetting(
                [protected for _, protected, _ in prepared]):
            stats['skipped'] += 1
            stats['reasons']['per-character typesetting across cue rows'] += 1
            return
        cue_group = len(cue_group_blocks)
        cue_group_blocks[cue_group] = block_idx
        for line_idx, protected, newline in prepared:
            cue_lines.append((block_idx, line_idx, protected, newline, cue_group))
            for part_idx, chunk in enumerate(protected.chunks):
                pending.append((len(cue_lines) - 1, part_idx, len(chunk.encode('utf-8')), chunk))

    for block_idx, (block, _) in enumerate(blocks):
        if dialect == 'srt':
            block_lines = _physical_lines(block)
            timing_rows = [idx for idx, line in enumerate(block_lines)
                           if _SRT_CUE.fullmatch(line.rstrip('\r\n'))]
            if len(timing_rows) > 1:
                # Split merged cues inside this source block. Other blocks that
                # have no timing row remain opaque and are never attached to a
                # neighboring cue merely because loose recovery is active.
                for timing_pos, timing_idx in enumerate(timing_rows):
                    next_timing = (timing_rows[timing_pos + 1]
                                   if timing_pos + 1 < len(timing_rows)
                                   else len(block_lines))
                    payload_end = next_timing
                    if (next_timing < len(block_lines) and
                            block_lines[next_timing - 1].rstrip('\r\n').strip().isdigit()):
                        payload_end -= 1  # Numeric ID belongs to the next cue.
                    prepared = []
                    for line_idx in range(timing_idx + 1, payload_end):
                        raw = block_lines[line_idx].rstrip('\r\n')
                        newline = block_lines[line_idx][len(raw):]
                        prepared.append((line_idx, protect_inline(raw, dialect='srt'), newline))
                    queue_cue(block_idx, prepared)
                continue
        parsed = _cue_payload(block, dialect)
        if parsed is None:
            continue  # Header, NOTE/STYLE/REGION, malformed cue or custom block.
        lines, payload_at = parsed
        if payload_at >= len(lines):
            continue
        prepared = []
        for line_idx in range(payload_at, len(lines)):
            raw = lines[line_idx].rstrip('\r\n')
            newline = lines[line_idx][len(raw):]
            protected = protect_inline(raw, dialect='srt' if dialect == 'sbv' else dialect)
            prepared.append((line_idx, protected, newline))
        queue_cue(block_idx, prepared)

    if dialect == 'srt' and stats['cues'] == 0:
        loose = _translate_loose_srt_document(
            source_path, target_path, translator, text, encoding, bom, original_bytes,
            max_lines=max_lines, max_bytes=max_bytes,
            require_translation=require_translation,
        )
        if loose is not None:
            return loose
        raise SubtitleDocumentError('No valid SubRip cues; input untouched')
    if dialect == 'sbv' and stats['cues'] == 0:
        raise SubtitleDocumentError('No valid SBV cues; input untouched')
    answers: list[list[str | None]] = [[None] * len(p.chunks)
                                       for _, _, p, _, _ in cue_lines]
    # Bound both line count and bytes; never rely on a model to return a full file.
    batch = []
    batch_size = 0

    def send_batch() -> None:
        nonlocal batch, batch_size
        if not batch:
            return
        rows = [row[3] for row in batch]
        try:
            translated = translator.translate_batch(rows)
        except ProviderHalt:
            raise  # A provider denial is not an incomplete cue response.
        except Exception:
            translated = None
        if isinstance(translated, list) and len(translated) == len(rows):
            for (line_slot, part_slot, _, _), result in zip(batch, translated):
                answers[line_slot][part_slot] = result
        # Otherwise these cues fail closed (original retained by rebuild).
        batch = []
        batch_size = 0

    for entry in pending:
        if entry[2] > max_bytes:
            stats['reasons']['oversize dialogue fragment'] += 1
            continue  # Never send a fragment exceeding the configured bound.
        if batch and (len(batch) >= max_lines or batch_size + entry[2] > max_bytes):
            send_batch()
        batch.append(entry)
        batch_size += entry[2]
    send_batch()

    updated = [_physical_lines(block[0]) for block in blocks]
    cue_updates: dict[int, list[tuple[int, int, str]]] = {}
    rejected_cues = set()
    for slot, (block_idx, line_idx, protected, newline, cue_group) in enumerate(cue_lines):
        rebuilt = protected.rebuild(answers[slot], escape_vtt=(dialect == 'vtt'))
        if protected.chunks and any(answer is None for answer in answers[slot]):
            rejected_cues.add(cue_group)
        if rebuilt != protected.source:
            cue_updates.setdefault(cue_group, []).append(
                (block_idx, line_idx, rebuilt + newline))
        elif any(answer is not None and answer != source for answer, source
                 in zip(answers[slot], protected.chunks)):
            # Rebuild declined generated syntax; do not publish half a cue.
            rejected_cues.add(cue_group)
    modified_cues = set()
    for cue_group, updates in cue_updates.items():
        if cue_group in rejected_cues:
            continue
        for block_idx, line_idx, content in updates:
            updated[block_idx][line_idx] = content
        modified_cues.add(cue_group)
    stats['translated'] = len(modified_cues)
    stats['reasons']['unsafe or incomplete model output'] += len(rejected_cues)
    stats['skipped'] += max(0, stats['cues'] - stats['translated'] - stats['skipped'])
    if require_translation and pending and not stats['translated']:
        raise SubtitleDocumentError('No safe cue translation; fail-safe left the output untouched')

    # A batch adapter might have swallowed a stop signal; protect the atomic
    # publication boundary even when require_translation=False.
    require_translator(translator)
    result_text = ''.join(''.join(lines) + blocks[idx][1] for idx, lines in enumerate(updated))
    try:
        result_bytes = bom + result_text.encode(encoding)
    except UnicodeEncodeError:
        # e.g. a Turkish ı cannot be represented in an old Western codepage.
        result_bytes = b'\xef\xbb\xbf' + result_text.encode('utf-8')
        stats['reasons']['upgraded source encoding to UTF-8'] += 1
    # Atomic replace: errors must never leave a half-written translation.
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, suffix='.tmp', delete=False) as file:
            tmp = file.name
            file.write(result_bytes)
        # A user/editor may update the source while the provider is responding.
        # Never replace those newer bytes with an obsolete snapshot.
        with open(source_path, 'rb') as file:
            if file.read() != original_bytes:
                raise SubtitleDocumentError('Source changed during translation; output untouched')
        os.replace(tmp, target_path)
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return stats


# Corpus-supported legacy text formats. These adapters intentionally preserve
# the document and translate only structurally identified dialogue payloads.
_MICRODVD_RECORD = re.compile(r'^\{(\d+)\}\{(\d+)\}(.*)$')
_MICRODVD_FPS = re.compile(r'^\s*\d{1,3}(?:\.\d+)?\s*$')
_SUBVIEWER_TIME = re.compile(
    r'^\s*\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*,\s*'
    r'\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*$'
)
_SUBVIEWER_BREAK = re.compile(r'\[(?:br|br\s*/?)\]', re.IGNORECASE)
_SAMI_ROOT = re.compile(r'<\s*SAMI(?:\s|>)', re.IGNORECASE)
_SAMI_SYNC = re.compile(r'<\s*SYNC\b', re.IGNORECASE)
_SAMI_P = re.compile(r'<\s*P\b', re.IGNORECASE)


def _protect_microdvd_payload(payload: str):
    """Build a normal protection map while treating MicroDVD `|` as syntax."""
    from subtitle_safety import ProtectedText
    parts: list[tuple[str, str]] = []
    for idx, segment in enumerate(payload.split('|')):
        if idx:
            parts.append(('opaque', '|'))
        protected = protect_inline(segment, dialect='srt')
        if protected.reason:
            return ProtectedText(payload, (), protected.reason)
        parts.extend(protected.parts)
    # Match protect_inline's cue-level conservatism for short per-character
    # typesetting: the individual segments are already checked independently.
    return ProtectedText(payload, tuple(parts))


def _translate_protected_items(items, translator, *, max_lines=20, max_bytes=1500,
                              escape_vtt=False):
    """Translate ordered ProtectedText items, retaining originals on any error."""
    if max_lines < 1 or max_bytes < 1:
        raise ValueError('Batch limits must be positive')
    require_translator(translator)
    answers: list[list[str | None]] = [[None] * len(item.chunks) for item in items]
    slots: list[tuple[int, int, str, int]] = []
    reasons = Counter()
    for item_idx, item in enumerate(items):
        if item.reason:
            reasons[item.reason] += 1
            continue
        for part_idx, chunk in enumerate(item.chunks):
            size = len(chunk.encode('utf-8'))
            if size > max_bytes:
                reasons['oversize dialogue fragment'] += 1
                continue
            slots.append((item_idx, part_idx, chunk, size))

    batch = []
    batch_size = 0
    batch_number = 0
    skipped_cues = sum(1 for item in items if item.reason)
    print(f"[NEXUS] Protect tamamlandı: cues={len(items)} text_fragments={len(slots)} "
          f"skipped_cues={skipped_cues}; kontrol span'ları provider'a gönderilmez.")

    def submit():
        nonlocal batch, batch_size, batch_number
        if not batch:
            return
        batch_number += 1
        print(f"[NEXUS] Provider batch {batch_number}: {len(batch)} güvenli metin parçası, "
              f"{batch_size} UTF-8 byte.")
        try:
            result = translator.translate_batch([row[2] for row in batch])
        except ProviderHalt:
            raise
        except Exception:
            result = None
        if isinstance(result, list) and len(result) == len(batch) and all(
                isinstance(value, str) for value in result):
            for (item_idx, part_idx, _, _), value in zip(batch, result):
                answers[item_idx][part_idx] = value
        else:
            reasons['provider response mismatch'] += 1
        batch = []
        batch_size = 0

    for slot in slots:
        if batch and (len(batch) >= max_lines or batch_size + slot[3] > max_bytes):
            submit()
        batch.append(slot)
        batch_size += slot[3]
    submit()
    print("[NEXUS] Rebuild: provider yanıtları kaynak metin span'larına yerleştiriliyor; kontrol span'ları korunuyor.")
    rebuilt = [item.rebuild(answers[idx], escape_vtt=escape_vtt)
               for idx, item in enumerate(items)]
    changed = sum(1 for item, output in zip(items, rebuilt)
                  if not item.reason and output != item.source)
    return rebuilt, {'translated': changed, 'reasons': reasons}


def _write_document_atomically(source_path: str, target_path: str, original_bytes: bytes,
                               text: str, encoding: str, bom: bytes, stats: dict) -> dict:
    try:
        output = bom + text.encode(encoding)
    except UnicodeEncodeError:
        output = b'\xef\xbb\xbf' + text.encode('utf-8')
        stats['reasons']['upgraded source encoding to UTF-8'] += 1
    parent = os.path.dirname(os.path.abspath(target_path))
    os.makedirs(parent, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, suffix='.tmp', delete=False) as file:
            tmp = file.name
            file.write(output)
        with open(source_path, 'rb') as file:
            if file.read() != original_bytes:
                raise SubtitleDocumentError('Source changed during translation; output untouched')
        os.replace(tmp, target_path)
        print("[NEXUS] Atomik yazım tamamlandı; kaynak snapshot değişmedi.")
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)
    return stats


_LRC_LEADING_TIMES = re.compile(r'^(?P<times>(?:\s*\[(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?\])+)(?P<body>.*)$')
_LRC_METADATA = re.compile(r'^\s*\[[A-Za-z][A-Za-z0-9_-]*:[^\]\r\n]*\]\s*$')
_LRC_INLINE_TIMESTAMP = re.compile(r'<(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?>')


def _protect_lrc_payload(source: str):
    """Preserve enhanced-LRC per-syllable timing while translating lyric text."""
    from subtitle_safety import ProtectedText, protect_inline
    parts = []
    pos = 0
    for match in _LRC_INLINE_TIMESTAMP.finditer(source):
        fragment = protect_inline(source[pos:match.start()], dialect='srt')
        if fragment.reason:
            return ProtectedText(source, (), fragment.reason)
        parts.extend(fragment.parts)
        parts.append(('opaque', match.group()))
        pos = match.end()
    fragment = protect_inline(source[pos:], dialect='srt')
    if fragment.reason:
        return ProtectedText(source, (), fragment.reason)
    parts.extend(fragment.parts)
    return ProtectedText(source, tuple(parts))


def _translate_lrc_family_document(source_path: str, target_path: str, translator, *,
                                   expected_extension: str,
                                   require_enhanced: bool,
                                   max_lines: int = 20, max_bytes: int = 1500,
                                   require_translation: bool = False) -> dict:
    """Shared lossless implementation for timestamped LRC-family formats."""
    if os.path.splitext(source_path)[1].lower() != expected_extension or \
            os.path.splitext(target_path)[1].lower() != expected_extension:
        raise SubtitleDocumentError(f'Same-format {expected_extension} output required')
    if max_lines < 1 or max_bytes < 1:
        raise ValueError('Batch limits must be positive')
    require_translator(translator)
    text, encoding, bom, original_bytes = _read_document(source_path, 'lrc')
    from subtitle_safety import ProtectedText
    lines = _physical_lines(text)
    rows = []
    items = []
    for line_idx, line in enumerate(lines):
        raw = line.rstrip('\r\n')
        newline = line[len(raw):]
        if not raw.strip() or _LRC_METADATA.fullmatch(raw):
            continue
        match = _LRC_LEADING_TIMES.fullmatch(raw)
        if not match or not match.group('body').strip():
            continue  # Unknown syntax or untimed text remains untouched.
        prefix, body = match.group('times'), match.group('body')
        protected = _protect_lrc_payload(body)
        rows.append((line_idx, prefix, body, newline, protected))
        items.append(protected)
    if not rows:
        raise SubtitleDocumentError('No timestamped LRC lyric lines; input untouched')
    if require_enhanced:
        if not any(_LRC_INLINE_TIMESTAMP.search(body) for _, _, body, _, _ in rows):
            raise SubtitleDocumentError(
                'No enhanced word timestamps found in .elrc; input untouched')
        # Word timestamps bind karaoke timing to source-language word spans.
        # Translating each span independently loses sentence context and target-
        # language alignment. Until a validated target-language aligner exists,
        # preserve the source and fail before any provider request.
        raise SubtitleDocumentError(
            'Enhanced LRC word-level alignment is not translation-safe yet; input untouched')

    outputs, result = _translate_protected_items(
        items, translator, max_lines=max_lines, max_bytes=max_bytes)
    updated = list(lines)
    translated = skipped = 0
    reasons = Counter(result['reasons'])
    for (line_idx, prefix, body, newline, protected), output in zip(rows, outputs):
        if protected.reason:
            skipped += 1
            reasons[protected.reason] += 1
            continue
        if protected.chunks and output == body:
            skipped += 1
            reasons['unsafe, incomplete, or unchanged model output'] += 1
            continue
        if output != body:
            translated += 1
            updated[line_idx] = prefix + output + newline
    stats = {'cues': len(rows), 'translated': translated, 'skipped': skipped,
             'reasons': dict(reasons)}
    if require_translation and translated == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No safe LRC lyric translation; output untouched')
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      ''.join(updated), encoding, bom, stats)


def translate_lrc_document(source_path: str, target_path: str, translator, *,
                           max_lines: int = 20, max_bytes: int = 1500,
                           require_translation: bool = False) -> dict:
    """Translate timestamped LRC lyrics while preserving timing/metadata."""
    return _translate_lrc_family_document(
        source_path, target_path, translator, expected_extension='.lrc',
        require_enhanced=False, max_lines=max_lines, max_bytes=max_bytes,
        require_translation=require_translation,
    )


def translate_elrc_document(source_path: str, target_path: str, translator, *,
                            max_lines: int = 20, max_bytes: int = 1500,
                            require_translation: bool = False) -> dict:
    """Translate enhanced-LRC lyrics while preserving line/word timestamps."""
    return _translate_lrc_family_document(
        source_path, target_path, translator, expected_extension='.elrc',
        require_enhanced=True, max_lines=max_lines, max_bytes=max_bytes,
        require_translation=require_translation,
    )


_TTML_P = re.compile(
    r'(?P<open><(?P<prefix>[A-Za-z_][\w.-]*:)?p\b(?P<attrs>[^>]*)>)'
    r'(?P<body>.*?)'
    r'(?P<close></(?:[A-Za-z_][\w.-]*:)?p\s*>)', re.DOTALL,
)
_TTML_TIME_ATTR = re.compile(r'(?:^|\s)(?:begin|end|dur)\s*=', re.IGNORECASE)
_YTT_P = re.compile(
    r'(?P<open><(?P<prefix>[A-Za-z_][\w.-]*:)?p\b(?P<attrs>[^>]*)>)'
    r'(?P<body>.*?)'
    r'(?P<close></(?:[A-Za-z_][\w.-]*:)?p\s*>)', re.DOTALL,
)
_YTT_START = re.compile(r'(?:^|\s)t\s*=\s*(["\'])(\d+)\1', re.IGNORECASE)
_TTML_NAMESPACES = frozenset({
    'http://www.w3.org/ns/ttml',
    'http://www.w3.org/2006/10/ttaf1',
    'http://www.w3.org/2006/04/ttaf1',
})


def translate_ttml_document(source_path: str, target_path: str, translator, *,
                            max_lines: int = 20, max_bytes: int = 1500,
                            require_translation: bool = False) -> dict:
    """Translate timed TTML/DFXP paragraphs while preserving source XML lexically.

    XML is parsed only for well-formedness after rejecting DTD/entity
    declarations. The original bytes are never serialized by an XML library;
    only text inside explicitly timed ``p`` elements can change.
    """
    source_ext = os.path.splitext(source_path)[1].lower()
    target_ext = os.path.splitext(target_path)[1].lower()
    if source_ext not in ('.ttml', '.dfxp', '.xml') or source_ext != target_ext:
        raise SubtitleDocumentError('Same-format .ttml/.dfxp/.xml output required')
    if max_lines < 1 or max_bytes < 1:
        raise ValueError('Batch limits must be positive')
    require_translator(translator)
    text, encoding, bom, original_bytes = _read_document(source_path, 'ttml')
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.IGNORECASE):
        raise SubtitleDocumentError('TTML DTD/entity declarations are not accepted')
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(text)
    except Exception as exc:
        raise SubtitleDocumentError('Malformed TTML/XML document; input untouched') from exc
    root_tag = root.tag if isinstance(root.tag, str) else ''
    if root_tag.startswith('{') and '}' in root_tag:
        root_namespace, root_local = root_tag[1:].split('}', 1)
    else:
        root_namespace, root_local = '', root_tag
    if root_local.lower() != 'tt':
        raise SubtitleDocumentError('TTML input must have a <tt> root; input untouched')
    if root_namespace and root_namespace not in _TTML_NAMESPACES:
        raise SubtitleDocumentError('Unrecognized TTML namespace; input untouched')
    if source_ext == '.xml' and root_namespace not in _TTML_NAMESPACES:
        raise SubtitleDocumentError('Generic .xml is accepted only with a recognized TTML namespace')

    if '<![CDATA[' in text:
        raise SubtitleDocumentError('TTML CDATA payloads are not translated; input untouched')
    # XML comments and processing instructions are not subtitle cues. Mask them
    # without changing offsets; use those spans only to read source text below.
    masked = re.sub(r'<!--.*?-->|<\?.*?\?>',
                    lambda match: ''.join('\n' if char == '\n' else '\r' if char == '\r' else ' '
                                           for char in match.group()),
                    text, flags=re.DOTALL)
    matches = [match for match in _TTML_P.finditer(masked)
               if _TTML_TIME_ATTR.search(match.group('attrs'))]
    if not matches:
        raise SubtitleDocumentError('No explicitly timed TTML paragraphs; input untouched')
    from subtitle_safety import protect_inline
    items = [protect_inline(text[match.start('body'):match.end('body')], dialect='srt')
             for match in matches]
    outputs, result = _translate_protected_items(
        items, translator, max_lines=max_lines, max_bytes=max_bytes, escape_vtt=True)
    replacements = []
    translated = skipped = 0
    reasons = Counter(result['reasons'])
    for match, item, output in zip(matches, items, outputs):
        if item.reason:
            skipped += 1
            reasons[item.reason] += 1
            continue
        if item.chunks and output == item.source:
            skipped += 1
            reasons['unsafe, incomplete, or unchanged model output'] += 1
            continue
        if output != item.source:
            # The shared protection helper already escaped generated XML text
            # and restored opaque original markup/entities in their positions.
            replacements.append((match.start('body'), match.end('body'), output))
            translated += 1
    stats = {'cues': len(matches), 'translated': translated, 'skipped': skipped,
             'reasons': dict(reasons)}
    if require_translation and translated == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No safe TTML translation; output untouched')
    updated = text
    for start, end, value in reversed(replacements):
        updated = updated[:start] + value + updated[end:]
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      updated, encoding, bom, stats)


def translate_ytt_document(source_path: str, target_path: str, translator, *,
                           max_lines: int = 20, max_bytes: int = 1500,
                           require_translation: bool = False) -> dict:
    """Translate plain-text YouTube TimedText cues, preserving XML and timing.

    This deliberately supports only a strict ``<timedtext><body><p t=...>``
    subset. Timed ``<s>`` spans, malformed XML, unknown roots, DTDs, and other
    ambiguous structures remain untouched by raising before any provider call.
    All XML serialization is lexical: the original document is never rewritten
    by an XML library.
    """
    source_ext = os.path.splitext(source_path)[1].lower()
    target_ext = os.path.splitext(target_path)[1].lower()
    if source_ext != '.ytt' or target_ext != '.ytt':
        raise SubtitleDocumentError('Same-format .ytt output required')
    if max_lines < 1 or max_bytes < 1:
        raise ValueError('Batch limits must be positive')
    require_translator(translator)
    text, encoding, bom, original_bytes = _read_document(source_path, 'ytt')
    if re.search(r'<!\s*(?:DOCTYPE|ENTITY)\b', text, re.IGNORECASE):
        raise SubtitleDocumentError('YTT DTD/entity declarations are not accepted')
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(text)
    except Exception as exc:
        raise SubtitleDocumentError('Malformed YTT/XML document; input untouched') from exc

    def local_name(tag):
        if not isinstance(tag, str):
            return ''
        return tag.rsplit('}', 1)[-1].split(':')[-1].lower()

    if local_name(root.tag) != 'timedtext':
        raise SubtitleDocumentError('YTT input must have a <timedtext> root; input untouched')
    body = next((node for node in root.iter() if local_name(node.tag) == 'body'), None)
    if body is None:
        raise SubtitleDocumentError('YTT document has no <body>; input untouched')
    timed_paragraphs = [node for node in body.iter()
                        if local_name(node.tag) == 'p' and
                        any(key.rsplit('}', 1)[-1].lower() == 't'
                            for key in node.attrib)]
    if not timed_paragraphs:
        raise SubtitleDocumentError('YTT document has no timed <p> cues; input untouched')
    for paragraph in timed_paragraphs:
        attrs = {key.rsplit('}', 1)[-1].lower(): value
                 for key, value in paragraph.attrib.items()}
        if not attrs.get('t', '').isdigit() or ('d' in attrs and not attrs['d'].isdigit()):
            raise SubtitleDocumentError('Malformed YTT cue timing; input untouched')

    if '<![CDATA[' in text:
        raise SubtitleDocumentError('YTT CDATA payloads are not translated; input untouched')
    masked = re.sub(r'<!--.*?-->|<\?.*?\?>',
                    lambda match: ''.join('\n' if char == '\n' else '\r' if char == '\r' else ' '
                                           for char in match.group()),
                    text, flags=re.DOTALL)
    matches = [match for match in _YTT_P.finditer(masked)
               if _YTT_START.search(match.group('attrs'))]
    if len(matches) != len(timed_paragraphs):
        raise SubtitleDocumentError('YTT cue structure is not losslessly isolatable; input untouched')

    from subtitle_safety import protect_inline
    items = []
    for match in matches:
        body_text = text[match.start('body'):match.end('body')]
        # YTT <s> segments can carry word timing; do not flatten or translate
        # them without a dedicated timing-aware rebuilder.
        if re.search(r'<\s*/?s(?:\s|>)', body_text, re.IGNORECASE):
            from subtitle_safety import ProtectedText
            items.append(ProtectedText(body_text, (), 'timed YTT span'))
        else:
            items.append(protect_inline(body_text, dialect='srt'))
    outputs, result = _translate_protected_items(
        items, translator, max_lines=max_lines, max_bytes=max_bytes, escape_vtt=True)
    replacements = []
    translated = skipped = 0
    reasons = Counter(result['reasons'])
    for match, item, output in zip(matches, items, outputs):
        if item.reason:
            skipped += 1
            reasons[item.reason] += 1
            continue
        if item.chunks and output == item.source:
            skipped += 1
            reasons['unsafe, incomplete, or unchanged model output'] += 1
            continue
        if output != item.source:
            replacements.append((match.start('body'), match.end('body'), output))
            translated += 1
    stats = {'cues': len(matches), 'translated': translated, 'skipped': skipped,
             'reasons': dict(reasons)}
    if require_translation and translated == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No safe YTT translation; output untouched')
    updated = text
    for start, end, value in reversed(replacements):
        updated = updated[:start] + value + updated[end:]
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      updated, encoding, bom, stats)


def translate_microdvd_document(source_path: str, target_path: str, translator, *,
                                max_lines: int = 20, max_bytes: int = 1500,
                                require_translation: bool = False) -> dict:
    """Losslessly translate text-based MicroDVD `.sub`; binary VobSub fails closed."""
    if os.path.splitext(source_path)[1].lower() != '.sub' or \
            os.path.splitext(target_path)[1].lower() != '.sub':
        raise SubtitleDocumentError('Same-format MicroDVD .sub output required')
    text, encoding, bom, original_bytes = _read_document(source_path, 'srt')
    if '\x00' in text:
        raise SubtitleDocumentError('Binary VobSub is not a text MicroDVD file; input untouched')
    from subtitle_safety import ProtectedText
    lines = re.findall(r'.*?(?:\r\n|\n|\r|\Z)', text, re.DOTALL)
    lines = [line for line in lines if line]
    parsed: list[tuple[int, str, str]] = []
    items = []
    for line_idx, line in enumerate(lines):
        body = line.rstrip('\r\n')
        newline = line[len(body):]
        match = _MICRODVD_RECORD.fullmatch(body)
        if not match:
            continue  # Preserve malformed/editor metadata lines, never guess.
        start, end, payload = int(match.group(1)), int(match.group(2)), match.group(3)
        if start == end == 1 and _MICRODVD_FPS.fullmatch(payload):
            continue  # Standard optional FPS header, not dialogue.
        if end < start:
            continue
        parsed.append((line_idx, payload, newline))
        items.append(_protect_microdvd_payload(payload))
    if not parsed:
        raise SubtitleDocumentError('No valid MicroDVD subtitle records; input untouched')
    outputs, result = _translate_protected_items(items, translator, max_lines=max_lines,
                                                 max_bytes=max_bytes)
    stats = {'cues': len(parsed), 'translated': result['translated'],
             'skipped': sum(1 for item in items if item.reason), 'reasons': result['reasons']}
    if require_translation and stats['translated'] == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No MicroDVD cue was safely translated; output untouched')
    for (line_idx, _, newline), output in zip(parsed, outputs):
        match = _MICRODVD_RECORD.fullmatch(lines[line_idx].rstrip('\r\n'))
        lines[line_idx] = '{' + match.group(1) + '}{' + match.group(2) + '}' + output + newline
    stats['reasons'] = dict(stats['reasons'])
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      ''.join(lines), encoding, bom, stats)


def _protect_subviewer_payload(payload: str):
    """Keep SubViewer2's literal [br] line-break tokens out of translation."""
    from subtitle_safety import ProtectedText
    parts: list[tuple[str, str]] = []
    cursor = 0
    for match in _SUBVIEWER_BREAK.finditer(payload):
        if match.start() > cursor:
            protected = protect_inline(payload[cursor:match.start()], dialect='srt')
            if protected.reason:
                return ProtectedText(payload, (), protected.reason)
            parts.extend(protected.parts)
        parts.append(('opaque', match.group()))
        cursor = match.end()
    if cursor < len(payload):
        protected = protect_inline(payload[cursor:], dialect='srt')
        if protected.reason:
            return ProtectedText(payload, (), protected.reason)
        parts.extend(protected.parts)
    return ProtectedText(payload, tuple(parts))


def translate_subviewer2_document(source_path: str, target_path: str, translator, *,
                                  max_lines: int = 20, max_bytes: int = 1500,
                                  require_translation: bool = False) -> dict:
    """Losslessly translate SubViewer 2 `.sub`, preserving headers/time ranges."""
    if os.path.splitext(source_path)[1].lower() != '.sub' or \
            os.path.splitext(target_path)[1].lower() != '.sub':
        raise SubtitleDocumentError('Same-format SubViewer .sub output required')
    text, encoding, bom, original_bytes = _read_document(source_path, 'srt')
    if '[INFORMATION]' not in text.upper() or '[SUBTITLE]' not in text.upper():
        raise SubtitleDocumentError('Not a SubViewer 2 document; input untouched')
    blocks = _blocks(text)
    cue_rows: dict[int, list[tuple[int, str, object]]] = {}
    items = []
    item_locations: list[tuple[int, int]] = []
    reasons = Counter()
    cue_count = 0
    skipped_cues = 0
    for block_idx, (block, _) in enumerate(blocks):
        lines = _physical_lines(block)
        time_idx = next((idx for idx, line in enumerate(lines)
                         if _SUBVIEWER_TIME.fullmatch(line.rstrip('\r\n'))), None)
        if time_idx is None:
            continue  # Header, style declarations, or unknown blocks remain exact.
        payload_lines = []
        for line_idx in range(time_idx + 1, len(lines)):
            raw = lines[line_idx].rstrip('\r\n')
            if not raw:
                continue
            payload_lines.append((line_idx, raw, _protect_subviewer_payload(raw)))
        if not payload_lines:
            continue
        cue_count += 1
        unsafe = [item.reason for _, _, item in payload_lines if item.reason]
        if unsafe:
            skipped_cues += 1
            reasons.update(unsafe)
            continue  # A cue is atomic: never translate only some of its rows.
        cue_rows[block_idx] = payload_lines
        for line_idx, _, item in payload_lines:
            items.append(item)
            item_locations.append((block_idx, line_idx))
    if cue_count == 0:
        raise SubtitleDocumentError('No valid SubViewer 2 subtitle cues; input untouched')
    outputs, result = _translate_protected_items(items, translator, max_lines=max_lines,
                                                 max_bytes=max_bytes)
    reasons.update(result['reasons'])
    output_by_location = dict(zip(item_locations, outputs))
    updated = []
    translated_cues = 0
    for block_idx, (block, separator) in enumerate(blocks):
        lines = _physical_lines(block)
        rows = cue_rows.get(block_idx, [])
        replacements = [(line_idx, raw, output_by_location[(block_idx, line_idx)])
                        for line_idx, raw, _ in rows]
        # If any dialogue row failed to rebuild safely, retain the complete cue.
        if replacements and any(item.chunks and output == raw
                                for (_, raw, item), (_, _, output) in zip(rows, replacements)):
            replacements = []
            skipped_cues += 1
            reasons['unsafe or incomplete model output'] += 1
        elif replacements and any(output != raw for _, raw, output in replacements):
            translated_cues += 1
            for line_idx, _, output in replacements:
                raw_line = lines[line_idx]
                newline = raw_line[len(raw_line.rstrip('\r\n')):]
                lines[line_idx] = output + newline
        updated.append(''.join(lines) + separator)
    stats = {'cues': cue_count, 'translated': translated_cues,
             'skipped': skipped_cues, 'reasons': dict(reasons)}
    if require_translation and stats['translated'] == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No SubViewer cue was safely translated; output untouched')
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      ''.join(updated), encoding, bom, stats)

def _scan_sami(text: str):
    """Return exact tokens and text-node positions; fail closed on broken tags."""
    tokens: list[tuple[str, str, bool]] = []  # kind, value, translatable
    i = 0
    in_body = False
    in_p = False
    has_sync = False
    has_root = bool(_SAMI_ROOT.search(text))
    while i < len(text):
        if text.startswith('<!--', i):
            end = text.find('-->', i + 4)
            if end < 0:
                return None
            tokens.append(('markup', text[i:end + 3], False))
            i = end + 3
            continue
        if text[i] == '<' and not re.match(r'(?:/?[A-Za-z!/?])', text[i + 1:i + 2]):
            # A literal less-than sign (e.g. "x < 3") is text, not markup.
            tokens.append(('text', '<', bool(in_body and in_p)))
            i += 1
            continue
        if text[i] == '<' and re.match(r'(?:/?[A-Za-z!/?])', text[i + 1:i + 2]):
            quote = ''
            end = -1
            for j in range(i + 1, len(text)):
                ch = text[j]
                if quote:
                    if ch == quote:
                        quote = ''
                elif ch in ('"', "'"):
                    quote = ch
                elif ch == '>':
                    end = j
                    break
                elif ch == '<':
                    return None
            if end < 0:
                return None
            raw = text[i:end + 1]
            match = re.match(r'<\s*(/?)\s*([A-Za-z][A-Za-z0-9:-]*)', raw)
            if match:
                closing, name = bool(match.group(1)), match.group(2).upper()
                if name == 'BODY':
                    in_body = not closing
                    if closing:
                        in_p = False
                elif name == 'SYNC' and not closing:
                    has_sync = True
                    # SAMI implicitly closes an open P at the next cue.
                    in_p = False
                elif name == 'P':
                    in_p = not closing
                elif name in ('HEAD', 'STYLE', 'SCRIPT') and not closing:
                    in_p = False
            tokens.append(('markup', raw, False))
            i = end + 1
            continue
        next_tag = text.find('<', i)
        if next_tag < 0:
            next_tag = len(text)
        # Newlines remain exact; protect/translate each physical payload row.
        raw_text = text[i:next_tag]
        if in_body and in_p:
            for fragment in re.split(r'(\r\n|\r|\n)', raw_text):
                if fragment in ('\r\n', '\r', '\n'):
                    tokens.append(('text', fragment, False))
                elif fragment:
                    tokens.append(('text', fragment, True))
        else:
            tokens.append(('text', raw_text, False))
        i = next_tag
    if not has_root or not has_sync or not _SAMI_P.search(text):
        return None
    return tokens


def translate_sami_document(source_path: str, target_path: str, translator, *,
                            max_lines: int = 20, max_bytes: int = 1500,
                            require_translation: bool = False) -> dict:
    """Losslessly translate SAMI `.smi` dialogue nodes, retaining all HTML exactly."""
    source_ext = os.path.splitext(source_path)[1].lower()
    target_ext = os.path.splitext(target_path)[1].lower()
    if source_ext not in ('.smi', '.sami') or source_ext != target_ext:
        raise SubtitleDocumentError('Same-format SAMI .smi/.sami output required')
    text, encoding, bom, original_bytes = _read_document(source_path, 'srt')
    tokens = _scan_sami(text)
    if tokens is None:
        raise SubtitleDocumentError('Not a structurally valid SAMI document; input untouched')
    translatable_positions = [idx for idx, (kind, value, eligible) in enumerate(tokens)
                              if kind == 'text' and eligible]
    items = [protect_inline(tokens[idx][1], dialect='srt') for idx in translatable_positions]
    outputs, result = _translate_protected_items(items, translator, max_lines=max_lines,
                                                 max_bytes=max_bytes)
    stats = {'cues': len(items), 'translated': result['translated'],
             'skipped': sum(1 for item in items if item.reason), 'reasons': result['reasons']}
    if require_translation and stats['translated'] == 0 and any(item.chunks for item in items):
        raise SubtitleDocumentError('No SAMI cue was safely translated; output untouched')
    for idx, output in zip(translatable_positions, outputs):
        tokens[idx] = (tokens[idx][0], output, tokens[idx][2])
    stats['reasons'] = dict(stats['reasons'])
    return _write_document_atomically(source_path, target_path, original_bytes,
                                      ''.join(value for _, value, _ in tokens),
                                      encoding, bom, stats)


def translate_sub_document(source_path: str, target_path: str, translator, *,
                           max_lines: int = 20, max_bytes: int = 1500,
                           require_translation: bool = False) -> dict:
    """Detect corpus `.sub` variants and dispatch to a strict same-format adapter.

    The real corpus contains MicroDVD, SubViewer 2, and SRT payloads mislabeled
    as `.sub`. Unknown/binary/VobSub inputs are never guessed or sent to AI.
    """
    if os.path.splitext(source_path)[1].lower() != '.sub' or \
            os.path.splitext(target_path)[1].lower() != '.sub':
        raise SubtitleDocumentError('Same-format .sub output required')
    text, _, _, _ = _read_document(source_path, 'srt')
    common = {'max_lines': max_lines, 'max_bytes': max_bytes,
              'require_translation': require_translation}
    if '[INFORMATION]' in text.upper() and '[SUBTITLE]' in text.upper():
        return translate_subviewer2_document(source_path, target_path, translator, **common)
    if any(_MICRODVD_RECORD.fullmatch(line.rstrip('\r\n'))
           for line in _physical_lines(text)[:20]):
        return translate_microdvd_document(source_path, target_path, translator, **common)
    if any(_cue_payload(block, 'vtt') is not None for block, _ in _blocks(text)):
        return translate_document(source_path, target_path, translator,
                                  _allow_sub_vtt=True, **common)
    if any(_cue_payload(block, 'srt') is not None for block, _ in _blocks(text)):
        return translate_document(source_path, target_path, translator,
                                  _allow_sub_srt=True, **common)
    raise SubtitleDocumentError('Unrecognized .sub type (not MicroDVD, SubViewer2, or SRT); input untouched')

# Runtime/document adapters are declared once so scanners and dispatchers can
# compare discovered files to real, implemented routes.
DOCUMENT_ADAPTERS = {
    '.srt': translate_document,
    '.vtt': translate_document,
    '.sbv': translate_document,
    '.sub': translate_sub_document,
    '.smi': translate_sami_document,
    '.sami': translate_sami_document,
    '.lrc': translate_lrc_document,
    '.elrc': translate_elrc_document,
    '.ttml': translate_ttml_document,
    '.ytt': translate_ytt_document,
    '.dfxp': translate_ttml_document,
    '.xml': translate_ttml_document,
}
