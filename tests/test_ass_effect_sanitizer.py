"""Offline regression tests for the isolated ASS effect sanitizer."""

import importlib.util
import pathlib
import sys
import unittest

# Load the isolated module directly so importing the existing processor package
# (which has unrelated optional runtime dependencies) is not required by tests.
_MODULE_PATH = pathlib.Path(__file__).parents[1] / "processor" / "ass_effect_sanitizer.py"
_SPEC = importlib.util.spec_from_file_location("ass_effect_sanitizer", _MODULE_PATH)
_SANITIZER = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _SANITIZER
_SPEC.loader.exec_module(_SANITIZER)

AssEventInput = _SANITIZER.AssEventInput
COLLAPSE_TO_CLEAN = _SANITIZER.COLLAPSE_TO_CLEAN
DROPPED_OVERLAP_VECTOR = _SANITIZER.DROPPED_OVERLAP_VECTOR
DROPPED_STANDALONE_VECTOR = _SANITIZER.DROPPED_STANDALONE_VECTOR
DROPPED_ROMAJI_KARAOKE = _SANITIZER.DROPPED_ROMAJI_KARAOKE
PER_CHAR_REASSEMBLED = _SANITIZER.PER_CHAR_REASSEMBLED
SAFE_KEEP_WHITELIST_TAGS = _SANITIZER.SAFE_KEEP_WHITELIST_TAGS
DIALOGUE_SAFE_INLINE_TAGS = _SANITIZER.DIALOGUE_SAFE_INLINE_TAGS
FRAGILE_EFFECT_TAGS = _SANITIZER.FRAGILE_EFFECT_TAGS
KEEP_ORIGINAL = _SANITIZER.KEEP_ORIGINAL
SAFE_KEEP = _SANITIZER.SAFE_KEEP
VECTOR_DRAWING = _SANITIZER.VECTOR_DRAWING
classify_effect_risk = _SANITIZER.classify_effect_risk
extract_safe_position_prefix = _SANITIZER.extract_safe_position_prefix
sanitize_ass_events = _SANITIZER.sanitize_ass_events
find_styles_needing_outline = _SANITIZER.find_styles_needing_outline


def event(index, text, start=1000, end=2000, layer=0, style="Default"):
    return AssEventInput(index, layer, start, end, style, text)


class ReadabilityOutlineTests(unittest.TestCase):
    def test_cleaned_thin_style_is_selected(self):
        clean = _SANITIZER.SanitizedEvent([1], 0, 1000, "Layered", "Text", "COLLAPSED_CLEAN", "")
        self.assertEqual(find_styles_needing_outline([clean], {"Layered": 0.5}), {"Layered"})

    def test_song_style_is_selected_even_without_collapse(self):
        clean = _SANITIZER.SanitizedEvent([1], 0, 1000, "OP Lyrics", "Text", KEEP_ORIGINAL, "")
        self.assertEqual(find_styles_needing_outline([clean], {"OP Lyrics": 1.0}), {"OP Lyrics"})

    def test_regular_thin_style_and_unknown_styles_are_ignored(self):
        dialogue = _SANITIZER.SanitizedEvent([1], 0, 1000, "Dialogue", "Text", KEEP_ORIGINAL, "")
        self.assertEqual(find_styles_needing_outline([dialogue], {"Dialogue": 0.5}), set())
        self.assertEqual(find_styles_needing_outline([dialogue], {"Other": 0.5}), set())

    def test_outline_at_minimum_is_not_selected(self):
        clean = _SANITIZER.SanitizedEvent([1], 0, 1000, "Layered", "Text", "COLLAPSED_CLEAN", "")
        self.assertEqual(find_styles_needing_outline([clean], {"Layered": 1.5}), set())


