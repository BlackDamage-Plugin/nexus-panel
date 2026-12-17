# -*- coding: utf-8 -*-
"""
tests/test_song_classifier.py
=============================

processor/song_classifier.py için offline (stdlib-only) birim testleri.

Kapsam:
  - OP/ED/Insert stil tespiti + Option/Top/Signs/Default yanlış pozitif koruması
  - translate_songs=False -> 0 şarkı grubu, tümü skipped_disabled
  - JP/Kanji/Romaji satırların skipped_jp_song_indices'e ayrılması
  - 269 katmanlı \\iclip(m ...) + ön katman OP cümlesinin 1 tek SongLyricGroup
  - \\k/\\kf/\\ko/\\K karaoke + ♪ İngilizce şarkı tespiti
  - Diyalog ile şarkı indekslerinin kesişmemesi (tam ayrık bölümleme)

Gerçek korpus kalıpları (docs/REAL_CORPUS_SONG_KARAOKE_CATALOG.md) temel alınmıştır.
"""

from __future__ import annotations

import time
import unittest

try:
    from processor.song_classifier import (
        SongCueInput,
        SongLyricGroup,
        SongPartitionResult,
        classify_song_cue,
        is_translatable_song_line,
        normalize_visible_text,
        partition_dialogue_and_songs,
        _is_romaji_syllable_sequence,
    )
except ImportError:
    # Fallback: song_classifier.py is strictly stdlib-only, so it can be loaded
    # directly without triggering the full processor package __init__ (which pulls
    # in heavy third-party dependencies). This keeps the suite runnable in any
    # environment (with or without the full dependency tree installed).
    import importlib.util as _ilu
    import os as _os
    import sys as _sys

    _here = _os.path.dirname(_os.path.abspath(__file__))
    _spec = _ilu.spec_from_file_location(
        "processor_song_classifier",
        _os.path.join(_os.path.dirname(_here), "processor", "song_classifier.py"),
    )
    _mod = _ilu.module_from_spec(_spec)
    _sys.modules[_spec.name] = _mod
    _spec.loader.exec_module(_mod)
    SongCueInput = _mod.SongCueInput
    SongLyricGroup = _mod.SongLyricGroup
    SongPartitionResult = _mod.SongPartitionResult
    classify_song_cue = _mod.classify_song_cue
    is_translatable_song_line = _mod.is_translatable_song_line
    normalize_visible_text = _mod.normalize_visible_text
    partition_dialogue_and_songs = _mod.partition_dialogue_and_songs
    _is_romaji_syllable_sequence = _mod._is_romaji_syllable_sequence


def cue(index, style, text, start_ms=0, end_ms=1000, effect="", actor=""):
    return SongCueInput(
        index=index, start_ms=start_ms, end_ms=end_ms,
        style=style, text=text, effect=effect, actor=actor,
    )


