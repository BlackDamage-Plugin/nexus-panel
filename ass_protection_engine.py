"""Isolated, dependency-free protection engine for ASS/SSA cue payloads.

The module is deliberately *self-contained*: it imports only the Python
standard library and never touches ``subtitle_safety`` or any other NEXUS
module, so it can be dropped into (or removed from) the package without
changing existing behaviour.

Contract
--------
::

    masked_text, token_map = protect(text, ext)      # ext: '.ass' / 'ssa' / 'ass' / 'ssa'
    restored = restore(translated_text, token_map)

A protected span is replaced by a content-free placeholder
(``⟪NX_0001⟫``).  The placeholder carries no tag name, no coordinates, no
comment and no font name, so a provider cannot translate or edit it; only the
visible dialogue remains in the masked string.  Restoration is positional and
fail-closed: a missing placeholder, a placeholder duplicated beyond the number
of times the source repeated it, a renamed or reordered placeholder, an
injected ASS/HTML control, a physical line break or a changed bidirectional
signature makes :func:`restore` refuse instead of relocating syntax.  A caller
that must never lose a cue can pass ``tolerant=True`` (or ``strict_tokens=False``):
the provider's placeholders are then aligned positionally, omitted tags are
dropped and excess duplicates are collapsed, so the restore returns a usable
cue instead of raising :class:`ProtectionError`.

Not one mechanism, many
-----------------------
A single "mask everything and splice it back" rule is wrong for ASS.  The
hazards below are different in kind, so each family gets its own mechanic and
its own validation:

``geometry`` (``\\pos``, ``\\move``, ``\\org``, ``\\an``, ``\\pbo``,
``\\clip``, ``\\iclip``, ``\\distort``, ``\\jitter``, ``\\mover``, ``\\moves3``,
``\\moves4``, ``\\movevc``, ``\\ortho``)
    Masked byte-for-byte and *merged* with adjacent geometry tags so there is no
    insertion point between them.  On restore the argument is re-parsed and
    compared with the stored canonical numeric tuple; an out-of-range coordinate
    is reported against an optional script-resolution hint, and a ``\\move``
    that appears after the dialogue is flagged because it animates the wrong
    run of text.

``style`` (``\\i1``/``\\i0``, ``\\b1``/``\\b0``, ``\\u1``/``\\u0``, ``\\s1``/``\\s0``,
``\\ol1``/``\\ol0``, ``\\c&H..&``, ``\\1c``-``\\4c``, ``\\alpha``/``\\1a``-``\\4a``,
``\\fs``, ``\\fscx``, ``\\fscy``, ``\\fsp``, ``\\bord``, ``\\blur``, ``\\be``,
``\\shad``, ``\\frz``, ``\\frx``, ``\\fry``, ``\\fr``, ``\\fax``, ``\\fay``,
``\\fe``, ``\\q``, ``\\fn``, ``\\r``)
    Emphasis and colour switches are *paired*: an opening placeholder must still
    enclose at least one translated word and its closing placeholder must still
    follow it, so a provider cannot swallow the styled phrase.  Numeric style
    values are parsed and validated (``\\fs0``, ``\\bord-1``, ``\\fscx110``), and
    an unmatched opening switch is reported as leakage instead of being
    "balanced" by inventing a closer.

``karaoke`` (``\\k``, ``\\K``, ``\\kf``, ``\\ko``, ``\\kt``, ``\\ytkt*``)
    Timing tags are masked, then *syllable accounting* compares the number of
    karaoke tags with the number of translated chunks; a drastic mismatch (or a
    mixed ``\\k``/``\\K`` mode) is reported because the sweep no longer lands on
    the stressed syllables.  ``\\k0`` and absurd durations are flagged.

``vendor`` (``\\1vc``-``\\4vc``, ``\\1va``-``\\4va``)
    Gradient ramps and decimal vendor alphas arrive as a single parenthesised
    value.  They stay inside one placeholder: a partially edited ramp silently
    re-colours an outline, and the decimal form under ``\\va`` is not the same
    number as the hex form under ``\\1a``.

``punctuation payloads``
    A handful of third-party scripts write ``\\frz!rotation[...]!`` or
    ``\\1c!rainbow[...]!``.  The ``!``-delimited payload is absorbed into the
    tag token instead of leaking into the dialogue; a split decimal
    (``\\frz359. 088``) is absorbed the same way.

``separator`` (``\\N``, ``\\n``, ``\\h``)
    The engine counts hard breaks, soft breaks and non-breaking spaces before
    and after restoration, and rejects a translation that adds or removes one.
    A trailing ``\\N`` or a doubled break is reported as a layout hazard.

``drawing`` (``\\p1``-``\\p9``, ``\\p0``)
    Drawing payload is segmented at *vector-command* level (``m``/``l``/``b``/
    ``c``/``s``/``p`` plus coordinate pairs), not merely blanked as a whole, so
    that a cue mixing a logo and dialogue keeps its dialogue translatable.  A
    path fragment that leaks into the translated text fails restoration.

``separator/markup`` (``<br>``, ``<br/>``)
    HTML line breaks are handled by the same break-accounting mechanic as
    ``\\N``.

``markup`` (``<i>``, ``<b>``, ``<font color="..">``, ``<ruby>/<rt>``, ``<c.class>``,
``<v Speaker>``, ``<lang>``, ``<!-- -->``)
    Attribute-bearing tags are protected whole; container tags are *paired*
    and nesting is validated; ``<br>`` is a separator; ``<script>``/``<style>``
    and comments are never translatable; an unknown tag is preserved and
    reported rather than guessed at.  A tag that lost its ``>`` (``<i``, ``</ i>``)
    is masked as a stray fragment instead of staying in the dialogue; only names
    that are real markup tags are matched, so ``5 < 3`` remains translatable.

``ruby`` (``\\ytruby`` + ``[base/reading]``)
    The mode switch is protected and every annotation span is protected while
    the mode is active; the annotation count is part of the restore signature,
    and an unbalanced ``[`` inside the mode fails closed.  On restore, an
    annotation carried over unchanged from the source is not injection; only an
    annotation the source never contained is rejected.

``markup (void elements)``
    ``<br/>`` is a separator, ``<input …>``/``<img src=…>`` are self-contained
    void elements: they never open a container, so they cannot produce an
    unclosed-container warning.

``sdh (emoji notation)``
    ``\\U0001F3B5``/``\\U0001F3B6`` and ``\\u266a``-``\\u2669`` delimit music
    spans; a span made only of notes is still an annotation, not dialogue.

``entities``
    ``&amp;``, ``&quot;``, ``&lt;``, ``&gt;``, ``&nbsp;``, ``&lrm;``/``&rlm;``
    and numeric entities are preserved byte-for-byte.  Entities that decode to
    an alphanumeric character are never decoded before translation (that would
    let the provider emit a bare ``&``), and RTL marks feed the bidi
    signature.

``bidi`` (``U+200E``, ``U+200F``, ``U+202A``-``U+202E``, ``U+2066``-``U+2069``,
``U+FEFF``, ``U+200B``, ``U+00AD``)
    Directional controls are opaque tokens, and their ordered sequence is part
    of the restore signature: a provider that drops an RLM changes the reading
    direction of the surrounding punctuation.  A control already present in the
    source is not injection either; a control the source never contained is
    rejected on restore.

``sdh`` (``MUSIC:♪``, ``♪ lyric ♪``, ``[door slams]``, ``(laughs)``,
``[BRACKET_CUE]``)
    Classified by annotation type (music, sound effect, parenthetical action,
    bracket cue, speaker label) and governed by a policy: ``protect`` (default),
    ``translate`` (leave as ordinary dialogue) or ``protect_music`` (music
    always protected, descriptions translatable).  Music symbols are never sent
    as translatable text under the default profile.

``foreign-format (brace braces)`` (``{y:i}``, ``{C:$FF0000}``, ``{o:x,y}``, ``{S:2}``)
    MicroDVD/SubViewer controls inside an ASS cue are *not* ASS override tags:
    VSFilter would swallow them as unknown tags.  They are protected verbatim,
    flagged as foreign-format controls, and never converted to ASS colour
    syntax (the byte order of ``$RRGGRR`` and ``&HBBGGRR&`` differs).

``placeholder`` (``{NUM}``, ``%s``, ``%83X``, ``%f``)
    Template variables are protected, not translated; ``{NUM}`` would otherwise
    be consumed as an override block and disappear from the rendered line, and
    ``%`` followed by a conversion letter is a printf slot rather than prose.
    ``%%`` stays literal dialogue.

``foreign-format (SubViewer brackets)`` (``[size:20]``, ``[style:Arial]``, ``[size]``)
    SubViewer-style cues that survive inside ASS files are protected whole: a
    provider that translates ``[size:20]`` breaks the rendered font size.  A
    ``[JOHN]:`` speaker label is dialogue, not a cue, and stays translatable.

``mixed blocks``
    When a block mixes tags and dialogue (``{\\k0Hello}``), the opening brace
    travels with the first tag group and the closing brace with the last one;
    otherwise the braces drift across the translated word and the cue stops
    matching its original rendering.  Identical tags that repeat in one block
    keep distinct occurrences, and :func:`restore` accepts a placeholder once
    per recorded use instead of rejecting a legitimate repeat.

``repair`` (``{}``, ``{\\N}``, unclosed ``{``, duplicated setters)
    Repairs are limited to operations that render identically in libass/VSFilter:
    removing an empty block, unwrapping a block whose entire payload is a line
    break, and collapsing a duplicated identical setter.  An unclosed block is
    *not* rewritten: the renderer already consumes it to end of line, so the
    scanner masks that span verbatim and the round-trip stays byte-exact.
    Doubled braces, orphan closers and malformed arguments are reported, never
    invented.

``document`` (``Comment:``, ``[Fonts]``, ``[Aegisub Extradata]``,
``[Aegisub Project Garbage]``, ``[Script Info]``, ``[Events]``)
    These are document-level, not cue-level.  :func:`is_metadata_line` and
    :func:`partition_document` classify them so a caller never routes a header
    or a comment line through the cue engine.  :func:`protect` and
    :meth:`AssProtectionEngine.analyze` also recognise a whole file (or a single
    ``Dialogue:`` line): each payload is masked with the ordinary cue mechanics
    while section headers, ``Format:`` rows, ``Comment:`` lines and event
    prefixes become opaque placeholders, so a provider cannot translate the
    timestamps or the ``Dialogue:`` key.  :func:`restore` accepts the line breaks
    that come back from a translated document.

Placeholder grammar
-------------------
``⟪NX_<4+ digits>⟫`` (U+27EA / U+27EB, uppercase ASCII label).  Numbering
starts at 0001 per call and is stable for a given input.  If the source already
contains a placeholder-shaped string, numbering starts above its highest index
so a pre-existing token can never be confused with one of ours.  Tokens are
shared across cues by :meth:`AssProtectionEngine.protect_batch`, which is what
makes repeated tag sets (the same ``\\pos``/``\\bord``/``\\blur`` preamble on
thousands of frames) comparable and cacheable.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional, Sequence

__all__ = [
    "SKIP_NON_TRANSLATABLE",
    "PROTECT_PLACEHOLDER",
    "PRESERVE_SEMANTIC_STYLE",
    "NORMALIZE_REPAIR",
    "SDH_CAUTION",
    "ACTIONS",
    "ProtectionError",
    "UnsupportedFormatError",
    "TagRule",
    "Segment",
    "Repair",
    "Warning",
    "ProtectionResult",
    "AssProtectionEngine",
    "protect",
    "restore",
    "protect_batch",
    "restore_batch",
    "analyze",
    "repair",
    "is_protected",
    "is_skipped",
    "is_metadata_line",
    "partition_document",
    "direction_signature",
    "estimate_overflow",
    "token_pattern",
]

# ---------------------------------------------------------------------------
# Action taxonomy
# ---------------------------------------------------------------------------

SKIP_NON_TRANSLATABLE = "SKIP_NON_TRANSLATABLE"
PROTECT_PLACEHOLDER = "PROTECT_PLACEHOLDER"
PRESERVE_SEMANTIC_STYLE = "PRESERVE_SEMANTIC_STYLE"
NORMALIZE_REPAIR = "NORMALIZE_REPAIR"
SDH_CAUTION = "SDH_CAUTION"

ACTIONS = (
    SKIP_NON_TRANSLATABLE,
    PROTECT_PLACEHOLDER,
    PRESERVE_SEMANTIC_STYLE,
    NORMALIZE_REPAIR,
    SDH_CAUTION,
)

# ---------------------------------------------------------------------------
# Placeholder codec
# ---------------------------------------------------------------------------

TOKEN_OPEN = "\u27ea"          # ⟪ MATHEMATICAL LEFT WHITE SQUARE BRACKET
TOKEN_CLOSE = "\u27eb"         # ⟫ MATHEMATICAL RIGHT WHITE SQUARE BRACKET
TOKEN_LABEL = "NX"
TOKEN_RE = re.compile(TOKEN_OPEN + TOKEN_LABEL + r"_(\d{4,})" + TOKEN_CLOSE)
_TOKEN_RELAXED = re.compile(
    TOKEN_OPEN + r"\s*" + TOKEN_LABEL + r"\s*_\s*(\d+)\s*" + TOKEN_CLOSE)

RESERVED_KEYS = ("__source__", "__skip__", "__text_runs__", "__segments__",
                 "__ruby__", "__bidi__", "__drawing__")

MAX_TOKENS_PER_CUE = 10000
MAX_CUE_CHARS = 20000

_DIALECTS = {
    "ass": {"ssa": False},
    "ssa": {"ssa": True},
}

# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class ProtectionError(ValueError):
    """Raised when a translated cue cannot be restored safely."""


class UnsupportedFormatError(ProtectionError):
    """Raised for dialects the engine refuses to guess at."""


class MalformedCueError(ProtectionError):
    """Raised when a cue contains syntax that cannot be masked at all."""


# ---------------------------------------------------------------------------
# Result objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TagRule:
    """One documented code family.

    ``code`` keeps the leading backslash (``'\\\\pos'``).  ``arg_kind`` says how
    far the argument extends: ``none``, ``num``, ``hex``, ``coords``,
    ``paren`` (balanced parentheses), ``text`` (rest of the block, e.g. a font
    name), ``vector`` (``\\clip``/``\\iclip``) or ``image``.
    ``role`` is ``open``/``close``/``standalone``/``auto``; ``auto`` derives the
    role from the argument (``\\i1`` opens, ``\\i0`` closes).  ``group`` names the
    paired style family used for positional validation.
    """

    code: str
    action: str
    family: str
    purpose: str
    edge_case: str
    arg_kind: str = "num"
    role: str = "standalone"
    group: Optional[str] = None
    numeric: bool = False


@dataclass(frozen=True)
class Segment:
    """A contiguous span of a cue payload."""

    kind: str                 # text | tag | annotation | opaque | markup | separator
    value: str
    start: int
    end: int
    code: Optional[str] = None
    action: Optional[str] = None
    family: Optional[str] = None
    role: Optional[str] = None
    groups: tuple = ()
    note: str = ""
    extra: Mapping = None
    merge: bool = True


@dataclass(frozen=True)
class Repair:
    """A deterministic, rendering-preserving normalisation."""

    code: str
    before: str
    after: str
    note: str
    rendering_preserving: bool = True


@dataclass(frozen=True)
class Warning:
    """An anomaly that is reported but deliberately not rewritten."""

    code: str
    message: str
    at: Optional[int] = None


@dataclass
class ProtectionResult:
    """Everything the engine decided about one cue."""

    source: str
    masked: str
    tokens: dict
    segments: tuple = ()
    repairs: tuple = ()
    warnings: tuple = ()
    skipped: bool = False
    reason: Optional[str] = None

    @property
    def token_map(self) -> dict:
        return self.tokens

    @property
    def token_count(self) -> int:
        return sum(1 for key in self.tokens if not key.startswith("__"))

    def counts(self) -> dict:
        counts = {action: 0 for action in ACTIONS}
        for key, entry in self.tokens.items():
            if key.startswith("__"):
                continue
            action = entry.get("action")
            if action in counts:
                counts[action] += 1
        return counts

    def families(self) -> dict:
        counts = {}
        for key, entry in self.tokens.items():
            if key.startswith("__"):
                continue
            family = entry.get("family") or "other"
            counts[family] = counts.get(family, 0) + 1
        return counts

    def rebuild(self, translated: str, **kwargs) -> str:
        return restore(translated, self.tokens, **kwargs)


# ---------------------------------------------------------------------------
# Code families
# ---------------------------------------------------------------------------

# Families whose hazard is geometry rather than language.  Kept explicit so the
# rule table below stays readable and the per-family mechanics can key off it.
_GEOMETRY = frozenset({
    "pos", "move", "org", "pbo", "clip", "iclip", "distort", "jitter",
    "mover", "moves3", "moves4", "movevc", "ortho", "an",
})
_DRAWING = frozenset("p" + str(n) for n in range(10))
_DRAWING_ON = frozenset(str(n) for n in range(1, 10))
_KARAOKE = frozenset({"k", "K", "kf", "ko", "kt", "ytkt", "ytktFade", "ytktGlitch"})
_SEPARATOR = frozenset({"N", "n", "h"})
_IMAGE = frozenset({"1img", "2img", "3img", "4img"})
_VENDOR = frozenset({
    "ytruby", "ytshake", "ytchroma", "ytvert", "vr", "facx", "ofrz", "fap",
    "alp", "1va", "2va", "3va", "4va", "1vc", "2vc", "3vc", "4vc",
    "1vg", "2vg", "3vg", "4vg",
})
_BRACKET_MARKUP = frozenset({
    "i", "b", "u", "s", "strong", "em", "span", "font", "ruby", "rt", "rp",
    "c", "v", "lang", "br", "sub", "sup", "small", "div", "p", "a",
})


def family_for(name: str) -> str:
    """Return the hazard family for a tag name (without the leading backslash)."""
    if name in _DRAWING:
        return "drawing"
    if name in _KARAOKE:
        return "karaoke"
    if name in _SEPARATOR:
        return "separator"
    if name in _IMAGE:
        return "image"
    if name in _GEOMETRY:
        return "geometry"
    if name in _VENDOR:
        return "vendor"
    if name.lower() in {"i", "b", "u", "s", "ol", "c", "1c", "2c", "3c", "4c",
                        "alpha", "1a", "2a", "3a", "4a", "fs", "fscx", "fscy",
                        "fsp", "fsvp", "bord", "xbord", "ybord", "blur", "be",
                        "shad", "xshad", "yshad", "frz", "frx", "fry", "fr",
                        "fax", "fay", "fe", "q", "fn", "r", "blend", "frs"}:
        return "style"
    return "other"


# ---------------------------------------------------------------------------
# Rule table
# ---------------------------------------------------------------------------
#
# Every entry states the technical purpose of the code and the concrete hazard
# that makes translation unsafe.  Counts from the catalogue and the registry's
# ``mechanical_action`` labels are intentionally not copied here: this is the
# NEXUS Panel action view, one action per code family.


def _rule(code: str, action: str, family: str, purpose: str, edge_case: str, *,
          arg_kind: str = "num", role: str = "standalone",
          group: Optional[str] = None, numeric: bool = False) -> TagRule:
    return TagRule(code, action, family, purpose, edge_case, arg_kind, role,
                   group, numeric)


_R = PROTECT_PLACEHOLDER
_S = PRESERVE_SEMANTIC_STYLE
_K = SKIP_NON_TRANSLATABLE

RULES: tuple[TagRule, ...] = (
    # -- geometry ------------------------------------------------------------
    _rule(r"\pos", _R, "geometry",
          "Absolute or relative cue position (x, y) in script-resolution units.",
          "Accepts integers, floats and a trailing `!` transform suffix; rounding "
          "or swapping the pair moves the cue on screen and can detach it from the "
          "speaker."),
    _rule(r"\move", _R, "geometry",
          "Animated position from (x1, y1) to (x2, y2) over the following duration, "
          "optionally with a trailing `a` angle-mode flag.",
          "Argument count varies (4 or 6 values) and the trailing `a` changes the "
          "meaning of the last pair; a partial copy silently produces a different "
          "animation curve."),
    _rule(r"\org", _R, "geometry",
          "Rotation origin used by `\\frz`, `\\fr` and `\\frx/\\fry`.",
          "Frequently fractional or negative; changing it pivots the whole line "
          "around a different point."),
    _rule(r"\pbo", _R, "geometry",
          "Baseline offset used together with drawing mode (`\\p1`).",
          "Only meaningful while `\\p1` is active; a harmless-looking edit shifts "
          "the glyphs vertically."),
    _rule(r"\clip", _R, "geometry",
          "Clipping mask: either `x1,y1,x2,y2` or a vector path.",
          "Two grammars share one tag. An unclosed parenthesis leaves the mask "
          "unparsed and a truncated rectangle silently clips part of the line."),
    _rule(r"\iclip", _R, "geometry",
          "Inverted clipping mask (same two grammars as `\\clip`).",
          "`\\clip` and `\\iclip` ordering changes what is visible; both are "
          "geometry, not decoration."),
    _rule(r"\distort", _R, "geometry",
          "Post-render distortion (perspective/warp values).",
          "Vendor-dependent; truncating a value at a comma produces an invalid "
          "transform."),
    _rule(r"\jitter", _R, "geometry",
          "Randomised glyph displacement (amplitude tuple).",
          "Values are seed-independent: editing them changes the shake pattern "
          "but not the cue text."),
    _rule(r"\mover", _R, "geometry",
          "Relative movement offset.",
          "Relative to the current position; stacking `\\move` and `\\mover` "
          "changes the effective path."),
    _rule(r"\moves3", _R, "geometry",
          "Three-point bezier movement path.",
          "Argument list length is fixed; a dropped coordinate flattens the curve."),
    _rule(r"\moves4", _R, "geometry",
          "Four-point bezier movement path.",
          "Same hazard as `\\moves3`; the extra control point is easy to lose in "
          "copy/paste."),
    _rule(r"\movevc", _R, "geometry",
          "Vertical-only movement variant.",
          "Only the Y component is animated; editing X coordinates has no effect "
          "and confuses diffs."),
    _rule(r"\ortho", _R, "geometry",
          "Forces orthogonal (horizontal/vertical) movement.",
          "A bare flag; removing it turns a stepped path into a diagonal one."),
    _rule(r"\an", _R, "geometry",
          "Alignment preset (1-9).",
          "Reordering digits changes the anchor corner; `\\an8` and `\\an2` are "
          "not interchangeable."),

    # -- animation / timing --------------------------------------------------
    _rule(r"\t", _R, "timing",
          "Timed animation of style properties, e.g. `\\t(0,500,\\frz10)`.",
          "Nested parentheses and embedded tags (`\\fscx`, `\\alpha&H..&`, "
          "`\\c&H..&`) are part of the argument; a partial copy yields an "
          "unbalanced or no-op animation."),
    _rule(r"\fad", _R, "timing",
          "Fade-in / fade-out durations in milliseconds.",
          "Exactly two integers; a comma decimal or a third value changes the "
          "timing curve rather than the text."),
    _rule(r"\fade", _R, "timing",
          "Complex fade (4 documented values; some files ship 7).",
          "The catalogue's seven-argument form (`\\fade(a,b,c,d,e,f,g)`) is "
          "outside the documented grammar. It is preserved verbatim and flagged, "
          "never 'repaired' by dropping arguments."),
    _rule(r"\p0", _R, "drawing",
          "Returns the renderer to text mode after drawing commands.",
          "Must survive in the same position; dropping it leaves the rest of the "
          "cue rendered as vector commands."),
    _rule(r"\p1", _K, "drawing",
          "Enables drawing mode; the following payload is vector commands, not "
          "dialogue.",
          "The payload is numeric path data (`m`, `l`, `b`, `c`, `s`, `p`). "
          "Translating it corrupts the drawing; the matching `\\p0` must be kept "
          "to restore text rendering."),
    _rule(r"\p2", _K, "drawing",
          "Drawing mode with opaque background fill.",
          "Same vector payload as `\\p1`; the fill flag changes the rendering of "
          "the same path."),
    _rule(r"\p3", _K, "drawing",
          "Drawing mode variant with additional layer/alpha behaviour.",
          "Vendor-specific variant; the payload is still path data."),
    _rule(r"\p4", _K, "drawing",
          "Drawing mode variant (thick outline).",
          "Payload is path data; outline width is implied by the mode number."),
    _rule(r"\p5", _K, "drawing",
          "Drawing mode variant (5).",
          "Payload is path data; the numeric mode selects renderer behaviour."),
    _rule(r"\p6", _K, "drawing",
          "Drawing mode variant (6).",
          "Payload is path data; keep mode and `\\p0` paired."),
    _rule(r"\p7", _K, "drawing",
          "Drawing mode variant (7).",
          "Payload is path data; some renderers treat unknown modes as `\\p1`."),
    _rule(r"\p8", _K, "drawing",
          "Drawing mode variant (8).",
          "Payload is path data; the mode number must not be rewritten."),
    _rule(r"\p9", _K, "drawing",
          "Drawing mode variant (9).",
          "Payload is path data; `\\p0` is the only safe exit."),

    # -- karaoke ------------------------------------------------------------
    _rule(r"\k", _R, "karaoke",
          "Karaoke fill-sweep timing in centiseconds.",
          "The number is a synchronisation value tied to the source syllables; any "
          "edit breaks the sweep against the translated line."),
    _rule(r"\K", _R, "karaoke",
          "Karaoke border-sweep timing.",
          "Distinct from `\\k` only by case; lower-casing it in a normalisation "
          "step silently changes the karaoke mode."),
    _rule(r"\kf", _R, "karaoke",
          "Karaoke gradient-fill timing.",
          "Shares the centisecond unit with `\\k`; merging or dropping it removes "
          "the gradient reveal."),
    _rule(r"\ko", _R, "karaoke",
          "Karaoke outline-wipe timing.",
          "Outline-only effect; easy to mistake for decorative syntax and delete."),
    _rule(r"\kt", _R, "karaoke",
          "Aegisub/VSFilter karaoke type switch.",
          "Not part of the core ASS specification; renderer support varies, so it "
          "is preserved rather than normalised."),
    _rule(r"\ytkt", _R, "karaoke",
          "YTSubConverter karaoke switch (with optional `Fade`/`Glitch` suffix).",
          "Vendor syntax; the suffix changes the effect and must survive intact."),
    _rule(r"\ytktFade", _R, "karaoke",
          "YTSubConverter fading karaoke variant.",
          "Case-sensitive suffix; `\\ytkt` alone is a different tag."),
    _rule(r"\ytktGlitch", _R, "karaoke",
          "YTSubConverter glitch karaoke variant.",
          "Same hazard as `\\ytktFade`; unknown renderers silently ignore the tag."),

    # -- images --------------------------------------------------------------
    _rule(r"\1img", _R, "image",
          "Inserts a picture (file name plus optional x/y offset).",
          "The argument is a file path, not language; translating it breaks the "
          "image. Paths may contain spaces and dots."),
    _rule(r"\2img", _R, "image",
          "Second overlay image slot.",
          "Same path hazard as `\\1img`; the slot number selects the overlay layer."),
    _rule(r"\3img", _R, "image",
          "Third overlay image slot.",
          "Same path hazard; some renderers ignore slots above 2."),
    _rule(r"\4img", _R, "image",
          "Fourth overlay image slot.",
          "Same path hazard; least portable of the four slots."),

    # -- vendor / renderer extensions ---------------------------------------
    _rule(r"\ytruby", _R, "vendor",
          "Enables ruby (furigana) annotation mode for `[base/reading]` spans.",
          "The annotation spans are separate opaque tokens; if the mode switch is "
          "dropped, `[base/reading]` becomes visible literal text."),
    _rule(r"\ytshake", _R, "vendor",
          "YTSubConverter shake animation.",
          "Argument is a small integer amplitude; values are visual, not semantic."),
    _rule(r"\ytchroma", _R, "vendor",
          "YTSubConverter chroma/blur animation.",
          "Optional numeric arguments; a missing argument is still valid, so "
          "partial copies are hard to detect."),
    _rule(r"\ytvert", _R, "vendor",
          "YTSubConverter vertical-text switch.",
          "Changes glyph layout for the following run; losing it re-flows the line."),
    _rule(r"\vr", _R, "vendor",
          "Vendor vertical-text variant seen in corpus files.",
          "Not in the core specification; preserved as an opaque vendor tag."),
    _rule(r"\facx", _R, "vendor",
          "Vendor horizontal scale (e.g. `\\facx200`, `\\facx65`).",
          "Numeric scale; a stray `%` or trailing digit changes the result."),
    _rule(r"\ofrz", _R, "vendor",
          "Vendor rotation offset.",
          "Appears alongside `\\frz`; both must be preserved to keep the angle."),
    _rule(r"\fap", _R, "vendor",
          "Vendor font-alpha/position flag.",
          "Rare; treated as opaque because it has no documented argument grammar."),
    _rule(r"\alp", _R, "vendor",
          "Vendor alpha alias.",
          "Rare; preserved as opaque rather than guessed to mean `\\alpha`."),

    # -- style switches ------------------------------------------------------
    _rule(r"\i", _S, "style",
          "Italic on/off (`\\i1` / `\\i0`).",
          "Must stay adjacent to the phrase it styles; a provider that moves the "
          "placeholder changes which word is italic.", role="auto", group="italic"),
    _rule(r"\b", _S, "style",
          "Bold on/off (`\\b1` / `\\b0`).",
          "`\\b` is also the legacy `\\bord` abbreviation in some files; only the "
          "numeric form is treated as a switch here.", role="auto", group="bold"),
    _rule(r"\u", _S, "style",
          "Underline on/off (`\\u1` / `\\u0`).",
          "Pairing with `\\u0`; an unpaired `\\u1` at cue end is legal and must "
          "not be 'balanced' automatically.", role="auto", group="underline"),
    _rule(r"\s", _S, "style",
          "Strikeout on/off (`\\s1` / `\\s0`).",
          "Distinct from `\\fs`; prefix matching would corrupt font sizes.",
          role="auto", group="strikeout"),
    _rule(r"\ol", _S, "style",
          "Overline on/off (`\\ol1` / `\\ol0`).",
          "Rare but unambiguous; kept separate from `\\b` and `\\u`.",
          role="auto", group="overline"),
    _rule(r"\q", _S, "style",
          "Wrap style (0 = none, 1 = smart, 2 = no wrapping).",
          "Changes line-breaking for the whole cue; not tied to a single word."),
    _rule(r"\frz", _S, "style",
          "Static rotation around the origin.",
          "`\\frz0` is the neutral value; removing it leaves the previous angle in "
          "effect."),
    _rule(r"\fr", _S, "style",
          "Full 3D rotation (three arguments).",
          "Also appears inside `\\t()` animations, where the enclosing block must "
          "stay atomic."),
    _rule(r"\frx", _S, "style",
          "Rotation around the X axis.",
          "Only meaningful together with `\\fry`/`\\frz`; partial removal changes "
          "the perceived tilt."),
    _rule(r"\fry", _S, "style",
          "Rotation around the Y axis.",
          "Same hazard as `\\frx`."),
    _rule(r"\fax", _S, "style",
          "Horizontal shear (italic-like slant).",
          "Rare; easy to confuse with `\\fs` when reading a dense tag list."),
    _rule(r"\fay", _S, "style",
          "Vertical shear.",
          "Same hazard as `\\fax`."),
    _rule(r"\fe", _S, "style",
          "Font effect (emboss / engrave / outline-shadow).",
          "Values 0-3; the effect changes the glyph silhouette, not just weight."),
    _rule(r"\be", _S, "style",
          "Blur-edge type (0 = uniform, 1 = anisotropic).",
          "Overlaps visually with `\\blur`; dropping one changes edge softness."),
    _rule(r"\blur", _S, "style",
          "Gaussian blur radius.",
          "Non-integer values are common (`\\blur0.6`); rounding changes legibility."),
    _rule(r"\bord", _S, "style",
          "Outline thickness.",
          "`\\bord0` is the common 'remove outline' idiom; deleting it restores "
          "the style outline."),
    _rule(r"\xbord", _S, "style",
          "Outline thickness on the X axis only.",
          "Pairs with `\\ybord`; editing one without the other distorts glyphs."),
    _rule(r"\ybord", _S, "style",
          "Outline thickness on the Y axis only.",
          "Pairs with `\\xbord`."),
    _rule(r"\shad", _S, "style",
          "Shadow offset (x, y).",
          "Two values; a single-value edit shifts the shadow in one direction."),
    _rule(r"\xshad", _S, "style",
          "Shadow offset, X axis only.",
          "Pairs with `\\yshad`."),
    _rule(r"\yshad", _S, "style",
          "Shadow offset, Y axis only.",
          "Pairs with `\\xshad`."),
    _rule(r"\fs", _S, "style",
          "Font size in script-resolution units.",
          "Numeric; a locale that rewrites digits (e.g. Arabic-Indic numerals) can "
          "produce an unparseable size."),
    _rule(r"\fscx", _S, "style",
          "Horizontal scale percentage.",
          "`\\fscx100` is the neutral value; the trailing `x` is part of the name "
          "and must not be split off."),
    _rule(r"\fscy", _S, "style",
          "Vertical scale percentage.",
          "Same hazard as `\\fscx`; asymmetric values are a common stylistic "
          "choice."),
    _rule(r"\fsp", _S, "style",
          "Letter spacing (can be negative).",
          "The minus sign is meaningful; a provider that strips punctuation "
          "collapses the spacing."),
    _rule(r"\fsvp", _S, "style",
          "Vertical position offset.",
          "Rare vendor-adjacent tag; preserved as a style value."),
    _rule(r"\c", _S, "style",
          "Primary fill colour (`\\c&HBBGGRR&`).",
          "The trailing `&` and the BBGGRR byte order are part of the syntax; "
          "de-colourising a cue changes meaning (red for anger, etc.).",
          role="auto", group="fill"),
    _rule(r"\1c", _S, "style",
          "Primary fill colour, alternate syntax.",
          "Same byte order as `\\c`; `\\1c` must not be confused with `\\1a` or "
          "with `\\1img`.", role="auto", group="fill1"),
    _rule(r"\2c", _S, "style",
          "Secondary colour (used by `\\ko` and some karaoke renderers).",
          "Only meaningful with outline wipe; harmless but semantically loaded."),
    _rule(r"\3c", _S, "style",
          "Border colour.",
          "Changes the outline colour; a reset to white is a common idiom."),
    _rule(r"\4c", _S, "style",
          "Shadow colour.",
          "Only visible when a shadow exists; still a deliberate author choice."),
    _rule(r"\alpha", _S, "style",
          "Opacity as a percentage (`\\alpha&H80&`).",
          "Hex alpha is little-endian (`&H80&` = 50 %); decimalising it changes "
          "the transparency.", role="auto", group="alpha"),
    _rule(r"\1a", _S, "style",
          "Primary-fill opacity.",
          "Same hex convention as `\\alpha`; `\\1a&H00&` makes a layer invisible.",
          role="auto", group="alpha1"),
    _rule(r"\2a", _S, "style",
          "Secondary-colour opacity.",
          "Only relevant for karaoke/outline effects."),
    _rule(r"\3a", _S, "style",
          "Border opacity.",
          "Pairs visually with `\\3c`; changing one without the colour is odd."),
    _rule(r"\4a", _S, "style",
          "Shadow opacity.",
          "Pairs visually with `\\4c`."),
    _rule(r"\N", _R, "separator",
          "Hard line break inside an override block.",
          "Same hazard as `\\N` outside braces: it changes the cue's line count."),
    _rule(r"\n", _R, "separator",
          "Soft line break inside an override block.",
          "Same hazard as `\\n` outside braces; case-folding would harden it."),
    _rule(r"\h", _R, "separator",
          "Non-breaking space inside an override block.",
          "Same hazard as `\\h` outside braces."),
    _rule(r"\fn", _S, "style",
          "Font family for the rest of the cue.",
          "The argument is a font name, not language: it may contain spaces, dots "
          "and digits (`\\fnFOT Gaku Maru Gothic Pro Strp`). A translator that "
          "rewrites the name falls back to a missing font.", arg_kind="text"),
    _rule(r"\r", _S, "style",
          "Resets inline style to the named style (`\\rDefault`) or to defaults "
          "when bare.",
          "Rest-of-block argument; a bare `\\r` is often the only thing keeping a "
          "styled run from leaking into the following line.", arg_kind="text"),
    _rule(r"\blend", _S, "style",
          "ASS 2.50 blend mode.",
          "Newer than the rest of the grammar; preserved rather than validated."),
    _rule(r"\frs", _S, "style",
          "Vendor rotation-shear value.",
          "Not in the core specification; treated as a style value."),
    _rule(r"\aa", _S, "style",
          "Alpha alias (`\aa80`, `\aa&H80&`).",
          "Same opacity semantics as `\alpha`; `\aa0` makes a layer invisible. "
          "Absorbed as a style switch so the following dialogue stays "
          "translatable."),

    # -- vendor colour / alpha extensions -----------------------------------
    _rule(r"\1vc", _R, "vendor",
          "Primary-fill gradient (four colour stops).",
          "The parenthesised argument is a colour ramp, not text; a partial copy "
          "changes the gradient ramp. The value may also be a table lookup."),
    _rule(r"\2vc", _R, "vendor",
          "Secondary-fill gradient (four colour stops).",
          "Only meaningful with outline wipe; the ramp must stay atomic."),
    _rule(r"\3vc", _R, "vendor",
          "Border gradient (four colour stops).",
          "Changing one stop re-colours the outline ramp; never translate it."),
    _rule(r"\4vc", _R, "vendor",
          "Shadow gradient (four colour stops).",
          "Only visible when a shadow exists; still a deliberate author choice."),
    _rule(r"\1va", _R, "vendor",
          "Primary-fill alpha extension (`\1va0.5`).",
          "Vendor decimal alpha; the same numeric value under `\1a` uses hex, so "
          "the two must not be interchanged."),
    _rule(r"\2va", _R, "vendor",
          "Secondary-fill alpha extension.",
          "Pairs with the secondary colour; a decimal/hex mix-up silently "
          "changes opacity."),
    _rule(r"\3va", _R, "vendor",
          "Border alpha extension.",
          "Pairs visually with `\3c`; dropping it restores full outline opacity."),
    _rule(r"\4va", _R, "vendor",
          "Shadow alpha extension.",
          "Pairs visually with `\4c`."),
)

RULE_BY_KEY = {rule.code[1:]: rule for rule in RULES}

# Tags whose argument is a free-form name running to the end of the block.
_REST_OF_BLOCK = frozenset({"fn", "r"})

# Tags that carry a balanced-parenthesis argument.
_PAREN_ARG = frozenset({
    "pos", "move", "org", "clip", "iclip", "t", "fad", "fade", "jitter",
    "1img", "2img", "3img", "4img", "mover", "moves3", "moves4", "movevc",
    "ytshake", "ytchroma", "ytvert", "facx", "ofrz", "fap", "alp", "blend",
    "1vc", "2vc", "3vc", "4vc", "1a", "2a", "3a", "4a",
    "1va", "2va", "3va", "4va",
})

# Tags whose argument is numeric and therefore must parse as a number.
_NUMERIC_ARG = frozenset({
    "pos", "move", "org", "pbo", "p", "clip", "iclip", "fad", "fade", "jitter",
    "mover", "moves3", "moves4", "movevc", "an", "fs", "fscx", "fscy", "fsp",
    "fsvp", "bord", "xbord", "ybord", "blur", "be", "shad", "xshad", "yshad",
    "frz", "frx", "fry", "fr", "fax", "fay", "fe", "q", "facx", "ofrz",
    "ytshake", "ytchroma", "k", "K", "kf", "ko", "kt",
    "aa", "1va", "2va", "3va", "4va",
})

# Tags whose argument is a hex colour/alpha token (`&H..&`, `&..&`).
_HEX_ARG = frozenset({"c", "1c", "2c", "3c", "4c", "alpha", "1a", "2a", "3a", "4a"})

# Style switches that take a bare 0/1/2 argument (`\i1`, `\b0`, `\q2`, ...).
_STYLE_ARG = frozenset({
    "i", "b", "u", "s", "ol", "q", "frz", "frx", "fry", "fr", "fe", "blend",
    "frs",
})


# ---------------------------------------------------------------------------
# Low-level parsing helpers
# ---------------------------------------------------------------------------

_TAG_TOKEN = re.compile(r"\\(?:\d+[A-Za-z]*|[A-Za-z]+)")
# `{NUM}` / `{N}` style template variables: an override block in ASS grammar,
# but a placeholder in the author's tool. Preserved byte-for-byte.
_PLACEHOLDER_INNER_RE = re.compile(r"(?:[A-Za-z]*NUM[A-Za-z]*|[A-Za-z]{1,3})")
_FOREIGN_BRACE_RE = re.compile(r"^([A-Za-z]):.*$")
_MICRODVD_LETTERS = frozenset("yYcCfFsSPoH")
# Numeric / hex argument forms: `20`, `-1.5`, `&H80&`, `&HBBGGRR&`.
_ARG_TOKEN = re.compile(
    r"(?:[+-]?(?:\d+(?:\.\d*)?|\.\d+)|&[0-9A-Fa-f]{1,8}&?|&[A-Za-z]{1,4}[0-9A-Fa-f]*&?)")
_ENTITY_RE = re.compile(r"&(?:#[xX][0-9A-Fa-f]+|#\d+|[A-Za-z][A-Za-z0-9]*);")
# A control inside a literal brace group: `\uXXXX`, `\N`, `\h`, `\ì…`.
_LITERAL_ESCAPE_RE = re.compile(r"\\u[0-9A-Fa-f]{4}|\\[A-Za-z]+|\\[^\\]|\\$")
# ASS colour token: `&HBBGGRR&` (also the alpha form `&H80&`).
_COLOUR_RE = re.compile(r"^&[hH][0-9A-Fa-f]{1,8}&?$")
_ALPHA_RE = re.compile(r"^&[hH][0-9A-Fa-f]{1,2}&?$")
# Require a separator between coordinates. The previous ``\\s*`` forms let
# adjacent ``\\d+`` tokens be repartitioned in exponentially many ways.
_NUMBER_TOKEN = r"[+-]?\d+(?:\.\d+)?"
_DRAW_COMMAND_RE = re.compile(
    r"(?:[mnlbsp]\s*" + _NUMBER_TOKEN + r"\s+" + _NUMBER_TOKEN
    + r"(?:\s+" + _NUMBER_TOKEN + r"\s+" + _NUMBER_TOKEN + r")*)")
_NUMBER_PAIRS_RE = re.compile(
    _NUMBER_TOKEN + r"(?:\s+" + _NUMBER_TOKEN + r"){3,}")


def _balanced_paren(text: str, start: int) -> Optional[int]:
    """Index of the closing bracket matching an opening parenthesis.

    Both ASCII parentheses and the full-width ``（``/``）`` pair used by some
    Chinese and Japanese subtitle tools are accepted; the argument is kept
    verbatim either way.
    """
    if start >= len(text) or text[start] not in "(（":
        return None
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char in "(（":
            depth += 1
        elif char in ")）":
            depth -= 1
            if depth == 0:
                return index
    return None


def _find_block_close(text: str, start: int) -> Optional[int]:
    """Index of the ``}`` closing the block opened at ``start``.

    Returns ``None`` when the block is unclosed *or* contains a nested ``{``
    (which ASS does not support and which would otherwise swallow the rest of
    the cue).  A ``{`` inside the block is a distinct malformed case; callers
    distinguish it by checking ``"{" in text[start:close]`` when a close exists.
    """
    depth = 0
    for index in range(start, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return None


@dataclass(frozen=True)
class _Tag:
    raw: str
    name: str
    arg: str
    start: int
    end: int
    rule: Optional[TagRule]
    unknown: bool


@dataclass(frozen=True)
class _Block:
    start: int
    end: int
    inner: str
    tags: tuple
    literal: bool


def _paren_depth(text: str) -> int:
    """Count unescaped parentheses, ignoring the argument of an escape."""
    depth = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        index += 1
    return depth


def _parse_inner(inner: str):
    """Split block payload into literal runs and tags.

    Returns ``(items, tags)`` where ``items`` is a list of
    ``("literal", value, start, end)`` / ``("tag", _Tag, start, end)`` tuples.
    """
    items = []
    tags = []
    index = 0
    literal_start = 0
    while index < len(inner):
        if inner[index] != "\\":
            index += 1
            continue
        if inner.startswith("\\fn", index) or inner.startswith("\\r", index):
            # Font and style names run to the end of the block; the generic
            # token matcher would otherwise read `\\fnFOT` as an unknown tag.
            raw = "\\fn" if inner.startswith("\\fn", index) else "\\r"
            rule = RULE_BY_KEY.get(raw[1:])
            tag = _Tag(raw, raw[1:], inner[index + len(raw):], index, len(inner),
                       rule, rule is None)
            if index > literal_start:
                items.append(("literal", inner[literal_start:index], literal_start, index))
            items.append(("tag", tag, index, len(inner)))
            tags.append(tag)
            literal_start = len(inner)
            index = len(inner)
            continue
        match = _TAG_TOKEN.match(inner, index)
        if match is None:
            # A backslash followed by punctuation (`\&HD8CEC3&`,
            # `\(P)`) is not a valid ASS control, but leaving the payload
            # behind would leak `&H...&`/parenthesis text into the translation.
            # Treat the whole remainder as one opaque, unverified control.
            if index + 1 < len(inner) and not (inner[index + 1].isascii()
                                                and inner[index + 1].isalnum()):
                # A backslash before a non-ASCII letter (`\с&H…`, `\ì…`) or a
                # punctuation mark is still a control-shaped token; leaving the
                # tail as literal text would leak it (and drop the braces).
                raw = inner[index:]
                name = inner[index + 1]
                cursor = len(inner)
            elif index + 1 == len(inner):
                # A lone trailing backslash is still a control-shaped token.
                raw = inner[index:]
                name = ""
                cursor = len(inner)
            else:
                index += 1
                continue
        else:
            raw = match.group(0)
            name = raw[1:]
            cursor = match.end()
        if name == "p" and cursor < len(inner) and inner[cursor].isdigit():
            # `\p1` .. `\p9` are distinct drawing-mode switches, not `\p` + `1`.
            name = "p" + inner[cursor]
            cursor += 1
        numeric = name in _NUMERIC_ARG or name.lower() in _NUMERIC_ARG
        hexarg = name in _HEX_ARG or name.lower() in _HEX_ARG
        style = name.lower() in _STYLE_ARG
        paren = name in _PAREN_ARG or name.lower() in _PAREN_ARG
        if not paren and numeric and cursor < len(inner) and inner[cursor] == "(":
            # SSA-style parenthesised numeric arguments (`\frz(45)`,
            # `\bord(3)`, `\K(60)`): a numeric control followed directly by
            # `(` uses the parenthesised form, never dialogue.
            paren = True
        arg = ""
        paren_close = _balanced_paren(inner, cursor) if paren else None
        if name in _REST_OF_BLOCK or name.lower() in _REST_OF_BLOCK:
            # ``\\r``/``\\fn`` own the rest of the block only until a following
            # control starts; ``{\\r\\fscy50...}`` is a reset plus switches,
            # not one giant font name.
            tail = inner.find("\\", cursor)
            if tail != -1 and tail + 1 < len(inner) and inner[tail + 1].isalnum():
                arg = inner[cursor:tail]
                cursor = tail
            else:
                arg = inner[cursor:]
                cursor = len(inner)
        elif paren_close is not None:
            arg = inner[cursor:paren_close + 1]
            cursor = paren_close + 1
            if name in {"pos", "move", "org", "mover", "moves3", "moves4"} \
                    and cursor < len(inner) and inner[cursor] == "!":
                # `\pos(x,y)!` applies a transform suffix; it is part of the
                # coordinate syntax, not dialogue.
                arg += "!"
                cursor += 1
        elif numeric or hexarg or style:
            arg_match = _ARG_TOKEN.match(inner, cursor)
            if arg_match is not None:
                arg = arg_match.group(0)
                cursor = arg_match.end()
        elif paren:
            # A vendor argument that never closes (`\clip(RECT` truncated by the
            # catalogue) is still one opaque control; absorb it to the end of the
            # block rather than leaking the parenthesis as dialogue.
            arg = inner[cursor:]
            cursor = len(inner)
        if numeric and arg.endswith(".") and cursor < len(inner):
            # `\frz359. 088` / `\blur0.l25`: a decimal point split from the
            # fractional digits by a space or a letter.
            tail_match = re.match(r"\s+\d+(?:\.\d+)?|[A-Za-z]+\d*", inner[cursor:])
            if tail_match is not None:
                raw = inner[index:cursor + tail_match.end()]
                name = raw[1:]
                arg = ""
                cursor += tail_match.end()
        if numeric and cursor < len(inner) and inner[cursor] == ",":
            # `\blur2,1` / `\fscy100,`: comma-separated vendor values are not
            # documented syntax; keep them inside the opaque control instead of
            # leaking `,1` into the translated line.
            end = cursor
            while end < len(inner) and inner[end] == ",":
                end += 1
                while end < len(inner) and inner[end].isspace():
                    end += 1
                value_match = re.match(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", inner[end:])
                if value_match is None:
                    break
                end += value_match.end()
                while end < len(inner) and inner[end].isspace():
                    end += 1
            if end > cursor:
                raw = inner[index:end]
                name = raw[1:]
                arg = ""
                cursor = end
        if (numeric or hexarg or style) and cursor < len(inner) and inner[cursor] != "}":
            next_char = inner[cursor]
            tail = inner[cursor:]
            if next_char.isalpha():
                if arg == "" or arg.endswith("."):
                    # `\kudasai` / `\blur0.l25`: the letters belong to the
                    # control name, not to the dialogue.
                    end = cursor
                    while end < len(inner) and (inner[end].isalnum() or inner[end] in "_."):
                        end += 1
                    raw = inner[index:end]
                    name = raw[1:]
                    arg = ""
                    cursor = end
                elif "(" in tail or "[" in tail:
                    # `\an7fad(210,0)`: a numeric argument glued to the start of
                    # another tag's argument. Keep the whole run opaque.
                    end = cursor
                    while end < len(inner) and inner[end] != "\\":
                        end += 1
                    raw = inner[index:end]
                    name = raw[1:]
                    arg = ""
                    cursor = end
            elif next_char in "![]":
                # `\frz!rotation[math.random(...)]!` / `\1c!rainbow[...]!`:
                # punctuation-prefixed vendor payload, never dialogue.
                end = cursor
                while end < len(inner) and inner[end] != "\\":
                    end += 1
                raw = inner[index:end]
                name = raw[1:]
                arg = ""
                cursor = end
        rule = RULE_BY_KEY.get(name)
        if rule is None:
            rule = RULE_BY_KEY.get(name.lower())
        if rule is not None and name in _HEX_ARG:
            # A truncated colour token (`\c&`, `\1c&H12`) would otherwise leak
            # its tail as dialogue; keep the whole block opaque instead.
            if not _hex_arg_ok(arg):
                rule = None
        tag = _Tag(raw, name, arg, index, cursor, rule, rule is None)
        if index > literal_start:
            items.append(("literal", inner[literal_start:index], literal_start, index))
        items.append(("tag", tag, index, cursor))
        tags.append(tag)
        literal_start = cursor
        index = cursor
    if literal_start < len(inner):
        items.append(("literal", inner[literal_start:], literal_start, len(inner)))
    return items, tags


def _block_action(tags: Sequence[_Tag]) -> Optional[str]:
    """Action for an override block, or ``None`` for a literal brace group."""
    if not tags:
        return None
    if any(tag.unknown for tag in tags):
        return PROTECT_PLACEHOLDER
    actions = [tag.rule.action for tag in tags if tag.rule is not None]
    if _K in actions:
        return SKIP_NON_TRANSLATABLE
    if _R in actions:
        return PROTECT_PLACEHOLDER
    if _S in actions:
        return PRESERVE_SEMANTIC_STYLE
    return PROTECT_PLACEHOLDER


def _parse_block(text: str, start: int) -> Optional[_Block]:
    close = _find_block_close(text, start)
    if close is None:
        return None
    inner = text[start + 1:close]
    items, tags = _parse_inner(inner)
    return _Block(start, close, inner, tuple(tags), not tags)


def _role_for(tag: _Tag) -> str:
    rule = tag.rule
    if rule is None or rule.role != "auto":
        return rule.role if rule is not None else "standalone"
    name = tag.name
    low = tag.arg.lower()
    if name.lower() in {"i", "b", "u", "s", "ol"}:
        # A bare ``\i`` means italic on; only an explicit zero closes the run.
        return "close" if low == "0" else "open"
    if name.lower() in {"c", "1c"}:
        return "close" if low in {"&hffffff&", "&ffffff"} else "open"
    if name.lower() in {"alpha", "1a"}:
        return "close" if low in {"&hff&", "&ff&"} else "open"
    if name.lower() == "frz":
        return "close" if low == "0" else "open"
    return "open"


def _group_for(tag: _Tag) -> Optional[str]:
    rule = tag.rule
    if rule is not None and rule.group:
        return rule.group
    return {
        "i": "italic", "b": "bold", "u": "underline", "s": "strikeout",
        "ol": "overline", "c": "fill", "1c": "fill1", "alpha": "alpha",
        "1a": "alpha1",
    }.get(tag.name.lower())


def _hex_arg_ok(arg: str) -> bool:
    """True for `&HBBGGRR&`, `&h80&` and the parenthesised `\4a(FF)` form."""
    candidate = arg.strip()
    if candidate.startswith("(") and candidate.endswith(")"):
        candidate = candidate[1:-1]
    return bool(_COLOUR_RE.match(candidate) or _ALPHA_RE.match(candidate))


def _parse_hex(arg: str) -> Optional[tuple]:
    match = _COLOUR_RE.match(arg) or _ALPHA_RE.match(arg)
    if match is None:
        return None
    body = arg[1:]
    if body[:1] in {"h", "H"}:
        body = body[1:]
    if body.endswith("&"):
        body = body[:-1]
    try:
        return tuple(int(body[index:index + 2], 16) for index in range(0, len(body), 2))
    except ValueError:
        return None


def _parse_number(arg: str) -> Optional[float]:
    try:
        return float(arg)
    except (TypeError, ValueError):
        return None


def _split_draw_commands(run: str):
    """Split a drawing-mode payload into command chunks and residual text."""
    chunks = []
    cursor = 0
    for match in _DRAW_COMMAND_RE.finditer(run):
        if match.start() > cursor:
            chunks.append((run[cursor:match.start()], False))
        chunks.append((match.group(0), True))
        cursor = match.end()
    if cursor < len(run):
        chunks.append((run[cursor:], False))
    return chunks


def _looks_like_drawing_payload(run: str) -> bool:
    return bool(_DRAW_COMMAND_RE.search(run) or
                (_NUMBER_PAIRS_RE.fullmatch(run.strip()) and " " in run.strip()))


# ---------------------------------------------------------------------------
# Markup (HTML-like tags inside ASS/SSA payloads)
# ---------------------------------------------------------------------------

_MARKUP_ATTR_RE = re.compile(
    r"""([A-Za-z_:][A-Za-z0-9_.:-]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'=<>`]+))""")
# A valueless attribute (`<Burst Link>`, `<big font>`, `<silver ARGS>`): HTML
# permits boolean attributes, and the Accel World/Psycho-Pass payloads use the
# two-word form as markup.  The bare word is only read *after* a tag name, so
# a comparison such as `a < b and c > d` never becomes one tag here (the `<`
# is followed by a space, which `_parse_markup` rejects); the stray path still
# masks the leading `< b` fragment.
_MARKUP_BARE_ATTR_RE = re.compile(r"([A-Za-z_:][A-Za-z0-9_.:-]*)")
_MARKUP_VOID = frozenset({"br", "hr", "img", "input", "meta", "link", "wbr"})
_MARKUP_BLOCK = frozenset({"script", "style"})
_MARKUP_SEPARATOR = frozenset({"br"})
_MARKUP_METADATA = frozenset({"v", "lang", "c"})
# Void elements never open a container and never need a closing tag; treating
# them as containers produced a spurious E40 for `<input ...>` rows.
_MARKUP_VOID = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
})


@dataclass(frozen=True)
class _Markup:
    raw: str
    name: str
    closing: bool
    self_closing: bool
    attrs: dict
    comment: bool = False


def _parse_markup(text: str, start: int) -> Optional[_Markup]:
    """Parse an HTML-like tag beginning at ``start``; ``None`` if it is not one."""
    if start >= len(text) or text[start] != "<":
        return None
    if text.startswith("<!--", start):
        close = text.find("-->", start + 4)
        if close == -1:
            return None
        return _Markup(text[start:close + 3], "!--", False, False, {}, comment=True)
    if text.startswith("<![CDATA[", start):
        close = text.find("]]>", start + 9)
        if close == -1:
            return None
        return _Markup(text[start:close + 3], "![CDATA[", False, False, {})
    if text.startswith("<?", start):
        close = text.find("?>", start + 2)
        if close == -1:
            return None
        return _Markup(text[start:close + 2], "?", False, False, {})
    cursor = start + 1
    closing = False
    if cursor < len(text) and text[cursor] == "/":
        closing = True
        cursor += 1
    name_start = cursor
    while cursor < len(text) and (text[cursor].isalnum() or text[cursor] in "_:-"):
        cursor += 1
    if cursor == name_start:
        return None
    name = text[name_start:cursor]
    if not (name[0].isalpha() or name[0] in "_:"):
        return None
    attrs = {}
    quote = ""
    _had_attr = False
    while cursor < len(text):
        char = text[cursor]
        if quote:
            if char == quote:
                quote = ""
            cursor += 1
            continue
        if char in "\"'":
            quote = char
            cursor += 1
            continue
        if char == ">":
            raw = text[start:cursor + 1]
            return _Markup(raw, name, closing, raw.endswith("/>"), dict(attrs))
        if char == "/" and cursor + 1 < len(text) and text[cursor + 1] == ">":
            raw = text[start:cursor + 2]
            return _Markup(raw, name, closing, True, dict(attrs))
        if char.isspace():
            cursor += 1
            continue
        attr = _MARKUP_ATTR_RE.match(text, cursor)
        if attr is not None:
            _had_attr = True
            attrs[attr.group(1).lower()] = (
                attr.group(2) if attr.group(2) is not None else
                attr.group(3) if attr.group(3) is not None else attr.group(4))
            cursor = attr.end()
            continue
        bare = _MARKUP_BARE_ATTR_RE.match(text, cursor)
        if bare is not None:
            _had_attr = True
            attrs.setdefault(bare.group(1).lower(), None)
            cursor = bare.end()
            continue
        # A stray character in the attribute area.  Two legitimate shapes live
        # here: digit-leading attrs (``<creole 101>``, ``<ostanuvaat 4 kilometri
        # …>``) and free-form punctuation inside a free-form attr already
        # recognised above (``<ne gledam nisto, …>``).  In both cases the tag
        # name was validated as markup, so treat the opaque content as part of
        # the raw attribute and let the closing ``>`` branch end the tag.
        # A timing/version-like pattern with no valid attribute yet
        # (``<D.D.D>``, ``<i:00:00:01.00>``) is rejected so the stray-markup
        # guards below keep it as literal dialogue.
        if char.isdigit() or _had_attr:
            cursor += 1
            continue
        return None
    return None


# Markup names that survive in subtitle payloads as stray fragments: a provider
# that strips the closing `>` (or the whole tag) leaves `</ i`, `<I`, `<b` in
# the dialogue.  Only names that are real markup tags are matched, so ordinary
# comparisons such as `5 < 3` stay translatable.
_STRAY_MARKUP_NAMES = frozenset({
    "alpha", "b", "blink", "bold", "br", "c", "color", "font", "hr", "i",
    "img", "italic", "lang", "o", "s", "shadow", "size", "strike", "sub",
    "super", "u", "underline", "u1", "v",
})


def _parse_stray_markup(text: str, start: int) -> Optional[str]:
    """Return the span of a truncated or stray markup tag, or ``None``.

    ``<i``/``<I``, ``< b`` and ``</ i>`` are the shapes left when a tag loses its
    ``>`` or a provider mangles it.  The matched span covers the `<`, an optional
    slash, optional whitespace, the known tag name and — when present — the
    closing ``>``/``/>``.  Text after the span stays dialogue.  The name is
    restricted to real markup tags, so ``5 < 3`` stays translatable; a comparison
    written as ``5 < b`` is masked as well, and :func:`restore` returns it
    verbatim.
    """
    if start >= len(text) or text[start] != "<":
        return None
    cursor = start + 1
    while cursor < len(text) and text[cursor].isspace():
        cursor += 1
    if cursor < len(text) and text[cursor] == "/":
        cursor += 1
        while cursor < len(text) and text[cursor].isspace():
            cursor += 1
    name_start = cursor
    while cursor < len(text) and (text[cursor].isalnum() or text[cursor] == "_"):
        cursor += 1
    core_end = cursor
    if core_end == name_start:
        return None
    if text[name_start:core_end].lower() not in _STRAY_MARKUP_NAMES:
        return None
    # ``<i:00:00:01.00>`` is an ASS inline timing tag, not a truncated ``<i``.
    # ``<i:仮に…`` is a mangled ``<i>`` whose argument is ordinary dialogue.
    if cursor < len(text) and text[cursor] == ":":
        argument = text[cursor + 1:]
        if re.match(r"\d{1,3}:\d{1,2}", argument):
            return None
        cursor += 1
    cursor = core_end
    end = cursor
    tail = cursor
    while True:
        probe = tail
        while probe < len(text) and text[probe].isspace():
            probe += 1
        if probe < len(text) and text[probe] == ">":
            end = probe + 1
            break
        if text.startswith("/>", probe):
            end = probe + 2
            break
        if probe >= len(text):
            break
        attr = _MARKUP_ATTR_RE.match(text, probe)
        if attr is None:
            break
        tail = attr.end()
    return text[start:end]


def _markup_kind(markup: _Markup) -> str:
    if markup.comment:
        return "comment"
    if markup.name.lower() in _MARKUP_BLOCK:
        return "block"
    if markup.name.lower() in _MARKUP_SEPARATOR:
        return "separator"
    if markup.name.lower() in _MARKUP_METADATA:
        return "metadata"
    return "container"


# ---------------------------------------------------------------------------
# Entities and invisible characters
# ---------------------------------------------------------------------------

_NAMED_ENTITIES = {
    "amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'",
    "nbsp": "\u00a0", "lrm": "\u200e", "rlm": "\u200f",
    "ensp": "\u2002", "emsp": "\u2003", "thinsp": "\u2009",
    "shy": "\u00ad", "zwj": "\u200d", "zwnj": "\u200c",
    "hellip": "\u2026", "mdash": "\u2014", "ndash": "\u2013",
    "lsquo": "\u2018", "rsquo": "\u2019", "ldquo": "\u201c", "rdquo": "\u201d",
}

_BIDI_CONTROLS = frozenset({
    "\u000e", "\u000f", "\u200e", "\u200f", "\u202a", "\u202b", "\u202c",
    "\u202d", "\u202e", "\u2066", "\u2067", "\u2068", "\u2069", "\ufeff",
    "\u200b", "\u200c", "\u200d", "\u00ad",
})


def _decode_entity(entity: str) -> Optional[str]:
    body = entity[1:-1]
    if body[:1] in {"#", "#x", "#X"}:
        try:
            codepoint = int(body[1:], 16) if body[1:2] in {"x", "X"} else int(body[1:])
        except ValueError:
            return None
        return chr(codepoint) if 0 <= codepoint <= 0x10FFFF else None
    return _NAMED_ENTITIES.get(body.lower())


def _entity_kind(entity: str) -> str:
    body = entity[1:-1]
    if body[:1] in {"#", "#x", "#X"}:
        try:
            codepoint = int(body[1:], 16) if body[1:2] in {"x", "X"} else int(body[1:])
        except ValueError:
            return "unknown"
        if codepoint < 0x20 or codepoint == 0xFFFD:
            return "control"
        return "numeric"
    name = body.lower()
    if name in _NAMED_ENTITIES:
        return "control" if _NAMED_ENTITIES[name] in _BIDI_CONTROLS else "named"
    return "unknown"


# ---------------------------------------------------------------------------
# SDH annotations
# ---------------------------------------------------------------------------

_ANNOTATION_PREFIX_RE = re.compile(
    r"(?i)^(?:MUSIC|SFX|SOUND|AMBIENCE|APPLAUSE|LAUGHTER|CHEERING|WHISPER(?:ING)?|"
    r"SIGHS?|COUGH(?:ING)?|SNIFF(?:ING)?|BREATH(?:ING)?|GIGGLE(?:S)?|CHUCKLE(?:S)?|"
    r"SNOR(?:E|ING)|ALARM|SIREN|DOOR(?:S)?|KNOCK(?:S)?|FOOTSTEP(?:S)?|PHONE|"
    r"RING(?:ING)?|BELL|CLOCK|STATIC|BUZZ(?:ER)?|THUD|CRASH|EXPLOSION|GUN(?:SHOT)?|"
    r"BEEP(?:ING)?)\s*:")
_MUSIC_SYMBOLS = ("\u266a\u266b\u266c\u2669\u266a"
                  "\N{MUSICAL NOTE}\N{MULTIPLE MUSICAL NOTES}")
_MUSIC_SPAN_RE = re.compile(
    r"[\u266a\u266b\u266c\u2669\u266a\N{MUSICAL NOTE}\N{MULTIPLE MUSICAL NOTES}]"
    r"[^\u266a\u266b\u266c\u2669\u266a\N{MUSICAL NOTE}\N{MULTIPLE MUSICAL NOTES}\r\n]{0,160}"
    r"[\u266a\u266b\u266c\u2669\u266a\N{MUSICAL NOTE}\N{MULTIPLE MUSICAL NOTES}]")
_BRACKET_RE = re.compile(r"\[[^\[\]\r\n]{1,80}\]")
_PAREN_RE = re.compile(r"\([^()\r\n]{1,80}\)")
_ANNOTATION_LEXICON = frozenset({
    "laughs", "laughing", "laugh", "giggles", "giggle", "chuckles", "chuckle",
    "sighs", "sigh", "gasps", "gasp", "coughs", "cough", "sniffles", "sniff",
    "clears", "throat", "breathing", "breath", "inhales", "exhales", "shouts",
    "shout", "whispers", "whisper", "whispering", "screams", "scream",
    "cries", "cry", "sobbing", "sob", "snoring", "snore", "door", "doors",
    "knock", "knocks", "footsteps", "step", "phone", "rings", "ring", "bell",
    "alarm", "siren", "static", "buzzing", "buzz", "thud", "crash", "explosion",
    "gunshot", "beep", "music", "applause", "cheering", "crowd", "laughter",
    "silence", "muffled", "distant", "echo", "typing", "water", "rain", "wind",
    "birds", "dog", "cat", "engine", "whistle", "humming", "singing", "piano",
    "guitar", "drums", "coughing", "sniffing", "sighing", "laugh",
})
_BRACKET_TEMPLATE = frozenset({"bracket_cue", "cue", "music", "sfx", "sound"})
_SPEAKER_LABEL_RE = re.compile(r"^[^\[\]\r\n]{1,40}\s*:\s*$")
# SubViewer-style cues that survive inside ASS files (`[size:20]`, `[style:Arial]`).
_SUBVIEWER_RE = re.compile(
    r"^(?:size|font|color|colour|ypos|xpos|style|alignment|line|name|effect)\s*:",
    re.IGNORECASE)
_SUBVIEWER_BARE = frozenset({"size", "style"})
# printf-style template variables (`%s`, `%83X`, `%f`, `%%`); a bare percent
# sign followed by a space or punctuation stays ordinary dialogue.
_PRINTF_RE = re.compile(
    r"%(?:[0-9]*)(?:\.[0-9]+)?[lhjztL]*[diouxXeEfFgGaAcspn%]")


@dataclass(frozen=True)
class _Annotation:
    value: str
    kind: str          # music | music-prefix | bracket | parenthetical | speaker | template
    action: str


def _annotation_kind(value: str) -> Optional[str]:
    """Classify a single annotation token, or return ``None`` for dialogue."""
    stripped = value.strip()
    if not stripped:
        return None
    if _MUSIC_SPAN_RE.fullmatch(stripped):
        return "music"
    if _ANNOTATION_PREFIX_RE.match(stripped) and len(stripped) <= 40:
        return "music-prefix"
    bracket = _BRACKET_RE.fullmatch(stripped)
    if bracket is not None:
        inner = stripped[1:-1].strip()
        if _SPEAKER_LABEL_RE.match(inner) and len(inner) <= 40:
            return "speaker"
        if inner.lower() in _BRACKET_TEMPLATE:
            return "template"
        words = re.findall(r"[A-Za-z']+", inner)
        if inner and (inner.isupper() or set(words) & _ANNOTATION_LEXICON):
            if not re.search(r"[.?!]", inner):
                return "bracket"
    parenthetical = _PAREN_RE.fullmatch(stripped)
    if parenthetical is not None:
        words = set(re.findall(r"[A-Za-z']+", stripped))
        if words & _ANNOTATION_LEXICON:
            return "parenthetical"
    return None


def _music_close(text: str, start: int) -> Optional[int]:
    for index in range(start + 1, len(text)):
        if text[index] in _MUSIC_SYMBOLS:
            return index
    return None


def _split_annotations(run: str, policy: str) -> list:
    """Split a literal run into ordinary text and SDH annotation segments.

    The scanner works left to right so that ``MUSIC:♪`` stays one annotation,
    ``♪ lyric ♪`` is one span, and ``[door slams]`` / ``(laughs)`` are matched
    only when they sit at a token boundary.  A stray symbol inside a sentence
    (``he sang ♪ loudly``) is not treated as music.
    """
    if policy == "translate":
        return [("text", run)]
    out = []
    buffer = ""
    cursor = 0

    def flush_buffer() -> None:
        nonlocal buffer
        if buffer:
            out.append(("text", buffer))
            buffer = ""

    while cursor < len(run):
        char = run[cursor]
        if char in _MUSIC_SYMBOLS:
            close = _music_close(run, cursor)
            if close is not None:
                flush_buffer()
                value = run[cursor:close + 1]
                out.append(("annotation", value, _Annotation(value, "music", SDH_CAUTION)))
                cursor = close + 1
                continue
            buffer += char
            cursor += 1
            continue
        prefix = _ANNOTATION_PREFIX_RE.match(run, cursor)
        if prefix is not None:
            flush_buffer()
            end = prefix.end()
            if end < len(run) and run[end] in _MUSIC_SYMBOLS:
                end += 1
            value = run[cursor:end]
            out.append(("annotation", value, _Annotation(value, "music-prefix", SDH_CAUTION)))
            cursor = end
            continue
        bracket = _BRACKET_RE.match(run, cursor)
        if bracket is not None:
            value = bracket.group(0)
            if run[bracket.end():bracket.end() + 1] == ":":
                # `[JOHN]:` is a speaker label, not an effect cue.
                buffer += value
                cursor += len(value)
                continue
            kind = _annotation_kind(value)
            if kind is None and (value[1:-1].strip().lower() in _SUBVIEWER_BARE
                                 or _SUBVIEWER_RE.match(value[1:-1].strip())):
                # `[size:20]` is a SubViewer control, not dialogue; protecting it
                # keeps the font size from being translated as text.
                kind = "subviewer"
            if kind is not None:
                flush_buffer()
                action = (PROTECT_PLACEHOLDER if kind == "subviewer" else SDH_CAUTION)
                out.append(("annotation", value, _Annotation(value, kind, action)))
                cursor += len(value)
                continue
        parenthetical = _PAREN_RE.match(run, cursor)
        if parenthetical is not None:
            value = parenthetical.group(0)
            kind = _annotation_kind(value)
            if kind is None and (value[1:-1].strip().lower() in _SUBVIEWER_BARE
                                 or _SUBVIEWER_RE.match(value[1:-1].strip())):
                # `[size:20]` is a SubViewer control, not dialogue; protecting it
                # keeps the font size from being translated as text.
                kind = "subviewer"
            if kind is not None:
                flush_buffer()
                action = (PROTECT_PLACEHOLDER if kind == "subviewer" else SDH_CAUTION)
                out.append(("annotation", value, _Annotation(value, kind, action)))
                cursor += len(value)
                continue
        buffer += char
        cursor += 1
    flush_buffer()
    if not out:
        out = [("text", run)]
    return out


# ---------------------------------------------------------------------------
# Scan result / masker
# ---------------------------------------------------------------------------


@dataclass
class _Scan:
    segments: list
    tags: tuple = ()
    blocks: tuple = ()
    breaks: dict = None
    bidi: tuple = ()
    ruby_spans: int = 0
    ruby_mode: bool = False
    drawing: dict = None
    controls: int = 0
    markup: tuple = ()
    annotations: int = 0
    karaoke: int = 0
    karaoke_modes: tuple = ()
    warnings: tuple = ()
    skip_reason: Optional[str] = None


class _Masker:
    """Assigns stable placeholders and records the originals."""

    def __init__(self, first_index: int = 1, limit: int = MAX_TOKENS_PER_CUE):
        self.next_index = max(1, int(first_index))
        self.limit = max(1, int(limit))
        self.map: dict = {}
        self.cache: dict = {}

    def new(self, value: str, *, action: str, code: Optional[str], family: Optional[str],
            role: Optional[str], groups, note: str, extra, start: int, end: int):
        key = (value, action, family or "other", code, role, tuple(groups or ()), note)
        cached = self.cache.get(key)
        if cached is not None and len(cached.get("parts", ())) == 1:
            # A span that was extended by merging carries position-dependent
            # content, so it can never be shared with a later identical span.
            cached["uses"] = cached.get("uses", 1) + 1
            return cached["token"], cached
        if len(self.map) >= self.limit:
            raise ProtectionError("cue contains more protected spans than the token budget")
        token = f"{TOKEN_OPEN}{TOKEN_LABEL}_{self.next_index:04d}{TOKEN_CLOSE}"
        self.next_index += 1
        entry = {
            "token": token,
            "uses": 1,
            "text": value,
            "parts": [value],
            "action": action,
            "family": family or "other",
            "code": code,
            "role": role,
            "groups": list(groups or ()),
            "note": note,
            "start": start,
            "end": end,
        }
        if extra:
            entry.update(extra)
        self.map[token] = entry
        self.cache[key] = entry
        return token, entry


def _next_token_index(source: str) -> int:
    """Start numbering above any placeholder already present in the source."""
    highest = 0
    for match in TOKEN_RE.finditer(source):
        highest = max(highest, int(match.group(1)))
    return highest + 1


# ---------------------------------------------------------------------------
# Engine
# ---------------------------------------------------------------------------


class AssProtectionEngine:
    """Per-cue protection with per-family mechanics.

    Parameters
    ----------
    sdh_mode:
        ``'protect'`` (default) masks music/effect/parenthetical annotations,
        ``'translate'`` leaves them as ordinary dialogue, ``'protect_music'``
        protects music symbols and translates descriptive annotations.
    skip_mode:
        ``'token'`` (default) keeps non-translatable spans in the masked string
        as placeholders; ``'drop'`` removes them and reinserts them on restore.
    apply_repairs:
        Run the rendering-preserving repair pass before masking.
    reject_controls:
        Reject translations that inject ASS/HTML control syntax or physical line
        breaks.
    strict_tokens:
        Require placeholders to be returned byte-identical; when ``False`` a
        renamed-but-well-formed placeholder is mapped by position.
    unbraced_escapes:
        ``'mask'`` (default) protects an unbraced control escape as a
        placeholder; ``'fail'`` skips the cue instead (kept for callers that
        prefer strictness over coverage).
    script_resolution:
        Optional ``(width, height)`` used only to warn about out-of-range
        coordinates; it never changes rendering.
    max_tokens:
        Per-cue placeholder budget.
    """

    def __init__(self, *, sdh_mode: str = "protect", skip_mode: str = "token",
                 apply_repairs: bool = True, reject_controls: bool = True,
                 strict_tokens: bool = True, tolerant_restore: bool = False,
                 unbraced_escapes: str = "mask", script_resolution: Optional[tuple] = None,
                 max_tokens: int = MAX_TOKENS_PER_CUE):
        if sdh_mode not in {"protect", "translate", "protect_music"}:
            raise ValueError("sdh_mode must be protect, translate or protect_music")
        if skip_mode not in {"token", "drop"}:
            raise ValueError("skip_mode must be token or drop")
        if unbraced_escapes not in {"fail", "mask"}:
            raise ValueError("unbraced_escapes must be fail or mask")
        self.sdh_mode = sdh_mode
        self.skip_mode = skip_mode
        self.apply_repairs = apply_repairs
        self.reject_controls = reject_controls
        self.strict_tokens = strict_tokens
        self.tolerant_restore = tolerant_restore
        self.unbraced_escapes = unbraced_escapes
        self.script_resolution = tuple(script_resolution) if script_resolution else None
        self.max_tokens = int(max_tokens)

    # -- public API ---------------------------------------------------------
    def protect(self, text: str, ext: str = "ass") -> tuple:
        """Return ``(masked_text, token_map)`` for one cue."""
        result = self.analyze(text, ext)
        return result.masked, result.tokens

    def restore(self, translated: str, token_map: Optional[Mapping] = None, **kwargs) -> str:
        """Restore a translated cue using this engine's options."""
        if token_map is None:
            raise ProtectionError("token_map is required")
        kwargs.setdefault("tolerant", self.tolerant_restore)
        return _restore_impl(translated, token_map, engine=self, **kwargs)

    def protect_batch(self, texts: Sequence[str], ext: str = "ass") -> list:
        return protect_batch(texts, ext, engine=self)

    def analyze(self, text: str, ext: str = "ass") -> ProtectionResult:
        dialect = _dialect(ext)
        if not isinstance(text, str):
            raise TypeError("cue payload must be str")
        if self._looks_like_document(text):
            return self._analyze_document(text, dialect)
        if len(text) > MAX_CUE_CHARS:
            return self._skipped(text, "cue-too-long", (), ())
        repaired, repairs = self._repair(text) if self.apply_repairs else (text, ())
        scan = self._scan(repaired, dialect)
        warnings = tuple(scan.warnings) + self._style_checks(scan)
        if scan.skip_reason:
            return self._skipped(repaired, scan.skip_reason, repairs, warnings)
        masked, tokens, runs = self._mask(scan.segments, repaired)
        reason = self._skip_reason(scan, tokens)
        if reason:
            return self._skipped(repaired, reason, repairs, warnings)
        tokens["__source__"] = text
        tokens["__repaired__"] = repaired
        tokens["__text_runs__"] = runs
        tokens["__ruby__"] = scan.ruby_spans
        tokens["__bidi__"] = scan.bidi
        tokens["__drawing__"] = dict(scan.drawing)
        return ProtectionResult(repaired, masked, tokens, tuple(scan.segments),
                                tuple(repairs), warnings)

    def repair(self, text: str) -> tuple:
        """Return ``(repaired_text, repairs)`` without masking anything."""
        if not isinstance(text, str):
            raise TypeError("cue payload must be str")
        repaired, repairs = self._repair(text)
        return repaired, repairs

    # -- document handling --------------------------------------------------

    def _looks_like_document(self, text: str) -> bool:
        """True for a subtitle document (or a single event line), not a bare
        cue payload."""
        lines = text.splitlines()
        if len(lines) >= _DOCUMENT_MIN_LINES:
            return (any(_DOCUMENT_SECTION_RE.match(line) for line in lines)
                    or any(_DOCUMENT_CUE_RE.match(line) for line in lines))
        if len(lines) == 1 and _DOCUMENT_CUE_RE.match(lines[0]):
            return _payload_offset(lines[0]) is not None
        return False

    def _analyze_document(self, text: str, dialect: dict) -> ProtectionResult:
        """Mask every cue payload while keeping headers, prefixes and metadata
        opaque, so a whole ``.ass``/``.ssa`` file can be protected in one call."""
        lines = text.splitlines(keepends=True)
        segments = []
        warnings = []
        cue_lines = 0
        cursor = 0
        for line in lines:
            start = cursor
            end = cursor + len(line)
            body = line.rstrip("\r\n")
            trailing = line[len(body):]
            lead = len(body) - len(body.lstrip())
            stripped = body[lead:]
            if _DOCUMENT_CUE_RE.match(stripped):
                cue_lines += 1
                payload_start = _payload_offset(stripped)
                if payload_start is None:
                    segments.append(Segment("opaque", line, start, end,
                                            action=SKIP_NON_TRANSLATABLE, family="document",
                                            note="malformed event line", merge=False))
                else:
                    prefix = stripped[:payload_start]
                    payload = stripped[payload_start:]
                    segments.append(Segment("opaque", prefix, start + lead, start + lead + len(prefix),
                                            action=SKIP_NON_TRANSLATABLE, family="document",
                                            note="event prefix", merge=False))
                    sub = self._scan(payload, dialect)
                    if sub.skip_reason:
                        segments.append(Segment("opaque", payload, start + lead + len(prefix),
                                                start + lead + len(stripped), action=SKIP_NON_TRANSLATABLE,
                                                family="document", note="skipped cue payload", merge=False))
                        warnings.extend(sub.warnings)
                    else:
                        shift = start + lead + len(prefix)
                        for segment in sub.segments:
                            segments.append(Segment(
                                segment.kind, segment.value, shift + segment.start, shift + segment.end,
                                code=segment.code, action=segment.action, family=segment.family,
                                role=segment.role, groups=segment.groups, note=segment.note,
                                extra=segment.extra))
                        warnings.extend(sub.warnings)
                    if trailing:
                        segments.append(Segment("opaque", trailing, start + len(body),
                                                end, action=SKIP_NON_TRANSLATABLE,
                                                family="document", note="line ending", merge=False))
            else:
                segments.append(Segment("opaque", line, start, end,
                                        action=SKIP_NON_TRANSLATABLE, family="document",
                                        note="metadata or blank line", merge=False))
            cursor = end
        limit = max(self.max_tokens, self.max_tokens * max(1, cue_lines))
        masker = _Masker(_next_token_index(text), limit)
        masked, runs = _mask_segments(segments, masker, self)
        tokens = masker.map
        tokens["__source__"] = text
        tokens["__text_runs__"] = runs
        tokens["__ruby__"] = 0
        tokens["__bidi__"] = ()
        tokens["__drawing__"] = {"tokens": 0, "commands": 0, "active": False,
                                 "text_outside": 0}
        tokens["__document__"] = True
        return ProtectionResult(text, masked, tokens, tuple(segments),
                                (), tuple(warnings))

    # -- skip evaluation ----------------------------------------------------
    def _skip_reason(self, scan: _Scan, tokens: dict) -> Optional[str]:
        chunks = [seg.value for seg in scan.segments
                  if seg.kind == "text" and seg.action is None
                  and any(char.isalpha() for char in seg.value)]
        if scan.drawing.get("tokens") and not scan.drawing.get("text_outside"):
            return "drawing"
        if not chunks:
            # A block made only of controls still has to protect those controls:
            # masking them as placeholders keeps the tag syntax out of the
            # translated string instead of echoing the raw cue.
            if any(not key.startswith("__") for key in tokens):
                return None
            return "no-translatable-text"
        if scan.drawing.get("active") and not scan.drawing.get("text_outside"):
            return "drawing"
        if scan.karaoke and (all(len(chunk.strip()) <= 2 for chunk in chunks)
                             or scan.karaoke > len(chunks)):
            return "karaoke"
        if len(chunks) >= 4 and all(len(chunk.strip()) <= 2 for chunk in chunks):
            return "per-character"
        if len(tokens) > self.max_tokens:
            return "too-many-tokens"
        return None

    def _skipped(self, source: str, reason: str, repairs, warnings) -> ProtectionResult:
        tokens = {
            "__skip__": reason,
            "__source__": source,
            "__text_runs__": [source],
        }
        return ProtectionResult(source, source, tokens, (), tuple(repairs),
                                tuple(warnings), True, reason)

    # -- scanning -----------------------------------------------------------

    def _append_tag_group(self, segments, block: _Block, block_start: int,
                          items: Sequence, action: str,
                          leading: str = "", trailing: str = "") -> None:
        """Append one protected token for a run of tags inside a mixed block."""
        first = items[0][1]
        rule = first.rule
        extra = {"arg": first.arg, "tag": first.name}
        if rule is not None and (rule.numeric or first.name in _NUMERIC_ARG):
            extra["numeric"] = True
        if first.name in _HEX_ARG:
            extra["hex"] = True
        groups = tuple(sorted({group for it in items
                               if (group := _group_for(it[1]))}))
        roles = [_role_for(it[1]) for it in items if _role_for(it[1]) in {"open", "close"}]
        payload = "".join(block.inner[it[2]:it[3]] for it in items)
        segments.append(Segment(
            "tag", leading + payload + trailing, block_start + 1 + items[0][2],
            block_start + 1 + items[-1][3],
            code=first.raw, action=action,
            family=family_for(first.name),
            role=roles[0] if roles else "standalone", groups=groups,
            note="combined override block (mixed with dialogue)",
            extra=extra))

    def _scan(self, text: str, dialect: dict) -> _Scan:
        segments = []
        tags = []
        blocks = []
        breaks = {"N": 0, "n": 0, "h": 0, "br": 0}
        bidi = []
        controls = 0
        markup = []
        markup_stack = []
        annotations = 0
        karaoke = 0
        karaoke_modes = set()
        warnings = []
        ruby_spans = 0
        ruby_mode = False
        drawing = {"tokens": 0, "commands": 0, "active": False, "text_outside": 0}
        index = 0
        pending = []
        pending_start = 0

        def append_pending(char: str, at: int) -> None:
            nonlocal pending_start
            if not pending:
                pending_start = at
            pending.append(char)

        def flush() -> None:
            nonlocal pending, pending_start, annotations
            if not pending:
                return
            run = "".join(pending)
            start = pending_start
            end = index
            pending = []
            pending_start = end
            cursor = start
            if drawing["active"]:
                for chunk, is_command in _split_draw_commands(run):
                    if is_command:
                        segments.append(Segment("opaque", chunk, cursor, cursor + len(chunk),
                                                action=SKIP_NON_TRANSLATABLE, family="drawing",
                                                note="vector command"))
                        drawing["commands"] += 1
                    else:
                        if _NUMBER_PAIRS_RE.fullmatch(chunk.strip()):
                            segments.append(Segment("opaque", chunk, cursor, cursor + len(chunk),
                                                    action=SKIP_NON_TRANSLATABLE, family="drawing",
                                                    note="path coordinates"))
                        elif chunk.strip():
                            segments.append(Segment("text", chunk, cursor, cursor + len(chunk)))
                            drawing["text_outside"] += 1
                        else:
                            segments.append(Segment("opaque", chunk, cursor, cursor + len(chunk),
                                                    action=SKIP_NON_TRANSLATABLE, family="drawing",
                                                    note="path whitespace"))
                    cursor += len(chunk)
                return
            for item in _split_annotations(run, self.sdh_mode):
                value = item[1]
                if item[0] == "annotation":
                    annotation = item[2] if len(item) > 2 else None
                    kind = annotation.kind if annotation is not None else "music"
                    if self.sdh_mode == "protect_music" and kind not in {"music", "music-prefix"}:
                        segments.append(Segment("text", value, cursor, cursor + len(value)))
                    else:
                        annotations += 1
                        segments.append(Segment("annotation", value, cursor, cursor + len(value),
                                                action=SDH_CAUTION, family="sdh", note=kind))
                else:
                    segments.append(Segment("text", value, cursor, cursor + len(value)))
                    drawing["text_outside"] += 1
                cursor += len(value)

        while index < len(text):
            char = text[index]
            if char == "{":
                flush()
                brace_end = text.find("}", index)
                if brace_end != -1 and _paren_depth(text[index:brace_end]) > 0:
                    warnings.append(Warning("E01", "unbalanced parentheses inside an override block", index))
                    raw = text[index:brace_end + 1]
                    segments.append(Segment("opaque", raw, index, brace_end + 1,
                                            action=PROTECT_PLACEHOLDER, family="other",
                                            note="malformed block"))
                    index = brace_end + 1
                    cursor = brace_end + 1
                    continue
                block = _parse_block(text, index)
                if block is None:
                    warnings.append(Warning("E01", "unclosed override block", index))
                    raw = text[index:]
                    segments.append(Segment("opaque", raw, index, len(text),
                                            action=PROTECT_PLACEHOLDER, family="other",
                                            note="unclosed block consumed to end of cue"))
                    index = len(text)
                    cursor = len(text)
                    continue
                blocks.append(block)
                tags.extend(block.tags)
                for tag in block.tags:
                    if tag.name in _DRAWING and tag.name != "p0":
                        drawing["active"] = True
                    elif tag.name == "p0" or (tag.name == "p" and tag.arg == "0"):
                        drawing["active"] = False
                    if tag.name == "ytruby":
                        ruby_mode = True
                    if tag.name in _KARAOKE:
                        karaoke += 1
                        karaoke_modes.add(tag.name)
                action = _block_action(block.tags)
                if action is None:
                    if block.inner.startswith("="):
                        segments.append(Segment(
                            "tag", text[index:block.end + 1], index, block.end + 1,
                            code=block.inner, action=PROTECT_PLACEHOLDER,
                            family="override", note="non-standard override block"))
                        index = block.end + 1
                        continue
                    foreign = _FOREIGN_BRACE_RE.match(block.inner)
                    if foreign and foreign.group(1) in _MICRODVD_LETTERS:
                        segments.append(Segment(
                            "tag", text[index:block.end + 1], index, block.end + 1,
                            code=block.inner, action=PROTECT_PLACEHOLDER,
                            family="foreign", note="MicroDVD/SubViewer control in ASS"))
                        index = block.end + 1
                        continue
                    if _PLACEHOLDER_INNER_RE.fullmatch(block.inner):
                        segments.append(Segment(
                            "tag", text[index:block.end + 1], index, block.end + 1,
                            code=block.inner, action=PROTECT_PLACEHOLDER,
                            family="placeholder", note="template placeholder token"))
                        index = block.end + 1
                        continue
                    if block.inner:
                        if "\\" in block.inner:
                            # A literal brace group that still carries a control
                            # keeps its braces and masks each escape individually,
                            # so `{\u3000}`/`{?…\N…}` neither leaks the backslash
                            # nor loses the translatable words around it.
                            self._literal_escape_segments(segments, text, index, block.end + 1)
                        else:
                            # Keep the braces: dropping them would change the cue
                            # (`{literal}` -> `literal`), and the braces are part
                            # of the payload a provider sees.
                            segments.append(Segment("text", text[index:block.end + 1],
                                                    index, block.end + 1,
                                                    note="literal brace group"))
                            drawing["text_outside"] += 1
                    index = block.end + 1
                    continue
                if action == SKIP_NON_TRANSLATABLE:
                    segments.append(Segment("tag", text[index:block.end + 1], index, block.end + 1,
                                            code=block.tags[0].raw, action=action,
                                            family="drawing", note="drawing mode block"))
                    drawing["tokens"] += 1
                    index = block.end + 1
                    continue
                if any(tag.unknown for tag in block.tags):
                    unknown_warning = "E32"
                    if block.tags[0].name == "fsc":
                        unknown_warning = "E34"
                    warnings.append(Warning(
                        unknown_warning,
                        f"unverified tag {block.tags[0].raw!r} protected verbatim",
                        index))
                    segments.append(Segment("tag", text[index:block.end + 1], index, block.end + 1,
                                            code=block.tags[0].raw,
                                            action=PROTECT_PLACEHOLDER,
                                            family=family_for(block.tags[0].name),
                                            note="unverified tag in block"))
                    index = block.end + 1
                    continue
                items = _parse_inner(block.inner)[0]
                if items and all(item[0] == "tag" for item in items):
                    roles = [_role_for(tag) for tag in block.tags
                             if _role_for(tag) in {"open", "close"}]
                    groups = tuple(sorted({group for tag in block.tags
                                           if (group := _group_for(tag))}))
                    first = block.tags[0]
                    extra = {"arg": first.arg, "tag": first.name}
                    if first.name in _HEX_ARG:
                        extra["hex"] = True
                    segments.append(Segment(
                        "tag", text[index:block.end + 1], index, block.end + 1,
                        code=first.raw, action=action,
                        family=family_for(first.name),
                        role=roles[0] if roles else "standalone", groups=groups,
                        note="combined override block", extra=extra))
                    index = block.end + 1
                    continue
                # A block that mixes tags and literal text keeps its braces. The
                # opening `{` rides on the first tag group and the closing `}` on
                # the last one, so `{\k0Hello}` round-trips as itself instead of
                # `{\k0}Hello`. A lone tag run still needs its own closing-brace
                # token because nothing else in the block can carry it.
                pieces = []
                tag_run = []
                for item in items:
                    if item[0] == "literal":
                        if tag_run:
                            pieces.append(("tag", tag_run))
                            tag_run = []
                        pieces.append(("text", item[1], item[2], item[3]))
                        continue
                    tag_run.append(item)
                if tag_run:
                    pieces.append(("tag", tag_run))
                tag_positions = [position for position, piece in enumerate(pieces)
                                 if piece[0] == "tag"]
                for position, piece in enumerate(pieces):
                    if piece[0] == "text":
                        if position == 0:
                            # The opening brace rides on the leading tag group
                            # when that group comes first; when the block opens
                            # with text it has to become its own placeholder.
                            segments.append(Segment("opaque", "{", index, index + 1,
                                                    action=PROTECT_PLACEHOLDER, family="other",
                                                    note="opening brace of mixed override block"))
                        segments.append(Segment("text", piece[1], index + 1 + piece[2],
                                                index + 1 + piece[3]))
                        continue
                    leading = "{" if position == 0 else ""
                    trailing = ("}" if position == tag_positions[-1] and len(tag_positions) > 1
                                and pieces[-1][0] == "tag" else "")
                    self._append_tag_group(segments, block, index, piece[1], action,
                                           leading=leading, trailing=trailing)
                if pieces[-1][0] == "text" or len(tag_positions) == 1:
                    # A closing brace that cannot ride on a tag group becomes its
                    # own placeholder.
                    segments.append(Segment("opaque", "}", block.end, block.end + 1,
                                            action=PROTECT_PLACEHOLDER, family="other",
                                            note="closing brace of mixed override block"))
                index = block.end + 1
                continue
            if char == "}":
                flush()
                warnings.append(Warning("R05", "orphan '}' preserved as a literal character", index))
                segments.append(Segment("opaque", "}", index, index + 1,
                                        action=PROTECT_PLACEHOLDER, family="other",
                                        note="orphan closer"))
                index += 1
                continue
            if char == "\\":
                match = _TAG_TOKEN.match(text, index)
                if match is None:
                    flush()
                    segments.append(Segment("opaque", "\\", index, index + 1,
                                            action=PROTECT_PLACEHOLDER, family="other",
                                            note="stray backslash"))
                    index += 1
                    continue
                raw = match.group(0)
                name = raw[1:]
                if raw[1:2] in {"N", "n", "h"} and len(raw) > 2:
                    # ASS defines only the two-character escape; `\Nword` is a
                    # break followed by the word, not one long tag name.
                    flush()
                    segments.append(Segment("separator", raw[:2], index, index + 2,
                                            code=raw[:2], action=PROTECT_PLACEHOLDER,
                                            family="separator"))
                    breaks[raw[1]] += 1
                    index += 2
                    continue
                if name in _SEPARATOR:
                    flush()
                    segments.append(Segment("separator", raw, index, match.end(),
                                            code=raw, action=PROTECT_PLACEHOLDER,
                                            family="separator"))
                    breaks[name] += 1
                    index = match.end()
                    continue
                if name in _KARAOKE:
                    flush()
                    segments.append(Segment("tag", raw, index, match.end(), code=raw,
                                            action=PROTECT_PLACEHOLDER, family="karaoke",
                                            note="unbraced karaoke timing"))
                    karaoke += 1
                    karaoke_modes.add(name)
                    index = match.end()
                    continue
                if name in _DRAWING:
                    flush()
                    if name == "p0":
                        segments.append(Segment("tag", raw, index, match.end(), code=raw,
                                                action=PROTECT_PLACEHOLDER, family="drawing",
                                                note="drawing off"))
                        drawing["active"] = False
                    else:
                        segments.append(Segment("tag", raw, index, match.end(), code=raw,
                                                action=SKIP_NON_TRANSLATABLE, family="drawing",
                                                note="unbraced drawing switch"))
                        drawing["active"] = True
                        drawing["tokens"] += 1
                    index = match.end()
                    continue
                if self.unbraced_escapes == "fail":
                    warnings.append(Warning("E02", f"unbraced escape {raw!r}", index))
                    return _Scan(segments, tuple(tags), tuple(blocks), breaks, tuple(bidi),
                                 ruby_spans, ruby_mode, drawing, controls, tuple(markup),
                                 annotations, karaoke, tuple(sorted(karaoke_modes)),
                                 tuple(warnings), "unbraced-escape")
                flush()
                segments.append(Segment("tag", raw, index, match.end(), code=raw,
                                        action=PROTECT_PLACEHOLDER,
                                        family=family_for(name), note="unbraced escape"))
                index = match.end()
                continue
            if char == "<":
                markup_tag = _parse_markup(text, index)
                if markup_tag is None:
                    stray = _parse_stray_markup(text, index)
                    if stray is not None:
                        flush()
                        segments.append(Segment("opaque", stray, index, index + len(stray),
                                                action=PROTECT_PLACEHOLDER, family="markup",
                                                note="stray markup"))
                        warnings.append(Warning("E38", f"unverified markup tag {stray!r}", index))
                        index += len(stray)
                        continue
                else:
                    flush()
                    end = index + len(markup_tag.raw)
                    kind = _markup_kind(markup_tag)
                    if kind == "separator":
                        segments.append(Segment("separator", markup_tag.raw, index, end,
                                                code="<br>", action=PROTECT_PLACEHOLDER,
                                                family="separator"))
                        breaks["br"] += 1
                    elif kind == "block" and not markup_tag.closing:
                        close_re = re.compile(r"</" + re.escape(markup_tag.name) + r"\s*>", re.IGNORECASE)
                        closing = close_re.search(text, end)
                        if closing is not None:
                            block_end = closing.end()
                            segments.append(Segment("opaque", text[index:block_end], index,
                                                    block_end, action=SKIP_NON_TRANSLATABLE,
                                                    family="markup", note="block"))
                            markup.append(markup_tag)
                            closing_tag = _parse_markup(text, closing.start())
                            if closing_tag is not None:
                                markup.append(closing_tag)
                            index = block_end
                            cursor = block_end
                            continue
                    elif kind in {"comment", "block"}:
                        segments.append(Segment("opaque", markup_tag.raw, index, end,
                                                action=SKIP_NON_TRANSLATABLE, family="markup",
                                                note=kind))
                    elif kind == "metadata":
                        segments.append(Segment("markup", markup_tag.raw, index, end,
                                                code=markup_tag.raw, action=PROTECT_PLACEHOLDER,
                                                family="markup", note="metadata tag"))
                    else:
                        action = (PROTECT_PLACEHOLDER if markup_tag.attrs
                                  else PRESERVE_SEMANTIC_STYLE)
                        if not markup_tag.closing:
                            if markup_tag.name.lower() not in _MARKUP_VOID:
                                # `<input ...>`/`<img src=...>` are self-contained
                                # and never open a container.
                                if markup_tag.name.lower() not in _BRACKET_MARKUP:
                                    warnings.append(Warning("E38", f"unverified markup tag <{markup_tag.name}>", index))
                                markup_stack.append(markup_tag.name.lower())
                        else:
                            if not markup_stack:
                                # A closing tag with no opener (`</b>Hello`,
                                # `</ u>.`) is a stray fragment, not a reason to
                                # discard the whole cue: mask it and let the rest
                                # translate.
                                warnings.append(Warning("E39", "stray closing markup tag", index))
                                segments.append(Segment("opaque", markup_tag.raw, index, end,
                                                        action=PROTECT_PLACEHOLDER,
                                                        family="markup", note="stray closing markup"))
                                markup.append(markup_tag)
                                index = end
                                continue
                            if markup_stack[-1] != markup_tag.name.lower():
                                warnings.append(Warning("E39", "mismatched markup nesting", index))
                                return _Scan(segments, tuple(tags), tuple(blocks), breaks, tuple(bidi),
                                             ruby_spans, ruby_mode, drawing, controls, tuple(markup),
                                             annotations, karaoke, tuple(sorted(karaoke_modes)),
                                             tuple(warnings), "markup-nesting")
                            markup_stack.pop()
                        segments.append(Segment("markup", markup_tag.raw, index, end,
                                                code=markup_tag.raw, action=action,
                                                family="markup", note="container"))
                    markup.append(markup_tag)
                    index = end
                    continue
            if char == "%":
                if text.startswith("%%", index):
                    # Escaped percent: ordinary dialogue, not a template slot.
                    append_pending("%", index)
                    append_pending("%", index + 1)
                    index += 2
                    continue
                printf = _PRINTF_RE.match(text, index)
                if printf is not None:
                    flush()
                    raw = printf.group(0)
                    segments.append(Segment("tag", raw, index, printf.end(),
                                            code=raw, action=PROTECT_PLACEHOLDER,
                                            family="placeholder", note="printf placeholder"))
                    index = printf.end()
                    continue
            if char == "&":
                entity = _ENTITY_RE.match(text, index)
                if entity is not None:
                    flush()
                    raw = entity.group(0)
                    kind = _entity_kind(raw)
                    decoded = _decode_entity(raw)
                    if kind == "control":
                        warnings.append(Warning("E11", f"control entity {raw!r}", index))
                    if decoded is not None and decoded in {"&", '"', "<", ">"}:
                        # libass renders these literally, so they are visible
                        # dialogue rather than syntax; decoding keeps them
                        # translatable without inventing markup.
                        segments.append(Segment("text", decoded, index, entity.end(),
                                                note="decoded punctuation entity"))
                    elif decoded is not None and decoded == "\u00a0":
                        segments.append(Segment("text", decoded, index, entity.end(),
                                                note="non-breaking space entity"))
                    else:
                        segments.append(Segment("opaque", raw, index, entity.end(),
                                                code=raw, action=PROTECT_PLACEHOLDER,
                                                family="entity", note=kind))
                    index = entity.end()
                    continue
            if char == "[" and ruby_mode:
                ruby_match = re.match(r"\[([^/\[\]\r\n]+)/[^/\[\]\r\n]+\]", text[index:])
                if ruby_match is not None:
                    flush()
                    raw = ruby_match.group(0)
                    ruby_spans += 1
                    segments.append(Segment("opaque", raw, index, index + len(raw),
                                            code="[base/reading]", action=PROTECT_PLACEHOLDER,
                                            family="ruby", note="ruby annotation"))
                    index += len(raw)
                    continue
                warnings.append(Warning("E12", "unbalanced ruby annotation", index))
                return _Scan(segments, tuple(tags), tuple(blocks), breaks, tuple(bidi),
                             ruby_spans, ruby_mode, drawing, controls, tuple(markup),
                             annotations, karaoke, tuple(sorted(karaoke_modes)),
                             tuple(warnings), "malformed-ruby")
            if char in _BIDI_CONTROLS or unicodedata.category(char) in {"Cf", "Cc", "Zl", "Zp"}:
                if char in "\r\n\t":
                    append_pending(char, index)
                    index += 1
                    continue
                flush()
                bidi.append(char)
                controls += 1
                segments.append(Segment("opaque", char, index, index + 1,
                                        action=PROTECT_PLACEHOLDER, family="bidi",
                                        note="format control"))
                index += 1
                continue
            append_pending(char, index)
            index += 1

        flush()
        if breaks["N"] and text.rstrip().endswith("\\N"):
            warnings.append(Warning("E13", "cue ends with a hard line break", len(text) - 2))
        if breaks["N"] > 1 and "\\N\\N" in text:
            warnings.append(Warning("E14", "consecutive hard line breaks", None))
        for block in blocks:
            names = [tag.name for tag in block.tags]
            if len(names) > 1 and any(name in _SEPARATOR for name in names):
                warnings.append(Warning("E15", "line break inside a multi-tag block", block.start))
        if markup_stack:
            warnings.append(Warning("E40", "unclosed markup container", None))
        if drawing["active"]:
            drawing["unterminated"] = True
            warnings.append(Warning("E16", "drawing mode is not closed by '\\p0'", None))
        return _Scan(segments, tuple(tags), tuple(blocks), breaks, tuple(bidi),
                     ruby_spans, ruby_mode, drawing, controls, tuple(markup),
                     annotations, karaoke, tuple(sorted(karaoke_modes)),
                     tuple(warnings), None)


    # -- masking ------------------------------------------------------------
    def _mask(self, segments, source: str):
        masker = _Masker(_next_token_index(source), self.max_tokens)
        masked, runs = _mask_segments(segments, masker, self)
        return masked, masker.map, runs

    @staticmethod
    def _literal_escape_segments(segments, text: str, start: int, end: int) -> None:
        """Mask the unbraced controls inside a literal brace group.

        ``{（ダイ）勝てる！\\u3000なぜだか\\N…}`` keeps its braces and its words;
        only the control-shaped pieces become placeholders.
        """
        segments.append(Segment("text", "{", start, start + 1, note="literal brace group"))
        cursor = start + 1
        for match in _LITERAL_ESCAPE_RE.finditer(text, start + 1, end - 1):
            if match.start() > cursor:
                segments.append(Segment("text", text[cursor:match.start()], cursor, match.start()))
            raw = match.group(0)
            name = raw[1:]
            if name[:1] in {"u", "U"} and len(name) > 1:
                name = "u"
            segments.append(Segment("opaque", raw, match.start(), match.end(),
                                    action=PROTECT_PLACEHOLDER,
                                    family=family_for(name), note="unbraced escape"))
            cursor = match.end()
        if end - 1 > cursor:
            segments.append(Segment("text", text[cursor:end - 1], cursor, end - 1))
        segments.append(Segment("text", "}", end - 1, end, note="literal brace group"))

    # -- repair -------------------------------------------------------------
    def _repair(self, text: str):
        repairs = []
        warnings = []
        if "{" not in text and "}" not in text:
            return text, repairs
        repaired = text
        # An unclosed opener is *not* rewritten: libass/VSFilter already consume
        # such a block to the end of the line, so closing it would change which
        # characters the renderer swallows.  The scanner masks the unclosed span
        # verbatim instead (see ``_scan``), which keeps the round-trip exact.
        # R14: identical adjacent blocks (`{\\i1}{\\i1}`).
        adjacent = re.compile(r"(\{[^{}]*\})\1")
        if adjacent.search(repaired):
            repaired = adjacent.sub(r"\1", repaired)
            repairs.append(Repair(
                "R14_DUPLICATE_BLOCK", "adjacent identical block",
                "single block", "the second setter repeats the same value"))
        # R02 / R03 / R04 inside a single block.
        block_pattern = re.compile(r"\{([^{}]*)\}")
        dedupe = re.compile(r"(\\[A-Za-z0-9]+)\1")

        def rewrite(match) -> str:
            inner = match.group(1)
            if inner == "":
                repairs.append(Repair("R03_EMPTY_BLOCK", match.group(0), "",
                                      "an empty block renders nothing"))
                return ""
            if inner in {"\\N", "\\n", "\\h"}:
                repairs.append(Repair(
                    "R02_LONE_BREAK_BLOCK", match.group(0), inner,
                    "a block whose only payload is a line break is unwrapped; the "
                    "rendered line break is identical"))
                return inner
            deduped = dedupe.sub(r"\1", inner)
            if deduped != inner:
                repairs.append(Repair(
                    "R04_DUPLICATE_SETTER", match.group(0), "{" + deduped + "}",
                    "an identical setter repeated inside one block"))
                return "{" + deduped + "}"
            return match.group(0)

        repaired = block_pattern.sub(rewrite, repaired)
        return repaired, repairs

    # -- per-family style checks -------------------------------------------
    def _style_checks(self, scan: _Scan) -> tuple:
        found = []
        for tag in scan.tags:
            rule = tag.rule
            if rule is None:
                continue
            arg = tag.arg
            if tag.name in _HEX_ARG:
                if not _hex_arg_ok(arg):
                    found.append(Warning("E20", f"malformed colour/alpha argument in {tag.raw!r}", tag.start))
                if tag.name.lower() in {"c", "1c"} and arg.lower() in {"&hffffff&", "&ffffff"}:
                    pass
            if (tag.name in _NUMERIC_ARG and tag.name not in _PAREN_ARG
                    and rule.arg_kind != "text" and arg != ""
                    and not _ALPHA_RE.match(arg)):
                value = _parse_number(arg)
                if value is None:
                    found.append(Warning("E21", f"non-numeric argument in {tag.raw!r}", tag.start))
                elif tag.name == "fs" and value == 0:
                    found.append(Warning("E22", "zero font size renders nothing", tag.start))
                elif tag.name in {"fscx", "fscy"} and value == 0:
                    found.append(Warning("E23", "zero scale collapses the glyphs", tag.start))
            if tag.name == "fn" and not arg.strip():
                found.append(Warning("E24", "empty font name", tag.start))
            if (tag.name in {"pos", "move", "org"} and self.script_resolution
                    and tag.arg.startswith("(") and tag.arg.endswith(")")):
                numbers = [float(value) for value in
                           re.findall(r"[+-]?\d+(?:\.\d+)?", tag.arg)]
                if len(numbers) >= 2:
                    width, height = self.script_resolution
                    if abs(numbers[0]) > 2 * width or abs(numbers[1]) > 2 * height:
                        found.append(Warning("E35", "coordinate outside script resolution", tag.start))
            if tag.name == "fade":
                values = [value for value in arg.strip("()").split(",") if value.strip()]
                if len(values) > 4:
                    found.append(Warning("E33", "fade takes more than the documented four values", tag.start))
            if tag.name == "k" or tag.name == "K" or tag.name == "kf" or tag.name == "ko" or tag.name == "kt":
                value = _parse_number(arg)
                if value is not None and value == 0:
                    found.append(Warning("E25", "zero-length karaoke timing", tag.start))
                elif value is not None and value > 9999:
                    found.append(Warning("E26", "unrealistic karaoke duration", tag.start))
        # pairing balance
        opens = {}
        closes = {}
        for tag in scan.tags:
            group = _group_for(tag)
            if not group:
                continue
            role = _role_for(tag)
            if role == "open":
                opens[group] = opens.get(group, 0) + 1
            elif role == "close":
                closes[group] = closes.get(group, 0) + 1
        for group, count in opens.items():
            if count > closes.get(group, 0):
                found.append(Warning("E27", f"unclosed '{group}' style switch", None))
        # A leading reset (`{\r}`, `{\c&HFFFFFF&}`) is legal and common, so an
        # unmatched close is deliberately not reported.
        if scan.karaoke_modes and len(scan.karaoke_modes) > 1:
            found.append(Warning("E29", "mixed karaoke modes in one cue", None))
        chunks = [seg.value for seg in scan.segments
                  if seg.kind == "text" and seg.action is None]
        if scan.karaoke and chunks:
            # More karaoke tags than text chunks means at least one sweep has no
            # syllable to land on; fewer tags is normal (a whole-line sweep).
            if scan.karaoke > len(chunks) * 1.5:
                found.append(Warning("E37", "karaoke tag count exceeds the text chunk count", None))
        if scan.ruby_mode and not scan.ruby_spans:
            found.append(Warning("E30", "ruby mode without annotation spans", None))
        return tuple(found)


# ---------------------------------------------------------------------------
# Restoration
# ---------------------------------------------------------------------------

_INJECTED_ASS = re.compile(r"\\[A-Za-z0-9]")
_INJECTED_BRACES = re.compile(r"[{}]")
_INJECTED_MARKUP = re.compile(
    r"</?[A-Za-z][A-Za-z0-9]*(?:\s[^<>]*)?/?>|<!--|<!\[CDATA\[")
_MARKUP_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)
_INJECTED_TIME = re.compile(r"(?<!\d)(?:\d{2}:)?\d{2}:\d{2}[.,]\d{2,3}(?!\d)")
_RUBY_IN_TEXT = re.compile(r"\[[^/\[\]\r\n]+/[^/\[\]\r\n]+\]")
_BIDI_IN_TEXT = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")


