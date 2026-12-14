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
``TokenMap``. This module has no imports from the NEXUS parser/pipeline and can
be adopted behind an adapter later.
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
    """
    def __init__(self, *args, original_source: str, normalized_source: str,
                 extension: str, repairs: tuple[SyntaxRepair, ...] = (),
                 mechanics: Optional[Mapping[str, str]] = None,
                 mechanic_details: Optional[Mapping[str, tuple[str, ...]]] = None,
                 effect_groups: tuple[dict[str, object], ...] = (), **kwargs):
        super().__init__(*args, **kwargs)
        self.original_source = original_source
        self.normalized_source = normalized_source
        self.extension = extension
        self.repairs = repairs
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
    PRINTF_PLACEHOLDER_RE = re.compile(r"%(?:[-+#0 ]*\d*(?:\.\d+)?[diuf])")
    ESCAPED_CONTROL_RE = re.compile(r"\\(?:u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|x[0-9a-fA-F]{2})")
    CURLY_RE = re.compile(r"\{[^{}\r\n]*\}")
    PHYSICAL_LINE_RE = re.compile(r"\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]")
    MARKUP_START_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9_.:-]*)\b")
    SPACED_OPEN_MARKUP_RE = re.compile(r"<\s+([A-Za-z][A-Za-z0-9_.:-]*)\b")
    INLINE_TIME_RE = re.compile(r"<(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")
    LRC_TIME_RE = re.compile(r"\[(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]")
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
        r"yawning)(?:[.!?…]+)?\s*>", re.I)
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
    ASS_COMMAND_RE = re.compile(
        r"\\(?:(?:[1-4]?c)(?:&H?[0-9a-f]{3,8}&?)?|alpha(?:&H?[0-9a-f]{2,8}&?)?|"
        r"an[1-9]|(?:b|i|u|s)-?\d+|(?:fs|fscx|fscy|fsp|bord|shad|blur|be|frx|fry|frz|fax|fay|p)[+-]?\d+(?:\.\d+)?|"
        r"(?:pos|move|org|clip|iclip|fad|fade|t)\([^()\r\n]*(?:\)|$)|"
        r"(?:k|K|kf|ko|kt)\d+|(?:fn|r)[A-Za-z0-9 _-]+|q[0-3])", re.I)
    ASS_EMPTY_FN_RE = re.compile(r"\\fn$", re.I)
    FANSUB_COMMENT_RE = re.compile(r"\\(?!N[A-Za-z])[A-Z][a-z]+(?:[?!]+|\s+[^{}]+)")
    UNKNOWN_ASS_COMMAND_RE = re.compile(
        r"\\(?!(?:N|n|h)(?![A-Za-z0-9]))[A-Za-z][A-Za-z0-9]*"
        r"\([^()\r\n]*(?:\)|$)")
    ASS_VENDOR_COMMAND_RE = re.compile(
        r"\\(?:xshad|yshad|xbord|ybord|facy|fcsx|fcsy|fcxy|xhad|ysha|fat|fx|fz|"
        r"fc|eb|ei|yq|q|ja|fae|fafd|faqd|fd|fdae|f\d+)(?:&H[0-9a-f]+&?|"
        r"\([^{}\r\n]*\)|[+-]?\d+(?:\.\d+)?)?", re.I)
    ASS_MALFORMED_COMMAND_RE = re.compile(
        r"\\(?:\d+(?:\.\d+)?|&(?:clip|iclip)\([^{}\r\n]*\)|&H[0-9a-f]+&?)", re.I)
    ASS_UNKNOWN_ATOM_RE = re.compile(r"\\[A-Za-z][A-Za-z0-9]*")
    ASS_PARTIAL_KNOWN_RE = re.compile(
        r"\\(?:fscx|fscy|fsp|bord|shad|blur|be|frx|fry|frz|fax|fay|fs|"
        r"an|[1-4]c|alpha)(?=$|[\\}])", re.I)
    ASS_PARTIAL_COLOR_RE = re.compile(
        r"\\(?:(?:[1-4]?c|[1-4]a|alpha)&H[0-9a-f]{0,8}&?)", re.I)
    VTT_TIME_LINE_RE = re.compile(
        r"^[ \t]*(?:\d{2}:)?\d{2}:\d{2}\.\d{3}[ \t]*-->[ \t]*"
        r"(?:\d{2}:)?\d{2}:\d{2}\.\d{3}(?:[ \t]+[^\r\n]*)?[ \t]*$", re.M)
    SRT_TIME_LINE_RE = re.compile(
        r"^[ \t]*\d{2,}:\d{2}:\d{2}[,.]\d{1,3}[ \t]*-->[ \t]*"
        r"\d{2,}:\d{2}:\d{2}[,.]\d{1,3}(?:[ \t]+[^\r\n]*)?[ \t]*$", re.M)
    SBV_TIME_LINE_RE = re.compile(
        r"^\s*\d{1,2}:\d{2}:\d{2}\.\d{3}\s*,\s*"
        r"\d{1,2}:\d{2}:\d{2}\.\d{3}\s*$", re.M)
    MICRODVD_PREFIX_RE = re.compile(r"^\{\d+\}\{\d+\}", re.M)
    MICRODVD_TAG_RE = re.compile(
        r"\{(?:[yY]:[bius]+|[cC]:\$?[0-9a-f]{6}|[fF]:[^{}\r\n]+|"
        r"[sS]:\d+(?:\.\d+)?|[oO]:-?\d+(?:\.\d+)?|[pP]:-?\d+(?:\.\d+)?)\}", re.I)
    MICRODVD_BREAK_RE = re.compile(r"\|")
    SUBVIEWER_CONTROL_RE = re.compile(r"\[(?:br|colf|delay|font|size|style)(?:[^\]\r\n]*)\]", re.I)
    VTT_SETTING_RE = re.compile(
        r"(?<!\S)(?:align|line|position|region|size|vertical):[^\s,]+(?:,[^\s]+)?", re.I)
    COORDINATE_RE = re.compile(r"(?:^|\s)(?:X1|X2|Y1|Y2):\d+(?=\s|$)", re.I)
    XML_ROOT_RE = re.compile(r"^\ufeff?[ \t\r\n]*<(?:\w+:)?(?:tt|timedtext|sami)\b", re.I)
    VTT_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*WEBVTT(?:[ \t\r\n]|$)", re.I)
    ASS_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*\[(?:script\s+info|events)\]", re.I)
    SCC_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*Scenarist_SCC\s+V1\.0\b", re.I)
    DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)

    REPAIRS = (
        (re.compile(r"</\s+(i|b|u|s|font|span)\s*>", re.I),
         lambda m: "</" + m.group(1) + ">", "spaced-html-close"),
        (re.compile(r"(?<!\\)\{an([1-9])\}", re.I),
         lambda m: "{" + "\\" + "an" + m.group(1) + "}",
         "missing-ass-alignment-slash"),
        (re.compile(r"\{\\(an[1-9])(?=<\s*(?:i|b|u|s|font)\b)", re.I),
         lambda m: "{" + "\\" + m.group(1) + "}",
         "close-ass-before-inline-tag"),
    )

    _XML_TAG_START = re.compile(r"</?[A-Za-z][A-Za-z0-9_.:-]*\b")
    MALFORMED_TAG_RE = re.compile(
        r"(?:</\s+(?:i|b|u|s|font|span)\s*-?>|"
        r"<\s+(?:i|b|u|s|font)(?:\s+[^<>]*)?>|"
        r"</\s*[/.][A-Za-z][^>]*>)", re.I)
    _STYLE_BLOCK_RE = re.compile(
        r"<(head|style|metadata|styling|layout)\b[^>]*>.*?</\1\s*>", re.I | re.S)
    _VTT_BLOCK_HEADER_RE = re.compile(r"^(?:NOTE|STYLE|REGION)(?:\s|$)", re.I)
    _SRT_CUE_NUMBER_RE = re.compile(r"^\s*\d+\s*$", re.M)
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
        normalized, repairs = self.normalize_inline(text, dialect=extension.lstrip("."))
        token_map = TokenMap(original_source=text, normalized_source=normalized,
                             extension=extension, repairs=repairs)
        if not normalized:
            return normalized, token_map

        # Marker collisions cannot be distinguished from provider-generated
        # markers. Treat the entire source as one opaque, reversible token.
        if self.TOKEN_RE.search(normalized):
            marker = "⟪NX_0001⟫"
            token_map[marker] = text
            return marker, token_map

        spans = self._protected_spans(normalized, extension)
        if spans is None:
            spans = [(0, len(normalized))]  # malformed/ambiguous => opaque source
        spans = self._merge_spans(spans)
        spans = self._compress_repeated_static_effects(normalized, spans)
        # Drawing state is computed once, then queried by binary search while
        # emitting tokens. Re-scanning every earlier override block per token
        # made karaoke-heavy documents quadratic in their number of events.
        drawing_ranges = (self._ass_drawing_ranges(normalized)
                          if extension in (".ass", ".ssa", ".srt")
                          and ("\\p" in normalized or "\\P" in normalized) else ())
        drawing_starts = [start for start, _ in drawing_ranges]
        effect_ranges = (self._ass_event_effect_ranges(normalized)
                         if extension in (".ass", ".ssa") else ())
        effect_starts = [start for start, _ in effect_ranges]

        output = []
        mechanics: dict[str, str] = {}
        mechanic_details: dict[str, tuple[str, ...]] = {}
        effect_groups: list[dict[str, object]] = []
        cursor = 0
        for number, (start, end) in enumerate(spans, 1):
            marker = f"⟪NX_{number:04d}⟫"
            raw = normalized[start:end]
            token_map[marker] = raw
            mechanic = None
            if extension in (".ass", ".ssa"):
                effect_index = bisect_right(effect_starts, start) - 1
                if (effect_index >= 0 and start >= effect_ranges[effect_index][0]
                        and start + len(raw) <= effect_ranges[effect_index][1]):
                    mechanic = self._ass_effect_mechanic(raw)
            if mechanic is None:
                mechanic = self._mechanic_for_span(raw, extension, normalized, start)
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
            output.extend((normalized[cursor:start], marker))
            cursor = end
        output.append(normalized[cursor:])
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
        if extension in (".ass", ".ssa", ".srt") and "\\" in raw:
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
                elif key in {"fae", "fafd", "faqd", "fd", "fdae", "fx", "fz", "fat", "eb", "ei", "yq", "ja"}:
                    details.append("unknown-or-renderer-specific-override-preserved-verbatim")
        if extension in (".ttml", ".dfxp", ".xml", ".ytt"):
            if re.search(r"\b(?:begin|end|dur|t|d)=", raw, re.I):
                details.append("clock-or-relative-time-attribute")
            if re.search(r"\b(?:origin|extent|displayAlign|textAlign|writingMode|wp|ws)=", raw, re.I):
                details.append("region-position-alignment-or-direction")
            if re.search(r"\b(?:font|color|ruby|line|overflow|p)=", raw, re.I):
                details.append("font-ruby-color-or-line-layout")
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
        if raw in ("\\N", "\\n", "\\h"):
            details.append({r"\N": "forced-line-break", r"\n": "wrap-style-dependent-break",
                            r"\h": "nonbreaking-space-and-line-width"}[raw])
        return tuple(dict.fromkeys(details))

    def _repeated_static_effect_count(self, raw: str) -> int:
        if len(raw) < 6 or not raw.startswith("{") or raw.count("{") < 2:
            return 0
        blocks = list(re.finditer(r"\{[^{}\r\n]*\}", raw))
        if len(blocks) < 2 or "\\t(" in raw.lower() or "\\k" in raw.lower() or "\\p" in raw.lower():
            return 0
        pieces = [match.group() for match in blocks]
        if "".join(pieces) != raw or len(set(pieces)) != 1:
            return 0
        if not re.search(r"\\(?:1?[c]|[2-4]c|alpha|bord|shad|blur|be|pos|org|clip|iclip|fr[xyz]|fax|fay|fs|fscx|fscy|fsp|fn|an[1-9])", pieces[0], re.I):
            return 0
        return len(pieces)

    @staticmethod
    def _ass_tag_mechanic(raw: str) -> str:
        tags = raw.lower()
        if re.search(r"\\(?:k|kf|ko|kt)\d", tags):
            return "ass-karaoke-syllable-timing"
        if re.search(r"\\(?:t|fad|fade)\s*\(", tags):
            return "ass-time-varying-transform"
        if re.search(r"\\(?:pos|move|org|clip|iclip)\s*\(", tags):
            return "ass-position-or-clip-geometry"
        if re.search(r"\\p[1-9]\d*", tags):
            return "ass-drawing-mode-toggle"
        if re.search(r"\\(?:i|b|u|s)(?:-?\d+)?(?:\b|})", tags):
            return "ass-inline-semantic-emphasis"
        if re.search(r"\\(?:an[1-9]|a[1-9])\b", tags):
            return "ass-alignment-placement"
        if re.search(r"\\q[0-3]\b", tags):
            return "ass-wrap-mode-and-line-breaking"
        if re.search(r"\\r(?:[^{}\s]+)?", tags):
            return "ass-style-reset-boundary"
        if re.search(r"\\(?:fn|fs|fscx|fscy|fsp|facy|fcsx|fcsy|fcxy)\b", tags):
            return "ass-font-metrics-and-line-width"
        if re.search(r"\\fc(?:&H|\b)", tags):
            return "ass-font-color-extension"
        if re.search(r"\\(?:xshad|yshad|xbord|ybord|xhad|ysha|shad|bord|blur|be|fr[xyz]|fax|fay|alpha|[1-4]?[c])", tags):
            return "ass-visual-style-or-axis-effect"
        if UniversalSubtitleProtectionEngine.ASS_VENDOR_COMMAND_RE.search(raw):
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
                                      or self.SRT_SDH_COMPOUND_TAG_RE.fullmatch(raw)):
            return "srt-sdh-editorial-cue-tag"
        if extension in (".smi", ".sami") and self.SAMI_RTF_BYTE_RE.fullmatch(raw):
            return "sami-legacy-escaped-byte"
        if extension in (".smi", ".sami") and self.SAMI_RTF_FONT_RE.fullmatch(raw):
            return "sami-legacy-font-face-control"
        if extension in (".smi", ".sami") and self.SAMI_FONT_SIZE_RE.fullmatch(raw):
            return "sami-font-size-renderer-directive"
        if extension == ".vtt" and self.VTT_ESCAPED_QUOTE_RE.fullmatch(raw):
            return "webvtt-literal-backslash-quote"
        if any(unicodedata.category(char) in ("Cf", "Cc", "Zl", "Zp") for char in raw):
            return "unicode-bidi-or-layout-control"
        if self.PLACEHOLDER_RE.fullmatch(raw) or self.PRINTF_PLACEHOLDER_RE.fullmatch(raw):
            return "translation-placeholder-variable"
        if (extension in (".sub", ".smi", ".sami", ".srt")
                and self.MICRODVD_TAG_RE.fullmatch(raw)):
            return "microdvd-font-color-or-line-style"
        if self.ENTITY_RE.fullmatch(raw):
            return "html-entity-reference"
        if raw in (r"\N", r"\n", r"\h"):
            return {r"\N": "ass-forced-line-break", r"\n": "ass-wrap-dependent-line-break",
                    r"\h": "ass-nonbreaking-space"}[raw]
        if raw in ("{", "}"):
            return "ass-malformed-override-delimiter"
        if raw.startswith("{") and raw.endswith("}") and self.FANSUB_COMMENT_RE.fullmatch(raw[1:-1]):
            return "ass-fansub-comment-block"
        if (self.ASS_COMMAND_RE.fullmatch(raw) or self.ASS_VENDOR_COMMAND_RE.fullmatch(raw)
                or self.ASS_MALFORMED_COMMAND_RE.fullmatch(raw)
                or self.ASS_PARTIAL_KNOWN_RE.fullmatch(raw)
                or self.ASS_PARTIAL_COLOR_RE.fullmatch(raw)
                or self.UNKNOWN_ASS_COMMAND_RE.fullmatch(raw)):
            return self._ass_tag_mechanic(raw)
        if raw.startswith("{") and raw.endswith("}"):
            return self._ass_tag_mechanic(raw)
        if self.LRC_TIME_RE.fullmatch(raw):
            return "lrc-lyric-time-anchor"
        if self.SBV_TIME_LINE_RE.fullmatch(raw):
            return "sbv-cue-time-pair"
        if self.VTT_TIME_LINE_RE.fullmatch(raw) and self.VTT_SETTING_RE.search(raw):
            return "webvtt-time-and-cue-layout-rail"
        if self.SRT_TIME_LINE_RE.fullmatch(raw) or self.VTT_TIME_LINE_RE.fullmatch(raw):
            return "cue-time-and-position-rail"
        if self.VTT_SETTING_RE.fullmatch(raw):
            return "webvtt-layout-setting"
        if self.MICRODVD_PREFIX_RE.fullmatch(raw):
            return "microdvd-fps-header" if raw == "{1}{1}" else "microdvd-frame-range"
        if self.MICRODVD_BREAK_RE.fullmatch(raw):
            return "microdvd-explicit-line-break"
        if self.SUBVIEWER_CONTROL_RE.fullmatch(raw):
            return "subviewer-delay-or-inline-style"
        if extension in (".smi", ".sami"):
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
            if re.match(r"</?(?:p|s)\b", raw, re.I) and re.search(r"\b(?:t|d)=", raw):
                return "ytt-word-or-cue-timing"
            if re.search(r"\b(?:tts:)?(?:origin|extent|displayAlign|textAlign|writingMode)=", raw, re.I):
                return "ttml-region-geometry-and-direction"
            if re.search(r"\b(?:begin|end|dur)=", raw, re.I):
                return "ttml-cue-time-hierarchy"
            if re.search(r"\b(?:tts:)?(?:font|color|ruby|line|overflow)", raw, re.I):
                return "ttml-typography-ruby-or-line-layout"
        if extension == ".vtt" and raw.startswith(("NOTE", "STYLE", "REGION", "WEBVTT")):
            return "webvtt-header-or-style-block"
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
        """Restore exact token strings; invalid/reordered output returns source."""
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
        if self.TOKEN_RE.search(restored):
            return self._source_fallback(token_map, translated_text)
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
        if not self._balanced_markup(text):
            return None
        # XML comments, CDATA and processing instructions are never dialogue.
        for pattern in (r"<!--.*?-->", r"<!\[CDATA\[.*?\]\]>", r"<\?.*?\?>"):
            spans.extend(match.span() for match in re.finditer(pattern, text, re.S))
        for match in self._iter_markup(text):
            spans.append(match)
        if extension == ".srt":
            for pattern in (self.SRT_SDH_SIMPLE_TAG_RE, self.SRT_SDH_COMPOUND_TAG_RE):
                spans.extend(match.span() for match in pattern.finditer(text))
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
        if extension in (".srt", ".ass", ".ssa"):
            self._mask_curly_controls(text, spans)
        if extension in (".srt", ".ass", ".ssa"):
            self._mask_ass_drawing_runs(text, spans)
        add_re(self.INLINE_TIME_RE)
        add_re(self.LRC_TIME_RE)
        add_re(self.ASS_ESCAPE_RE)
        if extension in (".srt", ".ass", ".ssa"):
            add_re(self.ASS_COMMAND_RE)
            add_re(self.ASS_VENDOR_COMMAND_RE)
            add_re(self.ASS_MALFORMED_COMMAND_RE)
            add_re(self.ASS_PARTIAL_COLOR_RE)
            add_re(self.UNKNOWN_ASS_COMMAND_RE)
        if extension in (".sub", ".smi", ".sami", ".srt"):
            add_re(self.MICRODVD_TAG_RE)
        add_re(self.SUBVIEWER_CONTROL_RE)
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

    def _iter_markup(self, text: str):
        """Yield definite markup spans, avoiding angle-bracketed dialogue."""
        known_tags = {
            "a", "b", "body", "br", "c", "caption", "col", "div", "font",
            "head", "i", "img", "initial", "lang", "layout", "meta", "metadata",
            "p", "region", "rt", "ruby", "s", "sami", "span", "style", "styling",
            "sync", "td", "title", "tr", "tt", "ttm:title", "ttp:profile", "u", "v",
        }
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
            if end < 0:
                # Catalog samples can end mid-attribute. Inspect only a bounded
                # prefix; slicing/scanning the entire remainder per '<' is
                # quadratic on damaged, tag-dense text.
                probe_end = min(len(text), start + 256)
                tag_like = (is_closing or tag_name in known_tags
                            or "=" in text[start:probe_end])
                if nested >= 0:
                    # A broken opening fragment can run directly into another
                    # tag (for example ``<fexorcisme</i>``). Quarantine a
                    # compact, whitespace-free fragment, then continue parsing
                    # at the nested tag instead of abandoning the rest of line.
                    fragment = text[start:nested]
                    if tag_like or not any(char.isspace() for char in fragment):
                        yield start, nested
                    index = nested
                    continue
                if tag_like:
                    yield start, len(text)
                    return
                index = start + 1
                continue
            raw = text[start:end + 1]
            inner = raw[1:-1].strip()
            self_closing = inner.endswith("/")
            has_attribute = "=" in inner
            paired = tag_name in closing_names
            tag_like = (is_closing or self_closing or has_attribute or tag_name in known_tags or paired)
            if tag_like:
                yield start, end + 1
                index = end + 1
            else:
                index = start + 1

    def _balanced_markup(self, text: str) -> bool:
        stack: list[tuple[str, int, int]] = []
        void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                     "link", "meta", "param", "source", "track", "wbr"}
        for start, end in self._iter_markup(text):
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

    def _mask_curly_controls(self, text: str, spans: list[tuple[int, int]]) -> None:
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
                    or self.ASS_MALFORMED_COMMAND_RE.fullmatch(body)
                    or self.ASS_PARTIAL_KNOWN_RE.fullmatch(body)
                    or self.ASS_PARTIAL_COLOR_RE.fullmatch(body)):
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

            local: list[tuple[int, int]] = []
            for pattern in (self.ASS_ESCAPE_RE, self.ASS_COMMAND_RE, self.ASS_EMPTY_FN_RE,
                            self.ASS_VENDOR_COMMAND_RE, self.ASS_MALFORMED_COMMAND_RE,
                            self.ASS_PARTIAL_KNOWN_RE, self.ASS_PARTIAL_COLOR_RE,
                            self.UNKNOWN_ASS_COMMAND_RE):
                local.extend(found.span() for found in pattern.finditer(body))
            local = self._merge_spans(local)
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
            local: list[tuple[int, int]] = []
            for pattern in (self.ASS_ESCAPE_RE, self.ASS_COMMAND_RE, self.ASS_EMPTY_FN_RE,
                            self.ASS_VENDOR_COMMAND_RE, self.ASS_MALFORMED_COMMAND_RE,
                            self.ASS_PARTIAL_KNOWN_RE, self.ASS_PARTIAL_COLOR_RE,
                            self.UNKNOWN_ASS_COMMAND_RE):
                local.extend(found.span() for found in pattern.finditer(body))
            local = self._merge_spans(local)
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
        # Header (signature + metadata) through the first blank line.
        first_cue = re.search(r"\r?\n[ \t]*\r?\n", text)
        if first_cue:
            spans.append((0, first_cue.end()))
        else:
            spans.append((0, len(text)))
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
        for match in re.finditer(r"(?im)^\s*\[(?:ar|ti|al|by|re|ve|au|length|id|offset):[^\]\r\n]*\].*$", text):
            spans.append(match.span())
        for match in self.LRC_TIME_RE.finditer(text):
            spans.append(match.span())
        for match in self.INLINE_TIME_RE.finditer(text):
            spans.append(match.span())

    def _sub_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        for match in self.MICRODVD_PREFIX_RE.finditer(text):
            spans.append((match.start(), match.end()))
        for match in self.MICRODVD_BREAK_RE.finditer(text):
            spans.append(match.span())
        for match in self.SUBVIEWER_CONTROL_RE.finditer(text):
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
            for match in re.finditer(r"\\p([+-]?\d+)", block.group(), re.I):
                level = int(match.group(1))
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
            elif section == "events" and re.match(r"^\s*Dialogue\s*:", content, re.I):
                record = content.split(":", 1)[1]
                commas = [match.start() for match in re.finditer(",", record)]
                text_index, effect_index = self._ass_event_field_indexes(format_fields)
                if (effect_index < text_index and effect_index < len(commas)
                        and text_index > 0 and len(commas) >= text_index):
                    left, right = commas[effect_index - 1] + 1, commas[effect_index]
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
        if "\\p" not in text:
            return
        drawing_start: Optional[int] = None
        for block in self.CURLY_RE.finditer(text):
            match = re.search(r"\\p([+-]?\d+)", block.group(), re.I)
            if not match:
                continue
            level = int(match.group(1))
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
            elif section != "events" or not re.match(r"^\s*Dialogue\s*:", content, re.I):
                spans.append((offset, offset + len(content)))
            else:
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
                    spans.append((offset, offset + header_end))
                else:
                    prefix_end = commas[text_index - 1] + 1
                    if effect_index < text_index and effect_index > 0 and effect_index < len(commas):
                        effect_start = commas[effect_index - 1] + 1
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
