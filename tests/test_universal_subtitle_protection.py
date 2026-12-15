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

    def test_unknown_extensions_are_rejected(self):
        with self.assertRaises(SubtitleProtectionError):
            ENGINE.protect("text", ".unknown")


if __name__ == "__main__":
    unittest.main()