class ClassificationTests(unittest.TestCase):
    def test_safe_normal_dialogue(self):
        for text in (r"{\i1}Kirito{\i0}-kun", "{\\an8}Merhaba", "{\\pos(500,200)}Kapı", "Ordinary dialogue"):
            with self.subTest(text=text):
                self.assertEqual(classify_effect_risk(event(0, text))[0], SAFE_KEEP)

    def test_clip_polygon_is_fragile(self):
        self.assertEqual(classify_effect_risk(event(0, "{\\clip(m 0 0 l 100 0 100 100)}Time"))[0], COLLAPSE_TO_CLEAN)

    def test_long_clip_is_fragile(self):
        path = "m " + " ".join(str(i) for i in range(100))
        self.assertEqual(classify_effect_risk(event(0, "{\\iclip(" + path + ")}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_group_size_marks_layering(self):
        self.assertEqual(classify_effect_risk(event(0, "Text"), group_size=2)[0], COLLAPSE_TO_CLEAN)

    def test_drawing_mode_classifies_as_vector(self):
        self.assertEqual(classify_effect_risk(event(0, "{\\p1}m 0 0 l 1 1"))[0], VECTOR_DRAWING)

    def test_basic_style_does_not_trigger_effect_risk(self):
        for text in ("{\\i1}Italic", "{\\b1}Bold", "{\\an8}Centered", "{\\fad(100,200)}Fade"):
            with self.subTest(text=text):
                self.assertEqual(classify_effect_risk(event(0, text))[0], SAFE_KEEP)

    def test_many_fragments_collapse(self):
        raw = "A" + "".join("{\\c&HFFFFFF&}b" for _ in range(5))
        self.assertEqual(classify_effect_risk(event(0, raw))[0], COLLAPSE_TO_CLEAN)

    def test_transform_blur_shadow_stack_collapses(self):
        raw = "{\\t(0,500,\\blur4)\\3a&H80&\\shad2}Glow"
        self.assertEqual(classify_effect_risk(event(0, raw))[0], COLLAPSE_TO_CLEAN)

    def test_short_frame_effect_collapses(self):
        self.assertEqual(classify_effect_risk(event(0, "{\\t(0,40,\\frz5)}Hi", 0, 40))[0], COLLAPSE_TO_CLEAN)

    def test_short_plain_dialogue_is_safe(self):
        self.assertEqual(classify_effect_risk(event(0, "Hi", 0, 40))[0], SAFE_KEEP)


class WhitelistTests(unittest.TestCase):
    def test_alignment_is_kept(self):
        self.assertEqual(extract_safe_position_prefix("{\\an8\\blur3}"), "{\\an8}")

    def test_position_is_kept(self):
        self.assertEqual(extract_safe_position_prefix("{\\pos(960,1020)\\bord9}"), "{\\pos(960,1020)}")

    def test_fade_is_kept(self):
        self.assertEqual(extract_safe_position_prefix("{\\fad(150,250)\\shad2}"), "{\\fad(150,250)}")

    def test_multiple_whitelisted_tags_combine(self):
        self.assertEqual(extract_safe_position_prefix("{\\an8\\blur2}{\\pos(1.5,-2)}{\\fad(2,3)}"), "{\\an8\\pos(1.5,-2)\\fad(2,3)}")

    def test_unknown_vendor_tag_is_removed(self):
        self.assertEqual(extract_safe_position_prefix("{\\vendorfoo(abc)}"), "")

    def test_clip_and_iclip_are_removed(self):
        self.assertEqual(extract_safe_position_prefix("{\\clip(m 0 0 l 1 1)\\iclip(1)}"), "")

    def test_all_complex_known_tags_removed(self):
        raw = r"{\blur1\be2\bord3\xbord4\ybord5\shad6\xshad7\yshad8\t(0,2,\blur9)\move(1,2,3,4)\org(5,6)\frx1\fry2\frz3\fax.1\fay.2\fscx100\fscy100\fsp2\1c&HFFFFFF&\alpha&H00&\1a&H00&\k20}"
        self.assertEqual(extract_safe_position_prefix(raw), "")

    def test_unknown_future_code_does_not_leak(self):
        self.assertEqual(extract_safe_position_prefix("{\\futureVendorTag987(hello)}Text"), "")

    def test_only_override_tags_are_examined(self):
        self.assertEqual(extract_safe_position_prefix(r"Literal \\an8 text"), "")

    def test_malformed_position_is_not_whitelisted(self):
        self.assertEqual(extract_safe_position_prefix("{\\pos(1;2)}"), "")

    def test_malformed_alignment_is_not_whitelisted(self):
        self.assertEqual(extract_safe_position_prefix("{\\an10}"), "")


class SanitizationTests(unittest.TestCase):
    def test_safe_italic_original_byte_exact(self):
        raw = "{\\i1}Kirito{\\i0}-kun"
        result = sanitize_ass_events([event(1, raw)])
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].action, KEEP_ORIGINAL)
        self.assertEqual(result.events[0].text, raw)

    def test_safe_alignment_original_byte_exact(self):
        raw = "{\\an8}Merhaba"
        self.assertEqual(sanitize_ass_events([event(1, raw)]).events[0].text, raw)

    def test_safe_position_original_byte_exact(self):
        raw = "{\\pos(500,200)}Kapı"
        self.assertEqual(sanitize_ass_events([event(1, raw)]).events[0].text, raw)

    def test_thirty_six_clip_layers_collapse_to_one(self):
        rows = [event(i, "{\\an8\\clip(m 0 0 l 100 0 100 100)\\blur2}Time Beyond Time", 1000, 2200, i) for i in range(36)]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        clean = result.events[0]
        self.assertEqual(clean.action, "COLLAPSED_CLEAN")
        self.assertEqual(clean.source_indices, list(range(36)))
        self.assertEqual((clean.start_ms, clean.end_ms), (1000, 2200))
        self.assertEqual(clean.text, "{\\an8}Time Beyond Time")
        self.assertNotIn("clip", clean.text)

    def test_269_op_layers_collapse_to_single_clean_row(self):
        rows = [event(i, "{\\iclip(m 0 0 l 10 0 10 10)\\1a&HFF&\\4a&HCA&}Opening", 4000, 7000, i) for i in range(269)]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(len(result.events[0].source_indices), 269)
        self.assertEqual(result.events[0].text, "Opening")
        self.assertEqual((result.events[0].start_ms, result.events[0].end_ms), (4000, 7000))

    def test_45_contiguous_40ms_animation_frames_merge(self):
        rows = [event(i, "{\\t(0,40,\\frz4)\\blur2}Beyond", i * 40, i * 40 + 40, 1) for i in range(45)]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        self.assertEqual((result.events[0].start_ms, result.events[0].end_ms), (0, 1800))
        self.assertEqual(result.events[0].text, "Beyond")

    def test_twenty_five_intra_word_fragments_join(self):
        raw = "".join("{\\c&HFF0000&}" + letter for letter in "Supercalifragilisticexpialidocious")
        result = sanitize_ass_events([event(10, raw)])
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].text, "Supercalifragilisticexpialidocious")
        self.assertEqual(result.events[0].action, "COLLAPSED_CLEAN")

    def test_overlapping_vector_removed(self):
        rows = [
            event(1, "{\\clip(m 0 0 l 5 0 5 5)}What is the color of your soul?", 100, 1000, 0),
            event(2, "{\\p1}m 0 0 l 200 0 200 100", 200, 900, 2),
        ]
        result = sanitize_ass_events(rows)
        vector = next(item for item in result.events if item.source_indices == [2])
        self.assertEqual(vector.action, DROPPED_OVERLAP_VECTOR)
        self.assertEqual(result.dropped_vectors, 1)

    def test_vector_outside_clean_interval_is_retained(self):
        rows = [event(1, "{\\iclip(m 0 0 l 5 5)}Text", 0, 100), event(2, "{\\p1}m 0 0 l 1 1", 500, 600)]
        result = sanitize_ass_events(rows)
        vector = next(item for item in result.events if item.source_indices == [2])
        self.assertEqual(vector.action, KEEP_ORIGINAL)

    def test_vector_drop_can_be_disabled(self):
        rows = [event(1, "{\\clip(m 0 0 l 5 5)}Text", 0, 100), event(2, "{\\p1}m 0 0 l 1 1", 0, 100)]
        result = sanitize_ass_events(rows, drop_overlapping_vectors=False)
        self.assertTrue(any(e.source_indices == [2] and e.action == KEEP_ORIGINAL for e in result.events))

    def test_disabled_is_lossless_for_all_source_fields(self):
        rows = [AssEventInput(3, 8, 11, 22, "Signs", "{\\iclip(m 0 0 l 1 1)}a", "actor", "fx"), event(4, "{\\p1}draw")]
        result = sanitize_ass_events(rows, enabled=False)
        self.assertEqual([(e.source_indices, e.start_ms, e.end_ms, e.style, e.text) for e in result.events],
                         [([3], 11, 22, "Signs", rows[0].text), ([4], 1000, 2000, "Default", rows[1].text)])
        self.assertTrue(all(e.action == KEEP_ORIGINAL for e in result.events))
        self.assertEqual(result.kept_original, 2)

    def test_cleaned_alignment_and_position_survive(self):
        raw = "{\\an8\\pos(960,1020)\\clip(m 0 0 l 10 0 10 10)\\blur4\\bord3}A translated sign"
        result = sanitize_ass_events([event(1, raw)])
        self.assertEqual(result.events[0].text, "{\\an8\\pos(960,1020)}A translated sign")

    def test_cleaned_fade_survives(self):
        raw = "{\\fad(100,200)\\iclip(m 0 0 l 1 1)}Hello"
        result = sanitize_ass_events([event(1, raw)])
        self.assertEqual(result.events[0].text, "{\\fad(100,200)}Hello")

    def test_cross_style_vector_is_dropped_for_cleaned_sign(self):
        rows = [event(1, "{\\clip(m 0 0 l 5 5)}Text", 0, 100, style="Signs"), event(2, "{\\p1}draw", 0, 100, style="Other")]
        result = sanitize_ass_events(rows)
        self.assertTrue(any(e.source_indices == [2] and e.action == DROPPED_OVERLAP_VECTOR for e in result.events))

    def test_overlap_same_text_different_layers_collapses(self):
        rows = [event(1, "{\\blur2}Hello", 0, 1000, 0), event(2, "{\\shad2}Hello", 100, 900, 1)]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].source_indices, [1, 2])
        self.assertEqual(result.events[0].text, "Hello")

    def test_nonoverlapping_safe_repeats_stay_original(self):
        rows = [event(1, "Hello", 0, 100), event(2, "Hello", 1000, 1100)]
        result = sanitize_ass_events(rows)
        self.assertEqual([e.action for e in result.events], [KEEP_ORIGINAL, KEEP_ORIGINAL])

    def test_standalone_long_clip_collapses(self):
        result = sanitize_ass_events([event(1, "{\\clip(m 0 0 l 1 1)}A sign")])
        self.assertEqual(result.events[0].text, "A sign")
        self.assertEqual(result.events[0].action, "COLLAPSED_CLEAN")

    def test_clean_text_removes_all_override_blocks(self):
        raw = "{\\iclip(m 0 0 l 1 1)}A{\\1a&HFF&}B{\\vendorX}C"
        result = sanitize_ass_events([event(1, raw)])
        self.assertEqual(result.events[0].text, "ABC")

    def test_counts_are_consistent_for_layer_group(self):
        rows = [event(i, "{\\clip(m 0 0 l 1 1)}X", 0, 100, i) for i in range(4)]
        result = sanitize_ass_events(rows)
        self.assertEqual(result.collapsed_groups, 1)
        self.assertEqual(result.dropped_layers, 3)
        self.assertEqual(result.kept_original, 0)

    def test_counts_for_safe_input(self):
        result = sanitize_ass_events([event(1, "Hello")])
        self.assertEqual((result.collapsed_groups, result.dropped_layers, result.dropped_vectors, result.kept_original), (0, 0, 0, 1))

    def test_input_order_does_not_change_merged_time_bounds(self):
        rows = [event(2, "{\\clip(m 0 0 l 1 1)}X", 500, 700, 2), event(1, "{\\clip(m 0 0 l 1 1)}X", 100, 600, 1)]
        clean = sanitize_ass_events(rows).events[0]
        self.assertEqual((clean.start_ms, clean.end_ms), (100, 700))
        self.assertEqual(clean.source_indices, [1, 2])

    def test_gap_of_150ms_is_adjacent(self):
        rows = [event(1, "{\\clip(m 0 0 l 1 1)}X", 0, 100, 0), event(2, "{\\clip(m 0 0 l 1 1)}X", 250, 350, 0)]
        self.assertEqual(len(sanitize_ass_events(rows).events), 1)

    def test_different_visible_text_does_not_merge(self):
        rows = [event(1, "{\\clip(m 0 0 l 1 1)}X", 0, 100, 0), event(2, "{\\clip(m 0 0 l 1 1)}Y", 0, 100, 0)]
        self.assertEqual(len(sanitize_ass_events(rows).events), 2)

    def test_different_styles_do_not_merge(self):
        rows = [event(1, "{\\i1}X", 0, 100, 0, "A"), event(2, "{\\b1}X", 0, 100, 0, "B")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 2)

    def test_multiple_safe_visible_runs_concatenate(self):
        result = sanitize_ass_events([event(1, "{\\clip(m 0 0 l 1 1)}What{\\1c&HFFFFFF&} is{\\blur2} this?")])
        self.assertEqual(result.events[0].text, "What is this?")


