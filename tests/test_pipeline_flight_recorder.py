"""Offline stdlib-only regression tests for the isolated flight recorder."""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

_MODULE_PATH = Path(__file__).resolve().parents[1] / "processor" / "pipeline_flight_recorder.py"
_SPEC = importlib.util.spec_from_file_location("_isolated_pipeline_flight_recorder", _MODULE_PATH)
_RECORDER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_RECORDER)
STAGE_ORDER = _RECORDER.STAGE_ORDER
PipelineFlightRecorder = _RECORDER.PipelineFlightRecorder
redact_secrets = _RECORDER.redact_secrets


def make_recorder(source="episode.ass", output="translated.ass"):
    return PipelineFlightRecorder(source, output, model="test-model", provider="offline")


class StageRecordingTests(unittest.TestCase):
    def test_all_standard_stages_are_reported_in_declared_order(self):
        recorder = make_recorder()
        for stage in STAGE_ORDER:
            recorder.record_stage(stage, "ok", "aşama bitti", duration_ms=1.25)
        data = recorder.to_dict()
        self.assertEqual([item["stage"] for item in data["stages"]], list(STAGE_ORDER))
        self.assertEqual([item["duration_ms"] for item in data["timeline"]], [1.25] * len(STAGE_ORDER))

    def test_stage_duration_is_kept(self):
        recorder = make_recorder()
        recorder.record_stage("main_translation", "ok", "çeviri", duration_ms=125.5)
        self.assertEqual(recorder.to_dict()["stages"][0]["records"][0]["duration_ms"], 125.5)

    def test_stage_summary_metrics_are_json_safe(self):
        recorder = make_recorder()
        recorder.record_stage("media_id", "ok", "bulundu", metrics={"matches": 3, "name": "Kızıl"})
        self.assertEqual(recorder.to_dict()["timeline"][0]["metrics"]["matches"], 3)
        self.assertEqual(recorder.to_dict()["timeline"][0]["metrics"]["name"], "Kızıl")

    def test_repeated_stage_records_aggregate_count_and_duration(self):
        recorder = make_recorder()
        recorder.record_stage("rescue", "retry", "bir", duration_ms=10)
        recorder.record_stage("rescue", "ok", "iki", duration_ms=15)
        stage = recorder.to_dict()["stages"][0]
        self.assertEqual(stage["count"], 2)
        self.assertEqual(stage["duration_ms_total"], 25)
        self.assertEqual(stage["status_counts"], {"retry": 1, "ok": 1})

    def test_unknown_stage_follows_standard_stages(self):
        recorder = make_recorder()
        recorder.record_stage("custom_stage", "ok", "özel")
        recorder.record_stage("media_id", "ok", "bilgi")
        self.assertEqual([s["stage"] for s in recorder.to_dict()["stages"]], ["media_id", "custom_stage"])

    def test_stage_metrics_none_becomes_empty_mapping(self):
        recorder = make_recorder()
        recorder.record_stage("media_id", "ok", "tamam", metrics=None)
        self.assertEqual(recorder.to_dict()["timeline"][0]["metrics"], {})

    def test_stage_empty_fields_are_tolerated(self):
        recorder = make_recorder()
        recorder.record_stage(None, None, None)
        self.assertEqual(recorder.to_dict()["stages"][0]["stage"], "unknown")

    def test_stage_timestamp_is_utc_iso_string(self):
        recorder = make_recorder()
        recorder.record_stage("save_output", "ok", "yazıldı")
        stamp = recorder.to_dict()["timeline"][0]["timestamp"]
        self.assertTrue(stamp.endswith("Z"))
        self.assertIn("T", stamp)

    def test_stage_elapsed_time_is_nonnegative(self):
        recorder = make_recorder()
        recorder.record_stage("save_output", "ok", "yazıldı")
        self.assertGreaterEqual(recorder.to_dict()["timeline"][0]["elapsed_ms"], 0)

    def test_stage_status_counts_are_independent(self):
        recorder = make_recorder()
        recorder.record_stage("save_output", "ok", "a")
        recorder.record_stage("save_output", "error", "b")
        self.assertEqual(recorder.to_dict()["stages"][0]["status_counts"], {"ok": 1, "error": 1})

    def test_stage_order_is_exposed(self):
        self.assertEqual(make_recorder().to_dict()["stage_order"], list(STAGE_ORDER))

    def test_empty_recorder_has_no_stages(self):
        self.assertEqual(make_recorder().to_dict()["stages"], [])

    def test_final_stats_are_recorded(self):
        data = make_recorder().finalize(True, final_stats={"translated": 5})
        self.assertEqual(data["final_stats"]["translated"], 5)

    def test_finalization_sets_success_and_timestamp(self):
        data = make_recorder().finalize(True)
        self.assertTrue(data["success"])
        self.assertTrue(data["finalized_at"].endswith("Z"))

    def test_finalization_is_idempotent_for_success_flag(self):
        recorder = make_recorder()
        recorder.finalize(True)
        data = recorder.finalize(False)
        self.assertTrue(data["success"])


