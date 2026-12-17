"""Offline orchestration helpers for translating isolated ASS song groups.

The module has no third-party dependencies.  Existing ASS helpers are imported
lazily and treated as optional so this module remains safe to import on its own.
"""
from __future__ import annotations

import importlib
import re
import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class SongMediaContext:
    title: str = ""
    media_type: str = "anime"
    genres: list[str] = field(default_factory=list)
    synopsis: str = ""
    song_title: str = ""
    terms: dict[str, str] = field(default_factory=dict)
    tone_hint: str = ""


@dataclass
class SongPacingConfig:
    batch_size: int = 10
    batch_delay_sec: float = 5.0
    max_rpm: int = 8


@dataclass
class SongGroupRequest:
    group_id: str
    section: str
    canonical_text: str
    raw_member_texts: dict[int, str]
    has_karaoke: bool = False
    has_gradient: bool = False


@dataclass
class SongTranslationResult:
    updated_texts: dict[int, str] = field(default_factory=dict)
    translated_groups: int = 0
    broadcast_lines: int = 0
    failed_groups: int = 0
    api_calls: int = 0
    skipped_reason: str = ""


def _context_text(media_ctx: SongMediaContext | None, budget: int) -> str:
    if media_ctx is None or budget <= 0:
        return ""
    fields: list[str] = []
    for label, value in (
        ("Series", media_ctx.title),
        ("Media type", media_ctx.media_type),
        ("Song", media_ctx.song_title),
        ("Genres", ", ".join(str(item) for item in media_ctx.genres)),
        ("Tone", media_ctx.tone_hint),
    ):
        value = str(value or "").strip()
        if value:
            fields.append(f"{label}: {value}")
    for source, target in sorted((media_ctx.terms or {}).items(), key=lambda item: str(item[0]).casefold()):
        source, target = str(source).strip(), str(target).strip()
        if source and target:
            fields.append(f"Term {source}: {target}")
    synopsis = str(media_ctx.synopsis or "").strip()
    if synopsis:
        fields.append(f"Synopsis: {synopsis}")
    # Count all separators and labels as part of the context budget.
    return "\n".join(fields)[:budget]


def build_song_system_prompt(
    section: str,
    media_ctx: SongMediaContext | None = None,
    *,
    target_lang: str = "Turkish",
    max_context_chars: int = 700,
) -> str:
    """Create a lyrics-aware system prompt with a strictly bounded context block."""
    section_key = str(section or "INSERT").strip().upper()
    if section_key not in {"OP", "ED", "INSERT"}:
        section_key = "INSERT"
    context = _context_text(media_ctx, max(0, int(max_context_chars)))
    prompt = (
        f"You are localizing an anime/TV {section_key} song lyric, NOT ordinary dialogue. "
        f"Translate into {target_lang}. Write natural, fluent, emotionally resonant lyrics "
        "that can be sung and keep a fitting rhythm; do not translate word-for-word mechanically. "
        "Preserve proper names and the supplied glossary terms exactly in their target forms. "
        "Keep the number and order of input lines unchanged. Do not add, remove, or invent "
        "ASS tags, markup, explanations, or lines. Preserve music symbols such as ♪ and ♬. "
        "Return only the translated lines, in the original order."
    )
    if context:
        prompt += "\n\nMedia / wiki context (reference only; within the character budget):\n" + context
    return prompt


_VECTOR_MODE_RE = re.compile(r"\\p([1-9]\d*)", re.I)
_KARAOKE_RE = re.compile(r"\\(?:kf|ko|kt|k|K)\d+", re.I)
_GRADIENT_RE = re.compile(r"\\(?:1c|3c|4c|c)&?[Hh]?[0-9A-Fa-f]{6,8}&?|\\frz-?\d+(?:\.\d+)?", re.I)
_BLOCK_RE = re.compile(r"\{[^{}]*\}")
_NUMBERED_LIST_PREFIX_RE = re.compile(r"^\s*\d+[\.)]\s+")
_ANIMATION_BLOCK_RE = re.compile(r"\\(?:t(?=[(\d])|move\s*\(|fad\s*\(|fade\s*\(|org\s*\()", re.I)


def _vector_drawing(text: str) -> bool:
    """Drawing mode is graphics, not lyric text; never send it to translation."""
    return bool(_VECTOR_MODE_RE.search(text or ""))


def _ass_blocks_without_tags(raw: str, *, karaoke: bool = False, gradient: bool = False) -> list[str]:
    """Return override blocks in source order, preserving every occurrence."""
    blocks: list[str] = []
    for match in _BLOCK_RE.finditer(raw or ""):
        block = match.group(0)
        body = block[1:-1]
        if karaoke:
            body = _KARAOKE_RE.sub("", body)
        if gradient:
            body = _GRADIENT_RE.sub("", body)
        if body.strip():
            blocks.append("{" + body + "}")
    return blocks


