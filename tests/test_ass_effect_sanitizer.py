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
KEEP_ORIGINAL = _SANITIZER.KEEP_ORIGINAL
SAFE_KEEP = _SANITIZER.SAFE_KEEP
VECTOR_DRAWING = _SANITIZER.VECTOR_DRAWING
classify_effect_risk = _SANITIZER.classify_effect_risk
extract_safe_position_prefix = _SANITIZER.extract_safe_position_prefix
sanitize_ass_events = _SANITIZER.sanitize_ass_events


def event(index, text, start=1000, end=2000, layer=0, style="Default"):
    return AssEventInput(index, layer, start, end, style, text)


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

    def test_same_style_required_for_vector_drop(self):
        rows = [event(1, "{\\clip(m 0 0 l 5 5)}Text", 0, 100, style="Signs"), event(2, "{\\p1}draw", 0, 100, style="Other")]
        result = sanitize_ass_events(rows)
        self.assertTrue(any(e.source_indices == [2] and e.action == KEEP_ORIGINAL for e in result.events))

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
        rows = [event(1, "{\\clip(m 0 0 l 1 1)}X", 0, 100, 0, "A"), event(2, "{\\clip(m 0 0 l 1 1)}X", 0, 100, 0, "B")]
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


if __name__ == "__main__":
    unittest.main()