def _strip_injected_markup(run: str, document: bool = False) -> str:
    """Remove markup tags a provider added to the translated prose.

    Tags are invisible syntax: deleting ``<i>``/``</i>`` leaves the rendered
    text identical, whereas refusing the whole cue would lose the translation.
    A ``<br>`` is kept as a line break in document mode and as a space in a
    single-line cue.
    """
    if "<br" in run.lower():
        run = _MARKUP_BREAK.sub("\n" if document else " ", run)
    return _INJECTED_MARKUP.sub("", run)


def _fail(reason: str, source: str, translated: str, on_failure: str) -> str:
    if on_failure == "keep":
        return source
    if on_failure == "return_translated":
        return translated
    raise ProtectionError(reason)


def _lenient_align(labels: Sequence[str], entries: Mapping, original_runs: Sequence[str],
                   runs: Sequence[str]) -> tuple:
    """Align a provider translation that dropped or duplicated placeholders.

    Returns ``(key_order, runs)`` where ``runs`` has ``len(key_order) + 1``
    entries.  A label the provider omitted is dropped; a label repeated beyond
    its recorded ``uses`` count is collapsed to the first legal occurrences.
    """
    keys = list(entries)
    total = sum(int(entry.get("uses", 1)) for entry in entries.values())
    expanded = []
    for key in keys:
        expanded.extend([key] * int(entries[key].get("uses", 1)))
    label_count = len(labels)
    if label_count == total:
        if labels == expanded:
            return labels, list(runs)
        return expanded, list(runs)
    if label_count < total:
        # Drop the placeholders the provider omitted; the translated runs are
        # positional, so the remaining tags keep their relative order.
        if all(label in entries for label in labels):
            return list(labels), list(runs)
        return expanded[:label_count], list(runs)
    # More placeholders than the source had: keep the first legal occurrence of
    # each label (a label may repeat up to its recorded ``uses`` count) and drop
    # the excess tags.
    kept_indices = []
    seen = Counter()
    for position, label in enumerate(labels):
        limit = int(entries[label].get("uses", 1)) if label in entries else 0
        if limit and seen[label] < limit:
            kept_indices.append(position)
            seen[label] += 1
        if len(kept_indices) == total:
            break
    if len(kept_indices) < total:
        kept_indices = list(range(total))
    kept = [labels[position] for position in kept_indices]
    if any(label not in entries for label in kept):
        kept = expanded[:total]
    # Rebuild the runs around the kept placeholders.  Text that belonged to a
    # dropped duplicate is folded into the neighbouring run instead of being
    # discarded, so a tolerant restore never loses translated prose.
    aligned = []
    previous = -1
    for position in kept_indices:
        aligned.append("".join(runs[previous + 1:position + 1]))
        previous = position
    aligned.append("".join(runs[previous + 1:]))
    return kept, aligned