class AICallTests(unittest.TestCase):
    def test_ai_call_success_200_is_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 4, 100, "200 OK")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["successful_calls"], 1)

    def test_ai_call_success_word_is_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 1, 10, "success")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["successful_calls"], 1)

    def test_readtimeout_is_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 1, 500, "error", error="ReadTimeout")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["timeouts"], 1)

    def test_http_402_is_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 1, 5, "402_quota")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["http_402"], 1)

    def test_http_429_is_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 1, 5, "429 rate limit")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["http_429"], 1)

    def test_retry_attempts_and_retry_calls_are_counted(self):
        recorder = make_recorder()
        recorder.record_ai_call("rescue", 2, 3, 80, "200 OK", retry_attempt=2)
        stats = recorder.to_dict()["ai_call_stats"]
        self.assertEqual(stats["retry_calls"], 1)
        self.assertEqual(stats["retry_attempts"], 2)

    def test_average_duration_is_computed(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 1, 100, "200")
        recorder.record_ai_call("main_translation", 1, 1, 300, "200")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["average_duration_ms"], 200)

    def test_call_count_and_total_duration_are_computed(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 2, 25, "200")
        recorder.record_ai_call("song_engine", 1, 1, 35, "500")
        stats = recorder.to_dict()["ai_call_stats"]
        self.assertEqual(stats["total_calls"], 2)
        self.assertEqual(stats["total_duration_ms"], 60)
        self.assertEqual(stats["failed_calls"], 1)

    def test_prompt_tokens_and_line_counts_are_summed(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 0, 5, 2, "200", prompt_tokens=70)
        recorder.record_ai_call("song_engine", 1, 2, 3, "200", prompt_tokens=30)
        stats = recorder.to_dict()["ai_call_stats"]
        self.assertEqual(stats["prompt_tokens"], 100)
        self.assertEqual(stats["total_lines"], 7)

    def test_ai_call_error_is_added_to_error_list(self):
        recorder = make_recorder()
        recorder.record_ai_call("rescue", 0, 1, 5, "error", error="provider unavailable")
        self.assertEqual(recorder.to_dict()["errors"][0]["message"], "provider unavailable")

    def test_ai_call_model_defaults_to_recorder_model(self):
        recorder = make_recorder()
        recorder.record_ai_call("phase", 0, 1, 1, "200")
        self.assertEqual(recorder.to_dict()["ai_calls"][0]["model"], "test-model")

    def test_negative_retry_and_token_values_clamp_to_zero(self):
        recorder = make_recorder()
        recorder.record_ai_call("phase", 0, 1, 1, "200", retry_attempt=-5, prompt_tokens=-4)
        call = recorder.to_dict()["ai_calls"][0]
        self.assertEqual(call["retry_attempt"], 0)
        self.assertEqual(call["prompt_tokens"], 0)

    def test_unsuccessful_status_is_not_misclassified_as_success(self):
        recorder = make_recorder()
        recorder.record_ai_call("phase", 0, 1, 1, "unsuccessful")
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["successful_calls"], 0)


