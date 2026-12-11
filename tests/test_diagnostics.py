"""Offline privacy, retention, worker and installed-path diagnostic checks."""
from __future__ import annotations

import asyncio
import io
import json
import logging
from contextlib import redirect_stdout
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import nexus_diagnostics as journal

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "Sadece Çeviri" / "ng_app.py"


def all_events(root: Path) -> list[dict]:
    records = []
    for path in (root / "diagnostics").glob("nexus-*.jsonl*"):
        for line in path.read_text(encoding="utf-8").splitlines():
            records.append(json.loads(line))
    return records


class DiagnosticPrivacyTests(unittest.TestCase):
    def test_record_is_closed_schema_and_does_not_persist_messages_or_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recorder = journal.DiagnosticRecorder("ui", root=root)
            try:
                secret = "PRIVATE-SUBTITLE-SENTENCE-ALPHA"
                key = "PRIVATE-API-TOKEN-BETA"
                try:
                    raise RuntimeError(f"{secret} {key} C:\\People\\SecretEpisode.ass")
                except RuntimeError as exc:
                    recorder.record("worker_launch_failed", worker="manual", stage="translation",
                                    run_id="a1b2c3d4e5f6", exc=exc)
                recorder.record("provider_error", worker="manual", stage="media_id",
                                provider="openrouter", error_type=f"Bad.{key}",
                                status=429, qa_errors=12, qa_warnings=3, failed_files=2,
                                run_id=key, logger_name=f"{key}.more")
                with self.assertRaises(TypeError):
                    recorder.record("worker_error", message=secret)
                recorder.record("arbitrary-event-" + secret, stage="bad-" + secret,
                                provider=key, worker=key)
                recorder.record("worker_failed", worker="manual", returncode=1,
                                error_type="CatalogError")
            finally:
                recorder.close()
            disk = "".join(p.read_text(encoding="utf-8") for p in journal.logs_dir(root).iterdir())
            for forbidden in (secret, key, "C:\\People", "SecretEpisode.ass", "Bad."):
                self.assertNotIn(forbidden, disk)
            events = all_events(root)
            self.assertEqual(events[0]["error_type"], "RuntimeError")
            self.assertEqual(events[0]["run"], "a1b2c3d4e5f6")
            self.assertEqual(events[0]["level"], "ERROR")
            self.assertEqual(events[1]["error_type"], "OtherError")
            self.assertEqual(events[1]["run"], "unknown")
            self.assertEqual(events[1]["logger"], "other")
            self.assertEqual(events[1]["qa_errors"], 12)
            self.assertEqual(events[-2]["event"], "worker_error")
            self.assertEqual(events[-2]["stage"], "other")
            self.assertEqual(events[-1]["error_type"], "CatalogError")

    def test_stream_ingestion_of_forged_traceback_never_writes_raw_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recorder = journal.DiagnosticRecorder("ui", root=root)
            try:
                stream = journal.WorkerStream("manual", "0123456789ab", recorder=recorder)
                for line in (
                    "Traceback (most recent call last):",
                    '  File "C:\\Users\\Alice\\PRIVATE-EPISODE.ass", line 2, in leaked_name',
                    '  File "D:\\build\\Sadece Çeviri\\manual_translator.py", line 1203, in private_key_name',
                    "    api_key = 'PRIVATE-API-TOKEN-BETA'",
                    "requests.exceptions.ReadTimeout: PRIVATE-SUBTITLE-SENTENCE-ALPHA",
                    "[HATA] PRIVATE-SUBTITLE-SENTENCE-ALPHA",
                ):
                    stream.feed(line)
                stream.finish()
            finally:
                recorder.close()
            disk = recorder.path.read_text(encoding="utf-8")
            for secret in ("PRIVATE-", "Alice", "private_key_name", "leaked_name", "D:\\build"):
                self.assertNotIn(secret, disk)
            events = all_events(root)
            self.assertEqual(events[0]["event"], "worker_traceback")
            self.assertEqual(events[0]["error_type"], "ReadTimeout")
            self.assertEqual(events[0]["frames"][0]["module"], "external")
            self.assertEqual(events[0]["frames"][1], {"module": "manual_translator", "line": 1203})
            self.assertEqual(events[1]["event"], "worker_error")
            self.assertIn("at=manual_translator:1203", journal.display_event(events[0]))

    def test_viewer_ignores_untrusted_jsonl_fields_and_filters_levels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recorder = journal.DiagnosticRecorder("qa", root=root)
            try:
                recorder.record("worker_started", worker="qa")
                recorder.record("worker_failed", worker="qa", returncode=1)
            finally:
                recorder.close()
            events = journal.recent_events(root=root, min_level="ERROR")
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["event"], "worker_failed")
            unsafe = dict(events[0], role=["PRIVATE-SUBTITLE-SENTENCE-ALPHA"],
                          worker={"key": "PRIVATE-API-TOKEN-BETA"},
                          event="PRIVATE-SUBTITLE-SENTENCE-ALPHA",
                          frames=[{"module": "PRIVATE-API-TOKEN-BETA", "line": 2}],
                          extra="PRIVATE-SUBTITLE-SENTENCE-ALPHA")
            text = journal.display_event(unsafe)
            self.assertNotIn("PRIVATE-", text)
            self.assertIn("returncode=1", text)

    def test_logging_handler_and_provider_exception_keep_only_safe_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            recorder = journal.DiagnosticRecorder("manual", root=Path(tmp))
            try:
                with mock.patch.object(journal, "_active", recorder):
                    try:
                        raise TimeoutError("PRIVATE-API-TOKEN-BETA /private/subtitle.ass")
                    except TimeoutError as exc:
                        journal.record_provider_exception(exc, stage="media_id", provider="antigravity")
                        item = logging.LogRecord("nicegui.private_subtitle", logging.ERROR,
                                                 "/private/subtitle.ass", 11,
                                                 "PRIVATE-API-TOKEN-BETA", (), (type(exc), exc, exc.__traceback__))
                        journal._SafeLoggingHandler().emit(item)
            finally:
                recorder.close()
            text = recorder.path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE-", text)
            self.assertNotIn("/private/subtitle", text)
            events = all_events(Path(tmp))
            self.assertEqual([e["event"] for e in events], ["provider_timeout", "logging_error"])
            self.assertEqual([e["error_type"] for e in events], ["TimeoutError", "TimeoutError"])
            self.assertEqual(events[1]["logger"], "nicegui")


