"""Offline contracts for the beta.35 secondary NiceGUI pages (synthetic data only)."""
from __future__ import annotations

import ast
import html
import importlib
import json
import os
from pathlib import Path
import py_compile
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "Sadece Çeviri"
if str(UI) not in sys.path:
    sys.path.insert(0, str(UI))

from nicegui import ui  # noqa: E402
from nicegui.elements.html import Html  # noqa: E402
from nicegui.elements.input import Input  # noqa: E402
from nicegui.elements.label import Label  # noqa: E402
from pages import (accounts, api_keys, datasources, diagnostics, glossary_page,
                   notifications, reports, subtitle_syntax)  # noqa: E402

PAGES = ("reports", "glossary_page", "datasources", "api_keys", "accounts",
         "diagnostics", "subtitle_syntax", "notifications")
JOURNAL = "Günlük Kayıtları"


def visible(container):
    return "".join(e.content for e in container.descendants() if isinstance(e, Html))


def labels(container):
    return [e.text for e in container.descendants() if isinstance(e, Label)]


def button(container, text):
    return next(e for e in container.descendants() if e.tag == "button" and any(
        isinstance(c, Html) and text in c.content for c in e.default_slot.children))


def click(element):
    return next(l.handler for l in element._event_listeners.values() if l.type == "click")()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data, encoding="utf-8")
    return path


class ReportDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = self.root / "Çevrilenler" / JOURNAL

    def group(self, roots=None):
        return reports.scan_report_artifacts(roots or [self.root], parent_dir=self.root)

    def test_all_four_beta35_artifacts_are_found_in_journal(self):
        for suffix in (".flight_log.json", ".flight_log.md", ".report.json", ".report.html"):
            write(self.journal / ("episode" + suffix), "{}" if suffix.endswith("json") else "synthetic")
        found = self.group()
        self.assertEqual(len(found), 1)
        self.assertEqual(set(found[0]["files"]), {"flight_json", "flight_md", "json", "html"})
        self.assertEqual(found[0]["name"], "episode")
        self.assertIn(JOURNAL, found[0]["label"])

    def test_legacy_sidecars_and_generic_html_are_preserved(self):
        write(self.root / "legacy.report.html", "<h1>old</h1>")
        write(self.root / "legacy.report.json", "{}")
        write(self.root / "old.html", "<h1>older</h1>")
        found = {r["name"]: r for r in self.group()}
        self.assertEqual(set(found["legacy"]["files"]), {"html", "json"})
        self.assertEqual(set(found["old"]["files"]), {"legacy_html"})

    def test_case_insensitive_suffix_and_stem_grouping(self):
        write(self.journal / "Episode.REPORT.HTML", "html")
        write(self.journal / "episode.flight_log.MD", "markdown")
        found = self.group()
        self.assertEqual(len(found), 1)
        self.assertEqual(set(found[0]["files"]), {"html", "flight_md"})

    def test_same_stem_in_different_dirs_remains_separate(self):
        write(self.journal / "same.report.html", "new")
        write(self.root / "other" / "same.report.html", "old")
        self.assertEqual(len(self.group()), 2)

    def test_overlapping_roots_deduplicate_physical_files(self):
        path = write(self.journal / "episode.report.html", "html")
        found = self.group([self.root, self.journal, self.journal / ".", path.parent])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["files"]["html"]["path"], str(path))

    def test_hidden_and_cache_directories_are_excluded(self):
        for name in (".git", "node_modules", "__pycache__", ".venv"):
            write(self.root / name / "ignored.report.html", "html")
        write(self.root / "visible.report.html", "html")
        self.assertEqual([r["name"] for r in self.group()], ["visible"])

    def test_symlink_files_and_directories_are_not_followed(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        external = self.root.parent / (self.root.name + "-outside")
        external.mkdir()
        self.addCleanup(lambda: external.rmdir() if external.exists() and not any(external.iterdir()) else None)
        outside = write(external / "outside.report.html", "html")
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        try:
            (self.root / "linked.report.html").symlink_to(outside)
            (self.root / "linked-dir").symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.group(), [])

    def test_json_or_markdown_only_records_are_listed(self):
        write(self.journal / "json-only.flight_log.json", "{}")
        write(self.journal / "md-only.flight_log.md", "# synthetic")
        found = {r["name"]: r for r in self.group()}
        self.assertEqual(set(found["json-only"]["files"]), {"flight_json"})
        self.assertEqual(set(found["md-only"]["files"]), {"flight_md"})

    def test_unrelated_files_are_ignored(self):
        for name in ("random.json", "notes.md", "flight_log.json", "episode.report.txt", "episode.ass"):
            write(self.journal / name, "synthetic")
        self.assertEqual(self.group(), [])

    def test_srt_and_vtt_stems_remain_distinct(self):
        write(self.journal / "episode.srt.report.html", "html")
        write(self.journal / "episode.vtt.report.html", "html")
        self.assertEqual({r["name"] for r in self.group()}, {"episode.srt", "episode.vtt"})

    def test_sorting_and_size_include_all_companions(self):
        a = write(self.journal / "older.report.html", "123")
        b = write(self.journal / "newer.report.html", "12345")
        c = write(self.journal / "newer.flight_log.md", "abc")
        os.utime(a, (100, 100)); os.utime(b, (200, 200)); os.utime(c, (300, 300))
        found = self.group()
        self.assertEqual([r["name"] for r in found], ["newer", "older"])
        self.assertEqual(found[0]["size"], 8)
        self.assertEqual(found[0]["mtime"], 300)

    def test_frozen_roots_do_not_scan_bundled_or_parent_tree(self):
        with mock.patch.object(reports.sys, "frozen", True, create=True), \
             mock.patch.object(reports, "REPORTS_CENTRAL_DIR", str(self.root / "central")), \
             mock.patch.object(reports, "REPORT_DIR", str(self.root / "Çevrilenler")), \
             mock.patch.object(reports, "PARENT_DIR", str(self.root / "private")), \
             mock.patch.object(reports, "BASE_DIR", str(self.root / "bundle")):
            self.assertEqual(reports.report_search_roots(), [str(self.root / "central"), str(self.root / "Çevrilenler"), str(self.root / "Çevrilenler" / JOURNAL)])

    def test_source_roots_include_output_journal_parent(self):
        with mock.patch.object(reports.sys, "frozen", False, create=True), \
             mock.patch.object(reports, "REPORTS_CENTRAL_DIR", str(self.root / "central")), \
             mock.patch.object(reports, "REPORT_DIR", str(self.root / "Çevrilenler")), \
             mock.patch.object(reports, "PARENT_DIR", str(self.root)), \
             mock.patch.object(reports, "BASE_DIR", str(self.root / "ui")):
            self.assertIn(str(self.root / "Çevrilenler"), reports.report_search_roots())
            self.assertIn(str(self.root), reports.report_search_roots())

    def test_artifact_kind_rejects_empty_stem(self):
        self.assertEqual(reports.artifact_kind(".report.html"), (None, ""))
        self.assertEqual(reports.artifact_kind(".flight_log.md"), (None, ""))

    def test_bounded_json_and_markdown_reads(self):
        md = write(self.journal / "sample.flight_log.md", "# Sentetik\nİçerik")
        js = write(self.journal / "sample.flight_log.json", '\ufeff{"calls": 3}')
        self.assertEqual(reports.read_artifact_text(md), ("# Sentetik\nİçerik", False))
        self.assertEqual(reports.read_artifact_json(js), {"calls": 3})
        self.assertEqual(reports.read_artifact_text(md, max_bytes=3), ("# S", True))

    def test_invalid_json_missing_and_truncated_are_safe(self):
        bad = write(self.journal / "bad.flight_log.json", "{broken")
        self.assertIsNone(reports.read_artifact_json(bad))
        self.assertIsNone(reports.read_artifact_json(self.journal / "missing.json"))
        self.assertEqual(reports.read_artifact_text(self.journal / "missing.md"), ("", False))
        self.assertIsNone(reports.read_artifact_json(write(self.journal / "array.json", "[]")))

    def test_report_url_quotes_unicode_and_special_chars(self):
        url = reports.report_url("/tmp/Çevrilenler/episode '1'.report.html")
        self.assertTrue(url.startswith("/api/serve_report?path="))
        self.assertIn("%C3%87", url)
        self.assertIn("%27", url)
        self.assertNotIn("'", url)


