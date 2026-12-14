"""Isolated, standard-library subtitle protection engine.

Public API:
    masked_text, token_map = ENGINE.protect(source_text, extension)
    restored_text = ENGINE.restore(translated_text, token_map)

Only visible dialogue is left unmasked. Syntax, timing, metadata, markup,
Unicode controls, cue layout and recognized cross-format escapes are replaced
with ordered ``⟪NX_0001⟫`` tokens. Invalid/reordered token output fails closed to
the original source text retained in ``TokenMap``. This module has no imports
from the NEXUS parser/pipeline and can be adopted behind an adapter later.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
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
                 extension: str, repairs: tuple[SyntaxRepair, ...] = (), **kwargs):
        super().__init__(*args, **kwargs)
        self.original_source = original_source
        self.normalized_source = normalized_source
        self.extension = extension
        self.repairs = repairs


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
    CURLY_RE = re.compile(r"\{[^{}\r\n]*\}")
    INLINE_TIME_RE = re.compile(r"<(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?>")
    LRC_TIME_RE = re.compile(r"\[(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]")
    ASS_ESCAPE_RE = re.compile(r"\\(?:N|n|h)")
    VTT_TIME_LINE_RE = re.compile(
        r"^\s*(?:\d{2}:)?\d{2}:\d{2}\.\d{3}\s*-->\s*"
        r"(?:\d{2}:)?\d{2}:\d{2}\.\d{3}(?:\s+[^\r\n]*)?\s*$", re.M)
    SRT_TIME_LINE_RE = re.compile(
        r"^\s*\d{2,}:\d{2}:\d{2}[,.]\d{1,3}\s*-->\s*"
        r"\d{2,}:\d{2}:\d{2}[,.]\d{1,3}(?:\s+[^\r\n]*)?\s*$", re.M)
    SBV_TIME_LINE_RE = re.compile(
        r"^\s*\d{1,2}:\d{2}:\d{2}\.\d{3}\s*,\s*"
        r"\d{1,2}:\d{2}:\d{2}\.\d{3}\s*$", re.M)
    MICRODVD_PREFIX_RE = re.compile(r"^\{\d+\}\{\d+\}", re.M)
    MICRODVD_TAG_RE = re.compile(r"\{(?:[yYcCsSfFoOpP]):[^{}\r\n]*\}")
    SUBVIEWER_CONTROL_RE = re.compile(r"\[(?:br|colf|delay|font)(?:[^\]\r\n]*)\]", re.I)
    COORDINATE_RE = re.compile(r"(?:^|\s)(?:X1|X2|Y1|Y2):\d+(?=\s|$)", re.I)
    XML_ROOT_RE = re.compile(r"^\ufeff?[ \t\r\n]*<(?:\w+:)?(?:tt|timedtext|sami)\b", re.I)
    VTT_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*WEBVTT(?:[ \t\r\n]|$)", re.I)
    ASS_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*\[(?:script\s+info|events)\]", re.I)
    SCC_HEADER_RE = re.compile(r"^\ufeff?[ \t\r\n]*Scenarist_SCC\s+V1\.0\b", re.I)
    DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)

    REPAIRS = (
        (re.compile(r"</\s+(i|b|u|s|font)\s*>", re.I),
         lambda m: "</" + m.group(1) + ">", "spaced-html-close"),
        (re.compile(r"(?<!\\)\{an([1-9])\}", re.I),
         lambda m: "{" + "\\" + "an" + m.group(1) + "}",
         "missing-ass-alignment-slash"),
        (re.compile(r"\{\\(an[1-9])(?=<\s*(?:i|b|u|s|font)\b)", re.I),
         lambda m: "{" + "\\" + m.group(1) + "}",
         "close-ass-before-inline-tag"),
    )

    _XML_TAG_START = re.compile(r"</?[A-Za-z][A-Za-z0-9_.:-]*\b")
    _STYLE_BLOCK_RE = re.compile(
        r"<(head|style|metadata|styling|layout)\b[^>]*>.*?</\1\s*>", re.I | re.S)
    _VTT_BLOCK_HEADER_RE = re.compile(r"^(?:NOTE|STYLE|REGION)(?:\s|$)", re.I)
    _SRT_CUE_NUMBER_RE = re.compile(r"^\s*\d+\s*$", re.M)
    _SCC_LINE_RE = re.compile(
        r"(?m)^\s*\d{2}:\d{2}:\d{2}[:;]\d{2}\s+(?:[0-9a-f]{4}\s*)+\s*$", re.I)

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

        output = []
        cursor = 0
        for number, (start, end) in enumerate(spans, 1):
            marker = f"⟪NX_{number:04d}⟫"
            token_map[marker] = normalized[start:end]
            output.extend((normalized[cursor:start], marker))
            cursor = end
        output.append(normalized[cursor:])
        return "".join(output), token_map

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
        if extension in (".mks", ".mkv", ".zip", ".scc", ".stl"):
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
        elif extension == ".vtt":
            self._webvtt_spans(text, spans)
        elif extension == ".sbv":
            for match in self.SBV_TIME_LINE_RE.finditer(text):
                add(match)
        elif extension in (".lrc", ".elrc"):
            self._lrc_spans(text, spans)
        elif extension == ".sub":
            self._sub_spans(text, spans)
        elif extension in (".scc", ".stl"):
            return [(0, len(text))]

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
        add_re(self.ENTITY_RE)
        add_re(self.CURLY_RE)
        add_re(self.INLINE_TIME_RE)
        add_re(self.LRC_TIME_RE)
        add_re(self.ASS_ESCAPE_RE)
        add_re(self.MICRODVD_TAG_RE)
        add_re(self.SUBVIEWER_CONTROL_RE)
        add_re(self._SCC_LINE_RE)

        # All physical line separators and invisible Unicode controls remain at
        # their original source positions through the translate/restore pass.
        for index, char in enumerate(text):
            category = unicodedata.category(char)
            if char in "\r\n" or (category in ("Cf", "Cc", "Zl", "Zp")
                                   and char not in "\t"):
                spans.append((index, index + 1))

        if any(ch in text for ch in "{}") and not self._balanced_curly(text):
            return None
        return spans

    def _iter_markup(self, text: str):
        index = 0
        while index < len(text):
            start = text.find("<", index)
            if start < 0:
                return
            if text.startswith("<!--", start):
                end = text.find("-->", start + 4)
                if end < 0:
                    return
                yield start, end + 3
                index = end + 3
                continue
            if not self._XML_TAG_START.match(text, start):
                index = start + 1
                continue
            quote = ""
            end = -1
            for pos in range(start + 1, len(text)):
                ch = text[pos]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in ("'", '"'):
                    quote = ch
                elif ch == ">":
                    end = pos
                    break
                elif ch == "<":
                    return
            if end < 0:
                return
            yield start, end + 1
            index = end + 1

    def _balanced_markup(self, text: str) -> bool:
        # Recognized tags are opaque regardless of HTML/XML dialect. Any likely
        # but unclosed tag fails closed; literal mathematics like x < 3 survives.
        for index, ch in enumerate(text):
            if ch != "<":
                continue
            if index + 1 >= len(text):
                continue
            if not (text[index + 1].isalpha() or text.startswith(("</", "<!--", "<?"), index)):
                continue
            if text.startswith("<!--", index):
                if text.find("-->", index + 4) < 0:
                    return False
                continue
            if text.startswith("<?", index):
                if text.find("?>", index + 2) < 0:
                    return False
                continue
            quote = ""
            found = False
            for pos in range(index + 1, len(text)):
                c = text[pos]
                if quote:
                    if c == quote:
                        quote = ""
                elif c in ("'", '"'):
                    quote = c
                elif c == ">":
                    found = True
                    break
                elif c == "<":
                    return False
            if not found:
                return False
        stack: list[str] = []
        void_tags = {"area", "base", "br", "col", "embed", "hr", "img", "input",
                     "link", "meta", "param", "source", "track", "wbr"}
        for start, end in self._iter_markup(text):
            raw = text[start:end]
            if raw.startswith(("<!--", "<?", "<!")):
                continue
            inner = raw[1:-1].strip()
            match = re.match(r"(/?)([A-Za-z][A-Za-z0-9_.:-]*)", inner)
            if not match:
                return False
            closing = bool(match.group(1))
            name = match.group(2).lower()
            if name.startswith("c."):
                name = "c"  # WebVTT <c.class> closes with </c>.
            rest = inner[match.end():].rstrip()
            self_closing = rest.endswith("/")
            if closing:
                if self_closing or not stack or stack[-1] != name:
                    return False
                stack.pop()
            elif not self_closing and name not in void_tags:
                stack.append(name)
        return not stack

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
        for match in re.finditer(r"(?im)^\s*\[(?:ar|ti|al|by|re|ve|length|id|offset):[^\]\r\n]*\].*$", text):
            spans.append(match.span())
        for match in self.LRC_TIME_RE.finditer(text):
            spans.append(match.span())
        for match in self.INLINE_TIME_RE.finditer(text):
            spans.append(match.span())

    def _sub_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        for match in self.MICRODVD_PREFIX_RE.finditer(text):
            spans.append((match.start(), match.end()))
        for match in self.SUBVIEWER_CONTROL_RE.finditer(text):
            spans.append(match.span())
        for match in re.finditer(r"(?im)^\[(?:INFORMATION|SUBTITLE)\]$", text):
            spans.append(match.span())
        for match in re.finditer(r"(?m)^\s*\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*,\s*\d{2}:\d{2}:\d{2}[.,]\d{2,3}\s*$", text):
            spans.append(match.span())

    def _ass_document_spans(self, text: str, spans: list[tuple[int, int]]) -> None:
        section = ""
        offset = 0
        for line in text.splitlines(keepends=True):
            content = line.rstrip("\r\n")
            section_match = re.match(r"^\s*\[([^]]+)\]", content)
            if section_match:
                section = section_match.group(1).strip().lower()
                spans.append((offset, offset + len(content)))
            elif section != "events" or not content.startswith("Dialogue:"):
                spans.append((offset, offset + len(content)))
            else:
                comma_count = 0
                cursor = 0
                while cursor < len(content) and comma_count < 9:
                    if content[cursor] == ",":
                        comma_count += 1
                    cursor += 1
                if comma_count < 9:
                    spans.append((offset, offset + len(content)))
                else:
                    spans.append((offset, offset + cursor))
            if line.endswith("\r\n"):
                spans.append((offset + len(line) - 2, offset + len(line)))
            elif line.endswith(("\r", "\n")):
                spans.append((offset + len(line) - 1, offset + len(line)))
            offset += len(line)

    @staticmethod
    def _merge_spans(spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
        normalized = sorted((max(0, start), max(0, end)) for start, end in spans if end > start)
        merged: list[list[int]] = []
        for start, end in normalized:
            if not merged or start > merged[-1][1]:
                merged.append([start, end])
            else:
                merged[-1][1] = max(merged[-1][1], end)
        return [(start, end) for start, end in merged]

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
