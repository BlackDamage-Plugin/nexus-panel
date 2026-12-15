"""Per-family unit tests for the isolated ASS/SSA protection engine.

Each test exercises one hazard family separately: geometry, style, karaoke,
separators, drawing, markup, ruby, bidi, SDH, repairs, foreign formats,
restoration integrity, batching and document classification.  Examples are
drawn from the real catalogue rows in
``google_drive/ARENA_AI_1_ASS_SSA_KODLARI.md`` (53,779 files) so the mechanics
are proven against production shapes rather than invented strings.
"""

import ast
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import ass_protection_engine as engine  # noqa: E402
from ass_protection_engine import (  # noqa: E402
    PROTECT_PLACEHOLDER,
    PRESERVE_SEMANTIC_STYLE,
    SDH_CAUTION,
    SKIP_NON_TRANSLATABLE,
    AssProtectionEngine,
    ProtectionError,
    UnsupportedFormatError,
    analyze,
    batch_stats,
    direction_signature,
    estimate_overflow,
    is_metadata_line,
    is_protected,
    is_skipped,
    partition_document,
    protect,
    protect_batch,
    restore,
    restore_batch,
)

ENGINE = AssProtectionEngine()


def analyse(text, ext="ass", **kwargs):
    instance = AssProtectionEngine(**kwargs) if kwargs else ENGINE
    return instance.analyze(text, ext)


def roundtrip(result):
    return ENGINE.restore(result.masked, result.tokens)


def token_texts(result):
    return [entry["text"] for key, entry in result.tokens.items()
            if not key.startswith("__")]


def token_count(result):
    return len([key for key in result.tokens if not key.startswith("__")])


class TokenCodecTests(unittest.TestCase):
    def test_placeholder_shape_and_uniqueness(self):
        result = analyse(r"{\an8}One {\i1}two{\i0}")
        labels = [key for key in result.tokens if not key.startswith("__")]
        self.assertEqual(labels, ["\u27eaNX_0001\u27eb", "\u27eaNX_0002\u27eb",
                                  "\u27eaNX_0003\u27eb"])
        self.assertEqual(len(set(labels)), len(labels))
        self.assertTrue(result.masked.startswith("\u27eaNX_0001\u27eb"))

    def test_numbering_is_stable_for_identical_input(self):
        first = analyse(r"{\an8\pos(1,2)}Hello")
        second = analyse(r"{\an8\pos(1,2)}Hello")
        self.assertEqual(first.masked, second.masked)
        self.assertEqual(list(first.tokens), list(second.tokens))

    def test_numbering_skips_a_placeholder_already_in_the_source(self):
        result = analyse("Hello \u27eaNX_0007\u27eb " + r"{\i1}world{\i0}")
        labels = [key for key in result.tokens if not key.startswith("__")]
        self.assertEqual(labels[0], "\u27eaNX_0008\u27eb")
        self.assertNotEqual(labels[0], "\u27eaNX_0007\u27eb")

    def test_no_protected_span_means_no_token(self):
        masked, token_map = protect("Merhaba dünya")
        self.assertEqual(masked, "Merhaba dünya")
        self.assertEqual([key for key in token_map if not key.startswith("__")], [])
        self.assertFalse(is_protected(token_map))
        self.assertEqual(token_map["__text_runs__"], ["Merhaba dünya"])

    def test_skipped_cue_carries_an_explicit_marker(self):
        masked, token_map = protect(r"{\p1}m 0 0 l 10 0")
        self.assertEqual(masked, r"{\p1}m 0 0 l 10 0")
        self.assertTrue(is_skipped(token_map))
        self.assertEqual(token_map["__skip__"], "drawing")


class GeometryTests(unittest.TestCase):
    def test_position_and_move_are_masked_and_restored(self):
        cue = r"{\pos(1920,1080)\move(10,20,30,40,500)\an8}Top"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.counts()[PROTECT_PLACEHOLDER], 1)
        self.assertNotIn("1920", result.masked)

    def test_transform_suffix_stays_inside_the_token(self):
        cue = r"{\pos(10,20)!}Hello"
        result = analyse(cue)
        self.assertEqual(token_texts(result), [r"{\pos(10,20)!}"])
        self.assertEqual(roundtrip(result), cue)

    def test_adjacent_geometry_tags_merge_into_one_placeholder(self):
        result = analyse(r"{\an8\pos(10,20)\org(5,6)}Hello")
        self.assertEqual(token_count(result), 1)
        self.assertEqual(roundtrip(result), r"{\an8\pos(10,20)\org(5,6)}Hello")

    def test_out_of_range_coordinate_is_reported(self):
        instance = AssProtectionEngine(script_resolution=(1920, 1080))
        result = instance.analyze(r"{\pos(90000,10)}Hello")
        self.assertFalse(result.skipped)
        self.assertTrue(any(w.code == "E35" for w in result.warnings))

    def test_malformed_block_is_reported(self):
        result = analyse(r"{\pos(1,2}Hello")
        self.assertTrue(any(w.code == "E01" for w in result.warnings))


class StyleTests(unittest.TestCase):
    def test_emphasis_pair_keeps_its_phrase(self):
        cue = r"{\i1}Hello{\i0} world"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        roles = [entry["role"] for key, entry in result.tokens.items()
                 if not key.startswith("__")]
        self.assertEqual(roles, ["open", "close"])
        self.assertEqual(result.counts()[PRESERVE_SEMANTIC_STYLE], 2)

    def test_provider_dropping_the_styled_phrase_is_rejected(self):
        result = analyse(r"{\i1}Hello{\i0} world")
        masked = result.masked.replace("Hello", "")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(masked, result.tokens)

    def test_control_preserved_from_source_is_not_rejected(self):
        cue = "a\u200eb\u200fc"
        result = analyse(cue)
        masked = result.masked.replace("b", "b\u200e")
        restored = ENGINE.restore(masked, result.tokens)
        self.assertEqual(restored, "a\u200eb\u200e\u200fc")

    def test_colour_reset_is_recognised(self):
        cue = r"{\c&H00FF00&}green{\c&HFFFFFF&} normal"
        result = analyse(cue)
        roles = [entry["role"] for key, entry in result.tokens.items()
                 if not key.startswith("__")]
        self.assertEqual(roles, ["open", "close"])
        self.assertEqual(roundtrip(result), cue)

    def test_malformed_colour_is_protected_opaque(self):
        result = analyse(r"{\c&HZZZZZZ&}x")
        self.assertTrue(any(w.code == "E32" for w in result.warnings))
        self.assertEqual(token_texts(result), [r"{\c&HZZZZZZ&}"])
        self.assertEqual(roundtrip(result), r"{\c&HZZZZZZ&}x")

    def test_font_name_is_not_split_into_tags(self):
        cue = r"{\fnFOT Gaku Maru Gothic Pro Strp}Hello"
        result = analyse(cue)
        self.assertEqual(token_texts(result), [cue[:cue.index("}") + 1]])
        self.assertEqual(roundtrip(result), cue)

    def test_zero_font_size_is_reported(self):
        result = analyse(r"{\fs0}hidden")
        self.assertTrue(any(w.code == "E22" for w in result.warnings))

    def test_unclosed_style_is_reported_not_balanced(self):
        result = analyse(r"{\i1}unclosed")
        self.assertTrue(any(w.code == "E27" for w in result.warnings))
        self.assertEqual(roundtrip(result), r"{\i1}unclosed")

    def test_duplicate_setter_is_collapsed(self):
        result = analyse(r"{\i1\i1}Hello")
        self.assertTrue(any(r.code == "R04_DUPLICATE_SETTER" for r in result.repairs))
        self.assertEqual(roundtrip(result), r"{\i1}Hello")

    def test_blend_pair_is_protected_whole(self):
        cue = r"{\blend(0,100)}Fade"
        result = analyse(cue)
        self.assertEqual(token_texts(result), [r"{\blend(0,100)}"])
        self.assertEqual(roundtrip(result), cue)

    def test_style_token_never_leaves_the_cue(self):
        cue = r"{\fs20}Small"
        result = analyse(cue)
        with self.assertRaises(ProtectionError):
            ENGINE.restore(r"{\fs20}Small \u27eaNX_0001\u27eb", result.tokens)


