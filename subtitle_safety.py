"""Local, format-aware isolation of subtitle control syntax from translation text.

The model is given only TEXT fragments. Every other span stays in memory and is
reinserted in its original order. This is deliberately syntax-based: a new ASS
extension inside {...} or a new WebVTT tag inside <...> needs no tag dictionary
update. Malformed/ambiguous or timed drawing/karaoke cues fail closed.

This is not a renderer and cannot infer arbitrary undocumented syntax outside
these formats. Unsupported file formats must not be fed through it as plain text.
"""

from dataclasses import dataclass
import html
import re
import unicodedata
from typing import Optional, Sequence

from provider_guard import ProviderHalt
from subtitle_literals import (has_timing_arrow_like, match_editorial_reference,
                               match_url_literal)


_PLACEHOLDER = re.compile(r'__(?:[A-Za-z][A-Za-z0-9_]*|T\s*\d+)__|⟦SEP⟧|§§\d+§§|\[(?:SIGN|SONG|SPOILER|CONTEXT)\]')
_ENTITY = re.compile(r'&(?:#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9_-]*);')
_ASS_COLOR = re.compile(r'&H[0-9A-Fa-f]{2,8}&?', re.IGNORECASE)
# Consume only the two-character ASS escape. Adjacent letters remain dialogue (\\Nto),
# even when a scanner or catalogue previously emitted the whole run as one token.
_ASS_ESCAPE = re.compile(r'\\[Nnh]')
_KARAOKE = re.compile(r'\\(?:k(?:f|o)?|K|kt)(?=\d|\b)')
_DRAWING = re.compile(r'\\p\s*[1-9]\d*(?!\d)')
_INLINE_VTT_TIME = re.compile(r'(?:\d{2}:)?\d{2}:\d{2}\.\d{3}')
_CUE_TIME = re.compile(r'(?<!\d)(?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{2,3}(?!\d)')
_VECTOR = re.compile(r'^\s*[mnlbsp]\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?(?:\s|$)', re.IGNORECASE)
_TAG_NAME = re.compile(r'^/?[a-zA-Z][a-zA-Z0-9_.:-]*(?=$|\s|/)', re.ASCII)
_FILE_CONTROL = re.compile(r'(?im)^\s*(?:WEBVTT(?:\s|$)|\[(?:Script Info|Events|V4\+? Styles)\]|(?:Dialogue|Comment):\s)')


def _tag_end(source: str, start: int) -> int:
    """Find unquoted >; unlike <[^>]+>, handles HTML attributes containing >."""
    quote = ''
    for at in range(start + 1, len(source)):
        char = source[at]
        if quote:
            if char == quote:
                quote = ''
        elif char in ('"', "'"):
            quote = char
        elif char == '>':
            return at
        elif char == '<':
            return -1
    return -1


def _looks_like_tag(source: str, at: int) -> bool:
    following = source[at + 1:]
    return bool(re.match(r'(?:/?[a-zA-Z]|!--|[!?][a-zA-Z]|(?:\d{2}:)?\d{2}:\d{2}\.)', following))


@dataclass(frozen=True)
class ProtectedText:
    source: str
    # ('text', visible string) or ('opaque', exact source substring)
    parts: tuple[tuple[str, str], ...]
    reason: Optional[str] = None

    @property
    def chunks(self) -> tuple[str, ...]:
        """Only human-visible text, with local whitespace removed for the API."""
        return tuple(value.strip() for kind, value in self.parts
                     if kind == 'text' and any(c.isalpha() for c in value))

    def rebuild(self, translations: Sequence[str], *, escape_vtt: bool = False) -> str:
        """Restore locally, never trust a generated tag/placeholder from the model.

        On missing, extra, or technical-looking model output, keep the original
        cue rather than silently relocating a timing/style instruction.
        """
        if self.reason or len(translations) != len(self.chunks):
            return self.source
        translated = iter(translations)
        result = []
        for kind, value in self.parts:
            if kind == 'opaque' or not any(c.isalpha() for c in value):
                result.append(value)
                continue
            candidate = next(translated)
            if (not isinstance(candidate, str) or not candidate.strip() or
                    '\n' in candidate or '\r' in candidate):
                return self.source  # A model must not create physical cue rows.
            check = protect_inline(candidate)
            if check.reason or any(k == 'opaque' for k, _ in check.parts):
                return self.source
            if _CUE_TIME.search(candidate) or _VECTOR.match(candidate):
                return self.source
            if '-->' in candidate:  # WebVTT cue timing delimiter, never valid payload
                return self.source
            if candidate.strip() == value.strip():
                # A failed translation must not normalize/escape source content.
                result.append(value)
                continue
            content = candidate.strip()
            if escape_vtt:
                content = html.escape(content, quote=False).replace('>', '&gt;')
            leading = value[:len(value) - len(value.lstrip())]
            trailing = value[len(value.rstrip()):]
            result.append(leading + content + trailing)
        return ''.join(result)


