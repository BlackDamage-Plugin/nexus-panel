"""Tests for V2-A ASS/SSA syntax protection and catalog-level coverage."""
from __future__ import annotations

import json
from pathlib import Path
import re
import unittest

from ass_protection_engine import ASSProtectionEngine, protect, restore


ROOT = Path(__file__).resolve().parent
CATALOG = ROOT / "data" / "v2_delta_yari_a_catalog.json"


def mechanic_labels(token_map):
    labels = set(token_map.mechanics.values())
    for details in token_map.mechanic_details.values():
        labels.update(item.removeprefix("code-family:") for item in details
                      if item.startswith("code-family:"))
    return labels


class ASSProtectionEngineTests(unittest.TestCase):
    def test_public_api_uses_sequential_tokens_and_preserves_translation_slots(self):
        source = (
            "[Script Info]\nTitle: example\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\an8\pos(10,20)}Hello\Nworld"
        )
        masked, token_map = protect(source, "ass")
        self.assertIn("Hello", masked)
        self.assertIn("world", masked)
        self.assertNotIn(r"{\an8\pos(10,20)}", masked)
        self.assertEqual(list(token_map), [f"⟪NX_{i:04d}⟫" for i in range(1, len(token_map) + 1)])
        self.assertIn("ass-anchor-alignment", mechanic_labels(token_map))
        self.assertIn("ass-position-coordinate-pair", mechanic_labels(token_map))
        self.assertIn("ass-forced-line-break", token_map.mechanics.values())
        translated = masked.replace("Hello", "Merhaba").replace("world", "dünya")
        self.assertIn("Merhaba", restore(translated, token_map))
        self.assertIn("dünya", restore(translated, token_map))

    def test_ass_and_ssa_have_family_specific_mappings_and_document_boundaries(self):
        engine = ASSProtectionEngine()
        for extension in (".ass", ".ssa"):
            with self.subTest(extension=extension):
                source = "[Script Info]\nTitle: preserved\n[Events]\nDialogue: 0,0,0,Default,,0,0,0,,{\\a6}Text"
                masked, token_map = engine.protect(source, extension)
                self.assertIn("ass-section-boundary", token_map.mechanics.values())
                self.assertIn("ass-header-or-format-record", token_map.mechanics.values())
                self.assertIn("ass-legacy-ssa-alignment", mechanic_labels(token_map))
                self.assertIn("Text", masked)
                self.assertEqual(engine.restore(masked, token_map), source)

    def test_karaoke_drawing_transform_clip_and_style_families_are_distinct(self):
        source = r"{\k24\kf12\ko8\kt100\p1}m 0 0 l 20 20{\p0}{\t(0,500,\frz45)\iclip(0,0,10,10)}"
        masked, token_map = protect(source, ".ass")
        families = set(token_map.mechanics.values())
        for family in (
            "ass-karaoke-duration", "ass-karaoke-fill-duration",
            "ass-karaoke-outline-duration", "ass-karaoke-time-anchor",
            "ass-vector-drawing-mode", "ass-animated-tag-interpolation",
            "ass-inverse-vector-or-rectangle-clip",
        ):
            # Entire well-formed override blocks are protected as ordered state
            # snapshots; detailed family labels remain available in the notes.
            self.assertTrue(any("code-family:" + family in details for details in token_map.mechanic_details.values()),
                            (family, families, token_map.mechanic_details))
        self.assertEqual(restore(masked, token_map), source)

    def test_empty_font_tag_spaced_html_close_and_fansub_comments_are_protected(self):
        cases = (
            (r"visible {\fn} text", "ass-font-family", r"{\fn}"),
            ("visible </ i> text", "ass-inline-markup-boundary", "</ i>"),
            (r"visible {\Yes?} text", "ass-fansub-comment-block", r"{\Yes?}"),
            (r"visible {\For this one...} text", "ass-fansub-comment-block",
             r"{\For this one...}"),
        )
        for source, expected_family, syntax in cases:
            with self.subTest(syntax=syntax):
                masked, token_map = protect(source, ".ass")
                self.assertNotIn(syntax, masked)
                self.assertIn("visible", masked)
                self.assertIn("text", masked)
                self.assertIn(expected_family, mechanic_labels(token_map))
                self.assertEqual(restore(masked, token_map), source)

    def test_bare_style_reset_extradata_and_short_tag_are_protected(self):
        cases = (
            (r"spoken {\r} words", "ass-style-reset", r"{\r}"),
            ("spoken {=0} words", "ass-extradata-reference", "{=0}"),
            (r"spoken {\1} words", "ass-malformed-override-atom", r"{\1}"),
        )
        for source, expected_family, syntax in cases:
            with self.subTest(syntax=syntax):
                masked, token_map = protect(source, ".ass")
                self.assertNotIn(syntax, masked, "malformed/control syntax leaked into translatable text")
                self.assertIn("spoken", masked)
                self.assertIn("words", masked)
                self.assertIn(expected_family, mechanic_labels(token_map))
                self.assertEqual(restore(masked, token_map), source)

    def test_v2a_legacy_alpha_aliases_and_nonstandard_rotation_atoms_are_specific(self):
        cases = (
            (r"{\aa&H50&}", "ass-alpha-channel"),
            (r"{\a&bb&}", "ass-legacy-ssa-alpha-alias"),
            (r"{\frz.5}", "ass-axis-rotation-or-shear"),
            (r"{\fr.5}", "ass-axis-rotation-or-shear"),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                masked, token_map = protect(source, ".ass")
                self.assertIn(expected, mechanic_labels(token_map))
                self.assertEqual(restore(masked, token_map), source)

    def test_header_keys_comments_unicode_and_empty_blocks_are_isolated(self):
        samples = (
            ("Original Karaoke: timing source", ".ass", "ass-header-key"),
            ("<!-- saved from url=(0068)https:", ".ass", "ass-malformed-comment-delimiter"),
            ("、VideoPadはこちらからダウンロードいただけます： http://w", ".ass", None),
            ("{}", ".ass", "ass-empty-override-boundary"),
            ("Caption\u200f text", ".ssa", "ass-unicode-control"),
        )
        for source, extension, expected in samples:
            with self.subTest(source=source):
                masked, token_map = protect(source, extension)
                if expected is None:
                    self.assertEqual(masked, source, "ordinary Japanese credit prose must stay translatable")
                    self.assertEqual(token_map, {})
                else:
                    self.assertIn(expected, token_map.mechanics.values())
                    self.assertEqual(restore(masked, token_map), source)

    def test_comment_events_and_microdvd_style_records_are_not_dialogue(self):
        samples = (
            ("[Events]\nComment: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,hidden", "ass-comment-event"),
            ("{s:p2}visible", "ssa-microdvd-style-record"),
            (r"{\q2}slash prose / please", "ass-line-wrap-policy"),
        )
        for source, expected in samples:
            with self.subTest(source=source):
                masked, token_map = protect(source, ".ssa")
                self.assertIn(expected, mechanic_labels(token_map))
                self.assertEqual(restore(masked, token_map), source)

    def test_placeholder_integrity_failure_restores_the_original_source(self):
        source = r"{\an8}Hello"
        masked, token_map = protect(source, ".ass")
        damaged = masked.replace("⟪NX_0001⟫", "")
        self.assertEqual(restore(damaged, token_map), source)


class YariACatalogCoverageTests(unittest.TestCase):
    @staticmethod
    def _probe_for_override_pattern(pattern: str) -> str:
        match = re.match(r"\\([1-4]?[A-Za-z]+)", pattern)
        if not match:
            raise AssertionError(f"ASS catalog pattern lacks a tag prefix: {pattern!r}")
        raw_name = match.group(1).casefold()
        names = sorted(ASSProtectionEngine.TAG_NAMES, key=len, reverse=True)
        name = next((candidate.casefold() for candidate in names
                     if raw_name.startswith(candidate.casefold())), None)
        if name is None:
            raise AssertionError(f"ASS catalog tag is not assigned a code family: {pattern!r}")
        arguments = {
            "pos": "(10,20)", "org": "(10,20)", "move": "(0,0,10,10)",
            "clip": "(0,0,10,10)", "iclip": "(0,0,10,10)",
            "fad": "(100,200)", "fade": "(0,100,200,255,0,100,200)",
            "t": "(0,100,\\fs20)", "fn": "Arial", "r": "Default",
            "alpha": "&HFF&", "apha": "&HFF&", "alph": "&HFF&",
            "c": "&HFFFFFF&", "1c": "&HFFFFFF&", "2c": "&HFFFFFF&",
            "3c": "&HFFFFFF&", "4c": "&HFFFFFF&",
            "1a": "&HFF&", "2a": "&HFF&", "3a": "&HFF&", "4a": "&HFF&",
        }
        argument = arguments.get(name, "1")
        return "{" + "\\" + name + argument + "}"

    @classmethod
    def setUpClass(cls):
        payload = json.loads(CATALOG.read_text(encoding="utf-8"))
        cls.rows = payload["patterns"]
        cls.payload = payload

    def test_all_catalog_examples_round_trip_with_no_tag_leaks_or_prose_overmask(self):
        self.assertEqual(len(self.rows), 455)
        self.assertEqual(self.payload["row_count"], len(self.rows))
        self.assertEqual(len({row["id"] for row in self.rows}), len(self.rows))
        self.assertEqual(len({row["pattern"] for row in self.rows}), 454)

        category_counts: dict[str, int] = {}
        empty_expected: list[str] = []
        exact_overlap = set()
        yari_b = json.loads((ROOT / "data" / "v2_delta_yari_b_catalog.json").read_text(encoding="utf-8"))
        exact_overlap = {row["pattern"] for row in self.rows} & {
            row["pattern"] for row in yari_b["unknown_patterns"]
        }
        self.assertEqual(exact_overlap, set(), "raw catalog pattern labels must remain disjoint from Yari B")

        for row in self.rows:
            with self.subTest(catalog_id=row["id"], pattern=row["pattern"]):
                source = row["example_line"]
                masked, token_map = protect(source, row["extension"])
                self.assertEqual(restore(masked, token_map), source)
                self.assertEqual(set(token_map), set(token_map.mechanics))
                category_counts[row["category"]] = category_counts.get(row["category"], 0) + 1

                if row["category"] == "html_xml_tag":
                    # Most entries are title-like/editorial angle-bracket prose,
                    # not recognized markup. The four real HTML controls are
                    # protected; the rest remain entirely available to translate.
                    real_markup = row["id"] in {"v2a-0345", "v2a-0356", "v2a-0360", "v2a-0362"}
                    if real_markup:
                        self.assertIn("ass-inline-markup-boundary", token_map.mechanics.values())
                    else:
                        self.assertFalse(token_map, "title-like angle prose must not be blanket-masked")
                elif row["category"] == "ass_override_tag":
                    if row["id"] == "v2a-0300":
                        self.assertFalse(token_map, "\u005c\u005cfay? inside dialogue prose is not a valid ASS command")
                        self.assertIn("doki do you even", masked)
                        empty_expected.append(row["id"])
                    else:
                        self.assertTrue(token_map, f"ASS pattern not handled: {row['id']} {source!r}")
                        self.assertTrue(any("ass-" in family for family in token_map.mechanics.values()))
                        if row["id"] in {"v2a-0017", "v2a-0049", "v2a-0293", "v2a-0317"}:
                            # These extracted examples are ordinary prose/truncated
                            # braces; protect at most their malformed delimiter.
                            self.assertTrue(all(value in {"{", "}"} for value in token_map.values()))
                            self.assertTrue(any(word in masked for word in
                                                ("Kara Effector", "Dei-", "Please join", "italicising")))
                        else:
                            self.assertTrue(any("\\" in token_map[marker] for marker in token_map),
                                            f"no ASS code span protected: {row['id']}")
                elif row["category"] == "unicode_control":
                    self.assertTrue(token_map, "control-bearing/event-prefix sample was not protected")
                    self.assertTrue(any(family in {"ass-unicode-control", "ass-partial-event-prefix",
                                                   "ass-event-column-boundary", "ass-comment-event",
                                                   "ass-header-or-format-record"}
                                        for family in token_map.mechanics.values()))
                elif row["category"] == "ass_header_key":
                    if row["id"] == "v2a-0392":
                        self.assertFalse(token_map, "ordinary Japanese credit prose must remain translatable")
                    else:
                        self.assertTrue(token_map, "header, section, or comment delimiter was not protected")
                else:
                    self.assertTrue(token_map, f"expected structural control was not protected: {row['id']}")

        self.assertEqual(category_counts, {
            "ass_header_key": 14,
            "ass_override_tag": 343,
            "empty_curly_block": 1,
            "html_xml_tag": 83,
            "microdvd_tag": 1,
            "sdh_editorial": 1,
            "unicode_control": 12,
        })
        self.assertEqual(empty_expected, ["v2a-0300"])

    def test_each_ass_override_catalog_pattern_gets_a_family_probe(self):
        rows = [row for row in self.rows if row["category"] == "ass_override_tag"]
        self.assertEqual(len(rows), 343)
        for row in rows:
            with self.subTest(catalog_id=row["id"], pattern=row["pattern"]):
                probe = self._probe_for_override_pattern(row["pattern"])
                masked, token_map = protect(probe, row["extension"])
                self.assertTrue(token_map, f"catalog pattern probe not protected: {probe!r}")
                self.assertTrue(any("\\" in token_map[marker] for marker in token_map))
                self.assertTrue(any(label.startswith("ass-") for label in mechanic_labels(token_map)))
                self.assertEqual(restore(masked, token_map), probe)

    def test_catalog_header_examples_have_specific_mechanics_not_generic_line_masks(self):
        rows = [row for row in self.rows if row["category"] == "ass_header_key"]
        for row in rows:
            masked, token_map = protect(row["example_line"], row["extension"])
            if row["id"] == "v2a-0392":
                self.assertFalse(token_map)
                continue
            self.assertTrue(token_map, row["id"])
            self.assertTrue(any(name in {"ass-header-key", "ass-section-boundary",
                                         "ass-malformed-comment-delimiter", "ass-encoded-source-comment",
                                         "ass-embedded-source-comment"}
                                for name in token_map.mechanics.values()),
                            (row["id"], token_map.mechanics))
            self.assertEqual(restore(masked, token_map), row["example_line"])


if __name__ == "__main__":
    unittest.main()