class KaraokeTests(unittest.TestCase):
    def test_karaoke_timing_is_masked_not_translated(self):
        cue = r"{\k20}Hello{\kf30}world"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.counts()[PROTECT_PLACEHOLDER], 2)

    def test_dominant_karaoke_is_skipped(self):
        result = analyse(r"{\k20}{\kf30}lo")
        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "karaoke")

    def test_mixed_karaoke_modes_are_reported(self):
        result = analyse(r"{\k20}Hel{\K30}lo")
        self.assertTrue(any(w.code == "E29" for w in result.warnings))

    def test_zero_duration_is_reported(self):
        result = analyse(r"{\k0}ab")
        self.assertTrue(any(w.code == "E25" for w in result.warnings))

    def test_syllable_mismatch_is_reported(self):
        result = analyse(r"{\k20}{\kf30}Hello")
        self.assertTrue(any(w.code == "E37" for w in result.warnings))


class SeparatorTests(unittest.TestCase):
    def test_hard_break_is_not_absorbed_into_the_next_word(self):
        result = analyse(r"Hello\NWorld")
        self.assertEqual(roundtrip(result), r"Hello\NWorld")
        self.assertEqual(result.tokens["__text_runs__"], ["Hello", "World"])

    def test_soft_break_is_distinct_from_hard_break(self):
        result = analyse(r"Hello\nWorld")
        self.assertEqual(roundtrip(result), r"Hello\nWorld")
        self.assertNotIn(r"\N", result.masked)

    def test_non_breaking_space_is_preserved(self):
        result = analyse(r"Hello\hWorld")
        self.assertEqual(roundtrip(result), r"Hello\hWorld")

    def test_trailing_break_is_reported(self):
        result = analyse(r"Hello\N")
        self.assertTrue(any(w.code == "E13" for w in result.warnings))

    def test_consecutive_breaks_are_reported(self):
        result = analyse(r"Hello\N\NWorld")
        self.assertTrue(any(w.code == "E14" for w in result.warnings))

    def test_break_inside_a_style_block_is_reported(self):
        result = analyse(r"{\i1\N}Hello")
        self.assertTrue(any(w.code == "E15" for w in result.warnings))


class DrawingTests(unittest.TestCase):
    def test_vector_payload_is_masked_and_dialogue_survives(self):
        cue = r"{\p1}m 0 0 l 100 0 100 100{\p0}Hello"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertNotIn("100 0", result.masked)
        self.assertIn("Hello", result.masked)
        self.assertEqual(roundtrip(result), cue)

    def test_drawing_only_cue_is_skipped(self):
        result = analyse(r"{\p1}m 0 0 l 100 0 100 100")
        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "drawing")

    def test_unterminated_drawing_is_reported(self):
        result = analyse(r"{\p1}m 0 0 l 100 0")
        self.assertTrue(any(w.code == "E16" for w in result.warnings))

    def test_drawing_command_leaking_into_translation_is_rejected(self):
        cue = r"{\p1}m 0 0 l 100 0{\p0}Hello"
        result = analyse(cue)
        masked = result.masked.replace("Hello", "m 0 0 l 100")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(masked, result.tokens)

    def test_drawing_off_is_protected(self):
        cue = r"{\p0}Hello"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)


class MarkupTests(unittest.TestCase):
    def test_simple_container_pair_is_paired(self):
        cue = r"<i>Hello</i> world"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.counts()[PRESERVE_SEMANTIC_STYLE], 2)

    def test_attribute_bearing_tag_is_protected_whole(self):
        cue = r'<font color="#FF0000">red</font>'
        result = analyse(cue)
        self.assertEqual(token_texts(result)[0], '<font color="#FF0000">')
        self.assertEqual(roundtrip(result), cue)

    def test_br_is_a_separator(self):
        result = analyse("a<br>b")
        self.assertEqual(roundtrip(result), "a<br>b")
        self.assertEqual(result.tokens["__text_runs__"], ["a", "b"])

    def test_comment_and_script_blocks_are_never_translated(self):
        result = analyse("a<!-- note -->b<script>var x=1;</script>c")
        self.assertFalse(result.skipped)
        self.assertNotIn("note", result.masked)
        self.assertNotIn("var x", result.masked)
        self.assertEqual(roundtrip(result), "a<!-- note -->b<script>var x=1;</script>c")

    def test_unknown_markup_is_preserved_and_reported(self):
        result = analyse("<vendor-tag>Hello")
        self.assertTrue(any(w.code == "E38" for w in result.warnings))
        self.assertEqual(roundtrip(result), "<vendor-tag>Hello")

    def test_mismatched_markup_is_rejected(self):
        result = analyse("<i>Hello</b>")
        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "markup-nesting")

    def test_unclosed_container_is_reported(self):
        result = analyse("<i>Hello")
        self.assertTrue(any(w.code == "E40" for w in result.warnings))
        self.assertEqual(roundtrip(result), "<i>Hello")


class RubyTests(unittest.TestCase):
    def test_ruby_annotation_is_masked_as_one_unit(self):
        cue = r"{\ytruby}Start [漢/かん] end"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        ruby = [entry["text"] for key, entry in result.tokens.items()
                if not key.startswith("__") and entry.get("family") == "ruby"]
        self.assertEqual(ruby, ["[漢/かん]"])

    def test_unbalanced_ruby_fails_closed(self):
        result = analyse(r"{\ytruby}Visible [unfinished")
        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "malformed-ruby")

    def test_injected_ruby_annotation_is_rejected(self):
        cue = r"{\ytruby}Visible"
        result = analyse(cue)
        masked = result.masked.replace("Visible", "[a/b]")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(masked, result.tokens)

    def test_ruby_annotation_preserved_from_source_is_not_rejected(self):
        cue = r"{\ytruby}Start [漢/かん] end"
        result = analyse(cue)
        restored = ENGINE.restore(result.masked.replace("Start", "Hajimari"),
                                   result.tokens)
        self.assertEqual(restored, r"{\ytruby}Hajimari [漢/かん] end")


class BidiUnicodeTests(unittest.TestCase):
    def test_directional_controls_are_opaque(self):
        cue = "a\u200eb\u200fc"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(token_count(result), 2)
        self.assertEqual(result.tokens["__bidi__"], ("\u200e", "\u200f"))

    def test_control_injected_by_translation_is_rejected(self):
        cue = "a\u200eb"
        result = analyse(cue)
        masked = result.masked.replace("b", "b\u200f")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(masked, result.tokens)

    def test_nbsp_is_visible_text_and_not_normalised(self):
        cue = "It\u00a0is fine."
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertIn("\u00a0", result.masked)

    def test_lrm_entity_is_preserved(self):
        result = analyse("text&lrm;more")
        self.assertTrue(any(w.code == "E11" for w in result.warnings))
        self.assertEqual(roundtrip(result), "text&lrm;more")

    def test_punctuation_entity_stays_translatable(self):
        result = analyse("a&amp;b")
        self.assertIn("&", result.masked)


class SdhTests(unittest.TestCase):
    def test_music_prefix_and_symbols_are_protected(self):
        cue = "MUSIC:\u266a Hello"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27eb Hello")
        self.assertEqual(roundtrip(result), cue)

    def test_music_span_is_protected_as_one_unit(self):
        cue = "\u266a Hello \u266a world"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.counts()[SDH_CAUTION], 1)
        self.assertEqual(token_texts(result), ["\u266a Hello \u266a"])

    def test_bracket_and_parenthetical_annotations_are_protected(self):
        cue = "Hello [door slams] (laughs) world"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.counts()[SDH_CAUTION], 2)

    def test_translate_mode_leaves_annotations_in_the_dialogue(self):
        instance = AssProtectionEngine(sdh_mode="translate")
        result = instance.analyze("Hello [door slams] world")
        self.assertIn("[door slams]", result.masked)
        self.assertEqual(result.counts()[SDH_CAUTION], 0)

    def test_protect_music_mode_translates_descriptions(self):
        instance = AssProtectionEngine(sdh_mode="protect_music")
        result = instance.analyze("MUSIC:\u266a Hello [door slams]")
        self.assertEqual(result.masked.count("\u27ea"), 1)

    def test_bracket_cue_template_is_protected(self):
        result = analyse("Hello [BRACKET_CUE] world")
        self.assertEqual(roundtrip(result), "Hello [BRACKET_CUE] world")

    def test_speaker_label_is_not_mistaken_for_an_effect(self):
        result = analyse("[JOHN]: Hello")
        self.assertEqual(result.masked, "[JOHN]: Hello")