class DiagnosticRetentionTests(unittest.TestCase):
    def test_unwritable_data_root_never_prevents_app_startup(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_root = Path(tmp) / "not-a-folder"
            bad_root.write_text("busy", encoding="utf-8")
            with mock.patch.object(journal, "_active", None), \
                 mock.patch.object(journal, "_install_pid", None):
                self.assertFalse(journal.configure_diagnostics("ui", root=bad_root))
                self.assertFalse(journal.diagnostics_enabled())
                journal.record("worker_error", worker="qa")  # safe no-op

    def test_each_process_rotates_and_recent_reader_covers_rotated_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            recorder = journal.DiagnosticRecorder("manual", root=root, max_bytes=380, backup_count=2)
            try:
                for _ in range(50):
                    recorder.record("worker_error", worker="manual", stage="translation",
                                    error_type="ValueError")
            finally:
                recorder.close()
            files = list(journal.logs_dir(root).glob("nexus-*.jsonl*"))
            self.assertEqual(len(files), 3)
            self.assertTrue(all(p.stat().st_size <= 380 for p in files))
            self.assertGreaterEqual(len(journal.recent_events(root=root, limit=20)), 2)
            if os.name != "nt":
                self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in files))
                self.assertEqual(journal.logs_dir(root).stat().st_mode & 0o077, 0)

    def test_pruning_limits_age_and_count_but_keeps_active_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = journal.logs_dir(root)
            directory.mkdir()
            old = time.time() - (journal.MAX_AGE_DAYS + 1) * 86400
            paths = []
            for i in range(journal.MAX_LOG_FILES + 10):
                path = directory / f"nexus-qa-20260101T000000Z-{10_000 + i}-cafebabe.jsonl"
                path.write_text("{}\n", encoding="utf-8")
                os.utime(path, (old + i, old + i))
                paths.append(path)
            keep = paths[0]
            with mock.patch.object(journal, "_process_alive", return_value=False):
                journal.prune_logs(directory, keep=keep)
            self.assertTrue(keep.exists())
            self.assertEqual(list(directory.glob("nexus-*.jsonl*")), [keep])
            active = paths[1]
            active.write_text("{}\n", encoding="utf-8")
            os.utime(active, (old, old))
            with mock.patch.object(journal, "_process_alive", return_value=True):
                journal.prune_logs(directory)
            self.assertTrue(active.exists())

    def test_pruning_enforces_the_count_limit_for_closed_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = journal.logs_dir(Path(tmp))
            directory.mkdir()
            now = time.time()
            for i in range(journal.MAX_LOG_FILES + 9):
                path = directory / f"nexus-qa-20260101T000000Z-{20_000 + i}-cafebabe.jsonl"
                path.write_text("{}\n", encoding="utf-8")
                os.utime(path, (now - 300 + i, now - 300 + i))
            with mock.patch.object(journal, "_process_alive", return_value=False):
                journal.prune_logs(directory, now=now)
            self.assertEqual(len(list(directory.glob("nexus-*.jsonl*"))), journal.MAX_LOG_FILES)
            if os.name == "nt":
                self.assertTrue(journal._process_alive(os.getpid()))

    def test_installed_mode_uses_appdata_not_readonly_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            appdata, bundle = folder / "Local AppData", folder / "Read Only Program Files"
            bundle.mkdir()
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(bundle / "NEXUS.exe")), \
                 mock.patch.object(sys, "_MEIPASS", str(bundle), create=True), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": str(appdata), "NEXUS_USER_DIR": ""}):
                recorder = journal.DiagnosticRecorder("ui")
                recorder.record("session_started")
                recorder.close()
                self.assertEqual(recorder.path.parent, appdata / "NEXUS" / "diagnostics")
            self.assertEqual(list(bundle.glob("**/nexus-*.jsonl*")), [])