# Keep a broad set of isolated whitelist regression cases. Each generated method
# is a separate unittest test (rather than a single subTest loop).
def _make_safe_tag_test(tag, suffix):
    def test(self):
        raw = "{" + tag + "\\blur4\\futureVendorTag(x)}Visible"
        self.assertEqual(extract_safe_position_prefix(raw), suffix)
    return test


_SAFE_PREFIX_CASES = [
    (r"\an1", r"{\an1}"), (r"\an2", r"{\an2}"), (r"\an3", r"{\an3}"),
    (r"\an4", r"{\an4}"), (r"\an5", r"{\an5}"), (r"\an6", r"{\an6}"),
    (r"\an7", r"{\an7}"), (r"\an8", r"{\an8}"), (r"\an9", r"{\an9}"),
    (r"\pos(0,0)", r"{\pos(0,0)}"), (r"\pos(1920,1080)", r"{\pos(1920,1080)}"),
    (r"\pos(-1.25,2.5)", r"{\pos(-1.25,2.5)}"), (r"\fad(0,0)", r"{\fad(0,0)}"),
    (r"\fad(100,100)", r"{\fad(100,100)}"), (r"\an8\pos(20,30)", r"{\an8\pos(20,30)}"),
]
for _number, (_tag, _expected) in enumerate(_SAFE_PREFIX_CASES):
    setattr(WhitelistTests, "test_whitelist_case_%02d" % _number, _make_safe_tag_test(_tag, _expected))


