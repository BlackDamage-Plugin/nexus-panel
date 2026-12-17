"""Offline regression suite for the isolated song translation engine."""
import importlib.util
from pathlib import Path
import sys
import unittest

# Load only this standalone source file: importing the processor package itself
# initializes the application's optional provider stack, which these tests do
# not need and which would violate the offline/stdlib-only test contract.
_ENGINE_PATH = Path(__file__).resolve().parents[1] / "processor" / "song_translation_engine.py"
_SPEC = importlib.util.spec_from_file_location("_isolated_song_translation_engine", _ENGINE_PATH)
_ENGINE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _ENGINE
_SPEC.loader.exec_module(_ENGINE)
SongGroupRequest = _ENGINE.SongGroupRequest
SongMediaContext = _ENGINE.SongMediaContext
SongPacingConfig = _ENGINE.SongPacingConfig
build_song_system_prompt = _ENGINE.build_song_system_prompt
reconstruct_song_member = _ENGINE.reconstruct_song_member
translate_song_groups = _ENGINE.translate_song_groups


class SongPromptTests(unittest.TestCase):
    def test_op_prompt_is_explicitly_song_lyrics(self):
        prompt = build_song_system_prompt("OP")
        self.assertIn("OP song lyric", prompt)
        self.assertIn("NOT ordinary dialogue", prompt)

    def test_ed_prompt_is_explicitly_song_lyrics(self):
        self.assertIn("ED song lyric", build_song_system_prompt("ED"))

    def test_insert_prompt_is_explicitly_song_lyrics(self):
        self.assertIn("INSERT song lyric", build_song_system_prompt("INSERT"))

    def test_invalid_section_defaults_to_insert(self):
        self.assertIn("INSERT song lyric", build_song_system_prompt("credits"))

    def test_target_language_is_configurable(self):
        self.assertIn("Translate into Azerbaijani", build_song_system_prompt("OP", target_lang="Azerbaijani"))

    def test_prompt_requests_natural_localization(self):
        prompt = build_song_system_prompt("OP")
        self.assertIn("natural, fluent, emotionally resonant", prompt)

    def test_prompt_requests_singable_rhythm(self):
        self.assertIn("fitting rhythm", build_song_system_prompt("ED"))

    def test_prompt_forbids_mechanical_literalism(self):
        self.assertIn("do not translate word-for-word mechanically", build_song_system_prompt("OP"))

    def test_prompt_preserves_names_and_glossary_forms(self):
        self.assertIn("Preserve proper names", build_song_system_prompt("INSERT"))

    def test_prompt_preserves_line_count_and_order(self):
        prompt = build_song_system_prompt("OP")
        self.assertIn("number and order", prompt)

    def test_prompt_forbids_invented_markup(self):
        self.assertIn("Do not add, remove, or invent ASS tags", build_song_system_prompt("OP"))

    def test_prompt_preserves_music_glyphs(self):
        self.assertIn("♪ and ♬", build_song_system_prompt("OP"))

    def test_context_includes_media_wiki_fields(self):
        context = SongMediaContext(
            title="Frieren", media_type="anime", genres=["Fantasy", "Drama"],
            synopsis="An elf remembers her companions.", song_title="Anytime Anywhere",
            terms={"Himmel": "Himmel", "魔法": "büyü"}, tone_hint="wistful",
        )
        prompt = build_song_system_prompt("ED", context)
        for value in ("Frieren", "anime", "Fantasy", "Anytime Anywhere", "Himmel", "büyü", "wistful", "An elf"):
            with self.subTest(value=value):
                self.assertIn(value, prompt)

    def test_context_character_budget_is_hard_limit(self):
        context = SongMediaContext(title="Series", synopsis="S" * 4000, terms={"term": "value"})
        prompt = build_song_system_prompt("OP", context, max_context_chars=75)
        self.assertLessEqual(len(prompt.split("Media / wiki context (reference only; within the character budget):\n", 1)[1]), 75)

    def test_zero_context_budget_omits_context_block(self):
        context = SongMediaContext(title="Series")
        self.assertNotIn("Media / wiki context", build_song_system_prompt("OP", context, max_context_chars=0))

    def test_no_context_omits_context_block(self):
        self.assertNotIn("Media / wiki context", build_song_system_prompt("OP"))

    def test_context_term_injection_is_deterministic(self):
        context = SongMediaContext(terms={"zeta": "Z", "Alpha": "A"})
        prompt = build_song_system_prompt("OP", context)
        self.assertLess(prompt.index("Term Alpha"), prompt.index("Term zeta"))