class SummaryTests(unittest.TestCase):
    def test_translation_report_engine_fields(self):
        data = {"sanitizer_stats": {"merged_groups": 3, "removed_layers": 2, "removed_vectors": 1, "outline_styles": ["A", "B"]},
                "song_engine_stats": {"groups": 4, "translated_lines": 8, "api_calls": 5, "timeout": 1, "errors": 2},
                "qa_rescue": {"rescued": 6, "remaining": 1, "total_checked": 7}, "ai_errors": [{"error": "private"}]}
        value = reports.summarize_report_data(data)
        self.assertEqual(value["sanitizer"], {"merged_groups": 3, "removed_layers": 2, "removed_vectors": 1, "outline_styles": 2})
        self.assertEqual(value["song"]["api_calls"], 5)
        self.assertEqual(value["qa"]["rescued"], 6)
        self.assertEqual(value["ai_calls"], 5)
        self.assertEqual(value["ai_errors"], 1)
        self.assertNotIn("private", str(value))

    def test_nested_flight_summary_and_stage_aliases(self):
        data = {"summary": {"ai": {"calls": 11, "errors": 2}, "stages": {
            "Sanitizer-V2": {"groups_merged": 4}, "SongEngine": {"group_count": 3}, "QA-Rescue": {"fixed": 2, "remaining": 0}}}}
        value = reports.summarize_report_data(data)
        self.assertEqual(value["sanitizer"]["merged_groups"], 4)
        self.assertEqual(value["song"]["groups"], 3)
        self.assertEqual(value["qa"]["rescued"], 2)
        self.assertEqual((value["ai_calls"], value["ai_errors"]), (11, 2))

    def test_ai_call_and_error_lists_are_counted(self):
        value = reports.summarize_report_data({"ai_calls": [1, 2], "ai_errors": {"count": 3}})
        self.assertEqual((value["ai_calls"], value["ai_errors"]), (2, 3))

    def test_qa_nested_in_qa_stats(self):
        value = reports.summarize_report_data({"qa_stats": {"qa_rescue": {"rescued": 2, "remaining": 1}}})
        self.assertEqual(value["qa"], {"rescued": 2, "remaining": 1})

    def test_quality_report_grade_and_score(self):
        for grade, score in (("S", 97), ("A", 89), ("B", 75), ("C", 55), ("D", 10)):
            with self.subTest(grade=grade):
                value = reports.summarize_report_data({"translation_quality": {"grade": grade, "score": score}})
                self.assertEqual(value["quality"], {"grade": grade, "score": score})

    def test_nested_quality_score_derives_grade(self):
        self.assertEqual(reports.summarize_report_data({"quality": {"score": 88}})["quality"], {"grade": "A", "score": 88})

    def test_legacy_root_score_is_not_mislabeled_as_quality(self):
        self.assertIsNone(reports.summarize_report_data({"score": 92})["quality"])
        self.assertEqual(reports.summarize_report_data({"quality_score": 92})["quality"], {"grade": "A", "score": 92})

    def test_invalid_quality_and_counts_are_ignored(self):
        value = reports.summarize_report_data({"quality": {"grade": "<bad>", "score": 101}, "ai_calls": -1, "ai_errors": "nan"})
        self.assertIsNone(value["quality"])
        self.assertIsNone(value["ai_calls"])
        self.assertIsNone(value["ai_errors"])

    def test_companion_json_merge_avoids_double_counting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = write(root / "e.report.json", '{"ai_calls": 3, "qa_rescue": {"rescued": 2}}')
            flight = write(root / "e.flight_log.json", '{"ai_calls": 3, "sanitizer": {"merged_groups": 4}}')
            record = {"files": {"json": {"path": str(report)}, "flight_json": {"path": str(flight)}}}
            value = reports.load_report_summary(record)
            self.assertEqual(value["ai_calls"], 3)
            self.assertEqual(value["qa"]["rescued"], 2)
            self.assertEqual(value["sanitizer"]["merged_groups"], 4)

    def test_corrupt_companion_does_not_hide_valid_other_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = write(root / "e.report.json", '{bad')
            flight = write(root / "e.flight_log.json", '{"ai_calls": 4}')
            value = reports.load_report_summary({"files": {"json": {"path": str(report)}, "flight_json": {"path": str(flight)}}})
            self.assertEqual(value["ai_calls"], 4)


