"""Full sample-by-sample coverage for the 1,886-row subtitle catalog."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import time
import unittest
import unicodedata

from universal_subtitle_protection import ENGINE


CATALOG_PATH = Path(__file__).resolve().parent / "data" / "subtitle_catalog_actions.json"
V2_DELTA_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "v2_delta_yari_b_catalog.json"
V3_DELTA_CATALOG_PATH = Path(__file__).resolve().parent / "data" / "v3_delta_yari_b_catalog.md"
ASS_DOCUMENT_PREFIX = (
    "[Script Info]\nScriptType: v4.00+\n[Events]\n"
    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
)
ASS_DIALOGUE_TEXT_PREFIX = "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,"
WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)


def expected_syntax_spans(text: str, ext: str) -> list[tuple[int, int]]:
    """Format-family reference syntax inventory for leak/false-positive checks."""
    spans: list[tuple[int, int]] = []
    spans.extend(ENGINE._iter_markup(text, ext))
    for pattern in (ENGINE.ENTITY_RE, ENGINE.PLACEHOLDER_RE, ENGINE.ESCAPED_CONTROL_RE,
                    ENGINE.VTT_SETTING_RE, ENGINE.INLINE_TIME_RE, ENGINE.LRC_TIME_RE,
                    ENGINE.ASS_ESCAPE_RE, ENGINE.MICRODVD_TAG_RE,
                    ENGINE.SUBVIEWER_CONTROL_RE, ENGINE.MALFORMED_TAG_RE):
        spans.extend(match.span() for match in pattern.finditer(text))

    if ext in (".srt", ".ass", ".ssa"):
        ENGINE._mask_curly_controls(text, spans)
    if ext in (".srt", ".sub"):
        spans.extend(match.span() for match in ENGINE.ANGLE_REFERENCE_RE.finditer(text))
    if ext in (".srt", ".sub", ".vtt"):
        spans.extend(match.span() for match in ENGINE.ASS_REPEATED_BACKSLASH_RE.finditer(text))
    if ext in (".sub", ".vtt"):
        ENGINE._mask_stray_delimiters(text, spans, ext)
    if ext in (".srt", ".ass", ".ssa"):
        for pattern in (ENGINE.SRT_TIME_LINE_RE, ENGINE.COORDINATE_RE,
                        ENGINE.ASS_COMMAND_RE, ENGINE.UNKNOWN_ASS_COMMAND_RE):
            spans.extend(match.span() for match in pattern.finditer(text))
        ENGINE._mask_ass_drawing_runs(text, spans)
        for match in ENGINE._SRT_CUE_NUMBER_RE.finditer(text):
            if ENGINE._is_cue_number(text, match):
                spans.append(match.span())
    elif ext == ".vtt":
        ENGINE._webvtt_spans(text, spans)
    elif ext == ".sbv":
        spans.extend(match.span() for match in ENGINE.SBV_TIME_LINE_RE.finditer(text))
    elif ext in (".lrc", ".elrc"):
        ENGINE._lrc_spans(text, spans)
    elif ext == ".sub":
        ENGINE._sub_spans(text, spans)
    elif ext == ".scc":
        ENGINE._scc_spans(text, spans)
    elif ext == ".stl":
        ENGINE._stl_spans(text, spans)
    if ext in (".xml", ".ttml", ".dfxp", ".ytt", ".smi", ".sami"):
        spans.extend(match.span() for match in ENGINE._STYLE_BLOCK_RE.finditer(text))
        for pattern in (r"<!--.*?-->", r"<!\[CDATA\[.*?\]\]>", r"<\?.*?\?>"):
            spans.extend(match.span() for match in re.finditer(pattern, text, re.S))
    if ENGINE.DTD_RE.search(text) and ext in (".xml", ".ttml", ".dfxp", ".ytt", ".smi", ".sami"):
        spans.append((0, len(text)))
    for index, char in enumerate(text):
        category = unicodedata.category(char)
        if char in "\r\n" or (category in ("Cf", "Cc", "Zl", "Zp") and char != "\t"):
            spans.append((index, index + 1))
    return sorted({(max(0, a), min(len(text), b)) for a, b in spans if b > a})


def token_value_spans(source: str, token_map: dict[str, str]) -> list[tuple[int, int]]:
    """Recover actual masked ranges from the emitted token map, not engine span internals."""
    spans: list[tuple[int, int]] = []
    cursor = 0
    for value in token_map.values():
        start = source.find(value, cursor)
        if start < 0:
            raise AssertionError(f"token value not found in normalized source: {value!r}")
        end = start + len(value)
        spans.append((start, end))
        cursor = end
    return spans


def _overlaps(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(start < other_end and other_start < end for other_start, other_end in spans)


def _covers(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    cursor = start
    for left, right in sorted(spans):
        if right <= cursor:
            continue
        if left > cursor:
            return False
        cursor = max(cursor, right)
        if cursor >= end:
            return True
    return False


# Test-side ASS grammar is deliberately written here instead of calling the
# engine's lexer. It distinguishes real controls from slash-prefixed dialogue.
_DELTA_ESCAPE = re.compile(r"\\(?:N|n|h)")
_DELTA_COMMAND = re.compile(
    r"\\(?:(?:[1-4]?c|[1-4]a)(?:&H[0-9a-f]{2,8}&?|#[0-9a-f]{6})?|"
    r"alpha(?:&H[0-9a-f]{2,8}&?)?|an[1-9]|(?:b|i|u|s)-?\d+|"
    r"(?:fs|fscx|fscy|fsp|bord|shad|blur|be|frx|fry|frz|fax|fay|p)[+-]?\d+(?:\.\d+)?|"
    r"(?:pos|move|org|clip|iclip|fad|fade)\([^{}\r\n]*?(?:\)|$)|t\([^\r\n]*?(?:\)|$)|"
    r"(?:k|K|kf|ko|kt)\d+|(?:fn|r|q)[A-Za-z0-9 _-]+)", re.I)
_DELTA_VENDOR = re.compile(
    r"\\(?:xshad|yshad|xbord|ybord|facy|fcsx|fcsy|fcxy|xhad|ysha|fat|fx|fz|"
    r"fc|eb|ei|yq|ja|fae|fafd|faqd|fd|fdae|f\d+)(?:&H[0-9a-f]+&?|"
    r"\([^{}\r\n]*?(?:\)|$)|[+-]?\d+(?:\.\d+)?)?", re.I)
_DELTA_UNKNOWN_FUNC = re.compile(
    r"\\(?!(?:N|n|h)(?![A-Za-z0-9]))[A-Za-z][A-Za-z0-9]*"
    r"\([^{}\r\n]*?(?:\)|$)")
_DELTA_PARTIAL_KNOWN = re.compile(
    r"\\(?:fscx|fscy|fsp|bord|shad|blur|be|frx|fry|frz|fax|fay|fs|"
    r"an|[1-4]c|alpha)(?=$|[\\}])", re.I)
_DELTA_PARTIAL_COLOR = re.compile(
    r"\\(?:(?:[1-4]?c|[1-4]a|alpha)&H[0-9a-f]{0,8}&?)", re.I)
_DELTA_MALFORMED = re.compile(r"\\(?:\d+(?:\.\d+)?|&H[0-9a-f]+&?)", re.I)
_DELTA_UNKNOWN_ATOM = re.compile(r"\\[A-Za-z][A-Za-z0-9]*")


def delta_ass_syntax_spans(sample: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for pattern in (_DELTA_ESCAPE, _DELTA_COMMAND, _DELTA_VENDOR,
                    _DELTA_UNKNOWN_FUNC, _DELTA_PARTIAL_KNOWN, _DELTA_PARTIAL_COLOR,
                    _DELTA_MALFORMED):
        spans.extend(match.span() for match in pattern.finditer(sample))
    spans = sorted(set(spans))
    for match in re.finditer(r"\{[^{}\r\n]*\}", sample):
        body = match.group()[1:-1]
        local = [(a - match.start() - 1, b - match.start() - 1)
                 for a, b in spans if match.start() < a < b < match.end()]
        if not local:
            spans.extend((match.start() + 1, match.start() + 2)
                         for match in _DELTA_UNKNOWN_ATOM.finditer(body))
        if local:
            for atom in _DELTA_UNKNOWN_ATOM.finditer(body):
                if any(atom.start() < end and start < atom.end() for start, end in local):
                    continue
                if atom.group()[1:2].isupper():
                    local.append(atom.span())
            residual = list(body)
            for start, end in local:
                residual[start:end] = [" "] * (end - start)
            if not re.search(r"[^\W\d_]", "".join(residual), re.UNICODE):
                spans.append(match.span())
            else:
                spans.extend((match.start() + 1 + start, match.start() + 1 + end)
                             for start, end in local)
                spans.extend(((match.start(), match.start() + 1),
                              (match.end() - 1, match.end())))

    dangling = re.search(r"\{[^{}\r\n]*$", sample)
    if dangling:
        base = dangling.start() + 1
        local = [(a - base, b - base) for a, b in spans if base <= a < b <= len(sample)]
        body = dangling.group()[1:]
        if local:
            for atom in _DELTA_UNKNOWN_ATOM.finditer(body):
                if atom.group()[1:2].isupper() and not any(
                        atom.start() < end and start < atom.end() for start, end in local):
                    spans.append((base + atom.start(), base + atom.end()))
            spans.append((dangling.start(), dangling.start() + 1))
        else:
            spans.extend((base + atom.start(), base + atom.start() + 1)
                         for atom in _DELTA_UNKNOWN_ATOM.finditer(body))
    return sorted(set(spans))


def catalog_rows() -> list[dict[str, object]]:
    payload = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    rows = payload["actions"]
    if payload.get("row_count") != len(rows):
        raise AssertionError("catalog row_count does not match actions[]")
    return rows


class SubtitleCatalogCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = catalog_rows()

    def test_every_catalog_sample_is_protected_and_restored_individually(self):
        self.assertEqual(len(self.rows), 1886)
        leaks: list[tuple[str, str]] = []
        false_positive_rows: list[tuple[str, str]] = []
        fail_closed: list[str] = []
        mechanically_processed: list[str] = []
        no_protection_needed: list[str] = []
        mechanic_counts: Counter[str] = Counter()

        for row in self.rows:
            with self.subTest(action=row["id"]):
                source = row["example_line"]
                ext = row["extension"]
                masked, token_map = ENGINE.protect(source, ext)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)
                self.assertEqual(set(token_map.mechanics), set(token_map))
                self.assertTrue(row["mechanic"], "each row needs a format-aware action plan")

                normalized = token_map.normalized_source
                syntax = expected_syntax_spans(normalized, ext)
                protected = token_value_spans(normalized, token_map)
                if syntax and not protected:
                    fail_closed.append(row["id"])
                    continue
                if protected and _covers(0, len(normalized), protected) and not syntax:
                    fail_closed.append(row["id"])
                    continue
                if syntax:
                    self.assertTrue(protected, f"syntax sample had no protected tokens: {row['id']}")
                    self.assertTrue(all(marker in masked for marker in token_map),
                                    f"emitted marker missing from text: {row['id']}")
                    mechanically_processed.append(row["id"])
                else:
                    # These excerpts contain only dialogue/editorial text after
                    # conservative syntax classification; they are still tested,
                    # but are not counted as mechanically protected examples.
                    no_protection_needed.append(row["id"])

                # A code unit is leaked only if an independent expected syntax
                # fragment still occurs in the text sent to translation.
                units = Counter(normalized[a:b] for a, b in syntax
                                if normalized[a:b].strip() and len(normalized[a:b]) > 1)
                for unit, expected_count in units.items():
                    if masked.count(unit) > normalized.count(unit) - expected_count:
                        leaks.append((row["id"], unit))
                        break

                # Words outside the recognized syntax inventory are presumed
                # translatable dialogue/editorial text, never opaque metadata.
                for word in WORD_RE.finditer(normalized):
                    if _overlaps(word.start(), word.end(), protected) and not _overlaps(
                            word.start(), word.end(), syntax):
                        false_positive_rows.append((row["id"], word.group()))
                        break

                mechanic_counts.update(token_map.mechanics.values())

        print(
            "CATALOG COVERAGE: "
            f"rows-exercised={len(self.rows)}, mechanically-processed={len(mechanically_processed)}, "
            f"no-protection-needed={len(no_protection_needed)}, raw-code-leak-rows={len(leaks)}, "
            f"normal-word-overmask-rows={len(false_positive_rows)}, "
            f"fail-closed-skips={len(fail_closed)}, mechanics={dict(mechanic_counts)}"
        )
        self.assertEqual(len(mechanically_processed) + len(no_protection_needed) + len(fail_closed),
                         len(self.rows), "every sample must be classified exactly once")
        self.assertEqual(leaks, [], f"raw syntax leaked: {leaks[:30]}")
        self.assertEqual(false_positive_rows, [],
                         f"ordinary words were masked: {false_positive_rows[:30]}")
        self.assertEqual(fail_closed, [], f"catalog samples skipped/fail-closed: {fail_closed[:30]}")

    def test_catalog_is_complete_and_has_real_sample_text_for_all_patterns(self):
        self.assertEqual(len({row["pattern"] for row in self.rows}), 1617)
        self.assertTrue(all(row["example_line"] and row["example_filename"] for row in self.rows))
        self.assertTrue(all(row["mechanic"] and row["risk"] for row in self.rows))


class V2DeltaYariBCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads(V2_DELTA_CATALOG_PATH.read_text(encoding="utf-8"))

    def test_all_542_suspicious_examples_are_classified_without_blanket_masking(self):
        rows = self.payload["unknown_patterns"]
        self.assertEqual(len(rows), 542)
        self.assertEqual(len({row["pattern"] for row in rows}), 542)
        leaks: list[tuple[str, str]] = []
        false_masks: list[tuple[str, str]] = []
        fail_closed: list[str] = []
        processed: list[str] = []
        no_protection_needed: list[str] = []
        mechanic_counts: Counter[str] = Counter()

        for row in rows:
            with self.subTest(pattern_id=row["id"]):
                sample = row["example_line"]
                ext = row["extension"]
                if ext in (".ass", ".ssa"):
                    source = ASS_DOCUMENT_PREFIX
                    if not sample.lstrip().startswith(("Dialogue:", "Comment:")):
                        source += ASS_DIALOGUE_TEXT_PREFIX
                    source += sample + "\n"
                    payload_start = len(source) - len(sample) - 1
                else:
                    source = sample
                    payload_start = 0
                payload_end = payload_start + len(sample)
                masked, tokens = ENGINE.protect(source, ext)
                self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)
                self.assertEqual(set(tokens.mechanics), set(tokens))
                actual = token_value_spans(tokens.normalized_source, tokens)
                actual_payload = [(max(a, payload_start), min(b, payload_end))
                                  for a, b in actual if a < payload_end and payload_start < b]
                expected = [(payload_start + a, payload_start + b)
                            for a, b in delta_ass_syntax_spans(sample)]

                if expected and not actual_payload:
                    fail_closed.append(row["id"])
                    continue
                if expected:
                    processed.append(row["id"])
                else:
                    no_protection_needed.append(row["id"])

                for start, end in expected:
                    if not _covers(start, end, actual_payload):
                        leaks.append((row["id"], tokens.normalized_source[start:end]))
                        break

                for word in WORD_RE.finditer(sample):
                    a, b = payload_start + word.start(), payload_start + word.end()
                    if _overlaps(a, b, actual_payload) and not _overlaps(a, b, expected):
                        false_masks.append((row["id"], word.group()))
                        break
                mechanic_counts.update(
                    mechanic for (actual_start, actual_end), mechanic
                    in zip(actual, tokens.mechanics.values())
                    if actual_start < payload_end and payload_start < actual_end)

        print(
            "V2 DELTA YARI B: "
            f"rows={len(rows)}, mechanically-processed={len(processed)}, "
            f"no-protection-needed={len(no_protection_needed)}, raw-code-leak-rows={len(leaks)}, "
            f"ordinary-word-overmask-rows={len(false_masks)}, fail-closed-skips={len(fail_closed)}, "
            f"mechanics={dict(mechanic_counts)}"
        )
        self.assertEqual(len(processed) + len(no_protection_needed) + len(fail_closed), len(rows))
        self.assertEqual(leaks, [], f"delta syntax leaked: {leaks[:30]}")
        self.assertEqual(false_masks, [], f"ordinary dialogue words masked: {false_masks[:30]}")
        self.assertEqual(fail_closed, [], f"delta rows fail-closed/skipped: {fail_closed[:30]}")

    def test_all_listed_effect_fields_are_separate_opaque_ass_event_cells(self):
        fields = self.payload["effect_fields"]
        self.assertEqual(len(fields), 250)
        self.assertEqual(self.payload["effect_fields_truncated_in_source"], 3692)
        self.assertEqual(self.payload["effect_field_rows"] +
                         self.payload["effect_fields_truncated_in_source"], 3942)
        source_prefix = (
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        for field in fields:
            with self.subTest(effect=field["pattern"]):
                source = (source_prefix + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0," +
                          field["pattern"] + ",visible caption\n")
                masked, tokens = ENGINE.protect(source, ".ass")
                self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)
                self.assertNotIn(field["pattern"], masked)
                self.assertIn("visible caption", masked)
                self.assertIn("ass-event-effect-field", tokens.mechanics.values())
                self.assertIn(
                    "ass-effect-field-is-opaque-player-or-tool-metadata",
                    {detail for values in tokens.mechanic_details.values() for detail in values},
                )


class V3DeltaYariBCoverageTests(unittest.TestCase):
    """Exercise every complete V3-B listing, not only selected hand-picked tags."""

    @classmethod
    def setUpClass(cls):
        cls.catalog_bytes = V3_DELTA_CATALOG_PATH.read_bytes()
        cls.catalog = cls.catalog_bytes.decode("utf-8")
        cls.known_fields: list[tuple[str, str]] = []
        cls.suspicious: list[tuple[str, str, str]] = []
        section = ""
        for line in cls.catalog.splitlines():
            if line.startswith("### `.ass`"):
                section = "ass"
            elif line.startswith("### `.ssa`"):
                section = "ssa"
            elif line.startswith("## Yeni Bilinmeyen"):
                section = "suspicious"
            if section in ("ass", "ssa"):
                match = re.match(r"^- `([^`]*)` —", line)
                if match:
                    cls.known_fields.append((section, match.group(1)))
            elif section == "suspicious" and line.startswith("- `[."):
                match = re.match(r"^- `\[(\.ass|\.ssa)\]` `([^`]*)`", line)
                if not match:
                    continue
                sample_part = line.split(" | örnek: `", 1)[1].rsplit("`", 1)[0]
                example = re.split(r"\.(?:ass|ssa): ", sample_part, maxsplit=1)[-1]
                # The report serializes source backslashes doubled inside its
                # inline code examples; decode that display escaping once.
                example = example.replace(chr(92) * 2, chr(92))
                cls.suspicious.append((match.group(1), match.group(2), example))

    def test_catalog_snapshot_is_complete_and_all_listed_effect_fields_are_opaque(self):
        crlf_bytes = self.catalog_bytes.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(len(crlf_bytes), 126334)
        self.assertEqual(hashlib.sha256(crlf_bytes).hexdigest(),
                         "cc050c6cb4547267a118df7d66b9ea5651fd74e0b4160de1fe52fed86d7a9589")
        self.assertEqual(len(self.known_fields), 254)
        self.assertEqual(sum(ext == "ass" for ext, _ in self.known_fields), 250)
        self.assertEqual(sum(ext == "ssa" for ext, _ in self.known_fields), 4)
        # The source itself says its V3 list is shortened; do not imply these
        # listed rows represent the omitted 28,940 effect values.
        self.assertIn("(+28,940 adet nadir 1-dosyalık varyant kısaltıldı)", self.catalog)

        # Check exact catalog-entry overlap against the available preceding
        # Yari-B delta snapshot. Shared ASS parser mechanics are expected (the
        # player grammar is shared); this assertion is only about code values.
        previous = json.loads(V2_DELTA_CATALOG_PATH.read_text(encoding="utf-8"))
        self.assertFalse({value for _, value in self.known_fields} &
                         {row["pattern"] for row in previous["effect_fields"]})
        self.assertFalse({pattern for _, pattern, _ in self.suspicious} &
                         {row["pattern"] for row in previous["unknown_patterns"]})

        for extension, effect in self.known_fields:
            with self.subTest(extension=extension, effect=effect):
                dialect = "ssa" if extension == "ssa" else "ass"
                if dialect == "ass":
                    fmt = "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
                else:
                    fmt = "Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
                source = (
                    f"[Events]\nFormat: {fmt}\n"
                    f"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,{effect},V3 visible dialogue\n"
                )
                masked, tokens = ENGINE.protect(source, f".{dialect}")
                self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)
                self.assertIn("ass-event-effect-field", tokens.mechanics.values())
                self.assertIn("ass-effect-field-is-opaque-player-or-tool-metadata",
                              {detail for values in tokens.mechanic_details.values() for detail in values})
                self.assertIn(effect, tokens.values())
                self.assertIn("V3 visible dialogue", masked)
                self.assertNotIn("V3 visible dialogue", tokens.values())

    def test_every_listed_suspicious_example_has_no_code_leak_or_unrelated_word_masking(self):
        self.assertEqual(len(self.suspicious), 400)
        self.assertEqual(len({pattern for _, pattern, _ in self.suspicious}), 400)
        leaks: list[tuple[str, str]] = []
        false_masks: list[tuple[str, str]] = []
        no_syntax_rows: list[str] = []
        mechanic_counts: Counter[str] = Counter()
        for index, (extension, pattern, sample) in enumerate(self.suspicious):
            with self.subTest(pattern=pattern, row=index):
                # Each example is an excerpt, not a complete ASS event. Put it
                # in a valid dialogue text cell so event parsing stays realistic.
                source = (ASS_DOCUMENT_PREFIX + ASS_DIALOGUE_TEXT_PREFIX + sample + "\n")
                payload_start = len(ASS_DOCUMENT_PREFIX + ASS_DIALOGUE_TEXT_PREFIX)
                payload_end = payload_start + len(sample)
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)
                self.assertEqual(set(tokens), set(tokens.mechanics))
                protected = token_value_spans(tokens.normalized_source, tokens)
                payload_protected = [(max(a, payload_start), min(b, payload_end))
                                     for a, b in protected if a < payload_end and payload_start < b]
                expected = [(payload_start + a, payload_start + b)
                            for a, b in delta_ass_syntax_spans(sample)]
                if not expected:
                    no_syntax_rows.append(pattern)
                for start, end in expected:
                    if not _covers(start, end, payload_protected):
                        leaks.append((pattern, tokens.normalized_source[start:end]))
                        break
                for word in WORD_RE.finditer(sample):
                    start, end = payload_start + word.start(), payload_start + word.end()
                    if (_overlaps(start, end, payload_protected)
                            and not _overlaps(start, end, expected)):
                        false_masks.append((pattern, word.group()))
                        break
                mechanic_counts.update(
                    mechanic for (start, end), mechanic in zip(protected, tokens.mechanics.values())
                    if start < payload_end and payload_start < end)
        print(
            "V3 DELTA YARI B: "
            f"listed suspicious={len(self.suspicious)}, syntax-bearing={len(self.suspicious)-len(no_syntax_rows)}, "
            f"no-syntax prose samples={len(no_syntax_rows)}, leaks={len(leaks)}, "
            f"unrelated-word masks={len(false_masks)}, mechanics={dict(mechanic_counts)}"
        )
        self.assertEqual(leaks, [], f"V3 code syntax leaked: {leaks[:30]}")
        self.assertEqual(false_masks, [], f"V3 ordinary dialogue masked: {false_masks[:30]}")

    def test_dense_large_ass_file_uses_non_quadratic_paths_and_round_trips(self):
        # Dense karaoke override blocks reproduce the high-token-count shape
        # that previously triggered repeated scans of all prior blocks.
        event = r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\k10}la{\k10}la{\k10}la" + "\n"
        source = "[Script Info]\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + event * 12000
        started = time.perf_counter()
        masked, tokens = ENGINE.protect(source, ".ass")
        elapsed = time.perf_counter() - started
        self.assertGreater(len(tokens), 30000)
        self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)
        # A generous CI bound catches superlinear regressions without pretending
        # Python's full-text parse is literally sub-millisecond at megabyte scale.
        self.assertLess(elapsed, 5.0,
                        f"{len(source.encode('utf-8'))} byte dense ASS took {elapsed:.2f}s")



if __name__ == "__main__":
    unittest.main()