class ReconstructionTests(unittest.TestCase):
    def test_plain_text_reconstructs_translation(self):
        self.assertEqual(reconstruct_song_member("hello world", "merhaba dünya"), "merhaba dünya")

    def test_provider_added_list_number_is_removed(self):
        self.assertEqual(reconstruct_song_member("hello world", "1. merhaba dünya"), "merhaba dünya")

    def test_source_list_number_is_preserved(self):
        self.assertEqual(reconstruct_song_member("1. hello world", "1. merhaba dünya"), "1. merhaba dünya")

    def test_ass_tags_before_source_list_number_are_ignored_for_detection(self):
        self.assertEqual(
            reconstruct_song_member("{\\i1}2) hello", "2) merhaba"),
            "{\\i1}2) merhaba",
        )

    def test_provider_added_parenthesized_number_is_removed(self):
        self.assertEqual(reconstruct_song_member("hello", "  12) merhaba"), "merhaba")

    def test_empty_translation_preserves_original(self):
        self.assertEqual(reconstruct_song_member("{\\i1}hello", "  "), "{\\i1}hello")

    def test_none_translation_preserves_original(self):
        self.assertEqual(reconstruct_song_member("hello", None), "hello")

    def test_physical_lf_is_rejected(self):
        raw = "{\\i1}hello"
        self.assertEqual(reconstruct_song_member(raw, "merhaba\ndünya"), raw)

    def test_physical_cr_is_rejected(self):
        raw = "{\\i1}hello"
        self.assertEqual(reconstruct_song_member(raw, "merhaba\rdünya"), raw)

    def test_vector_mode_p1_is_never_translated(self):
        raw = "{\\p1}m 0 0 l 20 20{\\p0}"
        self.assertEqual(reconstruct_song_member(raw, "çeviri"), raw)

    def test_vector_mode_p9_is_never_translated(self):
        raw = "{\\p9}m 0 0 l 20 20{\\p0}"
        self.assertEqual(reconstruct_song_member(raw, "çeviri"), raw)

    def test_vector_mode_two_digit_is_never_translated(self):
        raw = "{\\p12}m 0 0 l 20 20"
        self.assertEqual(reconstruct_song_member(raw, "çeviri"), raw)

    def test_karaoke_kf_total_centiseconds_are_preserved(self):
        raw = "{\\kf20}Hello {\\kf30}world"
        output = reconstruct_song_member(raw, "Merhaba dünya")
        import ass_karaoke_retimer as karaoke
        parsed = karaoke.parse_karaoke_line(output)
        self.assertEqual(parsed.total_cs, 50)
        self.assertIn("Merhaba", output)
        self.assertIn("dünya", output)

    def test_karaoke_k_tag_is_supported(self):
        output = reconstruct_song_member("{\\k12}Hello{\\k18}there", "Selam dostum")
        import ass_karaoke_retimer as karaoke
        self.assertEqual(karaoke.parse_karaoke_line(output).total_cs, 30)

    def test_karaoke_ko_tag_is_supported(self):
        output = reconstruct_song_member("{\\ko15}Hello", "Merhaba")
        self.assertIn("{\\ko", output)

    def test_uppercase_karaoke_tag_is_supported(self):
        output = reconstruct_song_member("{\\K17}Hello", "Merhaba")
        import ass_karaoke_retimer as karaoke
        self.assertEqual(karaoke.parse_karaoke_line(output).total_cs, 17)

    def test_karaoke_preserves_turkish_translation(self):
        output = reconstruct_song_member("{\\kf50}hello", "Gözlerin ışıldar")
        self.assertIn("Gözlerin", output)
        self.assertIn("ışıldar", output)

    def test_karaoke_keeps_leading_style(self):
        output = reconstruct_song_member("{\\bord2}{\\kf20}Hello", "Merhaba")
        self.assertTrue(output.startswith("{\\bord2}"))

    def test_gradient_is_reapplied_to_translated_letters(self):
        raw = "{\\c&H0000FF&}A{\\c&HFF0000&}B"
        output = reconstruct_song_member(raw, "Çığlık")
        self.assertIn("Ç", output)
        self.assertIn("ğ", output)
        self.assertGreaterEqual(output.count("\\c&"), 2)

    def test_gradient_angle_is_reapplied(self):
        raw = "{\\frz0}A{\\frz90}B"
        output = reconstruct_song_member(raw, "Aşk")
        self.assertIn("\\frz", output)
        self.assertGreaterEqual(output.count("\\frz"), 2)

    def test_clip_override_survives_verbatim(self):
        block = "{\\clip(m 0 0 l 1 1)}"
        output = reconstruct_song_member(block + "hello", "merhaba")
        self.assertIn(block, output)
        self.assertIn("merhaba", output)

    def test_iclip_override_survives_verbatim(self):
        block = "{\\iclip(m 0 0 l 1 1)}"
        output = reconstruct_song_member(block + "hello", "merhaba")
        self.assertIn(block, output)

    def test_position_override_survives_verbatim(self):
        block = "{\\pos(123,456)}"
        self.assertIn(block, reconstruct_song_member(block + "hello", "merhaba"))

    def test_fade_animation_survives_verbatim(self):
        block = "{\\fad(100,200)}"
        self.assertIn(block, reconstruct_song_member(block + "hello", "merhaba"))

    def test_transform_animation_survives_verbatim(self):
        block = "{\\t(0,500,\\blur2)}"
        self.assertIn(block, reconstruct_song_member(block + "hello", "merhaba"))

    def test_multiple_girly_air_force_style_controls_keep_their_slots(self):
        first = r"{\an5\move(127,40,132,41)\blur1}"
        second = r"{\t(0,500,\blur2)}"
        raw = first + "Kimi" + second + "no"
        output = reconstruct_song_member(raw, "Göğe yüksel")
        self.assertEqual(output, first + "Göğe" + second + "yüksel")
        self.assertEqual(_ENGINE._BLOCK_RE.findall(output), _ENGINE._BLOCK_RE.findall(raw))

    def test_repeated_animation_blocks_are_preserved_verbatim(self):
        block = "{\\fad(1,2)}"
        raw = block + "hello" + block
        output = reconstruct_song_member(raw, "merhaba")
        self.assertEqual(output, block + "merhaba" + block)

    def test_large_iclip_payload_survives_verbatim(self):
        payload = "{\\iclip(m " + " ".join(f"{i} {i}" for i in range(1000)) + ") }"
        self.assertGreaterEqual(len(payload), 4800)
        output = reconstruct_song_member(payload + "hello", "merhaba")
        self.assertIn(payload, output)

    def test_multi_chunk_rebuild_keeps_each_control_at_its_source_slot(self):
        block = "{\\fad(1,2)}"
        raw = "hello" + block + "world" + block
        output = reconstruct_song_member(raw, "merhaba dünya")
        self.assertEqual(output, "merhaba" + block + "dünya" + block)
        self.assertEqual(_ENGINE._BLOCK_RE.findall(output), _ENGINE._BLOCK_RE.findall(raw))

    def test_multi_chunk_rebuild_fails_closed_when_translation_has_too_few_words(self):
        block = "{\\fad(1,2)}"
        raw = "hello" + block + "world"
        self.assertEqual(reconstruct_song_member(raw, "merhaba"), raw)

    def test_music_symbol_at_line_start_is_retained(self):
        self.assertTrue(reconstruct_song_member("♪hello", "merhaba").startswith("♪"))

    def test_music_symbol_at_line_end_is_retained(self):
        self.assertTrue(reconstruct_song_member("hello♬", "merhaba").endswith("♬"))

    def test_music_symbols_on_both_ends_are_retained(self):
        self.assertEqual(reconstruct_song_member("♪hello♪", "merhaba"), "♪merhaba♪")

    def test_existing_music_symbols_are_not_duplicated(self):
        self.assertEqual(reconstruct_song_member("♪hello", "♪merhaba"), "♪merhaba")


