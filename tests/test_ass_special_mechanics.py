#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""3 Özel ASS Mekanik Motoru testleri — tamamen offline, stdlib unittest.

Kapsam:
  * ass_inline_span_translator  — cümle içi tag bütünlüğü + fallback (26 test)
  * ass_gradient_interpolator   — RGB/BGR & frz gradient + \\p1 koruması (26 test)
  * ass_karaoke_retimer         — tam süre korunumu (22 test)

Çalıştırma:  python -m unittest tests/test_ass_special_mechanics.py -v
"""

import unittest

from ass_inline_span_translator import (
    PreparedSentence,
    prepare_whole_sentence,
    restore_whole_sentence,
)
from ass_gradient_interpolator import (
    GradientCue,
    GradientTrack,
    detect_per_char_gradient,
    reapply_gradient,
)
from ass_karaoke_retimer import (
    KaraokeLine,
    KaraokeSyllable,
    parse_karaoke_line,
    retime_karaoke_line,
)


# ===========================================================================
# 1. Cümle İçi Tag Bölünmesini Önleme
# ===========================================================================

class TestInlineSpanTranslator(unittest.TestCase):

    # --- hazırlık ---

    def test_leading_block_split(self):
        prep = prepare_whole_sentence(r"{\pos(1,2)\fad(100,100)\an8}Merhaba dünya")
        self.assertEqual(prep.leading_prefix, r"{\pos(1,2)\fad(100,100)\an8}")
        self.assertEqual(prep.masked_text, "Merhaba dünya")

    def test_leading_block_with_whitespace(self):
        prep = prepare_whole_sentence(r" {\pos(1,2)}selam")
        self.assertEqual(prep.leading_prefix, r" {\pos(1,2)}")
        self.assertEqual(prep.masked_text, "selam")

    def test_no_leading_block(self):
        prep = prepare_whole_sentence("Kısa bir cümle.")
        self.assertEqual(prep.leading_prefix, "")
        self.assertEqual(prep.masked_text, "Kısa bir cümle.")

    def test_sentence_stays_whole(self):
        # "and for {\i1}Kirito{\i0}-kun's sake as well," TEK BÜTÜN cümle kalmalı
        prep = prepare_whole_sentence(r"and for {\i1}Kirito{\i0}-kun's sake as well,")
        self.assertNotIn("{", prep.masked_text)
        self.assertNotIn("\\", prep.masked_text)
        self.assertIn("and for", prep.masked_text)
        self.assertIn("Kirito", prep.masked_text)
        self.assertIn("-kun's sake as well,", prep.masked_text)
        self.assertEqual(len(prep.placeholders), 2)

    def test_spec_example_sentence(self):
        prep = prepare_whole_sentence(r"and for {\i1}Kirito{\i0}-kun's sake as well,")
        self.assertEqual(prep.masked_text,
                         "and for ⟪NX_0001⟫Kirito⟪NX_0002⟫-kun's sake as well,")
        self.assertEqual(prep.placeholders,
                         (("⟪NX_0001⟫", r"{\i1}"), ("⟪NX_0002⟫", r"{\i0}")))

    def test_italic_pair_masked(self):
        prep = prepare_whole_sentence(r"{\i1}önemli{\i0} kelime")
        self.assertEqual(prep.leading_prefix, r"{\i1}")   # baştaki blok → prefix
        self.assertEqual(prep.masked_text, "önemli⟪NX_0001⟫ kelime")
        self.assertEqual(prep.placeholders, (("⟪NX_0001⟫", r"{\i0}"),))

    def test_line_break_masked(self):
        prep = prepare_whole_sentence(r"Satır bir\NSatır iki")
        self.assertEqual(prep.masked_text, "Satır bir⟪NX_0001⟫Satır iki")
        self.assertEqual(prep.placeholders, (("⟪NX_0001⟫", r"\N"),))

    def test_color_fs_fn_masked(self):
        prep = prepare_whole_sentence(r"{\pos(1,2)}a{\c&HFF0000&}b{\fs20}c{\fnArial}d")
        self.assertEqual(prep.leading_prefix, r"{\pos(1,2)}")
        self.assertEqual(prep.masked_text, "a⟪NX_0001⟫b⟪NX_0002⟫c⟪NX_0003⟫d")
        self.assertEqual([t for _p, t in prep.placeholders],
                         [r"{\c&HFF0000&}", r"{\fs20}", r"{\fnArial}"])

    def test_placeholder_format_sequential(self):
        prep = prepare_whole_sentence(r"{\i1}a{\i0}b{\b1}c{\b0}d")
        phs = [p for p, _t in prep.placeholders]
        self.assertEqual(phs, ["⟪NX_0001⟫", "⟪NX_0002⟫", "⟪NX_0003⟫"])

    def test_placeholder_map_property(self):
        prep = prepare_whole_sentence(r"{\i1}x{\i0}")
        self.assertEqual(prep.placeholder_map["⟪NX_0001⟫"], r"{\i0}")

    def test_multiline_input_normalized(self):
        prep = prepare_whole_sentence("bir\niki\r\nüç")
        self.assertNotIn("\n", prep.original_text)
        self.assertNotIn("\r", prep.original_text)
        self.assertEqual(prep.masked_text, "bir iki üç")

    def test_empty_input(self):
        prep = prepare_whole_sentence("")
        self.assertEqual(prep.leading_prefix, "")
        self.assertEqual(prep.masked_text, "")
        self.assertEqual(prep.placeholders, ())

    def test_no_tags_identity(self):
        prep = prepare_whole_sentence("Düz metin, etiketsiz.")
        self.assertEqual(prep.masked_text, "Düz metin, etiketsiz.")
        self.assertEqual(prep.placeholders, ())

    # --- geri oturtma ---

    def test_round_trip_exact(self):
        original = r"{\pos(1,2)\fad(100,100)}and for {\i1}Kirito{\i0}-kun's sake as well,"
        prep = prepare_whole_sentence(original)
        restored = restore_whole_sentence(prep.masked_text, prep)
        self.assertEqual(restored, prep.original_text)

    def test_round_trip_order_preserved(self):
        original = r"{\an8}a{\i1}b{\c&HFF0000&}c\Nd{\fs20}e"
        prep = prepare_whole_sentence(original)
        restored = restore_whole_sentence(prep.masked_text, prep)
        self.assertEqual(restored, prep.original_text)

    def test_restore_translated_with_placeholders(self):
        prep = prepare_whole_sentence(r"and for {\i1}Kirito{\i0}-kun's sake as well,")
        translated = "ve ayrıca ⟪NX_0001⟫Kirito⟪NX_0002⟫-kun için de,"
        out = restore_whole_sentence(translated, prep)
        self.assertEqual(out, r"ve ayrıca {\i1}Kirito{\i0}-kun için de,")

    def test_restore_strict_ok(self):
        prep = prepare_whole_sentence(r"selam {\i1}dostlar{\i0}!")
        out = restore_whole_sentence(prep.masked_text, prep, strict=True)
        self.assertEqual(out, prep.original_text)

    def test_missing_placeholder_fallback(self):
        # AI yer tutucuyu düşürdü → etiket cümlenin SONUNA güvenle eklenir
        prep = prepare_whole_sentence(r"{\pos(1,2)}and for {\i1}Kirito{\i0}'s sake")
        out = restore_whole_sentence("Kirito için", prep)
        self.assertEqual(out, r"{\pos(1,2)}Kirito için{\i1}{\i0}")

    def test_missing_multiple_order_preserved(self):
        prep = prepare_whole_sentence(r"{\an8}a{\i1}b{\b1}c{\c&HFF0000&}d")
        out = restore_whole_sentence("çeviri burada", prep)
        self.assertEqual(out, r"{\an8}çeviri burada{\i1}{\b1}{\c&HFF0000&}")

    def test_unknown_placeholder_stripped(self):
        prep = prepare_whole_sentence(r"{\an8}selam {\i1}dost{\i0}")
        out = restore_whole_sentence("Selam ⟪NX_9999⟫dostlar", prep)
        self.assertNotIn("⟪", out)
        self.assertEqual(out, r"{\an8}Selam dostlar{\i1}{\i0}")

    def test_corrupt_placeholder_stripped(self):
        prep = prepare_whole_sentence(r"{\an8}selam {\i1}dost{\i0}")
        out = restore_whole_sentence("Selam ⟪NX_01⟫bozuk ⟪nabız⟫dost", prep)
        self.assertNotIn("⟪", out)
        self.assertEqual(out, r"{\an8}Selam bozuk dost{\i1}{\i0}")

    def test_strict_missing_raises(self):
        prep = prepare_whole_sentence(r"{\i1}a{\i0}b")
        with self.assertRaises(ValueError):
            restore_whole_sentence("eksik çevir", prep, strict=True)

    def test_strict_unknown_raises(self):
        prep = prepare_whole_sentence(r"{\i1}a{\i0}b")
        with self.assertRaises(ValueError):
            restore_whole_sentence("a⟪NX_9999⟫b", prep, strict=True)

    def test_strict_corrupt_raises(self):
        prep = prepare_whole_sentence(r"{\i1}a{\i0}b")
        with self.assertRaises(ValueError):
            restore_whole_sentence("a⟪bozuk⟫b", prep, strict=True)

    def test_strict_raw_tag_raises(self):
        prep = prepare_whole_sentence(r"{\i1}a{\i0}b")
        with self.assertRaises(ValueError):
            restore_whole_sentence(r"ham {\i1}sızıntı", prep, strict=True)

    def test_raw_tag_leak_stripped(self):
        prep = prepare_whole_sentence(r"{\an8}selam {\i1}dost{\i0}")
        out = restore_whole_sentence(r"Selam {\i1}dostlar", prep)
        self.assertNotIn(r"{\i1}", out.replace(r"{\i1}", "", 1))  # yalnızca geri oturan
        self.assertEqual(out, r"{\an8}Selam dostlar{\i1}{\i0}")

    def test_no_newline_in_output(self):
        prep = prepare_whole_sentence(r"{\an8}a{\i1}b{\i0}")
        out = restore_whole_sentence("satır bir\nsatır iki ⟪NX_0001⟫", prep)
        self.assertNotIn("\n", out)
        self.assertNotIn("\r", out)
        self.assertIn(r"{\i1}", out)

    def test_restored_output_no_placeholder_leftovers(self):
        prep = prepare_whole_sentence(r"{\an8}a{\i1}b{\i0}c")
        out = restore_whole_sentence("x ⟪NX_0001⟫ y ⟪NX_0002⟫ z", prep)
        self.assertNotIn("⟪", out)
        self.assertNotIn("⟫", out)
        self.assertEqual(out, r"{\an8}x {\i1} y {\i0} z")

    def test_empty_translation_safe(self):
        prep = prepare_whole_sentence(r"{\pos(1,2)}merhaba {\i1}dünya{\i0}")
        out = restore_whole_sentence("", prep)
        self.assertEqual(out, r"{\pos(1,2)}{\i1}{\i0}")


# ===========================================================================
# 2. Harf Gradient Yeniden Dağıtıcı
# ===========================================================================

class TestGradientInterpolator(unittest.TestCase):

    # --- tespit ---

    def test_none_when_no_tags(self):
        self.assertIsNone(detect_per_char_gradient("Düz metin."))

    def test_none_single_color(self):
        self.assertIsNone(detect_per_char_gradient(r"{\c&HFF0000&}AB"))

    def test_none_flat_repeated_color(self):
        self.assertIsNone(detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&HFF0000&}CD"))

    def test_detect_two_stop_c(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        self.assertIsNotNone(g)
        self.assertEqual(len(g.tracks), 1)
        self.assertEqual(g.tracks[0].channel, "c")
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))

    def test_detect_1c_normalized_to_c(self):
        g = detect_per_char_gradient(r"{\1c&HFF0000&}AB{\1c&H00FF00&}CD")
        self.assertEqual(g.tracks[0].channel, "c")

    def test_detect_3c(self):
        g = detect_per_char_gradient(r"{\3c&H0000FF&}AB{\3c&HFFFF00&}CD")
        self.assertEqual(g.tracks[0].channel, "3c")

    def test_detect_4c(self):
        g = detect_per_char_gradient(r"{\4c&H0000FF&}AB{\4c&HFFFF00&}CD")
        self.assertEqual(g.tracks[0].channel, "4c")

    def test_detect_frz(self):
        g = detect_per_char_gradient(r"{\frz10}AB{\frz20}CD")
        self.assertEqual(g.tracks[0].channel, "frz")
        self.assertEqual(g.tracks[0].stops, (10.0, 20.0))

    def test_karaoke_blocks_excluded(self):
        # \\kf tag'i gradient adayı değil; renk durakları yine yakalanır
        g = detect_per_char_gradient(
            r"{\pos(1,2)\kf20}AB{\c&HFF0000&}CD{\c&H00FF00&}EF")
        self.assertIsNotNone(g)
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))

    def test_p1_drawing_body_excluded_from_clean(self):
        g = detect_per_char_gradient(
            r"{\c&HFF0000&}AB{\p1}m 0 0 l 100 0{\p0}CD{\c&H00FF00&}EF")
        self.assertIsNotNone(g)
        self.assertEqual(g.clean_text, "ABCDEF")   # çizim gövdesi temiz metinde yok
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))

    def test_p1_only_line_returns_none(self):
        self.assertIsNone(detect_per_char_gradient(
            r"{\pos(1,2)\p1}m 0 0 l 100 0{\p0}"))

    def test_leading_block_preserved(self):
        g = detect_per_char_gradient(r"{\pos(1,2)\fad(100,100)}AB{\c&HFF0000&}CD{\c&H00FF00&}EF")
        self.assertEqual(g.leading_prefix, r"{\pos(1,2)\fad(100,100)}")
        out = reapply_gradient("XX YY ZZ", g)
        self.assertTrue(out.startswith(r"{\pos(1,2)\fad(100,100)}"))

    def test_leading_color_counts_as_first_stop(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))
        self.assertEqual(g.leading_prefix, r"{\c&HFF0000&}")

    def test_clean_text_extraction(self):
        g = detect_per_char_gradient(r"{\fs20}AB{\i1}CD{\i0}EF{\c&HFF0000&}GH{\c&H00FF00&}IJ")
        self.assertEqual(g.clean_text, "ABCDEFGHIJ")

    def test_stops_normalized_uppercase(self):
        g = detect_per_char_gradient(r"{\c&Hff0000&}AB{\c&H00ff00&}CD")
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))

    def test_alpha8_digit_color_parsed(self):
        g = detect_per_char_gradient(r"{\c&H80FF0000&}AB{\c&H8000FF00&}CD")
        self.assertEqual(g.tracks[0].stops, ("&HFF0000&", "&H00FF00&"))

    # --- yeniden dağıtım ---

    def test_reapply_tag_per_letter(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("ABC", g)
        self.assertEqual(out.count("{"), 4)   # leading + 3 harf
        self.assertNotIn("\n", out)

    def test_spaces_get_no_tag(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("A B C", g)
        self.assertEqual(out.count("{"), 4)   # 3 harf + leading; boşluklara tag yok
        self.assertIn("}A ", out)
        self.assertIn("}B ", out)

    def test_endpoints_exact_bgr(self):
        g = detect_per_char_gradient(r"{\c&H0000FF&}xy{\c&HFF0000&}zw")  # kırmızı -> mavi
        out = reapply_gradient("AZ", g)
        self.assertIn(r"{\c&H0000FF&}A", out)   # ilk harf = ilk durak (BGR birebir)
        self.assertIn(r"{\c&HFF0000&}Z", out)   # son harf = son durak

    def test_midpoint_interpolation_half_up(self):
        g = detect_per_char_gradient(r"{\c&H0000FF&}xy{\c&HFF0000&}zw")
        out = reapply_gradient("ABC", g)
        # orta harf: B 0->255 orta 127.5 -> 128 (0x80), R 255->0 orta -> 0x80
        self.assertIn(r"{\c&H800080&}B", out)

    def test_turkish_letters_counted(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("ÇğİöŞü", g)   # 6 harf (çğıöşü dahil)
        self.assertEqual(out.count("{"), 7)   # leading + 6

    def test_frz_interpolation_and_format(self):
        g = detect_per_char_gradient(r"{\frz10}AB{\frz20}CD")
        out = reapply_gradient("XYZ", g)
        self.assertIn(r"{\frz15}Y", out)      # tam orta: 15
        self.assertIn(r"{\frz10}X", out)
        self.assertIn(r"{\frz20}Z", out)
        self.assertNotIn(".0", out)           # 10.0 -> "10" biçiminde

    def test_multi_track_combined_block(self):
        g = detect_per_char_gradient(
            r"{\c&HFF0000&}AB{\c&H00FF00&}CD{\frz10}EF{\frz30}GH")
        self.assertEqual(len(g.tracks), 2)
        out = reapply_gradient("AA", g)
        self.assertIn(r"{\c&HFF0000&\frz10}A", out)
        self.assertIn(r"{\c&H00FF00&\frz30}A", out)

    def test_no_letters_passthrough(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("123 !?", g)
        self.assertEqual(out, g.leading_prefix + "123 !?")

    def test_single_letter_first_stop(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("Q", g)
        self.assertIn(r"{\c&HFF0000&}Q", out)

    def test_backslash_N_preserved_no_ramp(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient(r"A\NB", g)
        self.assertIn(r"\N", out)             # baskı komutu korunur
        self.assertEqual(out.count("{"), 3)   # leading + 2 harf (\\N rampayı ilerletmez)

    def test_reapply_output_no_newlines(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("bir\niki", g)
        self.assertNotIn("\n", out)
        self.assertNotIn("\r", out)

    def test_empty_translation_no_letters(self):
        g = detect_per_char_gradient(r"{\c&HFF0000&}AB{\c&H00FF00&}CD")
        out = reapply_gradient("", g)
        self.assertEqual(out, g.leading_prefix)


# ===========================================================================
# 3. Karaoke Süre Dağıtıcı
# ===========================================================================

class TestKaraokeRetimer(unittest.TestCase):

    # --- ayrıştırma ---

    def test_parse_k(self):
        kl = parse_karaoke_line(r"{\k15}La {\k10}la")
        self.assertIsNotNone(kl)
        self.assertEqual([s.mode for s in kl.syllables], ["k", "k"])
        self.assertEqual([s.duration for s in kl.syllables], [15, 10])

    def test_parse_kf(self):
        kl = parse_karaoke_line(r"{\kf20}Mer {\kf12}ha{\kf8}ba")
        self.assertEqual([s.duration for s in kl.syllables], [20, 12, 8])
        self.assertEqual(kl.total_cs, 40)

    def test_parse_ko(self):
        kl = parse_karaoke_line(r"{\ko10}a{\ko5}b")
        self.assertEqual([s.mode for s in kl.syllables], ["ko", "ko"])

    def test_parse_K(self):
        kl = parse_karaoke_line(r"{\K12}X{\K13}Y")
        self.assertEqual([s.mode for s in kl.syllables], ["K", "K"])
        self.assertEqual(kl.total_cs, 25)

    def test_parse_none_without_karaoke(self):
        self.assertIsNone(parse_karaoke_line("Sadece düz metin."))
        self.assertIsNone(parse_karaoke_line(r"{\pos(1,2)}etiketli ama karaoke değil"))

    def test_parse_total_cs(self):
        kl = parse_karaoke_line(r"{\kf20}a{\kf13}b{\kf7}c")
        self.assertEqual(kl.total_cs, 40)

    def test_parse_leading_prefix(self):
        kl = parse_karaoke_line(r"{\pos(1,2)\fad(100,100)}{\kf20}Mer {\kf12}ha")
        self.assertEqual(kl.leading_prefix, r"{\pos(1,2)\fad(100,100)}")
        self.assertEqual(len(kl.syllables), 2)

    def test_parse_mixed_modes(self):
        kl = parse_karaoke_line(r"{\kf20}a{\k10}b{\ko5}c{\K7}d")
        self.assertEqual([s.mode for s in kl.syllables], ["kf", "k", "ko", "K"])
        self.assertEqual(kl.mode, "kf")
        self.assertEqual(kl.total_cs, 42)

    def test_parse_syllable_texts(self):
        kl = parse_karaoke_line(r"{\kf20}Mer {\kf12}ha{\kf8}ba")
        self.assertEqual([s.text for s in kl.syllables], ["Mer ", "ha", "ba"])

    def test_parse_nested_style_tags_kept(self):
        kl = parse_karaoke_line(r"{\kf20}He{\i1}llo{\kf10}x")
        self.assertEqual(kl.syllables[0].text, r"He{\i1}llo")
        self.assertEqual(kl.syllables[1].text, "x")

    def test_parse_zero_duration(self):
        kl = parse_karaoke_line(r"{\kf0}a")
        self.assertEqual(kl.total_cs, 0)

    # --- yeniden zamanlama ---

    def test_retime_exact_total_preserved(self):
        kl = parse_karaoke_line(r"{\kf20}Mer {\kf12}ha{\kf8}ba")  # toplam 40
        out = retime_karaoke_line("Başka bir çeviri cümlesi", kl)
        kl2 = parse_karaoke_line(out)
        self.assertEqual(kl2.total_cs, 40)   # 1 cs bile sapma yok

    def test_retime_proportional(self):
        kl = parse_karaoke_line(r"{\kf40}aaaa")   # toplam 40
        out = retime_karaoke_line("aa bb", kl)    # eşit ağırlık -> 20/20
        kl2 = parse_karaoke_line(out)
        self.assertEqual([s.duration for s in kl2.syllables], [20, 20])

    def test_retime_largest_remainder(self):
        kl = parse_karaoke_line(r"{\kf10}aaaaaa")  # toplam 10
        # ağırlıklar 1,2,3 (toplam 6) -> ham 1.67/3.33/5.0 -> taban 1/3/5, kalan 1 -> ilk
        out = retime_karaoke_line("a bb ccc", kl)
        kl2 = parse_karaoke_line(out)
        self.assertEqual([s.duration for s in kl2.syllables], [2, 3, 5])

    def test_retime_tie_break_deterministic(self):
        kl = parse_karaoke_line(r"{\kf4}xxx")       # toplam 4
        out = retime_karaoke_line("aa bb cc", kl)   # eşit kesirler -> önce gelen +1 alır
        kl2 = parse_karaoke_line(out)
        self.assertEqual([s.duration for s in kl2.syllables], [2, 1, 1])

    def test_retime_mode_k(self):
        kl = parse_karaoke_line(r"{\kf20}a{\kf20}b")
        out = retime_karaoke_line("bir iki", kl, mode="k")
        self.assertIn(r"{\k", out)
        self.assertEqual(parse_karaoke_line(out).total_cs, 40)

    def test_retime_mode_K(self):
        kl = parse_karaoke_line(r"{\kf20}a{\kf20}b")
        out = retime_karaoke_line("bir iki", kl, mode="K")
        self.assertIn(r"{\K", out)

    def test_retime_invalid_mode_raises(self):
        kl = parse_karaoke_line(r"{\kf10}a")
        with self.assertRaises(ValueError):
            retime_karaoke_line("kelime", kl, mode="xx")

    def test_retime_empty_translation_fallback(self):
        original = r"{\pos(1,2)}{\kf20}Mer {\kf12}ha"
        kl = parse_karaoke_line(original)
        out = retime_karaoke_line("   ", kl)
        self.assertEqual(out, original)

    def test_retime_single_word(self):
        kl = parse_karaoke_line(r"{\pos(1,2)}{\kf20}a{\kf13}b")   # toplam 33
        out = retime_karaoke_line("uzunkelime", kl)
        self.assertEqual(out, r"{\pos(1,2)}{\kf33}uzunkelime")
        self.assertEqual(parse_karaoke_line(out).total_cs, 33)

    def test_retime_turkish_words(self):
        kl = parse_karaoke_line(r"{\kf12}aaaa")     # toplam 12
        # "çğıöşü"(6) + "ab"(2) -> ağırlık 6:2 -> 9:3
        out = retime_karaoke_line("çğıöşü ab", kl)
        kl2 = parse_karaoke_line(out)
        self.assertEqual([s.duration for s in kl2.syllables], [9, 3])

    def test_retime_sum_roundtrip_parse(self):
        kl = parse_karaoke_line(r"{\k7}a{\kf11}b{\ko13}c{\K17}d")  # toplam 48
        for text in ("bir", "bir iki", "bir iki üç dört beş altı"):
            out = retime_karaoke_line(text, kl)
            self.assertEqual(parse_karaoke_line(out).total_cs, 48, text)

    def test_retime_more_words_than_total_cs(self):
        kl = parse_karaoke_line(r"{\kf3}aaa")       # toplam 3
        out = retime_karaoke_line("aa bb cc dd ee", kl)  # 5 kelime > 3 cs
        kl2 = parse_karaoke_line(out)
        self.assertEqual(kl2.total_cs, 3)           # toplam yine korunuyor
        self.assertEqual(sum(s.duration for s in kl2.syllables), 3)

    def test_retime_output_has_leading_prefix(self):
        kl = parse_karaoke_line(r"{\pos(1,2)\an8}{\kf20}a{\kf20}b")
        out = retime_karaoke_line("bir iki", kl)
        self.assertTrue(out.startswith(r"{\pos(1,2)\an8}"))

    def test_retime_no_newlines(self):
        kl = parse_karaoke_line(r"{\kf20}a{\kf20}b")
        out = retime_karaoke_line("bir\niki", kl)
        self.assertNotIn("\n", out)


class TestInlineSpanDoubleBraceRoundTrip(unittest.TestCase):
    """Regression tests from the real nested-brace fansub audit."""

    def assert_opaque_and_exact(self, source):
        prepared = prepare_whole_sentence(source)
        self.assertNotIn("{", prepared.masked_text)
        self.assertNotIn("}", prepared.masked_text)
        self.assertEqual(restore_whole_sentence(prepared.masked_text, prepared), source)
        return prepared

    def test_double_braced_da_capo_comment_exact(self):
        self.assert_opaque_and_exact('{{"Da Capo II"  ep02 translated by taqmir (taqmir@gmail.com)}}')

    def test_double_braced_end_comment_exact(self):
        self.assert_opaque_and_exact("{{END - I love Minatsu, thank you! }}")

    def test_double_braced_comment_after_leading_ass_tag(self):
        source = r"{\\be1}{{Da Capo II - ep08}}"
        prepared = self.assert_opaque_and_exact(source)
        self.assertEqual(prepared.leading_prefix, r"{\\be1}")
        self.assertEqual(prepared.masked_text, "⟪NX_0001⟫")

    def test_double_braced_credit_after_leading_tag(self):
        source = r"{\\be1}{{translated by taqmir (taqmir@gmail.com)}}"
        self.assert_opaque_and_exact(source)

    def test_double_braced_start_and_end_comments(self):
        self.assert_opaque_and_exact("{{Start}} ordinary text {{End}}")

    def test_nested_braces_with_inner_ass_blocks_are_one_exact_token(self):
        source = r"{sign: Girls Dormitories {\\fnNyala}-{\\fn} Angel Area}"
        prepared = self.assert_opaque_and_exact(source)
        self.assertEqual(len(prepared.placeholders), 1)
        self.assertEqual(prepared.placeholders[0][1], source)

    def test_balanced_brace_comment_embedded_in_sentence(self):
        self.assert_opaque_and_exact('Intro {{"quoted {nested} note"}} outro')

    def test_unmatched_opening_brace_is_opaque_through_line_end(self):
        self.assert_opaque_and_exact("Before {{unfinished {comment}")

    def test_unmatched_closing_brace_is_masked_and_restored(self):
        self.assert_opaque_and_exact("Before extra }} and after")

    def test_extra_open_and_close_braces_round_trip(self):
        self.assert_opaque_and_exact("left } middle {right}} tail {")

    def test_multiple_nested_blocks_keep_order(self):
        source = "A {{first}} B {{{second {inner}}}} C"
        prepared = self.assert_opaque_and_exact(source)
        self.assertEqual(len(prepared.placeholders), 2)
        self.assertEqual(restore_whole_sentence(prepared.masked_text, prepared), source)

    def test_nested_placeholder_restores_when_translation_moves_it(self):
        source = "Before {{fansub note}} after"
        prepared = self.assert_opaque_and_exact(source)
        result = restore_whole_sentence("Çeviri ⟪NX_0001⟫ tamam", prepared)
        self.assertEqual(result, "Çeviri {{fansub note}} tamam")

    def test_raw_nested_braces_in_translation_do_not_leak(self):
        prepared = prepare_whole_sentence("{{original comment}} visible")
        result = restore_whole_sentence("Çeviri {{AI raw braces}}", prepared)
        self.assertNotIn("{AI raw braces}", result)
        self.assertIn("{{original comment}}", result)
        self.assertNotIn("{", result.replace("{{original comment}}", ""))
        self.assertNotIn("}", result.replace("{{original comment}}", ""))

    def test_strict_restore_rejects_raw_nested_braces(self):
        prepared = prepare_whole_sentence("{{original comment}} visible")
        with self.assertRaises(ValueError):
            restore_whole_sentence("translated {{untrusted}}", prepared, strict=True)

    def test_unmatched_raw_braces_from_ai_are_removed(self):
        prepared = prepare_whole_sentence("plain text")
        result = restore_whole_sentence("translated } with { stray", prepared)
        self.assertNotIn("{", result)
        self.assertNotIn("}", result)

    def test_repeated_double_braces_use_separate_tokens(self):
        source = "{{one}} then {{two}}"
        prepared = self.assert_opaque_and_exact(source)
        self.assertEqual(len(prepared.placeholders), 2)
        self.assertEqual(prepared.masked_text, "⟪NX_0001⟫ then ⟪NX_0002⟫")

    def test_only_closing_braces_are_individual_placeholders(self):
        source = "word }}} tail"
        prepared = self.assert_opaque_and_exact(source)
        self.assertEqual([tag for _placeholder, tag in prepared.placeholders], ["}", "}", "}"])

    def test_single_brace_unknown_comment_is_still_exact(self):
        self.assert_opaque_and_exact("{sign: Main Dining Hall {\\fnNyala}-{\\fn} Front}")

    def test_report_mismatch_alpha_example_keeps_braces_and_tags(self):
        source = r"{Okay! {\\alpha&HFF}Upsy daisy!}"
        self.assert_opaque_and_exact(source)


if __name__ == "__main__":
    unittest.main()