class LineEventTests(unittest.TestCase):
    def test_line_reason_distribution_is_aggregated(self):
        recorder = make_recorder()
        recorder.record_line_event("qa_rescue", 3, "Signs", "qa_rescue_caught", "rescued")
        recorder.record_line_event("qa_rescue", 4, "Signs", "qa_rescue_caught", "rescued")
        self.assertEqual(recorder.to_dict()["line_reason_distribution"]["qa_rescue_caught"], 2)

    def test_multiple_line_reasons_are_distinct(self):
        recorder = make_recorder()
        recorder.record_line_event("safety_check", 1, "Main", "safety_reverted", "reverted")
        recorder.record_line_event("song_engine", 2, "OP", "song_engine_timeout", "fallback")
        self.assertEqual(recorder.to_dict()["line_reason_distribution"], {
            "safety_reverted": 1, "song_engine_timeout": 1,
        })

    def test_line_outcome_counts_are_aggregated_per_stage(self):
        recorder = make_recorder()
        recorder.record_line_event("rescue", 1, "Main", "provider_error", "restored")
        recorder.record_line_event("rescue", 2, "Main", "provider_error", "restored")
        self.assertEqual(recorder.to_dict()["stages"][0]["outcome_counts"]["restored"], 2)

    def test_line_event_preserves_style_and_line_index(self):
        recorder = make_recorder()
        recorder.record_line_event("song_engine", 17, "OP_Main", "song_reserved", "translated")
        row = recorder.to_dict()["line_events"][0]
        self.assertEqual((row["line_index"], row["style"]), (17, "OP_Main"))

    def test_before_and_after_snippets_are_kept(self):
        recorder = make_recorder()
        recorder.record_line_event("safety_check", 2, "Default", "changed", "reverted", before_snippet="old", after_snippet="new")
        row = recorder.to_dict()["line_events"][0]
        self.assertEqual((row["before_snippet"], row["after_snippet"]), ("old", "new"))

    def test_line_events_have_maximum_500_details(self):
        recorder = make_recorder()
        for index in range(510):
            recorder.record_line_event("safety_check", index, "Default", "reason", "outcome")
        data = recorder.to_dict()
        self.assertEqual(len(data["line_events"]), 500)
        self.assertEqual(data["stages"][0]["line_event_count"], 510)
        self.assertEqual(data["line_event_counts"]["safety_check"]["count"], 510)

    def test_line_events_over_limit_still_increment_reason_counts(self):
        recorder = make_recorder()
        for index in range(503):
            recorder.record_line_event("safety_check", index, "Default", "safety_reverted", "reverted")
        self.assertEqual(recorder.to_dict()["line_reason_distribution"]["safety_reverted"], 503)

    def test_line_event_none_values_do_not_crash(self):
        recorder = make_recorder()
        recorder.record_line_event(None, None, None, None, None)
        self.assertEqual(len(recorder.to_dict()["line_events"]), 1)

    def test_line_event_large_snippet_is_bounded(self):
        recorder = make_recorder()
        recorder.record_line_event("rescue", 0, "Main", "reason", "outcome", before_snippet="x" * 5000)
        self.assertLessEqual(len(recorder.to_dict()["line_events"][0]["before_snippet"]), 400)


class RedactionTests(unittest.TestCase):
    def test_redaction_keeps_nonsecret_diagnostic(self):
        safe = "ReadTimeout on line 12, style Signs; retry in 2 seconds"
        self.assertEqual(redact_secrets(safe), safe)

    def test_header_name_is_retained_but_value_is_masked(self):
        cleaned = redact_secrets("x-api-key: abcd123456789")
        self.assertIn("x-api-key:", cleaned)
        self.assertNotIn("abcd123456789", cleaned)

    def test_authorization_bearer_value_is_fully_masked(self):
        cleaned = redact_secrets("Authorization: Bearer secret_token_12345")
        self.assertNotIn("secret_token_12345", cleaned)
        self.assertNotIn("Bearer secret", cleaned)

    def test_redaction_is_case_insensitive_for_header_names(self):
        self.assertNotIn("hiddenvalue123", redact_secrets("AUTHORIZATION=hiddenvalue123"))

    def test_none_redaction_is_safe(self):
        self.assertEqual(redact_secrets(None), "")

    def test_non_ascii_diagnostic_survives_redaction(self):
        self.assertIn("İstanbul çevirisi tamamlandı", redact_secrets("İstanbul çevirisi tamamlandı"))

    def test_token_does_not_leak_to_json_or_markdown(self):
        token = "sk-" + "or-v1-" + "0123456789abcdef0123456789"
        recorder = make_recorder()
        recorder.record_warning("main_translation", "provider returned " + token)
        recorder.record_line_event("main_translation", 1, "Default", "failed", "kept", before_snippet=token)
        recorder.finalize(False, final_stats={"debug": token})
        self.assertNotIn(token, json.dumps(recorder.to_dict(), ensure_ascii=False))
        self.assertNotIn(token, recorder.to_markdown())