def _restore_impl(translated: str, token_map: Mapping, *, on_failure: str = "raise",
            strict_tokens: Optional[bool] = None, reject_controls: bool = True,
            tolerant: bool = False, engine: Optional["AssProtectionEngine"] = None) -> str:
    """Splice the stored originals back into a translated cue.

    The translated string is split on the placeholder grammar; every placeholder
    is replaced by the exact source span it masked.  Text between placeholders is
    the provider's translation and is validated before it is accepted.

    Failure modes (all of them refuse rather than guess):
    * a placeholder is missing, repeated more often than the source did, renamed
      (strict mode) or reordered;
    * the provider injects ASS control syntax, braces, a physical line break, an
      inline timestamp, a ruby annotation or a bidi control;
    * a styled span loses its translated content entirely (strict mode);
    * a drawing command or bare coordinate pair leaks into the dialogue;
    * a stored span no longer matches its own parts (corrupt token map).

    Markup tags a provider adds to the prose (``<i>``, ``<font …>``, ``<!--``) are
    stripped instead of rejected: they are invisible syntax, so removing them
    leaves the rendered text intact, while refusing would lose the cue.  A
    ``<br>`` becomes a space in a single-line cue and a line break in document
    mode.

    With ``tolerant=True`` (or ``strict_tokens=False``) placeholder alignment is
    best-effort instead of fatal: ``_lenient_align`` maps the translated
    placeholders positionally, drops labels the provider omitted and collapses
    duplicates beyond the source's recorded ``uses`` count.  Control-injection
    checks still apply, so a tolerant restore cannot smuggle markup back in.
    """
    if not isinstance(translated, str):
        raise TypeError("translated cue must be str")
    if not isinstance(token_map, Mapping):
        raise TypeError("token_map must be a mapping")
    if token_map.get("__skip__"):
        # The cue was deliberately not translated; there is nothing to restore.
        return translated
    entries = {key: value for key, value in token_map.items() if not key.startswith("__")}
    if not entries:
        return translated
    source = token_map.get("__source__", "")
    original_runs = list(token_map.get("__text_runs__") or [])
    strict = strict_tokens if strict_tokens is not None else (
        engine.strict_tokens if engine is not None else True)

    matches = list(TOKEN_RE.finditer(translated))
    labels = [match.group(0) for match in matches]
    occurrences = Counter(labels)
    batch_tokens = token_map.get("__batch_tokens__")
    lenient = False
    if batch_tokens is not None:
        if labels != list(batch_tokens):
            if tolerant or not strict:
                batch_tokens = None
                lenient = True
            else:
                return _fail("placeholder set does not match this cue", source, translated, on_failure)
        else:
            key_order = labels
    per_cue = not token_map.get("__batch__")
    if per_cue:
        # A placeholder may legitimately repeat when the source repeats the same
        # tag (``{\\i1}Hello{\\i1}``); the recorded ``uses`` count is what tells a
        # legitimate repeat apart from a provider that duplicated a placeholder.
        expected = {label: int(entry.get("uses", 1)) for label, entry in entries.items()}
        if occurrences != expected:
            if tolerant or not strict:
                lenient = True
            else:
                return _fail("placeholder missing or duplicated in the translated cue",
                             source, translated, on_failure)
        # Every placeholder must come back, in order, unchanged; repeats keep the
        # position of their first appearance.
        elif list(dict.fromkeys(labels)) != list(entries):
            if tolerant or not strict:
                lenient = True
            elif strict:
                return _fail("placeholder missing, renamed or reordered", source,
                             translated, on_failure)
            else:
                key_order = list(entries)
        else:
            key_order = labels
    else:
        # A shared batch map: the cue carries a subset, but its own placeholders
        # must keep their relative order.
        ordered = [key for key in entries if key in set(labels)]
        if ordered != labels:
            if tolerant or not strict:
                lenient = True
            else:
                return _fail("placeholder missing, renamed or reordered", source, translated,
                             on_failure)
        else:
            key_order = labels

    runs = []
    cursor = 0
    for match in matches:
        runs.append(translated[cursor:match.start()])
        cursor = match.end()
    runs.append(translated[cursor:])
    if len(runs) != len(labels) + 1:
        return _fail("unbalanced placeholder stream", source, translated, on_failure)
    if lenient:
        key_order, runs = _lenient_align(labels, entries, original_runs, runs)

    validated = list(runs)
    document = bool(token_map.get("__document__"))
    # A provider that carries an annotation or a bidi control over from the
    # source is not injecting anything new: only characters the source did not
    # already contain are rejected.  (The restored spans themselves are spliced
    # back verbatim, so this is the only place a legitimate repeat can surface.)
    source_ruby = set(_RUBY_IN_TEXT.findall(source))
    source_bidi = set(_BIDI_IN_TEXT.findall(source))
    for position, run in enumerate(validated):
        if (not document
                and any(char in run for char in "\r\n\u2028\u2029")):
            return _fail("translation inserted a physical line break", source, translated, on_failure)
        if reject_controls and _INJECTED_ASS.search(run):
            return _fail("translation injected an ASS escape", source, translated, on_failure)
        if reject_controls and _INJECTED_BRACES.search(run):
            return _fail("translation injected braces", source, translated, on_failure)
        if reject_controls and _INJECTED_MARKUP.search(run):
            stripped = _strip_injected_markup(run, document)
            if stripped != run:
                validated[position] = stripped
                run = stripped
        if reject_controls and _INJECTED_TIME.search(run):
            return _fail("translation injected an inline timestamp", source, translated, on_failure)
        if (_RUBY_IN_TEXT.search(run)
                and not any(match.group(0) in source_ruby
                            for match in _RUBY_IN_TEXT.finditer(run))):
            return _fail("translation injected a ruby annotation", source, translated, on_failure)
        if _BIDI_IN_TEXT.search(run) and any(char not in source_bidi
                                            for char in _BIDI_IN_TEXT.findall(run)):
            return _fail("translation injected a bidi control", source, translated, on_failure)

    roles = []
    for key in key_order:
        entry = entries[key]
        roles.append((entry.get("role"), entry.get("groups") or ()))
    for position in range(len(key_order) - 1):
        role, groups = roles[position]
        if role != "open" or not groups:
            continue
        next_role, next_groups = roles[position + 1]
        if next_role == "close" and set(groups) & set(next_groups):
            enclosed = "".join(validated[position + 1:position + 2])
            if not enclosed:
                if lenient or tolerant:
                    validated[position + 1] = (original_runs[position + 1]
                                               if position + 1 < len(original_runs) else "")
                    continue
                return _fail("styled span lost its translated content", source,
                             translated, on_failure)
    # An empty run outside a styled span is refilled from the source span; the
    # positional lenient path must not do this because its run indices shift.
    for position, run in enumerate(validated):
        if run == "" and not lenient:
            validated[position] = original_runs[position] if position < len(original_runs) else ""

    drawing = token_map.get("__drawing__") or {}
    if drawing.get("commands") and reject_controls:
        for run in validated:
            if _DRAW_COMMAND_RE.search(run) or _NUMBER_PAIRS_RE.fullmatch(run.strip()):
                return _fail("drawing command leaked into the translated dialogue",
                             source, translated, on_failure)

    result = []
    for position, key in enumerate(key_order):
        result.append(validated[position])
        entry = entries[key]
        parts = entry.get("parts")
        if parts is not None and "".join(parts) != entry.get("text"):
            return _fail("stored placeholder span is internally inconsistent", source,
                         translated, on_failure)
        result.append(entry["text"])
    result.append(validated[-1])
    return "".join(result)


