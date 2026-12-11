"""Lossless *same-format* SRT/WebVTT subtitle translation adapter.

The parser keeps each source block, cue identifier, timing/settings, NOTE/STYLE/
REGION block, BOM and line ending verbatim. Only cue payload fragments are sent
for translation. Unknown blocks or malformed cues are copied, not guessed.
Cross-format conversion is NOT lossless; this module deliberately cannot do it.
"""

from collections import Counter
import os
import re
import tempfile

from subtitle_safety import protect_inline
from provider_guard import ProviderHalt, require_translator


# Treat CRLF as one newline; never split a block at a *single* CRLF.
_BLOCK_BREAK = re.compile(r'(?:\r\n|(?<!\r)\n|\r(?!\n)){2,}')
_SRT_TIME = r'\d{2,}:\d{2}:\d{2},\d{1,3}'
_VTT_TIME = r'(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}'
_SRT_CUE = re.compile(r'^' + _SRT_TIME + r'[ \t]*-->[ \t]*' + _SRT_TIME + r'(?:[ \t]+[^\r\n]*)?$')
_VTT_CUE = re.compile(r'^' + _VTT_TIME + r'[ \t]*-->[ \t]*' + _VTT_TIME + r'(?:[ \t]+[^\r\n]*)?$')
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
        if dialect != 'srt':
            raise SubtitleDocumentError('WebVTT requires valid UTF-8') from exc
        # SRT has no official encoding. cp1254 is common for Turkish Windows
        # subtitles; unrepresentable output is upgraded to UTF-8 with BOM.
        try:
            encoding, bom = 'cp1254', b''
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
    timing_re = _VTT_CUE if dialect == 'vtt' else _SRT_CUE
    # The optional identifier / SRT index is a separate *first* line.
    timing_idx = 0 if timing_re.fullmatch(first) else 1
    if timing_idx >= len(lines):
        return None
    if dialect == 'srt' and timing_idx == 1 and not first.isdigit():
        return None
    if not timing_re.fullmatch(lines[timing_idx].rstrip('\r\n')):
        return None
    return lines, timing_idx + 1


def translate_document(source_path: str, target_path: str, translator, *,
                       max_lines: int = 20, max_bytes: int = 1500,
                       require_translation: bool = False) -> dict:
    """Translate SRT/VTT text; keep everything else byte-for-byte if possible.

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
    if source_ext not in ('.srt', '.vtt') or source_ext != target_ext:
        raise SubtitleDocumentError('Same-format .srt/.vtt output required')
    # Same-path output is permitted: read fully first, then write atomically.
    dialect = source_ext[1:]
    text, encoding, bom, original_bytes = _read_document(source_path, dialect)
    if dialect == 'vtt' and not re.match(r'^WEBVTT(?:[ \t]|\r|\n|$)', text):
        raise SubtitleDocumentError('Missing WebVTT file signature')
    if dialect == 'srt' and text.startswith('WEBVTT'):
        raise SubtitleDocumentError('WebVTT file has .srt extension')
    blocks = _blocks(text)
    stats = {'cues': 0, 'translated': 0, 'skipped': 0, 'reasons': Counter()}
    # (block index, line index, protection, original newline, slot indices)
    cue_lines = []
    pending: list[tuple[int, int, int, str]] = []

    for block_idx, (block, _) in enumerate(blocks):
        parsed = _cue_payload(block, dialect)
        if parsed is None:
            continue  # Header, NOTE/STYLE/REGION, malformed cue or custom block.
        lines, payload_at = parsed
        if payload_at >= len(lines):
            continue
        stats['cues'] += 1
        prepared = []
        reason = None
        for line_idx in range(payload_at, len(lines)):
            raw = lines[line_idx].rstrip('\r\n')
            newline = lines[line_idx][len(raw):]
            protected = protect_inline(raw, dialect=dialect)
            if protected.reason:
                reason = protected.reason
            prepared.append((line_idx, protected, newline))
        if reason:
            stats['skipped'] += 1
            stats['reasons'][reason] += 1
            continue  # Skip the entire cue, not half of a styled/timed cue.
        for line_idx, protected, newline in prepared:
            cue_lines.append((block_idx, line_idx, protected, newline))
            for part_idx, chunk in enumerate(protected.chunks):
                pending.append((len(cue_lines) - 1, part_idx, len(chunk.encode('utf-8')), chunk))

    if dialect == 'srt' and stats['cues'] == 0:
        raise SubtitleDocumentError('No valid SubRip cues; input untouched')
    answers: list[list[str | None]] = [[None] * len(p.chunks) for _, _, p, _ in cue_lines]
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
    cue_updates: dict[int, list[tuple[int, str]]] = {}
    rejected_cues = set()
    for slot, (block_idx, line_idx, protected, newline) in enumerate(cue_lines):
        rebuilt = protected.rebuild(answers[slot], escape_vtt=(dialect == 'vtt'))
        if protected.chunks and any(answer is None for answer in answers[slot]):
            rejected_cues.add(block_idx)
        if rebuilt != protected.source:
            cue_updates.setdefault(block_idx, []).append((line_idx, rebuilt + newline))
        elif any(answer is not None and answer != source for answer, source
                 in zip(answers[slot], protected.chunks)):
            # Rebuild declined generated syntax; do not publish half a cue.
            rejected_cues.add(block_idx)
    modified_blocks = set()
    for block_idx, updates in cue_updates.items():
        if block_idx in rejected_cues:
            continue
        for line_idx, content in updates:
            updated[block_idx][line_idx] = content
        modified_blocks.add(block_idx)
    stats['translated'] = len(modified_blocks)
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