# Each token format gets an independent unittest result, including the requested
# OpenAI-compatible, Google, OAuth, GitHub and generic bearer cases.
def _redaction_case(label, token):
    def test(self):
        self.assertNotIn(token, redact_secrets("diagnostic: " + token))
        self.assertIn("***REDACTED***", redact_secrets("diagnostic: " + token))
    test.__name__ = "test_redacts_" + label
    return test


for _label, _token in (
    ("sk_openai", "sk-" + "abcdefghijklmnop"),
    ("sk_openrouter", "sk-" + "or-v1-" + "0123456789abcdef"),
    ("google_ai", "AIza" + "SyA1234567890123456789012345678901234"),
    ("oauth_ya29", "ya29." + "a0AfH6SMA-0123456789abcdef"),
    ("github_personal", "ghp_" + "1234567890abcdefghijklmnopqrstuv"),
    ("github_fine_grained", "github_pat_" + "1234567890abcdefghijklmnop"),
    ("bearer", "Bearer abcdef0123456789"),
    ("api_header", "x-api-key: abcdef0123456789"),
    ("authorization_header", "Authorization: Bearer abcdef0123456789"),
    ("oauth_access", "ya29.0123456789abcdef"),
    ("short_openai_style", "sk-test-token"),
    ("literal_google_ellipsis", "AIza..."),
    ("literal_github_ellipsis", "ghp_..."),
    ("lowercase_bearer", "bearer token123456789"),
):
    setattr(RedactionTests, "test_secret_" + _label, _redaction_case(_label, _token))


