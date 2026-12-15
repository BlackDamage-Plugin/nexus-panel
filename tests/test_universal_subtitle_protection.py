"""Standard-library tests for the isolated protection/restore API."""
from __future__ import annotations

import json
from pathlib import Path
import unittest

from universal_subtitle_protection import (
    ENGINE,
    SubtitleContainerDetected,
    SubtitleFormatMismatch,
    SubtitleProtectionError,
)


# Exact examples from the 502K report; kept here so CI needs no external report.
AUDIT_502K_INVENTORY = {
    '.vtt': (
        '{\\an8}',
        '{\\pos(86,243)}',
        '{\\a3}',
        '{\\a1}',
        '{\\an5}',
        '{\\an7}',
        '{\\an4}',
        '{\\an1}',
        '{\\an6}',
        '{\\a10}',
        '{\\a6}',
        '{\\a4}',
        '{\\i1}',
        '{\\i0}',
        '{\\a9}',
        '{\\a8}',
        '<We ΑΙΙ FaΙΙ Dοwn.>',
        '<She Wants tο Μονe.>',
        '{\\an9}',
        '{\\an2}',
        '{\\an3}',
        '{\\a11}',
    ),
    '.xml': (
        '{\\cHFFFFFF}',
        '{\\fn}',
        '{\\cH00ffff}',
        '{\\pos()}',
        '{\\fnMicrosoft Sans Serif}',
        '{\\fnCronos Pro Subhead\\fs18\\i1}',
        '{\\fnSimHei\\fs16\\bord1\\shad1\\pos(200,288)}',
        '{\\fnCandara\\fs60\\b1\\4cH000000\\4aH80\\i1}',
        '{\\fntahoma\\fs13\\1cHE5E5E5}',
        '{\\fnSTZhongsong\\fs19\\bord3\\2aHB4\\3aHB4\\3cH005BB7\\be1}',
        '{\\fnTimes New Roman\\b1\\fs60}',
        '{\\fs12\\pos(190,220)}',
        '{\\fs35\\bord0\\shad0\\pos(195,108)\\1cH0000F7}',
        '{\\fnComic Sans MS\\fs30}',
        '{\\fs14\\cH26F4FF}',
        '{\\fnSegoe Print\\fs14\\1cH00FF00}',
        '{\\fs21\\cH00FFFF}',
        '{\\fnZhunYuan\\fs23\\bord2\\shad3\\1cH0080FF\\3cHFFFFFF}',
        '{\\fnBrowalliaUPC\\fs78\\fe222\\b1\\cHFFFFFF}',
        '{\\fnArial Narrow\\b0\\fs40}',
        '{\\cH8000ff}',
        '{\\cH24EFFF}',
        '{\\a2\\cHFFFFFF\\fnTahoma\\b1\\i0\\fs52}',
        '{\\fs13\\fsp1\\4aH00\\1cH00FFFF\\i1\\be1}',
        '{\\blur5\\3cH0607DA\\4cH0607DA}',
        '{\\fs18\\t(\\fs20)}',
        '{\\cHFFFF00}',
        '{\\bord0\\blur0.4}',
        '{\\cH00FFFFFF\\K30}',
        '{\\cH5bffff}',
        '{\\fnKaiTi\\an8\\1cH00FFFF}',
        '{\\fnYouYuan\\fs14\\bord1\\3aH82}',
        '{\\r}',
        '{\\cH00FF00}',
        '{\\fad()}',
        '{\\alphaH9F\\cH000000}',
        '{\\b0\\cH164681\\fs36}',
        '{\\fnConsolas\\fs12\\1cH00FFFF}',
        '{\\fnSTXihei\\1cHC0C0C0}',
        '{\\fnCalibri\\fs24\\b1\\cHD1D1D9}',
        '{\\an8\\3cH0000d2}',
        '{\\fnTrebuchet MS\\cHE2A489}',
        '{\\fnNyala\\fs35\\shad0\\cHFFFFFF\\b0}',
        '{\\fsp}',
        '{\\i1\\cH00C33A}',
        '{\\cH4040FF}',
        '{\\cHBFFFFF\\i1}',
        '{\\fs16\\bord0\\1cH0000A0}',
        '{\\cHFF409B}',
        '{\\cHFF00FF}',
        '{\\cHFAEBB8}',
        '{\\fs48\\cHFFFFFF\\3cH000000}',
        '{\\t()}',
        '{\\cH00C1E5EC}',
        '{\\cH0000ff}',
        '{\\blur1.5}',
        '<conversion>',
        '{\\b1\\i1\\u1\\fnComic Sans MS\\fs48}',
        '{\\cH34faf9}',
        '{\\cH8C82CD}',
        '{\\cHADD25F}',
        '<subtitle>',
        '{\\alphaHFF}',
        '{\\fs49.5}',
        '{\\cHE4FEE3}',
        '{\\cH50ADF2}',
        '{\\c5FFB03}',
        '<source>',
        '{\\cHbfdfff}',
        '{\\fade()}',
        '{\\an4\\3cHf00000}',
        '{\\cHC48A94}',
        '{\\cHowllye}',
        '{\\fs42\\fnWingdings 2\\fe1\\fscy100}',
        '{\\cHFFA34C}',
        '{\\an6\\3cHf00000}',
        '{\\fnDroid Sans Fallback}',
        '{\\cHF4BA8A}',
        '{\\cHFFAE1A}',
        '{\\fnMS Mincho}',
        '{\\cH000000}',
        '{\\fs120\\b0\\cH1E1E1D}',
        '{\\cH33fa33}',
        '{\\cH0080ff\\i1}',
        '{\\cH85E48C}',
        '{\\cH0DDFEC}',
        '{\\cH004797A7}',
        '{\\move()}',
        '{\\cHbbbb12}',
        '{\\fnLucida Calligraphy\\fs42}',
        '{\\cH5AA74E}',
        '{\\cHbfbfbf}',
        '{\\cHC9B48F}',
        '{\\cH20A5DA}',
        '{\\an9\\cH008000}',
        '{\\fnSTKaiti\\fs12\\1cH0051F9}',
        '{\\an7\\cH408080}',
        '{\\bord4\\shad0\\fn方正细倩_GBK\\cH75E2E9\\b1\\3cH010BBC}',
        '{\\cHFFDFBF\\i1}',
        '{\\be3\\1aH30}',
        '{\\fnSimSun\\fs16\\an5\\1cH000000\\3cHFFFFFF\\b1}',
        '{\\cHECBE8F\\u1}',
        '{\\be1\\blur3\\3cH755541}',
        '{\\c⟪NX_0476⟫HFF⟪NX_0477⟫}',
        '{\\cH8CA74E}',
        '{\\cH87FC88}',
        '{\\alphaH0}',
        '{\\cH6038EF}',
        '{\\cHF4B561}',
        '{\\cH66F0F9}',
        '{\\cH7EFF80}',
        '{\\cH607BF4}',
        '{\\cHF3B964}',
        '{\\cH48C10F}',
        '{\\fscx160\\fscy160\\cH3A4739\\b1\\be1}',
        '{\\cH66ffff}',
        '{\\cH989DA2}',
        '{\\cHA3ABB3}',
        '{\\cHA3ADB5}',
        '{\\cHF4F4F4}',
        '{\\cHA2EBCA}',
        '{\\cH3F00B5}',
        '{\\cHEDE275}',
        '{\\cH7A4FF5}',
        '{\\cHff8000}',
        '{\\fs20\\cHHE73C01\\3cHFFFFFF}',
        '{\\cH26F4FF}',
        '{\\fs54\\3cHFFFFFF\\cH000000\\an9}',
        '{\\cH8080FF}',
        '{\\fs46.667}',
        '{\\fs52\\frz180\\pos(948,512)}',
        '{\\alphaFFF}',
        '{\\fs17\\fn方正仿宋繁体\\cHEBAE00}',
        '{\\fs24\\t(\\fs30)}',
        '{\\cH78E0DF}',
        '{\\cHDBD694}',
        '{\\cH7D60E0}',
        '{\\cHFCFCFA\\3cH080806\\fs160\\xshad10\\yshad20}',
        '{\\cH808000}',
        '{\\cHFF0000\\4cH0000FF\\i1}',
        '{\\cH0000ee\\i1}',
        '{\\cHB9F3FA}',
        '{\\fs47\\fnDS Goose\\fe204\\fscy120}',
        '{\\cHC2E0EC}',
        '{\\blur3\\fn华文楷体\\fs20\\1cHE0E0E0}',
        '{\\k}',
    ),
    '.smi': (
        '{\\an8}',
        '{\\i1}',
        '{\\i}',
        '<f>',
        '{\\an5}',
        '{\\bord5}',
        '{\\b1}',
        '{\\pos(223.2,82.133)\\fscx70\\fscy70}',
        '{\\an3}',
        '{\\fs15}',
        '{\\be50}',
        '{\\an2}',
        '<bp>',
        '<orange>',
        '{\\t(1450,1700,\\alpha&HFF)}',
        '{\\b0}',
        '<closei>',
        '{\\an4\\pos(25.2,196.267)\\fad(500,1250)}',
    ),
    '.sub': (
        '{\\fsp0}',
        '{\\i1}',
        '{\\i0}',
        '<KinoMania SubGroup>',
    ),
    '.srt': (
        '<MUSIC>',
        '<nutka>',
        '<big band jazz>',
        '<small font>',
        '<eu>',
        '<Charizma>',
        '<ik>',
        '<e de repente a situação>',
        '<Ghost Fire>',
        '<je>',
    ),
}


