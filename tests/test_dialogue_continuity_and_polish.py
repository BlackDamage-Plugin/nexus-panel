"""Offline stdlib-only tests for dialogue continuity and Turkish subtitle polish."""
from __future__ import annotations

import importlib.util
import math
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    # processor/__init__.py eagerly imports the production pipeline and optional
    # dependencies. Load only the requested isolated module for a true offline test.
    fullname = "_offline_" + name
    spec = importlib.util.spec_from_file_location(fullname, ROOT / "processor" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[fullname] = module
    spec.loader.exec_module(module)
    return module


continuity = _load("dialogue_continuity")
polish = _load("turkish_subtitle_polish")
ContinuityTracker = continuity.ContinuityTracker
smart_wrap = polish.smart_wrap_turkish_ass
compute_cps = polish.compute_cps
detect = polish.detect_untranslated_or_mixed


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.tracker = ContinuityTracker()

    def test_empty_tracker_block(self):
        self.assertEqual(self.tracker.build_continuity_block(), "")

    def test_records_one_pair(self):
        self.tracker.record_batch(["Hello"], ["Merhaba"])
        self.assertEqual(len(self.tracker.history), 1)
        self.assertEqual(self.tracker.history[0]["en"], "Hello")
        self.assertEqual(self.tracker.history[0]["tr"], "Merhaba")

    def test_last_four_meaningful_pairs_across_batches(self):
        self.tracker.record_batch(["one", "two", "three"], ["bir", "iki", "üç"])
        self.tracker.record_batch(["four", "five", "six"], ["dört", "beş", "altı"])
        self.assertEqual([row["en"] for row in self.tracker.history], ["three", "four", "five", "six"])

    def test_skips_empty_and_ass_only_pairs(self):
        self.tracker.record_batch(["", r"{\an8}", "Hello"], ["", r"{\i1}", "Merhaba"])
        self.assertEqual(len(self.tracker.history), 1)
        self.assertEqual(self.tracker.history[0]["en"], "Hello")

    def test_skips_punctuation_only_pairs(self):
        self.tracker.record_batch(["...", "?!", "Hello"], ["...", "?!", "Merhaba"])
        self.assertEqual(len(self.tracker.history), 1)

    def test_keeps_pair_when_only_one_side_meaningful(self):
        self.tracker.record_batch(["Hello", ""], ["", "Merhaba"])
        self.assertEqual(len(self.tracker.history), 2)
        self.assertEqual(self.tracker.history[0]["tr"], "")
        self.assertEqual(self.tracker.history[1]["en"], "")

    def test_speaker_alignment(self):
        self.tracker.record_batch(["A", "B"], ["Bir", "İki"], ["Ayşe", "Mehmet"])
        self.assertEqual([row["speaker"] for row in self.tracker.history], ["Ayşe", "Mehmet"])

    def test_speakers_shorter_than_lines(self):
        self.tracker.record_batch(["A", "B"], ["Bir", "İki"], ["Ayşe"])
        self.assertEqual(self.tracker.history[1]["speaker"], None)

    def test_speakers_mapping_and_single_string(self):
        self.tracker.record_batch(["A", "B"], ["Bir", "İki"], {1: "Mehmet"})
        self.assertEqual(self.tracker.history[1]["speaker"], "Mehmet")
        self.tracker.record_batch(["C", "D"], ["Üç", "Dört"], "Ayşe")
        self.assertEqual(self.tracker.history[-1]["speaker"], "Ayşe")

    def test_accepts_generator_inputs(self):
        self.tracker.record_batch((x for x in ["A", "B"]), (x for x in ["Bir", "İki"]))
        self.assertEqual(len(self.tracker.history), 2)

    def test_accepts_single_string_inputs(self):
        self.tracker.record_batch("Hello", "Merhaba", "Ayşe")
        self.assertEqual(self.tracker.history[0]["speaker"], "Ayşe")

    def test_strips_ass_tags_from_history(self):
        self.tracker.record_batch([r"{\an8}Hello{\i1}"], [r"{\pos(1,2)}Merhaba{\i0}"])
        self.assertEqual(self.tracker.history[0]["en"], "Hello")
        self.assertEqual(self.tracker.history[0]["tr"], "Merhaba")

    def test_normalizes_ass_line_and_hard_space_controls(self):
        self.tracker.record_batch([r"Hello\Nworld\hagain"], [r"Merhaba\ndünya\hagain"])
        self.assertEqual(self.tracker.history[0]["en"], "Hello world again")
        self.assertEqual(self.tracker.history[0]["tr"], "Merhaba dünya again")

    def test_strips_nested_balanced_ass_blocks(self):
        self.assertEqual(continuity.strip_ass_tags(r"A{outer{inner}tail}B"), "AB")

    def test_profile_stores_gender_and_register(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.assertEqual(self.tracker.profiles["ayşe"]["gender"], "female")
        self.assertEqual(self.tracker.profiles["ayşe"]["default_register"], "sen")

    def test_profile_normalizes_turkish_gender(self):
        self.tracker.set_character_profile("Ayşe", "kadın", "samimi")
        self.assertEqual(self.tracker.profiles["ayşe"]["gender"], "female")
        self.assertEqual(self.tracker.profiles["ayşe"]["default_register"], "sen")

    def test_profile_normalizes_formal_aliases(self):
        self.tracker.set_character_profile("Mehmet", "erkek", "formal")
        self.assertEqual(self.tracker.get_register("Mehmet"), "siz")

    def test_profile_default_is_locked(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.tracker.record_batch(["How are you?"], ["Nasılsınız?"], ["Ayşe"])
        self.assertEqual(self.tracker.get_register("Ayşe"), "sen")
        self.assertEqual(len(self.tracker.register_conflicts), 1)

    def test_infer_sen_pronoun(self):
        self.assertEqual(self.tracker.infer_register("Sen nasılsın?"), "sen")

    def test_infer_siz_pronoun(self):
        self.assertEqual(self.tracker.infer_register("Siz nasılsınız?"), "siz")

    def test_infer_informal_suffix(self):
        self.assertEqual(self.tracker.infer_register("Geldin mi?"), "sen")

    def test_infer_formal_suffix(self):
        self.assertEqual(self.tracker.infer_register("Geldiniz mi?"), "siz")

    def test_infer_question_auxiliaries(self):
        self.assertEqual(self.tracker.infer_register("Bunu yapar mısın?"), "sen")
        self.assertEqual(self.tracker.infer_register("Bunu yapar mısınız?"), "siz")

    def test_infer_imperatives(self):
        self.assertEqual(self.tracker.infer_register("Lütfen gel."), "sen")
        self.assertEqual(self.tracker.infer_register("Lütfen gelin."), "siz")

    def test_infer_neutral(self):
        self.assertIsNone(self.tracker.infer_register("Teşekkür ederim."))

    def test_infer_mixed_register(self):
        self.assertEqual(self.tracker.infer_register("Sen ve siz burada mısınız?"), "mixed")

    def test_does_not_treat_sensiz_as_pronoun(self):
        self.assertIsNone(self.tracker.infer_register("Sensiz kaldım."))

    def test_optative_words_are_not_second_person(self):
        self.assertIsNone(self.tracker.infer_register("Olsun, kalsın, kesin."))

    def test_register_lock_tracks_first_observed_speaker(self):
        self.tracker.record_batch(["A", "B"], ["Nasılsın?", "Nasılsınız?"], ["Ayşe", "Ayşe"])
        self.assertEqual(self.tracker.get_register("Ayşe"), "sen")
        self.assertEqual(len(self.tracker.register_conflicts), 1)

    def test_global_register_is_mixed_for_different_speakers(self):
        self.tracker.record_batch(["A", "B"], ["Nasılsın?", "Nasılsınız?"], ["Ayşe", "Mehmet"])
        self.assertEqual(self.tracker.global_register, "mixed")

    def test_build_block_contains_english_turkish_and_speaker(self):
        self.tracker.record_batch(["Hello"], ["Merhaba"], ["Ayşe"])
        block = self.tracker.build_continuity_block()
        self.assertIn("Ayşe", block)
        self.assertIn("EN: Hello", block)
        self.assertIn("TR: Merhaba", block)

    def test_build_block_strips_tags_again(self):
        self.tracker.record_batch([r"{\an8}Hello"], [r"{\i1}Merhaba{\i0}"])
        block = self.tracker.build_continuity_block()
        self.assertNotIn("{", block)
        self.assertNotIn("\\an8", block)

    def test_build_block_respects_default_limit(self):
        self.tracker.record_batch(["x" * 1000] * 4, ["y" * 1000] * 4)
        self.assertLessEqual(len(self.tracker.build_continuity_block()), 450)

    def test_build_block_respects_custom_limit(self):
        self.tracker.record_batch(["Hello"], ["Merhaba"])
        self.assertLessEqual(len(self.tracker.build_continuity_block(max_chars=20)), 20)

    def test_build_block_zero_limit(self):
        self.tracker.record_batch(["Hello"], ["Merhaba"])
        self.assertEqual(self.tracker.build_continuity_block(max_chars=0), "")

    def test_next_speaker_profile_is_in_block(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        block = self.tracker.build_continuity_block(next_speakers=["Ayşe"])
        self.assertIn("Ayşe=sen", block)
        self.assertIn("gender=female", block)

    def test_next_speaker_unknown_is_explicit(self):
        block = self.tracker.build_continuity_block(next_speakers=["Bilinmeyen"])
        self.assertIn("Bilinmeyen=belirsiz", block)

    def test_reset_clears_history_profiles_and_registers(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.tracker.record_batch(["Hello"], ["Nasılsın?"], ["Ayşe"])
        self.tracker.reset()
        self.assertEqual(self.tracker.history, [])
        self.assertEqual(self.tracker.profiles, {})
        self.assertIsNone(self.tracker.last_register)
        self.assertEqual(self.tracker.build_continuity_block(), "")

    def test_reset_can_preserve_profiles(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.tracker.reset(clear_profiles=False)
        self.assertEqual(self.tracker.get_register("Ayşe"), "sen")

    def test_history_aliases_and_mapping_access(self):
        self.tracker.record_batch(["Hello"], ["Merhaba"], ["Ayşe"])
        self.assertIs(self.tracker.window, self.tracker.history)
        self.assertEqual(self.tracker.history[0]["english"], "Hello")
        self.assertEqual(self.tracker.history[0].turkish, "Merhaba")

    def test_module_level_infer_register(self):
        self.assertEqual(continuity.infer_register("SİZ nasılsınız?"), "siz")

    def test_infer_register_ignores_ass_tag_words(self):
        self.assertIsNone(self.tracker.infer_register(r"{\fnSen}Merhaba"))

    def test_global_register_updates_from_direct_inference(self):
        self.tracker.infer_register("Sen nasılsın?")
        self.assertEqual(self.tracker.register, "sen")
        self.assertIn("sen", self.tracker.build_continuity_block())

    def test_conflicts_are_not_added_for_different_speakers(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.tracker.set_character_profile("Mehmet", "male", "siz")
        self.tracker.record_batch(["A", "B"], ["Nasılsın?", "Nasılsınız?"], ["Ayşe", "Mehmet"])
        self.assertEqual(self.tracker.register_conflicts, [])

    def test_mixed_line_updates_global_lock(self):
        self.tracker.infer_register("Sen ve siz burada mısınız?")
        self.assertEqual(self.tracker.global_register, "mixed")
        self.assertEqual(self.tracker.last_register, "mixed")

    def test_mixed_line_records_speaker_conflict(self):
        self.tracker.set_character_profile("Ayşe", "female", "sen")
        self.tracker.record_batch(["A"], ["Sen ve siz burada mısınız?"], ["Ayşe"])
        self.assertEqual(self.tracker.register_conflicts[0]["found"], "mixed")
        self.assertEqual(self.tracker.get_register("Ayşe"), "sen")

    def test_neutral_gorusuruz_is_not_formal(self):
        self.assertIsNone(self.tracker.infer_register("Görüşürüz."))

    def test_formal_possessive_and_informal_possessive(self):
        self.assertEqual(self.tracker.infer_register("Telefonunuz nerede?"), "siz")
        self.assertEqual(self.tracker.infer_register("Telefonun nerede?"), "sen")

    def test_reset_restores_window_alias(self):
        window = self.tracker.window
        self.tracker.record_batch(["A"], ["Bir"])
        self.tracker.reset()
        self.assertIs(self.tracker.window, window)
        self.assertEqual(window, [])

    def test_speaker_casefold_handles_turkish_i(self):
        self.tracker.set_character_profile("Işık", "female", "siz")
        self.assertEqual(self.tracker.get_register("IŞIK"), "siz")

    def test_speaker_mapping_string_indices(self):
        self.tracker.record_batch(["A", "B"], ["Bir", "İki"], {"1": "Ayşe"})
        self.assertEqual(self.tracker.history[1]["speaker"], "Ayşe")

    def test_single_speaker_mapping(self):
        self.tracker.record_batch(["A", "B"], ["Bir", "İki"], {"name": "Ayşe"})
        self.assertEqual([row["speaker"] for row in self.tracker.history], ["Ayşe", "Ayşe"])


class WrappingTests(unittest.TestCase):
    def test_short_line_unchanged(self):
        self.assertEqual(smart_wrap("Merhaba dünya."), "Merhaba dünya.")

    def test_exact_limit_unchanged(self):
        text = "a" * 42
        self.assertEqual(smart_wrap(text), text)

    def test_43_visible_chars_wraps(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on"
        self.assertGreater(len(text), 42)
        self.assertIn(r"\N", smart_wrap(text))

    def test_punctuation_priority(self):
        text = "Bunu hemen yapmalıyız, çünkü zamanımız kalmadı ve bekleyemeyiz."
        result = smart_wrap(text)
        self.assertIn(r",\N", result)

    def test_conjunction_ama(self):
        text = "Burada uzun süre bekledik ama kimse dönmedi ve artık gitmeliyiz."
        self.assertIn(r"\Nama", smart_wrap(text))

    def test_conjunction_fakat(self):
        text = "Burada uzun süre bekledik fakat kimse dönmedi ve artık gitmeliyiz."
        self.assertIn(r"\Nfakat", smart_wrap(text))

    def test_conjunction_cunku(self):
        text = "Burada uzun süre bekledik çünkü kimse dönmedi ve artık gitmeliyiz."
        self.assertIn(r"\Nçünkü", smart_wrap(text))

    def test_conjunction_ancak(self):
        text = "Burada uzun süre bekledik ancak kimse dönmedi ve artık gitmeliyiz."
        self.assertIn(r"\Nancak", smart_wrap(text))

    def test_conjunction_ve(self):
        text = "Burada uzun süre bekledik ve kimse dönmedi artık gitmeliyiz."
        self.assertIn(r"\Nve", smart_wrap(text))

    def test_conjunction_diye(self):
        text = "Burada uzun süre bekledik diye kimse dönmedi artık gitmeliyiz."
        self.assertIn(r"\Ndiye", smart_wrap(text))

    def test_conjunction_sonra(self):
        text = "Burada uzun süre bekledik sonra kimse dönmedi artık gitmeliyiz."
        self.assertIn(r"\Nsonra", smart_wrap(text))

    def test_balanced_whitespace_when_no_natural_marker(self):
        text = "bir iki üç dört beş altı yedi sekiz dokuz on onbir oniki"
        result = smart_wrap(text)
        left, right = result.split(r"\N")
        self.assertLessEqual(abs(len(left) - len(right)), 8)

    def test_no_single_word_orphan_when_possible(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on onbir son"
        result = smart_wrap(text)
        lines = result.split(r"\N")
        self.assertTrue(all(len(line.split()) > 1 for line in lines))

    def test_ass_tags_are_exactly_preserved(self):
        tags = [r"{\pos(10,20)}", r"{\i1}", r"{\i0}"]
        text = tags[0] + "Bir iki üç dört beş altı yedi sekiz dokuz on " + tags[1] + "onbir oniki" + tags[2]
        result = smart_wrap(text)
        self.assertEqual(re.findall(r"\{[^{}]*\}", result), tags)

    def test_tag_characters_not_counted(self):
        text = r"{\pos(999,999)\an8\bord4\shad2}Merhaba dünya."
        self.assertEqual(smart_wrap(text), text)

    def test_inline_tag_does_not_block_wrap(self):
        text = r"Bir iki üç dört beş altı {\i1}yedi sekiz dokuz on onbir oniki{\i0}"
        result = smart_wrap(text)
        self.assertIn(r"\N", result)
        self.assertIn(r"{\i1}", result)
        self.assertIn(r"{\i0}", result)

    def test_nested_tag_is_preserved(self):
        text = r"{outer{inner}tail}Bir iki üç dört beş altı yedi sekiz dokuz on onbir"
        result = smart_wrap(text)
        self.assertIn(r"{outer{inner}tail}", result)

    def test_existing_line_break_is_preserved(self):
        text = r"Merhaba\Ndünya"
        self.assertEqual(smart_wrap(text), text)

    def test_max_lines_one_returns_original(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on onbir oniki"
        self.assertEqual(smart_wrap(text, max_lines=1), text)

    def test_three_lines_when_needed(self):
        text = " ".join(["kelime"] * 25)
        result = smart_wrap(text, max_line_chars=20, max_lines=3)
        self.assertLessEqual(result.count(r"\N"), 2)
        self.assertGreaterEqual(result.count(r"\N"), 1)

    def test_unbreakable_word_not_split(self):
        text = "a" * 60
        self.assertEqual(smart_wrap(text), text)

    def test_idempotent(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on onbir oniki"
        once = smart_wrap(text)
        self.assertEqual(smart_wrap(once), once)

    def test_hard_space_escape_preserved(self):
        text = r"Bir iki üç dört beş\haltı yedi sekiz dokuz on onbir oniki"
        result = smart_wrap(text)
        self.assertIn(r"\h", result)

    def test_empty_and_none(self):
        self.assertEqual(smart_wrap(""), "")
        self.assertEqual(smart_wrap(None), "")

    def test_unicode_characters_count_once(self):
        text = "ş" * 42
        self.assertEqual(smart_wrap(text), text)

    def test_no_extra_lines_when_already_at_limit(self):
        text = r"Bir iki üç dört beş altı yedi sekiz dokuz on\Nonbir oniki"
        self.assertEqual(smart_wrap(text, max_line_chars=10, max_lines=2), text)

    def test_tags_only_unchanged(self):
        text = r"{\an8}{\pos(1,2)}"
        self.assertEqual(smart_wrap(text), text)

    def test_invalid_limits_are_safe(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on"
        self.assertEqual(smart_wrap(text, max_line_chars=0), text)
        self.assertEqual(smart_wrap(text, max_lines=0), text)

    def test_visible_line_lengths_respect_limit_when_feasible(self):
        text = "Bir iki üç dört beş altı yedi sekiz dokuz on onbir oniki"
        result = smart_wrap(text)
        self.assertTrue(all(len(line) <= 42 for line in result.split(r"\N")))

    def test_punctuation_stays_with_previous_line(self):
        text = "Bir iki üç dört beş altı yedi, sekiz dokuz on onbir oniki onüç"
        result = smart_wrap(text)
        self.assertTrue(result.split(r"\N")[0].endswith(","))

    def test_hard_space_is_not_a_break_candidate(self):
        text = r"Bir iki üç dört beş\haltı yedi sekiz dokuz on onbir oniki"
        result = smart_wrap(text)
        self.assertNotIn(r"\h\N", result)
        self.assertNotIn(r"\N\h", result)

    def test_literal_line_escape_inside_ass_tag_is_untouched(self):
        text = r"{\fnA\NB}Bir iki üç dört beş altı yedi sekiz dokuz on onbir"
        result = smart_wrap(text)
        self.assertTrue(result.startswith(r"{\fnA\NB}"))

    def test_natural_boundary_that_exceeds_limit_is_skipped(self):
        text = "Bunu hemen yapmalıyız, çünkü zamanımız kalmadı ve artık bekleyemeyiz."
        result = smart_wrap(text)
        self.assertTrue(all(len(line) <= 42 for line in result.split(r"\N")))

    def test_long_text_uses_available_max_lines(self):
        text = " ".join(["kelime"] * 14)
        result = smart_wrap(text, max_line_chars=20, max_lines=5)
        self.assertLessEqual(result.count(r"\N"), 4)
        self.assertTrue(all(len(line) <= 20 for line in result.split(r"\N")))

    def test_ass_blocks_are_not_counted_in_custom_limit(self):
        text = r"{\pos(10,20)}Bir iki üç dört beş{\i0}"
        self.assertEqual(smart_wrap(text, max_line_chars=19), text)

    def test_punctuation_before_closing_quote(self):
        text = 'Burada uzun süre bekledik ve "Merhaba!" sonra kimse geri dönmedi.'
        result = smart_wrap(text)
        self.assertIn('!"' + r"\N", result)

    def test_after_conjunction_when_before_would_exceed_limit(self):
        text = "Bunu hemen yapmalıyız, çünkü zamanımız kalmadı ve artık bekleyemeyiz."
        result = smart_wrap(text)
        self.assertIn('çünkü' + r"\N", result)
        self.assertTrue(all(len(line) <= 42 for line in result.split(r"\N")))


class CPSTests(unittest.TestCase):
    def test_basic_cps(self):
        self.assertEqual(compute_cps("Merhaba", 2), 3.5)

    def test_tags_not_counted(self):
        self.assertEqual(compute_cps(r"{\an8}Merhaba{\i0}", 2), 3.5)

    def test_line_escape_not_counted(self):
        self.assertEqual(compute_cps(r"Merhaba\Ndünya", 2), 6.0)

    def test_hard_space_counts_as_one(self):
        self.assertEqual(compute_cps(r"A\hB", 1), 3.0)

    def test_ok_at_twenty(self):
        result = compute_cps("a" * 20, 1)
        self.assertEqual(result.status, "ok")

    def test_fast_between_twenty_and_twenty_five(self):
        result = compute_cps("a" * 21, 1)
        self.assertEqual(result.status, "fast")

    def test_fast_at_twenty_five(self):
        result = compute_cps("a" * 25, 1)
        self.assertEqual(result.status, "fast")

    def test_too_fast_above_twenty_five(self):
        result = compute_cps("a" * 26, 1)
        self.assertEqual(result.status, "too_fast")

    def test_zero_duration_safe(self):
        self.assertEqual(compute_cps("Merhaba", 0), 0.0)

    def test_negative_duration_safe(self):
        self.assertEqual(compute_cps("Merhaba", -1), 0.0)

    def test_invalid_duration_safe(self):
        self.assertEqual(compute_cps("Merhaba", "bad"), 0.0)

    def test_empty_text(self):
        self.assertEqual(compute_cps("", 2), 0.0)

    def test_unicode_counts_codepoints(self):
        self.assertEqual(compute_cps("şğü", 1), 3.0)

    def test_mapping_access(self):
        result = compute_cps("Merhaba", 2)
        self.assertEqual(result["cps"], 3.5)
        self.assertEqual(result["status"], "ok")

    def test_tuple_unpacking(self):
        value, status = compute_cps("Merhaba", 2)
        self.assertEqual((value, status), (3.5, "ok"))

    def test_float_compatibility(self):
        result = compute_cps("Merhaba", 2)
        self.assertIsInstance(result, float)
        self.assertTrue(result < 4)

    def test_band_aliases(self):
        result = compute_cps("a" * 22, 1)
        self.assertEqual(result.band, "fast")
        self.assertEqual(result["band"], "fast")
        self.assertEqual(result.get("band"), "fast")
        self.assertIn("band", result)

    def test_nonfinite_duration_safe(self):
        self.assertEqual(compute_cps("Merhaba", math.inf), 0.0)
        self.assertEqual(compute_cps("Merhaba", math.nan), 0.0)

    def test_visible_count_keeps_internal_spaces(self):
        self.assertEqual(polish.visible_char_count("Merhaba dünya"), 13)


class DetectionTests(unittest.TestCase):
    def test_identical_english_is_untranslated(self):
        result = detect("Hello there", "Hello there")
        self.assertTrue(result)
        self.assertTrue(result.untranslated)

    def test_turkish_translation_is_clean(self):
        self.assertFalse(detect("Hello", "Merhaba"))

    def test_mixed_english_is_flagged(self):
        result = detect("I will protect you", "Seni protect edeceğim")
        self.assertTrue(result)
        self.assertTrue(result.mixed)

    def test_protected_term_is_not_flagged(self):
        self.assertFalse(detect("Use the Neural Link", "Neural Link kullan", protected_terms=["Neural Link"]))

    def test_character_name_is_not_flagged(self):
        self.assertFalse(detect("John came", "John geldi", character_names=["John"]))

    def test_multiword_character_name(self):
        self.assertFalse(detect("John Smith came", "John Smith geldi", character_names=["John Smith"]))

    def test_honorific_san(self):
        self.assertFalse(detect("Naruto-san", "Naruto-san"))

    def test_honorific_kun(self):
        self.assertFalse(detect("Naruto-kun", "Naruto-kun, nasılsın?"))

    def test_honorific_chan(self):
        self.assertFalse(detect("Sakura-chan", "Sakura-chan geldi"))

    def test_honorific_sama(self):
        self.assertFalse(detect("Orochimaru-sama", "Orochimaru-sama geldi"))

    def test_honorific_senpai(self):
        self.assertFalse(detect("Takashi-senpai", "Takashi-senpai geldi"))

    def test_standalone_honorific(self):
        self.assertFalse(detect("Senpai", "Senpai"))

    def test_interjection_hey(self):
        self.assertFalse(detect("Hey!", "Hey! Nasılsın?"))

    def test_interjection_ok(self):
        self.assertFalse(detect("OK", "OK"))

    def test_interjection_ah(self):
        self.assertFalse(detect("Ah!", "Ah! Merhaba"))

    def test_empty_translation_is_untranslated(self):
        self.assertTrue(detect("Hello there", "").untranslated)

    def test_empty_source_and_translation_clean(self):
        self.assertFalse(detect("", ""))

    def test_ass_tags_are_ignored(self):
        self.assertFalse(detect(r"{\an8}Hello", r"{\i1}Merhaba{\i0}"))

    def test_source_overlap_uncommon_word_is_flagged(self):
        result = detect("This was unexpected", "Bunu unexpected şekilde yaptım")
        self.assertTrue(result.mixed)

    def test_english_phrase_without_source_is_flagged(self):
        self.assertTrue(detect("", "Merhaba, I don't know"))

    def test_loanword_is_not_flagged(self):
        self.assertFalse(detect("This is a test", "Bu bir test"))

    def test_turkish_ambiguous_words_not_flagged(self):
        self.assertFalse(detect("There are ten people", "On kişi geldi"))
        self.assertFalse(detect("Everything is fine", "Her şey yolunda"))

    def test_capitalized_unknown_name_not_flagged(self):
        self.assertFalse(detect("Alice came", "Alice geldi"))

    def test_contractions_are_english(self):
        self.assertTrue(detect("I don't know", "I don't know"))

    def test_protected_terms_case_insensitive(self):
        self.assertFalse(detect("Use Neural Link", "neural link kullan", protected_terms=["Neural Link"]))

    def test_character_name_with_turkish_suffix(self):
        self.assertFalse(detect("John came", "John'un geldi", character_names=["John"]))

    def test_all_protected_identical_text_is_clean(self):
        self.assertFalse(detect("Naruto-san OK", "Naruto-san OK"))

    def test_punctuation_only_translation(self):
        self.assertFalse(detect("", "..."))

    def test_mixed_with_no_source(self):
        self.assertTrue(detect("", "Bunu please yap"))

    def test_result_mapping_and_boolean(self):
        result = detect("Hello", "Hello")
        self.assertTrue(result)
        self.assertEqual(result["status"], "untranslated")
        self.assertEqual(result.get("mixed"), False)

    def test_result_tuple_unpacking(self):
        untranslated, mixed = detect("I will protect you", "Seni protect edeceğim")
        self.assertEqual((untranslated, mixed), (False, True))

    def test_no_false_positive_for_turkish_sentence(self):
        self.assertFalse(detect("I love you", "Seni seviyorum"))

    def test_english_only_different_from_source_is_flagged(self):
        self.assertTrue(detect("Goodbye", "Hello there"))

    def test_protected_terms_mapping_keys(self):
        self.assertFalse(detect("Use Neural Link", "Neural Link kullan", protected_terms={"Neural Link": True}))

    def test_multiword_proper_name_identical_is_clean(self):
        self.assertFalse(detect("John Smith", "John Smith"))

    def test_turkish_pronoun_matching_proper_source_is_clean(self):
        self.assertFalse(detect("Ben came", "ben geldim"))

    def test_curly_apostrophe_contraction_is_english(self):
        self.assertTrue(detect("Something else", "I don’t know"))

    def test_english_only_go_away_is_flagged(self):
        self.assertTrue(detect("Leave now", "Go away"))

    def test_english_word_at_sentence_start_can_leak(self):
        self.assertTrue(detect("Unexpected", "Bunu unexpected yaptım"))

    def test_detection_aliases(self):
        result = detect("Hello", "Hello")
        self.assertTrue(result.get("flagged"))
        self.assertIn("flagged", result)
        self.assertEqual(result, "untranslated")

    def test_honorific_inside_turkish_sentence(self):
        self.assertFalse(detect("Naruto-san came", "Naruto-san geldi"))

    def test_mixed_english_after_universal_exclamation(self):
        result = detect("Hey, wait", "Hey, wait burada")
        self.assertTrue(result.mixed)

    def test_common_turkish_loanword_problem_is_clean(self):
        self.assertFalse(detect("This is a problem", "Bu bir problem"))

    def test_protected_term_mapping_record(self):
        self.assertFalse(detect("Use Neural Link", "Neural Link kullan", protected_terms={"term": "Neural Link"}))

    def test_sensei_honorific_is_clean(self):
        self.assertFalse(detect("kakashi-sensei", "kakashi-sensei"))

    def test_identical_mixed_source_is_still_mixed(self):
        result = detect("Seni protect edeceğim", "Seni protect edeceğim")
        self.assertTrue(result.mixed)

    def test_ascii_turkish_verb_plus_english_is_mixed(self):
        result = detect("Come please", "Gel please")
        self.assertTrue(result.mixed)


if __name__ == "__main__":
    unittest.main()