class BundleTests(unittest.TestCase):
    def test_resolve_journal_dir_creates_child_of_output_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "translated.ass"
            journal = PipelineFlightRecorder.resolve_journal_dir(str(output))
            self.assertEqual(journal, Path(tmp).resolve() / "Günlük Kayıtları")
            self.assertTrue(journal.is_dir())

    def test_resolve_journal_dir_accepts_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = PipelineFlightRecorder.resolve_journal_dir(tmp)
            self.assertEqual(journal.parent, Path(tmp).resolve())

    def test_custom_folder_name_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = PipelineFlightRecorder.resolve_journal_dir(str(Path(tmp) / "out.srt"), "Kayıtlar")
            self.assertEqual(journal.name, "Kayıtlar")

    def test_folder_name_traversal_is_reduced_to_child_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            journal = PipelineFlightRecorder.resolve_journal_dir(str(Path(tmp) / "out.srt"), "../../safe")
            self.assertEqual(journal.parent, Path(tmp).resolve())

    def test_save_bundle_writes_json_and_markdown_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = make_recorder()
            recorder.record_stage("save_output", "ok", "çıktı yazıldı")
            paths = recorder.save_bundle(str(Path(tmp) / "dizi.srt"))
            self.assertTrue(Path(paths["json"]).is_file())
            self.assertTrue(Path(paths["markdown"]).is_file())

    def test_bundle_names_use_output_stem(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_recorder().save_bundle(str(Path(tmp) / "episode 03.ass"))
            self.assertTrue(paths["json"].endswith("episode 03.flight_log.json"))
            self.assertTrue(paths["markdown"].endswith("episode 03.flight_log.md"))

    def test_json_bundle_is_valid_utf8_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_recorder().save_bundle(str(Path(tmp) / "çeviri.ass"))
            with open(paths["json"], encoding="utf-8") as stream:
                data = json.load(stream)
            self.assertEqual(data["source_file"], "episode.ass")

    def test_markdown_bundle_contains_turkish_headings(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_recorder().save_bundle(str(Path(tmp) / "çeviri.ass"))
            content = Path(paths["markdown"]).read_text(encoding="utf-8")
            self.assertIn("NEXUS Uçtan Uca Çeviri Günlüğü", content)
            self.assertIn("Özet Tablo", content)
            self.assertIn("Uyarılar ve Hatalar", content)

    def test_bundle_contains_line_reason_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = make_recorder()
            recorder.record_line_event("qa_rescue", 1, "Signs", "qa_rescue_caught", "rescued")
            paths = recorder.save_bundle(str(Path(tmp) / "out.ass"))
            self.assertIn("qa_rescue_caught", Path(paths["markdown"]).read_text(encoding="utf-8"))

    def test_markdown_ai_timeline_shows_batch_duration_and_error(self):
        recorder = make_recorder()
        recorder.record_ai_call("main_translation", 4, 7, 88, "ReadTimeout", error="ReadTimeout", retry_attempt=1)
        markdown = recorder.to_markdown()
        self.assertIn("batch 4", markdown)
        self.assertIn("7 satır", markdown)
        self.assertIn("ReadTimeout", markdown)
        self.assertIn("88.0 ms", markdown)

    def test_atomic_write_leaves_no_temporary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = make_recorder().save_bundle(str(Path(tmp) / "out.ass"))
            files = list(Path(paths["json"]).parent.iterdir())
            self.assertEqual({item.suffix for item in files}, {".json", ".md"})

    def test_write_failure_returns_shape_without_raising(self):
        recorder = make_recorder()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(_RECORDER.os, "replace", side_effect=OSError("no space")):
                result = recorder.save_bundle(str(Path(tmp) / "out.ass"))
        self.assertEqual(result, {"json": "", "markdown": ""})

    def test_journal_json_and_markdown_both_redact_secrets(self):
        token = "ghp_" + "1234567890abcdefghijklmnopqrstuv"
        recorder = make_recorder()
        recorder.record_error("main_translation", "provider failed: " + token)
        with tempfile.TemporaryDirectory() as tmp:
            paths = recorder.save_bundle(str(Path(tmp) / "result.ass"))
            self.assertNotIn(token, Path(paths["json"]).read_text(encoding="utf-8"))
            self.assertNotIn(token, Path(paths["markdown"]).read_text(encoding="utf-8"))

    def test_repeat_save_replaces_existing_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = make_recorder()
            path = Path(recorder.save_bundle(str(Path(tmp) / "out.ass"))["json"])
            recorder.record_stage("save_output", "ok", "second")
            recorder.save_bundle(str(Path(tmp) / "out.ass"))
            self.assertEqual(len(json.loads(path.read_text(encoding="utf-8"))["timeline"]), 1)


class PipelineWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main_source = (Path(__file__).resolve().parents[1] / "processor" / "pipeline" / "main.py").read_text(encoding="utf-8")

    def test_main_pipeline_initializes_recorder(self):
        self.assertIn("_PipelineFlightRecorder(", self.main_source)

    def test_all_thirteen_stages_are_scheduled(self):
        self.assertIn("for _stage_name in _FLIGHT_STAGE_ORDER", self.main_source)
        for stage_name in STAGE_ORDER:
            with self.subTest(stage=stage_name):
                self.assertIn(f"'{stage_name}'", self.main_source)

    def test_outline_stage_records_applied_style_values(self):
        self.assertIn("'outline_fix'", self.main_source)
        self.assertIn("'outline': _outline_values.get('outline')", self.main_source)

    def test_termbase_stage_records_both_counts(self):
        self.assertIn("'prescan_active_terms': _flight_active_term_count", self.main_source)
        self.assertIn("'termbase_translated_terms': _flight_tb_term_count", self.main_source)

    def test_dedup_and_framecollapse_stage_records_counts(self):
        self.assertIn("'dedup_skipped_duplicates': _dedup_saved", self.main_source)
        self.assertIn("'unique_lines': len(_unique_events)", self.main_source)
        self.assertIn("'frame_collapse_groups': _frame_collapse_groups", self.main_source)

    def test_main_batches_are_timed_and_wrapped(self):
        self.assertIn("_flight_translate_batch, texts_to_translate", self.main_source)
        self.assertIn("'total_batches': _flight_batch_indexes.get('main_translation', 0)", self.main_source)
        self.assertIn("'translated_lines': stats_translated", self.main_source)

    def test_retry_calls_are_marked(self):
        self.assertIn("retry_attempt=1", self.main_source)

    def test_song_batch_adapter_is_installed(self):
        self.assertIn("def _song_tr_adapter", self.main_source)
        self.assertIn("'song_engine', lines", self.main_source)

    def test_rescue_and_safety_line_events_are_bound(self):
        self.assertIn("'still_english'", self.main_source)
        self.assertIn("'control_spans_changed', 'reverted_to_source'", self.main_source)

    def test_qa_line_events_have_rescued_and_rejected_outcomes(self):
        self.assertIn("'untranslated_in_main_or_song', _qa_outcome", self.main_source)
        self.assertIn("_qa_outcome = 'rescued'", self.main_source)
        self.assertIn("_qa_outcome = 'rejected'", self.main_source)

    def test_validator_stage_records_cps_and_overlaps(self):
        self.assertIn("'cps_warnings': _validator_warn_count", self.main_source)
        self.assertIn("'timing_overlaps': _timing_overlap_count", self.main_source)

    def test_output_saves_finalize_journal(self):
        self.assertIn("_flight.save_bundle(output_path or filepath)", self.main_source)
        self.assertIn("_flight.finalize(success=False", self.main_source)

    def test_general_exception_captures_type_and_message(self):
        self.assertIn("_flight.record_error(\"pipeline\", f\"{type(e).__name__}: {e}\")", self.main_source)


class RobustnessAndThreadSafetyTests(unittest.TestCase):
    def test_parallel_stage_writes_are_not_lost(self):
        recorder = make_recorder()
        threads = [threading.Thread(target=lambda n=n: recorder.record_stage("main_translation", "ok", str(n))) for n in range(12)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(recorder.to_dict()["stages"][0]["count"], 12)

    def test_parallel_line_writes_preserve_exact_total(self):
        recorder = make_recorder()
        threads = [threading.Thread(target=lambda n=n: recorder.record_line_event("rescue", n, "Main", "caught", "rescued")) for n in range(24)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        data = recorder.to_dict()
        self.assertEqual(data["line_event_counts"]["rescue"]["count"], 24)
        self.assertEqual(len(data["line_events"]), 24)

    def test_parallel_ai_calls_are_not_lost(self):
        recorder = make_recorder()
        threads = [threading.Thread(target=lambda n=n: recorder.record_ai_call("phase", n, 1, n, "200")) for n in range(30)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertEqual(recorder.to_dict()["ai_call_stats"]["total_calls"], 30)

    def test_none_and_unusual_constructor_values_are_safe(self):
        recorder = PipelineFlightRecorder(None, None, None, None)
        self.assertEqual(recorder.to_dict()["source_file"], "")

    def test_none_record_values_are_safe(self):
        recorder = make_recorder()
        recorder.record_ai_call(None, None, None, None, None, model=None, error=None, retry_attempt=None, prompt_tokens=None)
        recorder.record_warning(None, None)
        recorder.record_error(None, None)
        self.assertEqual(len(recorder.to_dict()["ai_calls"]), 1)
        self.assertEqual(len(recorder.to_dict()["warnings"]), 1)
        self.assertEqual(len(recorder.to_dict()["errors"]), 1)

    def test_non_ascii_and_very_long_values_are_safe(self):
        recorder = make_recorder()
        recorder.record_stage("main_translation", "ok", "İ" * 30000, metrics={"x": "ğ" * 30000})
        data = recorder.to_dict()
        self.assertLessEqual(len(data["timeline"][0]["summary"]), 12000)
        self.assertIn("İ", data["timeline"][0]["summary"])

    def test_invalid_numeric_values_fall_back_safely(self):
        recorder = make_recorder()
        recorder.record_stage("media_id", "ok", "done", duration_ms="not-a-number")
        recorder.record_ai_call("phase", "bad", "many", "NaN", "200", retry_attempt="bad")
        json.dumps(recorder.to_dict(), ensure_ascii=False)

    def test_cyclic_metrics_do_not_crash(self):
        metrics = {}
        metrics["self"] = metrics
        recorder = make_recorder()
        recorder.record_stage("media_id", "ok", "cycle", metrics=metrics)
        self.assertIsInstance(recorder.to_dict()["timeline"][0]["metrics"], dict)

    def test_unprintable_object_does_not_crash(self):
        class Broken:
            def __str__(self):
                raise RuntimeError("cannot stringify")
        recorder = make_recorder()
        recorder.record_error("main_translation", Broken())
        self.assertEqual(len(recorder.to_dict()["errors"]), 1)

    def test_non_dict_final_stats_are_tolerated(self):
        data = make_recorder().finalize(True, final_stats=["ok", None])
        self.assertEqual(data["final_stats"], ["ok", None])

    def test_to_markdown_is_nonempty_for_empty_recorder(self):
        self.assertIn("# NEXUS", make_recorder().to_markdown())

    def test_to_dict_can_be_serialized_with_non_ascii(self):
        recorder = make_recorder("İstanbul.ass")
        encoded = json.dumps(recorder.to_dict(), ensure_ascii=False)
        self.assertIn("İstanbul.ass", encoded)


if __name__ == "__main__":
    unittest.main()