class RepairTests(unittest.TestCase):
    def test_empty_block_is_removed(self):
        result = analyse(r"Hello{}world")
        self.assertTrue(any(r.code == "R03_EMPTY_BLOCK" for r in result.repairs))
        self.assertEqual(result.masked, "Helloworld")
        self.assertEqual(roundtrip(result), "Helloworld")

    def test_lone_break_block_is_unwrapped(self):
        result = analyse(r"Hello{\N}World")
        self.assertTrue(any(r.code == "R02_LONE_BREAK_BLOCK" for r in result.repairs))
        self.assertEqual(result.tokens["__repaired__"], r"Hello\NWorld")
        self.assertEqual(token_texts(result), [r"\N"])
        self.assertEqual(roundtrip(result), r"Hello\NWorld")

    def test_unclosed_block_is_masked_verbatim(self):
        result = analyse(r"Hello {\an8")
        self.assertFalse(any(r.code == "R01_UNCLOSED_BLOCK" for r in result.repairs))
        self.assertEqual(result.masked, "Hello \u27eaNX_0001\u27eb")
        self.assertEqual(token_texts(result), [r"{\an8"])
        self.assertEqual(roundtrip(result), r"Hello {\an8")

    def test_doubled_braces_are_not_rewritten(self):
        result = analyse("a}}b")
        self.assertFalse(any(r.code.startswith("R0") for r in result.repairs))
        self.assertEqual(roundtrip(result), "a}}b")
        self.assertTrue(any(w.code == "R05" for w in result.warnings))

    def test_orphan_closer_is_preserved_as_a_literal(self):
        result = analyse("a}b")
        self.assertEqual(roundtrip(result), "a}b")
        self.assertTrue(any(w.code == "R05" for w in result.warnings))

    def test_repair_does_not_change_rendered_text(self):
        repaired, repairs = ENGINE.repair("Hello{}{\\N}World")
        self.assertEqual(repaired, r"Hello\NWorld")
        self.assertTrue(repairs)


class ForeignFormatTests(unittest.TestCase):
    def test_microdvd_control_is_not_treated_as_an_ass_tag(self):
        result = analyse("{y:i}Hello")
        self.assertEqual(token_texts(result), ["{y:i}"])
        self.assertEqual(roundtrip(result), "{y:i}Hello")

    def test_override_block_is_preserved(self):
        result = analyse("{=custom}Hello")
        self.assertEqual(token_texts(result), ["{=custom}"])
        self.assertEqual(roundtrip(result), "{=custom}Hello")

    def test_template_placeholder_is_preserved(self):
        result = analyse("Hello {NUM} world")
        self.assertEqual(token_texts(result), ["{NUM}"])
        self.assertEqual(roundtrip(result), "Hello {NUM} world")

    def test_printf_placeholder_is_preserved(self):
        result = analyse("%s world")
        self.assertEqual(roundtrip(result), "%s world")


class RestoreIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.result = analyse(r"{\an8}Hello {\i1}world{\i0}")
        self.masked = self.result.masked

    def test_missing_placeholder_is_rejected(self):
        with self.assertRaises(ProtectionError):
            ENGINE.restore(self.masked.replace("\u27eaNX_0002\u27eb", ""),
                           self.result.tokens)

    def test_reordered_placeholder_is_rejected(self):
        reordered = self.masked.replace("\u27eaNX_0001\u27eb",
                                        "\u27eaNX_0003\u27eb")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(reordered, self.result.tokens)

    def test_renamed_placeholder_is_rejected_in_strict_mode(self):
        with self.assertRaises(ProtectionError):
            ENGINE.restore(self.masked.replace("\u27eaNX_0001\u27eb",
                                               "\u27eaNX_0099\u27eb"),
                           self.result.tokens)

    def test_renamed_placeholder_is_recovered_in_lenient_mode(self):
        translated = self.masked.replace("\u27eaNX_0001\u27eb", "\u27eaNX_0099\u27eb")
        restored = ENGINE.restore(translated, self.result.tokens,
                                   strict_tokens=False)
        self.assertEqual(restored, r"{\an8}Hello {\i1}world{\i0}")

    def test_missing_placeholder_is_dropped_in_tolerant_mode(self):
        translated = self.masked.replace("\u27eaNX_0002\u27eb", "")
        restored = ENGINE.restore(translated, self.result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\an8}Hello world{\i0}")

    def test_duplicated_placeholder_is_collapsed_in_tolerant_mode(self):
        translated = self.masked.replace("\u27eaNX_0001\u27eb",
                                         "\u27eaNX_0001\u27eb\u27eaNX_0001\u27eb")
        restored = ENGINE.restore(translated, self.result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\an8}Hello {\i1}world{\i0}")

    def test_renamed_placeholder_is_positional_in_tolerant_mode(self):
        translated = self.masked.replace("\u27eaNX_0001\u27eb", "\u27eaNX_0099\u27eb")
        restored = ENGINE.restore(translated, self.result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\an8}Hello {\i1}world{\i0}")

    def test_missing_placeholder_is_still_rejected_by_default(self):
        translated = self.masked.replace("\u27eaNX_0002\u27eb", "")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(translated, self.result.tokens)

    def test_tolerant_mode_still_rejects_injected_controls(self):
        translated = self.masked.replace("Hello", r"{\i1}Merhaba")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(translated, self.result.tokens, tolerant=True)

    def test_engine_level_tolerant_restore(self):
        engine = AssProtectionEngine(tolerant_restore=True)
        translated = self.masked.replace("\u27eaNX_0002\u27eb", "")
        restored = engine.restore(translated, self.result.tokens)
        self.assertEqual(restored, r"{\an8}Hello world{\i0}")

    def test_excess_duplicate_keeps_the_surrounding_prose(self):
        result = analyse(r"{\an8}Merhaba")
        translated = "\u27eaNX_0001\u27eb \u27eaNX_0001\u27eb"
        restored = ENGINE.restore(translated, result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\an8} ")

    def test_tolerant_mode_accepts_a_legitimate_repeat(self):
        result = analyse(r"{\i1}Hello{\i1}world")
        restored = ENGINE.restore(result.masked, result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\i1}Hello{\i1}world")

    def test_tolerant_mode_restores_an_emptied_styled_span(self):
        result = analyse(r"{\i1}Hello{\i0}")
        restored = ENGINE.restore(result.masked.replace("Hello", ""),
                                   result.tokens, tolerant=True)
        self.assertEqual(restored, r"{\i1}Hello{\i0}")

    def test_emptied_styled_span_is_still_rejected_in_strict_mode(self):
        result = analyse(r"{\i1}Hello{\i0}")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(result.masked.replace("Hello", ""), result.tokens)

    def test_injected_markup_is_stripped_not_rejected(self):
        result = analyse(r"{\an8}Hello world")
        translated = result.masked.replace("Hello", "<i>Merhaba</i>")
        restored = ENGINE.restore(translated, result.tokens)
        self.assertEqual(restored, r"{\an8}Merhaba world")

    def test_injected_br_becomes_a_space(self):
        result = analyse(r"{\an8}Hello world")
        translated = result.masked.replace("Hello", "Merhaba<br/>dunya")
        restored = ENGINE.restore(translated, result.tokens)
        self.assertEqual(restored, r"{\an8}Merhaba dunya world")

    def test_injected_ass_control_is_rejected(self):
        translated = self.masked.replace("Hello", r"{\i1}Merhaba")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(translated, self.result.tokens)

    def test_injected_physical_line_break_is_rejected(self):
        translated = self.masked.replace("Hello", "Merhaba\ndünya")
        with self.assertRaises(ProtectionError):
            ENGINE.restore(translated, self.result.tokens)

    def test_empty_translation_drops_the_word(self):
        translated = self.masked.replace("Hello", "")
        restored = ENGINE.restore(translated, self.result.tokens)
        self.assertNotIn("Hello", restored)
        self.assertEqual(restored, r"{\an8} {\i1}world{\i0}")

    def test_duplicate_placeholder_is_rejected(self):
        translated = self.masked + "\u27eaNX_0001\u27eb"
        with self.assertRaises(ProtectionError):
            ENGINE.restore(translated, self.result.tokens)

    def test_skipped_cue_is_returned_untouched(self):
        masked, token_map = protect(r"{\p1}m 0 0 l 10 0")
        self.assertEqual(restore("ignored", token_map), "ignored")


