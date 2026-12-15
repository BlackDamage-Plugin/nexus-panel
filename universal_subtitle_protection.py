"""Isolated, standard-library subtitle protection engine.

Public API:
    masked_text, token_map = ENGINE.protect(source_text, extension)
    restored_text = ENGINE.restore(translated_text, token_map)

Syntax is protected with ordered ``⟪NX_0001⟫`` tokens, but a token is not a
generic semantic policy: ``TokenMap.mechanics`` distinguishes ASS emphasis,
karaoke syllable timing, transforms, font metrics, placement/clipping, drawing
payloads, and the three ASS line-break/space controls; WebVTT cue timing and
layout; TTML clocks, regions, and ruby/line layout; YTT paragraph/section timing
and pooled styles; SAMI sync/class blocks; MicroDVD frame ranges/styles/line
breaks; SCC frame/word controls; STL text-route rejection and field controls;
and other cue/document metadata. HTML/XML/VTT semantic spans, placeholders,
Unicode bidi/zero-width controls, markup entities, and malformed code-shaped fragments
are handled as their own families. Ordinary braced sound captions, angle-bracket
prose, and slash-prefixed words are deliberately not blanket-masked.

Invalid/reordered token output fails closed to the original source retained in
``TokenMap``. Passing the unchanged masked output back to ``restore`` is
byte-exact, including source spelling/whitespace affected by recorded repairs.
If the caller edits the masked dialogue, only deterministic repairs recorded
in the source are applied to that translated output; ``normalize_inline`` exposes
the repair policy directly. Repairs never consume physical line separators.
This module has no imports from the NEXUS parser/pipeline and can be adopted
behind an adapter later.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from bisect import bisect_right
import unicodedata
from typing import Mapping, Optional


class SubtitleProtectionError(ValueError):
    """Unsafe, malformed, unsupported, or binary subtitle input."""


class SubtitleContainerDetected(SubtitleProtectionError):
    """Container or binary signature found in a text subtitle route."""


class SubtitleFormatMismatch(SubtitleProtectionError):
    """Strong document signature conflicts with the requested extension."""


@dataclass(frozen=True)
class SyntaxRepair:
    rule: str
    before: str
    after: str
    start: int


@dataclass(frozen=True)
class SubtitleProbe:
    extension: str
    encoding_hint: str
    byte_length: int
    text_prefix: str


class TokenMap(dict[str, str]):
    """Mapping from sequential marker to exact original span.

    ``original_source`` is a fail-closed recovery copy. It is an attribute, not
    a token-map entry, so normal callers can treat this object as a dict.
    ``normalized_source`` is the lossless source used for tokenization (the
    original spelling); ``repaired_source`` is the preview of recorded repairs
    that are applied only when dialogue changes. Literal NX markers that were
    themselves covered by syntax are recorded separately for safe restoration.
    """
    def __init__(self, *args, original_source: str, normalized_source: str,
                 extension: str, repairs: tuple[SyntaxRepair, ...] = (),
                 mechanics: Optional[Mapping[str, str]] = None,
                 mechanic_details: Optional[Mapping[str, tuple[str, ...]]] = None,
                 effect_groups: tuple[dict[str, object], ...] = (),
                 repaired_source: Optional[str] = None,
                 literal_markers: frozenset[str] = frozenset(), **kwargs):
        super().__init__(*args, **kwargs)
        self.original_source = original_source
        self.normalized_source = normalized_source
        self.extension = extension
        self.repairs = repairs
        self.repaired_source = repaired_source if repaired_source is not None else normalized_source
        self.literal_markers = literal_markers
        self.mechanics = dict(mechanics or {})
        self.mechanic_details = dict(mechanic_details or {})
        self.effect_groups = effect_groups


class UniversalSubtitleProtectionEngine:
    """Magic-byte guard, conservative repairs, and reversible syntax masking."""

    CONTAINER_SIGNATURES = (
        (b"\x1a\x45\xdf\xa3", "Matroska/EBML (MKS/MKV)"),
        (b"PK\x03\x04", "ZIP local-file header"),
        (b"PK\x01\x02", "ZIP central directory"),
        (b"PK\x05\x06", "ZIP end-of-central-directory"),
        (b"PK\x07\x08", "ZIP data descriptor"),
        (b"PK\x06\x06", "ZIP64 end-of-central-directory"),
        (b"PK\x06\x07", "ZIP64 locator"),
    )
    TEXT_BOMS = (
        (b"\xef\xbb\xbf", "utf-8-sig"),
        (b"\xff\xfe", "utf-16-le"),
        (b"\xfe\xff", "utf-16-be"),
    )

    TOKEN_RE = re.compile(r"⟪NX_\d{4,}⟫")
    ENTITY_RE = re.compile(r"&(?:#[xX][0-9a-fA-F]+|#\d+|[A-Za-z][A-Za-z0-9_-]*);")
    PLACEHOLDER_RE = re.compile(r"%(?:d|i|s|u)|\{\{[^{}\r\n]+\}\}|\{(?:NUM|[A-Z][A-Z0-9_]*|\d+)\}|\{\}")
    PRINTF_PLACEHOLDER_RE = re.compile(r"%(?:[-+#0 ]*\d*(?:\.\d+)?[diufs])")
    ESCAPED_CONTROL_RE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|x[0-9a-fA-F]{2})")
    CURLY_RE = re.compile(r"\{[^{}\r\n]*\}")
    PHYSICAL_LINE_RE = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
    MARKUP_START_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9_.:-]*)\b")
    SPACED_OPEN_MARKUP_RE = re.compile(r"<\s+([A-Za-z][A-Za-z0-9_.:-]*)\b")
    INLINE_TIME_RE = re.compile(r"<(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")
    LRC_TIME_RE = re.compile(r"\[(?:\d+:\d{2}:\d{2}|\d+:\d{2})(?:[.:]\d{1,3})?\]")
    ELRC_TIME_RE = re.compile(r"<(?:\d+:\d{2}:\d{2}|\d+:\d{2})(?:[.:]\d{1,3})?>")
    LRC_METADATA_RE = re.compile(r"\[(?:ar|ti|al|by|re|ve|au|length|id|offset|tool|language|la|encoding):[^\]\r\n]*\]", re.I)
    LRC_METADATA_PREFIX_RE = re.compile(r"(?m)^[ \t]*(?:" + LRC_METADATA_RE.pattern + r"[ \t]*)+", re.I)
    ASS_ESCAPE_RE = re.compile(r"\\(?:N|n|h)")
    # Legacy SAMI exports may embed RTF-style escaped byte literals. Keep these
    # escapes scoped to SAMI rather than treating all backslash text as syntax.
    SAMI_RTF_BYTE_RE = re.compile(r"\\'[0-9a-fA-F]{2}")
    SAMI_RTF_FONT_RE = re.compile(r"\\f\d+")
    # Legacy SAMI/fansub title cards use this non-HTML pseudo-tag syntax.
    # Keep the rule extension-scoped so prose like <font-size:22pt> in other
    # text formats is not treated as renderer metadata.
    SAMI_FONT_SIZE_RE = re.compile(r"<\s*/?\s*font\s*-\s*size\s*:\s*[^<>\r\n]*>", re.I)
    # WebVTT defines no backslash quoting; archival files still contain literal
    # backslash-quote pairs. Shield only the pair, leaving dialogue translatable.
    VTT_ESCAPED_QUOTE_RE = re.compile(r'\\"')
    # A small SRT-only lexicon for angle-bracketed SDH/editorial cues observed
    # in Wave 19. It deliberately requires cue-like vocabulary: arbitrary
    # <word> text and names such as <Alette> remain dialogue, not markup.
    SRT_SDH_SIMPLE_TAG_RE = re.compile(
        r"<\s*(?:ahem|airhorn|amazed|anger|angst|awed|bewildered|bite|blushing|"
        r"breath|breathing|dead|death|disgust|door|dying|eating|embarrassed|excited|"
        r"faint|farewells|fawning|fear|flirty|gasp|gasping|giggle|giggles|giggling|groan|growl|"
        r"grunt|gulp|happy|hmph|hmm?|hmmm|humming|inhale|laughter|laugher|laughing|"
        r"laugh|land|lick|mad|mew|miffed|moaning|mockings|nerves|nervous|noise|"
        r"notice|noticing|react|outrage|pain|pained|pains|panic|panicking|panting|pissed|"
        r"punch|quietly|reaction|realization|relaxes|roar|rumbles|scared|scoff|"
        r"scream|screams|screaming|seething|shocked|shoving|shy|sigh|silence|"
        r"smirking|sob|sobbing|startled|static|struggles|stunned|surprise|surprised|"
        r"swoon|swoony|terror|thud|ugh|vexed|whew|whimper|whimpering|whistle|yawn|"
        r"yawning|laughs|sings|murmurs|slaps)(?:[.!?…]+)?\s*>", re.I)
    SRT_SDH_COMPOUND_TAG_RE = re.compile(
        r"<\s*(?:angry|annoyed|battle|breath|breathing|cash|chanting|chomped|"
        r"clearing|conniving|countermass|cowering|crowd|crying|death|distant|door|"
        r"dying|earthquake|eating|evil|extended|excited|exhausted|explosion|faint|"
        r"fear|final|flashback|flinch|food|forming|gasp|gasping|getting|giggling|"
        r"girls|grunt|hairy|happy|heavy|holding|huge|jet|knock|lascivious|laughing|"
        r"leather|little|maximum|more|mp|nervous|nodding|notice|notices|ominous|"
        r"not|om|pain|panic|panting|pained|pissed|remove|restless|revenge|running|rustling|"
        r"scared|screaming|shocked|sigh|sinister|single|smug|sneaky|snooty|sounds|"
        r"spit|startled|street|student|students|suddenly|surprise|swoosh|taken|"
        r"terror|thoughtful|turning|ugh|uneasy|water|whimpering|yawning)(?:\s+|,\s*)"
        r"[^<>]*(?:laugh|gasp|scream|breath|whimper|grunt|groan|huff|react|noise|"
        r"foley|death|cry|chatter|mumble|howl|roar|sigh|yell|shout|running|fall|"
        r"punch|engine|throat|relief|alarm|walla|blow|sleep|smirk|wings|footfall|"
        r"gigg|sing|scream|pain|sex|sound|knock|slap|torture|speak|creak|growl)[^<>]*\s*>", re.I)
    SRT_SDH_ACTION_RE = re.compile(
        r"<\s*(?:(?:phone|telephone|doorbell|bell)\s+(?:rings?|ringing|buzzes|buzzing|vibrates|vibrating)|"
        r"scraping\s+(?:sound|noise)|points?\s+(?:at|to)\s+[^<>]+|"
        r"clicks?\s+(?:a\s+)?(?:selfie|photo|picture)|audio\s+(?:file|playing|starts|stops))"
        r"(?:[.!?…]+)?\s*>", re.I)
    ASS_COMMAND_RE = re.compile(
        r"\\(?:(?:[1-4]?c)(?:&H?[0-9a-f]{3,8}&?)?|alpha(?:&H?[0-9a-f]{2,8}&?)?|"
        r"an[1-9]|(?:b|i|u|s)-?\d+|(?:fs|fsc|fscx|fscy|fsp|bord|shad|blur|be|fr|frx|fry|frz|fax|fay|pbo|fe|p)[+-]?\d+(?:\.\d+)?[)\]]?|"
        r"(?:pos|move|org|clip|iclip|fad|fade|t)\([^(){}\r\n]*(?:\)|$)|"
        r"(?:k|K|kf|ko|kt)\d+|(?:fn|r)[A-Za-z0-9_-]+(?=$|[\\{}])|q[0-3])", re.I)
    ASS_EMPTY_FN_RE = re.compile(r"\\fn$", re.I)
    FANSUB_COMMENT_RE = re.compile(r"\\(?!N[A-Za-z])[A-Z][a-z]+(?:[?!]+|\s+[^{}]+)")
    UNKNOWN_ASS_COMMAND_RE = re.compile(
        r"\\(?!(?:N|n|h)(?![A-Za-z0-9]))[A-Za-z][A-Za-z0-9]*"
        r"\([^(){}\r\n]*(?:\)|$)")
    ASS_VENDOR_COMMAND_RE = re.compile(
        r"\\(?:xshad|yshad|xbord|ybord|facy|fcsx|fcsy|fcxy|xhad|ysha|fat|fx|fz|"
        r"fc|eb|ei|yq|q|ja|fae|fafd|faqd|fd|fdae|f\d+)(?:&H[0-9a-f]+&?|"
        r"\([^{}\r\n]*\)|[+-]?\d+(?:\.\d+)?)?(?![A-Za-z])", re.I)
    ASS_MALFORMED_COMMAND_RE = re.compile(
        r"\\(?:\d+(?:\.\d+)?|&(?:clip|iclip)\([^{}\r\n]*\)|&H[0-9a-f]+&?)", re.I)
    ASS_UNKNOWN_ATOM_RE = re.compile(r"\\[A-Za-z][A-Za-z0-9]*")
    ASS_PARTIAL_KNOWN_RE = re.compile(
        r"\\(?:fscx|fscy|fsp|bord|shad|blur|be|frx|fry|frz|fax|fay|fs|"
        r"an|[1-4]c|alpha)(?=$|[\\}])", re.I)
    ASS_PARTIAL_COLOR_RE = re.compile(
        r"\\(?:(?:[1-4]?c|[1-4]a|alpha)&H[0-9a-f]{0,8}&?)", re.I)
    # The V6 delta contains damaged colors, missing arguments and nested
    # functions; recognize their syntax, not an arbitrary slash-prefixed word.
    ASS_COLOR_V6_RE = re.compile(
        r"\\(?!a[0-9])(?:(?:0?1|[0-5])?[ca]|alpha)[ \t]*(?:(?:&(?:amp;)?[ \t]*H[ \t]*|H&[ \t]*|&[ \t]*)"
        r"(?:&(?:lt|gt);[^{}\\\r\n]*?&(?:lt|gt);|[0-9A-Za-z]{0,16})"
        r"(?:[ \t]*&(?:amp;)?|[ \t]*&)?|"
        r"(?:&(?:amp;)?[ \t]*)?H[0-9A-F]{1,8}|[0-9A-F]{1,8})"
        r"(?:[ \t]+&(?=[ \t\\{}]|$))?[)\]]?(?![A-Za-z0-9])", re.I)
    ASS_COLOR_ALIAS_RE = re.compile(r"\\(?:H[0-9A-F]{2,8}&?|&H[0-9A-F]{1,8}&?)", re.I)
    ASS_VENDOR_V6_RE = re.compile(r"\\(?:gray|umm|pbo|fe|fsc|fry)(?![A-Za-z])", re.I)
    ASS_SPACED_COMMAND_RE = re.compile(
        r"\\[ \t]+(?:an[1-9]|(?:fs|fscx|fscy|fsp|bord|shad|blur|be|fr[xyz]?|p)[+-]?\d+(?:\.\d+)?|"
        r"(?:[1-4]?[ca]|alpha)[ \t]*(?:&(?:amp;)?[ \t]*H[ \t]*|H&[ \t]*|&[ \t]*)"
        r"[0-9A-Za-z]{0,16}(?:[ \t]*&(?:amp;)?)?)(?=$|[\\{}<>\s,;])", re.I)
    ASS_BARE_KNOWN_RE = re.compile(
        r"\\(?!frz[ \t]+\d)(?:pos|move|org|iclip|clip|fad|fade|fn|fs|fscx|fscy|fsp|bord|shad|blur|be|"
        r"frx|fry|frz|fax|fay|fr|an|pbo|fe|fsc|k[fo]?|K|q|r|p|i|b|u|s|t|a|[1-4]?[ca]|alpha)"
        r"(?=$|[\\{}<>\s,;().?!\]]|&(?:lt|amp);)", re.I)
    ASS_FUNCTION_START_RE = re.compile(
        r"\\(?:pos|move|org|iclip|clip|fad|fade|t|frx|fry|frz|fr|bord|shad|blur|be|pbo|fn|p)\s*\(", re.I)
    ASS_OPTION_RE = re.compile(r"\\(?:a|k|fr|fsc|r)\[[^\]\r\n]+\]", re.I)
    ASS_DRAWING_MODE_RE = re.compile(r"\\p(?:\(\s*([+-]?\d+)\s*\)|([+-]?\d+))", re.I)
    # Some SRT exports put an ASS vector path on a separate cue line without
    # a drawing-mode tag in the same fragment. Require a move plus a curve or
    # line with complete coordinates so ordinary captions remain untouched.
    SRT_VECTOR_PATH_RE = re.compile(
        r"(?m)^[ \t]*m[ \t]+[+-]?\d+[ \t]+[+-]?\d+"
        r"(?:[ \t]+(?:m|n)[ \t]+[+-]?\d+[ \t]+[+-]?\d+)*"
        r"[ \t]+(?:b[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+){5}(?:[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+){5})*"
        r"|l[ \t]+[+-]?\d+[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+[ \t]+[+-]?\d+)*)"
        r"(?:[ \t]+(?:[mn][ \t]+[+-]?\d+[ \t]+[+-]?\d+|"
        r"b[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+){5}(?:[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+){5})*|"
        r"l[ \t]+[+-]?\d+[ \t]+[+-]?\d+(?:[ \t]+[+-]?\d+[ \t]+[+-]?\d+)*|"
        r"[sp][ \t]+[+-]?\d+|c))*[ \t]*(?=\r?$)")
    ASS_ESCAPED_MARKUP_RE = re.compile(r"\\<\s*(?:font|i|b|u|s|span)\b[^<>\r\n]*>(?:&)?", re.I)
    ASS_MISSING_SLASH_START_RE = re.compile(
        r"(?:an[1-9]|(?:b|i|u|s)-?\d+|(?:fs|fsp|bord|shad|blur|be|fr[xyz]?|p)[+-]?\d+|t[+-]\d+)"
        r"(?=$|[\\}])", re.I)
    ASS_ALTERNATE_BLOCK_RE = re.compile(
        r"(?:[¥￥/](?:an[1-9]|(?:pos|move|org|clip|iclip|fad|fade)\([^{}\r\n]*\)|"
        r"(?:fs|fn|bord|shad|fr[xyz]?|b|i|u|s|k|q|p)[+-]?\d*))+", re.I)
    ASS_UNICODE_FUNCTION_RE = re.compile(
        r"\\[ \t]*(?=[^\x00-\x7f])[^\W\d_][^\\{}()\s]*[ \t]*\([^{}\r\n]*?(?:\)|$)")
    ASS_FONT_VALUE_RE = re.compile(r"\\fn(?:[ \t]*[^\s\\{}]+(?:[ \t]+[^\s\\{}]+)*)?", re.I)
    ASS_FONT_UNICODE_RE = re.compile(r"\\fn[ \t]*[^\s\\{}]*[^\x00-\x7f][^\s\\{}]*", re.I)
    # Non-ASS containers have archived damaged ASS colors and legacy alignment
    # as well as standard commands. Keep this stricter than generic slash prose.
    EMBEDDED_ASS_COLOR_RE = re.compile(
        r"\\(?:[0-5]?[ca]|alpha)(?:[ \t]*(?:&(?:amp;)?[ \t]*H[ \t]*|H&[ \t]*|&[ \t]*|#)"
        r"[A-Za-z0-9]{0,16}|H{1,2}[A-Za-z0-9]{0,16}|[0-9A-F]{1,8})"
        r"(?:[ \t]*&(?:amp;)?)?(?![A-Za-z0-9])", re.I)
    EMBEDDED_ASS_ALIGNMENT_RE = re.compile(
        r"\\(?:an[1-9]\d*|a(?:1[01]|[0-9]))(?=$|[\\\s,;)}])", re.I)
    ASS_MISSING_COLOR_RE = re.compile(
        r"(?:(?<![A-Za-z])Hc|(?<![A-Za-z0-9])[1-4]c)(?:&H?[0-9A-F]{0,8}&?)", re.I)
    ASS_XML_ARGUMENT_RE = re.compile(
        r"\\(?:[A-Za-z][A-Za-z0-9]*|[0-9]+[A-Za-z]+)(?:\[[^\]\r\n]*\])?"
        r"(?:&(?:lt|gt);[^{}\r\n]*?&(?:lt|gt);)+", re.I)
    ASS_XML_PLACEHOLDER_RE = re.compile(
        r"\\&lt;[^{}\r\n]*?&gt;[A-Za-z0-9]*(?:&amp;[^{}\r\n]*?&amp;)?", re.I)
    ASS_ALTERNATE_PREFIX_RE = re.compile(
        r"(?:[¥￥]|/)(?=(?:an[1-9]|pos|move|org|clip|iclip|fad|fade|fs|fn|bord|shad|fr[xyz]?|"
        r"b|i|u|s|k|q|p)(?:[0-9(+\-]|$|/|\\))", re.I)
    ASS_MISSING_SLASH_RE = re.compile(
        r"(?:an[1-9]|(?:b|i|u|s)-?\d+|(?:fs|fsp|bord|shad|blur|be|fr[xyz]?|p)[+-]?\d+|t[+-]\d+)"
        r"(?=$|[\\}])", re.I)
    ASS_MALFORMED_ALIGNMENT_RE = re.compile(r"\\an[1-9]s(?=$|[\\}])", re.I)
    ASS_RESET_CAPITAL_RE = re.compile(r"\\R[A-Za-z0-9_-]+[ \t]*(?=$|[\\{}])")
    ASS_MALFORMED_ATOM_RE = re.compile(r"\\[ \t]*(?:[0-9]+(?:\.\d+)?|[À-ÿ]\d+)(?![A-Za-z0-9])")
    ASS_ESCAPED_BRACE_RE = re.compile(r"\\(?=[{}])")
    ASS_REPEATED_BACKSLASH_RE = re.compile(r"\\{2,}")
    ASS_STRAY_PUNCT_RE = re.compile(r"\\(?=[\"'./@*\-_,?!<])")
    SRT_MATH_MACRO_RE = re.compile(r"\\(?:sum|pi|mu|sigma|partial|times|sqrt|frac|int|lim|log|sin|cos|tan)(?![A-Za-z])")
    SRT_LITERAL_ESCAPE_RE = re.compile(r"\\(?:r(?=\\n)|[\"'])")
    SRT_SLASH_WORD_RE = re.compile(r"[A-Za-z]+")
    SRT_RESIDUAL_LEADING_WORDS = frozenset((
        "avolot", "kapag", "inai", "walking", "writes", "it", "accountant", "mailed", "di", "ju",
        "oleh", "yang", "ahli", "tujuan", "she", "personer", "oh", "back", "like", "league",
        "looking", "door", "faced", "building", "skorumpovan", "ta",
    ))
    SUB_RESIDUAL_LEADING_WORDS = frozenset((
        "a", "e", "u", "o", "i", "aat", "aa", "aj", "avolite", "avolska", "aweto", "awe", "eto",
        "evo", "ubre", "unarodno", "usebno", "usebni", "ica", "ani", "anite", "ate", "am", "al",
        "ubriwata", "kje",
    ))
    VTT_TIME_LINE_RE = re.compile(
        r"^[ \t]*(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}[ \t]*-->[ \t]*"
        r"(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}(?:[ \t]+[^\r\n]*)?[ \t]*(?=\r?$)", re.M)
    SRT_TIME_LINE_RE = re.compile(
        r"^[ \t]*\d{2,}:\d{2}:\d{2}[,.]\d{1,3}[ \t]*-->[ \t]*"
        r"\d{2,}:\d{2}:\d{2}[,.]\d{1,3}(?:[ \t]+[^\r\n]*)?[ \t]*(?=\r?$)", re.M)
    SBV_TIME_LINE_RE = re.compile(
        r"^[ \t]*\d{1,2}:\d{2}:\d{2}\.\d{3}[ \t]*,[ \t]*"
        r"\d{1,2}:\d{2}:\d{2}\.\d{3}[ \t]*(?=\r?$)", re.M)
    MICRODVD_PREFIX_RE = re.compile(r"^\{\d+\}\{\d+\}", re.M)
    MICRODVD_TAG_RE = re.compile(
        r"\{(?:[yY]:[ \t]*[bius](?:[bius, \t]*[bius])?[ \t]*|"
        r"[cC]:\$?[0-9a-f]{6}|[fF]:[^{}\r\n]+|[sS]:\d+(?:\.\d+)?|"
        r"[oO]:[+-]?\d+(?:\.\d+)?(?:[ \t]*,[ \t]*[+-]?\d+(?:\.\d+)?)?|"
        r"[pP]:(?:[01]|[+-]?\d+(?:\.\d+)?(?:[ \t]*,[ \t]*[+-]?\d+(?:\.\d+)?)?))\}", re.I)
    MICRODVD_H_RE = re.compile(r"\{H:[A-Za-z0-9_-]+\}", re.I)
    MICRODVD_ALIGNMENT_RE = re.compile(r"\{\\an[1-9]\}|\\an[1-9]", re.I)
    MICRODVD_DAMAGED_FRAME_RE = re.compile(r"\{[ \t]*(?:-\d+|\d+(?:[ \t]+\d+)?)[ \t]*\}")
    MICRODVD_DAMAGED_STYLE_RE = re.compile(r"\{(?:[yY]|[xX]:[bius])\}")
    MICRODVD_BREAK_RE = re.compile(r"\|")
    SUBVIEWER_CONTROL_RE = re.compile(
        r"\[(?:br|colf|delay|font|size|style)(?:[ \t]*(?:[:=&][^\]\r\n]*)?)?\]", re.I)
    VTT_SETTING_RE = re.compile(
        r"(?<!\S)(?:align|line|position|region|size|vertical):[^\s,]+(?:,[^\s]+)?", re.I)
    COORDINATE_RE = re.compile(r"(?:^|\s)(?:X1|X2|Y1|Y2):\d+(?=\s|$)", re.I)
    XML_ROOT_RE = re.compile(r"^\ufeff?[ \t\r\n]*<(?:\w+:)?(?:tt|timedtext|sami)\b", re.I)
    VTT_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*WEBVTT(?:[ \t\r\n]|$)", re.I)
    ASS_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*\[(?:script\s+info|events)\]", re.I)
    SCC_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*Scenarist_SCC\s+V1\.0\b", re.I)
    DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)

    REPAIRS = (
        # Repairs never consume a physical line separator (including CRLF).
        (re.compile(r"</[ \t]+(i|b|u|s|font|span)[ \t]*>", re.I),
         lambda m: "</" + m.group(1) + ">", "spaced-html-close"),
        (re.compile(r"(?<!\\)\{an([1-9])\}", re.I),
         lambda m: "{" + "\\" + "an" + m.group(1) + "}",
         "missing-ass-alignment-slash"),
        (re.compile(r"\{\\(an[1-9])(?=<[ \t]*(?:i|b|u|s|font)\b)", re.I),
         lambda m: "{" + "\\" + m.group(1) + "}",
         "close-ass-before-inline-tag"),
    )

    _XML_TAG_START = re.compile(r"</?[A-Za-z][A-Za-z0-9_.:-]*\b")
    MALFORMED_TAG_RE = re.compile(
        r"(?:</\s+(?:i|b|u|s|font|span)\s*-?>|"
        r"<\s+(?:i|b|u|s|font)(?:\s+[^<>]*)?>|"
        r"</\s*[/.][A-Za-z][^>]*>|</?\s*[.]+\s*>|</?i->|<\\(?:i|b|u|s|font|span)\s*>|<\d+[A-Za-z]+>)", re.I)
    ANGLE_PROSE_RE = re.compile(
        r"<(?P<opening><+)?(?P<content>(?:(?:[^\W\d_]|[\u0300-\u036f])+(?:[.'’_-](?:[^\W\d_]|[\u0300-\u036f])+)*[ \t]+[^<>\r\n]+|"
        r"[0-9][^<>\r\n]*|[-.]{1,3}[ \t]*[^<>\r\n]+))(?P<closing>>+)?", re.UNICODE)
    ANGLE_REFERENCE_RE = re.compile(
        r"<(?:[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|"
        r"(?:https?://|www\.)[^<>\s]+|[A-Za-z][A-Za-z0-9_-]*\.[A-Za-z0-9_-]+\.[A-Za-z]{2,})>?", re.I)
    ANGLE_HEART_RE = re.compile(r"<3(?!\w)")
    XML_EXTENSIONS = frozenset((".xml", ".ttml", ".dfxp", ".ytt"))
    XML_V6_NAMES = frozenset(("modifier", "modifiers", "text", "caption", "caretoffset", "imageindex",
                              "description", "tips", "category", "profile", "features", "feature",
                              "extensions", "extension", "set", "timedtext"))
    SRT_V6_NAMES = frozenset(("w", "string", "note", "audio", "present", "color"))
    VTT_V6_NAMES = frozenset(("m",))
    SAMI_AUDIT_NAMES = frozenset(("f", "bp", "orange", "closei", "openi", "closeb", "openb",
                                  "closeu", "openu", "closes", "opens", "red", "green", "blue",
                                  "yellow", "white", "black"))
    # These are observed subtitle-specific tags, not a blanket rule for angle
    # dialogue. In particular <rap> and ordinary names/phrases stay visible.
    SRT_AUDIT_ANGLES = frozenset((
        "music", "nutka", "big band jazz", "small font", "eu", "charizma", "ik",
        "e de repente a situação", "ghost fire", "je", "invalid_tag_unclosed", "scoffs",
        "radio dialogue", "arabolla2008", "dot", "dango debut", "lyrics", "situation",
        "sebastian shaw in middle of the picture", "subs by sivacherry",
    ))
    VTT_AUDIT_TITLES = frozenset(("we all fall down", "we aii faii down", "we all faii down",
                                   "we aii fall down", "she wants to move", "removed tag"))
    VTT_TITLE_CONFUSABLES = str.maketrans({"α": "a", "а": "a", "ι": "i", "і": "i",
                                          "ο": "o", "о": "o", "μ": "m", "м": "m",
                                          "ν": "v", "ѵ": "v"})
    EMBEDDED_ASS_EXTENSIONS = frozenset((".srt", ".vtt", ".xml", ".ttml", ".dfxp",
                                         ".smi", ".sami", ".sub"))
    _STYLE_BLOCK_RE = re.compile(
        r"<(head|style|metadata|styling|layout)\b[^>]*>.*?</\1\s*>", re.I | re.S)
    _VTT_BLOCK_HEADER_RE = re.compile(r"^(?:NOTE|STYLE|REGION)(?:\s|$)", re.I)
    _SRT_CUE_NUMBER_RE = re.compile(r"^[ \t]*\d+[ \t]*(?=\r?$)", re.M)
    _SCC_HEADER_RE = re.compile(r"(?im)^\s*Scenarist_SCC\s+V1\.0\s*$")
    _SCC_TIMESTAMP_RE = re.compile(r"(?<!\d)\d{2}:\d{2}:\d{2}[:;]\d{2}(?!\d)")
    _SCC_WORD_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{4}(?![0-9a-f])", re.I)
    _STL_GSI_RE = re.compile(r"(?<![A-Za-z0-9])\d{3}STL\d{2}\.\d{2}", re.I)
    _STL_TTI_HEX_RE = re.compile(r"(?i)\b0x[0-9a-f]{2}\b")

    def inspect_bytes(self, raw: bytes, filename: str) -> SubtitleProbe:
        """Check binary signatures and text plausibility before decoding."""
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise TypeError("raw subtitle input must be bytes")
        raw = bytes(raw)
        if not raw:
            raise SubtitleProtectionError("Empty subtitle input")
        for signature, label in self.CONTAINER_SIGNATURES:
            if raw.startswith(signature):
                raise SubtitleContainerDetected(
                    f"Container/binary detected ({label}); text route refused")

        extension = os.path.splitext(os.fspath(filename))[1].lower()
        if extension == ".stl" and len(raw) >= 1024 and re.match(rb"^\d{3}STL(?:25|30)\.01", raw[:11]):
            raise SubtitleContainerDetected(
                "EBU-STL fixed-block binary detected; use a byte-aware STL parser, not text protection")
        bom = next(((mark, codec) for mark, codec in self.TEXT_BOMS
                    if raw.startswith(mark)), None)
        if bom:
            mark, codec = bom
            try:
                text = raw[len(mark):].decode(codec, errors="strict")
            except UnicodeDecodeError as exc:
                raise SubtitleProtectionError("Invalid BOM-marked subtitle text") from exc
            if "\x00" in text:
                raise SubtitleContainerDetected("NUL in decoded subtitle text")
            controls = sum(ord(ch) < 32 and ch not in "\t\r\n\f" for ch in text)
            if text and controls / len(text) > 0.01:
                raise SubtitleContainerDetected("Excessive control characters")
            encoding = codec
        else:
            if raw.count(0) / len(raw) > 0.001:
                raise SubtitleContainerDetected("NUL-heavy binary input")
            controls = sum(byte < 32 and byte not in (9, 10, 12, 13) for byte in raw)
            if controls / len(raw) > 0.01:
                raise SubtitleContainerDetected("Excessive binary control bytes")
            try:
                text = raw.decode("utf-8", errors="strict")
                encoding = "utf-8"
            except UnicodeDecodeError:
                # Existing legacy single-byte subtitle routes may decode later;
                # this Latin-1 probe is only for ASCII structural signatures.
                text = raw.decode("latin-1")
                encoding = "legacy-single-byte-candidate"

        prefix = text[:8192]
        self._check_format_hint(prefix, extension)
        return SubtitleProbe(extension, encoding, len(raw), prefix)

    def inspect_path(self, path: str, *, read_limit: int = 64 * 1024) -> SubtitleProbe:
        try:
            with open(path, "rb") as stream:
                raw = stream.read(read_limit)
        except OSError as exc:
            raise SubtitleProtectionError("Subtitle input could not be read") from exc
        return self.inspect_bytes(raw, path)

    def _check_format_hint(self, text: str, extension: str) -> None:
        if extension == ".srt":
            if self.VTT_HEADER_RE.match(text):
                raise SubtitleFormatMismatch("WebVTT signature in .srt input")
            if self.XML_ROOT_RE.match(text):
                raise SubtitleFormatMismatch("XML/TTML root in .srt input")
            if self.ASS_HEADER_RE.match(text):
                raise SubtitleFormatMismatch("ASS/SSA header in .srt input")
            if self.SCC_HEADER_RE.match(text):
                raise SubtitleFormatMismatch("SCC header in .srt input")
        elif extension in (".vtt", ".sbv", ".lrc", ".elrc", ".sub"):
            if self.XML_ROOT_RE.match(text) or self.ASS_HEADER_RE.match(text) or self.SCC_HEADER_RE.match(text):
                raise SubtitleFormatMismatch(f"Foreign subtitle format signature in {extension} input")
        elif extension in (".ass", ".ssa"):
            if self.VTT_HEADER_RE.match(text) or self.XML_ROOT_RE.match(text) or self.SCC_HEADER_RE.match(text):
                raise SubtitleFormatMismatch("Foreign subtitle format signature in ASS/SSA input")

    def normalize_inline(self, text: str, *, dialect: str = "auto") -> tuple[str, tuple[SyntaxRepair, ...]]:
        """Run only exact, deterministic markup/ASS repairs on inline text."""
        if not isinstance(text, str):
            raise TypeError("subtitle text must be str")
        current = text
        repairs: list[SyntaxRepair] = []
        for pattern, replacement, rule in self.REPAIRS:
            if (rule in {"missing-ass-alignment-slash", "close-ass-before-inline-tag"}
                    and dialect not in {"auto", "srt", "ass", "ssa"}):
                continue
            matches = list(pattern.finditer(current))
            if not matches:
                continue
            output = []
            cursor = 0
            for match in matches:
                after = replacement(match)
                output.extend((current[cursor:match.start()], after))
                repairs.append(SyntaxRepair(rule, match.group(0), after, match.start()))
                cursor = match.end()
            output.append(current[cursor:])
            current = "".join(output)
        return current, tuple(repairs)

    def protect(self, text: str, ext: str) -> tuple[str, TokenMap]:
        """Mask all recognized non-dialogue syntax with sequential NX markers."""
        if not isinstance(text, str):
            raise TypeError("protect() expects decoded str; use inspect_bytes() first")
        extension = self._normalize_extension(ext)
        repaired, repairs = self.normalize_inline(text, dialect=extension.lstrip("."))
        # Tokenize the original spelling. Repairs are recorded for translated
        # output, not silently applied to an unchanged round trip.
        token_map = TokenMap(original_source=text, normalized_source=text,
                             extension=extension, repairs=repairs, repaired_source=repaired)
        if not text:
            return text, token_map

        spans = self._protected_spans(text, extension)
        if spans is None:
            spans = [(0, len(text))]  # malformed/ambiguous => opaque source
        spans = self._merge_spans(spans)
        spans = self._compress_repeated_static_effects(text, spans)

        # Literal NX markers in dialogue are ambiguous with provider markers:
        # fail closed as before. Markers wholly inside recognized syntax (e.g.
        # a damaged embedded color) can instead be carried by that syntax token.
        literal_matches = list(self.TOKEN_RE.finditer(text))
        literal_markers = {match.group() for match in literal_matches}
        if literal_markers:
            starts = [start for start, _ in spans]
            for match in literal_matches:
                index = bisect_right(starts, match.start()) - 1
                if index < 0 or spans[index][1] < match.end():
                    marker = "⟪NX_0001⟫"
                    token_map[marker] = text
                    return marker, token_map
            token_map.literal_markers = frozenset(literal_markers)
        reserved = literal_markers

        # Drawing state is computed once, then queried by binary search while
        # emitting tokens. Re-scanning every earlier override block per token
        # made karaoke-heavy documents quadratic in their number of events.
        drawing_ranges = (self._ass_drawing_ranges(text)
                          if extension in (".ass", ".ssa", ".srt")
                          and ("\\p" in text or "\\P" in text) else ())
        drawing_starts = [start for start, _ in drawing_ranges]
        effect_ranges = (self._ass_event_effect_ranges(text)
                         if extension in (".ass", ".ssa") else ())
        effect_starts = [start for start, _ in effect_ranges]

        output = []
        mechanics: dict[str, str] = {}
        mechanic_details: dict[str, tuple[str, ...]] = {}
        effect_groups: list[dict[str, object]] = []
        cursor = 0
        number = 0
        for start, end in spans:
            number += 1
            marker = f"⟪NX_{number:04d}⟫"
            while marker in reserved:
                number += 1
                marker = f"⟪NX_{number:04d}⟫"
            raw = text[start:end]
            token_map[marker] = raw
            mechanic = None
            if extension in (".ass", ".ssa"):
                effect_index = bisect_right(effect_starts, start) - 1
                if (effect_index >= 0 and start >= effect_ranges[effect_index][0]
                        and start + len(raw) <= effect_ranges[effect_index][1]):
                    mechanic = self._ass_effect_mechanic(raw)
            if mechanic is None:
                mechanic = self._mechanic_for_span(raw, extension, text, start)
            if (extension in (".srt", ".ass", ".ssa") and not raw.startswith("{")
                    and self._range_contains(drawing_ranges, drawing_starts, start)):
                mechanic = "ass-vector-drawing-payload"
            repeated = self._repeated_static_effect_count(raw)
            if repeated > 1:
                mechanic = "ass-static-effect-deduplicate-and-fanout"
                effect_groups.append({
                    "marker": marker,
                    "signature": re.sub(r"\s+", "", raw[:raw.find("}") + 1]),
                    "occurrences": repeated,
                    "restoration": "exact-source-sequence",
                })
            mechanics[marker] = mechanic
            details = self._mechanic_details(raw, extension, mechanic)
            if mechanic in {"ass-banner-scroll-effect", "ass-event-effect-field"}:
                details = tuple(dict.fromkeys((
                    *details,
                    "ass-event-effect-cell-is-player-or-typesetter-metadata",
                    "ass-effect-field-is-opaque-player-or-tool-metadata",
                    "effect-parameters-restored-byte-for-byte",
                )))
                if mechanic == "ass-banner-scroll-effect":
                    details = tuple(dict.fromkeys((*details, "banner-or-scroll-geometry-and-speed")))
            mechanic_details[marker] = details
            output.extend((text[cursor:start], marker))
            cursor = end
        output.append(text[cursor:])
        token_map.mechanics = mechanics
        token_map.mechanic_details = mechanic_details
        token_map.effect_groups = tuple(effect_groups)
        return "".join(output), token_map

    @staticmethod
    def _ass_effect_mechanic(raw: str) -> str:
        """Name the ASS Effect family without interpreting its numeric payload."""
        value = raw.strip()
        if re.match(r"^banner\s*;", value, re.I):
            return "ass-banner-scroll-effect"
        if re.match(r"^scroll\s+(?:up|down)\s*;", value, re.I):
            return "ass-banner-scroll-effect"
        return "ass-event-effect-field"

    def _mechanic_details(self, raw: str, extension: str, primary: str) -> tuple[str, ...]:
        details = [primary]
        if extension in (self.EMBEDDED_ASS_EXTENSIONS | {".ass", ".ssa"}) and "\\" in raw:
            ass_tags = re.findall(r"\\([1-4]?[A-Za-z]+)(?=[0-9&(+\-]|\b)", raw)
            for tag in ass_tags:
                key = tag.lower()
                if key in {"k", "kf", "ko", "kt"}:
                    details.append("karaoke-syllable-start-or-duration")
                elif key == "t":
                    details.append("animated-style-interpolation-time")
                elif key in {"pos", "move", "org", "clip", "iclip"}:
                    details.append("screen-coordinate-or-clipping-geometry")
                elif key in {"an", "a"}:
                    details.append("alignment-anchor-position")
                elif key == "q":
                    details.append("wrap-mode-and-forced-line-break-policy")
                elif key == "r":
                    details.append("style-reset-scope-boundary")
                elif key == "p":
                    details.append("vector-drawing-mode-state")
                elif key in {"i", "b", "u", "s"}:
                    details.append("inline-emphasis-state-boundary")
                elif key in {"c", "1c", "2c", "3c", "4c", "alpha", "blur", "be", "bord", "shad",
                             "fc", "xshad", "yshad", "xbord", "ybord", "xhad", "ysha"}:
                    details.append("rendered-color-outline-shadow-or-vendor-effect")
                elif key in {"fn", "fs", "fscx", "fscy", "fsp", "facy", "fcsx", "fcsy", "fcxy"}:
                    details.append("font-metrics-axis-or-line-width")
                elif key in {"fae", "fafd", "faqd", "fd", "fdae", "fx", "fz", "fat", "eb", "ei", "yq", "ja",
                             "gray", "umm", "pbo", "fe"}:
                    details.append("unknown-or-renderer-specific-override-preserved-verbatim")
        if extension in (".ttml", ".dfxp", ".xml", ".ytt"):
            if re.search(r"\b(?:begin|end|dur|t|d)\s*=", raw, re.I):
                details.append("clock-or-relative-time-attribute")
            if re.search(r"\b(?:origin|extent|displayAlign|textAlign|writingMode|direction|unicodeBidi|zIndex|wp|ws)\s*=", raw, re.I):
                details.append("region-position-alignment-or-direction")
            if re.search(r"\b(?:font(?:Family|Size|Style|Weight)?|color|backgroundColor|textOutline|ruby|line(?:Height)?|overflow|wrapOption|display|p)\s*=", raw, re.I):
                details.append("font-ruby-color-or-line-layout")
            if re.search(r"\bttm:(?:role|agent|actor)\s*=", raw, re.I):
                details.append("ttml-metadata-role-or-agent-reference")
            if re.search(r"\b(?:ttp:|xml:)(?:profile|feature|extension|id|base|lang)\b", raw, re.I):
                details.append("ttml-profile-or-xml-identifier")
            if re.match(r"</?s\b", raw, re.I) and re.search(r"\bt=", raw, re.I):
                details.append("word-or-span-activation-time")
        if extension in (".smi", ".sami") and re.search(r"\b(?:sync|start|class)\b", raw, re.I):
            details.append("SAMI-sync-boundary-language-track-or-class")
        if extension == ".vtt":
            if self.VTT_TIME_LINE_RE.fullmatch(raw):
                details.append("cue-time-and-placement-rail")
            if self.VTT_SETTING_RE.search(raw):
                details.append("cue-layout-alignment-or-writing-direction")
            if re.match(r"</?(?:v|c|lang|ruby|rt)\b", raw, re.I):
                details.append("speaker-class-language-or-ruby-span")
            if raw in (r"\N", r"\n", r"\h"):
                details.append("webvtt-embedded-ass-escape")
        if extension == ".xml" and (raw.startswith("{") or raw.startswith("\\")):
            details.append("xml-documentation-literal-ass-example")
        if raw in ("\\N", "\\n", "\\h"):
            details.append({r"\N": "forced-line-break", r"\n": "wrap-style-dependent-break",
                            r"\h": "nonbreaking-space-and-line-width"}[raw])
        return tuple(dict.fromkeys(details))

    def _repeated_static_effect_count(self, raw: str) -> int:
        if len(raw) < 6 or not raw.startswith("{") or raw.count("{") < 2:
            return 0
        blocks = list(re.finditer(r"\{[^{}\r\n]*\}", raw))
        if (len(blocks) < 2 or "\\t(" in raw.lower() or "\\k" in raw.lower()
                or self.ASS_DRAWING_MODE_RE.search(raw)):
            return 0
        pieces = [match.group() for match in blocks]
        if "".join(pieces) != raw or len(set(pieces)) != 1:
            return 0
        if not re.search(r"\\(?:1?[c]|[2-4]c|alpha|bord|shad|blur|be|pos|org|clip|iclip|fr[xyz]|fax|fay|fs|fscx|fscy|fsp|fn|an[1-9])", pieces[0], re.I):
            return 0
        return len(pieces)

    @staticmethod
    def _ass_tag_mechanic(raw: str) -> str:
        tags = re.sub(r"\\[ \t]+", lambda _: "\\", raw.lower())
        if re.search(r"\\(?:k|kf|ko|kt)(?:\d|(?=$|[\s,;)\]}]))", tags):
            return "ass-karaoke-syllable-timing"
        if re.search(r"\\(?:t|fad|fade)(?:\s*\(|(?=$|[\s,;)\]}]))|\\t[+-]\d+", tags):
            return "ass-time-varying-transform"
        if re.search(r"\\(?:pos|move|org|clip|iclip)(?:\s*\(|(?=$|[\s,;)\]}]))", tags):
            return "ass-position-or-clip-geometry"
        if re.search(r"\\p(?:[+-]?\d+|(?=[^a-z0-9]|$))", tags):
            return "ass-drawing-mode-toggle"
        if re.search(r"\\(?:i|b|u|s)(?:-?\d+)?(?:\b|})", tags):
            return "ass-inline-semantic-emphasis"
        if re.search(r"\\(?:an(?:[1-9]\d*s?(?=$|[^a-z0-9])|(?=$|[\s,;)\]}]))|a(?:1[01]|[0-9])(?=$|[^a-z0-9])|a(?:\[|(?=$|[\s,;)\]}])))", tags):
            return "ass-alignment-placement"
        if re.search(r"\\q(?:[0-3]|(?=$|[\s,;)\]}]))", tags):
            return "ass-wrap-mode-and-line-breaking"
        if re.search(r"\\r(?:[^{}\s]+)?", tags):
            return "ass-style-reset-boundary"
        if re.search(r"\\(?:fn|(?:fs|fsc|fscx|fscy|fsp|facy|fcsx|fcsy|fcxy)(?=[^a-z]|$))", tags):
            return "ass-font-metrics-and-line-width"
        if re.search(r"\\fe(?:[^a-z]|$)", tags):
            return "ass-font-encoding"
        if re.search(r"\\pbo(?:[^a-z]|$)", tags):
            return "ass-drawing-baseline-offset"
        if re.search(r"\\(?:H[0-9a-f]+&?|&H[0-9a-f]+&?)", raw, re.I):
            return "ass-color-alias-or-damaged-color"
        if re.search(r"\\fc(?:&H|\b)", tags):
            return "ass-font-color-extension"
        if re.search(r"\\(?:xshad|yshad|xbord|ybord|xhad|ysha|shad|bord|blur|be|fr[xyz]?|fax|fay|alpha|[0-9]{0,2}[ca])", tags):
            return "ass-visual-style-or-axis-effect"
        if (UniversalSubtitleProtectionEngine.ASS_VENDOR_COMMAND_RE.search(raw)
                or UniversalSubtitleProtectionEngine.ASS_VENDOR_V6_RE.search(raw)):
            return "ass-vendor-or-unknown-override-quarantine"
        return "ass-visual-style-or-unknown-override"

    def _mechanic_for_span(self, raw: str, extension: str,
                           source: Optional[str] = None, span_start: Optional[int] = None) -> str:
        # ASS event Effect cells are classified from a once-per-document range
        # index in protect(); do not rescan the line for each emitted span.
        if extension == ".scc":
            if self._SCC_HEADER_RE.fullmatch(raw):
                return "cea608-header-and-frame-mode"
            if self._SCC_TIMESTAMP_RE.fullmatch(raw):
                return "cea608-frame-timing"
            if re.fullmatch(r"[0-9a-f]{4}", raw, re.I):
                if raw.lower() in {"9420", "94ae", "942c", "942f", "9425", "9426", "94a7",
                                   "9429", "94ad", "97a1", "97a2", "9723", "8080"}:
                    return "cea608-buffer-position-or-mode-control"
                return "cea608-encoded-caption-byte-pair"
            return "cea608-codeword-keep-frame-order"
        if extension == ".stl":
            return "ebu-stl-gsi-or-tti-field"
        if self.ESCAPED_CONTROL_RE.fullmatch(raw):
            return "escaped-unicode-scalar-literal"
        if extension == ".srt" and (self.SRT_SDH_SIMPLE_TAG_RE.fullmatch(raw)
                                      or self.SRT_SDH_COMPOUND_TAG_RE.fullmatch(raw)
                                      or self.SRT_SDH_ACTION_RE.fullmatch(raw)):
            return "srt-sdh-editorial-cue-tag"
        if self._is_audit_angle(raw, extension):
            return {".srt": "srt-audit-markup-or-editorial-tag",
                    ".vtt": "webvtt-audit-angle-title",
                    ".sub": "microdvd-subgroup-credit-markup"}[extension]
        if extension in (".smi", ".sami") and self.SAMI_RTF_BYTE_RE.fullmatch(raw):
            return "sami-legacy-escaped-byte"
        if extension in (".smi", ".sami") and self.SAMI_RTF_FONT_RE.fullmatch(raw):
            return "sami-legacy-font-face-control"
        if extension in (".smi", ".sami") and self.SAMI_FONT_SIZE_RE.fullmatch(raw):
            return "sami-font-size-renderer-directive"
        if extension == ".vtt" and self.VTT_ESCAPED_QUOTE_RE.fullmatch(raw):
            return "webvtt-literal-backslash-quote"
        if extension == ".vtt" and raw == r"\{":
            return "webvtt-escaped-curly-delimiter"
        if raw and all(unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp") for char in raw):
            return "unicode-bidi-or-layout-control"
        if extension == ".sub" and (self.MICRODVD_DAMAGED_FRAME_RE.fullmatch(raw) or raw.isdigit()):
            return "microdvd-damaged-frame-control"
        if self.PLACEHOLDER_RE.fullmatch(raw) or self.PRINTF_PLACEHOLDER_RE.fullmatch(raw):
            return "translation-placeholder-variable"
        if (extension in (".sub", ".smi", ".sami", ".srt")
                and self.MICRODVD_TAG_RE.fullmatch(raw)):
            return "microdvd-font-color-or-line-style"
        if extension == ".sub" and self.MICRODVD_H_RE.fullmatch(raw):
            return "microdvd-default-line-frame-reference"
        if extension == ".sub" and self.MICRODVD_ALIGNMENT_RE.fullmatch(raw):
            return "ass-alignment-placement"
        if extension == ".sub" and self.MICRODVD_DAMAGED_STYLE_RE.fullmatch(raw):
            return "microdvd-malformed-style"
        if extension == ".sub" and self.MICRODVD_PREFIX_RE.fullmatch(raw):
            return "microdvd-fps-header" if raw == "{1}{1}" else "microdvd-frame-range"
        if self.ENTITY_RE.fullmatch(raw):
            return "html-entity-reference"
        if raw in (r"\N", r"\n", r"\h"):
            return {r"\N": "ass-forced-line-break", r"\n": "ass-wrap-dependent-line-break",
                    r"\h": "ass-nonbreaking-space"}[raw]
        if extension == ".srt" and self.SRT_VECTOR_PATH_RE.fullmatch(raw):
            return "ass-vector-drawing-payload"
        if raw in ("<", ">", "<<", ">>") and extension in (".srt", ".sub"):
            return "angle-delimited-prose-boundary"
        if extension in (".srt", ".sub") and self.ANGLE_REFERENCE_RE.fullmatch(raw):
            return "subtitle-contact-or-url-reference"
        if raw == "\\" and extension in (".srt", ".sub", ".vtt"):
            return "legacy-stray-backslash"
        if raw and set(raw) == {"\\"} and extension in (".srt", ".sub", ".vtt"):
            return "legacy-stray-backslash"
        if extension == ".srt" and self.SRT_MATH_MACRO_RE.fullmatch(raw):
            return "srt-math-macro-literal"
        if raw in ("{", "}"):
            if extension in (".vtt", ".sub"):
                return "subtitle-curly-delimiter"
            if extension == ".xml":
                return "xml-documentation-dangling-delimiter"
            if extension == ".srt" and source is not None and span_start is not None:
                if raw == "{":
                    end = source.find("}", span_start + 1)
                    body = source[span_start + 1:end] if end >= 0 else ""
                else:
                    start = source.rfind("{", 0, span_start)
                    body = source[start + 1:span_start] if start >= 0 else ""
                if body and "\\" not in body and "{" not in body and "}" not in body:
                    return "subtitle-curly-delimiter"
            return "ass-malformed-override-delimiter"
        if raw.startswith("{") and raw.endswith("}") and self.FANSUB_COMMENT_RE.fullmatch(raw[1:-1]):
            return "ass-fansub-comment-block"
        if (extension in self.EMBEDDED_ASS_EXTENSIONS and raw.startswith("{") and raw.endswith("}")
                and re.match(r"[ \t]*\\[A-Za-z]", raw[1:-1])):
            # Only complete recognized override blocks are emitted atomically by
            # the embedded lexer; mixed prose keeps separate control tokens.
            escape = raw[1:-1].strip()
            if self.ASS_ESCAPE_RE.fullmatch(escape):
                return {r"\N": "ass-forced-line-break", r"\n": "ass-wrap-dependent-line-break",
                        r"\h": "ass-nonbreaking-space"}[escape]
            return self._ass_tag_mechanic(raw)
        if self.ASS_XML_PLACEHOLDER_RE.fullmatch(raw) or self.ASS_ESCAPED_MARKUP_RE.fullmatch(raw):
            return "ass-vendor-or-unknown-override-quarantine"
        if (self.ASS_COMMAND_RE.fullmatch(raw) or self.ASS_VENDOR_COMMAND_RE.fullmatch(raw)
                or self.ASS_SPACED_COMMAND_RE.fullmatch(raw)
                or self.ASS_MALFORMED_COMMAND_RE.fullmatch(raw)
                or self.ASS_PARTIAL_KNOWN_RE.fullmatch(raw)
                or self.ASS_PARTIAL_COLOR_RE.fullmatch(raw)
                or self.ASS_COLOR_V6_RE.fullmatch(raw) or self.ASS_COLOR_ALIAS_RE.fullmatch(raw)
                or self.ASS_VENDOR_V6_RE.fullmatch(raw) or self.ASS_BARE_KNOWN_RE.fullmatch(raw)
                or self.ASS_MALFORMED_ALIGNMENT_RE.fullmatch(raw)
                or self.ASS_RESET_CAPITAL_RE.fullmatch(raw)
                or self.ASS_MALFORMED_ATOM_RE.fullmatch(raw)
                or self.ASS_OPTION_RE.fullmatch(raw)
                or self.ASS_ESCAPED_MARKUP_RE.fullmatch(raw)
                or self.ASS_UNICODE_FUNCTION_RE.fullmatch(raw)
                or self.ASS_XML_ARGUMENT_RE.fullmatch(raw) or self.ASS_XML_PLACEHOLDER_RE.fullmatch(raw)
                or self.UNKNOWN_ASS_COMMAND_RE.fullmatch(raw)):
            if self.ASS_SPACED_COMMAND_RE.fullmatch(raw):
                raw = re.sub(r"\\[ \t]+", lambda _: "\\", raw)
            return self._ass_tag_mechanic(raw)
        if raw.startswith("{") and raw.endswith("}"):
            if self.ASS_ALTERNATE_BLOCK_RE.fullmatch(raw[1:-1]):
                return self._ass_tag_mechanic(re.sub(r"[¥￥/](?=(?:an|pos|move|org|clip|iclip|fad|fade|fs|fn|bord|shad|fr|b|i|u|s|k|q|p))", lambda _: "\\", raw, flags=re.I))
            if self.ASS_MISSING_SLASH_RE.fullmatch(raw[1:-1]):
                return self._ass_tag_mechanic("\\" + raw[1:-1])
            if self.ASS_XML_PLACEHOLDER_RE.search(raw):
                return "ass-vendor-or-unknown-override-quarantine"
            return self._ass_tag_mechanic(raw)
        if self.LRC_TIME_RE.fullmatch(raw) or (extension in (".lrc", ".elrc")
                                               and self.ELRC_TIME_RE.fullmatch(raw)):
            return "lrc-lyric-time-anchor"
        if extension == ".vtt" and self.INLINE_TIME_RE.fullmatch(raw):
            return "webvtt-inline-timestamp"
        if extension == ".srt" and self.INLINE_TIME_RE.fullmatch(raw):
            return "srt-embedded-webvtt-inline-timestamp"
        if extension in (".lrc", ".elrc") and self.LRC_METADATA_RE.fullmatch(raw.strip()):
            return "lrc-metadata-tag"
        if self.SBV_TIME_LINE_RE.fullmatch(raw):
            return "sbv-cue-time-pair"
        if self.VTT_TIME_LINE_RE.fullmatch(raw) and self.VTT_SETTING_RE.search(raw):
            return "webvtt-time-and-cue-layout-rail"
        if self.SRT_TIME_LINE_RE.fullmatch(raw) or self.VTT_TIME_LINE_RE.fullmatch(raw):
            return "cue-time-and-position-rail"
        if extension == ".srt" and raw.strip().isdigit():
            return "srt-cue-index"
        if self.VTT_SETTING_RE.fullmatch(raw):
            return "webvtt-layout-setting"
        if self.MICRODVD_PREFIX_RE.fullmatch(raw):
            return "microdvd-fps-header" if raw == "{1}{1}" else "microdvd-frame-range"
        if self.MICRODVD_BREAK_RE.fullmatch(raw):
            return "microdvd-explicit-line-break"
        if self.SUBVIEWER_CONTROL_RE.fullmatch(raw):
            return "subviewer-delay-or-inline-style"
        if extension in (".smi", ".sami"):
            sami_name = re.fullmatch(r"</?([A-Za-z]+)\s*>", raw, re.I)
            if sami_name and sami_name.group(1).lower() in self.SAMI_AUDIT_NAMES:
                return "sami-legacy-inline-markup"
            if re.match(r"</?sync\b", raw, re.I):
                return "sami-sync-clock-and-clear-block"
            if re.match(r"</?p\b", raw, re.I) and re.search(r"\bclass=", raw, re.I):
                return "sami-language-class-and-caption-paragraph"
            if re.match(r"</?style\b", raw, re.I):
                return "sami-css-style-block"
            if re.match(r"</?font\b", raw, re.I):
                return "sami-inline-font-presentation"
            if re.match(r"</?(?:ruby|rt)\b", raw, re.I):
                return "sami-ruby-reading-annotation"
            if re.match(r"</?(?:i|b|u|s)\b", raw, re.I):
                return "sami-inline-emphasis-span"
        if extension == ".ytt":
            if re.match(r"</?s\b", raw, re.I):
                return "ytt-section-style-and-word-activation"
            if re.match(r"</?(?:pen|wp|ws)\b", raw, re.I):
                return "ytt-reusable-font-or-position-pool"
        if extension in (".ytt", ".xml", ".ttml", ".dfxp"):
            if re.match(r"</?set\b", raw, re.I):
                return "ttml-animation-set"
            if re.match(r"</?(?:p|s)\b", raw, re.I) and re.search(r"\b(?:t|d)=", raw):
                return "ytt-word-or-cue-timing"
            if re.search(r"\b(?:tts:)?(?:origin|extent|displayAlign|textAlign|writingMode|direction|unicodeBidi|zIndex)\s*=", raw, re.I):
                return "ttml-region-geometry-and-direction"
            if re.search(r"\b(?:begin|end|dur)\s*=", raw, re.I):
                return "ttml-cue-time-hierarchy"
            if re.search(r"\b(?:tts:)?(?:font(?:Family|Size|Style|Weight)?|color|backgroundColor|textOutline|ruby|line(?:Height)?|overflow|wrapOption|display)\s*=", raw, re.I):
                return "ttml-typography-ruby-or-line-layout"
            if re.match(r"</?(?:ttm:|(?:tt:)?(?:profile|features?|extensions?))", raw, re.I) or re.search(r"\bttm:(?:role|agent|actor)\s*=", raw, re.I):
                return "ttml-metadata-agent-role-or-profile"
            if re.match(r"</?(?:ttp:|(?:profile|features?|extensions?))", raw, re.I):
                return "ttml-profile-feature-or-extension"
            if re.match(r"</?tt:", raw, re.I):
                return "ttml-document-structure"
            if re.match(r"</?(?:modifiers?|category)\b", raw, re.I):
                return "xml-subtitle-modifier-field"
            if re.match(r"</?(?:text|caption)\b", raw, re.I):
                return "xml-subtitle-text-field"
            if re.match(r"</?(?:description|tips)\b", raw, re.I):
                return "xml-subtitle-metadata-field"
            if re.match(r"</?(?:caretoffset|imageindex)\b", raw, re.I):
                return "xml-subtitle-caret-or-image-field"
            if re.match(r"</?[A-Za-z][A-Za-z0-9_.-]*:[A-Za-z]", raw):
                return "xml-foreign-namespace-element"
        if extension == ".vtt" and raw.startswith(("NOTE", "STYLE", "REGION", "WEBVTT")):
            return "webvtt-header-or-style-block"
        if extension == ".vtt" and re.fullmatch(r"</?m\s*>", raw, re.I):
            return "webvtt-extension-markup"
        if extension == ".vtt" and re.match(r"</?c(?:\.|\b)", raw, re.I):
            return "webvtt-cue-class-span"
        if extension == ".srt" and re.match(r"<c\.fgc-[0-9]+\.bgc-[0-9]+", raw, re.I):
            return "srt-embedded-webvtt-color-class"
        if extension == ".srt" and re.fullmatch(r"</?(?:w|string|note|audio|present|color|next)\s*>", raw, re.I):
            return "srt-extension-markup"
        if raw.startswith("<!--"):
            return "xml-comment-metadata"
        if raw.startswith("<?"):
            return "xml-processing-instruction"
        if raw.startswith("<!"):
            return "xml-declaration-or-cdata"
        if extension in (".srt", ".ass", ".ssa") and re.search(r"\\p[1-9]\d*", raw) and re.search(r"(?:^|\s)[mlbspc]\s+-?\d", raw, re.I):
            return "ass-vector-drawing-payload-and-mode-toggle"
        if raw.startswith("{") and raw.endswith("}"):
            if re.search(r"\\(?:k|K|kf|ko|kt)\d", raw):
                return "ass-karaoke-syllable-timing"
            if re.search(r"\\p\d", raw):
                return "ass-drawing-mode-toggle"
            if re.search(r"\\(?:i|b|u|s)(?:-?\d+)?\b", raw, re.I):
                return "ass-inline-semantic-emphasis"
            if re.search(r"\\(?:an[1-9]|a[1-9])\b", raw, re.I):
                return "ass-alignment-placement"
            if re.search(r"\\q[0-3]\b", raw, re.I):
                return "ass-wrap-mode-and-line-breaking"
            if re.search(r"\r(?:[^{}\\s]+)?", raw, re.I):
                return "ass-style-reset-boundary"
            if re.search(r"\\(?:pos|move|org|clip|iclip)\b", raw, re.I):
                return "ass-position-or-clip-geometry"
            if re.search(r"\\t\s*\(", raw, re.I):
                return "ass-time-varying-transform"
            if re.search(r"\\(?:1?[c]|[2-4]c|alpha|blur|be|bord|shad|fs|fscx|fscy|fn)\b", raw, re.I):
                return "ass-typography-or-visual-style"
            if raw.startswith("{="):
                return "ass-extradata-reference"
        if re.fullmatch(r"<br\s*/?>", raw, re.I):
            return "explicit-inline-line-break"
        if re.match(r"</?(?:i|b|u|s|font|em|strong|span|v|c|ruby|rt)\b", raw, re.I):
            return "inline-emphasis-or-semantic-span-boundary"
        if self.MALFORMED_TAG_RE.fullmatch(raw):
            return "malformed-markup-isolated-repair"
        if self._STL_GSI_RE.fullmatch(raw) or self._STL_TTI_HEX_RE.fullmatch(raw):
            return "ebu-stl-header-or-control-byte"
        return "format-specific-structural-syntax"

    def restore(self, translated_text: str, token_map: Mapping[str, str]) -> str:
        """Restore exact syntax; apply recorded repairs only to edited dialogue."""
        if not isinstance(translated_text, str):
            raise TypeError("restore() expects translated str")
        if not isinstance(token_map, Mapping):
            raise TypeError("token_map must be a mapping")
        markers = list(token_map.keys())
        if any(not isinstance(marker, str) or not self.TOKEN_RE.fullmatch(marker)
               for marker in markers):
            return self._source_fallback(token_map, translated_text)
        expected = sorted(markers, key=lambda marker: int(marker[5:-1]))
        found = self.TOKEN_RE.findall(translated_text)
        if found != expected:
            return self._source_fallback(token_map, translated_text)
        for marker in markers:
            if not isinstance(token_map[marker], str):
                return self._source_fallback(token_map, translated_text)
        replacements = {marker: token_map[marker] for marker in markers}
        restored = self.TOKEN_RE.sub(lambda match: replacements[match.group(0)], translated_text)
        literal_markers = getattr(token_map, "literal_markers", frozenset())
        if any(match.group() not in literal_markers for match in self.TOKEN_RE.finditer(restored)):
            return self._source_fallback(token_map, translated_text)
        if restored == getattr(token_map, "original_source", None):
            return restored
        repairs = getattr(token_map, "repairs", ())
        if repairs:
            # Do not repair newly introduced provider syntax: only exact source
            # spellings recorded at protect time are eligible, once per hit.
            remaining: dict[tuple[str, str], int] = {}
            for repair in repairs:
                key = (repair.rule, repair.before)
                remaining[key] = remaining.get(key, 0) + 1
            for pattern, replacement, rule in self.REPAIRS:
                if not any(key[0] == rule for key in remaining):
                    continue
                def replace(match):
                    key = (rule, match.group())
                    if remaining.get(key, 0):
                        remaining[key] -= 1
                        return replacement(match)
                    return match.group()
                restored = pattern.sub(replace, restored)
        return restored

    def _source_fallback(self, token_map: Mapping[str, str], translated: str) -> str:
        source = getattr(token_map, "original_source", None)
        if isinstance(source, str):
            return source
        raise SubtitleProtectionError("Placeholder integrity check failed")

    def _protected_spans(self, text: str, extension: str) -> Optional[list[tuple[int, int]]]:
        """Return opaque spans, or None when syntax is malformed/ambiguous."""
        if extension in (".mks", ".mkv", ".zip"):
            return [(0, len(text))]
        if self.DTD_RE.search(text) and extension in (".xml", ".ttml", ".dfxp", ".ytt", ".smi", ".sami"):
            return None

        # A strong foreign document signature is kept wholly opaque, never
        # interpreted as dialogue in the requested extension.
        try:
            self._check_format_hint(text, extension)
        except SubtitleFormatMismatch:
            return [(0, len(text))]

        spans: list[tuple[int, int]] = []
        add = lambda match: spans.append((match.start(), match.end()))
        add_re = lambda pattern: [add(match) for match in pattern.finditer(text)]

        if extension == ".ass" or extension == ".ssa":
            self._ass_document_spans(text, spans)

        if extension == ".srt":
            for pattern in (self.SRT_TIME_LINE_RE, self._SRT_CUE_NUMBER_RE):
                for match in pattern.finditer(text):
                    # Numeric-only text can be dialogue; only mask numeric rows
                    # when they are a complete physical cue line.
                    if pattern is not self._SRT_CUE_NUMBER_RE or self._is_cue_number(text, match):
                        add(match)
            self._mask_cue_coordinate_suffixes(text, spans)
            add_re(self.COORDINATE_RE)
            add_re(self.SRT_VECTOR_PATH_RE)
        elif extension == ".vtt":
            self._webvtt_spans(text, spans)
        elif extension == ".sbv":
            for match in self.SBV_TIME_LINE_RE.finditer(text):
                add(match)
        elif extension in (".lrc", ".elrc"):
            self._lrc_spans(text, spans)
        elif extension == ".sub":
            self._sub_spans(text, spans)
        elif extension == ".scc":
            self._scc_spans(text, spans)
        elif extension == ".stl":
            self._stl_spans(text, spans)

        if extension in (".xml", ".ttml", ".dfxp", ".ytt", ".smi", ".sami"):
            for match in self._STYLE_BLOCK_RE.finditer(text):
                add(match)
            for pattern in (r"<!--.*?-->", r"<!\[CDATA\[.*?\]\]>", r"<\?.*?\?>"):
                for match in re.finditer(pattern, text, re.I | re.S):
                    add(match)

        # Format-independent inline syntax: tags/entities/styles, ASS control
        # blocks, line-break escapes, and all Unicode control/format characters.
        if not self._balanced_markup(text, extension):
            return None
        # XML comments, CDATA and processing instructions are never dialogue.
        for pattern in (r"<!--.*?-->", r"<!\[CDATA\[.*?\]\]>", r"<\?.*?\?>"):
            spans.extend(match.span() for match in re.finditer(pattern, text, re.S))
        for match in self._iter_markup(text, extension):
            spans.append(match)
        if extension == ".srt":
            for pattern in (self.SRT_SDH_SIMPLE_TAG_RE, self.SRT_SDH_COMPOUND_TAG_RE,
                            self.SRT_SDH_ACTION_RE):
                spans.extend(match.span() for match in pattern.finditer(text))
        if extension in (".srt", ".sub"):
            self._mask_angle_prose_boundaries(text, spans, extension)
        add_re(self.ENTITY_RE)
        add_re(self.PLACEHOLDER_RE)
        add_re(self.PRINTF_PLACEHOLDER_RE)
        add_re(self.ESCAPED_CONTROL_RE)
        if extension in (".smi", ".sami"):
            add_re(self.SAMI_RTF_BYTE_RE)
            add_re(self.SAMI_RTF_FONT_RE)
            add_re(self.SAMI_FONT_SIZE_RE)
        if extension == ".vtt":
            add_re(self.VTT_ESCAPED_QUOTE_RE)
            add_re(self.VTT_SETTING_RE)
        if extension in self.EMBEDDED_ASS_EXTENSIONS and extension not in (".vtt", ".sub"):
            self._mask_embedded_ass_controls(text, spans, extension)
        if extension in (".srt", ".ass", ".ssa"):
            self._mask_curly_controls(text, spans, extension)
        elif extension == ".xml":
            self._mask_xml_documentation(text, spans)
        if extension in (".srt", ".ass", ".ssa"):
            self._mask_ass_drawing_runs(text, spans)
        if extension in (".srt", ".vtt", ".lrc", ".elrc"):
            add_re(self.INLINE_TIME_RE)
        if extension in (".lrc", ".elrc"):
            add_re(self.LRC_TIME_RE)
            add_re(self.ELRC_TIME_RE)
        add_re(self.ASS_ESCAPE_RE)
        if extension in (".srt", ".ass", ".ssa"):
            self._mask_ass_residuals(text, spans, extension)
        if extension in (".sub", ".smi", ".sami", ".srt"):
            add_re(self.MICRODVD_TAG_RE)
        if extension in (".sub", ".smi", ".sami", ".srt", ".vtt"):
            add_re(self.SUBVIEWER_CONTROL_RE)
        if extension in (".srt", ".sub", ".vtt"):
            self._mask_stray_delimiters(text, spans, extension)
        add_re(self.MALFORMED_TAG_RE)

        # All physical line separators and invisible Unicode controls remain at
        # their original source positions through the translate/restore pass.
        for index, char in enumerate(text):
            if char in "\r\n":
                spans.append((index, index + 1))
            elif ord(char) >= 128 and unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp"):
                spans.append((index, index + 1))
            elif (ord(char) < 32 and char != "\t") or char == "\x7f":
                spans.append((index, index + 1))

        return spans

    def _iter_markup(self, text: str, extension: str = ""):
        """Yield definite markup spans, avoiding angle-bracketed dialogue."""
        known_tags = {
            "a", "b", "big", "body", "br", "c", "caption", "col", "div", "em", "font",
            "head", "i", "img", "initial", "lang", "layout", "meta", "metadata",
            "p", "region", "rt", "ruby", "s", "sami", "small", "span", "strong", "style", "styling",
            "sub", "sup", "sync", "td", "title", "tr", "tt", "ttm:title", "ttp:profile", "u", "v",
        }
        if extension in self.XML_EXTENSIONS:
            known_tags.update(self.XML_V6_NAMES)
        if extension == ".srt":
            known_tags.update(self.SRT_V6_NAMES | {"next"})
        if extension == ".vtt":
            known_tags.update(self.VTT_V6_NAMES)
        if extension in (".smi", ".sami"):
            known_tags.update(self.SAMI_AUDIT_NAMES)
        # These single-letter HTML names are also ordinary words in captions
        # ("<A Whilshire Boulevard.>", "<i எண் ...>"). Require a bare tag,
        # real attributes, or a WebVTT annotation before treating them as tags.
        ambiguous = ({"a", "b", "c", "i", "p", "s", "u", "v", "w"}
                     if extension else set())
        if extension == ".srt":
            ambiguous.update({"audio", "big", "color", "next", "note", "present", "small", "string"})
        if extension in (".smi", ".sami"):
            ambiguous.update(self.SAMI_AUDIT_NAMES)
        closing_names = set()
        for match in re.finditer(r"</\s*([A-Za-z][A-Za-z0-9_.:-]*)\s*>", text):
            name = match.group(1).lower()
            closing_names.add(name)
            base_name = name.split(".", 1)[0]
            if base_name in known_tags:
                closing_names.add(base_name)
        index = 0
        while index < len(text):
            start = text.find("<", index)
            if start < 0:
                return
            if text.startswith("<!--", start):
                end = text.find("-->", start + 4)
                if end < 0:
                    yield start, len(text)
                    return
                yield start, end + 3
                index = end + 3
                continue
            if text.startswith("<![CDATA[", start):
                end = text.find("]]>", start + 9)
                if end < 0:
                    yield start, len(text)
                    return
                yield start, end + 3
                index = end + 3
                continue
            if text.startswith("<?", start):
                end = text.find("?>", start + 2)
                if end < 0:
                    yield start, len(text)
                    return
                yield start, end + 2
                index = end + 2
                continue
            spaced_match = self.SPACED_OPEN_MARKUP_RE.match(text, start)
            if spaced_match and spaced_match.group(1).lower() in known_tags:
                tag_end = spaced_match.end()
                line_end = self.PHYSICAL_LINE_RE.search(text, tag_end)
                limit = line_end.start() if line_end else len(text)
                quote = ""
                closing_angle = -1
                for pos in range(tag_end, limit):
                    char = text[pos]
                    if quote:
                        if char == quote:
                            quote = ""
                    elif char in ("'", '"'):
                        quote = char
                    elif char == ">":
                        closing_angle = pos
                        break
                if closing_angle >= 0:
                    name = spaced_match.group(1).lower()
                    tail = text[tag_end:closing_angle]
                    if (name in ambiguous and tail.startswith((" ", "\t"))
                            and not re.match(r"\s+[A-Za-z_:][\w:.-]*\s*=", tail)):
                        yield start, tag_end
                        index = tag_end
                    else:
                        yield start, closing_angle + 1
                        index = closing_angle + 1
                else:
                    # For truncated ``< I...`` fragments, shield only the
                    # malformed tag introducer/name; the remaining caption is
                    # still ordinary translatable dialogue.
                    yield start, tag_end
                    index = tag_end
                continue

            name_match = self.MARKUP_START_RE.match(text, start)
            if not name_match:
                index = start + 1
                continue
            tag_name = name_match.group(1).lower()
            base_name = tag_name.split(".", 1)[0]
            if base_name in known_tags:
                tag_name = base_name
            quote = ""
            end = -1
            nested = -1
            for pos in range(start + 1, len(text)):
                char = text[pos]
                if quote:
                    if char == quote:
                        quote = ""
                elif char in ("'", '"'):
                    quote = char
                elif char == ">":
                    end = pos
                    break
                elif char == "<":
                    nested = pos
                    break
            is_closing = text.startswith("</", start)
            raw_name = name_match.group(1).lower()
            namespace = ":" in raw_name and extension in self.XML_EXTENSIONS
            xml_bare = (extension in self.XML_EXTENSIONS and
                        re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]*", raw_name) is not None)
            if end < 0:
                # Catalog samples can end mid-attribute. Inspect only a bounded
                # prefix; slicing/scanning the entire remainder per '<' is
                # quadratic on damaged, tag-dense text.
                probe_end = min(len(text), start + 256)
                fragment_end = nested if nested >= 0 else probe_end
                tail = text[name_match.end():fragment_end]
                plausible_attribute = bool(re.match(r"\s+[A-Za-z_:][\w:.-]*\s*=", tail))
                tag_like = (is_closing or tag_name in known_tags
                            or namespace or plausible_attribute)
                if nested >= 0:
                    # A broken opening fragment can run directly into another
                    # tag (for example ``<fexorcisme</i>``). Quarantine a
                    # compact fragment, but retain the words in `<i Tamil text`.
                    fragment = text[start:nested]
                    if (tag_name in ambiguous and not is_closing and tail.startswith((" ", "\t"))
                            and not plausible_attribute):
                        yield start, start + 1 if tag_name == "a" else name_match.end()
                    elif tag_like or not any(char.isspace() for char in fragment):
                        yield start, nested
                    index = nested
                    continue
                if tag_like:
                    if (tag_name in ambiguous and not is_closing and tail.startswith((" ", "\t"))
                            and not plausible_attribute):
                        yield start, name_match.end()
                        index = name_match.end()
                        continue
                    yield start, len(text)
                    return
                index = start + 1
                continue
            raw = text[start:end + 1]
            inner = raw[1:-1].strip()
            self_closing = inner.endswith("/")
            has_attribute = bool(re.search(r"(?:^|\s)[A-Za-z_:][\w:.-]*\s*=", inner))
            paired = tag_name in closing_names
            tail = text[name_match.end():end]
            bare = not tail.strip() or tail.strip() == "/"
            webvtt_annotation = (extension == ".vtt" and tag_name == "v"
                                 and bool(tail.strip()) and not has_attribute)
            # The dotted name is a WebVTT class selector, not a prose phrase.
            dotted = "." in raw_name and base_name in known_tags and not any(ch.isspace() for ch in raw_name)
            legacy_color = (extension == ".srt" and tag_name == "c"
                            and bool(re.match(r":(?:#?[0-9A-Fa-f]{3,8}|[A-Za-z]+)$", tail)))
            legacy_attribute = (extension == ".srt" and tag_name in {"b", "i", "u", "s"}
                                and tail.strip().lower() in {"color", "colour", "style", "face", "size"})
            tag_like = (is_closing or self_closing or has_attribute or namespace or dotted or legacy_color
                        or legacy_attribute
                        or (tag_name in known_tags and (bare or tag_name not in ambiguous))
                        or (paired and (bare or has_attribute)) or (xml_bare and bare)
                        or webvtt_annotation or self._is_audit_angle(raw, extension))
            if (raw_name == "rap" and bare and extension in self.EMBEDDED_ASS_EXTENSIONS
                    and (extension not in self.XML_EXTENSIONS or not paired)):
                # <rap> is an emotion/editorial caption in text subtitle formats.
                # A paired custom XML element remains real markup.
                index = end + 1
                continue
            if (tag_name in ambiguous and not is_closing and not tag_like
                    and tail.startswith((" ", "\t")) and not bare):
                # Isolate the broken tag name while keeping caption words.
                # The single-letter article in <A Whilshire Boulevard.> is
                # dialogue, unlike a damaged <i ...> style introducer.
                stop = start + 1 if tag_name == "a" else name_match.end()
                yield start, stop
                index = stop
            elif tag_like:
                yield start, end + 1
                index = end + 1
            else:
                index = start + 1

    def _is_audit_angle(self, raw: str, extension: str) -> bool:
        if (extension not in (".srt", ".sub", ".vtt") or not raw.startswith("<")
                or not raw.endswith(">") or raw.startswith("</")):
            return False
        content = " ".join(raw[1:-1].split()).casefold()
        if extension == ".srt":
            return content in self.SRT_AUDIT_ANGLES
        if extension == ".sub":
            return content == "kinomania subgroup"
        if extension == ".vtt":
            title = unicodedata.normalize("NFKC", content).translate(self.VTT_TITLE_CONFUSABLES)
            return title.rstrip(".") in self.VTT_AUDIT_TITLES
        return False

    def _balanced_markup(self, text: str, extension: str = "") -> bool:
        stack: list[tuple[str, int, int]] = []
        void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                     "link", "meta", "param", "source", "track", "wbr"}
        for start, end in self._iter_markup(text, extension):
            raw = text[start:end]
            if raw.startswith(("<!--", "<?", "<!")) or not raw.endswith(">"):
                continue
            inner = raw[1:-1].strip()
            match = re.match(r"(/?)([A-Za-z][A-Za-z0-9_.:-]*)", inner)
            if not match:
                return False
            closing = bool(match.group(1))
            name = match.group(2).lower()
            base_name = name.split(".", 1)[0]
            if base_name in {"a", "b", "br", "c", "font", "i", "lang", "ruby", "rt", "s", "u", "v"}:
                name = base_name
            rest = inner[match.end():].rstrip()
            self_closing = rest.endswith("/")
            if closing:
                if stack and stack[-1][0] == name:
                    stack.pop()
                # Mismatched, crossed, or orphan closing tags are common in
                # damaged subtitle exports. _iter_markup protects each tag
                # independently; they must not invalidate the rest of a cue.
            elif not self_closing and name not in void_tags:
                stack.append((name, start, end))
        # Unclosed tags are individually protected by _iter_markup, while any
        # following dialogue stays visible. Only conflicting nested closures
        # above are ambiguous enough to fail closed.
        return True

    def _mask_angle_prose_boundaries(self, text: str, spans: list[tuple[int, int]], extension: str) -> None:
        """Quarantine suspicious angle syntax but never the enclosed words."""
        coverage = self._coverage_index(spans)
        for match in self.ANGLE_PROSE_RE.finditer(text):
            start, end = match.span()
            content = match.group("content")
            if self.ANGLE_HEART_RE.match(text, start):
                # <3 is an emotion; 5 < 3 is an ordinary comparison. Keep
                # both literal, but still recognize damaged <3i> as markup.
                continue
            if self._indexed_overlap(coverage, start, end):
                # A broken known tag can have its introducer masked already;
                # still isolate a following closing angle if it is separate.
                if match.group("closing"):
                    close_start, close_end = match.span("closing")
                    if not self._indexed_overlap(coverage, close_start, close_end):
                        spans.append((close_start, close_end))
                continue
            if self.SRT_SDH_SIMPLE_TAG_RE.fullmatch(match.group()) or self.SRT_SDH_ACTION_RE.fullmatch(match.group()):
                continue
            if self.ANGLE_REFERENCE_RE.fullmatch(match.group()):
                spans.append((start, end))
                continue
            if re.fullmatch(r"[0-9]+[A-Za-z]", content):
                spans.append((start, end))
                continue
            if match.group("opening") or (match.group("closing") and len(match.group("closing")) > 1):
                if match.group("opening"):
                    spans.append((start, start + 1 + len(match.group("opening"))))
                else:
                    spans.append((start, start + 1))
                if match.group("closing"):
                    spans.append(match.span("closing"))
                continue
            first_word = re.match(r"(?:[^\W\d_]|[\u0300-\u036f])+(?:[.'’_-](?:[^\W\d_]|[\u0300-\u036f])+)*", content)
            if (extension == ".srt" and first_word and first_word.group()[0].islower()
                    and any(ord(char) > 127 for char in first_word.group())
                    and content.rstrip().endswith((".", "?", "!"))):
                # Keep ordinary accented dialogue such as <cómo ...> intact.
                continue
            if re.match(r"(?:[0-9]|[-.]{1,3}[ \t]*|(?:[^\W\d_]|[\u0300-\u036f])+)", content):
                # Phrases such as <Great Sky> and <Carpe diem!> are
                # translatable; only delimiters are technical-looking.
                if match.group("closing"):
                    spans.append((start, start + 1))
                    spans.append(match.span("closing"))
                elif re.match(r"(?:[0-9]|[-.]{1,3}[ \t]*)", content):
                    spans.append((start, start + 1))
        for match in self.ANGLE_REFERENCE_RE.finditer(text):
            if not self._indexed_overlap(coverage, match.start(), match.end()):
                spans.append(match.span())

    def _coverage_index(self, spans: list[tuple[int, int]]) -> tuple[list[int], list[int]]:
        merged = self._merge_spans(spans)
        return [start for start, _ in merged], [end for _, end in merged]

    @staticmethod
    def _indexed_overlap(coverage: tuple[list[int], list[int]], start: int, end: int) -> bool:
        starts, ends = coverage
        index = bisect_right(starts, start) - 1
        return ((index >= 0 and ends[index] > start)
                or (index + 1 < len(starts) and starts[index + 1] < end))

    @staticmethod
    def _indexed_covers(coverage: tuple[list[int], list[int]], start: int, end: int) -> bool:
        starts, ends = coverage
        index = bisect_right(starts, start) - 1
        return index >= 0 and ends[index] >= end

    @staticmethod
    def _overlaps(spans: list[tuple[int, int]], start: int, end: int) -> bool:
        return any(left < end and start < right for left, right in spans)

    def _mask_ass_residuals(self, text: str, spans: list[tuple[int, int]], extension: str) -> None:
        """Mask ASS commands outside braces without consuming adjacent dialogue."""
        for pattern in (self.ASS_COMMAND_RE, self.ASS_VENDOR_COMMAND_RE, self.ASS_SPACED_COMMAND_RE,
                        self.ASS_MALFORMED_COMMAND_RE, self.ASS_PARTIAL_COLOR_RE,
                        self.ASS_COLOR_V6_RE, self.ASS_COLOR_ALIAS_RE,
                        self.ASS_VENDOR_V6_RE, self.ASS_MALFORMED_ALIGNMENT_RE,
                        self.ASS_MALFORMED_ATOM_RE, self.ASS_OPTION_RE,
                        self.ASS_UNICODE_FUNCTION_RE, self.ASS_ESCAPED_MARKUP_RE,
                        self.UNKNOWN_ASS_COMMAND_RE):
            spans.extend(match.span() for match in pattern.finditer(text))
        if extension in (".ass", ".ssa"):
            spans.extend(match.span() for match in self.ASS_RESET_CAPITAL_RE.finditer(text))
        for match in self.ASS_BARE_KNOWN_RE.finditer(text):
            name = match.group()[1:].lower()
            if extension in (".ass", ".ssa") and name in {"b", "r", "pos", "fr"}:
                continue
            if name in {"i", "b", "u", "s", "k", "p", "q", "a", "c", "r", "t"}:
                next_char = text[match.end():match.end() + 1]
                previous = text[match.start() - 1:match.start()]
                if name == "b" and not next_char:
                    continue
                if (next_char.isspace() and not (match.start() > 0 and previous in "{\\")):
                    continue
                if previous.isalnum() and next_char not in {"}", ">", "\\"}:
                    continue
                if name == "r" and text[match.end():match.end() + 2] == r"\n":
                    continue
            spans.append(match.span())
        spans.extend(self._ass_function_spans(text))
        for match in self.ASS_FONT_UNICODE_RE.finditer(text):
            spans.append(match.span())
        for match in self.ASS_FONT_VALUE_RE.finditer(text):
            value = match.group()[3:]
            if (value and "\\" in text[match.end():match.end() + 1]
                    and not any(char.isspace() for char in value)):
                spans.append(match.span())

    def _ass_function_spans(self, text: str) -> list[tuple[int, int]]:
        """Find nested ASS functions and stop damaged ones before prose."""
        result = []
        for match in self.ASS_FUNCTION_START_RE.finditer(text):
            start = match.start()
            opening = match.end() - 1
            depth = 1
            end = opening + 1
            while end < len(text) and text[end] not in "{}\r\n":
                if text[end] == "(":
                    depth += 1
                elif text[end] == ")":
                    depth -= 1
                    if depth == 0:
                        end += 1
                        break
                end += 1
            if depth == 0:
                if (end < len(text) and text[end] == ")"
                        and (start == 0 or text[start - 1] != "(")):
                    end += 1
                result.append((start, end))
                continue
            tail = text[opening + 1:end]
            # A broken numeric function may end at a brace or physical line.
            # Do not consume an ordinary word after it (e.g. caption text).
            if not tail.strip() or re.fullmatch(r"[\s0-9.,+\-·]+", tail):
                result.append((start, end))
            elif re.search(r"\\(?:pos|move|org|clip|iclip|fad|fade|t|fs|fscx|fscy|c|[1-4]c|alpha|bord|shad|blur|be|fr[xyz]?)", tail, re.I):
                # Keep only the numeric prefix if a caption follows a damaged
                # nested command; each nested command is masked separately.
                code = re.match(r"[\s0-9.,+\-·]*", tail)
                if code:
                    stop = opening + 1 + code.end()
                    if stop > match.end():
                        result.append((start, stop))
        return result

    @staticmethod
    def _embedded_font_value(value: str) -> bool:
        value = value.strip()
        return not value or all(char.isalnum() or char in "._-()[],&+';: \t"
                                or unicodedata.category(char).startswith("M") for char in value)

    def _embedded_ass_local_spans(self, body: str) -> list[tuple[int, int]]:
        local = self._ass_local_spans(body)
        for font in self.ASS_FONT_VALUE_RE.finditer(body):
            if self._embedded_font_value(font.group()[3:]):
                local.append(font.span())
        for pattern in (self.EMBEDDED_ASS_COLOR_RE, self.EMBEDDED_ASS_ALIGNMENT_RE):
            local.extend(match.span() for match in pattern.finditer(body))
        return self._merge_spans(local)

    @staticmethod
    def _embedded_ass_residue(body: str, local: list[tuple[int, int]]) -> str:
        residue = list(body)
        for start, end in local:
            residue[start:end] = [" "] * (end - start)
        return "".join(residue)

    def _mask_embedded_ass_controls(self, text: str, spans: list[tuple[int, int]], extension: str) -> None:
        """Protect complete ASS blocks in non-ASS containers without hiding prose."""
        for match in self.CURLY_RE.finditer(text):
            body = match.group()[1:-1]
            if not re.match(r"[ \t]*\\", body):
                continue
            if extension != ".srt" and (self.ASS_ESCAPE_RE.fullmatch(body.strip())
                                         or re.fullmatch(r"\s*\\\d+(?:\.\d+)?\s*", body)):
                # SAMI's {\1} is explicitly unknown; shared escape handling
                # still protects \N/\n/\h without guessing at surrounding prose.
                continue
            clean = self.TOKEN_RE.sub("", body)
            local = self._embedded_ass_local_spans(clean)
            if not local:
                continue
            residue = self._embedded_ass_residue(clean, local)
            if not re.search(r"[^\W\d_]", residue, re.UNICODE):
                spans.append(match.span())
                continue
            # Mixed braced prose: preserve words, but not the known control,
            # its delimiters, or any literal marker embedded beside that control.
            raw_local = self._embedded_ass_local_spans(body) if clean != body else local
            spans.extend((match.start() + 1 + start, match.start() + 1 + end)
                         for start, end in raw_local)
            spans.extend((match.start() + 1 + marker.start(), match.start() + 1 + marker.end())
                         for marker in self.TOKEN_RE.finditer(body))
            spans.extend(((match.start(), match.start() + 1), (match.end() - 1, match.end())))

    def _mask_xml_documentation(self, text: str, spans: list[tuple[int, int]]) -> None:
        """Seekladoom embeds literal ASS examples in XML documentation fields."""
        for match in self.CURLY_RE.finditer(text):
            body = match.group()[1:-1]
            if (self.ASS_XML_ARGUMENT_RE.search(body) or self.ASS_XML_PLACEHOLDER_RE.search(body)
                    or self.ASS_COMMAND_RE.fullmatch(body) or self.ASS_BARE_KNOWN_RE.fullmatch(body)
                    or self.ASS_COLOR_V6_RE.fullmatch(body) or self.ASS_OPTION_RE.fullmatch(body)
                    or self.ASS_FUNCTION_START_RE.search(body)):
                spans.append(match.span())
        field_re = re.compile(r"<(description|tips|caption|text)\b[^>]*>(.*?)</\1\s*>", re.I | re.S)
        for field in field_re.finditer(text):
            body = field.group(2)
            offset = field.start(2)
            documentation = (re.search(r"<modifiers?\b", text, re.I)
                              or field.group(1).lower() in {"description", "tips", "caption"}
                              or re.fullmatch(r"\s*\\[A-Za-z0-9&]+(?:&lt;[^\r\n]*?&gt;)?\s*", body))
            if not documentation:
                continue
            for pattern in (self.ASS_COMMAND_RE, self.ASS_SPACED_COMMAND_RE, self.ASS_BARE_KNOWN_RE,
                            self.ASS_COLOR_V6_RE, self.ASS_COLOR_ALIAS_RE, self.ASS_OPTION_RE, self.ASS_XML_ARGUMENT_RE,
                            self.ASS_XML_PLACEHOLDER_RE, self.ASS_ESCAPE_RE):
                for match in pattern.finditer(body):
                    spans.append((offset + match.start(), offset + match.end()))
            for start, end in self._ass_function_spans(body):
                spans.append((offset + start, offset + end))
            # A dangling opening brace in <tips> is a documentation typo, not
            # grounds to hide the explanation that follows.
            for match in re.finditer(r"(?<!\\)\{(?![^{}\r\n]*\})", body):
                spans.append((offset + match.start(), offset + match.end()))

    def _mask_stray_delimiters(self, text: str, spans: list[tuple[int, int]], extension: str) -> None:
        """Isolate escape artifacts; keep their adjoining words translatable."""
        if extension in (".vtt", ".sub"):
            self._mask_embedded_ass_controls(text, spans, extension)
        coverage = self._coverage_index(spans)
        for match in self.ASS_REPEATED_BACKSLASH_RE.finditer(text):
            if not self._indexed_overlap(coverage, match.start(), match.end()):
                spans.append(match.span())
        for match in self.ASS_STRAY_PUNCT_RE.finditer(text):
            if not self._indexed_overlap(coverage, match.start(), match.end()):
                spans.append(match.span())
        if extension in (".srt", ".sub"):
            for match in self.ASS_ESCAPED_BRACE_RE.finditer(text):
                if not self._indexed_overlap(coverage, match.start(), match.end()):
                    spans.append(match.span())
        for match in re.finditer(r"\\(?=$|[ \t\r\n])", text):
            line_start = max(text.rfind("\n", 0, match.start()), text.rfind("\r", 0, match.start())) + 1
            if ((match.start() and text[match.start() - 1].isalnum())
                    or not text[line_start:match.start()].strip()):
                spans.append(match.span())
        if extension == ".srt":
            for match in self.SRT_MATH_MACRO_RE.finditer(text):
                if self._indexed_overlap(coverage, match.start(), match.end()):
                    continue
                previous = text[match.start() - 1:match.start()]
                line_start = max(text.rfind("\n", 0, match.start()), text.rfind("\r", 0, match.start())) + 1
                line_end = text.find("\n", match.end())
                if line_end < 0:
                    line_end = len(text)
                opening_math = len(re.findall(r"(?<!\\)\$", text[line_start:match.start()])) % 2 == 1
                closing_math = bool(re.search(r"(?<!\\)\$", text[match.end():line_end]))
                if previous.isalnum() and not (opening_math and closing_math):
                    spans.append((match.start(), match.start() + 1))
                else:
                    spans.append(match.span())
            for match in self.SRT_LITERAL_ESCAPE_RE.finditer(text):
                if not self._indexed_overlap(coverage, match.start(), match.end()):
                    spans.append(match.span())
        if extension in (".srt", ".sub"):
            for match in re.finditer(r"\\(?=[A-Za-z])", text):
                start = match.start()
                if self._indexed_overlap(coverage, start, start + 1):
                    continue
                previous = text[start - 1:start]
                line_start = max(text.rfind("\n", 0, start), text.rfind("\r", 0, start)) + 1
                prefix = text[line_start:start]
                following = text[start + 1:start + 2]
                # Do not reinterpret slash-prefixed words as ASS, but isolate
                # the stray delimiter in a broken word or after encoding debris.
                if (previous and (previous.isalnum() or previous in "©ę�|")):
                    spans.append((start, start + 1))
                elif previous and previous in ".,;:!?" and following.isupper():
                    spans.append((start, start + 1))
                elif (not prefix.strip() and following.isupper()):
                    spans.append((start, start + 1))
                elif (not prefix.strip() or previous.isspace() or (extension == ".sub" and previous == "|")):
                    word = self.SRT_SLASH_WORD_RE.match(text, start + 1)
                    words = (self.SRT_RESIDUAL_LEADING_WORDS if extension == ".srt"
                             else self.SUB_RESIDUAL_LEADING_WORDS)
                    if word and word.group().lower() in words:
                        spans.append((start, start + 1))
        if extension == ".vtt":
            for match in re.finditer(r"\\\{", text):
                spans.append(match.span())
        if extension in (".sub", ".vtt"):
            # Balanced ordinary curly prose remains translatable. Dangling
            # delimiters and VTT's explicit escaped brace are still syntax.
            curly = list(self.CURLY_RE.finditer(text))
            for match in curly:
                body = match.group()[1:-1]
                if extension == ".vtt" and body.strip().lower() not in {"gasps", "the end"}:
                    if not self._indexed_overlap(coverage, match.start(), match.start() + 1):
                        spans.append((match.start(), match.start() + 1))
                    if not self._indexed_overlap(coverage, match.end() - 1, match.end()):
                        spans.append((match.end() - 1, match.end()))
                elif (extension == ".sub" and body.strip().lower() not in {"gasps", "the end"}
                      and not re.match(r"[A-Za-z]:", body.strip())):
                    covered = self._indexed_covers(coverage, match.start(), match.end())
                    if not covered:
                        spans.append((match.start(), match.start() + 1))
                        spans.append((match.end() - 1, match.end()))
                        for number in re.finditer(r"\d+", body):
                            spans.append((match.start() + 1 + number.start(), match.start() + 1 + number.end()))
            curly_index = 0
            for index, char in enumerate(text):
                while curly_index < len(curly) and curly[curly_index].end() <= index:
                    curly_index += 1
                if char in "{}" and (curly_index == len(curly)
                                     or not curly[curly_index].start() <= index < curly[curly_index].end()):
                    spans.append((index, index + 1))

    def _mask_curly_controls(self, text: str, spans: list[tuple[int, int]], extension: str = ".srt") -> None:
        """Protect ASS override syntax without hiding prose in damaged braces."""
        for match in self.CURLY_RE.finditer(text):
            body = match.group()[1:-1]
            if self.FANSUB_COMMENT_RE.fullmatch(body):
                spans.append(match.span())
                continue
            # Most ASS override blocks contain one standard tag. This exact
            # fast path preserves the same atomic boundary without building
            # seven temporary match lists for every karaoke syllable.
            if (self.ASS_COMMAND_RE.fullmatch(body)
                    or self.ASS_EMPTY_FN_RE.fullmatch(body)
                    or self.ASS_ESCAPE_RE.fullmatch(body)
                    or self.ASS_VENDOR_COMMAND_RE.fullmatch(body)
                    or self.ASS_SPACED_COMMAND_RE.fullmatch(body)
                    or self.ASS_MALFORMED_COMMAND_RE.fullmatch(body)
                    or self.ASS_PARTIAL_KNOWN_RE.fullmatch(body)
                    or self.ASS_PARTIAL_COLOR_RE.fullmatch(body)
                    or self.ASS_COLOR_V6_RE.fullmatch(body)
                    or self.ASS_COLOR_ALIAS_RE.fullmatch(body)
                    or self.ASS_VENDOR_V6_RE.fullmatch(body)
                    or self.ASS_BARE_KNOWN_RE.fullmatch(body)
                    or self.ASS_MALFORMED_ALIGNMENT_RE.fullmatch(body)
                    or self.ASS_MALFORMED_ATOM_RE.fullmatch(body)
                    or self.ASS_ALTERNATE_BLOCK_RE.fullmatch(body)
                    or self.ASS_MISSING_SLASH_RE.fullmatch(body)
                    or self.ASS_FONT_UNICODE_RE.fullmatch(body)
                    or self.ASS_OPTION_RE.fullmatch(body)):
                spans.append(match.span())
                continue
            stripped = body.strip()
            if stripped.startswith("="):
                # ASS extradata IDs bind an event to external vector/shape data.
                spans.append(match.span())
                continue
            if self.MICRODVD_TAG_RE.fullmatch("{" + stripped + "}"):
                spans.append(match.span())
                continue

            local = self._ass_local_spans(body)
            if extension == ".srt":
                local = self._merge_spans(local + [found.span() for found in
                                                    self.EMBEDDED_ASS_ALIGNMENT_RE.finditer(body)])
            has_ass = bool(local)

            # An opaque unknown atom is plausible only inside a block already
            # anchored by a recognized ASS control. Bare slash-words such as
            # "\\become" stay as dialogue instead of becoming guessed tags.
            if has_ass:
                local_index = 0
                extra: list[tuple[int, int]] = []
                for found in self.ASS_UNKNOWN_ATOM_RE.finditer(body):
                    while local_index < len(local) and local[local_index][1] <= found.start():
                        local_index += 1
                    if (local_index < len(local)
                            and found.start() < local[local_index][1]
                            and local[local_index][0] < found.end()):
                        continue
                    if found.group()[1:2].isupper():
                        extra.append(found.span())
                local = self._merge_spans(local + extra)

            if not has_ass:
                # Ambiguous standalone slash-words are localized to the escape
                # introducer; the candidate word itself remains translatable.
                spans.extend((match.start() + 1 + found.start(),
                              match.start() + 2 + found.start())
                             for found in self.ASS_UNKNOWN_ATOM_RE.finditer(body))
                if (body != body.strip() or ":" in body or "_" in body or "<" in body
                        or re.match(r"[A-Z]", body) or any(ord(char) > 127 for char in body)):
                    spans.append((match.start(), match.start() + 1))
                    spans.append((match.end() - 1, match.end()))
                continue

            residue = list(body)
            for start, end in local:
                residue[start:end] = [" "] * (end - start)
            contains_prose = bool(re.search(r"[^\W\d_]", "".join(residue), re.UNICODE))
            if not contains_prose:
                # A pure override block is kept as an atomic state boundary;
                # its mechanic/details are derived from the tags it contains.
                spans.append(match.span())
                continue

            # A malformed mixed block (e.g. {caption\\Ncaption}) is not an
            # override block under ASS grammar. Preserve every command token,
            # and isolate only its braces; words between commands remain
            # available to translate.
            spans.extend((match.start() + 1 + start, match.start() + 1 + end)
                         for start, end in local)
            spans.append((match.start(), match.start() + 1))
            spans.append((match.end() - 1, match.end()))

        # A dangling brace is punctuation, not grounds to suppress surrounding
        # words. Still isolate the malformed delimiter so it cannot be altered.
        curly_matches = list(self.CURLY_RE.finditer(text))
        curly_index = 0
        dangling_scan_end = -1
        for index, char in enumerate(text):
            while curly_index < len(curly_matches) and curly_matches[curly_index].end() <= index:
                curly_index += 1
            if char not in "{}":
                continue
            if (curly_index < len(curly_matches)
                    and curly_matches[curly_index].start() <= index < curly_matches[curly_index].end()):
                continue
            spans.append((index, index + 1))
            if char != "{" or index < dangling_scan_end:
                continue
            line_end = text.find("\n", index + 1)
            if line_end < 0:
                line_end = len(text)
            dangling_scan_end = line_end
            body = text[index + 1:line_end]
            local = self._ass_local_spans(body, dangling=True)
            if extension == ".srt":
                local = self._merge_spans(local + [found.span() for found in
                                                    self.EMBEDDED_ASS_ALIGNMENT_RE.finditer(body)])
            if local:
                local_index = 0
                extra: list[tuple[int, int]] = []
                for found in self.ASS_UNKNOWN_ATOM_RE.finditer(body):
                    while local_index < len(local) and local[local_index][1] <= found.start():
                        local_index += 1
                    overlaps = (local_index < len(local)
                                and found.start() < local[local_index][1]
                                and local[local_index][0] < found.end())
                    if found.group()[1:2].isupper() and not overlaps:
                        extra.append(found.span())
                spans.extend((index + 1 + start, index + 1 + end)
                             for start, end in self._merge_spans(local + extra))
            else:
                spans.extend((index + 1 + found.start(), index + 2 + found.start())
                             for found in self.ASS_UNKNOWN_ATOM_RE.finditer(body))

    def _ass_local_spans(self, body: str, *, dangling: bool = False) -> list[tuple[int, int]]:
        local = []
        for pattern in (self.ASS_ESCAPE_RE, self.ASS_COMMAND_RE, self.ASS_EMPTY_FN_RE,
                        self.ASS_VENDOR_COMMAND_RE, self.ASS_SPACED_COMMAND_RE, self.ASS_MALFORMED_COMMAND_RE,
                        self.ASS_PARTIAL_KNOWN_RE, self.ASS_PARTIAL_COLOR_RE,
                        self.ASS_COLOR_V6_RE, self.ASS_COLOR_ALIAS_RE, self.ASS_VENDOR_V6_RE,
                        self.ASS_RESET_CAPITAL_RE, self.ASS_MALFORMED_ALIGNMENT_RE,
                        self.ASS_MALFORMED_ATOM_RE, self.ASS_OPTION_RE,
                        self.ASS_UNICODE_FUNCTION_RE, self.ASS_ESCAPED_MARKUP_RE,
                        self.ASS_XML_ARGUMENT_RE, self.ASS_XML_PLACEHOLDER_RE,
                        self.ASS_FONT_UNICODE_RE, self.UNKNOWN_ASS_COMMAND_RE):
            local.extend(found.span() for found in pattern.finditer(body))
        for bare in self.ASS_BARE_KNOWN_RE.finditer(body):
            if dangling and bare.group()[1:].lower() in {"b", "r", "pos", "fr"}:
                continue
            local.append(bare.span())
        local.extend(self._ass_function_spans(body))
        for font in self.ASS_FONT_VALUE_RE.finditer(body):
            value = font.group()[3:]
            if (value and (font.end() == len(body) or body[font.end():font.end() + 1] == "\\")
                    and (not any(char.isspace() for char in value) or "\\" in body[font.end():]
                         or ("\\" in body[:font.start()] and re.fullmatch(r"[A-Za-z0-9 _-]+", value))
                         or (font.start() == 0 and font.end() == len(body)
                             and re.fullmatch(r"[A-Za-z0-9 _-]+", value)
                             and len(value.split()) <= 2))):
                local.append(font.span())
        alternate = self.ASS_ALTERNATE_BLOCK_RE.match(body)
        if alternate:
            local.append(alternate.span())
        missing = self.ASS_MISSING_SLASH_START_RE.match(body)
        if missing:
            local.append(missing.span())
        if local:
            for match in self.ASS_MISSING_COLOR_RE.finditer(body):
                local.append(match.span())
        return self._merge_spans(local)

    def _balanced_curly(self, text: str) -> bool:
        depth = 0
        for ch in text:
            if ch == "{":
                depth += 1
                if depth > 1:
                    return False
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    return False
        return depth == 0

    def _is_cue_number(self, text: str, match: re.Match[str]) -> bool:
        start, end = match.span()
        before = text.rfind("\n", 0, start) + 1
        after = text.find("\n", end)
        if after < 0:
            after = len(text)
        next_line = text[after + 1:text.find("\n", after + 1) if text.find("\n", after + 1) >= 0 else len(text)]
        return bool(self.SRT_TIME_LINE_RE.fullmatch(next_line.strip()))

    def _mask_cue_coordinate_suffixes(self, text: str, spans: list[tuple[int, int]]) -> None:
        for match in self.SRT_TIME_LINE_RE.finditer(text):
            line_start = text.rfind("\n", 0, match.start()) + 1
            line_end = text.find("\n", match.end())
            if line_end < 0:
                line_end = len(text)
            line = text[line_start:line_end]
            for coord in self.COORDINATE_RE.finditer(line):
                spans.append((line_start + coord.start(), line_start + coord.end()))

    def _webvtt_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        # Header (signature + metadata) through the first blank line. Fragments
        # without a header still expose cue dialogue, rather than becoming opaque.
        first_cue = re.search(r"\r?\n[ \t]*\r?\n", text)
        if self.VTT_HEADER_RE.match(text):
            if first_cue:
                spans.append((0, first_cue.end()))
            else:
                first_timing = self.VTT_TIME_LINE_RE.search(text)
                header_end = first_timing.start() if first_timing else len(text)
                if header_end:
                    spans.append((0, header_end))
        elif not first_cue and not self.VTT_TIME_LINE_RE.search(text):
            # A bare cue payload is valid as an inline fragment.
            return
        for block_match in re.finditer(r"(?ms)(?:^|\r?\n[ \t]*\r?\n)(.*?)(?=\r?\n[ \t]*\r?\n|\Z)", text):
            block = block_match.group(1)
            offset = block_match.start(1)
            lines = block.splitlines(keepends=True)
            if not lines:
                continue
            first = lines[0].rstrip("\r\n")
            if self._VTT_BLOCK_HEADER_RE.match(first):
                spans.append((offset, offset + len(block)))
                continue
            timing_index = next((i for i, line in enumerate(lines)
                                 if self.VTT_TIME_LINE_RE.fullmatch(line.rstrip("\r\n"))), None)
            if timing_index is not None:
                # A cue identifier is the optional line immediately before time.
                for i in range(timing_index + 1):
                    line_start = offset + sum(len(row) for row in lines[:i])
                    line_end = line_start + len(lines[i].rstrip("\r\n"))
                    spans.append((line_start, line_end))

    def _lrc_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        for prefix in self.LRC_METADATA_PREFIX_RE.finditer(text):
            for match in self.LRC_METADATA_RE.finditer(prefix.group()):
                spans.append((prefix.start() + match.start(), prefix.start() + match.end()))
        for match in self.LRC_TIME_RE.finditer(text):
            spans.append(match.span())
        for match in self.ELRC_TIME_RE.finditer(text):
            spans.append(match.span())

    def _sub_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        for match in self.MICRODVD_PREFIX_RE.finditer(text):
            spans.append((match.start(), match.end()))
        for match in self.MICRODVD_BREAK_RE.finditer(text):
            spans.append(match.span())
        for match in self.SUBVIEWER_CONTROL_RE.finditer(text):
            spans.append(match.span())
        for match in self.MICRODVD_H_RE.finditer(text):
            spans.append(match.span())
        for match in self.MICRODVD_ALIGNMENT_RE.finditer(text):
            spans.append(match.span())
        for match in self.MICRODVD_DAMAGED_STYLE_RE.finditer(text):
            spans.append(match.span())
        coverage = self._coverage_index(spans)
        for match in self.MICRODVD_DAMAGED_FRAME_RE.finditer(text):
            if not self._indexed_overlap(coverage, match.start(), match.end()):
                spans.append(match.span())
        for match in re.finditer(r"(?im)^\[(?:INFORMATION|SUBTITLE)\]$", text):
            spans.append(match.span())
        for match in re.finditer(r"(?m)^\s*\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*,\s*\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*$", text):
            spans.append(match.span())

    @staticmethod
    def _range_contains(ranges: tuple[tuple[int, int], ...], starts: list[int], position: int) -> bool:
        index = bisect_right(starts, position) - 1
        return index >= 0 and position < ranges[index][1]

    def _ass_drawing_ranges(self, text: str) -> tuple[tuple[int, int], ...]:
        """Return drawing payload intervals in one pass over ASS override blocks."""
        ranges: list[tuple[int, int]] = []
        drawing_start: Optional[int] = None
        for block in self.CURLY_RE.finditer(text):
            for match in self.ASS_DRAWING_MODE_RE.finditer(block.group()):
                level = int(match.group(1) or match.group(2))
                if level > 0 and drawing_start is None:
                    drawing_start = block.end()
                elif level == 0 and drawing_start is not None:
                    if block.start() > drawing_start:
                        ranges.append((drawing_start, block.start()))
                    drawing_start = None
        if drawing_start is not None and drawing_start < len(text):
            ranges.append((drawing_start, len(text)))
        return tuple(ranges)

    @staticmethod
    def _ass_event_field_indexes(format_fields: list[str]) -> tuple[int, int]:
        """Return (Text, Effect) column indexes, honoring the Events Format row."""
        normalized = [field.strip().casefold() for field in format_fields]
        text_index = normalized.index("text") if "text" in normalized else 9
        effect_index = normalized.index("effect") if "effect" in normalized else 8
        return text_index, effect_index

    def _ass_event_effect_ranges(self, text: str) -> tuple[tuple[int, int], ...]:
        """Locate non-empty ASS/SSA Effect cells once for efficient classification."""
        ranges: list[tuple[int, int]] = []
        section = ""
        format_fields = ["layer", "start", "end", "style", "name", "marginl",
                         "marginr", "marginv", "effect", "text"]
        for line, offset in self._iter_lines_with_offsets(text):
            content = line.rstrip("\r\n")
            section_match = re.match(r"^\s*\[([^]]+)\]", content)
            if section_match:
                section = section_match.group(1).strip().lower()
            elif section == "events" and re.match(r"^\s*Format\s*:", content, re.I):
                format_fields = content.split(":", 1)[1].split(",")
            elif section == "events" and re.match(r"^\s*(?:Dialogue|Comment)\s*:", content, re.I):
                record = content.split(":", 1)[1]
                commas = [match.start() for match in re.finditer(",", record)]
                text_index, effect_index = self._ass_event_field_indexes(format_fields)
                if (effect_index >= 0 and effect_index < text_index and effect_index < len(commas)
                        and text_index > 0 and len(commas) >= text_index):
                    left = commas[effect_index - 1] + 1 if effect_index else 0
                    right = commas[effect_index]
                    if record[left:right].strip():
                        ranges.append((offset + content.index(":") + 1 + left,
                                       offset + content.index(":") + 1 + right))
        return tuple(ranges)

    def _is_ass_drawing_payload(self, text: str, position: int) -> bool:
        """Compatibility helper: evaluate the renderer's drawing-state at an offset."""
        ranges = self._ass_drawing_ranges(text)
        return self._range_contains(ranges, [a for a, _ in ranges], position)

    def _mask_ass_drawing_runs(self, text: str, spans: list[tuple[int, int]]) -> None:
        """Keep vector commands opaque between ASS drawing-mode on/off tags."""
        if "\\p" not in text and "\\P" not in text:
            return
        drawing_start: Optional[int] = None
        for block in self.CURLY_RE.finditer(text):
            match = self.ASS_DRAWING_MODE_RE.search(block.group())
            if not match:
                continue
            level = int(match.group(1) or match.group(2))
            if level > 0 and drawing_start is None:
                drawing_start = block.end()
            elif level == 0 and drawing_start is not None:
                if block.start() > drawing_start:
                    spans.append((drawing_start, block.start()))
                drawing_start = None
        if drawing_start is not None and drawing_start < len(text):
            spans.append((drawing_start, len(text)))

    def _scc_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        """Mask SCC framing and 16-bit code words without bypassing the line."""
        for pattern in (self._SCC_HEADER_RE, self._SCC_TIMESTAMP_RE, self._SCC_WORD_RE):
            spans.extend(match.span() for match in pattern.finditer(text))

    def _stl_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        """Mask visible EBU STL GSI signatures and TTI control-byte literals."""
        for pattern in (self._STL_GSI_RE, self._STL_TTI_HEX_RE):
            spans.extend(match.span() for match in pattern.finditer(text))

    @classmethod
    def _iter_lines_with_offsets(cls, text: str):
        """Yield physical lines without materializing a list of every input line."""
        offset = 0
        for separator in cls.PHYSICAL_LINE_RE.finditer(text):
            end = separator.end()
            yield text[offset:end], offset
            offset = end
        if offset < len(text):
            yield text[offset:], offset

    def _ass_document_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        section = ""
        format_fields = ["layer", "start", "end", "style", "name", "marginl",
                         "marginr", "marginv", "effect", "text"]
        for line, offset in self._iter_lines_with_offsets(text):
            content = line.rstrip("\r\n")
            section_match = re.match(r"^\s*\[([^]]+)\]", content)
            if section_match:
                section = section_match.group(1).strip().lower()
                spans.append((offset, offset + len(content)))
            elif section == "events" and re.match(r"^\s*Format\s*:", content, re.I):
                # ASS/SSA permit a declared event-field order. Use it instead
                # of assuming Effect is always the ninth column.
                format_fields = content.split(":", 1)[1].split(",")
                spans.append((offset, offset + len(content)))
            elif section != "events" or not re.match(r"^\s*(?:Dialogue|Comment)\s*:", content, re.I):
                spans.append((offset, offset + len(content)))
            else:
                comment = bool(re.match(r"^\s*Comment\s*:", content, re.I))
                colon = content.index(":")
                record_offset = colon + 1
                record = content[record_offset:]
                commas = [match.start() for match in re.finditer(",", record)]
                text_index, effect_index = self._ass_event_field_indexes(format_fields)
                if len(commas) < text_index or text_index <= 0:
                    # Partial Dialogue rows are common in damaged catalogs. Keep
                    # their structural header through the last available comma
                    # opaque, but leave the unfinished text tail translatable.
                    header_end = record_offset + commas[-1] + 1 if commas else record_offset
                    if comment:
                        header_end = len(content)
                    spans.append((offset, offset + header_end))
                else:
                    prefix_end = commas[text_index - 1] + 1
                    if 0 <= effect_index < text_index and effect_index < len(commas):
                        effect_start = commas[effect_index - 1] + 1 if effect_index else 0
                        effect_end = commas[effect_index]
                        effect_value = record[effect_start:effect_end]
                    else:
                        effect_start = effect_end = -1
                        effect_value = ""
                    if effect_value.strip():
                        # The Effect value is the renderer's special-scroll or
                        # custom-effect selector, not caption dialogue.
                        spans.extend((
                            (offset, offset + record_offset + effect_start),
                            (offset + record_offset + effect_start, offset + record_offset + effect_end),
                            (offset + record_offset + effect_end, offset + record_offset + prefix_end),
                        ))
                    else:
                        spans.append((offset, offset + record_offset + prefix_end))
                    if comment and record_offset + prefix_end < len(content):
                        spans.append((offset + record_offset + prefix_end, offset + len(content)))
            if line.endswith("\r\n"):
                spans.append((offset + len(line) - 2, offset + len(line)))
            elif line.endswith(("\r", "\n")):
                spans.append((offset + len(line) - 1, offset + len(line)))

    @staticmethod
    def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
        normalized = sorted((max(0, start), max(0, end)) for start, end in spans if end > start)
        merged: list[list[int]] = []
        for start, end in normalized:
            if not merged or start >= merged[-1][1]:
                merged.append([start, end])
            else:
                merged[-1][1] = max(merged[-1][1], end)
        return [(start, end) for start, end in merged]

    def _compress_repeated_static_effects(
        self, text: str, spans: list[tuple[int, int]]
    ) -> list[tuple[int, int]]:
        """Collapse adjacent identical static ASS blocks into one restore token."""
        compressed: list[tuple[int, int]] = []
        index = 0
        static_effect = re.compile(
            r"\{\\(?:1?[c]|[2-4]c|alpha|bord|shad|blur|be|pos|org|clip|iclip|"
            r"fr[xyz]|fax|fay|fs|fscx|fscy|fsp|fn|an[1-9])[^{}]*\}", re.I)
        while index < len(spans):
            start, end = spans[index]
            raw = text[start:end]
            if static_effect.fullmatch(raw) and "\\t(" not in raw.lower():
                stop = index + 1
                while (stop < len(spans) and spans[stop][0] == spans[stop - 1][1]
                       and text[spans[stop][0]:spans[stop][1]] == raw):
                    stop += 1
                if stop - index > 1:
                    compressed.append((start, spans[stop - 1][1]))
                    index = stop
                    continue
            compressed.append((start, end))
            index += 1
        return compressed

    @staticmethod
    def _normalize_extension(ext: str) -> str:
        extension = os.fspath(ext).lower()
        if not extension.startswith("."):
            extension = "." + extension
        supported = {
            ".srt", ".vtt", ".sbv", ".sub", ".smi", ".sami", ".ass", ".ssa",
            ".lrc", ".elrc", ".ttml", ".dfxp", ".xml", ".ytt", ".scc", ".stl",
            ".mks", ".mkv", ".zip",
        }
        if extension not in supported:
            raise SubtitleProtectionError(f"Unsupported subtitle extension: {extension}")
        return extension


ENGINE = UniversalSubtitleProtectionEngine()
UNIVERSAL_SUBTITLE_ENGINE = ENGINE