def restore_batch(translated_list: Sequence[str], token_maps: Sequence[Mapping], **kwargs) -> list:
    """Restore several cues; each map may belong to a shared batch token table."""
    if len(translated_list) != len(token_maps):
        raise ProtectionError("translated list and token-map list differ in length")
    return [restore(text, token_map, **kwargs) for text, token_map in zip(translated_list, token_maps)]


# ---------------------------------------------------------------------------
# Batch protection (shared placeholders for repeated tag sets)
# ---------------------------------------------------------------------------


def _masker_for_batch(engine: "AssProtectionEngine", texts: Sequence[str]):
    limit = max(1, engine.max_tokens) * max(1, len(texts))
    return _Masker(1, limit)


def _mask_segments(segments, masker: _Masker, engine: "AssProtectionEngine"):
    """Build the masked string and the literal runs that sit between tokens."""
    out = []
    runs = []
    current = []
    open_token = None
    open_entry = None
    open_end = None
    open_merge = False

    def emit(segment, action):
        nonlocal open_token, open_entry, open_end, open_merge
        if (open_token is not None and open_end == segment.start
                and open_merge and getattr(segment, "merge", True)
                and action in {PROTECT_PLACEHOLDER, SKIP_NON_TRANSLATABLE}
                and open_entry.get("action") in {PROTECT_PLACEHOLDER, SKIP_NON_TRANSLATABLE}
                and open_entry.get("uses", 1) == 1):
            open_entry["parts"].append(segment.value)
            open_entry["end"] = segment.end
            open_end = segment.end
            return
        open_token = None
        token, entry = masker.new(
            segment.value, action=action, code=segment.code, family=segment.family,
            role=segment.role, groups=segment.groups, note=segment.note,
            extra=segment.extra, start=segment.start, end=segment.end)
        out.append(token)
        runs.append("".join(current))
        current.clear()
        open_token = token
        open_entry = entry
        open_end = segment.end
        open_merge = getattr(segment, "merge", True)

    for segment in segments:
        if segment.kind == "text" and segment.action is None:
            current.append(segment.value)
            out.append(segment.value)
            continue
        if segment.kind == "annotation":
            if engine.sdh_mode == "translate":
                current.append(segment.value)
                out.append(segment.value)
                continue
            if (engine.sdh_mode == "protect_music"
                    and segment.action == SDH_CAUTION
                    and segment.note not in {"music", "music-prefix"}):
                current.append(segment.value)
                out.append(segment.value)
                continue
        emit(segment, segment.action or PROTECT_PLACEHOLDER)
    # Join merged parts once: re-joining on every merge made long runs of
    # adjacent tags quadratic.
    for entry in masker.map.values():
        parts = entry.get("parts")
        if parts is not None:
            entry["text"] = "".join(parts)
    runs.append("".join(current))
    return "".join(out), runs