class BatchTests(unittest.TestCase):
    def test_identical_spans_share_one_placeholder(self):
        texts = [r"{\an8\pos(10,20)}One", r"{\an8\pos(10,20)}Two",
                 r"{\an8\pos(10,20)}Three"]
        results = protect_batch(texts)
        labels = [[key for key in token_map if not key.startswith("__")]
                  for _, token_map in results]
        self.assertEqual(labels[0], labels[1])
        self.assertEqual(labels[1], labels[2])
        self.assertEqual(batch_stats(results)["distinct_token_sets"], 1)

    def test_batch_roundtrip_is_lossless(self):
        texts = [r"{\an8\pos(10,20)}One", r"{\an8\pos(10,20)}Two"]
        results = protect_batch(texts)
        restored = restore_batch([masked for masked, _ in results],
                                 [token_map for _, token_map in results])
        self.assertEqual(restored, texts)

    def test_batch_rejects_a_dropped_placeholder(self):
        results = protect_batch([r"{\an8}One", r"{\an8}Two"])
        masked, token_map = results[0]
        with self.assertRaises(ProtectionError):
            restore(masked.replace("\u27eaNX_0001\u27eb", ""), token_map)

    def test_batch_recovers_a_dropped_placeholder_in_tolerant_mode(self):
        results = protect_batch([r"{\an8}One", r"{\an8}Two"])
        masked, token_map = results[0]
        restored = restore(masked.replace("\u27eaNX_0001\u27eb", ""),
                           token_map, tolerant=True)
        self.assertEqual(restored, "One")


class DocumentTests(unittest.TestCase):
    def test_metadata_lines_are_recognised(self):
        for line in ["Comment: note", "[Fonts]", "[Aegisub Extradata]",
                     "[Script Info]", "[Events]", "Format: Layer, Start, End"]:
            self.assertTrue(is_metadata_line(line), line)
        self.assertFalse(is_metadata_line(
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hi"))

    def test_document_partition_tracks_sections(self):
        lines = ["[Script Info]", "Title: x", "", "[Events]",
                 "Format: Layer, Start, End", "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hi"]
        kinds = [kind for _, kind in partition_document(lines)]
        self.assertEqual(kinds, ["metadata", "metadata", "blank",
                                 "metadata", "metadata", "cue"])

    def test_direction_signature_is_ordered(self):
        self.assertEqual(direction_signature("a\u200eb\u200fc"),
                         ("\u200e", "\u200f"))

    def test_overflow_estimate(self):
        self.assertTrue(estimate_overflow("x" * 300, "x" * 20))
        self.assertFalse(estimate_overflow("kısa", "uzun bir kaynak çeviri cümlesi"))


class IsolationTests(unittest.TestCase):
    def test_module_imports_only_the_standard_library(self):
        with open(os.path.join(ROOT, "ass_protection_engine.py"), encoding="utf-8") as handle:
            source = handle.read()
        tree = ast.parse(source)
        allowed = {"__future__", "dataclasses", "re", "typing", "unicodedata"}
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imports.add(node.module.split(".")[0])
        allowed = allowed | {"collections"}
        self.assertTrue(imports <= allowed, imports - allowed)



class WarningCodeTests(unittest.TestCase):
    """One assertion per documented anomaly code."""

    def test_zero_scale_is_reported(self):
        result = analyse(r"{\fscx0}collapse")
        self.assertTrue(any(w.code == "E23" for w in result.warnings))

    def test_empty_font_name_is_reported(self):
        result = analyse(r"{\fn}Hello")
        self.assertTrue(any(w.code == "E24" for w in result.warnings))

    def test_unrealistic_karaoke_duration_is_reported(self):
        result = analyse(r"{\k99999}Hello")
        self.assertTrue(any(w.code == "E26" for w in result.warnings))

    def test_excessive_fade_values_are_reported(self):
        result = analyse(r"{\fade(1,2,3,4,5)}Hello")
        self.assertTrue(any(w.code == "E33" for w in result.warnings))
        self.assertEqual(roundtrip(result), r"{\fade(1,2,3,4,5)}Hello")

    def test_axisless_fsc_is_reported(self):
        result = analyse(r"{\fsc}Hello")
        self.assertTrue(any(w.code == "E34" for w in result.warnings))

    def test_unterminated_drawing_is_reported(self):
        result = analyse(r"{\p1}m 0 0 l 10 0")
        self.assertTrue(any(w.code == "E16" for w in result.warnings))

    def test_unbalanced_parentheses_are_reported(self):
        result = analyse(r"{\pos(1,2}Hello")
        self.assertTrue(any(w.code == "E01" for w in result.warnings))
        self.assertEqual(roundtrip(result), r"{\pos(1,2}Hello")

    def test_orphan_closer_is_reported(self):
        result = analyse("Hello } world")
        self.assertTrue(any(w.code == "R05" for w in result.warnings))
        self.assertEqual(roundtrip(result), "Hello } world")

    def test_malformed_numeric_suffix_stays_with_its_tag(self):
        cue = r"{\an7fad(210,0)}Hello"
        result = analyse(cue)
        self.assertTrue(any(w.code == "E32" for w in result.warnings))
        self.assertEqual(roundtrip(result), cue)

    def test_truncated_colour_block_roundtrips_verbatim(self):
        cue = r"{\3c&H306000\4c&\x7fH\u2026}"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)


class CatalogueRegressionTests(unittest.TestCase):
    """Representative rows from the supplied catalogue."""

    def test_geometry_row_fad(self):
        cue = r"{\fad(489,0)}Hello"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(token_texts(result), [r"{\fad(489,0)}"])

    def test_karaoke_row_k(self):
        result = analyse(r"{\k79}Hello")
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), r"{\k79}Hello")

    def test_position_row(self):
        cue = r"{\pos(960,540)\an8}Centered"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(token_count(result), 1)

    def test_colour_row(self):
        cue = r"{\c&H0000FF&}Blue"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)

    def test_size_row(self):
        cue = r"{\fs24}Small"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)

    def test_blur_row(self):
        cue = r"{\blur2.5}Soft"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)

    def test_ssa_style_stack(self):
        cue = r"{\fnTahoma\fs36\b1\c&HFFFFFF&}Title"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(token_count(result), 1)

    def test_escape_row(self):
        result = analyse(r"first\Nsecond")
        self.assertEqual(roundtrip(result), r"first\Nsecond")

    def test_html_row(self):
        result = analyse(r"<i>Hello</i>")
        self.assertEqual(roundtrip(result), r"<i>Hello</i>")

    def test_unknown_tag_row_is_protected(self):
        cue = r"{\voices}Hello"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertTrue(any(w.code == "E32" for w in result.warnings))