class V2EscapeClosureTests(unittest.TestCase):
    def test_cross_style_vector_is_dropped(self):
        rows = [event(1, r"{\clip(m 0 0 l 20 20)}Opening", 0, 800, 2, "OP_Main"), event(2, r"{\p1}m 0 0 l 2 2", 0, 800, 4, "OP_FX")]
        result = sanitize_ass_events(rows)
        self.assertEqual(next(e for e in result.events if e.source_indices == [2]).action, DROPPED_OVERLAP_VECTOR)

    def test_cross_style_vector_p16_is_dropped(self):
        rows = [event(1, r"{\clip(m 0 0 l 4 4)}Text", 0, 300, 1, "Sign_Text"), event(2, r"{\p16}drawing", 0, 300, 8, "Sign_BG")]
        self.assertEqual(next(e for e in sanitize_ass_events(rows).events if e.source_indices == [2]).action, DROPPED_OVERLAP_VECTOR)

    def test_cross_style_vector_is_not_removed_for_plain_default(self):
        rows = [event(1, r"{\blur1}Hello", 0, 1000, 1, "Default"), event(2, r"{\p1}box", 0, 1000, 0, "Background")]
        self.assertEqual(next(e for e in sanitize_ass_events(rows).events if e.source_indices == [2]).action, KEEP_ORIGINAL)

    def test_background_stays_with_collapsed_default_layers(self):
        rows = [event(1, r"{\blur1}Hello", 0, 1000, 2, "Default"), event(2, r"{\shad1}Hello", 0, 1000, 3, "Default"), event(3, r"{\p1}box", 0, 1000, 0, "Background")]
        self.assertEqual(next(e for e in sanitize_ass_events(rows).events if e.source_indices == [3]).action, KEEP_ORIGINAL)

    def test_safe_keep_song_text_still_drops_overlapping_foreign_vector(self):
        rows = [event(1, "Opening credits", 0, 1000, 2, "OP_Romaji"), event(2, r"{\\p1}glyph path", 100, 900, 4, "Default")]
        result = sanitize_ass_events(rows)
        self.assertTrue(any(row.source_indices == [2] and row.action == DROPPED_OVERLAP_VECTOR for row in result.events))

    def test_actor_song_signal_drops_overlapping_vector(self):
        song = AssEventInput(1, 2, 0, 1000, "Default", "Lyric", actor="song", effect="")
        vector = event(2, r"{\\p1}glyph", 0, 1000, 5, "Default")
        result = sanitize_ass_events([song, vector])
        self.assertEqual(next(row for row in result.events if row.source_indices == [2]).action, DROPPED_OVERLAP_VECTOR)

    def test_screen_text_vector_drop_obeys_disable_flag(self):
        rows = [event(1, "Opening", 0, 1000, 1, "OP_Main"), event(2, r"{\\p1}glyph", 0, 1000, 2, "FX")]
        result = sanitize_ass_events(rows, drop_overlapping_vectors=False)
        self.assertEqual(next(row for row in result.events if row.source_indices == [2]).action, KEEP_ORIGINAL)

    def test_vector_drop_toggle_applies_cross_style(self):
        rows = [event(1, r"{\clip(m 0 0 l 2 2)}Text", 0, 100, 0, "Signs"), event(2, r"{\p1}vector", 0, 100, 1, "FX")]
        result = sanitize_ass_events(rows, drop_overlapping_vectors=False)
        self.assertEqual(next(e for e in result.events if e.source_indices == [2]).action, KEEP_ORIGINAL)

    def test_cross_style_title_layers_merge(self):
        rows = [event(1, r"{\blur1}Same title", 0, 500, 0, "Title_Shadow"), event(2, r"{\blur2}Same title", 0, 500, 1, "Title_Main")]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].source_indices, [1, 2])
        self.assertEqual(result.events[0].style, "Title_Main")

    def test_cross_style_sign_glow_layers_merge(self):
        rows = [event(1, r"{\blur4}OPEN", 0, 100, 0, "Sign_Glow"), event(2, "OPEN", 0, 100, 1, "Sign_Text")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 1)

    def test_cross_style_simple_duplicate_dialogue_stays_separate(self):
        rows = [event(1, "Hello", 0, 800, 0, "Default"), event(2, "Hello", 0, 800, 1, "Other")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 2)

    def test_cross_style_primary_prefix_is_whitelisted(self):
        rows = [event(1, r"{\an8\pos(600,80)\blur8}TITLE", 0, 100, 0, "OP_Shadow"), event(2, r"{\an8\pos(600,80)\bord8}TITLE", 0, 100, 1, "OP_Main")]
        self.assertEqual(sanitize_ass_events(rows).events[0].text, r"{\an8\pos(600,80)}TITLE")

    def test_per_char_reassembly_uses_x_order(self):
        fragments = [(400, "a"), (100, "A"), (300, "w"), (200, "l"), (500, "y"), (600, "s")]
        rows = [event(i, r"{\pos(%d,500)}%s" % pair, 100, 900, 2, "Signs") for i, pair in enumerate(fragments)]
        result = sanitize_ass_events(rows)
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].action, PER_CHAR_REASSEMBLED)
        self.assertEqual(result.events[0].text, r"{\pos(100,500)}Always")

    def test_per_char_source_indices_and_time_bounds(self):
        rows = [event(i, r"{\pos(%d,10)}%s" % (i * 10, ch), i * 30, i * 30 + 100, 0, "OP") for i, ch in enumerate("WORD")]
        result = sanitize_ass_events(rows)
        self.assertEqual(result.events[0].source_indices, [0, 1, 2, 3])
        self.assertEqual((result.events[0].start_ms, result.events[0].end_ms), (0, 190))

    def test_per_char_requires_four_events(self):
        rows = [event(i, r"{\pos(%d,10)}%s" % (i * 10, c), 0, 300, 0, "OP") for i, c in enumerate("ABC")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 3)

    def test_per_char_requires_distinct_positions(self):
        rows = [event(i, r"{\pos(10,10)}%s" % c, 0, 300, 0, "OP") for i, c in enumerate("ABCD")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 4)

    def test_per_char_different_styles_stay_separate(self):
        rows = [event(i, r"{\pos(%d,10)}%s" % (i * 10, c), 0, 300, 0, "Style%d" % i) for i, c in enumerate("WORD")]
        self.assertEqual(len(sanitize_ass_events(rows).events), 4)

    def test_per_char_keeps_leftmost_safe_alignment_and_fade(self):
        rows = [event(i, r"{\an8\pos(%d,10)\fad(1,2)}%s" % (i * 20, c), 0, 200, 0, "OP") for i, c in enumerate("WORD")]
        self.assertEqual(sanitize_ass_events(rows).events[0].text, r"{\an8\pos(0,10)\fad(1,2)}WORD")

    def test_short_20ms_visual_effect_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 0, 20))[0], COLLAPSE_TO_CLEAN)

    def test_short_39ms_visual_effect_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 0, 39))[0], COLLAPSE_TO_CLEAN)

    def test_short_121ms_visual_effect_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 0, 121))[0], COLLAPSE_TO_CLEAN)

    def test_short_160ms_visual_effect_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 0, 160))[0], COLLAPSE_TO_CLEAN)

    def test_zero_duration_does_not_trigger_frame_rule(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 10, 10))[0], SAFE_KEEP)

    def test_161ms_single_blur_not_frame_collapsed(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\blur1}A", 0, 161))[0], SAFE_KEEP)

    def test_tagless_short_exclamations_are_byte_exact(self):
        for text in ("No!", "Ah!"):
            row = sanitize_ass_events([event(1, text, 0, 20)]).events[0]
            self.assertEqual((row.action, row.text), (KEEP_ORIGINAL, text))

    def test_short_tagged_singleton_is_cleaned(self):
        row = sanitize_ass_events([event(1, r"{\pos(10,20)\blur2}A", 0, 20, style="OP")]).events[0]
        self.assertEqual((row.action, row.text), ("COLLAPSED_CLEAN", r"{\pos(10,20)}A"))

    def test_pbo_is_vector(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\pbo10}drawing"))[0], VECTOR_DRAWING)

    def test_p10_is_vector(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\p10}m 0 0 l 1 1"))[0], VECTOR_DRAWING)

    def test_p16_is_vector(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\p16}m 0 0 l 1 1"))[0], VECTOR_DRAWING)

    def test_p99_and_p100_are_vectors(self):
        for value in (99, 100):
            self.assertEqual(classify_effect_risk(event(1, r"{\p%d}drawing" % value))[0], VECTOR_DRAWING)

    def test_p0_alone_is_not_vector(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\p0}Dialogue"))[0], SAFE_KEEP)

    def test_standalone_vector_is_counted_and_kept(self):
        result = sanitize_ass_events([event(1, r"{\p1}m 0 0 l 10 10", 0, 1000)])
        self.assertEqual(result.events[0].action, KEEP_ORIGINAL)
        self.assertEqual(result.standalone_vectors_kept, 1)

    def test_standalone_vector_can_be_dropped_by_opt_in(self):
        result = sanitize_ass_events([event(1, r"{\p1}m 0 0 l 10 10")], drop_standalone_vectors=True)
        self.assertEqual(result.events[0].action, DROPPED_STANDALONE_VECTOR)
        self.assertEqual(result.dropped_vectors, 1)

    def test_overlapping_plain_dialogue_drawing_is_not_standalone(self):
        rows = [event(1, "Hello", 0, 500), event(2, r"{\p1}box", 0, 500, 0, "Background")]
        self.assertEqual(sanitize_ass_events(rows).standalone_vectors_kept, 0)

    def test_opt_in_standalone_does_not_drop_any_overlapping_dialogue_drawing(self):
        rows = [event(1, "Hello", 0, 500), event(2, r"{\p1}box", 0, 500, 0, "Background")]
        self.assertEqual(next(e for e in sanitize_ass_events(rows, drop_standalone_vectors=True).events if e.source_indices == [2]).action, KEEP_ORIGINAL)

    def test_result_additive_counter_has_default(self):
        self.assertEqual(_SANITIZER.SanitizeResult([], 0, 0, 0, 0).standalone_vectors_kept, 0)

    def test_three_decision_table_sets_are_frozensets(self):
        self.assertTrue(all(isinstance(s, frozenset) for s in (SAFE_KEEP_WHITELIST_TAGS, DIALOGUE_SAFE_INLINE_TAGS, FRAGILE_EFFECT_TAGS)))

    def test_whitelist_contains_only_alignment_position_fade(self):
        self.assertEqual(SAFE_KEEP_WHITELIST_TAGS, {r"\an", r"\pos", r"\fad"})

    def test_inline_safe_set_covers_ass_dialogue_controls(self):
        self.assertTrue({r"\i", r"\b", r"\u", r"\s", r"\q", r"\r", r"\N", r"\n", r"\h", r"\c", r"\fn", r"\fs"} <= DIALOGUE_SAFE_INLINE_TAGS)

    def test_fragile_set_includes_requested_families(self):
        self.assertTrue({r"\p", r"\pbo", r"\clip", r"\iclip", r"\move", r"\org", r"\frz", r"\blur", r"\fade", r"\1a", r"\4a", r"\kt"} <= FRAGILE_EFFECT_TAGS)

    def test_karaoke_timing_is_translation_fragile(self):
        for tag in (r"\\k20", r"\\kf20", r"\\ko20", r"\\kt20", r"\\K20"):
            self.assertEqual(classify_effect_risk(event(1, "{" + tag + "}syllable"))[0], COLLAPSE_TO_CLEAN)

    def test_move_plus_frz_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\move(1,2,3,4)\frz5}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_move_plus_fscx_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\move(1,2,3,4)\fscx150}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_org_plus_frz_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\org(1,2)\frz5}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_seven_argument_fade_plus_blur_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\fade(1,2,3,4,5,6,7)\blur2}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_seven_argument_fade_plus_clip_collapses(self):
        self.assertEqual(classify_effect_risk(event(1, r"{\fade(1,2,3,4,5,6,7)\clip(1,2,3,4)}Text"))[0], COLLAPSE_TO_CLEAN)

    def test_single_italic_dialogue_remains_exact(self):
        raw = r"{\i1}keep me{\i0}"
        row = sanitize_ass_events([event(1, raw)]).events[0]
        self.assertEqual((row.text, row.action), (raw, KEEP_ORIGINAL))

    def test_fad_only_dialogue_remains_exact(self):
        raw = r"{\fad(100,200)}Keep me"
        self.assertEqual(sanitize_ass_events([event(1, raw)]).events[0].text, raw)