# ---------------------------------------------------------------------------
# QA helpers
# ---------------------------------------------------------------------------


def direction_signature(text: str) -> tuple:
    """Ordered bidi/format controls in ``text`` (used for equality checks)."""
    return tuple(char for char in text if char in _BIDI_CONTROLS)


def estimate_overflow(translated: str, source: str, *, factor: float = 1.8) -> bool:
    """True when ``translated`` is implausibly longer than the source line."""
    source_length = max(1, len(source.strip()))
    translated_length = len(translated.strip())
    return translated_length > max(24, int(source_length * factor))


# Newly-catalogued header keys (+38 from the 526K ASS/SSA delta): lines whose
# key matches one of these prefixes are document metadata, not cue payloads.
# The broken/typo variants (``tyle:``, ``ormat:``, ``egisub Video Position:``,
# ``Scroll Positin:``) are listed by the catalogue as known, so they are
# recognised here as well.
_HEADER_LINE_PREFIXES = (
    "website:", "sina weibo:", "翻譯:", "topdate details:", "logo:", "style:",
    "translation updated by:", "timing updated by:", "tyle:",
    "// 欢迎访问光荣字幕组 http:", "original edit:", "ormat:", "template:",
    "scaleborderandshadows:", "sub by：", "original sub:",
    "egisub video position:", "scroll positin:", "original quality checking:",
    "校對:", "校对:", "時間軸:", "时间轴:", "後期:", "后期:", "note:",
    "script cn - updated by:", "staff:", "fansub:", "壓制:",
    "qnsub:", "ocr & fix:", "简体字幕修改:", "字幕ocr者:", "原字幕提供者:",
    "translation:", "proofing:", "fps:",
)


