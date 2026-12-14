"""Isolated ASS/SSA protection for V2-A structure and override grammars.

This module intentionally owns only ASS/SSA syntax preservation. It does not
import the cross-format V2-B universal engine. It follows the public
``protect(text, ext)`` / ``restore(translated_text, token_map)`` contract and the
sequential ``⟪NX_0001⟫`` placeholder format.
"""
from __future__ import annotations

import os
import re
import unicodedata
from typing import Mapping, Optional


class AssTokenMap(dict[str, str]):
    """Mapping of opaque syntax markers to source spans, with recovery data."""

    def __init__(self, *, original_source: str, normalized_source: str,
                 extension: str, mechanics: Optional[Mapping[str, str]] = None,
                 mechanic_details: Optional[Mapping[str, tuple[str, ...]]] = None):
        dict.__init__(self)
        object.__setattr__(self, "original_source", original_source)
        object.__setattr__(self, "normalized_source", normalized_source)
        object.__setattr__(self, "extension", extension)
        object.__setattr__(self, "mechanics", dict(mechanics or {}))
        object.__setattr__(self, "mechanic_details", dict(mechanic_details or {}))


class ASSProtectionEngine:
    TOKEN_RE = re.compile(r"⟪NX_\d{4,}⟫")
    SECTION_RE = re.compile(r"^\s*\[([^]\r\n]+)\]\s*$")
    FORMAT_RE = re.compile(r"^\s*Format\s*:", re.I)
    EVENT_RE = re.compile(r"^\s*(Dialogue|Comment)\s*:", re.I)
    HEADER_FIELDS = {
        "notice", "original karaoke", "original op karaoke", "edited timing",
        "saved from url", "manbearpig", "video raw", "video colorspace",
        "vid ep-16e",
    }
    HEADER_KEY_RE = re.compile(r"^\s*(?:<b>Notice</b>|Original(?: OP)? Karaoke|Edited Timing|"
                               r"Manbearpig|Video Raw|Video Colorspace|Vid ep-16e)\s*:", re.I)
    HTML_TAG_RE = re.compile(
        r"</\s*(?:b|i|u|s|font|br|span|ruby|rt|lyrics|sarcasm)(?:\s+[^<>]*)?/?>|"
        r"<(?:b|i|u|s|font|br|span|ruby|rt|lyrics|sarcasm)(?:\s+[^<>]*)?/?>", re.I)
    FANSUB_COMMENT_RE = re.compile(r"\\(?!N[A-Za-z])[A-Z][a-z]+(?:[?!]+|\s+[^{}]+)")
    HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
    ENCODED_HTML_COMMENT_RE = re.compile(r"&lt;!--.*?--&gt;", re.I | re.S)
    OPEN_HTML_COMMENT_RE = re.compile(r"<!--|&lt;!--", re.I)
    MICRODVD_TAG_RE = re.compile(r"\{[yYcCsSfFoOpP]:[^{}\r\n]*\}")
    # ASS controls added in A: standard transform/drawing/placement families,
    # legacy SSA spellings, alpha/color channels, and renderer extensions.
    VENDOR_TAGS = (
        "xshad", "yshad", "xbord", "ybord", "facy", "fcsx", "fcsy", "fcxy",
        "xhad", "ysha", "fat", "fx", "fz", "fc", "eb", "ei", "yq", "fae",
        "fafd", "faqd", "fd", "fdae", "sahd", "fsx",
    )
    TAG_NAMES = (
        "iclip", "alpha", "apha", "alph", "aa", "move", "clip", "fade", "fscx", "fscy", "frx", "fry",
        "frz", "fr", "bord", "shad", "blur", "fay", "fax", "fsp", "fad", "pos",
        "org", "fn", "an", "kf", "ko", "kt", "fs", "be", "q", "r", "p",
        "k", "b", "i", "u", "s", "c", "a", "t",
    ) + VENDOR_TAGS + ("1c", "2c", "3c", "4c", "1a", "2a", "3a", "4a")
    NUMBER_RE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
    BRACE_RE = re.compile(r"\{[^{}\r\n]*\}")
    INLINE_ESCAPE_RE = re.compile(r"\\(?:N|n|h)")

    def protect(self, text: str, ext: str) -> tuple[str, AssTokenMap]:
        if not isinstance(text, str):
            raise TypeError("protect() expects decoded str")
        extension = os.fspath(ext).lower()
        if not extension.startswith("."):
            extension = "." + extension
        if extension not in {".ass", ".ssa"}:
            raise ValueError("ASSProtectionEngine supports only .ass and .ssa")
        token_map = AssTokenMap(original_source=text, normalized_source=text,
                                extension=extension)
        if not text:
            return text, token_map
        if self.TOKEN_RE.search(text):
            marker = "⟪NX_0001⟫"
            token_map[marker] = text
            token_map.mechanics = {marker: "placeholder-collision-quarantine"}
            token_map.mechanic_details = {marker: ("source-contains-reserved-placeholder",)}
            return marker, token_map

        spans: list[tuple[int, int, str, tuple[str, ...]]] = []
        self._document_spans(text, extension, spans)
        self._inline_spans(text, spans)
        self._unicode_spans(text, spans)
        spans = self._merge(spans)

        output: list[str] = []
        mechanics: dict[str, str] = {}
        details: dict[str, tuple[str, ...]] = {}
        cursor = 0
        for index, (start, end, mechanic, notes) in enumerate(spans, 1):
            marker = f"⟪NX_{index:04d}⟫"
            token_map[marker] = text[start:end]
            mechanics[marker] = mechanic
            details[marker] = tuple(dict.fromkeys((mechanic, *notes)))
            output.extend((text[cursor:start], marker))
            cursor = end
        output.append(text[cursor:])
        token_map.mechanics = mechanics
        token_map.mechanic_details = details
        return "".join(output), token_map

    def restore(self, translated_text: str, token_map: Mapping[str, str]) -> str:
        if not isinstance(translated_text, str):
            raise TypeError("restore() expects translated str")
        if not isinstance(token_map, Mapping):
            raise TypeError("token_map must be a mapping")
        markers = list(token_map)
        expected = sorted(markers, key=lambda key: int(key[5:-1]) if self.TOKEN_RE.fullmatch(key) else -1)
        found = self.TOKEN_RE.findall(translated_text)
        if found != expected or any(not self.TOKEN_RE.fullmatch(key) for key in markers):
            return self._fallback(token_map)
        restored = self.TOKEN_RE.sub(lambda match: token_map[match.group()], translated_text)
        if self.TOKEN_RE.search(restored):
            return self._fallback(token_map)
        return restored

    @staticmethod
    def _fallback(token_map: Mapping[str, str]) -> str:
        source = getattr(token_map, "original_source", None)
        if isinstance(source, str):
            return source
        raise ValueError("placeholder integrity check failed")

    def _document_spans(self, text: str, extension: str,
                        spans: list[tuple[int, int, str, tuple[str, ...]]]) -> None:
        section = ""
        offset = 0
        format_fields: list[str] = []
        document_mode = bool(re.search(r"(?im)^\s*\[[^]\r\n]+\]\s*$|^\s*Format\s*:", text))
        for line in text.splitlines(keepends=True):
            body = line.rstrip("\r\n")
            line_end = offset + len(body)
            section_match = self.SECTION_RE.fullmatch(body)
            if section_match:
                section = section_match.group(1).strip().casefold()
                self._add(spans, offset, line_end, "ass-section-boundary", "section-transition")
            elif self.HTML_COMMENT_RE.search(body) or self.ENCODED_HTML_COMMENT_RE.search(body):
                self._add(spans, offset, line_end, "ass-embedded-source-comment", "editor-or-exporter-metadata")
            elif document_mode and (section != "events" or self.FORMAT_RE.match(body)):
                if body.strip():
                    self._add(spans, offset, line_end, "ass-header-or-format-record", "non-dialogue-document-metadata")
                    if self.HEADER_KEY_RE.match(body):
                        spans[-1] = (*spans[-1][:3], ("catalogued-ass-header-key",))
                if self.FORMAT_RE.match(body):
                    value = body.split(":", 1)[1]
                    format_fields = [field.strip().casefold() for field in value.split(",")]
            elif self.HEADER_KEY_RE.match(body):
                self._add(spans, offset, line_end, "ass-header-key", "catalogued-technical-credit-line")
            elif not document_mode and not self.EVENT_RE.match(body):
                # Pattern catalogs often supply a single extracted line. Treat
                # only recognized metadata as header content; never classify an
                # arbitrary excerpt as a header just because it lacks [Events].
                section_fragment = re.search(r"\[(?:Script Info|V4\+? Styles|V4 Styles|Events)\]", body, re.I)
                if section_fragment:
                    self._add(spans, offset + section_fragment.start(), offset + section_fragment.end(),
                              "ass-section-boundary", "embedded-section-header")
            else:
                event = self.EVENT_RE.match(body)
                if event and event.group(1).casefold() == "comment":
                    self._add(spans, offset, line_end, "ass-comment-event", "non-rendered-comment-row")
                elif event:
                    comma_positions = [m.start() for m in re.finditer(",", body)]
                    text_index = next((i for i, name in enumerate(format_fields) if name == "text"), None)
                    if text_index is None:
                        text_index = 9  # ASS/SSA default Events format.
                    if len(comma_positions) >= text_index:
                        boundary = comma_positions[text_index - 1] + 1
                        self._add(spans, offset, offset + boundary,
                                  "ass-event-column-boundary", "layer-time-style-and-effect-columns")
                        self._dialogue_text_spans(text, offset + boundary, line_end, spans)
                    else:
                        # Damaged partial Dialogue rows: quarantine only the
                        # available structural prefix, not the entire caption.
                        boundary = comma_positions[-1] + 1 if comma_positions else event.end()
                        self._add(spans, offset, offset + boundary,
                                  "ass-partial-event-prefix", "recoverable-event-columns")
                        self._dialogue_text_spans(text, offset + boundary, line_end, spans)
                elif self.HEADER_KEY_RE.match(body):
                    self._add(spans, offset, line_end, "ass-header-key", "catalogued-technical-credit-line")
                elif body.lstrip().startswith(";"):
                    self._add(spans, offset, line_end, "ass-semicolon-comment", "non-rendered-script-comment")
            # Newlines remain in-order and are never allowed to fold event rows.
            if line.endswith("\r\n"):
                self._add(spans, line_end, line_end + 2, "ass-line-boundary", "crlf-record-terminator")
            elif line.endswith(("\n", "\r")):
                self._add(spans, line_end, line_end + 1, "ass-line-boundary", "record-terminator")
            offset += len(line)

    def _inline_spans(self, text: str,
                      spans: list[tuple[int, int, str, tuple[str, ...]]]) -> None:
        self._dialogue_text_spans(text, 0, len(text), spans)

    def _dialogue_text_spans(self, text: str, start: int, end: int,
                             spans: list[tuple[int, int, str, tuple[str, ...]]]) -> None:
        for match in self.BRACE_RE.finditer(text, start, end):
            block = match.group()
            body = block[1:-1]
            if not body:
                self._add(spans, *match.span(), "ass-empty-override-boundary", "empty-curly-structure")
                continue
            if re.fullmatch(r"=[0-9]+", body.strip()):
                self._add(spans, *match.span(), "ass-extradata-reference",
                          "aegisub-event-extradata-id")
                continue
            if self.MICRODVD_TAG_RE.fullmatch(block):
                self._add(spans, *match.span(), "ssa-microdvd-style-record", "legacy-style-directive")
                continue
            if self.FANSUB_COMMENT_RE.fullmatch(body):
                self._add(spans, *match.span(), "ass-fansub-comment-block",
                          "backslash-prefixed-editorial-comment")
                continue
            controls = self._scan_override(body)
            if controls:
                # Pure ASS override blocks become one reversible state boundary;
                # mixed blocks keep prose available and protect only commands.
                residue = list(body)
                for left, right, _, _ in controls:
                    residue[left:right] = [" "] * (right - left)
                has_words = bool(re.search(r"[^\W\d_]", "".join(residue), re.UNICODE))
                if not has_words:
                    family_notes = tuple("code-family:" + mechanic for _, _, mechanic, _ in controls)
                    self._add(spans, *match.span(), "ass-override-state-block",
                              "tag-order-and-state-transition", *family_notes)
                else:
                    self._add(spans, match.start(), match.start() + 1,
                              "ass-malformed-override-delimiter", "open-delimiter-isolated")
                    for left, right, mechanic, notes in controls:
                        self._add(spans, match.start() + 1 + left, match.start() + 1 + right, mechanic, *notes)
                    self._add(spans, match.end() - 1, match.end(),
                              "ass-malformed-override-delimiter", "close-delimiter-isolated")
            self._markup_spans(text, *match.span(), spans)

        # A dangling override opening is common in truncated samples. Scan the
        # physical text tail, but do not suppress the words between controls.
        for match in re.finditer(r"\{[^{}\r\n]*$", text[start:end]):
            absolute_start = start + match.start()
            body = match.group()[1:]
            controls = self._scan_override(body)
            self._add(spans, absolute_start, absolute_start + 1,
                      "ass-malformed-override-delimiter", "unclosed-block-delimiter")
            for left, right, mechanic, notes in controls:
                self._add(spans, absolute_start + 1 + left, absolute_start + 1 + right, mechanic, *notes)

        self._markup_spans(text, start, end, spans)
        # A legacy inline alignment is a complete control; slash-prefixed prose
        # is otherwise left untouched by the strict command parser.
        for match in self.INLINE_ESCAPE_RE.finditer(text, start, end):
            name = match.group()[-1]
            self._add(spans, *match.span(), {
                "N": "ass-forced-line-break", "n": "ass-wrap-dependent-line-break",
                "h": "ass-nonbreaking-space",
            }[name], "ASS-inline-line-layout-control")

    def _scan_override(self, body: str) -> list[tuple[int, int, str, tuple[str, ...]]]:
        output: list[tuple[int, int, str, tuple[str, ...]]] = []
        index = 0
        while index < len(body):
            slash = body.find("\\", index)
            if slash < 0:
                break
            if slash + 1 >= len(body):
                index = slash + 1
                continue
            if body[slash + 1] == "\\":
                output.append((slash, slash + 2, "ass-escaped-literal-backslash", ("doubled-escape",)))
                index = slash + 2
                continue
            # Isolated channel digits (for example ``{\\1}``) are malformed
            # short tags, not translatable dialogue. The valid ``\\1c`` form
            # continues through the normal longest-name matcher below.
            if body[slash + 1] in "1234" and (slash + 2 >= len(body)
                                               or not body[slash + 2].isalpha()):
                output.append((slash, slash + 2, "ass-malformed-override-atom",
                               ("digit-only-short-tag",)))
                index = slash + 2
                continue
            prefix = body[slash + 1:]
            known = sorted(self.TAG_NAMES, key=len, reverse=True)
            selected = None
            for candidate in known:
                if not prefix[:len(candidate)].casefold() == candidate.casefold():
                    continue
                suffix = prefix[len(candidate):]
                key_candidate = candidate.casefold()
                if key_candidate in {"fn", "r"}:
                    valid = True  # bare \\fn/\\r atoms are malformed/reset controls to preserve.
                elif key_candidate in {"c", "1c", "2c", "3c", "4c", "alpha", "apha", "alph", "aa"}:
                    valid = bool(suffix)  # family names / channel values are variable length.
                elif key_candidate in {item.casefold() for item in self.VENDOR_TAGS}:
                    valid = bool(re.match(r"(?:[+-]?\d|[A-Za-z][A-Za-z0-9_-]*|&|\(|$)", suffix))
                elif key_candidate in {"p", "q", "a", "an", "b", "i", "u", "s", "k", "kf", "ko", "kt"}:
                    valid = bool(re.match(r"[+-]?(?:\d|\.)|$", suffix))
                    if key_candidate == "i" and suffix.casefold().startswith("fscx"):
                        valid = bool(re.match(r"[+-]?(?:\d|\.)", suffix[4:]))
                    if key_candidate in {"q", "i"} and suffix.startswith("("):
                        valid = True
                    if key_candidate == "a" and suffix[:1] in {"&", "h", "H"}:
                        valid = True
                    if key_candidate in {"q", "i"} and suffix.casefold() == "o":
                        valid = True
                else:
                    valid = bool(re.match(r"[+-]?(?:\d|\.)|[A-Za-z][A-Za-z0-9_-]*|&|\(|$", suffix))
                    if key_candidate == "be" and suffix and suffix[0].isalpha():
                        valid = True
                if valid:
                    selected = (candidate, len(candidate))
                    break
            if selected is None:
                # Unknown words after a slash are intentionally not interpreted
                # as commands (for example, ``\\Please`` or ``\\were``).
                index = slash + 1
                continue
            letters, tag_length = selected
            key = letters.casefold()
            tag_start = slash
            value_start = slash + 1 + tag_length
            end, mechanic, note = self._consume_tag(key, body, value_start)
            if end <= tag_start:
                index = slash + 1
                continue
            output.append((tag_start, end, mechanic, (note,)))
            index = end
        return output

    def _consume_tag(self, key: str, body: str, start: int) -> tuple[int, str, str]:
        rest = body[start:]
        if key in {"n", "h"}:
            return start, "ass-unknown-override", "ambiguous-short-tag-left-translatable"
        if key == "fn":
            end = self._next_slash_or_block_end(body, start)
            return end, "ass-font-family", "font-family-name-kept-verbatim"
        if key == "r":
            end = self._next_slash_or_block_end(body, start)
            return end, "ass-style-reset", "style-reset-target-is-opaque"
        if key in {"pos", "move", "org", "clip", "iclip", "fad", "fade", "t"}:
            left = start
            while left < len(body) and body[left].isspace():
                left += 1
            if left < len(body) and body[left] == "(":
                close = self._balanced_close(body, left, "(", ")")
                if close is not None:
                    return close + 1, self._complex_mechanic(key), "coordinate-or-interpolation-group"
                end = self._next_slash_or_block_end(body, left)
                return end, self._complex_mechanic(key), "truncated-parenthesized-argument"
            return start, "ass-malformed-override-atom", "missing-parenthesized-argument"
        if key in {"c", "1c", "2c", "3c", "4c", "alpha", "apha", "alph", "aa", "1a", "2a", "3a", "4a"}:
            end = start
            # Tolerate observed H/&H, lowercase h, HTML-escaped ampersands,
            # alpha shorthand, and malformed alphanumeric color words.
            if rest.startswith("&amp;", 0, 5):
                end += 5
            if end < len(body) and body[end] == "&":
                end += 1
            if end < len(body) and body[end:end + 1].casefold() == "h":
                end += 1
            if end < len(body) and body[end] == "&":
                end += 1
            while end < len(body) and body[end] != "\\" and body[end] not in "{}\r\n":
                if body[end].isspace():
                    break
                end += 1
            if end == start:
                return start, "ass-malformed-color-or-alpha", "empty-channel-value"
            family = "alpha-channel" if key.endswith("a") or key in {"alpha", "apha", "alph", "aa"} else "color-channel"
            return end, "ass-" + family, "per-channel-color-or-transparency"
        if key == "a" and rest[:1].casefold() in {"&", "h"}:
            end = self._next_slash_or_block_end(body, start)
            return end, "ass-legacy-ssa-alpha-alias", "nonstandard-a-prefixed-alpha-channel"
        if key in {"b", "i", "u", "s", "k", "kf", "ko", "kt", "p", "q", "an", "a"}:
            if key in {"i", "q"} and rest.startswith("("):
                close = self._balanced_close(body, start, "(", ")")
                if close is not None:
                    family = "ass-italic-state" if key == "i" else "ass-line-wrap-policy"
                    return close + 1, family, "parenthesized-nonstandard-mode-preserved"
            if key == "q" and rest.casefold() == "o":
                return start + 1, "ass-line-wrap-policy", "catalogued-legacy-qo-atom"
            if key == "i" and rest.casefold() == "o":
                return start + 1, "ass-italic-state", "catalogued-legacy-io-atom"
            if key == "i" and rest.casefold().startswith("fscx"):
                number = self.NUMBER_RE.match(rest[4:])
                if number:
                    return start + 4 + number.end(), "ass-malformed-style-combination", "catalogued-italic-and-scale-with-missing-delimiter"
            number = self.NUMBER_RE.match(rest)
            if number:
                end = start + number.end()
                family = {
                    "b": "ass-bold-state", "i": "ass-italic-state", "u": "ass-underline-state",
                    "s": "ass-strikeout-state", "k": "ass-karaoke-duration", "kf": "ass-karaoke-fill-duration",
                    "ko": "ass-karaoke-outline-duration", "kt": "ass-karaoke-time-anchor",
                    "p": "ass-vector-drawing-mode", "q": "ass-line-wrap-policy",
                    "an": "ass-anchor-alignment", "a": "ass-legacy-ssa-alignment",
                }.get(key, "ass-inline-style-state")
                return end, family, "numeric-mode-or-duration"
            return start, "ass-malformed-override-atom", "missing-numeric-mode-or-duration"
        if key in {"fs", "fscx", "fscy", "fsp", "bord", "shad", "blur", "be",
                   "frx", "fry", "frz", "fr", "fax", "fay"} or key in {x.casefold() for x in self.VENDOR_TAGS}:
            number = self.NUMBER_RE.match(rest)
            if number:
                return start + number.end(), self._numeric_mechanic(key), "numeric-style-or-renderer-parameter"
            # A malformed named value such as ``\fspnan`` is code-shaped only
            # within an already anchored override block; quarantine that atom,
            # not the prose after it.
            atom = re.match(r"(?:[A-Za-z][A-Za-z0-9_-]*|[^\W\d_])", rest, re.UNICODE)
            if atom:
                return start + atom.end(), self._numeric_mechanic(key), "non-numeric-parameter-preserved-as-atom"
            return start, "ass-malformed-override-atom", "missing-numeric-parameter"
        # A known command with no argument is retained as an exact malformed atom.
        return start, "ass-malformed-override-atom", "bare-known-command"

    @staticmethod
    def _next_slash_or_block_end(text: str, start: int) -> int:
        slash = text.find("\\", start)
        return len(text) if slash < 0 else slash

    @staticmethod
    def _balanced_close(text: str, start: int, opening: str, closing: str) -> Optional[int]:
        depth = 0
        for index in range(start, len(text)):
            if text[index] == opening:
                depth += 1
            elif text[index] == closing:
                depth -= 1
                if depth == 0:
                    return index
        return None

    @staticmethod
    def _complex_mechanic(key: str) -> str:
        return {
            "pos": "ass-position-coordinate-pair", "move": "ass-motion-path-and-time-window",
            "org": "ass-rotation-origin", "clip": "ass-vector-or-rectangle-clip",
            "iclip": "ass-inverse-vector-or-rectangle-clip", "fad": "ass-two-point-fade-window",
            "fade": "ass-four-point-fade-curve", "t": "ass-animated-tag-interpolation",
        }[key]

    @staticmethod
    def _numeric_mechanic(key: str) -> str:
        if key in {"frx", "fry", "frz", "fr", "fax", "fay"}:
            return "ass-axis-rotation-or-shear"
        if key in {"fs", "fscx", "fscy", "fsp"}:
            return "ass-font-size-scale-or-spacing"
        if key in {"bord", "shad", "blur", "be"}:
            return "ass-outline-shadow-or-edge-blur"
        return "ass-vendor-renderer-extension"

    def _markup_spans(self, text: str, start: int, end: int,
                      spans: list[tuple[int, int, str, tuple[str, ...]]]) -> None:
        for match in self.HTML_TAG_RE.finditer(text, start, end):
            raw = match.group()
            self._add(spans, *match.span(), "ass-inline-markup-boundary",
                      "legacy-html-or-karaoke-markup", "closing" if raw.startswith("</") else "opening")
        for pattern, mechanic in ((self.HTML_COMMENT_RE, "ass-embedded-source-comment"),
                                  (self.ENCODED_HTML_COMMENT_RE, "ass-encoded-source-comment")):
            for match in pattern.finditer(text, start, end):
                self._add(spans, *match.span(), mechanic, "saved-from-url-editor-metadata")
        for match in self.OPEN_HTML_COMMENT_RE.finditer(text, start, end):
            self._add(spans, *match.span(), "ass-malformed-comment-delimiter", "truncated-saved-from-url-comment")

    def _unicode_spans(self, text: str, spans: list[tuple[int, int, str, tuple[str, ...]]]) -> None:
        for index, char in enumerate(text):
            category = unicodedata.category(char)
            if char in "\r\n":
                self._add(spans, index, index + 1, "ass-line-boundary", "physical-line-separator")
            elif category in {"Cc", "Cf", "Zl", "Zp"} and char not in "\t":
                self._add(spans, index, index + 1, "ass-unicode-control", f"unicode-{ord(char):04X}")
            elif char in "♪♫♬♩♭♮♯":
                self._add(spans, index, index + 1, "ass-music-editorial-glyph", "sdh-or-karaoke-symbol")

    @staticmethod
    def _add(spans: list[tuple[int, int, str, tuple[str, ...]]], start: int, end: int,
             mechanic: str, *notes: str) -> None:
        if end > start:
            spans.append((start, end, mechanic, tuple(notes)))

    @staticmethod
    def _merge(spans: list[tuple[int, int, str, tuple[str, ...]]]
               ) -> list[tuple[int, int, str, tuple[str, ...]]]:
        spans.sort(key=lambda item: (item[0], item[1]))
        out: list[tuple[int, int, str, tuple[str, ...]]] = []
        for start, end, mechanic, notes in spans:
            if not out or start >= out[-1][1]:
                out.append((start, end, mechanic, notes))
                continue
            old_start, old_end, old_mechanic, old_notes = out[-1]
            if start < old_end:
                merged_end = max(old_end, end)
                combined = tuple(dict.fromkeys((*old_notes, *notes)))
                # Prefer the outer document/override boundary when it exactly
                # encloses a more granular token; retain the tag mechanic when
                # spans overlap only because of a nested duplicate recognizer.
                if start <= old_start and end >= old_end:
                    chosen = mechanic
                else:
                    chosen = old_mechanic
                out[-1] = (old_start, merged_end, chosen, combined)
        return out


ENGINE = ASSProtectionEngine()


def protect(text: str, ext: str) -> tuple[str, AssTokenMap]:
    return ENGINE.protect(text, ext)


def restore(translated_text: str, token_map: Mapping[str, str]) -> str:
    return ENGINE.restore(translated_text, token_map)
