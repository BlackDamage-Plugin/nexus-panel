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
import os
import re
import sys
import unicodedata
from typing import Optional, Sequence

from provider_guard import ProviderHalt

_ROUTER_INSTANCE = None
_PER_CHAR_COMMENT_RE = re.compile(r'\{\*[^{}]*\}')


def _get_protection_router():
    """Lazy-load the unified 299K-verified SubtitleProtectionRouter + telemetry."""
    global _ROUTER_INSTANCE
    if _ROUTER_INSTANCE is None:
        from subtitle_protection_router import SubtitleProtectionRouter
        in_test = bool(os.environ.get("PYTEST_CURRENT_TEST")) or ("unittest" in sys.modules)
        telemetry_on = (not in_test) and (os.environ.get("NEXUS_TELEMETRY", "1") != "0")
        _ROUTER_INSTANCE = SubtitleProtectionRouter(
            tolerant_ass_restore=True,
            telemetry_enabled=telemetry_on,
        )
    return _ROUTER_INSTANCE


def _dialect_to_ext(dialect: str) -> str:
    d = (dialect or 'ass').strip().lower().lstrip('.')
    if d in ('auto', ''):
        return '.ass'
    return f'.{d}'


def _collapse_per_char_ass_comments(source: str) -> Optional[str]:
    """Collapse libass-ignored `{*...}` per-letter comment markers so lyrics/signs can translate.

    Fansubs often emit `{\\fad(280,0)...}w{*\\frz360.891}h{*\\frz360.783}a{*\\frz360.674}t`
    where `{*...}` is an ASS comment ignored by libass/VSFilter. Removing those
    comment markers preserves the real leading override block while exposing the
    full sentence for single-shot translation & dedup broadcast.
    """
    if '{*' not in source:
        return None
    collapsed = _PER_CHAR_COMMENT_RE.sub('', source)
    if collapsed == source:
        return None
    return collapsed


_PLACEHOLDER = re.compile(r'__(?:[A-Za-z][A-Za-z0-9_]*|T\s*\d+)__|⟦SEP⟧|§§\d+§§|\[(?:SIGN|SONG|SPOILER|CONTEXT)\]')
_ENTITY = re.compile(r'&(?:#[xX][0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9_-]*);')
_ASS_COLOR = re.compile(r'&H[0-9A-Fa-f]{2,8}&?', re.IGNORECASE)
# Consume only the two-character ASS escape. Adjacent letters remain dialogue (\\Nto),
# even when a scanner or catalogue previously emitted the whole run as one token.
_ASS_ESCAPE = re.compile(r'\\[Nnh]')
_KARAOKE = re.compile(r'\\(?:k(?:f|o)?|K|kt)(?=\d|\b)|\\ytkt(?:Fade|Glitch)?(?=\b|\()')
_YT_RUBY = re.compile(r'\\ytruby(?:[28])?(?=\b|\s|\()')
_YT_RUBY_SPAN = re.compile(r'\[([^/\[\]\r\n]+)/([^/\[\]\r\n]+)\]')
_DRAWING = re.compile(r'\\p\s*[1-9]\d*(?!\d)')
_INLINE_VTT_TIME = re.compile(r'(?:\d{2}:)?\d{2}:\d{2}\.\d{3}')
_CUE_TIME = re.compile(r'(?<!\d)(?:\d{1,3}:)?\d{2}:\d{2}[.,]\d{2,3}(?!\d)')
_VECTOR = re.compile(r'^\s*[mnlbsp]\s+[-+]?\d+(?:\.\d+)?\s+[-+]?\d+(?:\.\d+)?(?:\s|$)', re.IGNORECASE)
_TAG_NAME = re.compile(r'^/?[a-zA-Z][a-zA-Z0-9_.:-]*(?=$|\s|/)', re.ASCII)
_SRT_FONT_ATTRIBUTE = re.compile(
    r'\s*(color|face|size)\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s"\'=<>`]+)',
    re.IGNORECASE)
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
        rebuilt = ''.join(result)
        if _YT_RUBY.search(self.source):
            source_controls = tuple(value for kind, value in self.parts if kind == 'opaque')
            checked = _protect_inline_impl(rebuilt, dialect='ass')
            if (checked.reason or tuple(value for kind, value in checked.parts
                                        if kind == 'opaque') != source_controls):
                return self.source  # A model must not create, drop, or reorder ruby spans.
        return rebuilt