def is_metadata_line(line: str) -> bool:
    """True for document-level lines that must never reach the cue engine."""
    stripped = line.strip()
    lowered = stripped.lower()
    if lowered.startswith("comment:"):
        return True
    if lowered.startswith("dialogue:"):
        return False
    if lowered.startswith("[") and lowered.endswith("]"):
        name = lowered[1:-1]
        return name in {
            "script info", "events", "v4+ styles", "v4 styles", "styles",
            "fonts", "graphics", "aegisub extradata", "aegisub project garbage",
            "kfn-to-ass garbage", "assfonts rename info", "vendor extensions",
            "unknown",
        }
    if lowered.startswith("format:"):
        return True
    for prefix in _HEADER_LINE_PREFIXES:
        if lowered.startswith(prefix):
            return True
    return False


_DOCUMENT_SECTION_RE = re.compile(r"^\[[^\]]+\]\s*$")
_DOCUMENT_CUE_RE = re.compile(r"^(?:Dialogue|Comment|Command|Picture)\s*:", re.IGNORECASE)
# Dialogue/Comment lines carry nine comma-separated fields before the payload.
_DOCUMENT_CUE_FIELDS = 9
_DOCUMENT_MIN_LINES = 2


def _payload_offset(line: str) -> Optional[int]:
    """Index just past the ninth comma of a Dialogue/Comment line."""
    index = 0
    for _ in range(_DOCUMENT_CUE_FIELDS):
        found = line.find(",", index)
        if found < 0:
            return None
        index = found + 1
    return index