class V3DeltaTests(unittest.TestCase):
    """Regression coverage for the V3 delta code families."""

    def test_alpha_alias_is_a_style_switch(self):
        cue = r"{\aa80}Half faded"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHalf faded")
        self.assertEqual(roundtrip(result), cue)

    def test_alpha_alias_accepts_hex_alpha(self):
        cue = r"{\aa&H80&}Faded"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebFaded")
        self.assertEqual(roundtrip(result), cue)
        self.assertFalse(any(w.code == "E21" for w in result.warnings))

    def test_alpha_alias_without_value_is_safe(self):
        cue = r"{\aa}Faded"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebFaded")
        self.assertEqual(roundtrip(result), cue)

    def test_gradient_ramp_is_one_protected_span(self):
        cue = r"{\1vc(000000,100,255)}Fade"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebFade")
        self.assertEqual(token_texts(result), [r"{\1vc(000000,100,255)}"])
        self.assertEqual(roundtrip(result), cue)

    def test_gradient_ramp_six_stops(self):
        cue = r"{\1vc(000000,100,255,100,255,0)}Fade"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.masked.count("\u27ea"), 1)

    def test_decimal_vendor_alpha(self):
        cue = r"{\1va0.5}Half"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHalf")
        self.assertEqual(roundtrip(result), cue)

    def test_split_decimal_argument_is_absorbed(self):
        cue = r"{\frz359. 088}Rotated"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebRotated")
        self.assertEqual(roundtrip(result), cue)

    def test_decimal_blur_is_absorbed(self):
        cue = r"{\blur.5}Soft"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebSoft")
        self.assertEqual(roundtrip(result), cue)

    def test_javascript_payload_is_absorbed(self):
        cue = r"{\frz!rotation[math.random(0,360)]!}Spin"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebSpin")
        self.assertEqual(roundtrip(result), cue)
        self.assertTrue(any(w.code == "E32" for w in result.warnings))

    def test_hex_alpha_inside_parentheses(self):
        cue = r"{\4a(FF)}Shadowed"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebShadowed")
        self.assertEqual(roundtrip(result), cue)

    def test_lowercase_hex_colour_roundtrips(self):
        cue = r"{\1c&h999999&}Text"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebText")
        self.assertEqual(roundtrip(result), cue)

    def test_mixed_block_keeps_its_braces(self):
        cue = r"{\k0Hello}"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello\u27eaNX_0002\u27eb")
        self.assertEqual(roundtrip(result), cue)

    def test_mixed_block_with_italic_and_title(self):
        cue = r"{\i0*Episode 8*}"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)
        self.assertEqual(result.masked.count("\u27ea"), 2)

    def test_repeated_identical_tag_keeps_both_occurrences(self):
        cue = r"{\i1}Hello{\i1}"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello\u27eaNX_0001\u27eb")
        self.assertEqual(roundtrip(result), cue)

    def test_void_markup_tag_is_not_an_unclosed_container(self):
        cue = '<input type="radio" name="Lica" value="">Hello'
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello")
        self.assertEqual(roundtrip(result), cue)
        self.assertFalse(any(w.code in {"E38", "E40"} for w in result.warnings))

    def test_self_closing_separator_is_protected(self):
        cue = "Hello<br/>world"
        result = analyse(cue)
        self.assertEqual(result.masked, "Hello\u27eaNX_0001\u27ebworld")
        self.assertEqual(roundtrip(result), cue)

    def test_emoji_note_span_is_music(self):
        cue = "\U0001F3B5 Hello \U0001F3B5"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27eb")
        self.assertEqual(roundtrip(result), cue)

    def test_emoji_note_span_with_dialogue_is_protected(self):
        cue = "\U0001F3B5 Hello \U0001F3B5 world"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27eb world")
        self.assertEqual(roundtrip(result), cue)

    def test_longer_staff_glyphs_are_music(self):
        cue = "\u266A Hello \u266A"
        result = analyse(cue)
        self.assertEqual(roundtrip(result), cue)

    def test_printf_placeholder_variants_are_protected(self):
        for cue, token in ((r"%f Hello", "%f"), (r"%83X world", "%83X")):
            result = analyse(cue)
            self.assertFalse(result.skipped)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb" + cue[len(token):])
            self.assertEqual(roundtrip(result), cue)

    def test_escaped_percent_stays_literal(self):
        cue = "%%s literal"
        result = analyse(cue)
        self.assertEqual(result.masked, "%%s literal")
        self.assertEqual(roundtrip(result), cue)

    def test_percent_followed_by_space_is_dialogue(self):
        cue = "50% done"
        result = analyse(cue)
        self.assertEqual(result.masked, cue)
        self.assertEqual(roundtrip(result), cue)

    def test_subviewer_tag_is_protected(self):
        for cue in ("[size:20]Hello", "[style:Arial]Hello", "[size]Hello"):
            result = analyse(cue)
            self.assertFalse(result.skipped)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb" + cue.split("]")[1])
            self.assertEqual(roundtrip(result), cue)

    def test_merged_vendor_alpha_is_skipped(self):
        cue = r"{\kf34a}"
        result = analyse(cue)
        self.assertTrue(result.skipped)
        self.assertEqual(result.tokens["__skip__"], "karaoke")


class MalformedBlockTests(unittest.TestCase):
    """Truncated / fused controls from real releases."""

    def test_unclosed_block_is_masked_without_rewriting(self):
        for cue in (r"{\be1\fad(500,500)Feather",
                    r"{\org(985.5,519.5)\pos(998.5,324.",
                    r"{\clip(m 878 -22 b 878 -22 879 -22",
                    r"{\fs\c}Visit us on https://genmc"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertEqual(roundtrip(result), cue)
            self.assertNotIn("\\", result.masked)

    def test_glued_controls_keep_the_dialogue_translatable(self):
        for cue in (r"{\fs\c}Visit us", r"{\an7<小型>}",
                    r"{\iI}\"Believe", r"{\be1\fad(500,500)Feather"):
            result = analyse(cue)
            self.assertEqual(roundtrip(result), cue)

    def test_comma_separated_hex_alpha_ramp_is_atomic(self):
        cue = r"{\1va(&HFF&,&HFF&,&H00&,&H00&)}字幕"
        result = analyse(cue)
        self.assertEqual(result.masked, "\u27eaNX_0001\u27eb\u5b57\u5e55")
        self.assertEqual(roundtrip(result), cue)

    def test_unknown_control_with_argument_is_one_span(self):
        for cue in (r"{\ad(500,0)}CONNECT", r"{\each line a line}This letter",
                    r"{\overlap}Oh.", r"{\or: Porn}Perverted"):
            result = analyse(cue)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb" + cue.split("}")[1])
            self.assertEqual(roundtrip(result), cue)

    def test_punctuation_prefixed_control_is_opaque(self):
        for cue in (r"{\&HD8CEC3&}", r"{\(P)}", r"{\.}"):
            result = analyse(cue)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb")
            self.assertEqual(roundtrip(result), cue)

    def test_fullwidth_and_arabic_parenthesis_arguments_are_atomic(self):
        for cue in (r"{\fad（300,300）}", r"{\pos(546،272)}x",
                    r"{\fad(300،000)}x", r"{\fad(0, 300)}x"):
            result = analyse(cue)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb" + cue.split("}")[1])
            self.assertEqual(roundtrip(result), cue)

    def test_unverified_numeric_controls_are_opaque(self):
        for cue in (r"{\fcsy200}", r"{\J21}", r"{\80}", r"{\9}",
                    r"{\fps20}", r"{\f00}", r"{\Banner;2;0;50}",
                    r"{\dur,}", r"{\7}", r"{\My}", r"{\blurq}"):
            result = analyse(cue)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27eb")
            self.assertEqual(roundtrip(result), cue)


class V4DeltaRegressionTests(unittest.TestCase):
    """Representative first-seen V4 families must never leak a backslash."""

    CASES = (
        r"{\an8\fs24}Hello",
        r"{\fcsy200}",
        r"{\J21}",
        r"{\3&H00F9D643)}",
        r"{\80}",
        r"{\9}",
        r"{\Banner;2;0;50}",
        r"{\Blur1}",
        r"{\fps20}",
        r"{\f00}",
        r"{\(P)}",
        r"{\&HD8CEC3&}",
        r"{\NHojo Gou:}",
        r"{\N—ん？}",
        r"{\dur,}",
        r"{\7}",
        r"{\My}",
        r"{\fscxinf}",
        r"{\blurq}",
        r"{\an8g}",
        r"{\i1-san\i}",
        r"{\pos(516.17578125,60.5)|}",
        r"{\fad（300,300）}",
        r"{\t(0,37 6)}x",
        r"{\1c!Colores[math.random(0,255)]!}x",
        r"{\frz!ranpos_h[j].r!}x",
        r"{\1c&H0AFDE7&}x",
        r"{\fs微软雅黑}",
        r"{\3c&H(0055FF)}",
        r"{\4c&H(606060)}",
        r"{\1a&H(3F)}",
        r"{\\}----------------------EDCN--",
    )

    def test_v4_patterns_do_not_leak_a_backslash(self):
        for cue in self.CASES:
            with self.subTest(cue=cue):
                result = analyse(cue)
                outside = []
                for match in engine._TAG_TOKEN.finditer(result.masked):
                    if any(token.start() <= match.start() < token.end()
                           for token in engine.TOKEN_RE.finditer(result.masked)):
                        continue
                    outside.append(result.masked[match.start():match.start() + 12])
                self.assertEqual(outside, [], result.masked)
                self.assertEqual(roundtrip(result), cue)