class StyleDetectionTests(unittest.TestCase):
    """OP / ED / Insert stil tespiti."""

    def test_op_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "OP", "What is the color"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ed_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "ED", "Even if I'm"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_insert_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "Insert", "Insert song"))
        self.assertTrue(is_song)
        self.assertEqual(section, "INSERT")

    def test_opening_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "Opening", "Opening line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ending_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "Ending", "Ending line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_song_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "Song", "A song"))
        self.assertTrue(is_song)
        self.assertEqual(section, "SONG")

    def test_lyrics_style(self):
        is_song, section, _ = classify_song_cue(cue(0, "Lyrics", "Lyrics line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "SONG")

    def test_op1_numbered(self):
        is_song, section, _ = classify_song_cue(cue(0, "OP1", "OP1 line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ed2_numbered(self):
        is_song, section, _ = classify_song_cue(cue(0, "ED2", "ED2 line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_compact_ope(self):
        is_song, section, _ = classify_song_cue(cue(0, "OPE", "Hello"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_compact_op_e(self):
        is_song, section, _ = classify_song_cue(cue(0, "OP-E", "What is the color"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_compact_ed_r(self):
        # ED-R Romaji -> şarkı, fakat çevrilmez (translate testinde doğrulanır)
        is_song, section, _ = classify_song_cue(cue(0, "ED-R", "kimi no koe"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_compact_opr(self):
        is_song, section, _ = classify_song_cue(cue(0, "OPR", "yume wo mite"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ins1_e(self):
        is_song, section, _ = classify_song_cue(cue(0, "INS1-E", "Insert eng"))
        self.assertTrue(is_song)
        self.assertEqual(section, "INSERT")

    def test_prefixed_english(self):
        is_song, section, _ = classify_song_cue(cue(0, "Asterisk-OP-Eng", "Sing"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_op_kanji(self):
        is_song, section, _ = classify_song_cue(cue(0, "OP - Kanji", "歌"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ed_romaji(self):
        is_song, section, _ = classify_song_cue(cue(0, "ED Romaji", "kimi no"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_signs_ed_is_song(self):
        # "Signs - ED" gerçek bir şarkı stilidir (corpus'ta geçer)
        is_song, section, _ = classify_song_cue(cue(0, "Signs - ED", "Even if"))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_konosuba_op(self):
        is_song, section, _ = classify_song_cue(cue(0, "Konosuba-OP", "OP line"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_opcn_chinese(self):
        is_song, section, _ = classify_song_cue(cue(0, "OPCN", "中文"))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_song_03_eng(self):
        is_song, section, _ = classify_song_cue(cue(0, "song 03 eng", "Hello world"))
        self.assertTrue(is_song)
        self.assertEqual(section, "SONG")

    def test_oped_translation(self):
        is_song, section, _ = classify_song_cue(cue(0, "OPED_Translation", "Song"))
        self.assertTrue(is_song)
        self.assertEqual(section, "SONG")


class FalsePositiveTests(unittest.TestCase):
    """Yanlış pozitif koruması (ASLA şarkı sayılmaz)."""

    def test_option(self):
        is_song, section, _ = classify_song_cue(cue(0, "Option", "Pick one"))
        self.assertFalse(is_song)
        self.assertEqual(section, "")

    def test_top(self):
        is_song, _, _ = classify_song_cue(cue(0, "Top", "Top text"))
        self.assertFalse(is_song)

    def test_stop(self):
        is_song, _, _ = classify_song_cue(cue(0, "Stop", "Stop text"))
        self.assertFalse(is_song)

    def test_signs(self):
        is_song, _, _ = classify_song_cue(cue(0, "Signs", "A sign"))
        self.assertFalse(is_song)

    def test_default(self):
        is_song, _, _ = classify_song_cue(cue(0, "Default", "Default line"))
        self.assertFalse(is_song)

    def test_reed_sign(self):
        is_song, _, _ = classify_song_cue(cue(0, "Reed sign", "Reed"))
        self.assertFalse(is_song)

    def test_credits(self):
        is_song, _, _ = classify_song_cue(cue(0, "Credits", "Credit roll"))
        self.assertFalse(is_song)

    def test_schedule(self):
        is_song, _, _ = classify_song_cue(cue(0, "schedule", "Plan"))
        self.assertFalse(is_song)

    def test_main_copy(self):
        is_song, _, _ = classify_song_cue(cue(0, "Main - Copy", "Copy"))
        self.assertFalse(is_song)

    def test_default_copy(self):
        is_song, _, _ = classify_song_cue(cue(0, "Default - Copy", "Copy"))
        self.assertFalse(is_song)

    def test_sign_kgredhands(self):
        is_song, _, _ = classify_song_cue(cue(0, "Sign - KGRedHands", "Sign"))
        self.assertFalse(is_song)

    def test_edited_speed_overlay_red_bed(self):
        for st in ("Edited", "Speed", "Overlay", "Red", "Bed"):
            with self.subTest(style=st):
                is_song, _, _ = classify_song_cue(cue(0, st, "x"))
                self.assertFalse(is_song)

    def test_dialogue_style_not_song(self):
        is_song, _, _ = classify_song_cue(cue(0, "Default", "Plain dialogue"))
        self.assertFalse(is_song)


class TimeBasedSectionTests(unittest.TestCase):
    """Stil yoksa zaman damgasıyla bölüm tahmini."""

    def test_op_window(self):
        is_song, section, _ = classify_song_cue(
            cue(0, "", "{\\k100}la", start_ms=10_000))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")

    def test_ed_window(self):
        is_song, section, _ = classify_song_cue(
            cue(0, "", "{\\k100}la", start_ms=1_300_000))
        self.assertTrue(is_song)
        self.assertEqual(section, "ED")

    def test_middle_insert(self):
        is_song, section, _ = classify_song_cue(
            cue(0, "", "{\\k100}la", start_ms=600_000))
        self.assertTrue(is_song)
        self.assertEqual(section, "INSERT")

    def test_music_note_op_window(self):
        is_song, section, _ = classify_song_cue(
            cue(0, "", "♪ la la", start_ms=5_000))
        self.assertTrue(is_song)
        self.assertEqual(section, "OP")


class CodeSignalTests(unittest.TestCase):
    """ASS kod sinyalleri (karaoke, müzik simgesi, clip)."""

    def test_karaoke_tag(self):
        is_song, section, reason = classify_song_cue(
            cue(0, "Default", "{\\k100}la", start_ms=10_000))
        self.assertTrue(is_song)
        self.assertEqual(reason, "karaoke_tag")
        self.assertEqual(section, "OP")

    def test_kf_ko_kt_tags(self):
        for tag in ("\\kf100", "\\ko50", "\\kt30"):
            with self.subTest(tag=tag):
                is_song, _, _ = classify_song_cue(
                    cue(0, "Default", "{%s}la" % tag, start_ms=10_000))
                self.assertTrue(is_song)

    def test_uppercase_K_tag(self):
        is_song, _, _ = classify_song_cue(
            cue(0, "Default", "{\\K123}la", start_ms=10_000))
        self.assertTrue(is_song)

    def test_music_note(self):
        is_song, _, reason = classify_song_cue(
            cue(0, "Default", "♪ ♬ melody", start_ms=12_000))
        self.assertTrue(is_song)
        self.assertEqual(reason, "music_note")

    def test_clip_layer_in_window(self):
        is_song, _, reason = classify_song_cue(
            cue(0, "Default", "{\\clip(m 0,0,100,100)}la", start_ms=8_000))
        self.assertTrue(is_song)
        self.assertEqual(reason, "clip_layer")

    def test_clip_layer_outside_window_not_song(self):
        # Orta bölümde clip -> zaman penceresi dışında olduğundan şarkı sayılmaz
        is_song, _, _ = classify_song_cue(
            cue(0, "Default", "{\\iclip(m 0,0,100,100)}la", start_ms=600_000))
        self.assertFalse(is_song)

    def test_effect_karaoke(self):
        is_song, _, reason = classify_song_cue(
            cue(0, "Default", "la", effect="karaoke", start_ms=10_000))
        self.assertTrue(is_song)
        self.assertEqual(reason, "effect:karaoke")


class LanguageDiscriminationTests(unittest.TestCase):
    """Dil ayrımı: çevrilebilir mi?"""

    def test_english_translatable(self):
        self.assertTrue(
            is_translatable_song_line("What is the color of your soul?", "OP-E"))

    def test_english_brave_face(self):
        self.assertTrue(
            is_translatable_song_line("Even if I'm just putting on a brave face", "ED-E"))

    def test_romaji_not_translatable(self):
        self.assertFalse(is_translatable_song_line("kimi no koe ga", ""))

    def test_romaji_yume(self):
        self.assertFalse(is_translatable_song_line("yume wo mite", ""))

    def test_japanese_kana_not_translatable(self):
        self.assertFalse(is_translatable_song_line("君の声が", "OP - Kanji"))

    def test_style_jp_marker_skips(self):
        self.assertFalse(is_translatable_song_line("Some words here", "OP_R"))

    def test_style_romaji_marker_skips(self):
        self.assertFalse(is_translatable_song_line("la la la", "ED Romaji"))

    def test_style_kanji_marker_skips(self):
        self.assertFalse(is_translatable_song_line("歌詞", "OP - Kanji"))

    def test_style_cn_marker_skips(self):
        self.assertFalse(is_translatable_song_line("中文歌词", "OP_CN"))

    def test_empty_text_not_translatable(self):
        self.assertFalse(is_translatable_song_line("", "OP-E"))

    def test_english_with_jp_style_still_translatable(self):
        # Stil İngilizce işaretçisi taşıyorsa ve metin İngilizceyse çevrilir
        self.assertTrue(is_translatable_song_line("Shining through the night", "OP-E"))


class NormalizeVisibleTextTests(unittest.TestCase):
    """normalize_visible_text davranışı."""

    def test_strips_override_blocks(self):
        self.assertEqual(normalize_visible_text("{\\k100}Hello"), "Hello")

    def test_strips_iclip(self):
        self.assertEqual(
            normalize_visible_text("{\\iclip(m 0,0,1,1)}World"), "World")

    def test_collapses_whitespace_and_linebreaks(self):
        self.assertEqual(
            normalize_visible_text("A\\NB  C  "), "A B C")

    def test_identical_after_normalization(self):
        a = "{\\k100}What is the color of your soul?"
        b = "{\\iclip(m 0,0,1,1)}What is the color of your soul?"
        self.assertEqual(normalize_visible_text(a), normalize_visible_text(b))


class ToggleDisabledTests(unittest.TestCase):
    """translate_songs=False -> 0 grup, hepsi skipped_disabled."""

    def _build(self):
        return [
            cue(0, "Default", "Dialogue here"),
            cue(1, "OP-E", "What is the color of your soul?"),
            cue(2, "ED-E", "Even if I'm just putting on a brave face"),
            cue(3, "OP-E", "Shining through the night"),
        ]

    def test_no_groups_when_disabled(self):
        res = partition_dialogue_and_songs(self._build(), translate_songs=False)
        self.assertEqual(len(res.song_groups), 0)

    def test_all_translatable_songs_skipped_disabled(self):
        res = partition_dialogue_and_songs(self._build(), translate_songs=False)
        self.assertIn(1, res.skipped_disabled_song_indices)
        self.assertIn(2, res.skipped_disabled_song_indices)
        self.assertIn(3, res.skipped_disabled_song_indices)
        self.assertEqual(len(res.skipped_disabled_song_indices), 3)

    def test_dialogue_preserved_when_disabled(self):
        res = partition_dialogue_and_songs(self._build(), translate_songs=False)
        self.assertEqual(res.dialogue_indices, [0])

    def test_disjoint_partition_when_disabled(self):
        res = partition_dialogue_and_songs(self._build(), translate_songs=False)
        all_idx = set(range(4))
        got = (set(res.dialogue_indices)
               | set(res.skipped_disabled_song_indices)
               | set(res.skipped_jp_song_indices))
        self.assertEqual(got, all_idx)


class JapaneseSkipTests(unittest.TestCase):
    """JP/Kanji/Romaji satırlar skipped_jp_song_indices'e gider."""

    def test_romaji_style_skipped(self):
        cues = [cue(0, "OP-R", "kimi no koe ga")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(res.skipped_jp_song_indices, [0])
        self.assertEqual(len(res.song_groups), 0)

    def test_romaji_text_skipped(self):
        cues = [cue(0, "OP-E", "yume wo mite")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)

    def test_japanese_kana_skipped(self):
        cues = [cue(0, "OP - Kanji", "君の声が響く")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)

    def test_actor_rom_skipped(self):
        cues = [cue(0, "OP-E", "kimi no koe ga", actor="rom")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)

    def test_actor_R_skipped(self):
        cues = [cue(0, "ED-E", "yume wo mite", actor="R")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)

    def test_cn_style_skipped(self):
        cues = [cue(0, "OP_CN", "中文歌词")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)

    def test_vector_draw_skipped_zero_tokens(self):
        cues = [cue(0, "OP-E", "{\\p1}m 0 0 l 100 100")]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertIn(0, res.skipped_jp_song_indices)
        self.assertEqual(len(res.song_groups), 0)


class LayerDedupTests(unittest.TestCase):
    """Katman tekilleştirme (269 katman -> 1 grup)."""

    def test_269_iclip_layers_one_group(self):
        base = "What is the color of your soul?"
        cues = []
        for i in range(269):
            text = "{\\iclip(m %d,%d,%d,%d)}%s" % (i, i, i + 1, i + 1, base)
            cues.append(cue(i, "OP-E", text, start_ms=5_000 + i, end_ms=6_000 + i))
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(len(res.song_groups), 1)
        g = res.song_groups[0]
        self.assertEqual(len(g.member_indices), 269)
        self.assertEqual(g.canonical_text, base)
        self.assertEqual(g.section, "OP")
        self.assertTrue(g.has_clip_layers)

    def test_karaoke_and_gradient_flags(self):
        cues = [
            cue(0, "OP-E", "{\\k100\\c&H00FF00&}Sing", start_ms=5_000),
            cue(1, "OP-E", "{\\k120\\c&HFF0000&}a song", start_ms=5_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(len(res.song_groups), 2)
        for g in res.song_groups:
            self.assertTrue(g.has_karaoke)
            self.assertTrue(g.has_gradient)

    def test_different_sentences_different_groups(self):
        cues = [
            cue(0, "OP-E", "First sentence here", start_ms=5_000),
            cue(1, "OP-E", "Second sentence now", start_ms=5_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(len(res.song_groups), 2)

    def test_same_text_diff_section_different_groups(self):
        cues = [
            cue(0, "OP-E", "Same words", start_ms=5_000),
            cue(1, "ED-E", "Same words", start_ms=5_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(len(res.song_groups), 2)
        sections = {g.section for g in res.song_groups}
        self.assertEqual(sections, {"OP", "ED"})

    def test_canonical_text_clean(self):
        cues = [
            cue(0, "OP-E", "{\\k100}Clean lyric line", start_ms=5_000),
            cue(1, "OP-E", "{\\iclip(m 0,0,1,1)}Clean lyric line", start_ms=5_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        self.assertEqual(len(res.song_groups), 1)
        self.assertEqual(res.song_groups[0].canonical_text, "Clean lyric line")

    def test_group_timing_spans_members(self):
        cues = [
            cue(0, "OP-E", "Shining through the night", start_ms=5_000, end_ms=6_000),
            cue(1, "OP-E", "Shining through the night", start_ms=50_000, end_ms=51_000),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        g = res.song_groups[0]
        self.assertEqual(g.start_ms, 5_000)
        self.assertEqual(g.end_ms, 51_000)


class DisjointPartitionTests(unittest.TestCase):
    """Tam ayrık bölümleme: dialogue + song_members + skipped_jp + skipped_disabled == all."""

    def test_full_disjoint_union(self):
        cues = [
            cue(0, "Default", "Dialogue one"),
            cue(1, "OP-E", "What is the color of your soul?", start_ms=5_000),
            cue(2, "ED-E", "Even if I'm just putting on a brave face", start_ms=5_500),
            cue(3, "OP-R", "kimi no koe ga", start_ms=6_000),
            cue(4, "OP - Kanji", "君の声が", start_ms=6_500),
            cue(5, "Option", "Not a song at all"),
            cue(6, "OP-E", "Shining through the night", start_ms=7_000),
            cue(7, "Sign - KGRedHands", "A sign", start_ms=7_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        all_idx = set(range(8))
        song_members = set()
        for g in res.song_groups:
            song_members.update(g.member_indices)
        got = (set(res.dialogue_indices)
               | song_members
               | set(res.skipped_jp_song_indices)
               | set(res.skipped_disabled_song_indices))
        self.assertEqual(got, all_idx)
        # Çakışma yok
        buckets = [
            set(res.dialogue_indices), song_members,
            set(res.skipped_jp_song_indices),
            set(res.skipped_disabled_song_indices),
        ]
        for i in range(len(buckets)):
            for j in range(i + 1, len(buckets)):
                self.assertEqual(buckets[i] & buckets[j], set())

    def test_no_overlap_dialogue_vs_song(self):
        cues = [
            cue(0, "Default", "Talk"),
            cue(1, "OP-E", "What is the color of your soul?", start_ms=5_000),
            cue(2, "ED-E", "Even if I'm brave", start_ms=5_500),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=True)
        song_members = set()
        for g in res.song_groups:
            song_members.update(g.member_indices)
        self.assertEqual(set(res.dialogue_indices) & song_members, set())

    def test_mixed_translate_off_disjoint(self):
        cues = [
            cue(0, "Default", "Talk"),
            cue(1, "OP-E", "What is the color of your soul?", start_ms=5_000),
            cue(2, "OP-R", "kimi no koe ga", start_ms=5_500),
            cue(3, "ED-E", "Even if I'm brave", start_ms=6_000),
        ]
        res = partition_dialogue_and_songs(cues, translate_songs=False)
        all_idx = set(range(4))
        song_members = set()
        for g in res.song_groups:
            song_members.update(g.member_indices)
        got = (set(res.dialogue_indices)
               | song_members
               | set(res.skipped_jp_song_indices)
               | set(res.skipped_disabled_song_indices))
        self.assertEqual(got, all_idx)


class RomajiMatcherSafetyTests(unittest.TestCase):
    def test_long_ambiguous_romaji_prefix_fails_linearly(self):
        # The former repeated alternation had exponentially many splits for
        # ``nka`` prefixes followed by a failing suffix.
        word = "nka" * 200 + "x"
        started = time.perf_counter()
        self.assertFalse(_is_romaji_syllable_sequence(word))
        self.assertLess(time.perf_counter() - started, 0.05)


class ResultStructureTests(unittest.TestCase):
    """Sonuç veri yapısı bütünlüğü."""

    def test_result_is_dataclass(self):
        res = partition_dialogue_and_songs([cue(0, "Default", "x")])
        self.assertIsInstance(res, SongPartitionResult)

    def test_stats_present(self):
        cues = [cue(0, "OP-E", "What is the color of your soul?", start_ms=5_000)]
        res = partition_dialogue_and_songs(cues)
        self.assertIn("total_cues", res.stats)
        self.assertEqual(res.stats["total_cues"], 1)
        self.assertEqual(res.stats["song_groups"], 1)
        self.assertEqual(res.stats["song_member_lines"], 1)

    def test_empty_input(self):
        res = partition_dialogue_and_songs([])
        self.assertEqual(res.dialogue_indices, [])
        self.assertEqual(res.song_groups, [])
        self.assertEqual(res.skipped_jp_song_indices, [])
        self.assertEqual(res.skipped_disabled_song_indices, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
