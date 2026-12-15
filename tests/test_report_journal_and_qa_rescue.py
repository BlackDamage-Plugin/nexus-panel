"""Offline regressions for journal reports and QA numeric-prefix rescue."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import ass_qa_checker as qa
import translation_report as reports
from translation_report import TranslationReport, resolve_report_output_dir


ROOT = Path(__file__).resolve().parents[1]
JOURNAL = "Günlük Kayıtları"


class ReportTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def report(self, name="episode.ass", **kwargs):
        report = TranslationReport("kaynak.ass", **kwargs)
        report.finalize(self.root / name, 0, mode="EN", series_title="Dizi")
        return report

    def saved(self, report, **kwargs):
        html = Path(report.save(**kwargs))
        return html, json.loads(html.with_suffix(".json").read_text(encoding="utf-8"))


class JournalPathTests(ReportTestCase):
    def test_default_directory_is_child_and_created(self):
        target = self.root / "show" / "episode.ass"
        expected = target.parent / JOURNAL
        self.assertFalse(expected.exists())
        self.assertEqual(resolve_report_output_dir(str(target)), str(expected))
        self.assertTrue(expected.is_dir())

    def test_helper_returns_str(self):
        self.assertIsInstance(resolve_report_output_dir(str(self.root / "episode.ass")), str)

    def test_custom_subfolder(self):
        target = self.root / "episode.ass"
        self.assertEqual(resolve_report_output_dir(str(target), "Özel Kayıtlar"), str(self.root / "Özel Kayıtlar"))

    def test_nested_custom_subfolder(self):
        target = self.root / "episode.ass"
        self.assertEqual(resolve_report_output_dir(str(target), "logs/çeviri"), str(self.root / "logs" / "çeviri"))

    def test_empty_subfolder_is_sibling(self):
        self.assertEqual(resolve_report_output_dir(str(self.root / "episode.ass"), ""), str(self.root))

    def test_empty_output_is_safe(self):
        self.assertEqual(resolve_report_output_dir(""), "")
        self.assertIsNone(TranslationReport().save())

    def test_traversal_rejected(self):
        for folder in ("../escape", "a/../../escape", "/absolute", "a\\..\\escape"):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                resolve_report_output_dir(str(self.root / "episode.ass"), folder)

    def test_default_save_writes_only_journal_companions(self):
        html, data = self.saved(self.report())
        self.assertEqual(html, self.root / JOURNAL / "episode.report.html")
        self.assertTrue(html.with_suffix(".json").is_file())
        self.assertFalse((self.root / "episode.report.html").exists())
        self.assertEqual(data["output_file"], "episode.ass")

    def test_save_false_keeps_sibling_names(self):
        html, _ = self.saved(self.report(), use_journal_subfolder=False)
        self.assertEqual(html, self.root / "episode.report.html")
        self.assertTrue((self.root / "episode.report.json").is_file())
        self.assertFalse((self.root / JOURNAL).exists())

    def test_constructor_false_is_persistent(self):
        report = self.report(use_journal_subfolder=False)
        html, _ = self.saved(report)
        self.assertEqual(html.parent, self.root)

    def test_finalize_false_is_persistent(self):
        report = TranslationReport()
        report.finalize(self.root / "episode.ass", 0, use_journal_subfolder=False)
        self.assertEqual(Path(report.save()).parent, self.root)

    def test_per_save_override_does_not_change_config(self):
        report = self.report()
        self.assertEqual(Path(report.save(use_journal_subfolder=False)).parent, self.root)
        self.assertEqual(Path(report.save()).parent, self.root / JOURNAL)

    def test_custom_folder_on_save(self):
        html, _ = self.saved(self.report(), subfolder="Özel")
        self.assertEqual(html.parent, self.root / "Özel")

    def test_custom_folder_in_constructor(self):
        html, _ = self.saved(self.report(subfolder="Özel"))
        self.assertEqual(html.parent, self.root / "Özel")

    def test_ass_extension_case_insensitive(self):
        html, _ = self.saved(self.report("episode.ASS"))
        self.assertEqual(html.name, "episode.report.html")

    def test_srt_vtt_keep_legacy_names(self):
        for extension in ("srt", "vtt"):
            with self.subTest(extension=extension):
                html, _ = self.saved(self.report(f"episode.{extension}"))
                self.assertEqual(html.name, f"episode.{extension}.report.html")

    def test_report_paths_does_not_create_directory(self):
        report = self.report("nested/episode.ass")
        paths = report.report_paths()
        self.assertEqual(paths, (str(self.root / "nested" / JOURNAL / "episode.report.html"),
                                 str(self.root / "nested" / JOURNAL / "episode.report.json")))
        self.assertFalse((self.root / "nested").exists())

    def test_save_creates_nested_parent(self):
        html, _ = self.saved(self.report("nested/deeper/episode.ass"))
        self.assertTrue(html.is_file())

    def test_start_report_preserves_global_api(self):
        self.addCleanup(reports.clear_report)
        report = reports.start_report("source.ass", use_journal_subfolder=False)
        self.assertIs(reports.get_report(), report)
        self.assertFalse(report.use_journal_subfolder)
        reports.clear_report()
        self.assertIsNone(reports.get_report())

    def test_finalize_accepts_documented_output_path_alias(self):
        report = TranslationReport()
        report.finalize(output_path=self.root / "episode.ass", duration_sec=2)
        self.assertEqual(report.output_file, str(self.root / "episode.ass"))


class ReportDataTests(ReportTestCase):
    def test_default_engine_summaries_are_visible(self):
        html, data = self.saved(self.report())
        text = html.read_text(encoding="utf-8")
        for label in ("Sanitizer-V2", "SongEngine", "QA-Rescue", "Birleştirilen Gruplar", "Kurtarılan", "Kalan"):
            self.assertIn(label, text)
        self.assertEqual(data["sanitizer_stats"]["merged_groups"], 0)
        self.assertEqual(data["song_engine_stats"]["groups"], 0)
        self.assertEqual(data["qa_rescue"]["remaining"], 0)

    def test_sanitizer_positional_values(self):
        report = self.report()
        report.set_sanitizer_stats(2, 3, 4, 5)
        html, data = self.saved(report)
        self.assertEqual(data["sanitizer_stats"], {"merged_groups": 2, "removed_layers": 3, "removed_vectors": 4, "outline_styles": 5})
        self.assertIn("Outline Stilleri", html.read_text(encoding="utf-8"))

    def test_sanitizer_mapping_and_aliases(self):
        report = self.report()
        report.set_sanitizer_stats({"groups_merged": 2, "layers_removed": 3, "vectors_removed": 4, "outline_style_names": ["Dış", "Gölge"]})
        data = report.to_dict()["sanitizer_stats"]
        self.assertEqual(data["merged_groups"], 2)
        self.assertEqual(data["removed_layers"], 3)
        self.assertEqual(data["removed_vectors"], 4)
        self.assertEqual(data["outline_styles"], ["Dış", "Gölge"])

    def test_sanitizer_merges_repeated_calls(self):
        report = self.report()
        report.set_sanitizer_stats(merged_groups=2)
        report.set_sanitizer_stats(removed_layers=3)
        self.assertEqual(report.to_dict()["sanitizer_stats"]["merged_groups"], 2)
        self.assertEqual(report.to_dict()["sanitizer_stats"]["removed_layers"], 3)

    def test_sanitizer_numeric_strings_and_bad_values(self):
        report = self.report()
        report.set_sanitizer_stats("3", "bad", -4, "2")
        self.assertEqual(report.to_dict()["sanitizer_stats"], {"merged_groups": 3, "removed_layers": 0, "removed_vectors": 0, "outline_styles": 2})

    def test_song_engine_positional_values(self):
        report = self.report()
        report.set_song_engine_stats(2, 8, 3, 1, 2)
        data = report.to_dict()["song_engine_stats"]
        self.assertEqual((data["groups"], data["translated_lines"], data["api_calls"], data["timeout"], data["errors"]), (2, 8, 3, 1, 2))

    def test_song_engine_mapping_aliases(self):
        report = self.report()
        report.set_song_engine_stats({"group_count": 2, "lines_translated": 6, "calls": 3, "timeouts": 1, "error_count": 2})
        data = report.to_dict()["song_engine_stats"]
        self.assertEqual((data["groups"], data["translated_lines"], data["api_calls"], data["timeout"], data["errors"]), (2, 6, 3, 1, 2))

    def test_song_engine_merges_repeated_calls(self):
        report = self.report()
        report.set_song_engine_stats(groups=2, translated_lines=4)
        report.set_song_engine_stats(api_calls=3, timeout=1)
        data = report.to_dict()["song_engine_stats"]
        self.assertEqual((data["groups"], data["translated_lines"], data["api_calls"], data["timeout"]), (2, 4, 3, 1))

    def test_song_engine_legacy_methods_sync(self):
        report = self.report()
        report.add_song_group(cache_hit=True)
        report.add_song_group()
        report.add_song_dedup(3)
        report.add_song_lines_sent(5)
        data = report.to_dict()
        self.assertEqual((data["song_groups"], data["song_cache_hits"], data["song_dedup_saved"], data["song_lines_sent"]), (2, 1, 3, 5))
        self.assertEqual(data["song_engine_stats"]["translated_lines"], 5)

    def test_song_engine_explicit_stats_sync_legacy_attributes(self):
        report = self.report()
        report.set_song_engine_stats(groups=4, translated_lines=7, cache_hits=2, dedup_saved=3)
        self.assertEqual((report.song_groups, report.song_lines_sent, report.song_cache_hits, report.song_dedup_saved), (4, 7, 2, 3))

    def test_song_errors_can_be_a_list(self):
        report = self.report()
        report.set_song_engine_stats(errors=["timeout", "rate limit"])
        html, data = self.saved(report)
        self.assertEqual(data["song_engine_stats"]["errors"], ["timeout", "rate limit"])
        self.assertIn("2 (timeout, rate limit)", html.read_text(encoding="utf-8"))

    def test_qa_rescue_direct_stats(self):
        report = self.report()
        report.set_qa_rescue_stats(reason="Çevrilmemiş satırlar", rescued=3, remaining=2, total_checked=5)
        html, data = self.saved(report)
        self.assertEqual(data["qa_rescue"]["reason"], "Çevrilmemiş satırlar")
        self.assertEqual(data["qa_rescue"]["rescued"], 3)
        self.assertEqual(data["qa_rescue"]["remaining"], 2)
        self.assertIn("Çevrilmemiş satırlar", html.read_text(encoding="utf-8"))

    def test_qa_rescue_from_qa_stats(self):
        report = self.report()
        report.set_qa_stats({"ok": 4, "rescued": 2, "remaining": 1, "reason": "Kısmi"})
        self.assertEqual(report.to_dict()["qa_rescue"]["reason"], "Kısmi")
        self.assertEqual(report.to_dict()["qa_rescue"]["rescued"], 2)

    def test_qa_rescue_nested_stats(self):
        report = self.report()
        report.set_qa_stats({"qa_rescue": {"reason": "İç içe", "rescued": 4, "remaining": 1}})
        self.assertEqual(report.to_dict()["qa_rescue"]["remaining"], 1)

    def test_stage_event_fields(self):
        report = self.report()
        report.add_stage_event("Sanitizer-V2", "tamamlandı", "3 grup", duration_sec=1.5, count=3)
        row = report.to_dict()["stage_events"][0]
        self.assertEqual((row["stage"], row["event"], row["detail"], row["status"]), ("Sanitizer-V2", "tamamlandı", "3 grup", "tamamlandı"))
        self.assertEqual(row["duration_sec"], 1.5)
        self.assertTrue(row["timestamp"])

    def test_stage_event_mapping_and_message(self):
        report = self.report()
        report.add_stage_event({"stage": "SongEngine", "message": "başladı", "status": "ok"})
        row = report.to_dict()["stage_events"][0]
        self.assertEqual(row["event"], "başladı")
        self.assertEqual(row["message"], "başladı")

    def test_ai_error_exception_type_and_redaction(self):
        report = self.report()
        report.add_ai_error("SongEngine", RuntimeError("Bearer abc123 sk-secret AIzaXYZ"), code=429)
        html, data = self.saved(report)
        row = data["ai_errors"][0]
        self.assertEqual(row["type"], "RuntimeError")
        self.assertEqual(row["code"], 429)
        self.assertNotIn("sk-", row["error"])
        self.assertNotIn("Bearer", html.read_text(encoding="utf-8"))

    def test_ai_error_mapping_and_extra_fields(self):
        report = self.report()
        report.add_ai_error({"stage": "QA", "message": "Hata", "error_type": "timeout", "provider": "offline"})
        row = report.to_dict()["ai_errors"][0]
        self.assertEqual(row["error"], "Hata")
        self.assertEqual(row["error_type"], "timeout")

    def test_malformed_qa_fields_do_not_crash(self):
        report = self.report()
        report.qa_stats = '{"ok":"bad","total_tr":null}'
        report.qa_untranslated = [None, 4, {"score": "bad", "text": None}, "örnek"]
        report.qa_signs_missed = {"text": "işaret"}
        report.qa_verify_fail = [None, {"score": float("nan"), "en": 3}]
        html, data = self.saved(report)
        self.assertEqual(data["qa_stats"]["ok"], 0)
        self.assertEqual(data["qa_untranslated"][0]["score"], 0)
        self.assertEqual(data["qa_untranslated"][1]["text"], "örnek")
        self.assertIn("skor=0.00", html.read_text(encoding="utf-8"))

    def test_malformed_json_like_setters(self):
        report = self.report()
        report.set_qa_stats("not json")
        report.set_qa_untranslated("not json")
        report.set_qa_verify_fail(None)
        self.assertEqual(report.to_dict()["qa_stats"], {})
        self.assertEqual(report.to_dict()["qa_untranslated"][0]["text"], "not json")

    def test_malformed_style_breakdown(self):
        report = self.report()
        report.style_breakdown = {"Default": {"count": "3", "status": "translated"}, "Bad": ["bad"], "Skip": None}
        data = report.to_dict()
        self.assertEqual(data["style_breakdown"]["Default"], {"count": 3, "status": "translated"})
        self.assertEqual(data["style_breakdown"]["Bad"], {"count": 0, "status": ""})
        self.assertNotIn("Skip", data["style_breakdown"])

    def test_malformed_glossary_and_idioms(self):
        report = self.report()
        report.glossary_terms = "bad"
        report.glossary_terms_data = {"characters": "Tek", "items": None}
        report.idioms_found = {"deyim": 3}
        html, data = self.saved(report)
        self.assertEqual(data["glossary_terms"], 0)
        self.assertEqual(data["idioms_found"]["deyim"], "3")
        self.assertIn("deyim", html.read_text(encoding="utf-8"))

    def test_malformed_retry_quality_and_similarity(self):
        report = self.report()
        report.retries = [None, {"reason": None}, "hata"]
        report.quality_flags = [None, {"flag": None, "text": 4}]
        report.consecutive_sim_events = [None, {}, {"fixed": True, "tr_sim": "bad"}]
        html, data = self.saved(report)
        self.assertEqual(data["total_retries"], 0)
        self.assertEqual(data["sim_events"], 2)
        self.assertEqual(data["sim_fixed"], 1)
        self.assertIn("Retry Olayları", html.read_text(encoding="utf-8"))

    def test_zero_duration_and_zero_denominators(self):
        report = self.report()
        report.duration_sec = 0
        report.total_events = 0
        report.translated_lines = 0
        html, data = self.saved(report)
        self.assertEqual(data["duration_sec"], 0)
        self.assertIn("0.0s", html.read_text(encoding="utf-8"))
        self.assertEqual(report._pct(3, 0), "0%")

    def test_duration_invalid_values_are_safe(self):
        for value in (None, "bad", float("nan"), float("inf"), -3):
            with self.subTest(value=value):
                report = self.report()
                report.duration_sec = value
                self.assertEqual(report.to_dict()["duration_sec"], 0)

    def test_score_is_shared_by_json_and_html(self):
        report = self.report()
        report.add_retry("source", "reason", False)
        report.add_quality_flag("empty", "text")
        report.add_consecutive_sim("a", "b", 0.8, 0.7, False)
        report.add_cps_violation(2)
        report.add_color_lost(2)
        report.add_timing_overlap(2)
        html, data = self.saved(report)
        match = re.search(r'class="score-ring">(\d+)', html.read_text(encoding="utf-8"))
        self.assertEqual(int(match.group(1)), data["score"])
        self.assertEqual(data["score"], 60)

    def test_utf8_turkish_content(self):
        report = self.report("Çığ Bölüm.ass")
        report.set_ai_model("Türkçe Model")
        report.set_glossary("Şövalye", 2, {"characters": ["İpek", "Çağrı"]})
        html, data = self.saved(report)
        raw = html.read_bytes()
        self.assertIn("Türkçe Model".encode("utf-8"), raw)
        self.assertIn("Çığ Bölüm.ass", data["output_file"])
        self.assertEqual(data["glossary_terms_data"]["characters"], ["İpek", "Çağrı"])

    def test_html_escapes_dynamic_fields(self):
        report = self.report()
        report.set_ai_model("<script>alert(1)</script>")
        report.add_quality_flag("<b>flag</b>", "<img src=x>", "<svg>")
        report.set_style_breakdown({"<style>": (1, "<unsafe>")})
        html, _ = self.saved(report)
        text = html.read_text(encoding="utf-8")
        self.assertNotIn("<script>", text)
        self.assertNotIn("<img src=x>", text)
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("&lt;unsafe&gt;", text)

    def test_secrets_redacted_across_report_fields(self):
        report = self.report()
        report.set_ai_model("sk-model-secret")
        report.set_glossary("Bearer glossary-secret", 1, {"characters": ["AIzaGoogleSecret"]})
        report.add_retry("sk-retry", "Bearer retry-secret", False, "AIzaRetrySecret")
        report.add_quality_flag("sk-flag", "Bearer quality-secret", "AIzaQualitySecret")
        report.add_consecutive_sim("sk-prev", "AIzaCurrent", 0.5, 0.5, False)
        report.set_idioms({"sk-idiom": "Bearer idiom-secret"})
        report.set_qa_untranslated([{"text": "sk-qa", "score": 0.1}])
        report.set_qa_stats({"api_key": "plain-secret", "nested": {"Authorization": "Bearer nested-secret"}})
        html, data = self.saved(report)
        for value in (html.read_text(encoding="utf-8"), json.dumps(data, ensure_ascii=False)):
            for secret in ("sk-", "Bearer", "AIza", "plain-secret"):
                self.assertNotIn(secret, value)

    def test_secret_fields_are_redacted_without_known_prefix(self):
        data = reports.redact_secrets({"api_key": "plain", "nested": {"access_token": "abc", "safe": "ok"}})
        self.assertEqual(data["api_key"], "[REDACTED]")
        self.assertEqual(data["nested"]["access_token"], "[REDACTED]")
        self.assertEqual(data["nested"]["safe"], "ok")

    def test_secret_assignment_and_case_variants(self):
        value = "api_key=plain authorization: Bearer abc SK-ABC AIzaXYZ"
        safe = reports.redact_secrets(value)
        for secret in ("plain", "Bearer", "SK-", "AIza", "abc", "XYZ"):
            self.assertNotIn(secret, safe)

    def test_json_safe_for_nonfinite_and_cycles(self):
        report = self.report()
        cycle = {}; cycle["self"] = cycle
        report.qa_stats = {"nested": cycle, "nan": float("nan"), "inf": float("inf")}
        html, data = self.saved(report)
        self.assertEqual(data["qa_stats"]["nested"]["self"], "[circular]")
        self.assertIsNone(data["qa_stats"]["nan"])
        self.assertIsNone(data["qa_stats"]["inf"])
        self.assertTrue(html.is_file())

    def test_legacy_json_fields_remain(self):
        report = self.report()
        report.set_totals(10); report.add_cache_hit(2); report.add_translated(8); report.add_batch(2)
        report.set_dedup_saved(3); report.set_skipped_lines(1); report.set_sign_count(2)
        _, data = self.saved(report)
        for key in ("source_file", "output_file", "series_title", "mode", "generated_at", "duration_sec", "total_events", "cache_hits", "translated_lines", "batch_count", "dedup_saved", "skipped_lines", "sign_lines", "quality_flags", "score", "qa_stats"):
            self.assertIn(key, data)
        self.assertEqual(data["quality_flags"], 0)


class FakeTranslator:
    def __init__(self, response="Merhaba."):
        self.response = response
        self.calls = []

    def translate_subtitle_line(self, text, retries=3):
        self.calls.append((text, retries))
        if isinstance(self.response, BaseException):
            raise self.response
        return self.response(text) if callable(self.response) else self.response


def event(text, start=1000, style="Default", kind="Dialogue"):
    return SimpleNamespace(text=text, start=start, style=style, type=kind)


class QARescueTests(ReportTestCase):
    def setUp(self):
        super().setUp()
        for name, value in (("_load_pnouns", set()), ("_load_phrases", frozenset()),
                            ("_is_turkish_ev", False), ("_song_style_fn", False),
                            ("_rom_style_jp", False), ("_tgt_score", 0.0)):
            patcher = mock.patch.object(qa, name, return_value=value)
            patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(qa, "_classify_line", return_value=SimpleNamespace(action="translate"))
        patcher.start(); self.addCleanup(patcher.stop)
        patcher = mock.patch.object(qa.time, "sleep")
        patcher.start(); self.addCleanup(patcher.stop)

    def run_rescue(self, events, translator=None, report=None, prefs=None):
        return qa.run_qa_rescue_pass(events, "", translator, prefs or {}, str(self.root / "episode.ass"), report, verbose=False)

    def test_helper_strips_dot_prefix(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "1. Merhaba"), "Merhaba")

    def test_helper_strips_parenthesis_prefix(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "12) Merhaba"), "Merhaba")

    def test_helper_strips_whitespace(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "  \t3.  Merhaba"), "Merhaba")

    def test_helper_keeps_source_dot_prefix(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("1. Step", "1. Adım"), "1. Adım")

    def test_helper_keeps_source_parenthesis_prefix(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("2) Step", "2) Adım"), "2) Adım")

    def test_helper_keeps_source_number_even_if_translation_number_differs(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("1. Step", "2. Adım"), "2. Adım")

    def test_helper_preserves_tag_in_translation(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Test", r"{\fad(0,500)}1. Test"), r"{\fad(0,500)}Test")

    def test_helper_single_argument_preserves_tag(self):
        self.assertEqual(qa.strip_ai_numeric_prefix(r"{\fad(0,500)}1. Test"), r"{\fad(0,500)}Test")

    def test_helper_source_tag_visible_number_is_preserved(self):
        self.assertEqual(qa.strip_ai_numeric_prefix(r"{\fad(0,500)}1. Step", "1. Adım"), "1. Adım")

    def test_helper_does_not_strip_mid_sentence(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "Merhaba 1. dünya"), "Merhaba 1. dünya")

    def test_helper_does_not_strip_without_space(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "1.Merhaba"), "1.Merhaba")

    def test_helper_does_not_strip_decimal(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", "1.5 Merhaba"), "1.5 Merhaba")

    def test_helper_handles_nonstring(self):
        self.assertEqual(qa.strip_ai_numeric_prefix("Hello", None), "")

    def test_end_to_end_strips_ai_number(self):
        ev = event("Hello there.")
        translator = FakeTranslator("1. Merhaba.")
        result = self.run_rescue([ev], translator)
        self.assertEqual(ev.text, "Merhaba.")
        self.assertEqual(result["rescued"], 1)
        self.assertEqual(translator.calls, [("Hello there.", 3)])

    def test_end_to_end_preserves_source_number(self):
        ev = event("1. Step")
        self.run_rescue([ev], FakeTranslator("1. Adım"))
        self.assertEqual(ev.text, "1. Adım")

    def test_end_to_end_preserves_fade_tag(self):
        ev = event(r"{\fad(0,500)}Hello there.")
        self.run_rescue([ev], FakeTranslator("1. Merhaba."))
        self.assertEqual(ev.text, r"{\fad(0,500)}Merhaba.")

    def test_end_to_end_accepts_exact_echoed_fade_tag(self):
        ev = event(r"{\fad(0,500)}Hello there.")
        self.run_rescue([ev], FakeTranslator(r"{\fad(0,500)}1. Merhaba."))
        self.assertEqual(ev.text, r"{\fad(0,500)}Merhaba.")

    def test_end_to_end_accepts_number_before_echoed_tag(self):
        ev = event(r"{\fad(0,500)}Hello there.")
        self.run_rescue([ev], FakeTranslator(r"1. {\fad(0,500)}Merhaba."))
        self.assertEqual(ev.text, r"{\fad(0,500)}Merhaba.")

    def test_end_to_end_keeps_source_number_after_tag(self):
        ev = event(r"{\fad(0,500)}1. Step")
        self.run_rescue([ev], FakeTranslator("1. Adım"))
        self.assertEqual(ev.text, r"{\fad(0,500)}1. Adım")

    def test_dedup_restores_each_events_own_tag(self):
        events = [event(r"{\fad(0,500)}Hello there."), event(r"{\i1}Hello there.", 2000)]
        translator = FakeTranslator("1. Merhaba.")
        result = self.run_rescue(events, translator)
        self.assertEqual([ev.text for ev in events], [r"{\fad(0,500)}Merhaba.", r"{\i1}Merhaba."])
        self.assertEqual(len(translator.calls), 1)
        self.assertEqual(result["rescued"], 2)

    def test_inline_and_timed_controls_are_not_rescued(self):
        sources = [r"Hello{\i1}world", r"{\pos(1,2)}Hello", r"{\t(0,100,\i1)}Hello", r"{\k20}Hello"]
        for source in sources:
            with self.subTest(source=source):
                ev = event(source)
                translator = FakeTranslator("1. Merhaba")
                result = self.run_rescue([ev], translator)
                self.assertEqual(ev.text, source)
                self.assertEqual(result["total_checked"], 0)
                self.assertEqual(translator.calls, [])

    def test_model_invented_tag_is_rejected(self):
        ev = event("Hello there.")
        result = self.run_rescue([ev], FakeTranslator(r"{\pos(1,2)}Merhaba"))
        self.assertEqual(ev.text, "Hello there.")
        self.assertEqual(result["remaining"], 1)

    def test_model_newline_is_rejected(self):
        ev = event("Hello there.")
        result = self.run_rescue([ev], FakeTranslator("Merhaba\nDünya"))
        self.assertEqual(ev.text, "Hello there.")
        self.assertEqual(result["remaining"], 1)

    def test_model_secret_is_rejected(self):
        ev = event("Hello there.")
        result = self.run_rescue([ev], FakeTranslator("sk-secret"))
        self.assertEqual(ev.text, "Hello there.")
        self.assertEqual(result["remaining"], 1)

    def test_unchanged_empty_and_nonstring_remain(self):
        for response in ("Hello there.", "", None, 4):
            with self.subTest(response=response):
                ev = event("Hello there.")
                result = self.run_rescue([ev], FakeTranslator(response))
                self.assertEqual(ev.text, "Hello there.")
                self.assertEqual(result["remaining"], 1)

    def test_no_candidates_report_reason(self):
        report = self.report()
        result = self.run_rescue([], FakeTranslator(), report)
        self.assertEqual(result["remaining"], 0)
        self.assertIn("kurtarma gerekmedi", report.qa_rescue_stats["reason"])

    def test_missing_translator_counts_remaining(self):
        report = self.report()
        ev = event("Hello there.")
        result = self.run_rescue([ev], None, report)
        self.assertEqual(result["remaining"], 1)
        self.assertIn("Çevirmen yok", report.qa_rescue_stats["reason"])

    def test_save_output_true_remains_forbidden(self):
        with self.assertRaises(ValueError):
            qa.run_qa_rescue_pass([], "", None, {}, "", save_output=True)

    def test_provider_halt_propagates(self):
        with self.assertRaises(qa.ProviderHalt):
            self.run_rescue([event("Hello there.")], FakeTranslator(qa.ProviderHalt("halt")))

    def test_ordinary_exception_is_redacted_in_report(self):
        report = self.report()
        ev = event("Hello there.")
        result = self.run_rescue([ev], FakeTranslator(RuntimeError("Bearer secret sk-abc")), report)
        self.assertEqual(result["remaining"], 1)
        self.assertNotIn("Bearer", report.ai_errors[0]["error"])
        self.assertNotIn("sk-", report.ai_errors[0]["error"])

    def test_existing_journal_report_is_preferred(self):
        report = self.report()
        journal, _ = self.saved(report)
        legacy = self.root / "episode.report.html"
        legacy.write_text("legacy", encoding="utf-8")
        self.assertEqual(qa._qa_report_path(str(self.root / "episode.ass"), report), str(journal))

    def test_legacy_report_is_fallback(self):
        legacy = self.root / "episode.report.html"
        legacy.write_text("legacy", encoding="utf-8")
        self.assertEqual(qa._qa_report_path(str(self.root / "episode.ass")), str(legacy))

    def test_injection_repairs_malformed_json(self):
        report = self.report()
        html, _ = self.saved(report)
        html.with_suffix(".json").write_text("{bad json", encoding="utf-8")
        report.set_qa_stats({"ok": 3})
        qa._inject_qa_html(str(html), report)
        data = json.loads(html.with_suffix(".json").read_text(encoding="utf-8"))
        self.assertEqual(data["qa_stats"]["ok"], 3)
        self.assertIn("QA-Rescue", html.read_text(encoding="utf-8"))

    def test_injection_creates_missing_json(self):
        report = self.report()
        html, _ = self.saved(report)
        html.with_suffix(".json").unlink()
        qa._inject_qa_html(str(html), report)
        self.assertTrue(html.with_suffix(".json").is_file())

    def test_repeated_injection_has_one_qa_block(self):
        report = self.report()
        html, _ = self.saved(report)
        qa._inject_qa_html(str(html), report)
        qa._inject_qa_html(str(html), report)
        text = html.read_text(encoding="utf-8")
        self.assertEqual(text.count("<!-- POST-ÇEVİRİ KALİTE DOĞRULAMA (QA) -->"), 1)
        self.assertEqual(text.count("<!-- /QA -->"), 1)

    def test_injection_sanitizes_existing_json_and_html(self):
        report = self.report()
        html, _ = self.saved(report)
        html.write_text("<html><body>Bearer old sk-old AIzaOld</body></html>", encoding="utf-8")
        html.with_suffix(".json").write_text(json.dumps({"old": "sk-old", "nested": {"token": "plain"}}), encoding="utf-8")
        qa._inject_qa_html(str(html), report)
        for value in (html.read_text(encoding="utf-8"), html.with_suffix(".json").read_text(encoding="utf-8")):
            for secret in ("Bearer", "sk-", "AIza", "plain"):
                self.assertNotIn(secret, value)

    def test_standalone_writes_journal_and_legacy_compatibility(self):
        subtitle = self.root / "Different Show - S01E01.tr.ass"
        shutil.copyfile(ROOT / "tests" / "fixtures" / "qa_smoke.ass", subtitle)
        env = dict(os.environ, NEXUS_USER_DIR=str(self.root / "user data"), NEXUS_TELEMETRY="0")
        result = subprocess.run([sys.executable, str(ROOT / "ass_qa_checker.py"), str(subtitle)],
                                cwd=self.root, env=env, capture_output=True, text=True,
                                encoding="utf-8", timeout=60, check=False)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        journal = self.root / JOURNAL / "Different Show - S01E01.tr.report.html"
        legacy = self.root / "Different Show - S01E01.tr.report.html"
        self.assertTrue(journal.is_file())
        self.assertTrue(legacy.is_file())
        self.assertTrue(journal.with_suffix(".json").is_file())
        self.assertTrue(legacy.with_suffix(".json").is_file())


if __name__ == "__main__":
    unittest.main()