def _distribute_translation(translated: str, source_chunks: tuple[str, ...]) -> list[str] | None:
    """Split one translated lyric across the source's visible control slots.

    Each slot must remain populated for ``same_control_spans`` to accept the
    cue. Words are allocated proportionally to the source slot lengths, with a
    minimum of one word per slot; if that is impossible the caller fails closed.
    """
    slot_count = len(source_chunks)
    words = translated.split()
    if slot_count == 0 or len(words) < slot_count:
        return None
    if slot_count == 1:
        return [translated]

    weights = [max(1, sum(char.isalpha() for char in chunk)) for chunk in source_chunks]
    remaining = len(words) - slot_count
    total_weight = sum(weights)
    extras = [(remaining * weight) // total_weight for weight in weights]
    remainders = [(remaining * weight) % total_weight for weight in weights]
    left = remaining - sum(extras)
    for index in sorted(range(slot_count), key=lambda i: (-remainders[i], i))[:left]:
        extras[index] += 1
    counts = [1 + extra for extra in extras]

    chunks: list[str] = []
    cursor = 0
    for count in counts:
        chunks.append(" ".join(words[cursor:cursor + count]))
        cursor += count
    return chunks


def _safe_rebuild(raw: str, translated: str) -> str:
    """Rebuild through opaque control slots; never move or deduplicate tags."""
    if not re.search(r"\\[A-Za-z]+", raw):
        return translated

    try:
        safety = importlib.import_module("subtitle_safety")
    except Exception:
        safety = None
    if safety is not None:
        try:
            protected = safety.protect_inline(raw, dialect="ass")
            if protected.reason or not protected.chunks:
                return raw
            chunks = _distribute_translation(translated, protected.chunks)
            if chunks is None:
                return raw
            return protected.rebuild(chunks)
        except Exception:
            return raw

    # Dependency-free fallback uses the repository's authoritative ASS scanner
    # and keeps every non-text segment in its original position.
    try:
        protection = importlib.import_module("ass_protection_engine")
        analyzed = protection.AssProtectionEngine(apply_repairs=False).analyze(raw, "ass")
        if analyzed.skipped:
            return raw
        text_segments = [
            segment for segment in analyzed.segments
            if segment.kind == "text" and any(char.isalpha() for char in segment.value)
        ]
        source_chunks = tuple(segment.value for segment in text_segments)
        chunks = _distribute_translation(translated, source_chunks)
        if chunks is None:
            return raw
        slot_index = 0
        rebuilt: list[str] = []
        for segment in analyzed.segments:
            if segment.kind == "text" and any(char.isalpha() for char in segment.value):
                source = segment.value
                replacement = chunks[slot_index].strip()
                slot_index += 1
                leading = source[:len(source) - len(source.lstrip())]
                trailing = source[len(source.rstrip()):]
                rebuilt.append(leading + replacement + trailing)
            else:
                rebuilt.append(segment.value)
        return "".join(rebuilt)
    except Exception:
        # Never fall back to "controls + translation": it changes control
        # spans and is rejected by the writer. Preserve source on ambiguity.
        return raw


def _strip_unrequested_list_number(raw_ass_text: str, translated: str) -> str:
    """Drop a generated list marker unless the source visibly had one."""
    source_visible = _BLOCK_RE.sub("", raw_ass_text or "")
    if _NUMBERED_LIST_PREFIX_RE.match(source_visible):
        return translated
    return _NUMBERED_LIST_PREFIX_RE.sub("", translated, count=1)


def _preserve_music_symbols(raw: str, translated: str) -> str:
    """Restore missing leading/trailing music glyphs without altering lyric text."""
    for symbol in ("♪", "♬"):
        missing = max(0, (raw or "").count(symbol) - translated.count(symbol))
        if not missing:
            continue
        left = (raw or "").lstrip().startswith(symbol)
        right = (raw or "").rstrip().endswith(symbol)
        if left and right and missing >= 2:
            translated = symbol + translated + symbol
            missing -= 2
        elif left:
            translated = symbol + translated
            missing -= 1
        elif right:
            translated += symbol
            missing -= 1
        if missing:
            translated = symbol * missing + translated
    return translated


def reconstruct_song_member(raw_ass_text: str, translated_clean: str) -> str:
    """Rebuild a translated lyric while retaining that member's ASS controls.

    Unsafe/empty output, physical line breaks, vector drawings, or unavailable
    optional helpers fall back to the original cue rather than corrupting ASS.
    """
    raw = str(raw_ass_text or "")
    translated = translated_clean if isinstance(translated_clean, str) else ""
    if not translated.strip() or "\n" in translated or "\r" in translated:
        return raw
    translated = _strip_unrequested_list_number(raw, translated)
    translated = _preserve_music_symbols(raw, translated)
    if _vector_drawing(raw):
        return raw

    try:
        karaoke_mod = importlib.import_module("ass_karaoke_retimer")
        karaoke = karaoke_mod.parse_karaoke_line(raw)
    except Exception:
        karaoke_mod, karaoke = None, None

    try:
        gradient_mod = importlib.import_module("ass_gradient_interpolator")
        gradient = gradient_mod.detect_per_char_gradient(raw)
    except Exception:
        gradient_mod, gradient = None, None

    if karaoke is not None and karaoke_mod is not None:
        try:
            retimed = karaoke_mod.retime_karaoke_line(translated, karaoke, mode=karaoke.mode)
            controls = _ass_blocks_without_tags(raw, karaoke=True)
            # retime_karaoke_line carries the original leading style block.
            leading = karaoke.leading_prefix
            controls = [block for block in controls if block != leading]
            return "".join(controls) + retimed
        except Exception:
            return raw

    if gradient is not None and gradient_mod is not None:
        try:
            rebuilt = gradient_mod.reapply_gradient(translated, gradient)
            controls = _ass_blocks_without_tags(raw, gradient=True)
            # The interpolator already restores its exact leading block.
            controls = [block for block in controls if block != gradient.leading_prefix]
            return "".join(controls) + rebuilt
        except Exception:
            return raw

    return _safe_rebuild(raw, translated)


def _is_valid_translation(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip()) and "\n" not in value and "\r" not in value


def _eligible(group: SongGroupRequest) -> bool:
    if not str(group.canonical_text or "").strip():
        return False
    texts = list((group.raw_member_texts or {}).values())
    if not texts:
        texts = [group.canonical_text]
    return not any(_vector_drawing(text) for text in texts)


def translate_song_groups(
    groups: list[SongGroupRequest],
    translate_fn: Callable[[list[str], str], list[str]],
    *,
    enabled: bool = True,
    media_ctx: SongMediaContext | None = None,
    pacing: SongPacingConfig | None = None,
    sleep_fn: Callable[[float], None] | None = None,
) -> SongTranslationResult:
    """Translate eligible song groups in section-specific, paced API batches."""
    result = SongTranslationResult()
    if not enabled:
        result.skipped_reason = "disabled"
        return result
    if not groups:
        return result

    config = pacing or SongPacingConfig()
    batch_size = max(1, int(config.batch_size))
    base_delay = max(0.0, float(config.batch_delay_sec))
    rpm_limit = max(0, int(config.max_rpm))
    sleeper = sleep_fn or time.sleep

    by_section: dict[str, list[SongGroupRequest]] = {}
    for group in groups:
        if not _eligible(group):
            if str(group.canonical_text or "").strip() and not _vector_drawing(group.canonical_text):
                result.failed_groups += 1
            continue
        section = str(group.section or "INSERT").strip().upper()
        if section not in {"OP", "ED", "INSERT"}:
            section = "INSERT"
        by_section.setdefault(section, []).append(group)

    batches: list[tuple[str, list[SongGroupRequest]]] = []
    for section, section_groups in by_section.items():
        for start in range(0, len(section_groups), batch_size):
            batches.append((section, section_groups[start:start + batch_size]))

    # A logical clock makes rate limits testable with an injected no-op sleeper.
    call_times: list[float] = []
    logical_now = 0.0
    for batch_index, (section, batch) in enumerate(batches):
        if batch_index:
            delay = base_delay
            if rpm_limit and len(call_times) >= rpm_limit:
                oldest_in_window = call_times[-rpm_limit]
                delay = max(delay, oldest_in_window + 60.0 - logical_now)
            delay = max(0.0, delay)
            if delay:
                sleeper(delay)
                logical_now += delay
        call_times.append(logical_now)
        # Discard request timestamps outside the rolling one-minute window.
        call_times = [stamp for stamp in call_times if logical_now - stamp < 60.0]
        result.api_calls += 1
        lines = [group.canonical_text for group in batch]
        prompt = build_song_system_prompt(section, media_ctx)
        try:
            translations = translate_fn(lines, prompt)
            if not isinstance(translations, (list, tuple)):
                translations = []
        except Exception:
            translations = []

        for index, group in enumerate(batch):
            if index >= len(translations) or not _is_valid_translation(translations[index]):
                result.failed_groups += 1
                continue
            translated = translations[index]
            member_updates: dict[int, str] = {}
            valid = True
            for member_id, raw in (group.raw_member_texts or {}).items():
                reconstructed = reconstruct_song_member(raw, translated)
                if reconstructed == raw and translated.strip() != raw.strip():
                    # A safety fallback means this member could not be safely
                    # rebuilt; do not publish a partially updated group.
                    valid = False
                    break
                member_updates[member_id] = reconstructed
            if not valid:
                result.failed_groups += 1
                continue
            result.updated_texts.update(member_updates)
            result.broadcast_lines += len(member_updates)
            result.translated_groups += 1

    return result