class UniversalSubtitleProtectionTests(unittest.TestCase):
    def test_magic_bytes_reject_mks_and_zip_even_under_subtitle_extensions(self):
        payloads = (
            (b"\x1a\x45\xdf\xa3" + b"matroska", "episode.ass"),
            (b"PK\x03\x04" + b"zip", "renamed.srt"),
            (b"PK\x01\x02" + b"zip", "renamed.vtt"),
            (b"PK\x05\x06" + b"zip", "renamed.xml"),
            (b"PK\x07\x08" + b"zip", "renamed.sub"),
            (b"PK\x06\x06" + b"zip", "renamed.smi"),
        )
        for raw, name in payloads:
            with self.subTest(name=name, prefix=raw[:4]):
                with self.assertRaises(SubtitleContainerDetected):
                    ENGINE.inspect_bytes(raw, name)

    def test_ebu_stl_fixed_block_signature_is_rejected_from_text_route(self):
        raw = b"850STL25.01" + b" " * (1024 - len(b"850STL25.01"))
        with self.assertRaises(SubtitleContainerDetected):
            ENGINE.inspect_bytes(raw, "legacy.stl")

    def test_binary_nul_and_control_density_is_rejected_before_text_decode(self):
        for raw in (b"\x00" * 128, b"\x01\x02\x03\x04" * 40):
            with self.subTest(prefix=raw[:4]):
                with self.assertRaises(SubtitleContainerDetected):
                    ENGINE.inspect_bytes(raw, "fake.srt")

    def test_utf16_bom_and_unicode_bidi_are_valid_text_not_binary(self):
        text = "WEBVTT\n\n00:01.000 --> 00:02.000\nHello\u200fthere"
        raw = b"\xff\xfe" + text.encode("utf-16-le")
        result = ENGINE.inspect_bytes(raw, "valid.vtt")
        self.assertEqual(result.encoding_hint, "utf-16-le")
        self.assertEqual(result.extension, ".vtt")

    def test_strong_wrong_format_signatures_fail_closed(self):
        cases = (
            (b"WEBVTT\n", "misnamed.srt"),
            (b"<tt xmlns=\"http://www.w3.org/ns/ttml\">", "misnamed.srt"),
            (b"[Script Info]\n", "misnamed.srt"),
            (b"Scenarist_SCC V1.0\n", "misnamed.srt"),
            (b"WEBVTT\n", "misnamed.ass"),
        )
        for raw, name in cases:
            with self.subTest(name=name):
                with self.assertRaises(SubtitleFormatMismatch):
                    ENGINE.inspect_bytes(raw, name)

    def test_spaced_html_close_is_repaired_and_round_trips(self):
        source = "<i>Hello</ i>"
        masked, token_map = ENGINE.protect(source, ".srt")
        self.assertEqual(token_map.repairs[0].rule, "spaced-html-close")
        self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), token_map),
                         "<i>Merhaba</i>")

    def test_webvtt_classed_tags_are_protected_without_masking_cue_text(self):
        samples = (
            ("Musique douce---<i.blue>Some italic and normal</i>",
             ("<i.blue>", "</i>"), ("Some italic and normal",)),
            ("<i.first.loud>That's awesome!</i>",
             ("<i.first.loud>", "</i>"), ("That's awesome!",)),
            ("<b.first.loud>That's awesome!</b>",
             ("<b.first.loud>", "</b>"), ("That's awesome!",)),
            ("<u.first.loud>That's awesome!</u>",
             ("<u.first.loud>", "</u>"), ("That's awesome!",)),
            ("<ruby.first>That's <rt.first>awesome</rt></ruby>",
             ("<ruby.first>", "<rt.first>", "</rt>", "</ruby>"), ("That's", "awesome")),
        )
        for cue, tags, dialogue in samples:
            source = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n" + cue
            with self.subTest(cue=cue):
                masked, token_map = ENGINE.protect(source, ".vtt")
                for tag in tags:
                    self.assertNotIn(tag, masked)
                for dialogue_fragment in dialogue:
                    self.assertIn(dialogue_fragment, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_v4_srt_and_ttml_markup_families_round_trip_without_hiding_caption_words(self):
        samples = (
            ("1\n00:00:01,000 --> 00:00:02,000\n<color=#55BADA>Spell</color> the word <rt>音</rt>", ".srt",
             ("<color=#55BADA>", "</color>", "<rt>", "</rt>"), ("Spell", "word", "音")),
            ('<tt xmlns="http://www.w3.org/ns/ttml"><head><styling><style xml:id="s1" tts:color="white"/></styling></head><body><div><p begin="0s" end="2s">Timed words</p></div></body></tt>', ".ttml",
             ("<tt ", "<style ", "<p ", "</p>"), ("Timed words",)),
            ('<tt><head><metadata><cn:customMetadata>opaque</cn:customMetadata></metadata></head><body><p>Visible dialogue</p></body></tt>', ".xml",
             ("<cn:customMetadata>", "</cn:customMetadata>"), ("Visible dialogue",)),
        )
        for source, extension, syntax, dialogue in samples:
            with self.subTest(extension=extension):
                masked, token_map = ENGINE.protect(source, extension)
                for fragment in syntax:
                    self.assertNotIn(fragment, masked)
                for fragment in dialogue:
                    self.assertIn(fragment, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_v4_srt_sdh_tags_are_narrow_and_leave_non_cue_angle_text_translatable(self):
        source = "<gasp> <evil laugh> <happy birthday> <Alette>"
        masked, token_map = ENGINE.protect(source, ".srt")
        self.assertNotIn("<gasp>", masked)
        self.assertNotIn("<evil laugh>", masked)
        self.assertIn("happy birthday", masked)
        self.assertIn("Alette", masked)
        self.assertEqual(list(token_map.mechanics.values()).count("srt-sdh-editorial-cue-tag"), 2)
        self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_legacy_sami_escaped_bytes_and_vtt_backslash_quotes_are_family_scoped(self):
        sami = r"<SYNC Start=21790><P Class=KRCC>\f1 \'b0\'f8\'c6 readable words"
        masked_sami, sami_map = ENGINE.protect(sami, ".smi")
        for fragment in (r"\f1", r"\'b0", r"\'f8", r"\'c6"):
            self.assertNotIn(fragment, masked_sami)
        self.assertIn("readable words", masked_sami)
        self.assertIn("sami-legacy-escaped-byte", sami_map.mechanics.values())
        self.assertEqual(ENGINE.restore(masked_sami, sami_map), sami)

        vtt = 'WEBVTT\n\n00:00.000 --> 00:01.000\nCheck \\\"Get Psyched!\\\" now.'
        masked_vtt, vtt_map = ENGINE.protect(vtt, ".vtt")
        self.assertNotIn(r'\"', masked_vtt)
        self.assertIn("Get Psyched!", masked_vtt)
        self.assertIn("webvtt-literal-backslash-quote", vtt_map.mechanics.values())
        self.assertEqual(ENGINE.restore(masked_vtt, vtt_map), vtt_map.normalized_source)

    def test_v4_entity_ass_override_vtt_setting_and_microdvd_examples(self):
        srt = r"{\fs20\c&HHE73C01}Keep &rf; &Sif; and text"
        masked, token_map = ENGINE.protect(srt, ".srt")
        self.assertNotIn(r"{\fs20\c&HHE73C01}", masked)
        self.assertNotIn("&rf;", masked)
        self.assertNotIn("&Sif;", masked)
        self.assertIn("Keep", masked)
        self.assertIn("text", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), srt)

        vtt = "WEBVTT\n\n00:00.000 --> 00:01.000 line:% position:bogus% vertical:bogus\nCaption"
        masked, token_map = ENGINE.protect(vtt, ".vtt")
        self.assertNotIn("line:%", masked)
        self.assertNotIn("position:bogus%", masked)
        self.assertNotIn("vertical:bogus", masked)
        self.assertIn("Caption", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

        microdvd = "{25}{50}{Y:i}Caption|continues"
        masked, token_map = ENGINE.protect(microdvd, ".sub")
        for fragment in ("{25}{50}", "{Y:i}", "|"):
            self.assertNotIn(fragment, masked)
        self.assertIn("Caption", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), microdvd)

    def test_reported_sami_html_and_ruby_leaks_are_isolated_by_tag_family(self):
        cases = (
            ("<SYNC Start=830><P Class=KRCC><font color = 969696>(; broken text",
             ("<SYNC Start=830>", "<P Class=KRCC>", "<font color = 969696>"),
             "(; broken text", "sami-inline-font-presentation"),
            ("<SYNC Start=738><P Class=KRCC><i>spoken text</i>",
             ("<SYNC Start=738>", "<P Class=KRCC>", "<i>", "</i>"),
             "spoken text", "sami-inline-emphasis-span"),
            ("<P Class=KRCC><ruby>base<rt>(reading)</rt></ruby>",
             ("<P Class=KRCC>", "<ruby>", "<rt>", "</rt>", "</ruby>"),
             "base", "sami-ruby-reading-annotation"),
            ("<P Class=KRCC><Font Color=DEEPSKYBLUE>OP : CHA-",
             ("<P Class=KRCC>", "<Font Color=DEEPSKYBLUE>"),
             "OP : CHA-", "sami-inline-font-presentation"),
        )
        for source, syntax, dialogue, mechanic in cases:
            with self.subTest(mechanic=mechanic, source=source):
                masked, token_map = ENGINE.protect(source, ".smi")
                for fragment in syntax:
                    self.assertNotIn(fragment, masked)
                self.assertIn(dialogue, masked)
                self.assertIn(mechanic, token_map.mechanics.values())
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_reported_srt_html_ass_and_malformed_tag_leaks_are_protected(self):
        cases = (
            ("0 --> 00:10:29,050<i>Xin chao. </ i></i>8000:1",
             ("<i>", "</i>"), "Xin chao."),
            ("o tengo la culpita<i>00:41:00,458 --> 00:41:02,700",
             ("<i>",), "o tengo la culpita"),
            ('damaged <font color=\"#ff0000\">colored title',
             ('<font color=\"#ff0000\">',), "colored title"),
            ("cue <font color=#ffff00>yellow title", ("<font color=#ffff00>",), "yellow title"),
            ("\t <b><font color=\"#67ffe6\">text", ("<b>", '<font color=\"#67ffe6\">'), "text"),
            ("left <  b text right", ("<  b",), "text right"),
            ("left < b text right", ("< b",), "text right"),
            (r"0 --> 00:05:18,910{\an8}Caption", (r"{\an8}",), "Caption"),
            (r"0 --> 00:00:05,000{\pos(99,242)}Caption", (r"{\pos(99,242)}",), "Caption"),
        )
        for source, syntax, dialogue in cases:
            with self.subTest(source=source):
                masked, token_map = ENGINE.protect(source, ".srt")
                for fragment in syntax:
                    self.assertNotIn(fragment, masked)
                self.assertIn(dialogue, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_reported_spaced_span_closers_and_sami_font_size_directive(self):
        srt = "с именем Abdullah </ span> написано на нем </ span>00"
        masked, token_map = ENGINE.protect(srt, ".srt")
        self.assertNotIn("</ span>", masked)
        self.assertIn("Abdullah", masked)
        self.assertIn("написано на нем", masked)
        self.assertEqual([repair.rule for repair in token_map.repairs],
                         ["spaced-html-close", "spaced-html-close"])
        self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

        sami = "그가 도착하기 전에여기 갖다두라구<font-size:22pt;>- 플레이어 -"
        masked, token_map = ENGINE.protect(sami, ".smi")
        self.assertNotIn("<font-size:22pt;>", masked)
        self.assertIn("전에여기 갖다두라구", masked)
        self.assertIn("플레이어", masked)
        self.assertIn("sami-font-size-renderer-directive", token_map.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, token_map), sami)

        # The pseudo-tag rule belongs to SAMI, not generic SRT-like prose.
        prose = "Use <font-size:22pt> as an example string"
        masked, token_map = ENGINE.protect(prose, ".srt")
        self.assertIn("<font-size:22pt>", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), prose)

    def test_v5_placeholders_and_format_scoped_microdvd_controls(self):
        cases = (
            ("%10u %-i remain literal 50%", ".srt", ("%10u", "%-i")),
            ("frame %10u and %i", ".sub", ("%10u", "%i")),
            (r"caption %f %i and {\1} {\N}", ".smi", ("%f", "%i")),
        )
        for source, extension, controls in cases:
            with self.subTest(extension=extension, source=source):
                masked, token_map = ENGINE.protect(source, extension)
                for control in controls:
                    self.assertNotIn(control, masked)
                if extension == ".smi":
                    # SAMI has its own markup grammar: unknown ASS-looking
                    # atoms stay text, while the explicit line-break escape
                    # remains protected by the shared escape rule.
                    self.assertIn(r"{\1}", masked)
                    self.assertIn("{", masked)
                    self.assertIn("}", masked)
                    self.assertNotIn(r"\N", masked)
                if "50%" in source:
                    self.assertIn("50%", masked)
                self.assertEqual(ENGINE.restore(masked, token_map), source)

        sami = "{y:i}italic <i>spoken words</i>"
        masked, token_map = ENGINE.protect(sami, ".smi")
        self.assertNotIn("{y:i}", masked)
        self.assertIn("italic", masked)
        self.assertIn("spoken words", masked)
        self.assertIn("microdvd-font-color-or-line-style", token_map.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, token_map), sami)

        microdvd = "{Y:biRUHE!} remains readable; {c:$994680} color"
        masked, token_map = ENGINE.protect(microdvd, ".sub")
        self.assertIn("{Y:biRUHE!}", masked)
        self.assertNotIn("{c:$994680}", masked)
        self.assertIn("remains readable", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), microdvd)

    def test_ass_banner_scroll_effect_cells_follow_declared_event_format(self):
        source = (
            "[Events]\n"
            "Format: Layer, Start, End, Effect, Style, Name, MarginL, MarginR, MarginV, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Banner;15;0;40,Default,,0,0,0,Scrolling title\n"
            "Dialogue: 0,0:00:02.00,0:00:04.00,Scroll up;0;50;70;20,Default,,0,0,0,Rolling credits\n"
        )
        masked, token_map = ENGINE.protect(source, ".ass")
        self.assertIn("Scrolling title", masked)
        self.assertIn("Rolling credits", masked)
        self.assertNotIn("Banner;15;0;40", masked)
        self.assertNotIn("Scroll up;0;50;70;20", masked)
        self.assertIn("ass-banner-scroll-effect", token_map.mechanics.values())
        self.assertIn("banner-or-scroll-geometry-and-speed",
                      {detail for values in token_map.mechanic_details.values() for detail in values})
        self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_spaced_open_and_close_html_fragments_are_protected_in_text_formats(self):
        cases = (
            ("ou run me through?< i>Where are you on Keen?this ", ".srt", "< i>", "Where are you"),
            ("illion miles away </ I ->I just met.in some ideas", ".srt", "</ I ->", "I just met"),
            ("0 --> 00:46:31,394< I understandthis has come as", ".sub", "< I", "understandthis has come"),
            ('తెలుసా.< font size="10" >తెలియజేస్తుంది', ".srt", '< font size="10" >', "తెలియజేస్తుంది"),
        )
        for source, extension, tag, dialogue in cases:
            with self.subTest(extension=extension, source=source):
                masked, token_map = ENGINE.protect(source, extension)
                self.assertNotIn(tag, masked)
                self.assertIn(dialogue, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_empty_font_and_backslash_fansub_comments_are_opaque(self):
        cases = (
            (r"left {\fn} right", (r"{\fn}",)),
            (r"left {\Yes?} right", (r"{\Yes?}",)),
            (r"left {\For this one...} right", (r"{\For this one...}",)),
        )
        for source, syntax_fragments in cases:
            with self.subTest(source=source):
                masked, token_map = ENGINE.protect(source, ".srt")
                for fragment in syntax_fragments:
                    self.assertNotIn(fragment, masked)
                self.assertIn("left", masked)
                self.assertIn("right", masked)
                self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

        spaced_close = "left </ i> right"
        masked, token_map = ENGINE.protect(spaced_close, ".srt")
        self.assertNotIn("</ i>", masked)
        self.assertIn("left", masked)
        self.assertIn("right", masked)
        self.assertEqual(ENGINE.restore(masked, token_map), token_map.normalized_source)

    def test_orphan_and_truncated_html_markup_is_masked_without_hiding_dialogue(self):
        cases = (
            ("sending droids.</i>", ("</i>",), "sending droids."),
            ("dne <fexorcisme</i>", ("<fexorcisme", "</i>"), "dne "),
            ('before <font color="red', ('<font color="red',), "before "),
            ("<b><i>crossed tags</b></i>", ("<b>", "<i>", "</b>", "</i>"),
             "crossed tags"),
        )
        for source, markup, dialogue in cases:
            with self.subTest(source=source):
                masked, token_map = ENGINE.protect(source, ".srt")
                for fragment in markup:
                    self.assertNotIn(fragment, masked)
                self.assertIn(dialogue, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_missing_ass_alignment_slash_is_repaired_and_round_trips(self):
        masked, token_map = ENGINE.protect("{an8}Hello", "srt")
        self.assertEqual(token_map.repairs[0].rule, "missing-ass-alignment-slash")
        self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), token_map),
                         r"{\an8}Merhaba")

    def test_unclosed_ass_alignment_before_html_is_repaired(self):
        source = r"{\an8<i>Hello</i>"
        masked, token_map = ENGINE.protect(source, ".srt")
        self.assertEqual(token_map.repairs[0].rule, "close-ass-before-inline-tag")
        self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), token_map),
                         r"{\an8}<i>Merhaba</i>")

    def test_ass_extradata_id_and_alignment_are_masked_and_restored(self):
        source = r"{=ID}{\an5}<i>Visible phrase</i>"
        masked, token_map = ENGINE.protect(source, ".srt")
        self.assertNotIn("{=ID}", masked)
        self.assertNotIn(r"{\an5}", masked)
        self.assertIn("Visible phrase", masked)
        self.assertEqual(ENGINE.restore(masked.replace("Visible phrase", "Çevrilmiş ifade"),
                                        token_map),
                         r"{=ID}{\an5}<i>Çevrilmiş ifade</i>")
        self.assertEqual(list(token_map), [f"⟪NX_{i:04d}⟫" for i in range(1, 5)])

    def test_damaged_ass_override_quarantines_controls_but_preserves_caption_prose(self):
        source = (
            "[Script Info]\nScriptType: v4.00+ \n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,"
            r"{\q2 Keep this caption readable\Nand this too" + "\n"
        )
        masked, tokens = ENGINE.protect(source, ".ass")
        self.assertIn("Keep this caption readable", masked)
        self.assertIn("and this too", masked)
        self.assertIn("ass-wrap-mode-and-line-breaking", tokens.mechanics.values())
        self.assertIn("ass-forced-line-break", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), tokens.normalized_source)

    def test_ass_line_break_followed_by_parenthetical_prose_is_not_an_unknown_function(self):
        source = r"{\N('It's just dialogue, not an override function)}"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertIn("It's just dialogue, not an override function", masked)
        self.assertIn("ass-forced-line-break", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_srt_timing_coordinates_and_html_entities_are_opaque(self):
        source = ("1\n00:00:01,000 --> 00:00:02,000 X1:10 X2:20 Y1:30 Y2:40\n"
                  "<font color=\"red\">Fish &amp; chips</font>\n")
        masked, tokens = ENGINE.protect(source, "srt")
        for opaque in ("00:00:01,000", "X1:10", "&amp;", '<font color="red">'):
            self.assertNotIn(opaque, masked)
        self.assertIn("Fish ", masked)
        output = ENGINE.restore(masked.replace("Fish ", "Balık "), tokens)
        self.assertIn("00:00:01,000 --> 00:00:02,000 X1:10 X2:20 Y1:30 Y2:40", output)
        self.assertIn("Balık &amp; chips", output)
        self.assertIn('</font>', output)

    def test_webvtt_header_note_style_region_settings_and_voice_tags_are_preserved(self):
        source = (
            "WEBVTT\nLanguage: en\n\n"
            "NOTE translator metadata\nDo not translate this note\n\n"
            "STYLE\n::cue(.red) { color: red; }\n\n"
            "REGION\nid: bottom\nwidth: 80%\n\n"
            "cue-1\n00:01.000 --> 00:03.000 line:90% position:20% align:start\n"
            "<v Ada><c.red>Hello</c></v>\n"
        )
        masked, tokens = ENGINE.protect(source, "vtt")
        for opaque in ("WEBVTT", "NOTE translator metadata", "::cue(.red)",
                       "id: bottom", "00:01.000", "line:90%", "<v Ada>", "<c.red>"):
            self.assertNotIn(opaque, masked)
        self.assertIn("Hello", masked)
        output = ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens)
        self.assertIn("NOTE translator metadata\nDo not translate this note", output)
        self.assertIn("00:01.000 --> 00:03.000 line:90% position:20% align:start", output)
        self.assertIn("<v Ada><c.red>Merhaba</c></v>", output)

    def test_multiline_ttml_tags_attributes_comments_and_entities_are_opaque(self):
        source = (
            '<?xml version="1.0"?>\n'
            '<tt xmlns="http://www.w3.org/ns/ttml">\n'
            '  <!-- header comment -->\n'
            '  <body><div><p\n'
            '    begin="00:00:01.000"\n'
            '    end="00:00:02.000">Hello &amp; world</p></div></body>\n'
            '</tt>'
        )
        masked, tokens = ENGINE.protect(source, ".ttml")
        self.assertNotIn("<?xml", masked)
        self.assertNotIn("begin=", masked)
        self.assertNotIn("end=", masked)
        self.assertNotIn("<!--", masked)
        self.assertNotIn("&amp;", masked)
        self.assertIn("Hello ", masked)
        output = ENGINE.restore(masked.replace("Hello ", "Merhaba "), tokens)
        self.assertIn('    begin="00:00:01.000"\n    end="00:00:02.000">', output)
        self.assertIn("Merhaba &amp; world", output)

    def test_bidi_zero_width_soft_hyphen_and_line_breaks_are_restored(self):
        source = "Hello\u200f world\u202a!\u2069\u200b\u00ad\nnext"
        masked, tokens = ENGINE.protect(source, ".srt")
        for ch in ("\u200f", "\u202a", "\u2069", "\u200b", "\u00ad", "\n"):
            self.assertNotIn(ch, masked)
        output = ENGINE.restore(masked.replace("Hello", "Merhaba").replace("world", "dünya")
                               .replace("next", "son"), tokens)
        self.assertEqual(output, "Merhaba\u200f dünya\u202a!\u2069\u200b\u00ad\nson")

    def test_ass_document_leaves_only_dialogue_text_unmasked(self):
        source = (
            "[Script Info]\nTitle: sample\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\an8}<i>Hello</i>"
            "\n"
        )
        masked, tokens = ENGINE.protect(source, ".ass")
        self.assertNotIn("[Script Info]", masked)
        self.assertNotIn("Dialogue:", masked)
        self.assertNotIn(r"{\an8}", masked)
        self.assertIn("Hello", masked)
        output = ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens)
        self.assertIn(r"{\an8}<i>Merhaba</i>", output)
        self.assertIn("Title: sample", output)

    def test_microdvd_subviewer_lrc_and_sbv_controls_are_protected(self):
        samples = (
            ("{12}{24}{y:i}Hello|world", ".sub", ("{12}{24}", "{y:i}", "|"),
             ("Hello", "world")),
            ("[00:01:23.45][00:02:00.00]Hello", ".lrc",
             ("[00:01:23.45]", "[00:02:00.00]"), ("Hello",)),
            ("0:00:01.000,0:00:02.000\nHello", ".sbv",
             ("0:00:01.000,0:00:02.000",), ("Hello",)),
        )
        for source, ext, opaque, dialogue in samples:
            with self.subTest(ext=ext):
                masked, token_map = ENGINE.protect(source, ext)
                for syntax in opaque:
                    self.assertNotIn(syntax, masked)
                for speech in dialogue:
                    self.assertIn(speech, masked)
                self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_code_families_use_distinct_mechanics_not_one_masking_policy(self):
        emphasis = r"{\i1}Emphasized{\i0} plain"
        masked, tokens = ENGINE.protect(emphasis, ".srt")
        self.assertIn("Emphasized", masked)
        self.assertIn("plain", masked)
        self.assertEqual(set(tokens.mechanics.values()), {"ass-inline-semantic-emphasis"})
        self.assertEqual(ENGINE.restore(masked.replace("Emphasized", "Vurgulu"), tokens),
                         r"{\i1}Vurgulu{\i0} plain")

        karaoke = r"{\k20}Sing {\kf40}along"
        masked, tokens = ENGINE.protect(karaoke, ".srt")
        self.assertIn("Sing", masked)
        self.assertIn("along", masked)
        self.assertEqual(set(tokens.mechanics.values()), {"ass-karaoke-syllable-timing"})
        drawing = r"{\p1}m 0 0 l 200 0 200 60 0 60{\p0}Visible"
        masked, tokens = ENGINE.protect(drawing, ".srt")
        self.assertNotIn("m 0 0", masked)
        self.assertIn("Visible", masked)
        self.assertIn("ass-vector-drawing-payload", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), drawing)

        geometry = r"{\pos(640,360)}{\clip(0,0,1280,720)}Hello"
        masked, tokens = ENGINE.protect(geometry, ".srt")
        self.assertIn("Hello", masked)
        self.assertTrue(all("ass-position-or-clip-geometry" == value
                            for value in tokens.mechanics.values()))

        breaks = r"\None\htwo\nthree"
        masked, tokens = ENGINE.protect(breaks, ".srt")
        self.assertEqual(set(tokens.mechanics.values()), {
            "ass-forced-line-break", "ass-nonbreaking-space", "ass-wrap-dependent-line-break"})
        self.assertIn("one", masked)
        self.assertIn("two", masked)
        self.assertIn("three", masked)

        repeated = r"{\blur1}" * 1000 + "Visible"
        masked, tokens = ENGINE.protect(repeated, ".srt")
        self.assertEqual(masked, "⟪NX_0001⟫Visible")
        self.assertEqual(tokens.effect_groups[0]["occurrences"], 1000)
        self.assertEqual(tokens.mechanics["⟪NX_0001⟫"],
                         "ass-static-effect-deduplicate-and-fanout")
        self.assertEqual(ENGINE.restore(masked, tokens), repeated)

        vtt = "00:30.500 --> 00:32.500 align:start size:50%"
        masked, tokens = ENGINE.protect(vtt, ".vtt")
        self.assertNotIn("align:start", masked)
        self.assertIn("cue-layout-alignment-or-writing-direction",
                      {detail for values in tokens.mechanic_details.values() for detail in values})

        ttml = '<p begin="00:00:01.000" end="00:00:02.000" tts:writingMode="rl-tb">Hi'
        masked, tokens = ENGINE.protect(ttml, ".ttml")
        details = {detail for values in tokens.mechanic_details.values() for detail in values}
        self.assertIn("clock-or-relative-time-attribute", details)
        self.assertIn("region-position-alignment-or-direction", details)
        self.assertIn("Hi", masked)

        ytt = '<p t="1000" d="2000" wp="1"><s t="300">word</s></p>'
        masked, tokens = ENGINE.protect(ytt, ".ytt")
        self.assertIn("word", masked)
        self.assertIn("ytt-word-or-cue-timing", tokens.mechanics.values())

        sami = "<SYNC Start=1000><P Class=ENCC>Text</P></SYNC>"
        masked, tokens = ENGINE.protect(sami, ".sami")
        self.assertIn("Text", masked)
        self.assertIn("sami-sync-clock-and-clear-block", tokens.mechanics.values())

        # Bidi and zero-width controls are tracked separately from markup/style.
        bidi, tokens = ENGINE.protect("A\u202eB\u2069C\u200bD", ".srt")
        self.assertNotIn("\u202e", bidi)
        self.assertIn("unicode-bidi-or-layout-control", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(bidi, tokens), "A\u202eB\u2069C\u200bD")

        # These look suspicious in a code inventory but are semantic prose.
        for prose in ("{the end}", "{gasps}", "<cómo me fui tan rápido.>",
                      r"\podejte text"):
            with self.subTest(prose=prose):
                visible, prose_tokens = ENGINE.protect(prose, ".srt")
                self.assertEqual(visible, prose)
                self.assertEqual(dict(prose_tokens), {})

    def test_container_payload_formats_are_entirely_masked(self):
        source = "binary-ish container marker"
        for ext in (".mks", ".zip"):
            with self.subTest(ext=ext):
                masked, token_map = ENGINE.protect(source, ext)
                self.assertEqual(masked, "⟪NX_0001⟫")
                self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_scc_and_stl_control_fields_are_masked_individually(self):
        scc = "Scenarist_SCC V1.0\n00:00:00;00 9420 94ae"
        masked, tokens = ENGINE.protect(scc, ".scc")
        for syntax in ("Scenarist_SCC V1.0", "00:00:00;00", "9420", "94ae"):
            self.assertNotIn(syntax, masked)
        self.assertGreater(len(tokens), 1)
        self.assertEqual(ENGINE.restore(masked, tokens), scc)

        stl = "850STL25.011000FTitl\nTTI byte 0x0B"
        masked, tokens = ENGINE.protect(stl, ".stl")
        self.assertNotIn("850STL25.01", masked)
        self.assertNotIn("0x0B", masked)
        self.assertIn("TTI byte", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), stl)

    def test_malformed_inline_markup_is_isolated_and_xml_dtd_fails_closed(self):
        for source, ext in (("<i>unclosed", ".srt"), ("{unclosed", ".srt")):
            with self.subTest(ext=ext, source=source):
                masked, token_map = ENGINE.protect(source, ext)
                self.assertNotIn("<i>", masked)
                self.assertNotIn("{", masked)
                self.assertIn("unclosed", masked)
                self.assertEqual(ENGINE.restore(masked, token_map), source)

        source = '<!DOCTYPE tt [<!ENTITY x "y">]><tt/>'
        masked, token_map = ENGINE.protect(source, ".ttml")
        self.assertEqual(masked, "⟪NX_0001⟫")
        self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_lost_duplicated_invented_or_reordered_placeholders_fallback_to_source(self):
        source = r"{=ID}{\an5}hello <i>world</i>"
        masked, token_map = ENGINE.protect(source, ".srt")
        cases = (
            masked.replace("⟪NX_0001⟫", ""),
            masked + "⟪NX_9999⟫",
            masked.replace("⟪NX_0001⟫", "⟪NX_0001⟫⟪NX_0001⟫"),
        )
        reversed_tokens = "".join(reversed(self._markers(masked)))
        cases += (reversed_tokens + "hello world",)
        for changed in cases:
            with self.subTest(changed=changed[:30]):
                self.assertEqual(ENGINE.restore(changed, token_map), source)

    @staticmethod
    def _markers(text):
        return ENGINE.TOKEN_RE.findall(text)

    def test_empty_or_plain_text_uses_empty_token_map(self):
        for source in ("", "Just dialogue text"):
            with self.subTest(source=source):
                masked, token_map = ENGINE.protect(source, ".srt")
                self.assertEqual(masked, source)
                self.assertEqual(dict(token_map), {})
                self.assertEqual(ENGINE.restore(masked, token_map), source)

    def test_v6_srt_damaged_ass_variants_are_opaque_but_caption_stays_visible(self):
        examples = (
            (r"{\pos(172,110}", "ass-position-or-clip-geometry"),
            (r"{\pos(172,110,3,4)}", "ass-position-or-clip-geometry"),
            (r"{\fr(13)}", "ass-visual-style-or-axis-effect"),
            (r"{\pbo}", "ass-drawing-baseline-offset"),
            (r"{\fe}", "ass-font-encoding"),
            (r"{\gray}", "ass-vendor-or-unknown-override-quarantine"),
            (r"{\umm}", "ass-vendor-or-unknown-override-quarantine"),
            (r"{\5c&}", "ass-visual-style-or-axis-effect"),
            (r"{\H000000FF&}", "ass-color-alias-or-damaged-color"),
            (r"{\H000000F&}", "ass-color-alias-or-damaged-color"),
            (r"{\3C&H00C5D2 & \fnArabic typing\b1\4C&H00C5D2 &}", None),
            (r"{\cHC6BCA5\3cHC6BCA5\4cHC6BCA5}", None),
            (r"{\c&amp; H00FCF0 &amp;}", None),
            (r"{\ an8 \ fs20 \ c &amp; H00FCF0 &amp;}", None),
            (r"{\cH&054FAF&}", None),
            (r"{\1c&Gd1c1&}", None),
            (r"{\08}", None),
            (r"{\À6}", None),
            (r"{\பற்று (500,500)}", None),
            (r"{\பற்று(500,500)}", None),
            (r"{\fnArabic typing}", "ass-font-metrics-and-line-width"),
            (r"{\fn微软雅黑}", "ass-font-metrics-and-line-width"),
            (r"{\t(0,0,\\c&H000001&\t(500,4000,\c&H4D4E4F&))}", None),
            (r'{\<font color="#ffff00">&\3c&FF&}', None),
            (r"{¥an8}", "ass-alignment-placement"),
            (r"{¥pos(370,25)}", "ass-position-or-clip-geometry"),
            (r"{/an8/fs14}", "ass-alignment-placement"),
            (r"{t+1}", "ass-time-varying-transform"),
            (r"{shad5\bord3Hc&H920301&3c&H920301&4c&\blur7}", None),
        )
        for syntax, mechanic in examples:
            with self.subTest(syntax=syntax):
                source = syntax + "Hello there"
                masked, token_map = ENGINE.protect(source, ".srt")
                self.assertNotIn(syntax, masked)
                self.assertIn("Hello there", masked)
                if mechanic:
                    self.assertIn(mechanic, token_map.mechanics.values())
                self.assertEqual(ENGINE.restore(masked.replace("Hello there", "Merhaba"), token_map),
                                 syntax + "Merhaba")

    def test_v6_srt_residuals_math_and_markup_keep_adjacent_prose(self):
        source = (r"r\sum\ s\mund \question text \podejte text $\sum$ "
                  r"\an8Kako <.>Što...?!</.> <7i> <strong>bold</strong> "
                  r"<c.fgc-7.bgc-65.border>voice</c> &ldquor;")
        masked, tokens = ENGINE.protect(source, ".srt")
        for dialogue in ("r", "sum", "mund", "question text", "podejte text", "Kako", "Što...?!",
                         "bold", "voice"):
            self.assertIn(dialogue, masked)
        for syntax in (r"\an8", "<.>", "</.>", "<7i>", "<strong>", "</strong>",
                       "<c.fgc-7.bgc-65.border>", "</c>", "&ldquor;"):
            self.assertNotIn(syntax, masked)
        self.assertIn(r"\sum", tokens.values())
        self.assertIn("srt-math-macro-literal", tokens.mechanics.values())
        self.assertIn("srt-embedded-webvtt-color-class", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

        for text in ("<A Whilshire Boulevard.>", "<Alette>", "<happy birthday>"):
            with self.subTest(text=text):
                masked, tokens = ENGINE.protect(text, ".srt")
                self.assertIn(text[1:-1], masked)
                self.assertEqual(ENGINE.restore(masked, tokens), text)
        masked, tokens = ENGINE.protect("<Next Episode> <AUDIO FILE>", ".srt")
        self.assertIn("Episode", masked)
        self.assertNotIn("<Next", masked)
        self.assertNotIn("<AUDIO FILE>", masked)
        self.assertIn("srt-sdh-editorial-cue-tag", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), "<Next Episode> <AUDIO FILE>")
        masked, tokens = ENGINE.protect("<b color>caption</b> <c:#ff0000>colored</c>", ".srt")
        for syntax in ("<b color>", "</b>", "<c:#ff0000>", "</c>"):
            self.assertNotIn(syntax, masked)
        self.assertIn("caption", masked)
        self.assertIn("colored", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), "<b color>caption</b> <c:#ff0000>colored</c>")
        masked, tokens = ENGINE.protect(r"\walking and \podejte text", ".srt")
        self.assertIn("walking", masked)
        self.assertNotIn(r"\walking", masked)
        self.assertIn(r"\podejte text", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), r"\walking and \podejte text")
        for text in ("{Icelandic}", "{d_k}", "{சுஷீலா}", "{Shqiprim Selimi}", "{ DevTools }"):
            with self.subTest(text=text):
                masked, tokens = ENGINE.protect(text, ".srt")
                self.assertIn(text[1:-1], masked)
                self.assertEqual(ENGINE.restore(masked, tokens), text)

    def test_v6_srt_numeric_and_function_suffixes_are_quarantined(self):
        for syntax in (r"\c&ffff0&)", r"\frx10)", r"\blur1)", r"\fsp10)", r"\fs20]", r"\pos(1,2))"):
            with self.subTest(syntax=syntax):
                masked, tokens = ENGINE.protect(syntax + " Hello", ".srt")
                self.assertNotIn(syntax, masked)
                self.assertIn(syntax, tokens.values())
                self.assertIn("Hello", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), syntax + " Hello")

    def test_v6_sub_controls_and_damaged_curly_keep_alphabetic_dialogue(self):
        controls = (r"{\an8}", "{H:204}", "{y}", "{x:i}", "{-204}", "{ 251}", "{121   75}", "|")
        source = "".join(controls) + "Readable words"
        masked, tokens = ENGINE.protect(source, ".sub")
        for syntax in controls:
            self.assertNotIn(syntax, masked)
        self.assertIn("Readable words", masked)
        self.assertIn("microdvd-default-line-frame-reference", tokens.mechanics.values())
        self.assertIn("microdvd-damaged-frame-control", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        masked, tokens = ENGINE.protect(r"\an8Readable words", ".sub")
        self.assertIn(r"\an8", tokens.values())
        self.assertIn("Readable words", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), r"\an8Readable words")

        for body, prose in (("54a t2465", "a t"), ("0z s30", "z s"), ("jateljede", "jateljede"),
                            ("obrazajStra mi lp te Fev", "obrazajStra mi lp te Fev"),
                            ("143že!aVprašanje apad ", "že!aVprašanje apad"),
                            ("1182114|samo- Napad ", "samo- Napad")):
            with self.subTest(body=body):
                source = "{" + body + "}"
                masked, tokens = ENGINE.protect(source, ".sub")
                self.assertIn(prose, masked)
                self.assertNotIn("{", masked)
                self.assertNotIn("}", masked)
                if "1182114" in body:
                    self.assertNotIn("1182114", masked)
                    self.assertNotIn("|", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)
        for source in ("{Y:biRUHE!}", "{gasps}", "{the end}"):
            with self.subTest(source=source):
                self.assertEqual(ENGINE.protect(source, ".sub")[0], source)
        source = r"Po \avolite, Hju|\eto"
        masked, tokens = ENGINE.protect(source, ".sub")
        self.assertIn("avolite", masked)
        self.assertIn("eto", masked)
        self.assertNotIn(r"\avolite", masked)
        self.assertNotIn(r"\eto", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_v6_vtt_markup_escapes_controls_and_curly_prose(self):
        source = ("WEBVTT\n\n00:01.000 --> 00:02.000 line:% position:bogus%\n"
                  r"<m><c.fgc-7.bgc-65>Visible</c></m>\h &#123; %-u [style] [delay] "
                  r"\{year} {LONG PAUSE} {زنان}")
        masked, tokens = ENGINE.protect(source, ".vtt")
        for syntax in ("WEBVTT", "line:%", "position:bogus%", "<m>", "</m>", "<c.fgc-7.bgc-65>",
                       "</c>", r"\h", "&#123;", "%-u", "[style]", "[delay]", r"\{"):
            self.assertNotIn(syntax, masked)
        for dialogue in ("Visible", "year", "LONG PAUSE", "زنان"):
            self.assertIn(dialogue, masked)
        for mechanic in ("webvtt-extension-markup", "webvtt-cue-class-span", "webvtt-escaped-curly-delimiter",
                         "ass-nonbreaking-space", "translation-placeholder-variable"):
            self.assertIn(mechanic, tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

        bare = "<m>bare cue</m>"
        masked, tokens = ENGINE.protect(bare, ".vtt")
        self.assertIn("bare cue", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), bare)

    def test_v6_xml_documentation_fields_and_ttml_namespaces(self):
        syntax = (r"\1a&amp;Haa&amp;", r"\i&lt;1/0&gt;", r"\fr[&lt;x/y/z&gt;]&lt;degrees&gt;",
                  r"\&lt;1/2/3/4&gt;a&amp;H&lt;aa&gt;&amp;", r"\b1", r"\n")
        source = ("<modifiers><modifier><category name='render'><text>Visible caption</text>"
                  "<caption>Example: " + " ".join(syntax) + "</caption>"
                  "<description>words remain</description><tips>{dangling explanation</tips>"
                  "<caretoffset>12</caretoffset><imageindex>3</imageindex></category></modifier></modifiers>")
        masked, tokens = ENGINE.protect(source, ".xml")
        for fragment in syntax:
            self.assertNotIn(fragment, masked)
        for dialogue in ("Visible caption", "Example:", "words remain", "dangling explanation", "12", "3"):
            self.assertIn(dialogue, masked)
        for mechanic in ("xml-subtitle-modifier-field", "xml-subtitle-text-field", "xml-subtitle-metadata-field",
                         "xml-subtitle-caret-or-image-field", "xml-documentation-dangling-delimiter"):
            self.assertIn(mechanic, tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

        ttml = ('<tt:tt xmlns:tt="urn:test"><tt:head><ttp:profile use="test"/><set tts:display="auto"/>'
                '</tt:head><tt:body><p begin="1s">Visible</p><x:foo>custom</x:foo></tt:body></tt:tt>')
        masked, tokens = ENGINE.protect(ttml, ".xml")
        for fragment in ("<tt:tt", "<tt:head>", "<ttp:profile", "<set", "<p ", "<x:foo>"):
            self.assertNotIn(fragment, masked)
        for dialogue in ("Visible", "custom"):
            self.assertIn(dialogue, masked)
        self.assertIn("ttml-animation-set", tokens.mechanics.values())
        self.assertIn("xml-foreign-namespace-element", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), ttml)

    def test_v6_lrc_timing_and_sami_controls_stay_format_scoped(self):
        source = ("[tool:editor] [language:en]\n[123:45.67]<01:02.345>Lyrics\n"
                  "[123:45:06.789]Next line")
        for extension in (".lrc", ".elrc"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                for syntax in ("[tool:editor]", "[language:en]", "[123:45.67]", "<01:02.345>",
                               "[123:45:06.789]"):
                    self.assertNotIn(syntax, masked)
                self.assertIn("Lyrics", masked)
                self.assertIn("Next line", masked)
                self.assertIn("lrc-metadata-tag", tokens.mechanics.values())
                self.assertIn("lrc-lyric-time-anchor", tokens.mechanics.values())
                self.assertEqual(ENGINE.restore(masked, tokens), source)

        source = '<SYNC Start=1000><P Class=ENCC><font-size:22pt;>Caption</P></SYNC>'
        masked, tokens = ENGINE.protect(source, ".smi")
        for syntax in ("<SYNC Start=1000>", "<P Class=ENCC>", "<font-size:22pt;>", "</P>", "</SYNC>"):
            self.assertNotIn(syntax, masked)
        self.assertIn("Caption", masked)
        self.assertIn("sami-font-size-renderer-directive", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_v6_all_listed_ass_and_ssa_effect_values_are_opaque(self):
        fixture = Path(__file__).resolve().parent / "data" / "v6_part1_effects.json"
        values = json.loads(fixture.read_text(encoding="utf-8"))
        self.assertEqual({ext: len(effects) for ext, effects in values.items()}, {".ass": 250, ".ssa": 7})
        for extension, effects in values.items():
            for event in ("Dialogue", "Comment"):
                source = ("[Events]\n"
                          "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
                for index, effect in enumerate(effects):
                    source += (f"{event}: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,{effect},"
                               f"Caption_{index}\n")
                with self.subTest(extension=extension, event=event):
                    masked, tokens = ENGINE.protect(source, extension)
                    self.assertTrue(set(effects).issubset(tokens.values()))
                    if event == "Dialogue":
                        for index in range(len(effects)):
                            self.assertIn(f"Caption_{index}", masked)
                    else:
                        self.assertNotIn("Caption_", masked)
                    for effect in effects:
                        token = next(key for key, value in tokens.items() if value == effect)
                        if effect.lower().startswith(("banner;", "scroll up;", "scroll down;")):
                            self.assertEqual(tokens.mechanics[token], "ass-banner-scroll-effect")
                        else:
                            self.assertEqual(tokens.mechanics[token], "ass-event-effect-field")
                        self.assertIn("ass-effect-field-is-opaque-player-or-tool-metadata",
                                      tokens.mechanic_details[token])
                    self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_v6_ass_drawing_scale_and_effect_field_at_index_zero(self):
        source = ("[Events]\nFormat: Effect, Start, End, Text\n"
                  "Dialogue: Banner;120,0:00:01.00,0:00:02.00,"
                  r"{\p(1)}m 0 0 l 100 0 100 100{\p(0)}Visible")
        masked, tokens = ENGINE.protect(source, ".ass")
        self.assertNotIn("m 0 0", masked)
        self.assertNotIn("Banner;120", masked)
        self.assertIn("Visible", masked)
        self.assertIn("ass-vector-drawing-payload", tokens.mechanics.values())
        self.assertIn("ass-banner-scroll-effect", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

        vector = "m 64 14 b 66 10 67 5 66 1 b 59 0 50 1 42 5"
        source = vector + "\nVisible caption\nm 64 14 b 66 10 67 5 66 1 dialogue"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertIn(vector, tokens.values())
        self.assertNotIn(vector, masked)
        self.assertIn("Visible caption", masked)
        self.assertIn("m 64 14 b 66 10 67 5 66 1 dialogue", masked)
        self.assertIn("ass-vector-drawing-payload", tokens.mechanics.values())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def _assert_502k_atomic(self, syntax, extension):
        source = "Visible before " + syntax + " visible after"
        masked, tokens = ENGINE.protect(source, extension)
        self.assertNotIn(syntax, masked)
        self.assertIn(syntax, tokens.values())
        self.assertIn("Visible before", masked)
        self.assertIn("visible after", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        translated = masked.replace("Visible before", "Translated before").replace("visible after", "translated after")
        self.assertEqual(ENGINE.restore(translated, tokens),
                         "Translated before " + syntax + " translated after")
        return masked, tokens

    def test_502k_inventory_all_200_examples_are_atomic_and_lossless(self):
        for extension, examples in AUDIT_502K_INVENTORY.items():
            for syntax in examples:
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_inventory_displayed_counts_are_complete(self):
        self.assertEqual({ext: len(rows) for ext, rows in AUDIT_502K_INVENTORY.items()},
                         {".vtt": 22, ".xml": 146, ".smi": 18, ".sub": 4, ".srt": 10})
        self.assertEqual(sum(map(len, AUDIT_502K_INVENTORY.values())), 200)

    def test_502k_embedded_alignment_in_all_requested_formats(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub", ".sami", ".dfxp"):
            for syntax in (r"{\an8}", r"{\an5}", r"{\a3}", r"{\a10}", r"{\a11}"):
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("ass-alignment-placement", tokens.mechanics.values())

    def test_502k_embedded_position_functions_in_all_formats(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in (r"{\pos(86,243)}", r"{\pos()}", r"{\move()}", r"{\org(10,20)}",
                           r"{\clip(0,0,10,10)}", r"{\iclip(1,2,3,4)}"):
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("ass-position-or-clip-geometry", tokens.mechanics.values())

    def test_502k_embedded_font_names_with_spaces(self):
        samples = (r"{\fnMicrosoft Sans Serif}", r"{\fnCronos Pro Subhead\fs18\i1}",
                   r"{\fnDroid Sans Fallback}", r"{\fnTimes New Roman\b1\fs60}",
                   r"{\fnComic Sans MS\fs30}", r"{\fnLucida Calligraphy\fs42}",
                   r"{\fnDS Goose\fe204\fscy120}")
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in samples:
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_embedded_empty_and_unicode_font_names(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in (r"{\fn}", r"{\fn方正仿宋繁体}", r"{\fn华文楷体\fs20}",
                           r"{\fnArabic typing}", r"{\fn方正细倩_GBK\cH75E2E9}"):
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_embedded_color_h_and_damaged_variants(self):
        samples = (r"{\cHFFFFFF}", r"{\cH00ffff}", r"{\cHowllye}", r"{\cHHE73C01}",
                   r"{\c5FFB03}", r"{\alphaFFF}", r"{\1cH000000}", r"{\4cH0000FF}")
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in samples:
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("ass-visual-style-or-axis-effect", tokens.mechanics.values())

    def test_502k_embedded_font_size_and_style_compounds(self):
        samples = (r"{\fs14\cH26F4FF}", r"{\fs20\cHHE73C01\3cHFFFFFF}",
                   r"{\fs52\frz180\pos(948,512)}", r"{\fs13\fsp1\4aH00\1cH00FFFF\i1\be1}")
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in samples:
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_embedded_emphasis_toggles(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in (r"{\i}", r"{\i1}", r"{\i0}", r"{\b1}", r"{\b0}", r"{\u1}", r"{\s0}"):
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("ass-inline-semantic-emphasis", tokens.mechanics.values())

    def test_502k_embedded_transform_and_fade(self):
        samples = (r"{\t()}", r"{\t(1450,1700,\alpha&HFF)}", r"{\fad()}", r"{\fade()}",
                   r"{\an4\pos(25.2,196.267)\fad(500,1250)}")
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in samples:
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("ass-time-varying-transform", tokens.mechanics.values())

    def test_502k_embedded_vendor_and_numeric_controls(self):
        samples = (r"{\fsp0}", r"{\fsp}", r"{\bord5}", r"{\be50}", r"{\blur1.5}",
                   r"{\xshad10\yshad20}", r"{\k}", r"{\K30}", r"{\fscx70\fscy70}")
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in samples:
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_sami_pseudo_markup_is_format_scoped(self):
        for extension in (".smi", ".sami"):
            for syntax in ("<f>", "<bp>", "<orange>", "<closei>", "<openi>", "<red>"):
                with self.subTest(extension=extension, syntax=syntax):
                    _, tokens = self._assert_502k_atomic(syntax, extension)
                    self.assertIn("sami-legacy-inline-markup", tokens.mechanics.values())
        for syntax in ("<bp>", "<orange>", "<closei>"):
            masked, _ = ENGINE.protect(syntax, ".srt")
            self.assertEqual(masked, syntax)

    def test_502k_srt_inventory_angle_markup_is_atomic(self):
        for syntax in AUDIT_502K_INVENTORY[".srt"]:
            with self.subTest(syntax=syntax):
                self._assert_502k_atomic(syntax, ".srt")

    def test_502k_vtt_inventory_angle_titles_include_homoglyphs(self):
        for syntax in ("<We ΑΙΙ FaΙΙ Dοwn.>", "<She Wants tο Μονe.>",
                       "<We All Fall Down.>", "<She Wants to Move.>"):
            with self.subTest(syntax=syntax):
                _, tokens = self._assert_502k_atomic(syntax, ".vtt")
                self.assertIn("webvtt-audit-angle-title", tokens.mechanics.values())
        masked, _ = ENGINE.protect("<We are ready>", ".vtt")
        self.assertEqual(masked, "<We are ready>")

    def test_502k_sub_credit_markup_is_atomic(self):
        for syntax in ("<KinoMania SubGroup>", "<kinomania subgroup>"):
            with self.subTest(syntax=syntax):
                _, tokens = self._assert_502k_atomic(syntax, ".sub")
                self.assertIn("microdvd-subgroup-credit-markup", tokens.mechanics.values())

    def test_502k_rap_is_dialogue_not_markup(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub", ".sami", ".dfxp"):
            for source in ("<rap>", "I <rap> now", "Before <rap> after"):
                with self.subTest(extension=extension, source=source):
                    masked, tokens = ENGINE.protect(source, extension)
                    self.assertIn("<rap>", masked)
                    self.assertNotIn("<rap>", tokens.values())
                    self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_heart_emotion_and_comparison_are_dialogue(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for source in ("<3", "<3>", "I <3 you", "5 < 3", "5 < 3 and 8 > 4"):
                with self.subTest(extension=extension, source=source):
                    masked, tokens = ENGINE.protect(source, extension)
                    self.assertEqual(masked, source)
                    self.assertEqual(dict(tokens), {})
                    self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_numeric_damaged_markup_still_protected(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in ("<3i>", "<7i>"):
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_real_html_inline_tags_stay_opaque(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for syntax in ("<i>", "</i>", "<b>", '<font color="red">', "<span>", "<br>",
                           "<small>", "<big>", "<sub>", "<sup>"):
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_real_xml_namespaced_tags_and_fields(self):
        for extension in (".xml", ".ttml", ".dfxp"):
            for syntax in ("<conversion>", "<subtitle>", "<source>", "<tt:span>",
                           '<x:custom attr="value">', "</x:custom>"):
                with self.subTest(extension=extension, syntax=syntax):
                    self._assert_502k_atomic(syntax, extension)

    def test_502k_real_vtt_tags_and_timestamps(self):
        for syntax in ("<v Ada>", "<c.red>", "<lang en>", "<ruby>", "<rt>", "<00:01.000>"):
            with self.subTest(syntax=syntax):
                self._assert_502k_atomic(syntax, ".vtt")

    def test_502k_sami_unknown_numeric_atom_stays_text(self):
        for extension in (".smi", ".sami"):
            with self.subTest(extension=extension):
                source = r"caption {\1} and {\N} words"
                masked, tokens = ENGINE.protect(source, extension)
                self.assertIn(r"{\1}", masked)
                self.assertNotIn(r"\N", masked)
                self.assertIn("caption", masked)
                self.assertIn("words", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_srt_unknown_angle_prose_stays_visible(self):
        for source, words in (("<Alette>", "Alette"), ("<happy birthday>", "happy birthday"),
                              ("<A Whilshire Boulevard.>", "Whilshire Boulevard."),
                              ("<cómo me fui tan rápido.>", "cómo me fui tan rápido."),
                              ("<unlisted phrase>", "unlisted phrase")):
            with self.subTest(source=source):
                masked, tokens = ENGINE.protect(source, ".srt")
                self.assertIn(words, masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_vtt_curly_prose_stays_visible(self):
        for source, words in (("{LONG PAUSE}", "LONG PAUSE"), ("{زنان}", "زنان"),
                              ("{gasps}", "{gasps}"), ("{the end}", "{the end}")):
            with self.subTest(source=source):
                masked, tokens = ENGINE.protect(source, ".vtt")
                self.assertIn(words, masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_sub_curly_prose_stays_visible(self):
        for source, words in (("{jateljede}", "jateljede"),
                              ("{obrazajStra mi lp te Fev}", "obrazajStra mi lp te Fev"),
                              ("{gasps}", "{gasps}"), ("{the end}", "{the end}")):
            with self.subTest(source=source):
                masked, tokens = ENGINE.protect(source, ".sub")
                self.assertIn(words, masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_mixed_braced_dialogue_keeps_words(self):
        source = r"{\q2 Keep this caption readable\Nand this too}"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertNotIn(r"\q2", masked)
                self.assertNotIn(r"\N", masked)
                self.assertIn("Keep this caption readable", masked)
                self.assertIn("and this too", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_adjacent_ass_blocks_stay_atomic(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                source = r"{\i1}{\i0}Visible"
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(list(tokens.values()), [r"{\i1}", r"{\i0}"])
                self.assertIn("Visible", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_repeated_static_effects_preserve_count(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                source = r"{\pos(1,2)}" * 8 + "Visible"
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(list(tokens.values()), [r"{\pos(1,2)}" * 8])
                self.assertEqual(tokens.effect_groups[0]["occurrences"], 8)
                self.assertIn("Visible", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_literal_marker_inside_color_is_safe(self):
        syntax = r"{\c⟪NX_0476⟫HFF⟪NX_0477⟫}"
        for extension in (".xml", ".ttml", ".srt", ".vtt", ".smi", ".sub"):
            with self.subTest(extension=extension):
                _, tokens = self._assert_502k_atomic(syntax, extension)
                self.assertEqual(tokens.literal_markers, {"⟪NX_0476⟫", "⟪NX_0477⟫"})
                self.assertNotIn("⟪NX_0476⟫", tokens)
                self.assertNotIn("⟪NX_0477⟫", tokens)

    def test_502k_literal_marker_in_dialogue_fails_closed(self):
        source = "Visible ⟪NX_0001⟫ dialogue"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(masked, "⟪NX_0001⟫")
                self.assertEqual(tokens[masked], source)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_marker_collision_inside_markup_is_safe(self):
        source = '<subtitle value="⟪NX_0001⟫">Visible</subtitle>'
        masked, tokens = ENGINE.protect(source, ".xml")
        self.assertIn("Visible", masked)
        self.assertNotIn("⟪NX_0001⟫", masked)
        self.assertEqual(tokens.literal_markers, {"⟪NX_0001⟫"})
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        self.assertEqual(ENGINE.restore(masked.replace("Visible", "Çevrildi"), tokens),
                         '<subtitle value="⟪NX_0001⟫">Çevrildi</subtitle>')

    def test_502k_marker_collision_mixed_safe_and_unsafe_fails_closed(self):
        source = r"Visible {\c⟪NX_0476⟫HFF⟪NX_0477⟫} and ⟪NX_0001⟫"
        masked, tokens = ENGINE.protect(source, ".xml")
        self.assertEqual(masked, "⟪NX_0001⟫")
        self.assertEqual(tokens.literal_markers, frozenset())
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_repair_spaced_close_exact_unchanged(self):
        source = "<i>Hello</ i>"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(tokens.normalized_source, source)
                self.assertEqual(tokens.repaired_source, "<i>Hello</i>")
                self.assertEqual([repair.rule for repair in tokens.repairs], ["spaced-html-close"])
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                                 "<i>Merhaba</i>")

    def test_502k_repair_missing_alignment_exact_unchanged(self):
        for extension in (".srt", ".ass", ".ssa"):
            with self.subTest(extension=extension):
                prefix = ("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                          "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,"
                          if extension != ".srt" else "")
                source = prefix + "{an8}Hello"
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(tokens.repaired_source, prefix + r"{\an8}Hello")
                self.assertEqual([repair.rule for repair in tokens.repairs], ["missing-ass-alignment-slash"])
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                                 prefix + r"{\an8}Merhaba")

    def test_502k_repair_unclosed_alignment_exact_unchanged(self):
        for extension in (".srt", ".ass", ".ssa"):
            with self.subTest(extension=extension):
                prefix = ("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                          "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,"
                          if extension != ".srt" else "")
                source = prefix + r"{\an8<i>Hello</i>"
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(tokens.repaired_source, prefix + r"{\an8}<i>Hello</i>")
                self.assertEqual([repair.rule for repair in tokens.repairs], ["close-ass-before-inline-tag"])
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                                 prefix + r"{\an8}<i>Merhaba</i>")

    def test_502k_repair_repeated_unclosed_alignment_not_double_inserted(self):
        source = r"{\an8<i>Hello</i> {\an8<b>World</b>"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertEqual(len(tokens.repairs), 2)
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        translated = masked.replace("Hello", "Merhaba").replace("World", "Dünya")
        self.assertEqual(ENGINE.restore(translated, tokens),
                         r"{\an8}<i>Merhaba</i> {\an8}<b>Dünya</b>")

    def test_502k_repair_multiple_rules_combined(self):
        source = r"<i>Hello</ i> {an8}World {\an8<b>Again</b>"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertEqual([repair.rule for repair in tokens.repairs],
                         ["spaced-html-close", "missing-ass-alignment-slash", "close-ass-before-inline-tag"])
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        translated = masked.replace("Hello", "Merhaba").replace("World", "Dünya").replace("Again", "Yine")
        self.assertEqual(ENGINE.restore(translated, tokens),
                         r"<i>Merhaba</i> {\an8}Dünya {\an8}<b>Yine</b>")

    def test_502k_repair_counts_reproduce_reported_deltas(self):
        # The report contains filenames/deltas, not corpus bytes. These synthetic
        # sources reproduce every distinct reported delta using recorded repairs.
        for delta in (2, -15, -5, -7, -1, 1, -10):
            with self.subTest(delta=delta):
                fragment = "</ i>" if delta < 0 else "{an8}"
                source = "Visible " + fragment * abs(delta) + " end"
                masked, tokens = ENGINE.protect(source, ".srt")
                self.assertEqual(len(tokens.repaired_source) - len(source), delta)
                self.assertEqual(len(tokens.repairs), abs(delta))
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Visible", "Çevrildi"), tokens),
                                 tokens.repaired_source.replace("Visible", "Çevrildi"))

    def test_502k_repair_does_not_apply_to_new_provider_syntax(self):
        source = "<i>Hello</ i>"
        masked, tokens = ENGINE.protect(source, ".srt")
        translated = masked.replace("Hello", "Merhaba</ b>")
        self.assertEqual(ENGINE.restore(translated, tokens), "<i>Merhaba</ b></i>")

    def test_502k_repair_scope_alignment_not_applied_to_other_formats(self):
        source = "{an8}Hello"
        for extension in (".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(tokens.repairs, ())
                self.assertEqual(tokens.repaired_source, source)
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                                 "{an8}Merhaba")

    def test_502k_repair_never_consumes_crlf_or_lf(self):
        for source in ("</\r\n i>Hello", "</\n i>Hello", "</\r i>Hello"):
            with self.subTest(source=repr(source)):
                masked, tokens = ENGINE.protect(source, ".srt")
                self.assertEqual(tokens.repairs, ())
                self.assertEqual(tokens.repaired_source, source)
                self.assertEqual(ENGINE.restore(masked, tokens), source)
                self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                                 source.replace("Hello", "Merhaba"))

    def test_502k_repair_horizontal_whitespace_is_intentional(self):
        source = "<i>Hello</\t  I  >"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertEqual(tokens.repaired_source, "<i>Hello</I>")
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        self.assertEqual(ENGINE.restore(masked.replace("Hello", "Merhaba"), tokens),
                         "<i>Merhaba</I>")

    def test_502k_crlf_and_mixed_newlines_exact(self):
        source = "Visible\r\nsecond\nthird\rfourth"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertNotIn("\r", masked)
                self.assertNotIn("\n", masked)
                restored = ENGINE.restore(masked, tokens)
                self.assertEqual(restored, source)
                self.assertEqual(restored.encode("utf-8"), source.encode("utf-8"))

    def test_502k_whitespace_tabs_spaces_exact(self):
        source = "\t  Visible  \t\r\n\r\n  next \t"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertIn("\t  Visible  \t", masked)
                self.assertIn("  next \t", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_entities_literal_spelling_exact(self):
        source = "Fish &amp; chips &lt; &#123; &#x1F600; &rf; &unknown; &HFF&"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                for entity in ("&amp;", "&lt;", "&#123;", "&#x1F600;", "&rf;", "&unknown;"):
                    self.assertNotIn(entity, masked)
                    self.assertIn(entity, tokens.values())
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_entity_interaction_with_ass_color(self):
        syntax = r"{\c&amp; H00FCF0 &amp;}"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                self._assert_502k_atomic(syntax, extension)

    def test_502k_repair_inside_xml_comment_or_cdata_exact(self):
        source = "<!-- </ i> -->\n<![CDATA[</ b>]]>\nVisible"
        masked, tokens = ENGINE.protect(source, ".xml")
        self.assertEqual(len(tokens.repairs), 2)
        self.assertEqual(ENGINE.restore(masked, tokens), source)
        self.assertEqual(ENGINE.restore(masked.replace("Visible", "Çevrildi"), tokens),
                         "<!-- </i> -->\n<![CDATA[</b>]]>\nÇevrildi")

    def test_502k_invalid_marker_fallback_preserves_original_repair_spelling(self):
        source = "<i>Hello</ i> {an8}World"
        masked, tokens = ENGINE.protect(source, ".srt")
        for changed in (masked.replace("⟪NX_0001⟫", ""), masked + "⟪NX_9999⟫",
                        masked.replace("⟪NX_0001⟫", "⟪NX_0001⟫⟪NX_0001⟫")):
            with self.subTest(changed=changed):
                self.assertEqual(ENGINE.restore(changed, tokens), source)

    def test_502k_empty_plain_and_unicode_exact(self):
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            for source in ("", "Just dialogue", "İstanbul — 中文 — 한국어 — العربية", "\ufeffVisible"):
                with self.subTest(extension=extension, source=source):
                    masked, tokens = ENGINE.protect(source, extension)
                    restored = ENGINE.restore(masked, tokens)
                    self.assertEqual(restored, source)
                    self.assertEqual(restored.encode("utf-8"), source.encode("utf-8"))

    def test_502k_real_markup_adjacent_to_rap_and_heart(self):
        source = "<i><rap></i> <3 5 < 3"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertNotIn("<i>", masked)
                self.assertNotIn("</i>", masked)
                self.assertIn("<rap>", masked)
                self.assertIn("<3", masked)
                self.assertIn("5 < 3", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_xml_embedded_ass_in_text_fields(self):
        source = r"<subtitle><text>Before {\fnMicrosoft Sans Serif} After</text></subtitle>"
        masked, tokens = ENGINE.protect(source, ".xml")
        for syntax in ("<subtitle>", "<text>", r"{\fnMicrosoft Sans Serif}", "</text>", "</subtitle>"):
            self.assertNotIn(syntax, masked)
            self.assertIn(syntax, tokens.values())
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_ttml_embedded_ass_in_p(self):
        source = r'<tt><body><p begin="1s">Before {\cHFFFFFF} After</p></body></tt>'
        masked, tokens = ENGINE.protect(source, ".ttml")
        self.assertNotIn(r"{\cHFFFFFF}", masked)
        self.assertIn(r"{\cHFFFFFF}", tokens.values())
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_smi_embedded_ass_in_sync_p(self):
        source = r"<SYNC Start=1000><P Class=ENCC>Before {\i1} After</P></SYNC>"
        masked, tokens = ENGINE.protect(source, ".smi")
        self.assertNotIn(r"{\i1}", masked)
        self.assertIn(r"{\i1}", tokens.values())
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_vtt_embedded_ass_in_cue(self):
        source = "WEBVTT\r\n\r\n00:01.000 --> 00:02.000\r\n" + r"Before {\pos(86,243)} After"
        masked, tokens = ENGINE.protect(source, ".vtt")
        self.assertNotIn("WEBVTT", masked)
        self.assertNotIn("00:01.000", masked)
        self.assertNotIn(r"{\pos(86,243)}", masked)
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_sub_embedded_ass_after_frame_range(self):
        source = r"{12}{24}Before {\fsp0} After|next"
        masked, tokens = ENGINE.protect(source, ".sub")
        for syntax in ("{12}{24}", r"{\fsp0}", "|"):
            self.assertNotIn(syntax, masked)
            self.assertIn(syntax, tokens.values())
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertIn("next", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_srt_embedded_ass_after_timing(self):
        source = "1\r\n00:00:01,000 --> 00:00:02,000\r\n" + r"Before {\an8} After"
        masked, tokens = ENGINE.protect(source, ".srt")
        self.assertNotIn("00:00:01,000", masked)
        self.assertNotIn(r"{\an8}", masked)
        self.assertIn(r"{\an8}", tokens.values())
        self.assertIn("Before", masked)
        self.assertIn("After", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_paired_rap_element_is_real_xml_markup(self):
        source = "<rap>Visible</rap>"
        masked, tokens = ENGINE.protect(source, ".xml")
        self.assertNotIn("<rap>", masked)
        self.assertNotIn("</rap>", masked)
        self.assertIn("Visible", masked)
        self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_paired_rap_in_text_formats_stays_dialogue(self):
        source = "<rap>Visible</rap>"
        for extension in (".srt", ".vtt", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(masked, source)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_heart_with_emoji_boundary_is_dialogue(self):
        source = "I <3❤️ you"
        for extension in (".srt", ".vtt", ".xml", ".ttml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertIn("<3", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_font_punctuation_is_still_an_override(self):
        for syntax in (r"{\fnArial (Bold)}", r"{\fnNoto Sans CJK JP}", r"{\fnA&B Sans}",
                       r"{\fnA&amp;B Sans}"):
            with self.subTest(syntax=syntax):
                self._assert_502k_atomic(syntax, ".xml")

    def test_502k_vtt_removed_tag_example_is_opaque(self):
        self._assert_502k_atomic("<removed tag>", ".vtt")

    def test_502k_dense_embedded_controls_stay_lossless(self):
        source = (r"Visible {\an8}{\pos(86,243)}{\fnMicrosoft Sans Serif} text" + "\n") * 500
        for extension in (".srt", ".vtt", ".xml", ".smi", ".sub"):
            with self.subTest(extension=extension):
                masked, tokens = ENGINE.protect(source, extension)
                self.assertEqual(len(tokens), 2000)
                self.assertIn("Visible", masked)
                self.assertIn("text", masked)
                self.assertEqual(ENGINE.restore(masked, tokens), source)

    def test_502k_huge_literal_marker_inside_syntax_is_safe(self):
        literal = "⟪NX_" + "9" * 5000 + "⟫"
        syntax = r"{\c" + literal + "HFF}"
        self._assert_502k_atomic(syntax, ".xml")

    def test_unknown_extensions_are_rejected(self):
        with self.assertRaises(SubtitleProtectionError):
            ENGINE.protect("text", ".unknown")


if __name__ == "__main__":
    unittest.main()