def _protect_inline_impl(source: str, *, dialect: str = 'auto') -> ProtectedText:
    """Partition an ASS/SSA, SRT or WebVTT cue into text and opaque syntax.

    `auto` also recognizes existing pipeline markers (which are *not* sent to
    the model); `xml` is a text-node boundary mode for structured XML adapters.
    For malformed delimiters, inline VTT timestamps, ASS karaoke, or ASS vector
    drawing, `reason` is set and the entire payload is retained.
    """
    if dialect not in ('auto', 'ass', 'ssa', 'srt', 'vtt', 'xml'):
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
    if '\n' in source or '\r' in source:
        return ProtectedText(source, (), 'physical newline in cue text')
    if _VECTOR.match(source):
        return ProtectedText(source, (), 'drawing without a valid text span')
    if has_unregistered_marker_candidate(source, custom_markers):
        return ProtectedText(source, (), 'unknown code-shaped marker')

    parts: list[tuple[str, str]] = []
    visible: list[str] = []
    markup_stack: list[str] = []
    markup_void_elements = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img',
                            'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}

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
    ruby_enabled = False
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
        if char == '{':
            close = source.find('}', index + 1)
            if close == -1 or '{' in source[index + 1:close]:
                return ProtectedText(source, (), 'unbalanced ASS override block')
            block = source[index:close + 1]
            if _DRAWING.search(block):
                return ProtectedText(source, (), 'ASS drawing mode')
            if _KARAOKE.search(block):
                return ProtectedText(source, (), 'timed ASS karaoke')
            if _YT_RUBY.search(block):
                ruby_enabled = True
            opaque(block)  # includes unknown extensions and translator comments
            index = close + 1
            continue
        if char == '}' and dialect in ('auto', 'ass', 'ssa'):
            return ProtectedText(source, (), 'unbalanced ASS override block')
        if char == '[' and ruby_enabled:
            ruby_span = _YT_RUBY_SPAN.match(source, index)
            if ruby_span is None:
                return ProtectedText(source, (), 'malformed ASS ruby annotation')
            opaque(ruby_span.group())
            index = ruby_span.end()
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
            # Preserve legacy auto-mode shielding for WebVTT ruby annotations;
            # explicit SRT/VTT mode validates their containers and tag grammar below.
            if (dialect not in ('srt', 'vtt') and
                    re.match(r'^(?:rt|rp)(?:\s|$)', inner, re.IGNORECASE)):
                ending = re.search(r'</(?:rt|rp)\s*>', source[close + 1:], re.IGNORECASE)
                if ending is None:
                    return ProtectedText(source, (), 'unclosed ruby annotation')
                last = close + 1 + ending.end()
                opaque(source[index:last])
                index = last
                continue
            tag_match = _TAG_NAME.match(inner)
            if inner.startswith(('!', '?')) or tag_match:
                # Do not interpret math (`x <b + 1 and y > 3`) as a tag.
                if re.search(r'\s[+*] ?\d', inner):
                    visible.append('<')
                    index += 1
                    continue
                if dialect in ('srt', 'vtt') and tag_match and not inner.startswith(('!', '?')):
                    lexical_name = tag_match.group().lower()
                    closing_tag = lexical_name.startswith('/')
                    tag_name = lexical_name.lstrip('/')
                    rest = inner[tag_match.end():].strip()
                    self_closing = rest.endswith('/')
                    if self_closing:
                        rest = rest[:-1].rstrip()
                    # Only passive tags with format-specific grammars are
                    # eligible for automatic translation; unknown names and
                    # attributes are ambiguous candidates and fail closed.
                    allowed = {'a', 'b', 'br', 'c', 'em', 'font', 'i', 'lang',
                               'ruby', 'rp', 'rt', 's', 'small', 'span', 'strong',
                               'sub', 'sup', 'u', 'v'}
                    if tag_name.startswith('c.'):
                        if (closing_tag or not re.fullmatch(
                                r'c(?:\.[A-Za-z0-9_-]+)+', tag_name)):
                            return ProtectedText(source, (), 'unknown markup tag')
                        tag_name = 'c'
                        attributes_ok = not rest
                    elif dialect == 'vtt' and not closing_tag and '.' in tag_name:
                        base = tag_name.split('.', 1)[0]
                        if base not in {'i', 'b', 'u', 'ruby', 'rt', 'rp'} or not re.fullmatch(
                                r'[A-Za-z]+(?:\.[A-Za-z0-9_-]+)+', tag_name):
                            return ProtectedText(source, (), 'unknown markup tag')
                        tag_name = base
                        attributes_ok = not rest
                    elif tag_name in {'v', 'lang'} and not closing_tag:
                        # WebVTT voice/language tags carry plain-text
                        # annotations, not HTML attributes.
                        attributes_ok = bool(rest) and not any(
                            char in rest for char in '<>"\'`=')
                    elif dialect == 'srt' and tag_name == 'font' and not closing_tag:
                        attributes_ok = True
                        seen_attributes = set()
                        attr_pos = 0
                        while attr_pos < len(rest):
                            attribute = _SRT_FONT_ATTRIBUTE.match(rest, attr_pos)
                            if attribute is None or attribute.group(1).lower() in seen_attributes:
                                attributes_ok = False
                                break
                            seen_attributes.add(attribute.group(1).lower())
                            attr_pos = attribute.end()
                    else:
                        attributes_ok = not rest
                    if tag_name not in allowed:
                        return ProtectedText(source, (), 'unknown markup tag')
                    if (not attributes_ok or (closing_tag and self_closing) or
                            (self_closing and tag_name not in markup_void_elements)):
                        return ProtectedText(source, (), 'invalid markup attributes')
                    if tag_name in {'rt', 'rp'} and not closing_tag:
                        if 'ruby' not in markup_stack:
                            return ProtectedText(source, (), 'ruby annotation outside ruby container')
                        ending = re.search(r'</' + tag_name + r'\s*>',
                                           source[close + 1:], re.IGNORECASE)
                        if ending is None:
                            return ProtectedText(source, (), 'unclosed ruby annotation')
                        last = close + 1 + ending.end()
                        opaque(source[index:last])
                        index = last
                        continue
                    # WebVTT class tags open as <c.class-name> and close as </c>.
                    self_closing = self_closing or tag_name in markup_void_elements
                    if closing_tag:
                        if not markup_stack or markup_stack[-1] != tag_name:
                            return ProtectedText(source, (), 'mismatched markup nesting')
                        markup_stack.pop()
                    elif not self_closing:
                        markup_stack.append(tag_name)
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
    if dialect in ('srt', 'vtt') and markup_stack:
        return ProtectedText(source, (), 'unclosed markup container')
    words = tuple(value.strip() for kind, value in parts
                  if kind == 'text' and any(c.isalpha() for c in value))
    if any(_VECTOR.match(value) for value in words):
        return ProtectedText(source, (), 'vector drawing commands')
    if len(words) >= 4 and all(len(value) <= 2 for value in words):
        return ProtectedText(source, (), 'per-character typesetting')
    return ProtectedText(source, tuple(parts))