def _risk_matrix_case(combo, action):
    def test(self):
        self.assertEqual(classify_effect_risk(event(900, "{" + combo + "}phrase", 500, 1000))[0], action)
    return test


_RISK_MATRIX = [
    (r"\move(1,2,3,4)\frz5", COLLAPSE_TO_CLEAN), (r"\move(1,2,3,4)\fscx120", COLLAPSE_TO_CLEAN),
    (r"\move(1,2,3,4)\fscy120", COLLAPSE_TO_CLEAN), (r"\move(1,2,3,4)\frx5", COLLAPSE_TO_CLEAN),
    (r"\move(1,2,3,4)\fry5", COLLAPSE_TO_CLEAN), (r"\move(1,2,3,4)\fax0.2", COLLAPSE_TO_CLEAN),
    (r"\org(1,2)\frx5", COLLAPSE_TO_CLEAN), (r"\org(1,2)\fry5", COLLAPSE_TO_CLEAN),
    (r"\org(1,2)\frz5", COLLAPSE_TO_CLEAN), (r"\t(0,100,\blur1)\3a&H80&", COLLAPSE_TO_CLEAN),
    (r"\distort(1)\blur1\frz2", COLLAPSE_TO_CLEAN), (r"\jitter(1)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\moves3(1,2)\frz2", COLLAPSE_TO_CLEAN), (r"\moves4(1,2)\fscx120", COLLAPSE_TO_CLEAN),
    (r"\movevc(1,2)\fscy120", COLLAPSE_TO_CLEAN), (r"\ortho(1)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\1vc(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN), (r"\2vc(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\3vc(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN), (r"\4vc(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\1va(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN), (r"\2va(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\3va(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN), (r"\4va(1,2)\blur1\frz2", COLLAPSE_TO_CLEAN),
    (r"\move(1,2,3,4)", SAFE_KEEP), (r"\frz5", SAFE_KEEP), (r"\fscx120", SAFE_KEEP),
    (r"\blur1", SAFE_KEEP), (r"\i1", SAFE_KEEP), (r"\b1", SAFE_KEEP), (r"\u1", SAFE_KEEP),
    (r"\s1", SAFE_KEEP), (r"\c&HFFFFFF&", SAFE_KEEP), (r"\fnArial", SAFE_KEEP),
    (r"\fs32", SAFE_KEEP), (r"\q2", SAFE_KEEP), (r"\rDefault", SAFE_KEEP),
    (r"\fad(100,200)", SAFE_KEEP), (r"\an7", SAFE_KEEP),
]
for _idx, (_combo, _expected) in enumerate(_RISK_MATRIX):
    setattr(V2EscapeClosureTests, "test_risk_matrix_%02d" % _idx, _risk_matrix_case(_combo, _expected))


class RomajiKaraokePolicyTests(unittest.TestCase):
    def test_romaji_karaoke_style_matrix(self):
        positive = (
            "op-romaji", "ed-romaji", "OP_JP", "ED-K", "Karaoke", "Romaji",
            "Kashi", "Lyric_JP", "edjp", "OPJP", "OP-R", "OP - Kanji",
        )
        negative = ("op-eng", "ed-eng", "Signs", "Default", "Signs - ED", "OP-E")
        for style in positive:
            with self.subTest(style=style):
                self.assertIsNotNone(_SANITIZER._ROMAJI_KARAOKE_STYLE_RE.search(style))
        for style in negative:
            with self.subTest(style=style):
                self.assertIsNone(_SANITIZER._ROMAJI_KARAOKE_STYLE_RE.search(style))

    def test_drop_policy_drops_only_jp_romaji_styles_as_whole_events(self):
        positive = ("op-romaji", "ed-romaji", "OP_JP", "ED-K", "Karaoke", "Romaji", "Kashi", "Lyric_JP")
        negative = ("op-eng", "ed-eng", "Signs", "Default")
        raw = r"{\an5\move(127,40,132,41)\blur1}Kimi"
        rows = [
            event(i, raw.replace("Kimi", f"Kimi{i}"), 0, 500, 0, style)
            for i, style in enumerate(positive + negative, 1)
        ]
        results = {row.source_indices[0]: row for row in sanitize_ass_events(rows, drop_romaji_styles=True).events}
        for index, style in enumerate(positive, 1):
            with self.subTest(style=style):
                self.assertEqual(results[index].action, DROPPED_ROMAJI_KARAOKE)
                self.assertEqual(results[index].text, rows[index - 1].text)
        for index, style in enumerate(negative, len(positive) + 1):
            with self.subTest(style=style):
                self.assertNotEqual(results[index].action, DROPPED_ROMAJI_KARAOKE)

    def test_drop_romaji_styles_removes_animated_romaji_without_touching_eng_or_dialogue(self):
        rows = [
            event(1, r"{\an5\move(127,40,132,41)\blur1}Kimi", 0, 500, 0, "op-romaji"),
            event(2, r"{\pos(65,13)\clip(m 0 0 l 10 10)}no", 0, 500, 1, "ed-romaji"),
            event(3, r"{\fad(100,100)}Fly high", 0, 500, 0, "op-eng"),
            event(4, "Hello there.", 0, 500, 0, "Default"),
        ]
        res = sanitize_ass_events(rows, drop_romaji_styles=True)
        by_idx = {r.source_indices[0]: r for r in res.events}
        self.assertEqual(by_idx[1].action, DROPPED_ROMAJI_KARAOKE)
        self.assertEqual(by_idx[2].action, DROPPED_ROMAJI_KARAOKE)
        self.assertEqual(by_idx[3].action, KEEP_ORIGINAL)
        self.assertEqual(by_idx[4].action, KEEP_ORIGINAL)

    def test_preserve_romaji_karaoke_keeps_original_animation_intact(self):
        raw_anim = r"{\an5\move(127,40,132,41)\blur1\t(\frz2)}Kimi"
        rows = [event(1, raw_anim, 0, 500, 0, "op-romaji")]
        res = sanitize_ass_events(rows, preserve_romaji_karaoke=True)
        self.assertEqual(len(res.events), 1)
        self.assertEqual(res.events[0].action, KEEP_ORIGINAL)
        self.assertEqual(res.events[0].text, raw_anim)


if __name__ == "__main__":
    unittest.main()