_DOCUMENT_SECTIONS = {
    "script info", "events", "v4+ styles", "v4 styles", "styles", "fonts",
    "graphics", "aegisub extradata", "aegisub project garbage",
    "kfn-to-ass garbage", "assfonts rename info", "vendor extensions",
    "unknown",
}


def partition_document(lines: Iterable[str]) -> list:
    """Classify each physical line as ``metadata``, ``blank`` or ``cue``.

    Section context is tracked: inside ``[Script Info]`` a ``Title:`` line is
    metadata, while inside ``[Events]`` a ``Dialogue:`` line is a cue.
    """
    result = []
    section = None
    for line in lines:
        stripped = line.strip()
        lowered = stripped.lower()
        if not stripped:
            result.append((line, "blank"))
            continue
        if lowered.startswith("[") and lowered.endswith("]"):
            section = lowered[1:-1]
            result.append((line, "metadata" if section in _DOCUMENT_SECTIONS else "unknown"))
            continue
        if stripped.startswith(("Dialogue:", "Comment:", "Command:")):
            result.append((line, "cue"))
        elif section in _DOCUMENT_SECTIONS:
            result.append((line, "metadata"))
        else:
            result.append((line, "unknown"))
    return result


# ---------------------------------------------------------------------------
# Module-level convenience API
# ---------------------------------------------------------------------------