def _protect_inline_impl(source: str, *, dialect: str = 'auto') -> ProtectedText:
    """Partition an ASS/SSA, SRT or WebVTT cue into text and opaque syntax.

    `auto` also recognizes existing pipeline markers (which are *not* sent to
    the model). For a malformed delimiter, an inline VTT timestamp, ASS karaoke,
    or an ASS vector drawing, `reason` is set and the entire cue is retained.
    """
    if dialect not in ('auto', 'ass', 'ssa', 'srt', 'vtt'):
        raise ValueError('Unsupported subtitle dialect: ' + dialect)
    from subtitle_syntax_registry import (automatic_marker_at, has_unregistered_marker_candidate,
                                           registered_markers)
    custom_markers = registered_markers(dialect)
    # Whole-file headers are only meaningful in auto mode. Within an explicit
    # cue payload, strings such as "Dialogue:", "WEBVTT", or "[Events]" may be
    # legitimate spoken/sign text and must not be mistaken for file metadata.
    if ((dialect == 'auto' and _FILE_CONTROL.search(source)) or
            '-->' in source and _CUE_TIME.search(source)):
        return ProtectedText(source, (), 'file-level metadata, not cue text')
    if dialect in ('auto', 'srt') and has_timing_arrow_like(source):
        return ProtectedText(source, (), 'timing-like control in cue payload')
    if '\n' in source or '\r' in source:
        return ProtectedText(source, (), 'physical newline in cue text')
    if _VECTOR.match(source):
        return ProtectedText(source, (), 'drawing without a valid text span')
    if has_unregistered_marker_candidate(source, custom_markers):
        return ProtectedText(source, (), 'unknown code-shaped marker')

    parts: list[tuple[str, str]] = []
    visible: list[str] = []

    def flush() -> None:
        if visible:
            parts.append(('text', ''.join(visible)))
            visible.clear()

    def opaque(value: str) -> None:
        flush()
        if parts and parts[-1][0] == 'opaque':
            parts[-1] = ('opaque', parts[-1][1] + value)
        else:
            parts.append(('opaque', value))

    index = 0
    while index < len(source):
        char = source[index]
        custom_marker = (next((marker for marker in custom_markers
                               if source.startswith(marker, index)), None)
                        if char in "[%⟦_{<$@" else None)
        if custom_marker:
            opaque(custom_marker)
            index += len(custom_marker)
            continue
        automatic_marker = (automatic_marker_at(source, index)
                            if char in "[%⟦_{<$@" else None)
        if automatic_marker:
            opaque(automatic_marker)
            index += len(automatic_marker)
            continue
        match = _PLACEHOLDER.match(source, index)
        if match:
            opaque(match.group())
            index = match.end()
            continue
        match = _CUE_TIME.match(source, index)
        if match:
            opaque(match.group())
            index = match.end()
            continue
        if char in 'wWhH':
            url = match_url_literal(source, index)
            if url:
                value, end = url
                opaque(value)
                index = end
                continue
        if char == '{':
            close = source.find('}', index + 1)
            if close == -1 or '{' in source[index + 1:close]:
                return ProtectedText(source, (), 'unbalanced ASS override block')
            block = source[index:close + 1]
            try:
                from subtitle_syntax_registry import record_ass_tag_candidates
                record_ass_tag_candidates(block)
            except Exception:
                pass  # Learning must never alter the fail-safe translation boundary.
            if _DRAWING.search(block):
                return ProtectedText(source, (), 'ASS drawing mode')
            if _KARAOKE.search(block):
                return ProtectedText(source, (), 'timed ASS karaoke')
            opaque(block)  # includes unknown extensions and translator comments
            index = close + 1
            continue
        if char == '}' and dialect in ('auto', 'ass', 'ssa'):
            return ProtectedText(source, (), 'unbalanced ASS override block')
        if char == '<':
            citation = match_editorial_reference(source, index)
            if citation is not None:
                opaque('<')
                visible.append(citation.group('title'))
                opaque(' ' + citation.group('reference') + '>')
                index = citation.end()
                continue
        if char == '<' and _looks_like_tag(source, index):
            if source.startswith('<!--', index):
                close = source.find('-->', index + 4)
                if close == -1:
                    return ProtectedText(source, (), 'unclosed comment')
                opaque(source[index:close + 3])
                index = close + 3
                continue
            close = _tag_end(source, index)
            if close == -1:
                return ProtectedText(source, (), 'unclosed or nested markup')
            inner = source[index + 1:close].strip()
            if _INLINE_VTT_TIME.fullmatch(inner):
                return ProtectedText(source, (), 'timed WebVTT cue')
            # WebVTT ruby annotation is a reading aid, not spoken dialogue.
            # Retain both its markup and phonetic contents locally.
            if re.match(r'^(?:rt|rp)(?:\s|$)', inner, re.IGNORECASE):
                ending = re.search(r'</(?:rt|rp)\s*>', source[close + 1:], re.IGNORECASE)
                if ending is None:
                    return ProtectedText(source, (), 'unclosed ruby annotation')
                last = close + 1 + ending.end()
                opaque(source[index:last])
                index = last
                continue
            if inner.startswith(('!', '?')) or _TAG_NAME.match(inner):
                # Do not interpret math (`x <b + 1 and y > 3`) as a tag.
                if re.search(r'\s[+*] ?\d', inner):
                    visible.append('<')
                    index += 1
                    continue
                opaque(source[index:close + 1])
                index = close + 1
                continue
            # Invalid but tag-shaped syntax must not leak to the model.
            return ProtectedText(source, (), 'unrecognized markup syntax')
        if char == '&':
            match = _ASS_COLOR.match(source, index) or _ENTITY.match(source, index)
            if match:
                if match.re is _ENTITY and html.unescape(match.group()).isalnum():
                    # An encoded letter belongs to speech, but preserving the
                    # original entity while translating it is ambiguous.
                    return ProtectedText(source, (), 'encoded dialogue character')
                opaque(match.group())
                index = match.end()
                continue
        if char == '\\':
            match = _ASS_ESCAPE.match(source, index)
            if match:
                opaque(match.group())
                index = match.end()
                continue
            # ASS tags are only well-defined *inside* {...}; an unbraced
            # vendor/control escape can have arbitrarily nested arguments.
            # Masking its name but forwarding its coordinates would be unsafe.
            return ProtectedText(source, (), 'unbraced or unknown ASS escape')
        if char in ('\u00a0', '\u202f', '\ufe0f') or unicodedata.category(char) in ('Cf', 'Cc', 'Zl', 'Zp'):
            if char not in '\r\n\t':
                opaque(char)
                index += 1
                continue
        visible.append(char)
        index += 1
    flush()
    words = tuple(value.strip() for kind, value in parts
                  if kind == 'text' and any(c.isalpha() for c in value))
    if any(_VECTOR.match(value) for value in words):
        return ProtectedText(source, (), 'vector drawing commands')
    if len(words) >= 4 and all(len(value) <= 2 for value in words):
        return ProtectedText(source, (), 'per-character typesetting')
    return ProtectedText(source, tuple(parts))


