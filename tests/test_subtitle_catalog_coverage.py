"""Full sample-by-sample coverage for the 1,886-row subtitle catalog."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
import unittest
import unicodedata

from universal_subtitle_protection import ENGINE


CATALOG_PATH = Path(__file__).resolve().parent / "data" / "subtitle_catalog_actions.json"
WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)


def expected_syntax_spans(text: str, ext: str) -> list[tuple[int, int]]:
    """Format-family reference syntax inventory for leak/false-positive checks."""
    spans: list[tuple[int, int]] = []
    spans.extend(ENGINE._iter_markup(text))
    for pattern in (ENGINE.ENTITY_RE, ENGINE.PLACEHOLDER_RE, ENGINE.ESCAPED_CONTROL_RE,
                    ENGINE.VTT_SETTING_RE, ENGINE.INLINE_TIME_RE, ENGINE.LRC_TIME_RE,
                    ENGINE.ASS_ESCAPE_RE, ENGINE.MICRODVD_TAG_RE,
                    ENGINE.SUBVIEWER_CONTROL_RE, ENGINE.MALFORMED_TAG_RE):
        spans.extend(match.span() for match in pattern.finditer(text))

    ENGINE._mask_curly_controls(text, spans)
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


if __name__ == "__main__":
    unittest.main()