class OrchestrationTests(unittest.TestCase):
    @staticmethod
    def _group(index, *, section="OP", raw=None, canonical=None):
        return SongGroupRequest(
            group_id=f"g{index}", section=section,
            canonical_text=canonical if canonical is not None else f"line {index}",
            raw_member_texts=raw if raw is not None else {index: f"raw {index}"},
        )

    def test_disabled_makes_zero_calls_and_marks_reason(self):
        calls = []
        result = translate_song_groups([self._group(1)], lambda lines, prompt: calls.append(lines), enabled=False)
        self.assertEqual((result.api_calls, calls, result.skipped_reason), (0, [], "disabled"))
        self.assertEqual(result.updated_texts, {})

    def test_empty_group_list_makes_zero_calls(self):
        calls = []
        result = translate_song_groups([], lambda lines, prompt: calls.append(lines))
        self.assertEqual((result.api_calls, calls), (0, []))

    def test_25_groups_create_three_batches_and_two_five_second_waits(self):
        calls, sleeps = [], []
        def translate(lines, prompt):
            calls.append((list(lines), prompt))
            return ["tr " + line for line in lines]
        result = translate_song_groups(
            [self._group(i) for i in range(25)], translate,
            pacing=SongPacingConfig(batch_size=10, batch_delay_sec=5.0, max_rpm=8),
            sleep_fn=sleeps.append,
        )
        self.assertEqual(result.api_calls, 3)
        self.assertEqual(sleeps, [5.0, 5.0])
        self.assertEqual([len(call[0]) for call in calls], [10, 10, 5])

    def test_single_batch_has_no_interbatch_sleep(self):
        sleeps = []
        result = translate_song_groups([self._group(1)], lambda lines, prompt: ["ok"], sleep_fn=sleeps.append)
        self.assertEqual((result.api_calls, sleeps), (1, []))

    def test_section_groups_receive_section_specific_prompts(self):
        prompts = []
        groups = [self._group(1, section="OP"), self._group(2, section="ED"), self._group(3, section="INSERT")]
        result = translate_song_groups(groups, lambda lines, prompt: (prompts.append(prompt) or ["çeviri"]), sleep_fn=lambda _: None)
        self.assertEqual(result.translated_groups, 3)
        self.assertIn("OP song lyric", prompts[0])
        self.assertIn("ED song lyric", prompts[1])
        self.assertIn("INSERT song lyric", prompts[2])

    def test_group_translation_broadcasts_to_all_members_once(self):
        members = {i: f"{{\\iclip(m 0 0 l {i} 1)}}English lyric" for i in range(269)}
        calls = []
        result = translate_song_groups(
            [self._group(1, raw=members, canonical="English lyric")],
            lambda lines, prompt: (calls.append(lines) or ["Türkçe söz"]),
        )
        self.assertEqual(result.api_calls, 1)
        self.assertEqual(result.broadcast_lines, 269)
        self.assertEqual(result.translated_groups, 1)
        self.assertEqual(len(result.updated_texts), 269)
        for i, output in result.updated_texts.items():
            with self.subTest(member=i):
                self.assertIn(f"\\iclip(m 0 0 l {i} 1)", output)
                self.assertIn("Türkçe söz", output)

    def test_one_api_call_for_layered_group(self):
        raws = {i: f"{{\\pos({i},20)}}hello" for i in range(40)}
        calls = []
        result = translate_song_groups([self._group(1, raw=raws)], lambda lines, prompt: (calls.append(1) or ["merhaba"]))
        self.assertEqual((len(calls), result.broadcast_lines), (1, 40))

    def test_failed_group_does_not_block_valid_group_in_batch(self):
        groups = [self._group(1), self._group(2)]
        result = translate_song_groups(groups, lambda lines, prompt: ["çeviri", ""])
        self.assertEqual(result.translated_groups, 1)
        self.assertEqual(result.failed_groups, 1)
        self.assertIn(1, result.updated_texts)
        self.assertNotIn(2, result.updated_texts)

    def test_missing_response_fails_only_missing_group(self):
        result = translate_song_groups([self._group(1), self._group(2)], lambda lines, prompt: ["çeviri"])
        self.assertEqual((result.translated_groups, result.failed_groups), (1, 1))

    def test_physical_line_break_response_fails_group(self):
        result = translate_song_groups([self._group(1)], lambda lines, prompt: ["satır1\nsatır2"])
        self.assertEqual(result.failed_groups, 1)
        self.assertEqual(result.updated_texts, {})

    def test_exception_fails_batch_without_crashing(self):
        result = translate_song_groups([self._group(1), self._group(2)], lambda lines, prompt: (_ for _ in ()).throw(RuntimeError("offline")))
        self.assertEqual((result.api_calls, result.failed_groups, result.translated_groups), (1, 2, 0))

    def test_non_list_response_fails_batch(self):
        result = translate_song_groups([self._group(1)], lambda lines, prompt: "not a list")
        self.assertEqual(result.failed_groups, 1)

    def test_batch_size_one_makes_one_call_per_group(self):
        result = translate_song_groups(
            [self._group(i) for i in range(4)], lambda lines, prompt: ["ok"],
            pacing=SongPacingConfig(batch_size=1, batch_delay_sec=0, max_rpm=100), sleep_fn=lambda _: None,
        )
        self.assertEqual(result.api_calls, 4)

    def test_zero_delay_does_not_sleep(self):
        sleeps = []
        translate_song_groups([self._group(i) for i in range(3)], lambda lines, prompt: ["ok"] * len(lines),
                              pacing=SongPacingConfig(batch_size=1, batch_delay_sec=0, max_rpm=100), sleep_fn=sleeps.append)
        self.assertEqual(sleeps, [])

    def test_nonpositive_batch_size_is_safely_clamped(self):
        result = translate_song_groups([self._group(1), self._group(2)], lambda lines, prompt: ["ok"],
                                       pacing=SongPacingConfig(batch_size=0, batch_delay_sec=0))
        self.assertEqual(result.api_calls, 2)

    def test_vector_drawing_group_is_not_sent_to_api(self):
        calls = []
        group = self._group(1, raw={1: "{\\p1}m 0 0 l 2 2"})
        result = translate_song_groups([group], lambda lines, prompt: calls.append(lines))
        self.assertEqual((result.api_calls, calls, result.updated_texts), (0, [], {}))

    def test_blank_group_is_not_sent_to_api(self):
        calls = []
        group = self._group(1, canonical="   ")
        result = translate_song_groups([group], lambda lines, prompt: calls.append(lines))
        self.assertEqual((result.api_calls, calls), (0, []))

    def test_context_is_passed_to_translation_callback_prompt(self):
        prompts = []
        context = SongMediaContext(title="Violet Evergarden", song_title="Michishirube")
        translate_song_groups([self._group(1)], lambda lines, prompt: (prompts.append(prompt) or ["Türkçe"]), media_ctx=context)
        self.assertIn("Violet Evergarden", prompts[0])
        self.assertIn("Michishirube", prompts[0])

    def test_updated_texts_keep_member_ids(self):
        result = translate_song_groups([self._group(1, raw={17: "original"})], lambda lines, prompt: ["çeviri"])
        self.assertEqual(set(result.updated_texts), {17})

    def test_bad_group_keeps_members_out_of_updates(self):
        result = translate_song_groups([self._group(1, raw={1: "original"})], lambda lines, prompt: [""])
        self.assertEqual(result.updated_texts, {})
        self.assertEqual(result.failed_groups, 1)

    def test_broadcast_count_is_number_of_member_lines(self):
        result = translate_song_groups([self._group(1, raw={1: "a", 2: "b", 3: "c"})], lambda lines, prompt: ["ok"])
        self.assertEqual(result.broadcast_lines, 3)

    def test_multiple_batches_continue_after_callback_exception(self):
        calls = []
        def translate(lines, prompt):
            calls.append(lines)
            if len(calls) == 1:
                raise RuntimeError("temporary")
            return ["ok"] * len(lines)
        result = translate_song_groups([self._group(i) for i in range(3)], translate,
                                       pacing=SongPacingConfig(batch_size=2, batch_delay_sec=0), sleep_fn=lambda _: None)
        self.assertEqual((result.api_calls, result.failed_groups, result.translated_groups), (2, 2, 1))

    def test_max_rpm_window_adds_wait_after_limit(self):
        sleeps = []
        translate_song_groups([self._group(i) for i in range(9)], lambda lines, prompt: ["ok"],
                              pacing=SongPacingConfig(batch_size=1, batch_delay_sec=5, max_rpm=2), sleep_fn=sleeps.append)
        self.assertTrue(any(delay > 5 for delay in sleeps))

    def test_zero_rpm_disables_rpm_extra_wait(self):
        sleeps = []
        translate_song_groups([self._group(i) for i in range(3)], lambda lines, prompt: ["ok"],
                              pacing=SongPacingConfig(batch_size=1, batch_delay_sec=2, max_rpm=0), sleep_fn=sleeps.append)
        self.assertEqual(sleeps, [2, 2])

    def test_song_symbols_survive_group_broadcast(self):
        result = translate_song_groups([self._group(1, raw={1: "♪hello♪"}, canonical="♪hello♪")], lambda lines, prompt: ["merhaba"])
        self.assertEqual(result.updated_texts[1], "♪merhaba♪")


if __name__ == "__main__":
    unittest.main()