class GlossaryTests(unittest.TestCase):
    def test_safe_terms_accepts_mapping_and_string_but_rejects_objects(self):
        self.assertEqual(glossary_page._safe_terms({"characters": {"A": "B"}, "locations": "Place", "bad": [None, 3, "Okay", "Okay"]}),
                         {"characters": ["A"], "locations": ["Place"], "bad": ["Okay"]})

    def test_safe_glossary_rejects_non_dict_entries(self):
        value = glossary_page._safe_glossary({"__canonical_titles__": {}, "Bad": [], "Series": {"wiki": 7, "fetched_at": [], "terms": "bad"}})
        self.assertEqual(value, {"Series": {"wiki": "7", "fetched_at": "", "terms": {}}})

    def test_explicit_evidence_uses_presenter(self):
        card = glossary_page._series_evidence({"wiki": "synthetic", "verification": {"decision": "accepted", "hits": 3, "probed": 5, "platform": "wiki.gg"}})
        value = glossary_page._evidence_dict(card)
        self.assertEqual((value["status_tr"], value["badge"], value["platform"]), ("Doğrulandı", "H3/N5", "wiki.gg"))

    def test_cache_evidence_is_loaded_offline(self):
        from glossary import franchise_cache
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            franchise_cache.put_verification(root, "synthetic", {"decision": "provisional", "hits": 1, "probed": 3, "wiki": "synthetic", "platform": "miraheze"})
            franchise_cache.put_franchise(root, "wiki_synthetic", {"wiki": "synthetic", "terms": {"characters": ["A"]}})
            value = glossary_page._evidence_dict(glossary_page._series_evidence({"wiki": "synthetic"}, cache_root=root))
            self.assertEqual((value["status_tr"], value["badge"], value["platform"]), ("Koşullu", "H1/N3", "miraheze"))
            self.assertEqual(value["term_total"], 1)

    def test_missing_and_broken_cache_never_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "verification" / "synthetic.json", "{broken")
            value = glossary_page._evidence_dict(glossary_page._series_evidence({"wiki": "synthetic"}, cache_root=root))
            self.assertEqual(value["status"], "unknown")
            self.assertEqual(value["wiki_slug"], "synthetic")

    def test_presenter_failure_falls_back_to_unknown(self):
        with mock.patch.object(glossary_page, "load_evidence_card_from_cache", side_effect=ValueError("private")), \
             mock.patch.object(glossary_page, "build_evidence_card", side_effect=ValueError("private")):
            value = glossary_page._evidence_dict(glossary_page._series_evidence({"wiki": "synthetic"}))
        self.assertEqual(value["status"], "unknown")
        self.assertNotIn("private", str(value))

    def test_feature_banner_action_only_when_disabled(self):
        off = glossary_page._feature_banner(False)
        on = glossary_page._feature_banner(True)
        self.assertTrue(off["visible"])
        self.assertEqual(off["action"]["set_pref"], {"use_fandom_glossary": True})
        self.assertFalse(on["visible"])
        self.assertIsNone(on["action"])

    def test_feature_banner_failure_has_safe_fallback(self):
        with mock.patch.object(glossary_page, "build_glossary_feature_banner", side_effect=RuntimeError("private")):
            off = glossary_page._feature_banner(False)
        self.assertEqual(off["action"]["label"], "Tek tıkla aç")
        self.assertNotIn("private", str(off))