def protect_inline(source: str, *, dialect: str = 'auto') -> ProtectedText:
    """Apply format-aware protection and collect only token-shaped local candidates."""
    try:
        from subtitle_syntax_registry import record_candidate_markers
        record_candidate_markers(dialect, source)
    except Exception:
        pass  # Local learning must never block safe translation.
    result = _protect_inline_impl(source, dialect=dialect)
    if result.reason:
        try:
            from subtitle_syntax_registry import record_observation
            record_observation(dialect, result.reason)
        except Exception:
            # Learning/telemetry is optional; protection must remain fail-safe.
            pass
    return result


def translate_cues(translate_batch, sources: Sequence[str], *, dialect: str = 'ass',
                   max_chunks: int = 20, max_bytes: int = 1500) -> list[str]:
    """Translate subtitle cues through an opaque, locally verified boundary.

    `translate_batch` may be any provider or test double. It sees only visible
    fragments; count/type/content mistakes leave the affected cue unchanged.
    """
    sources = list(sources)
    protected = [protect_inline(text, dialect=dialect) for text in sources]
    slots = [(idx, part, chunk) for idx, item in enumerate(protected)
             if not item.reason and len(item.chunks) <= 24
             for part, chunk in enumerate(item.chunks)]
    answers: list[list[str | None]] = [[None] * len(item.chunks) for item in protected]
    batch: list[tuple[int, int, str]] = []
    batch_bytes = 0

    def submit() -> None:
        nonlocal batch, batch_bytes
        if not batch:
            return
        try:
            reply = translate_batch([chunk for _, _, chunk in batch])
        except ProviderHalt:
            raise  # Do not keep submitting chunks after an authorization/quota stop.
        except Exception:
            reply = None
        if isinstance(reply, list) and len(reply) == len(batch):
            for (cue, part, _), result in zip(batch, reply):
                answers[cue][part] = result
        batch = []
        batch_bytes = 0

    for slot in slots:
        length = len(slot[2].encode('utf-8'))
        if length > max_bytes:
            continue  # Preserve the cue rather than forward an unbounded line.
        if batch and (len(batch) >= max_chunks or batch_bytes + length > max_bytes):
            submit()
        batch.append(slot)
        batch_bytes += length
    submit()
    return [item.rebuild(answers[idx], escape_vtt=(dialect == 'vtt'))
            for idx, item in enumerate(protected)]