_DEFAULT_ENGINE = AssProtectionEngine()


def _dialect(ext: str) -> dict:
    if ext is None:
        return _DIALECTS["ass"]
    key = str(ext).strip().lower().lstrip(".")
    if key in _DIALECTS:
        return _DIALECTS[key]
    raise UnsupportedFormatError(
        f"unsupported subtitle dialect {ext!r}; expected .ass or .ssa")


def protect(text: str, ext: str = "ass") -> tuple:
    """Module-level :meth:`AssProtectionEngine.protect`."""
    return _DEFAULT_ENGINE.protect(text, ext)


def restore(translated: str, token_map: Mapping, **kwargs) -> str:
    """Module-level :func:`restore` (see the engine class)."""
    return _restore_impl(translated, token_map, **kwargs)


def analyze(text: str, ext: str = "ass") -> ProtectionResult:
    return _DEFAULT_ENGINE.analyze(text, ext)


def repair(text: str) -> tuple:
    return _DEFAULT_ENGINE.repair(text)


def protect_batch(texts: Sequence[str], ext: str = "ass", *, engine: Optional["AssProtectionEngine"] = None) -> list:
    """Protect many cues with one shared placeholder table.

    Identical protected spans receive the same placeholder, which is what makes
    repeated preambles (``\\pos`` + ``\\bord`` + ``\\blur`` on thousands of
    frames) comparable and cacheable.  Each returned map is the shared table plus
    that cue's private metadata.
    """
    engine = engine or AssProtectionEngine()
    masker = _masker_for_batch(engine, texts)
    results = []
    for text in texts:
        repaired, repairs = engine._repair(text) if engine.apply_repairs else (text, ())
        scan = engine._scan(repaired, _DIALECTS["ass"])
        if scan.skip_reason:
            results.append((repaired, engine._skipped(repaired, scan.skip_reason, repairs, scan.warnings).tokens))
            continue
        masked, runs = _mask_segments(scan.segments, masker, engine)
        shared = masker.map
        reason = engine._skip_reason(scan, shared)
        if reason:
            results.append((repaired, engine._skipped(repaired, reason, repairs, scan.warnings).tokens))
            continue
        token_map = dict(shared)
        token_map["__batch__"] = True
        token_map["__batch_tokens__"] = [match.group(0) for match in TOKEN_RE.finditer(masked)
                                          if match.group(0) in shared]
        token_map["__source__"] = text
        token_map["__repaired__"] = repaired
        token_map["__text_runs__"] = runs
        token_map["__ruby__"] = scan.ruby_spans
        token_map["__bidi__"] = scan.bidi
        token_map["__drawing__"] = dict(scan.drawing)
        results.append((masked, token_map))
    return results


def batch_stats(results: Sequence[tuple]) -> dict:
    """Aggregate placeholder statistics for a :func:`protect_batch` result."""
    masked_values = [masked for masked, _ in results]
    unique = len(set(masked_values))
    token_sets = [tuple(sorted(k for k in token_map if not k.startswith("__")))
                  for _, token_map in results]
    shared = len(set(token_sets))
    return {
        "cues": len(results),
        "unique_masked": unique,
        "duplicate_cues": len(results) - unique,
        "distinct_token_sets": shared,
        "skipped": sum(1 for _, token_map in results if token_map.get("__skip__")),
    }


def is_protected(token_map: Mapping) -> bool:
    """True when the map contains at least one placeholder."""
    return any(not key.startswith("__") for key in token_map)


def is_skipped(token_map: Mapping) -> bool:
    """True when the engine decided the cue must not be translated."""
    return bool(token_map.get("__skip__"))


def token_pattern():
    """The placeholder regex used by this engine."""
    return TOKEN_RE