class PageContractTests(unittest.TestCase):
    def test_all_allowed_pages_parse_compile_and_import(self):
        for name in PAGES:
            with self.subTest(page=name):
                path = UI / "pages" / (name + ".py")
                ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
                py_compile.compile(str(path), doraise=True)
                module = importlib.import_module("pages." + name)
                self.assertTrue(callable(getattr(module, "build_glossary" if name == "glossary_page" else "build_" + name)))

    def test_pages_keep_nx_contract_classes_and_low_inline_style(self):
        for name in PAGES:
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertIn("nx-page", source)
                self.assertIn("nx-card", source)
                self.assertIn("nx-btn", source)
                self.assertIn("nx-badge", source)
                self.assertLessEqual(source.count(".style("), 1,
                                     f"{name}.py inline .style() budget exceeded")

    def test_pages_have_zero_legacy_card_classes(self):
        for name in PAGES:
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertNotIn('classes("card"', source)
                self.assertNotIn("classes('card'", source)

    def test_pages_have_no_horizontal_overflow_fixed_widths(self):
        for name in PAGES:
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertNotIn("<table", source)
                self.assertIsNone(re.search(r"min-width\s*:\s*\d+px", source),
                                  f"{name}.py has a fixed min-width")
                self.assertIsNone(re.search(r"(?<!min-)width\s*:\s*\d+px", source),
                                  f"{name}.py has a fixed pixel width")

    def test_pages_use_settings_page_shell_and_advanced_options(self):
        for name in PAGES:
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertIn("nx-settings-page", source)
                self.assertIn("nx-page-header", source)
        for name in ("datasources", "api_keys", "accounts"):
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertIn("nx-advanced-options", source)
        for name in ("glossary_page", "datasources", "subtitle_syntax"):
            with self.subTest(page=name):
                source = (UI / "pages" / (name + ".py")).read_text(encoding="utf-8")
                self.assertIn("nx-settings-tabs", source)
                self.assertIn("nx-tab-content", source)

    def test_reports_actions_and_safe_markdown_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            journal = root / "Çevrilenler" / JOURNAL
            write(journal / "sample.report.html", "<h1>synthetic</h1>")
            write(journal / "sample.report.json", '{"sanitizer_stats":{"merged_groups":2},"qa_rescue":{"rescued":1,"remaining":0}}')
            write(journal / "sample.flight_log.md", "# Synthetic\n<script>alert(1)</script>")
            write(journal / "sample.flight_log.json", '{"ai_calls":3,"ai_errors":1}')
            container = ui.element("div")
            with mock.patch.object(reports, "PARENT_DIR", str(root)), mock.patch.object(reports, "BASE_DIR", str(root)), \
                 mock.patch.object(reports, "REPORT_DIR", str(root / "Çevrilenler")), mock.patch.object(reports, "REPORTS_CENTRAL_DIR", str(root)), \
                 mock.patch.object(reports.ui, "timer"), mock.patch.object(reports.ui, "run_javascript"), \
                 mock.patch.object(reports, "open_local_path", return_value=True) as opener:
                with container:
                    reports.build_reports()
                text = visible(container)
                self.assertIn("HTML Rapor", text)
                self.assertIn("Kara Kutu Günlüğü", text)
                self.assertIn("Sanitizer-V2", text)
                self.assertIn("QA-Rescue", text)
                self.assertIn("AI", text)
                self.assertIn("Kalite", text)
                with container:
                    click(button(container, "Kara Kutu Günlüğü"))
                dialog_root = container.client.layout
                self.assertIn("# Synthetic\n<script>alert(1)</script>", labels(dialog_root))
                self.assertNotIn("<script>alert(1)</script>", visible(dialog_root))
                self.assertTrue(any('"ai_calls": 3' in value for value in labels(dialog_root)))
                with container:
                    click(next(e for e in reversed(list(dialog_root.descendants())) if e.tag == "button" and any(isinstance(c, Html) and "Klasörü Aç" in c.content for c in e.default_slot.children)))
                self.assertIn(str(journal), [c.args[0] for c in opener.call_args_list])

    def test_reports_html_preview_uses_only_escaped_endpoint_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = write(root / "episode 'x'.report.html", "<h1>synthetic</h1>")
            container = ui.element("div")
            with mock.patch.object(reports, "PARENT_DIR", str(root)), mock.patch.object(reports, "BASE_DIR", str(root)), \
                 mock.patch.object(reports, "REPORT_DIR", str(root)), mock.patch.object(reports, "REPORTS_CENTRAL_DIR", str(root)), \
                 mock.patch.object(reports.ui, "timer"), mock.patch.object(reports.ui, "run_javascript"):
                with container:
                    reports.build_reports()
            with container:
                click(button(container, "HTML Rapor"))
            iframe = next(e.content for e in container.client.layout.descendants() if isinstance(e, Html) and 'id="report-iframe"' in e.content)
            self.assertIn("/api/serve_report?path=", iframe)
            self.assertIn("%27", iframe)
            self.assertNotIn(str(path), iframe)

    def test_glossary_evidence_banner_and_one_click_enable(self):
        data = {"Series": {"wiki": "synthetic", "terms": {"characters": ["Hero"], "locations": ["City"]},
                           "verification": {"decision": "accepted", "hits": 3, "probed": 5, "platform": "fandom"}}}
        timers = []
        container = ui.element("div")
        with mock.patch.object(glossary_page, "get_glossary", return_value=data), \
             mock.patch.object(glossary_page, "load_prefs", return_value={"use_fandom_glossary": False}), \
             mock.patch.object(glossary_page, "save_prefs") as save, \
             mock.patch.object(glossary_page, "load_evidence_card_from_cache", return_value=None), \
             mock.patch.object(glossary_page.ui, "run_javascript"), \
             mock.patch.object(glossary_page.ui, "timer", side_effect=lambda delay, cb, **kw: timers.append(cb) or mock.Mock()), \
             mock.patch.object(glossary_page.ui, "notify"):
            with container:
                glossary_page.build_glossary()
            next(cb for cb in timers if cb.__name__ == "_deferred_render")()
            text = visible(container)
            self.assertIn("Neden Bu Wiki Seçildi?", text)
            self.assertIn("Doğrulandı", text)
            self.assertIn("H3/N5", text)
            self.assertIn("fandom", text)
            with container:
                click(button(container, "Tek tıkla aç"))
            save.assert_called_once_with({"use_fandom_glossary": True})
            self.assertNotIn("Tek tıkla aç", visible(container))

    def test_glossary_character_location_tables_and_escaping(self):
        attack = '<img src=x onerror=alert(1)>'
        data = {"Series": {"wiki": "synthetic", "terms": {"characters": [attack], "locations": ["City"]}}}
        timers = []
        container = ui.element("div")
        with mock.patch.object(glossary_page, "get_glossary", return_value=data), \
             mock.patch.object(glossary_page, "load_prefs", return_value={}), \
             mock.patch.object(glossary_page, "load_evidence_card_from_cache", return_value=None), \
             mock.patch.object(glossary_page.ui, "run_javascript"), \
             mock.patch.object(glossary_page.ui, "timer", side_effect=lambda delay, cb, **kw: timers.append(cb) or mock.Mock()):
            with container:
                glossary_page.build_glossary()
            next(cb for cb in timers if cb.__name__ == "_deferred_render")()
            title = next(e for e in container.descendants() if isinstance(e, Html) and 'data-nx-series=' in e.content)
            header = title.parent_slot.parent.parent_slot.parent
            with container:
                click(header)
        text = visible(container)
        self.assertIn(glossary_page._dom_token("characters"), text)
        self.assertIn(glossary_page._dom_token("locations"), text)
        self.assertIn("Mekânlar / Lokasyonlar", text)
        self.assertIn("TÜRKÇE", text)
        self.assertIn("&lt;img", text)
        self.assertNotIn(attack, text)

    def test_glossary_malformed_data_is_empty_not_crash(self):
        timers = []
        container = ui.element("div")
        with mock.patch.object(glossary_page, "get_glossary", return_value=["broken"]), \
             mock.patch.object(glossary_page, "load_prefs", return_value={}), \
             mock.patch.object(glossary_page.ui, "timer", side_effect=lambda delay, cb, **kw: timers.append(cb) or mock.Mock()):
            with container:
                glossary_page.build_glossary()
            next(cb for cb in timers if cb.__name__ == "_deferred_render")()
        self.assertIn("Sonuç bulunamadı", visible(container))
        self.assertIn("Neden Bu Wiki Seçildi?", visible(container))

    def test_diagnostics_keeps_sanitized_labels(self):
        unsafe = {"at": "2026-12-10T20:00:00+00:00", "level": "ERROR", "role": "qa", "event": "worker_failed", "returncode": 1, "message": "PRIVATE-SYNTHETIC"}
        container = ui.element("div")
        with mock.patch.object(diagnostics, "recent_events", return_value=[unsafe]), mock.patch.object(diagnostics, "diagnostics_enabled", return_value=True):
            with container:
                diagnostics.build_diagnostics()
        self.assertTrue(any("worker_failed" in value for value in labels(container)))
        self.assertNotIn("PRIVATE-SYNTHETIC", "".join(labels(container)))

    def test_accounts_proxy_fields_remain_escaped(self):
        attack = '<img src=x onerror=alert(1)>'
        self.assertIn("&lt;img", accounts._account_html(attack))
        self.assertNotIn(attack, accounts._account_html(attack))
        self.assertNotIn(attack, accounts._account_js_arg(attack))
        self.assertEqual(accounts._quota_percentage("80%;color:red"), 0)

    def test_api_keys_masks_and_escapes_existing_values(self):
        attack = '<img src=x>synthetic-long-key-value'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            active = write(root / "active.txt", attack)
            exhausted = write(root / "exhausted.txt", attack)
            container = ui.element("div")
            import ng_config
            with mock.patch.object(ng_config, "API_FILE", str(active)), mock.patch.object(ng_config, "EX_FILE", str(exhausted)), \
                 mock.patch.object(api_keys, "get_prefs", return_value={}):
                with container:
                    api_keys.build_api_keys()
            self.assertIn("&lt;img", visible(container))
            self.assertNotIn(attack, visible(container))

    def test_system_pages_build_offline(self):
        import ng_config
        import notif_bus
        from nicegui import background_tasks
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(datasources, "load_trans_cfg", return_value={}), \
                 mock.patch.object(ng_config, "load_trans_cfg", return_value={}), \
                 mock.patch.object(ng_config, "API_FILE", str(root / "active.txt")), \
                 mock.patch.object(ng_config, "EX_FILE", str(root / "exhausted.txt")), \
                 mock.patch.object(api_keys, "get_prefs", return_value={}), \
                 mock.patch.object(notif_bus, "get_history", return_value=[]), \
                 mock.patch.object(notif_bus, "get_history_stats", return_value={"total": 0, "positive": 0, "warning": 0, "negative": 0, "info": 0, "last_ts": 0}), \
                 mock.patch.object(background_tasks, "create", side_effect=lambda coro, **kw: coro.close()), \
                 mock.patch.object(ui, "timer"), mock.patch.object(ui, "run_javascript"):
                for builder in (datasources.build_datasources, api_keys.build_api_keys, accounts.build_accounts,
                                diagnostics.build_diagnostics, subtitle_syntax.build_subtitle_syntax, notifications.build_notifications):
                    with self.subTest(builder=builder.__name__):
                        container = ui.element("div")
                        with container:
                            builder()
                        self.assertTrue(container.descendants())

    def test_notifications_escape_untrusted_message(self):
        import notif_bus
        attack = '<img src=x onerror=alert(1)>'
        with mock.patch.object(notif_bus, "get_history", return_value=[{"type": "warning", "msg": attack, "ts": 0}]), \
             mock.patch.object(notif_bus, "get_history_stats", return_value={"total": 1, "positive": 0, "warning": 1, "negative": 0, "info": 0, "last_ts": 0}), \
             mock.patch.object(ui, "timer"):
            container = ui.element("div")
            with container:
                notifications.build_notifications()
        self.assertIn("&lt;img", visible(container))
        self.assertNotIn(attack, visible(container))


if __name__ == "__main__":
    unittest.main()