class StrayMarkupTests(unittest.TestCase):
    """Truncated or mangled markup fragments must not leak into the dialogue."""

    CASES = (
        r"shita doukoku wa >< I hid my wounds",
        r"chan would talk D:<I remember the words",
        "لأسطورية رقم واحد </ i>.  إنها تتوعد",
        r"h sangat kecil... </ i>Hei, ayolah!",
        "amanka: \u554f\u554f\uff0c\u65b0\u5e74\u5feb\u8fce\uff01>w<b\u3000\u3000\u3000\u3000 \u5c31\u662f\u8fd9\u6837\u5012\u4e86\u5927\u7075\u3002",
        r"k!if A,   lx   * *< U     X KHow do you like this",
        r"ired, sir!u   u * < u *>Invaders",
        r"n   *a,   t   «^ s< i>h*a,   t   jf^ *< i>hWe eat",
        r"Now!Keropper!Nin!K<u ku!Whee!",
        r"n we're together, <B HU ^vie're^a^pair of Tools.",
        r"t it? Too late? >_<B-But...I see.",
        r"messages!narrator< B part >And so, the Mermaid P",
        r"friends, one by one.</i<.She thought hermaster woul",
        r"ang phuc Chocobi? </ b> Trang phuc </ b>Khong phai",
        r"the Modors Puzzle!</ B>Here you go, sandwich!",
        r"hest rank: F<E<D<C<B<A<SIt won't be a problem.",
        'glass of tequila."< font color="#B7950B">"Forget all',
        "\u30b5\u30e9\u30d0\u30c9\u30a2\u30eb\u3067\u4e00\u4e8b\u904b\u6587\u5b57\u306e\u5185\u5bb9\u306e\u76f8\u304f\u7d50\u7d42\u306b<i:\u4f8b\u306e\u7159\u3051\u305f\u3061\u3089\u3044\u3068\u3082\u3001",
    )

    # A leftover tag-shaped fragment: an opening bracket plus a known markup
    # name, or a closing slash plus one.  A lone `<` or `<A` is ordinary text.
    LEFTOVER = re.compile(r"</\s*(?:i|b|u|s|font|color|c|alpha|v|lang|size|br|o|u1|strike|shadow|blink|sub|super|underline|bold|italic)"
                          r"|<\s*(?:i|b|u|s|font|color|c|alpha|v|lang|size|br|o|u1|strike|shadow|blink|sub|super|underline|bold|italic)\b",
                          re.IGNORECASE)

    def test_stray_markup_is_masked_and_round_trips(self):
        for cue in self.CASES:
            with self.subTest(cue=cue):
                result = analyse(cue)
                self.assertFalse(result.skipped, cue)
                leftover = self.LEFTOVER.findall(engine.TOKEN_RE.sub("", result.masked))
                self.assertEqual(leftover, [], f"stray markup leaked: {result.masked!r}")
                self.assertEqual(roundtrip(result), cue)

    def test_inline_timing_tag_is_not_a_stray_fragment(self):
        result = analyse(r"<i:00:00:01.00>Hello")
        self.assertEqual(roundtrip(result), r"<i:00:00:01.00>Hello")
        self.assertNotIn("\u27ea", result.masked)

    def test_complete_tags_are_untouched_by_the_stray_path(self):
        for cue in ("<i>Hello</i>", "<font color=\uFF0000>red</font>"):
            with self.subTest(cue=cue):
                result = analyse(cue)
                self.assertEqual(roundtrip(result), cue)

    def test_comparison_is_left_translatable(self):
        for cue in ("5 < 3 and 7 > 2", "x < y"):
            with self.subTest(cue=cue):
                result = analyse(cue)
                self.assertNotIn("⟪NX_", result.masked)


class DocumentModeTests(unittest.TestCase):
    """Whole-file protection: metadata stays opaque, payloads are masked."""

    DOCUMENT = (
        "[Script Info]\nTitle: Test\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\n"
        "Style: Default,Arial,20\n\n[Events]\nFormat: Layer, Start, End, Style, Name, "
        "MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}Hello world\n"
        "Dialogue: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,{\\r}Second line\n"
        "Comment: ignore me\n"
    )

    def test_metadata_and_prefixes_are_not_translatable(self):
        result = analyse(self.DOCUMENT, ".ass")
        self.assertFalse(result.skipped)
        self.assertEqual(result.tokens["__document__"], True)
        for header in ("[Script Info]", "Title: Test", "Style: Default,Arial,20",
                       "Format: Layer, Start, End", "Comment: ignore me",
                       "Dialogue: 0,0:00:01.00"):
            # masked as placeholders, never exposed as translatable text
            self.assertNotIn(header, result.masked)
            self.assertIn(header, restore(result.masked, result.tokens))

    def test_document_roundtrip_is_lossless(self):
        result = analyse(self.DOCUMENT, ".ass")
        self.assertEqual(restore(result.masked, result.tokens), self.DOCUMENT)

    def test_document_translation_restores_payloads(self):
        result = analyse(self.DOCUMENT, ".ass")
        translated = result.masked.replace("Hello world", "Merhaba dünya")
        expected = self.DOCUMENT.replace("Hello world", "Merhaba dünya")
        self.assertEqual(restore(translated, result.tokens), expected)

    def test_document_leaves_no_tag_syntax_outside_placeholders(self):
        result = analyse(self.DOCUMENT, ".ass")
        stripped = re.sub(r"\u27eaNX_\d{4}\u27eb", "", result.masked)
        self.assertEqual(re.findall(r"\\[A-Za-z0-9]", stripped), [])

    def test_chained_r_and_timing_tags_roundtrip(self):
        cue = (r"{\r\fscy50\pos(320,50)\k20\t(0,200,\1c&H0AFDE7&)"
               r"\t(0,100,\fscy120)\t(100,200,\fscy100)}")
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(restore(result.masked, result.tokens), cue)
        self.assertNotIn("\\", result.masked)

    def test_single_event_line_is_treated_as_a_document(self):
        line = "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\an8}Hello"
        result = analyse(line, ".ass")
        self.assertEqual(result.tokens["__document__"], True)
        self.assertEqual(restore(result.masked, result.tokens), line)

    def test_bare_payload_is_still_a_cue(self):
        result = analyse(r"{\an8}Hello")
        self.assertFalse(result.tokens.get("__document__"))

    def test_document_still_rejects_injected_tags(self):
        result = analyse(self.DOCUMENT, ".ass")
        translated = result.masked.replace("Hello world", "{\i1}Merhaba")
        with self.assertRaises(ProtectionError):
            restore(translated, result.tokens)