def protect_inline(source: str, *, dialect: str = 'auto') -> ProtectedText:
    """Apply format-aware protection, unified 299K-verified router telemetry, and local learning."""
    try:
        from subtitle_syntax_registry import record_candidate_markers
        record_candidate_markers(dialect, source)
    except Exception:
        pass  # Local learning must never block safe translation.
    result = _protect_inline_impl(source, dialect=dialect)

    # Rescue ASS per-character `{*...}` comment gradients (e.g. w{*\frz360.891}h{*\frz...}at)
    # by collapsing libass-ignored `{*...}` comment markers while keeping all real overrides.
    if dialect in ('ass', 'ssa', 'auto') and '{*' in source:
        has_multi_star = len(_PER_CHAR_COMMENT_RE.findall(source)) >= 2
        if result.reason == 'per-character typesetting' or has_multi_star:
            collapsed = _collapse_per_char_ass_comments(source)
            if collapsed is not None:
                rescued = _protect_inline_impl(collapsed, dialect=dialect)
                if not rescued.reason and rescued.chunks:
                    result = rescued

    # Live unknown-syntax telemetry via SubtitleProtectionRouter (Cloudflare Worker -> GitHub Issue)
    try:
        router = _get_protection_router()
        ext = _dialect_to_ext(dialect)
        if not result.reason and result.chunks:
            router.telemetry.inspect_and_report(' '.join(result.chunks), ext)
    except Exception:
        pass

    if result.reason:
        try:
            from subtitle_syntax_registry import record_observation
            record_observation(dialect, result.reason)
        except Exception:
            # Learning/telemetry is optional; protection must remain fail-safe.
            pass
    return result