class DiagnosticIntegrationTests(unittest.TestCase):
    def test_source_ui_with_user_data_override_still_launches_code_from_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = ("import json,sys;sys.path.insert(0," + repr(str(ROOT / "Sadece Çeviri")) + ");"
                    "from ng_config import worker_command;"
                    "print(json.dumps([worker_command('qa'),worker_command('glossary')]))")
            env = dict(os.environ, NEXUS_USER_DIR=tmp)
            result = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = json.loads(result.stdout)
            self.assertEqual(Path(commands[0][2]), ROOT / "ass_qa_checker.py")
            self.assertEqual(Path(commands[1][2]), ROOT / "fandom_glossary.py")

    def test_ag_provider_timeout_is_recorded_by_the_worker_not_inferred_from_exit(self):
        import requests
        import model_catalog as catalog
        from media_id import ai_tools
        from termbase import paths

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "translator_config.json").write_text(json.dumps({
                "antigravity_url": "http://192.0.2.7:8045/v1/chat/completions",
                "antigravity_api_key": "PRIVATE-API-TOKEN-BETA",
            }), encoding="utf-8")
            (root / "user_preferences.json").write_text(json.dumps({
                "ai_model": "AG:proxy-live", "allow_openrouter_preparation": False,
            }), encoding="utf-8")
            recorder = journal.DiagnosticRecorder("manual", root=root)
            try:
                live = catalog.ModelCatalog("antigravity", ("AG:proxy-live",), "proxy")
                with mock.patch.object(journal, "_active", recorder), \
                     mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                     mock.patch.object(catalog, "fetch_catalog", return_value=live), \
                     mock.patch.object(requests, "post", side_effect=requests.Timeout(
                         "PRIVATE-SUBTITLE-SENTENCE-ALPHA PRIVATE-API-TOKEN-BETA")) as post, \
                     redirect_stdout(io.StringIO()):
                    self.assertIsNone(ai_tools._ai_query_direct("PRIVATE-SUBTITLE-SENTENCE-ALPHA"))
                    self.assertIsNone(paths._call_api_with_keymanager("PRIVATE-SUBTITLE-SENTENCE-ALPHA"))
                self.assertEqual(post.call_count, 2)
            finally:
                recorder.close()
            events = all_events(root)
            self.assertEqual([e["event"] for e in events], ["provider_timeout", "provider_timeout"])
            self.assertEqual([e["stage"] for e in events], ["media_id", "termbase"])
            self.assertTrue(all(e["provider"] == "antigravity" for e in events))
            self.assertNotIn("PRIVATE-", recorder.path.read_text(encoding="utf-8"))

    def test_a_caught_translation_file_failure_is_not_mislabeled_success(self):
        if str(ROOT / "Sadece Çeviri") not in sys.path:
            sys.path.insert(0, str(ROOT / "Sadece Çeviri"))
        import manual_translator as manual
        import media_identifier

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subtitle = root / "PRIVATE-SUBTITLE-SENTENCE-ALPHA.srt"
            subtitle.write_text("1\n00:00:01,000 --> 00:00:02,000\nPRIVATE-LINE\n", encoding="utf-8")
            prefs = {"translate": False, "clean_sub": True, "simple_mode": True,
                     "sub_format": "SRT", "per_file_delay": 0, "ai_model": ""}
            recorder = journal.DiagnosticRecorder("manual", root=root / "data")
            try:
                with mock.patch.object(journal, "_active", recorder), \
                     mock.patch.object(manual, "process_and_replace_subtitle",
                                       return_value={"error": "PRIVATE-API-TOKEN-BETA"}), \
                     mock.patch.object(manual, "_play_tone"), \
                     mock.patch.object(manual.time, "sleep"), \
                     mock.patch.object(media_identifier, "identify_from_file", return_value=None), \
                     mock.patch("builtins.input", side_effect=EOFError), \
                     redirect_stdout(io.StringIO()):
                    code = manual.scan_and_process_directory(str(subtitle), prefs, auto_scan_mode=True)
                self.assertEqual(code, 1)
                with mock.patch.object(manual, "scan_and_process_directory", return_value=code), \
                     mock.patch.object(manual, "load_prefs", return_value=prefs), \
                     mock.patch.object(manual, "_play_tone"), \
                     mock.patch.object(manual.os, "system"), \
                     mock.patch.object(sys, "argv", ["manual_translator.py", str(subtitle)]), \
                     redirect_stdout(io.StringIO()):
                    with self.assertRaises(SystemExit) as done:
                        manual.main()
                self.assertEqual(done.exception.code, 1)
            finally:
                recorder.close()
            events = all_events(root / "data")
            self.assertIn("translation_partial_failure", [e["event"] for e in events])
            self.assertIn("worker_error", [e["event"] for e in events])
            self.assertEqual(next(e["failed_files"] for e in events
                                  if e["event"] == "translation_partial_failure"), 1)
            disk = recorder.path.read_text(encoding="utf-8")
            self.assertNotIn("PRIVATE-", disk)
            self.assertNotIn(".srt", disk)

    def test_manual_worker_bad_path_exits_nonzero_with_no_private_path_in_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            invalid = root / "PRIVATE-SUBTITLE-SENTENCE-ALPHA.ass"
            env = dict(os.environ, NEXUS_USER_DIR=str(root))
            result = subprocess.run([sys.executable, str(UI), "--nexus-worker", "manual", str(invalid)],
                                    env=env, cwd=ROOT, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=90)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertTrue(any(e["event"] == "translation_no_input" for e in all_events(root)))
            self.assertNotIn("PRIVATE-", "".join(p.read_text(encoding="utf-8")
                                                 for p in journal.logs_dir(root).iterdir()))

    def test_qa_worker_and_unhandled_failure_leave_correlated_private_journals(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_id = "abcdef123456"
            env = dict(os.environ, NEXUS_USER_DIR=str(root), NEXUS_DIAGNOSTIC_RUN_ID=run_id)
            missing = root / "PRIVATE-SUBTITLE-SENTENCE-ALPHA.ass"
            result = subprocess.run([sys.executable, str(UI), "--nexus-worker", "qa", str(missing)],
                                    env=env, cwd=ROOT, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=90)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            events = all_events(root)
            self.assertIn("qa_input_invalid", [e["event"] for e in events])
            self.assertTrue(all(e["run"] == run_id for e in events))
            code = ("from nexus_diagnostics import configure_diagnostics; "
                    "configure_diagnostics('manual'); "
                    "raise RuntimeError('PRIVATE-API-TOKEN-BETA')")
            broken = subprocess.run([sys.executable, "-c", code], env=env, cwd=ROOT,
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(broken.returncode, 1)
            events = all_events(root)
            self.assertIn("unhandled_exception", [e["event"] for e in events])
            self.assertTrue(any(e.get("error_type") == "RuntimeError" for e in events))
            disk = "".join(p.read_text(encoding="utf-8") for p in journal.logs_dir(root).iterdir())
            self.assertNotIn("PRIVATE-", disk)
            self.assertNotIn(str(missing), disk)

    def test_translate_ui_records_failed_child_and_safe_traceback_before_notice(self):
        if str(ROOT / "Sadece Çeviri") not in sys.path:
            sys.path.insert(0, str(ROOT / "Sadece Çeviri"))
        from nicegui import ui
        from nicegui.elements.html import Html
        from pages import translate
        from pages.helpers import state

        class ImmediateThread:
            def __init__(self, target, **kwargs):
                self.target = target
            def start(self):
                self.target()

        class FailedWorker:
            def __init__(self):
                trace = ("Traceback (most recent call last):\n"
                         f'  File "{ROOT / "Sadece Çeviri" / "manual_translator.py"}", line 50, in main\n'
                         "RuntimeError: PRIVATE-SUBTITLE-SENTENCE-ALPHA\n")
                self.stdout = io.BytesIO(trace.encode("utf-8"))
                self.pid = 12345
                self.returncode = 1
            def wait(self, timeout=None):
                return self.returncode

        with tempfile.TemporaryDirectory() as tmp:
            recorder = journal.DiagnosticRecorder("ui", root=Path(tmp))
            before = dict(state)
            state.update({"prefs": {"translate": False, "ai_model": ""}, "glossary": {},
                          "path": str(Path(tmp) / "PRIVATE-INPUT-FILENAME.ass"),
                          "running": False, "proc": None, "log_q": None, "log_lines": []})
            timers = []
            container = ui.element("div")

            async def scenario():
                with mock.patch.object(translate.ui, "timer",
                                       side_effect=lambda delay, cb, **kwargs: timers.append(cb)):
                    with container:
                        translate.build_translate()
                    start = next(e for e in container.descendants() if e.tag == "button" and any(
                        isinstance(c, Html) and "ÇEVİRİYİ BAŞLAT" in c.content
                        for c in e.default_slot.children))
                    click = next(l.handler for l in start._event_listeners.values() if l.type == "click")
                    done = next(cb for cb in timers if cb.__name__ == "_proc_done_watcher")
                    with mock.patch.object(journal, "_active", recorder), \
                         mock.patch.object(translate.subprocess, "Popen", return_value=FailedWorker()), \
                         mock.patch.object(translate.threading, "Thread", ImmediateThread), \
                         mock.patch.object(translate.ui, "run_javascript"), \
                         mock.patch.object(translate.ui, "notify") as notify:
                        with container:
                            click()
                            self.assertTrue(state["_proc_done"])
                            done()
                        self.assertTrue(any(c.kwargs.get("type") == "negative"
                                            for c in notify.call_args_list))
            try:
                asyncio.run(scenario())
            finally:
                recorder.close()
                state.clear()
                state.update(before)
            events = all_events(Path(tmp))
            self.assertTrue(any(e["event"] == "worker_started" for e in events))
            self.assertTrue(any(e["event"] == "worker_failed" and e.get("returncode") == 1
                                for e in events))
            self.assertTrue(any(e["event"] == "worker_traceback" and
                                e["error_type"] == "RuntimeError" for e in events))
            self.assertNotIn("PRIVATE-", recorder.path.read_text(encoding="utf-8"))

    def test_diagnostics_page_uses_local_sanitized_labels(self):
        if str(ROOT / "Sadece Çeviri") not in sys.path:
            sys.path.insert(0, str(ROOT / "Sadece Çeviri"))
        from nicegui import ui
        from nicegui.elements.label import Label
        from nicegui.elements.html import Html
        from pages import diagnostics

        unsafe = {"at": "2026-12-10T20:00:00+00:00", "level": "ERROR",
                  "role": "qa", "event": "worker_failed", "returncode": 1,
                  "message": "PRIVATE-SUBTITLE-SENTENCE-ALPHA"}
        with mock.patch.object(diagnostics, "recent_events", return_value=[unsafe]), \
             mock.patch.object(diagnostics, "diagnostics_enabled", return_value=True):
            container = ui.element("div")
            with container:
                diagnostics.build_diagnostics()
        labels = [e.text for e in container.descendants() if isinstance(e, Label)]
        self.assertTrue(any("Tanılama" in e.content for e in container.descendants()
                            if isinstance(e, Html)))
        self.assertTrue(any("worker_failed" in text for text in labels))
        self.assertTrue(all("PRIVATE-" not in text for text in labels))

    def test_thread_and_async_errors_are_recorded_without_their_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code = """
import asyncio
import threading
from nexus_diagnostics import configure_diagnostics, install_asyncio_handler
configure_diagnostics('ui')
def fail():
    raise ValueError('PRIVATE-API-TOKEN-BETA')
worker = threading.Thread(target=fail)
worker.start()
worker.join()
async def main():
    install_asyncio_handler()
    asyncio.get_running_loop().call_exception_handler({
        'exception': RuntimeError('PRIVATE-SUBTITLE-SENTENCE-ALPHA')})
asyncio.run(main())
"""
            result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                    env=dict(os.environ, NEXUS_USER_DIR=str(root)),
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            events = all_events(root)
            self.assertTrue(any(e["event"] == "unhandled_thread_exception" and
                                e["error_type"] == "ValueError" for e in events))
            self.assertTrue(any(e["event"] == "unhandled_async_exception" and
                                e["error_type"] == "RuntimeError" for e in events))
            self.assertNotIn("PRIVATE-", "".join(p.read_text(encoding="utf-8")
                                                 for p in journal.logs_dir(root).iterdir()))

    def test_real_qa_worker_reports_no_subtitle_text_in_its_journal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_path = root / "subtitle.tr.ass"
            original = ROOT / "tests" / "fixtures" / "qa_smoke.ass"
            input_path.write_bytes(original.read_bytes())
            env = dict(os.environ, NEXUS_USER_DIR=str(root / "data"))
            result = subprocess.run([sys.executable, str(UI), "--nexus-worker", "qa", str(input_path)],
                                    env=env, cwd=ROOT, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=120)
            self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-3000:])
            self.assertIn("QA_OK=", result.stdout)
            self.assertEqual(input_path.read_bytes(), original.read_bytes())
            events = all_events(root / "data")
            self.assertTrue(any(e["event"] == "session_started" and e["role"] == "qa" for e in events))
            self.assertTrue(all(e["role"] == "qa" for e in events))
            disk = "".join(p.read_text(encoding="utf-8")
                           for p in journal.logs_dir(root / "data").iterdir())
            self.assertNotIn(str(input_path), disk)
            self.assertNotIn("subtitle.tr.ass", disk)
