"""Conservative, stdlib-only cleanup for translation-fragile ASS/SSA events.

The module is isolated from the production parser/pipeline. It accepts already
parsed event records and returns a separate decision table; it never rewrites a
file in place. Unknown override tags are never copied into cleaned output.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass


# Explicit tag decision table, written in ASS spelling (including the leading
# backslash). Internal comparisons case-fold and strip that prefix.
SAFE_KEEP_WHITELIST_TAGS = frozenset({r"\an", r"\pos", r"\fad"})
DIALOGUE_SAFE_INLINE_TAGS = frozenset({
    r"\i", r"\b", r"\u", r"\s", r"\q", r"\r", r"\N", r"\n", r"\h",
    r"\c", r"\fn", r"\fs",
})
FRAGILE_EFFECT_TAGS = frozenset({
    r"\p", r"\pbo", r"\clip", r"\iclip", r"\t", r"\move", r"\org",
    r"\fr", r"\frx", r"\fry", r"\frz", r"\fax", r"\fay", r"\fscx", r"\fscy",
    r"\blur", r"\be", r"\bord", r"\xbord", r"\ybord", r"\shad", r"\xshad", r"\yshad",
    r"\alpha", r"\1a", r"\2a", r"\3a", r"\4a", r"\fade", r"\k", r"\kf", r"\ko", r"\K", r"\kt",
    # Documented libass/Aegisub and vendor extensions seen in the repository's
    # protection engine and the supplied tag audit: motion, distortion, ramps,
    # vector positioning and vendor color/alpha families.
    r"\distort", r"\jitter", r"\mover", r"\moves3", r"\moves4", r"\movevc", r"\ortho",
    r"\1vc", r"\2vc", r"\3vc", r"\4vc", r"\1va", r"\2va", r"\3va", r"\4va",
    r"\position", r"\3cab", r"\4cab",
}) | frozenset(r"\p%d" % scale for scale in range(1, 100))
_SAFE_TAG_NAMES = frozenset(tag[1:].casefold() for tag in SAFE_KEEP_WHITELIST_TAGS)
_INLINE_SAFE_TAG_NAMES = frozenset(tag[1:].casefold() for tag in DIALOGUE_SAFE_INLINE_TAGS)
_FRAGILE_TAG_NAMES = frozenset(tag[1:].casefold() for tag in FRAGILE_EFFECT_TAGS)

SAFE_KEEP = "SAFE_KEEP"
COLLAPSE_TO_CLEAN = "COLLAPSE_TO_CLEAN"
VECTOR_DRAWING = "VECTOR_DRAWING"
KEEP_ORIGINAL = "KEEP_ORIGINAL"
DROPPED_OVERLAP_VECTOR = "DROPPED_OVERLAP_VECTOR"
DROPPED_STANDALONE_VECTOR = "DROPPED_STANDALONE_VECTOR"
DROPPED_ROMAJI_KARAOKE = "DROPPED_ROMAJI_KARAOKE"
PER_CHAR_REASSEMBLED = "PER_CHAR_REASSEMBLED"

_BLOCK_RE = re.compile(r"\{[^{}]*\}")
_TAG_NAME_RE = re.compile(r"\\([1-4][A-Za-z]+|[A-Za-z]+)([0-9]*)")
_VECTOR_TAG_RE = re.compile(r"\\p(?:[1-9]\d*|bo)(?![A-Za-z])", re.IGNORECASE)
_CLIP_RE = re.compile(r"\\i?clip\s*\(([^)]*)\)", re.IGNORECASE)
_POS_RE = re.compile(r"\\pos\(\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*\)", re.IGNORECASE)
_AN_RE = re.compile(r"\\an([1-9])(?!\d)", re.IGNORECASE)
_FAD_RE = re.compile(r"\\fad\(\s*(\d+)\s*,\s*(\d+)\s*\)", re.IGNORECASE)
_STYLE_EFFECT_HINT_RE = re.compile(r"(?<![A-Za-z])(?:shadow|under|glow|fx|effect|outline|stroke|sign|title|logo|op|ed|insert|song|lyrics?|romaji|karaoke)(?![A-Za-z])", re.I)
_ROMAJI_KARAOKE_STYLE_RE = re.compile(
    # Explicit Japanese/romaji/karaoke marker tokens.
    r"(?:^|[-–—_\s])(?:romaji|roma|rom|karaoke|kara|kashi|kanji|japanese|jpn?|"
    r"lyrics?[-–—_\s]?jp)(?:$|[-–—_\s\d])"
    # Compact fansub spellings: OPJP / edjp / OP-R / ED-K / OP1Romaji.
    r"|(?:^|[-–—_\s])(?:op|opening|opn|ed|ending|end|insert|ins)"
    r"\d*[-–—_\s]*(?:jp|jpn|rom|romaji|r|k)(?:$|[-–—_\s\d])",
    re.IGNORECASE,
)
_BACKGROUND_STYLE_RE = re.compile(r"(?:background|\bbg\b|box|bubble|balloon|dialogue.?box)", re.I)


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
    # Default keeps construction with the original five positional fields valid.
    standalone_vectors_kept: int = 0


def _visible_text(text: str) -> str:
    return _BLOCK_RE.sub("", text)


def _normalized_visible(text: str) -> str:
    return " ".join(_visible_text(text).split()).casefold()


def _override_blocks(text: str) -> list[str]:
    return _BLOCK_RE.findall(text)


def _tag_names(text: str) -> set[str]:
    names: set[str] = set()
    for block in _override_blocks(text):
        for match in _TAG_NAME_RE.finditer(block):
            name = match.group(1).casefold()
            numeric_suffix = match.group(2)
            if name == "p":
                name = "p"
            elif name == "moves" and numeric_suffix in {"3", "4"}:
                name += numeric_suffix
            names.add(name)
    return names


def _has_drawing(text: str) -> bool:
    return any(_VECTOR_TAG_RE.search(block) for block in _override_blocks(text))


def _is_polygon_clip(text: str) -> bool:
    for match in _CLIP_RE.finditer(text):
        arg = match.group(1).strip()
        if len(arg) > 80 or re.search(r"(?:^|\s)m\s*[+-]?\d+(?:\s|$).*\bl\s*[+-]?\d+", arg, re.I):
            return True
    return False


def _fade_arg_count(text: str) -> int:
    match = re.search(r"\\fade\s*\(([^)]*)\)", text, re.I)
    return match.group(1).count(",") + 1 if match else 0


def _fragile_combo_reason(event: AssEventInput, names: set[str]) -> str | None:
    # Vector and polygon masks are language-specific even without other tags.
    if "clip" in names or "iclip" in names or _is_polygon_clip(event.text):
        return "clip mask may encode source-language glyph geometry"
    if names & {"k", "kf", "ko", "kt"}:
        return "karaoke syllable timing can desynchronize after text translation"

    fragile = names & _FRAGILE_TAG_NAMES
    structural_motion = bool(names & {"move", "mover", "moves3", "moves4", "movevc", "org"})
    rotation_scale = bool(names & {"fr", "frx", "fry", "frz", "fscx", "fscy", "fax", "fay"})
    glow = bool(names & {"blur", "be", "bord", "xbord", "ybord", "shad", "xshad", "yshad", "3a", "4a", "1a", "2a", "alpha"})

    if "t" in names and len(fragile) >= 2:
        return "animated transform combined with fragile visual tags"
    if structural_motion and rotation_scale:
        return "movement/origin combined with rotation or scale alters glyph geometry"
    if "org" in names and names & {"fr", "frx", "fry", "frz"}:
        return "rotation around an origin can distort source-language glyphs"
    if _fade_arg_count(event.text) >= 7 and glow:
        return "seven-parameter fade combined with blur/glow is translation-fragile"
    if "fade" in names and (glow or "clip" in names or "iclip" in names):
        return "fade plus clip/glow stack is translation-fragile"
    if len(fragile) >= 2:
        return "multiple fragile effect tags form a translation-sensitive visual stack"
    if names & {"distort", "jitter", "mover", "moves3", "moves4", "movevc", "ortho"}:
        return "vendor motion/distortion extension can alter translated glyph geometry"
    return None


def classify_effect_risk(event: AssEventInput, *, group_size: int = 1) -> tuple[str, str]:
    """Classify effect risk while retaining ordinary inline formatting verbatim."""
    if _has_drawing(event.text):
        return VECTOR_DRAWING, "ASS drawing scale (\\p1..\\p99+) or baseline drawing tag"

    names = _tag_names(event.text)
    reason = _fragile_combo_reason(event, names)
    if reason:
        return COLLAPSE_TO_CLEAN, reason

    if group_size >= 2:
        return COLLAPSE_TO_CLEAN, "same-visible-text layered event group"

    # Count distinct per-block setters: five or more usually means per-glyph
    # coloring/rotation, not harmless inline emphasis.
    blocks = _override_blocks(event.text)
    fragmented = sum(bool(_tag_names(block) & (_FRAGILE_TAG_NAMES | {"c", "1c", "2c", "3c", "4c"})) for block in blocks)
    if fragmented >= 5:
        return COLLAPSE_TO_CLEAN, "five or more style fragments can split translated glyphs"

    duration = max(0, event.end_ms - event.start_ms)
    visual_animation = bool(names & _FRAGILE_TAG_NAMES)
    if 1 <= duration <= 160 and visual_animation:
        return COLLAPSE_TO_CLEAN, "short 1-160ms visual-effect event is likely a frame animation"

    return SAFE_KEEP, "no translation-fragile effect pattern detected"


def extract_safe_position_prefix(raw_text: str) -> str:
    """Whitelist only ``\\an``, ``\\pos`` and optional simple ``\\fad`` tags."""
    alignment: str | None = None
    position: str | None = None
    fade: str | None = None
    for block in _override_blocks(raw_text):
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


def _overlaps_or_near(a: AssEventInput, b: AssEventInput, gap_ms: int = 150) -> bool:
    return b.start_ms <= a.end_ms + gap_ms and a.start_ms <= b.end_ms + gap_ms


def _style_effect_hint(style: str) -> bool:
    return bool(_STYLE_EFFECT_HINT_RE.search(style))


def _same_text_components(events: list[AssEventInput], eligible: set[int]) -> list[list[int]]:
    by_text: dict[str, list[int]] = {}
    for i in eligible:
        by_text.setdefault(_normalized_visible(events[i].text), []).append(i)
    groups: list[list[int]] = []
    # For intervals on one timeline, sorting by start and extending the active
    # maximum end finds connected overlap/near components in O(n log n).
    for indexes in by_text.values():
        ordered = sorted(indexes, key=lambda i: (events[i].start_ms, events[i].end_ms, events[i].index))
        component: list[int] = []
        right_edge: int | None = None
        for i in ordered:
            if component and right_edge is not None and events[i].start_ms > right_edge + 150:
                if len(component) > 1:
                    groups.append(component)
                component = []
                right_edge = None
            component.append(i)
            right_edge = events[i].end_ms if right_edge is None else max(right_edge, events[i].end_ms)
        if len(component) > 1:
            groups.append(component)
    return groups


def _group_is_collapsible(group: list[int], events: list[AssEventInput], risks: list[tuple[str, str]]) -> bool:
    styles = {events[i].style.casefold() for i in group}
    if any(risks[i][0] == COLLAPSE_TO_CLEAN for i in group):
        return True
    overlapping = any(
        max(events[a].start_ms, events[b].start_ms) <= min(events[a].end_ms, events[b].end_ms)
        for offset, a in enumerate(group) for b in group[offset + 1:]
    )
    distinct_layers = len({events[i].layer for i in group}) > 1
    if len(styles) == 1 and overlapping and distinct_layers:
        return True
    # Cross-style duplicate text is merged only when it actually looks like an
    # effect layer (style naming, or visual/fragile tags); ordinary duplicate
    # dialogue in unrelated styles is deliberately left alone.
    if overlapping and (any(_style_effect_hint(events[i].style) for i in group)
                        or any(bool(_tag_names(events[i].text) & _FRAGILE_TAG_NAMES) for i in group)):
        return True
    return False


def _event_position(event: AssEventInput) -> tuple[float, float] | None:
    for block in _override_blocks(event.text):
        match = _POS_RE.search(block)
        if match:
            return float(match.group(1)), float(match.group(2))
    return None


def _per_char_groups(events: list[AssEventInput], excluded: set[int]) -> list[list[int]]:
    candidates: dict[tuple[str, int], tuple[float, float]] = {}
    for i, event in enumerate(events):
        if i in excluded or len(_clean_text(event.text)) not in (1, 2):
            continue
        position = _event_position(event)
        if position is not None:
            candidates[(event.style.casefold(), i)] = position
    groups: list[list[int]] = []
    by_style: dict[str, list[int]] = {}
    for (style, i) in candidates:
        by_style.setdefault(style, []).append(i)
    for indexes in by_style.values():
        ordered = sorted(indexes, key=lambda i: (events[i].start_ms, events[i].end_ms, events[i].index))
        component: list[int] = []
        right_edge: int | None = None
        for i in ordered + [-1]:
            if i == -1 or (component and right_edge is not None and events[i].start_ms > right_edge + 150):
                if len(component) >= 4:
                    distinct_x = {round(candidates[(events[j].style.casefold(), j)][0], 3) for j in component}
                    if len(distinct_x) >= 3:
                        groups.append(component)
                component = []
                right_edge = None
                if i == -1:
                    continue
            component.append(i)
            right_edge = events[i].end_ms if right_edge is None else max(right_edge, events[i].end_ms)
    return groups


def _is_plain_default_dialogue(event: AssEventInput) -> bool:
    if event.style.casefold() not in {"default", "defaultlow", "dialogue", "main"}:
        return False
    names = _tag_names(event.text)
    allowed = _SAFE_TAG_NAMES | _INLINE_SAFE_TAG_NAMES
    return names <= allowed


def _vector_is_background_for(vector: AssEventInput, clean_event: SanitizedEvent) -> bool:
    if not _BACKGROUND_STYLE_RE.search(vector.style):
        return False
    # A background-like style overlapping conventional dialogue is likely a
    # decorative box or band, not an English letter drawing. Preserve it.
    plain_source_style = clean_event.style.casefold() in {"default", "defaultlow", "dialogue", "main"}
    return plain_source_style


def _interval_index(items):
    ordered = sorted(items, key=lambda item: (item.start_ms, item.end_ms))
    starts: list[int] = []
    prefix_max_end: list[int] = []
    max_end = -1
    for item in ordered:
        starts.append(item.start_ms)
        max_end = max(max_end, item.end_ms)
        prefix_max_end.append(max_end)
    return ordered, starts, prefix_max_end


def _interval_overlaps(index, start_ms: int, end_ms: int):
    ordered, starts, prefix_max_end = index
    cursor = bisect_right(starts, end_ms) - 1
    while cursor >= 0 and prefix_max_end[cursor] >= start_ms:
        item = ordered[cursor]
        if item.end_ms >= start_ms:
            yield item
        cursor -= 1


def sanitize_ass_events(
    events: list[AssEventInput], *, enabled: bool = True,
    drop_overlapping_vectors: bool = True, drop_standalone_vectors: bool = False,
    drop_romaji_styles: bool = False, preserve_romaji_karaoke: bool = False,
) -> SanitizeResult:
    """Return a decision for every row; original inputs are never mutated.

    ``drop_standalone_vectors`` is opt-in. By default unpaired drawings are kept
    and counted in ``standalone_vectors_kept`` for client-side review.
    ``drop_romaji_styles`` drops romaji/JP karaoke styles cleanly instead of
    stripping their effects into scattered unstyled fragments.
    ``preserve_romaji_karaoke`` keeps romaji/karaoke animations untouched when
    romaji blocking is disabled.
    """
    if not enabled:
        disabled_vectors = {i for i, e in enumerate(events) if classify_effect_risk(e)[0] == VECTOR_DRAWING}
        disabled_text_index = _interval_index(events[i] for i in range(len(events)) if i not in disabled_vectors)
        standalone_count = sum(
            not any(True for _ in _interval_overlaps(disabled_text_index, events[i].start_ms, events[i].end_ms))
            for i in disabled_vectors
        )
        return SanitizeResult(
            [SanitizedEvent([e.index], e.start_ms, e.end_ms, e.style, e.text, KEEP_ORIGINAL,
                            "sanitizer disabled; exact source preserved") for e in events],
            0, 0, 0, len(events), standalone_count,
        )

    romaji_indexes = (
        {i for i, e in enumerate(events) if _ROMAJI_KARAOKE_STYLE_RE.search(str(e.style or ""))}
        if (drop_romaji_styles or preserve_romaji_karaoke)
        else set()
    )
    risks = [classify_effect_risk(event) for event in events]
    vector_indexes = {i for i, (action, _) in enumerate(risks) if action == VECTOR_DRAWING} - romaji_indexes
    excluded_from_collapse = vector_indexes | romaji_indexes
    char_groups = _per_char_groups(events, excluded_from_collapse)
    char_members = {i for group in char_groups for i in group}

    normal_groups = [g for g in _same_text_components(events, set(range(len(events))) - excluded_from_collapse - char_members)
                     if _group_is_collapsible(g, events, risks)]
    grouped_members = {i for group in normal_groups for i in group}
    collapse_indexes = ({i for i, (action, _) in enumerate(risks) if action == COLLAPSE_TO_CLEAN} | grouped_members) - romaji_indexes

    output: list[SanitizedEvent] = []
    for group in char_groups:
        first = min(group, key=lambda i: (candidates_x(events[i]), events[i].start_ms, events[i].index))
        # The leftmost event supplies the safe location/alignment prefix.
        ordered = sorted(group, key=lambda i: (candidates_x(events[i]), events[i].start_ms, events[i].index))
        clean_text = "".join(_clean_text(events[i].text) for i in ordered)
        output.append(SanitizedEvent(
            sorted(events[i].index for i in group), min(events[i].start_ms for i in group),
            max(events[i].end_ms for i in group), events[first].style,
            extract_safe_position_prefix(events[first].text) + clean_text,
            PER_CHAR_REASSEMBLED,
            "reassembled >=4 positioned character fragments from left to right",
        ))
        collapse_indexes.update(group)

    for group in normal_groups:
        sources = [events[i] for i in group]
        representative = min(sources, key=lambda e: (e.start_ms, e.index))
        # Prefer a main/non-shadow style for readability when available.
        primary = next((e for e in sources if not re.search(r"shadow|under|glow|outline|stroke", e.style, re.I)), representative)
        output.append(SanitizedEvent(
            sorted(e.index for e in sources), min(e.start_ms for e in sources), max(e.end_ms for e in sources),
            primary.style, extract_safe_position_prefix(primary.text) + _clean_text(primary.text),
            "COLLAPSED_CLEAN", "same normalized text overlaps in a visual/effect layer group",
        ))
        collapse_indexes.update(group)

    # Fragile singleton rows also get sanitized. Plain dialogue tags are never
    # rewritten unless a separate explicit grouping rule says they are layers.
    for i in sorted(collapse_indexes - char_members - grouped_members):
        event = events[i]
        output.append(SanitizedEvent(
            [event.index], event.start_ms, event.end_ms, event.style,
            extract_safe_position_prefix(event.text) + _clean_text(event.text),
            "COLLAPSED_CLEAN", risks[i][1],
        ))

    clean_events = [e for e in output if e.action in {"COLLAPSED_CLEAN", PER_CHAR_REASSEMBLED}]
    clean_interval_index = _interval_index(clean_events)
    nonvector_events = [events[i] for i in range(len(events)) if i not in vector_indexes]
    source_text_index = _interval_index(nonvector_events)
    screen_text_index = _interval_index(
        e for e in nonvector_events
        if _visible_text(e.text).strip() and _style_effect_hint(" ".join((e.style, e.actor, e.effect)))
    )
    vectors_to_drop: dict[int, tuple[str, str]] = {}
    standalone_vectors = 0
    for i in vector_indexes:
        vector = events[i]
        overlaps_clean = list(_interval_overlaps(clean_interval_index, vector.start_ms, vector.end_ms)) if drop_overlapping_vectors else []
        selected_clean = next((clean for clean in overlaps_clean
                               if not _vector_is_background_for(vector, clean)), None)
        same_style = next((clean for clean in overlaps_clean
                           if clean.style.casefold() == vector.style.casefold()), None)
        screen_text_overlap = next(_interval_overlaps(screen_text_index, vector.start_ms, vector.end_ms), None) if drop_overlapping_vectors else None
        if selected_clean is not None or same_style is not None or screen_text_overlap is not None:
            vectors_to_drop[i] = (DROPPED_OVERLAP_VECTOR,
                                  "overlapping vector drawing removed behind translated/effect text (style-independent)")
            continue

        # A vector not temporally paired with any non-vector event is standalone.
        has_text_overlap = next(_interval_overlaps(source_text_index, vector.start_ms, vector.end_ms), None) is not None
        if not has_text_overlap:
            if drop_standalone_vectors:
                vectors_to_drop[i] = (DROPPED_STANDALONE_VECTOR, "standalone vector removed by opt-in policy")
            else:
                standalone_vectors += 1

    for i, event in enumerate(events):
        if i in collapse_indexes:
            continue
        if i in romaji_indexes:
            if drop_romaji_styles:
                output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style,
                                             event.text, DROPPED_ROMAJI_KARAOKE,
                                             "romaji/karaoke style removed to prevent broken/scattered fragments"))
            else:
                output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style,
                                             event.text, KEEP_ORIGINAL,
                                             "romaji/karaoke animation preserved"))
        elif i in vectors_to_drop:
            action, reason = vectors_to_drop[i]
            output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style,
                                         event.text, action, reason))
        elif i in vector_indexes:
            output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style,
                                         event.text, KEEP_ORIGINAL, "vector retained; standalone or decorative overlap"))
        else:
            output.append(SanitizedEvent([event.index], event.start_ms, event.end_ms, event.style,
                                         event.text, KEEP_ORIGINAL, risks[i][1]))

    output.sort(key=lambda e: (e.start_ms, e.source_indices[0] if e.source_indices else -1))
    dropped_vectors = len(vectors_to_drop)
    dropped_layers = sum(max(0, len(group) - 1) for group in char_groups + normal_groups)
    dropped_layers += sum(1 for i in collapse_indexes if all(i not in g for g in char_groups + normal_groups))
    return SanitizeResult(
        output, len(char_groups) + len(normal_groups) + sum(1 for i in collapse_indexes if i not in char_members | grouped_members),
        dropped_layers, dropped_vectors,
        sum(e.action == KEEP_ORIGINAL for e in output), standalone_vectors,
    )


def find_styles_needing_outline(
    events: list[SanitizedEvent],
    style_outlines: dict[str, float],
    *,
    min_outline: float = 1.5,
) -> set[str]:
    """Return active readability/effect styles whose outline is too thin.

    A style is relevant when sanitization collapsed one of its events or its
    name marks it as a song/opening/ending/sign style. Names are matched
    case-insensitively against the supplied style table, while returned names
    retain the spelling used by that table.
    """
    outlines = {str(name).casefold(): (str(name), value)
                for name, value in style_outlines.items()}
    relevant: set[str] = set()
    style_hint = re.compile(r"(?:song|lyrics?|karaoke|(?<![A-Za-z])(?:op|ed)(?![A-Za-z])|sign)", re.I)
    for event in events:
        style_key = str(event.style or "").casefold()
        style_row = outlines.get(style_key)
        if style_row is None:
            continue
        style_name, outline = style_row
        try:
            too_thin = float(outline) < float(min_outline)
        except (TypeError, ValueError):
            continue
        if too_thin and (event.action == "COLLAPSED_CLEAN" or style_hint.search(style_name)):
            relevant.add(style_name)
    return relevant


def candidates_x(event: AssEventInput) -> float:
    position = _event_position(event)
    return position[0] if position is not None else float("inf")


__all__ = [
    "AssEventInput", "SanitizedEvent", "SanitizeResult", "classify_effect_risk",
    "extract_safe_position_prefix", "sanitize_ass_events", "find_styles_needing_outline",
    "SAFE_KEEP_WHITELIST_TAGS",
    "DIALOGUE_SAFE_INLINE_TAGS", "FRAGILE_EFFECT_TAGS", "SAFE_KEEP", "COLLAPSE_TO_CLEAN",
    "VECTOR_DRAWING", "KEEP_ORIGINAL", "DROPPED_OVERLAP_VECTOR",
    "DROPPED_STANDALONE_VECTOR", "DROPPED_ROMAJI_KARAOKE", "PER_CHAR_REASSEMBLED",
]
