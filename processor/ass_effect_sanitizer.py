"""Conservative, stdlib-only cleanup for ASS effect stacks that break on translation.

This module is intentionally isolated: it does not parse or rewrite ASS files and
is not wired into the production pipeline. Callers provide event payloads and
receive immutable-source records describing which rows may be simplified.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class AssEventInput:
    index: int
    layer: int
    start_ms: int
    end_ms: int
    style: str
    text: str
    actor: str = ""
    effect: str = ""


@dataclass(frozen=True)
class SanitizedEvent:
    source_indices: list[int]
    start_ms: int
    end_ms: int
    style: str
    text: str
    action: str
    reason: str


@dataclass(frozen=True)
class SanitizeResult:
    events: list[SanitizedEvent]
    collapsed_groups: int
    dropped_layers: int
    dropped_vectors: int
    kept_original: int


SAFE_KEEP = "SAFE_KEEP"
COLLAPSE_TO_CLEAN = "COLLAPSE_TO_CLEAN"
VECTOR_DRAWING = "VECTOR_DRAWING"
KEEP_ORIGINAL = "KEEP_ORIGINAL"
DROPPED_OVERLAP_VECTOR = "DROPPED_OVERLAP_VECTOR"

_BLOCK_RE = re.compile(r"\{[^}]*\}")
_DRAWING_RE = re.compile(r"\\p([1-9])(?:\D|$)", re.IGNORECASE)
_VECTOR_TAG_RE = re.compile(r"\\p([1-9])", re.IGNORECASE)
_CLIP_RE = re.compile(r"\\i?clip\s*\(([^)]*)\)", re.IGNORECASE)
_TAG_SPLIT_RE = re.compile(r"\\([A-Za-z]+)(?:\([^)]*\)|[^\\}]*)")
_POS_RE = re.compile(r"\\pos\(\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*\)", re.IGNORECASE)
_AN_RE = re.compile(r"\\an([1-9])(?!\d)", re.IGNORECASE)
_FAD_RE = re.compile(r"\\fad\(\s*(\d+)\s*,\s*(\d+)\s*\)", re.IGNORECASE)


def _visible_text(text: str) -> str:
    return _BLOCK_RE.sub("", text)


def _normalized_visible(text: str) -> str:
    return " ".join(_visible_text(text).split()).casefold()


def _has_drawing(text: str) -> bool:
    # A drawing-mode setter is deliberately recognized only in override blocks;
    # literal prose containing "\\p1" is not an ASS drawing layer.
    return any(_VECTOR_TAG_RE.search(block) for block in _BLOCK_RE.findall(text))


def _is_polygon_clip(text: str) -> bool:
    for match in _CLIP_RE.finditer(text):
        arg = match.group(1).strip()
        if len(arg) > 80 or re.search(r"(?:^|\s)m\s*[+-]?\d+(?:\s|$).*\bl\s*[+-]?\d+", arg, re.I):
            return True
    return False


def classify_effect_risk(event: AssEventInput, *, group_size: int = 1) -> tuple[str, str]:
    """Classify an event conservatively, preserving ordinary styling verbatim."""
    text = event.text
    if _has_drawing(text):
        return VECTOR_DRAWING, "ASS drawing mode (\\p1..\\p9) is a vector layer"

    if _is_polygon_clip(text):
        return COLLAPSE_TO_CLEAN, "long or polygonal clip mask may encode source-language glyphs"

    if group_size >= 2:
        return COLLAPSE_TO_CLEAN, "same-visible-text layered event group"

    # Many independently styled fragments are a common glyph-by-glyph karaoke
    # construction. Count override blocks with potentially visual setters.
    blocks = _BLOCK_RE.findall(text)
    fragmented = sum(
        bool(re.search(r"\\(?:c(?:&H[0-9A-F]{6,8}&)?|[1-4]c|frz|frx|fry|t|blur|bord|shad|[1-4]a)\b", b, re.I))
        for b in blocks
    )
    if fragmented >= 5:
        return COLLAPSE_TO_CLEAN, "five or more style fragments can split translated glyphs"

    duration = max(0, event.end_ms - event.start_ms)
    if 40 <= duration <= 120 and re.search(r"\\(?:t|clip|iclip|frz|blur|[1-4]a|[1-4]c)\b", text, re.I):
        return COLLAPSE_TO_CLEAN, "short frame-timed visual effect is likely frame-by-frame animation"

    if re.search(r"\\t\s*\(", text, re.I) and re.search(r"\\blur", text, re.I) and re.search(r"\\(?:3a|4a|3c|4c|shad|bord)", text, re.I):
        return COLLAPSE_TO_CLEAN, "transform plus blur and shadow/glow tags form a fragile effect stack"

    # Short but otherwise ordinary text is not itself a reason to rewrite it.
    return SAFE_KEEP, "no translation-fragile effect pattern detected"


def extract_safe_position_prefix(raw_text: str) -> str:
    """Extract only safe alignment, position, and optional fade ASS tags.

    All source override blocks are scanned, but no tag outside this explicit
    whitelist can enter the output. Unknown/vendor tags are discarded by design.
    """
    alignment: str | None = None
    position: str | None = None
    fade: str | None = None
    for block in _BLOCK_RE.findall(raw_text):
        for match in _AN_RE.finditer(block):
            alignment = "\\an" + match.group(1)
        for match in _POS_RE.finditer(block):
            position = f"\\pos({match.group(1)},{match.group(2)})"
        for match in _FAD_RE.finditer(block):
            fade = f"\\fad({match.group(1)},{match.group(2)})"
    tags = "".join(tag for tag in (alignment, position, fade) if tag is not None)
    return "{" + tags + "}" if tags else ""


def _clean_text(raw_text: str) -> str:
    return _visible_text(raw_text).strip()


def _overlaps_or_near(a: AssEventInput, b: AssEventInput) -> bool:
    return b.start_ms <= a.end_ms + 150 and a.start_ms <= b.end_ms + 150


def _build_groups(events: list[AssEventInput], risk: list[tuple[str, str]]) -> list[list[int]]:
    """Find same-style/same-visible event clusters that are genuinely effect-like."""
    by_key: dict[tuple[str, str], list[int]] = {}
    for i, event in enumerate(events):
        by_key.setdefault((event.style.casefold(), _normalized_visible(event.text)), []).append(i)

    groups: list[list[int]] = []
    for indexes in by_key.values():
        remaining = set(indexes)
        while remaining:
            seed = min(remaining, key=lambda i: (events[i].start_ms, events[i].index))
            remaining.remove(seed)
            component = [seed]
            frontier = [seed]
            while frontier:
                current = frontier.pop()
                neighbors = [
                    other for other in list(remaining)
                    if _overlaps_or_near(events[current], events[other])
                ]
                for other in neighbors:
                    remaining.remove(other)
                    component.append(other)
                    frontier.append(other)
            if len(component) < 2:
                continue
            overlapping = any(
                max(events[a].start_ms, events[b].start_ms) <= min(events[a].end_ms, events[b].end_ms)
                for offset, a in enumerate(component) for b in component[offset + 1:]
            )
            short_sequence = len(component) >= 2 and all(
                40 <= max(0, events[i].end_ms - events[i].start_ms) <= 120 for i in component
            )
            distinct_layers = len({events[i].layer for i in component}) > 1
            has_fragile_effect = any(risk[i][0] == COLLAPSE_TO_CLEAN for i in component)
            if has_fragile_effect or short_sequence or (overlapping and distinct_layers):
                groups.append(component)
    return groups


def sanitize_ass_events(
    events: list[AssEventInput], *, enabled: bool = True, drop_overlapping_vectors: bool = True
) -> SanitizeResult:
    """Sanitize fragile effect stacks without modifying safe source events."""
    if not enabled:
        return SanitizeResult(
            events=[SanitizedEvent([e.index], e.start_ms, e.end_ms, e.style, e.text, KEEP_ORIGINAL, "sanitizer disabled; exact source preserved") for e in events],
            collapsed_groups=0,
            dropped_layers=0,
            dropped_vectors=0,
            kept_original=len(events),
        )

    risks = [classify_effect_risk(event) for event in events]
    groups = _build_groups(events, risks)
    grouped_indexes = {i for group in groups for i in group}

    # Explicitly fragile standalone effects are also simplified.
    collapse_indexes = {
        i for i, (action, _) in enumerate(risks) if action == COLLAPSE_TO_CLEAN
    } | grouped_indexes

    collapsed: list[SanitizedEvent] = []
    for group in groups:
        collapse_indexes.update(group)
        sources = [events[i] for i in group]
        representative = min(sources, key=lambda e: (e.start_ms, e.index))
        prefix = extract_safe_position_prefix(representative.text)
        visible = _clean_text(representative.text)
        collapsed.append(SanitizedEvent(
            source_indices=sorted(e.index for e in sources),
            start_ms=min(e.start_ms for e in sources),
            end_ms=max(e.end_ms for e in sources),
            style=representative.style,
            text=prefix + visible,
            action="COLLAPSED_CLEAN",
            reason="layered/adjacent matching events simplified: " + "; ".join(dict.fromkeys(risks[i][1] for i in group)),
        ))

    # Standalone high-risk rows form one-event clean groups.
    grouped_members = {i for group in groups for i in group}
    for i in sorted(collapse_indexes - grouped_members):
        event = events[i]
        collapsed.append(SanitizedEvent(
            source_indices=[event.index], start_ms=event.start_ms, end_ms=event.end_ms,
            style=event.style,
            text=extract_safe_position_prefix(event.text) + _clean_text(event.text),
            action="COLLAPSED_CLEAN", reason=risks[i][1],
        ))

    clean_intervals = [e for e in collapsed]
    vectors_to_drop: set[int] = set()
    if drop_overlapping_vectors:
        for i, (event, (action, _)) in enumerate(zip(events, risks)):
            if action != VECTOR_DRAWING:
                continue
            if any(
                clean.style.casefold() == event.style.casefold()
                and event.start_ms <= clean.end_ms and clean.start_ms <= event.end_ms
                for clean in clean_intervals
            ):
                vectors_to_drop.add(i)

    output = list(collapsed)
    for i, event in enumerate(events):
        if i in collapse_indexes:
            continue
        if i in vectors_to_drop:
            output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style, event.text,
                                         DROPPED_OVERLAP_VECTOR, "overlapping same-style vector drawing removed behind translated text"))
            continue
        output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style, event.text,
                                     KEEP_ORIGINAL, risks[i][1] if risks[i][0] == SAFE_KEEP else "vector drawing retained; no overlapping clean text"))

    output.sort(key=lambda e: (e.start_ms, e.source_indices[0] if e.source_indices else -1))
    dropped_vectors = len(vectors_to_drop)
    dropped_layers = sum(max(0, len(group) - 1) for group in groups) + len(collapse_indexes - grouped_members)
    return SanitizeResult(
        events=output,
        collapsed_groups=len(collapsed),
        dropped_layers=dropped_layers,
        dropped_vectors=dropped_vectors,
        kept_original=sum(e.action == KEEP_ORIGINAL for e in output),
    )


__all__ = [
    "AssEventInput", "SanitizedEvent", "SanitizeResult", "classify_effect_risk",
    "extract_safe_position_prefix", "sanitize_ass_events", "SAFE_KEEP",
    "COLLAPSE_TO_CLEAN", "VECTOR_DRAWING", "KEEP_ORIGINAL",
    "DROPPED_OVERLAP_VECTOR",
]