def is_per_character_typesetting(items: Sequence[ProtectedText]) -> bool:
    """Detect a short-letter caption spread over multiple physical rows.

    Individual rows may be safe on their own, so document adapters must apply
    this cue-level check before submitting any of their chunks to a provider.
    """
    chunks = [chunk.strip() for item in items for chunk in item.chunks]
    return len(chunks) >= 4 and all(len(chunk) <= 2 for chunk in chunks)


def control_spans(source: str) -> tuple[str, ...] | None:
    """Exact opaque sequence for a cue; None means malformed/unsafe syntax."""
    parsed = protect_inline(source, dialect='ass')
    if parsed.reason:
        return None
    return tuple(value for kind, value in parsed.parts if kind == 'opaque')


def same_control_spans(original: str, candidate: str) -> bool:
    """Conservative write-time check, including non-API cache/QA paths."""
    if '\n' in candidate or '\r' in candidate:
        return False  # ASS Text is one physical file row.
    before = protect_inline(original, dialect='ass')
    after = protect_inline(candidate, dialect='ass')
    if before.reason:
        return original == candidate
    if after.reason:
        return False
    orig = tuple(value for kind, value in before.parts if kind == 'opaque')
    result = tuple(value for kind, value in after.parts if kind == 'opaque')
    # The old layout splitter may add hard breaks to an otherwise plain cue.
    if not orig and result and all(span == r'\N' for span in result):
        return True
    if orig != result:
        return False
    # Correct token order is not sufficient: a cache/QA path might still move
    # all words from INSIDE an italic pair to the outside while keeping tags.
    if orig:
        src_slots = [bool(value.strip()) for kind, value in before.parts if kind == 'text']
        dst_slots = [bool(value.strip()) for kind, value in after.parts if kind == 'text']
        if src_slots != dst_slots:
            return False
    return True


def visible_text(source: str) -> str:
    """For *subtitle* context only; never use this to parse entire subtitle files."""
    protected = protect_inline(source)
    return ' '.join(protected.chunks) if not protected.reason else ''