def translate_cues(translate_batch, sources: Sequence[str], *, dialect: str = 'ass',
                   max_chunks: int = 20, max_bytes: int = 1500,
                   whole_sentence_inline: bool = False) -> list[str]:
    """Translate subtitle cues through an opaque, locally verified boundary.

    Uses deduplication across identical visible chunks (e.g. 36-layer \\clip
    gradients or 134-frame animated OP signs) so each unique phrase is translated
    once and broadcast identically to every layer while preserving each layer's
    exact styling/geometry tags.

    For ASS/SSA cues:
    - Per-character color/rotation gradients are detected via
      ``ass_gradient_interpolator``, translated as one clean phrase, and
      smoothly re-interpolated across the translated Turkish characters.
    - When ``whole_sentence_inline=True``, mid-sentence inline styles
      (e.g. ``{\\i1}Kirito{\\i0}-kun``) are masked via
      ``ass_inline_span_translator`` so the AI sees the complete sentence in
      natural Turkish word order instead of disconnected fragments.
    """
    sources = list(sources)
    protected = [protect_inline(text, dialect=dialect) for text in sources]

    # Special ASS mechanics pre-detection (gradient + optional whole-sentence inline span)
    _grad_map: dict[int, Any] = {}
    _inline_map: dict[int, Any] = {}
    if dialect in ('ass', 'ssa'):
        try:
            from ass_gradient_interpolator import detect_per_char_gradient as _det_grad
        except Exception:
            _det_grad = None
        try:
            from ass_inline_span_translator import prepare_whole_sentence as _prep_inline
        except Exception:
            _prep_inline = None

        for idx, (src, item) in enumerate(zip(sources, protected)):
            # 1. Per-character gradient (e.g. {\c&H...&}H{\c&H...&}e...)
            # Note: protect_inline intentionally flags these as 'per-character typesetting',
            # so we rescue them here when ass_gradient_interpolator detects a clean ramp!
            if _det_grad is not None and (not item.reason or item.reason == 'per-character typesetting'):
                try:
                    _g = _det_grad(src)
                    if _g is not None and _g.clean_text and any(c.isalpha() for c in _g.clean_text):
                        _grad_map[idx] = _g
                        continue
                except Exception:
                    pass
            if item.reason:
                continue
            # 2. Whole-sentence mid-inline style (when enabled by live pipeline)
            if whole_sentence_inline and _prep_inline is not None and len(item.chunks) >= 2:
                try:
                    _p = _prep_inline(src)
                    if _p is not None and _p.placeholders and _p.masked_text:
                        _inline_map[idx] = _p
                except Exception:
                    pass

    # Deduplicate identical visible chunks across stacked layers / animated frames
    unique_chunks: list[str] = []
    chunk_to_uid: dict[str, int] = {}
    slot_refs: list[tuple[int, int, int]] = []  # (cue_idx, part_idx, uid)
    grad_refs: dict[int, int] = {}    # cue_idx -> uid
    inline_refs: dict[int, int] = {}  # cue_idx -> uid

    def _intern(chunk: str) -> int:
        uid = chunk_to_uid.get(chunk)
        if uid is None:
            uid = len(unique_chunks)
            chunk_to_uid[chunk] = uid
            unique_chunks.append(chunk)
        return uid

    for idx, item in enumerate(protected):
        if idx in _grad_map:
            grad_refs[idx] = _intern(_grad_map[idx].clean_text)
            continue
        if idx in _inline_map:
            inline_refs[idx] = _intern(_inline_map[idx].masked_text)
            continue
        if item.reason or len(item.chunks) > 24:
            continue
        for part, chunk in enumerate(item.chunks):
            slot_refs.append((idx, part, _intern(chunk)))

    unique_answers: list[str | None] = [None] * len(unique_chunks)
    batch: list[tuple[int, str]] = []
    batch_bytes = 0

    def submit() -> None:
        nonlocal batch, batch_bytes
        if not batch:
            return
        try:
            reply = translate_batch([chunk for _, chunk in batch])
        except ProviderHalt:
            raise  # Do not keep submitting chunks after an authorization/quota stop.
        except Exception:
            reply = None
        if isinstance(reply, list) and len(reply) == len(batch):
            for (uid, _), result in zip(batch, reply):
                unique_answers[uid] = result
        batch = []
        batch_bytes = 0

    for uid, chunk in enumerate(unique_chunks):
        length = len(chunk.encode('utf-8'))
        if length > max_bytes:
            continue  # Preserve the cue rather than forward an unbounded line.
        if batch and (len(batch) >= max_chunks or batch_bytes + length > max_bytes):
            submit()
        batch.append((uid, chunk))
        batch_bytes += length
    submit()

    answers: list[list[str | None]] = [[None] * len(item.chunks) for item in protected]
    for cue_idx, part_idx, uid in slot_refs:
        answers[cue_idx][part_idx] = unique_answers[uid]

    # Reconstruct every cue; handle per-char gradient, whole-sentence inline,
    # standard protect_inline rebuild, and non-ASS universal router fallback.
    rebuilt_out: list[str] = []
    ext = _dialect_to_ext(dialect)
    for idx, item in enumerate(protected):
        if idx in grad_refs:
            _tr_grad = unique_answers[grad_refs[idx]]
            if isinstance(_tr_grad, str) and _tr_grad.strip() and '\n' not in _tr_grad and '\r' not in _tr_grad:
                try:
                    from ass_gradient_interpolator import reapply_gradient as _reapply_grad
                    _restored_grad = _reapply_grad(_tr_grad.strip(), _grad_map[idx])
                    if _restored_grad and '\n' not in _restored_grad and '\r' not in _restored_grad:
                        rebuilt_out.append(_restored_grad)
                        continue
                except Exception:
                    pass
            rebuilt_out.append(sources[idx])
            continue
        if idx in inline_refs:
            _tr_inl = unique_answers[inline_refs[idx]]
            if isinstance(_tr_inl, str) and _tr_inl.strip() and '\n' not in _tr_inl and '\r' not in _tr_inl:
                try:
                    from ass_inline_span_translator import restore_whole_sentence as _rest_inl
                    _restored_inl = _rest_inl(_tr_inl.strip(), _inline_map[idx], strict=False)
                    if _restored_inl and '\n' not in _restored_inl and '\r' not in _restored_inl:
                        rebuilt_out.append(_restored_inl)
                        continue
                except Exception:
                    pass
            rebuilt_out.append(sources[idx])
            continue
        if not item.reason:
            rebuilt_out.append(item.rebuild(answers[idx], escape_vtt=(dialect == 'vtt')))
            continue
        # SRT/VTT have strict local markup validation. The universal router is
        # deliberately tolerant of malformed/orphan tags; it must not override
        # a local rejection and send unsafe controls to the provider.
        if dialect not in ('ass', 'ssa', 'auto', 'srt', 'vtt'):
            try:
                router = _get_protection_router()
                masked, tok_map = router.protect(sources[idx], ext)
                if masked and masked != sources[idx] and any(c.isalpha() for c in re.sub(r'⟪NX_\d+⟫', '', masked)):
                    tr_list = translate_batch([masked])
                    if isinstance(tr_list, list) and len(tr_list) == 1 and isinstance(tr_list[0], str) and tr_list[0].strip():
                        restored = router.restore(tr_list[0], tok_map)
                        if restored and '\n' not in restored and '\r' not in restored:
                            rebuilt_out.append(restored)
                            continue
            except ProviderHalt:
                raise
            except Exception:
                pass
        rebuilt_out.append(sources[idx])
    return rebuilt_out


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
        if before.reason == 'per-character typesetting' and (not after.reason or after.reason == 'per-character typesetting'):
            try:
                from ass_gradient_interpolator import detect_per_char_gradient as _det_grad
                _g_orig = _det_grad(original)
                _g_cand = _det_grad(candidate)
                if _g_orig is not None and _g_cand is not None and _g_orig.leading_prefix == _g_cand.leading_prefix:
                    return True
            except Exception:
                pass
        return original == candidate
    if after.reason:
        if after.reason == 'per-character typesetting':
            try:
                from ass_gradient_interpolator import detect_per_char_gradient as _det_grad
                _g_orig = _det_grad(original)
                _g_cand = _det_grad(candidate)
                if _g_orig is not None and _g_cand is not None and _g_orig.leading_prefix == _g_cand.leading_prefix:
                    return True
            except Exception:
                pass
        return False
    orig = tuple(value for kind, value in before.parts if kind == 'opaque')
    result = tuple(value for kind, value in after.parts if kind == 'opaque')
    # The old layout splitter may add hard breaks to an otherwise plain cue.
    if not orig and result and all(span == r'\N' for span in result):
        return True
    if orig != result:
        # Allow re-interpolated per-character ASS color/rotation gradients
        # where character count changed due to Turkish translation.
        try:
            from ass_gradient_interpolator import detect_per_char_gradient as _det_grad
            _g_orig = _det_grad(original)
            _g_cand = _det_grad(candidate)
            if _g_orig is not None and _g_cand is not None and _g_orig.leading_prefix == _g_cand.leading_prefix:
                return True
        except Exception:
            pass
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