class V5DeltaRegressionTests(unittest.TestCase):
    """Wave 19 shapes: SSA parenthesised arguments, valueless HTML attributes,
    stray closing tags, literal brace groups and non-ASCII control names."""

    def test_ssa_parenthesised_numeric_arguments(self):
        for cue in (r"{\frz(45)}Text", r"{\bord(3)}Text", r"{\blur(2)}Text",
                    r"{\K(60)}Text", r"{\kf(30)}Text", r"{\fscx(100)}Text",
                    r"{\alpha(80)}Text", r"{\1c(0000FF)}Text"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertEqual(result.masked, "\u27eaNX_0001\u27ebText", cue)
            self.assertEqual(roundtrip(result), cue)

    def test_html_tag_with_valueless_attribute(self):
        for cue in ("<Burst Link>Hello", "<big font>Hi", "<silver Crow>",
                    "<CALL ME BABY>", "<kinomania ARGS>Text"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("<", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_html_tag_with_named_attribute(self):
        result = analyse('<font colo=orange>Hello</font>')
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello\u27eaNX_0002\u27eb")
        self.assertEqual(roundtrip(result), '<font colo=orange>Hello</font>')

    def test_bracketed_dialogue_is_not_a_tag(self):
        # A `<` followed by a digit or a dash is dialogue punctuation, not markup.
        for cue in ("<17 Yaşında Erkek>", "<1.2.3！>", "<-互相校对->", "<D.D.D>",
                    "<3 hearts>", "5 < 3 and 7 > 2"):
            result = analyse(cue)
            self.assertEqual(result.masked, cue, cue)

    def test_stray_closing_tag_is_masked_not_rejected(self):
        for cue in ("</b>Hello", "Hello</b>", "</u>"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("</", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)
        result = analyse("</b>Hello")
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello")

    def test_mismatched_nesting_still_rejected(self):
        result = analyse("<i>Hello</b>")
        self.assertTrue(result.skipped)
        self.assertEqual(result.reason, "markup-nesting")

    def test_literal_brace_group_keeps_its_braces(self):
        for cue in ("{literal}", "{?text}", "{song title}"):
            result = analyse(cue)
            self.assertEqual(result.masked, cue, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_literal_group_masks_escapes_individually(self):
        cue = r"{（ダイ）勝てる！\u3000なぜだか\Nこいつ}"
        result = analyse(cue)
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), cue)
        self.assertNotIn("\\", result.masked)
        # The words around the controls stay translatable.
        self.assertIn("なぜだか", result.masked)
        self.assertIn("こいつ", result.masked)
        self.assertEqual(result.masked.count("\u27ea"), 4)

    def test_non_ascii_control_name_is_opaque(self):
        for cue in ("{с&H00333333}", "{îîë}"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_microdvd_tag_in_ssa(self):
        result = analyse("{y:i}Hello", ".ssa")
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebHello")
        self.assertEqual(roundtrip(result), "{y:i}Hello")

    def test_v5_override_shapes_round_trip(self):
        cues = [
            r"{\1cH&0000FB}Text", r"{\alpha&HAA&}Text", r"{\1c&H&0020ff}Text",
            r"{\3cD99437}Text", r"{\move(540,-150,540,050[,0,3000])}Text",
            r"{\1c52A74D}Text", r"{\1c508EE1}Text", r"{\1cAE7660}Text",
            r"{\3a&FFF&}Text", r"{\2c&88643E&}Text", r"{\1c&0000E0&}Text",
            r"{\spec0}Text", r"{\c&E51E3FE&}Text",
            r"{\1vc(46A8E0,46A8E0,0700BC,0700BC)}Text",
            r"{\1cHC5FCF3}Text", r"{\3c&FF0000&}Text", r"{\1c&Hffffff&}Text",
            r"{\alpha&HFF&}Text", r"{\1aHff&}Text", r"{\3c7859BC}Text",
            r"{\1c00003B}Text", r"{\1vc(&H56CE40&,&H000000&)}Text",
            r"{\boed0}Text", r"{\bordX}Text", r"{\alphaab}Text",
            r"{\move(10,376.10,389,0,150)}Text", r"{\fad(t1,t2)}Text",
            r"{\fscxy70}Text", r"{\fsc(100,100)}Text",
        ]
        for cue in cues:
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue, cue)

    def test_bracketed_parenthesis_is_absorbed(self):
        result = analyse(r"{\fad（300,300）}Text")
        self.assertEqual(result.masked, "\u27eaNX_0001\u27ebText")
        self.assertEqual(roundtrip(result), r"{\fad（300,300）}Text")

    def test_document_header_and_section_lines_stay_opaque(self):
        document = ("[Script Info]\n"
                    "For\u00e8m\u00e6t: Font\u00e6\u00f0\u00e5\u00e6\u00e6\u00e9,\n"
                    "Resync Info: [{'delta': 0:00.000}]\n"
                    "[Custom Info]\n"
                    "[Events]\n"
                    "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                    "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\\i1}Merhaba{\\i0}\n")
        result = analyse(document, ".ass")
        self.assertFalse(result.skipped)
        self.assertEqual(roundtrip(result), document)
        self.assertNotIn("For\u00e8m", result.masked)


if __name__ == "__main__":
    unittest.main()


class V6DeltaRegressionTests(unittest.TestCase):
    """Wave: the 526K-file V6 part-1 delta catalog (+1,837 known and +848
    suspicious/broken shapes).  Every shape is proven to round-trip
    byte-exactly and to leave no backslash or tag syntax in the masked
    dialogue."""

    def test_new_header_keys_are_metadata(self):
        for line in ("website:www.zimuzu.tv", "Sina Weibo:@zimuzu",
                     "翻譯: 踏歌行", "Topdate Details:", "logo:",
                     "style: p,方正准圆简体,23", "Translation Updated By: x",
                     "Timing Updated By: x", "tyle: Default,方正黑体_GBK,21",
                     "// 欢迎访问光荣字幕组 http: //bbs",
                     "Original edit: h", "ormat: Name, Fontname",
                     "Template:新版蓝色", "ScaleBorderandShadows: no",
                     "Sub by：名津流 （http: //bb",
                     "Original Sub:", "egisub Video Position:",
                     "Scroll Positin:", "Original Quality Checking:",
                     "校对: CHAINS", "時間軸: H&孖S 暗狼", "後期: マモル",
                     "校對: CHAINS", "時間軸: H&孖S 暗狼", "後期: マモル",
                     "Note: 手抄自 https://www.bilibili.com/video/BV1Fs411y78q",
                     "Script CN - UPdated By: kavenliang",
                     "Staff:翻译：Kyatana", "Fansub:雪铃动漫组× 流云",
                     "壓制: 風之殤",
                     "QNSUB: mysnoopy", "OCR & FIX: FWS",
                     "简体字幕修改: 炎之川", "字幕OCR者: fox2252",
                     "原字幕提供者: 金田聖戰團團長",
                     "Translation: Yogahu", "Proofing: Yogahu",
                     "FPS: 23.976"):
            self.assertTrue(is_metadata_line(line), line)
        # Dialogue lines and unknown keys must stay translatable.
        self.assertFalse(is_metadata_line(
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hi"))
        self.assertFalse(is_metadata_line("Title: Test"))
        self.assertFalse(is_metadata_line("Something Else: hi"))


    def test_digit_leading_bare_attribute_tags_are_protected_whole(self):
        # `<creole 101>` / `<ostanuvaat 4 kilometri …>` / `<ne gledam …>` — the
        # tag name is valid but the attribute starts with a digit or carries
        # free-form punctuation, which the strict attr regexes cannot parse.
        for cue in ("<creole 101>Hello</creole>",
                    "<ostanuvaat 4 kilometri do celta>Hello</ostanuvaat>",
                    "<ne gledam nisto, povtoruvam negledam nisto>Hello</ne>"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("<", result.masked, cue)
            self.assertNotIn(">", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_dialogue_angle_bracket_fragments_stay_literal(self):
        # `<D.D.D>`, `<17 Yaşında Erkek>` etc. are dialogue punctuation, never
        # markup — they must survive untouched.
        for cue in ("<D.D.D>", "<17 Yaşında Erkek>", "<1.2.3！>",
                    "<-互相校对->", "<3 hearts>", "5 < 3 and 7 > 2"):
            result = analyse(cue)
            self.assertEqual(result.masked, cue, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_cjk_tag_names_are_opaque(self):
        # `<翼>`, `<真宵>`, `<月火>` ... non-ASCII override-tag names must be
        # protected verbatim, never leaked into the dialogue.
        for cue in (r"{翼}Hello", r"{真宵}Hello", r"{月火}Hello",
                    r"{撫子}Hello", r"{駿河}Hello", r"{黒儀}Hello",
                    r"{余弦}Hello", r"{火怜}Hello", r"{余接}Hello",
                    r"{安8}Hello", r"{也fs14}Hello", r"{波斯(310,50)}Hello",
                    r"{波rd1}Hello", r"{伯德1}Hello", r"{夏德1}Hello"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_case_variant_tags_are_style_not_opaque(self):
        # `<Bord1>`/`<Shad1>`/`<Fs18>`/`<An8>`/`<Fn方正黑体简体>` — the catalogue's
        # case-variant override tags must parse as their real families, not be
        # reported as unverified aliens.
        for cue in (r"{Bord1}Hello", r"{Shad1}Hello", r"{Fs18}Hello",
                    r"{An8}Hello", r"{Fn方正黑体简体}Hello",
                    r"{Fs14}Hello", r"{Fs20}Hello", r"{FSP2}Hello",
                    r"{Blur0}Hello", r"{Shad0}Hello", r"{Fs35}Hello",
                    r"{An1}Hello", r"{Shad2}Hello", r"{Fs16}Hello",
                    r"{Fn方正兰亭黑简体}Hello"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_residual_backslash_fragments_round_trip(self):
        # `RESIDUAL_BSLASH` rows: dangling backslashes, stray `]`/`}`/`[` fragments.
        for cue in (r"{An8}{Fs18}Hello",
                    r"{Fs18}{fsp2}fn方正兰亭黑简体{b0}{an8}Hello",
                    r"{an8}{pos(2)}Hello",
                    r"{fs16}Hello",
                    r"{an9]只为等待着我爱的男人\N{\fn方正综艺_GBK}{fs14}Hello",
                    r"{fs20}家裡蹲青年孤單的死",
                    r"\an9}*但我永远在你身边*\N{\fn微软雅黑",
                    r"{fs15}{b0}{bord0}{shad0}{move(0,0)}Hello",
                    r"{fs14}{1c&HFFBB77}Hello",
                    r"{an4}{fn方正启体简体}{fs17}{bord0}{shad0}Hello",
                    r"{fs16}{fn方正兰亭黑}Hello",
                    r"{fs14}{b1}Hello",
                    "{\\an8}{\\fscx118}{\\fscy203}{\\frz3.3{\\",
                    r"{fn黑体}{fs14}Hello",
                    r"{fe134}Hello"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_ssa_parenthesised_and_bare_style_args(self):
        # `.ssa` parenthesised numeric args and bare style switches.
        for cue in (r"{fsp(-2)}Hello", r"{frz0\frz10\frz-5\frz0))}Hello",
                    r"{fe}Hello", r"{fscy}Hello", r"{s0}Hello",
                    r"{K}Hello", r"{c&E0E3F6}Hello", r"{c&F0DDF0}Hello",
                    r"{3c000000}Hello", r"{alphaBF}Hello", r"{1c000000}Hello"):
            result = analyse(cue, "ssa")
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_new_override_tag_shapes(self):
        # New `ass_override_tag` shapes from the catalogue.
        for cue in (r"{alpha&FF)))))))}Hello",
                    r"{fscx100,fscy100}Hello",
                    r"{alpha&DD}Hello",
                    r"{c&0xCFCCE&}Hello",
                    r"{fs18))))}Hello",
                    r"{4c&19600&}Hello",
                    r"{1vc(HCDCDCD,HCDCDCD,H00BB00,H00BB00)}Hello",
                    r"{cHCDCDCD}Hello",
                    r"{fsp2.63e4}Hello",
                    r"{alpha&12A}Hello",
                    r"{frz360))))))))))}Hello",
                    r"{frz)}Hello",
                    r"{blur0.6)))))}Hello",
                    r"{c&0xECE8FB&}Hello",
                    r"{fad(200 200)}Hello",
                    r"{alpha&F9F&}Hello",
                    r"{alpha&FF)))))}Hello",
                    r"{alpha&12H)}Hello",
                    r"{bi}Hello",
                    r"{cHCDCDCD)}Hello",
                    r"{3c195FF)}Hello",
                    r"{alpha&12)}Hello",
                    r"{alphar0}Hello",
                    r"{1cECE8FB}Hello",
                    r"{alpha&FFH}Hello",
                    r"{alpha&FFH)}Hello",
                    r"{c&H992D9D&}Hello",
                    r"{1c000FE1}Hello",
                    r"{3c00FFFFFF}Hello",
                    r"{3c00D5AAFF}Hello"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("\\", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_placeholder_var_and_unicode_controls_are_preserved(self):
        # `placeholder_var` (%-s, %...s, %--i) and `unicode_control` rows.
        for cue in ("%-s", "%...s", "%--i",
                    "Hello\u206eWorld", "Hello\u0010World", "Hello\u0602World",
                    "Hello\u007fWorld", "Hello\u0017World"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_malformed_angle_fragments(self):
        # `MALFORMED_ANGLE` rows: digit/letter content inside angle brackets.
        for cue in ("<2001太空漫游>", "<21st Century Breakdown> Green",
                    "<99 Problems>"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_malformed_angle_stays_literal_for_dialogue(self):
        # `MALFORMED_ANGLE` fragments are not valid tags; keep them literal.
        for cue in ("<D.D.D>", "<1.2.3！>", "<3 hearts>",
                    "5 < 3 and 7 > 2"):
            result = analyse(cue)
            self.assertEqual(roundtrip(result), cue)

    def test_new_html_xml_tags_are_protected(self):
        # New `html_xml_tag` shapes (528 .ass + 27 .ssa).  Unknown custom tags
        # must be masked whole, never leaked as dialogue.
        for cue in ("<selector>Hello</selector>", "<grow>Hello</grow>",
                    "<lrig>Hello</lrig>", "<open>Hello</open>",
                    "<shift>Hello</shift>", "<wixoss>Hello</wixoss>",
                    "<spell>Hello</spell>", "<haniel>Hello</haniel>",
                    "<rats>Hello</rats>",
                    "<wizard>Hello</wizard>", "<tide>Hello</tide>",
                    "<michael>Hello</michael>", "<ener>Hello</ener>",
                    "<rataibu>Hello</rataibu>", "<sandalphon>Hello</sandalphon>",
                    "<ladykiller>Hello</ladykiller>", "<pilgrim>Hello</pilgrim>",
                    "<trouble>Hello</trouble>", "<sister>Hello</sister>",
                    "<realizer>Hello</realizer>", "<zaphkiel>Hello</zaphkiel>",
                    "<sephira>Hello</sephira>", "<goetia>Hello</goetia>",
                    "<berserk>Hello</berserk>", "<zodiac>Hello</zodiac>",
                    "<n2>Hello</n2>", "<geofront>Hello</geofront>",
                    "<guf>Hello</guf>", "<ego>Hello</ego>",
                    "<banish>Hello</banish>", "<phantom>Hello</phantom>",
                    "<level5>Hello</level5>", "<draw>Hello</draw>",
                    "<blind>Hello</blind>", "<kaleidoscope>Hello</kaleidoscope>",
                    "<level6>Hello</level6>", "<honest>Hello</honest>",
                    "<dalet>Hello</dalet>", "<spec>Hello</spec>",
                    "<elasticity>Hello</elasticity>", "<fraxnius>Hello</fraxnius>",
                    "<nibeelcole>Hello</nibeelcole>", "<run>Hello</run>",
                    "<arts>Hello</arts>",
                    "<blackbird>Hello</blackbird>", "<date>Hello</date>",
                    "<territory>Hello</territory>", "<signi>Hello</signi>",
                    "<art>Hello</art>", "<fearless>Hello</fearless>",
                    "<original>Hello</original>", "<yggd>Hello</yggd>",
                    "<sephirot>Hello</sephirot>", "<adamasphere>Hello</adamasphere>",
                    "<bandersnatch>Hello</bandersnatch>",
                    "<rebirth>Hello</rebirth>", "<elder>Hello</elder>",
                    "<use>Hello</use>"):
            result = analyse(cue)
            self.assertFalse(result.skipped, cue)
            self.assertNotIn("<", result.masked, cue)
            self.assertEqual(roundtrip(result), cue)

    def test_ssa_header_keys_stay_literal(self):
        # `.ssa` header keys (QNSUB, OCR & FIX, FPS, …) are metadata, not cues.
        for cue in ("QNSUB: mysnoopy", "OCR & FIX: FWS", "简体字幕修改: 炎之川",
                    "字幕OCR者: fox2252", "原字幕提供者: 金田聖戰團團長",
                    "Translation: Yogahu", "Proofing: Yogahu", "FPS: 23.976"):
            result = analyse(cue, "ssa")
            self.assertFalse(result.skipped, cue)
            self.assertEqual(roundtrip(result), cue)
