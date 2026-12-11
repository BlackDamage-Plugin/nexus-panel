"""Fast, dependency-free checks for the PyInstaller/runtime contract."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "Sadece Çeviri"
for import_path in (UI_DIR, ROOT / "packaging"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import ng_config  # noqa: E402
import nexus_paths  # noqa: E402
from nexus_notifications import export_history  # noqa: E402
from nexus_reports import copy_qa_report, is_report_path_allowed, report_html_path  # noqa: E402
from build_config import REQUIRED_RUNTIME_FILES, missing_runtime_files  # noqa: E402
from verify_windows_icons import verify_source_icons  # noqa: E402
from release_metadata import (  # noqa: E402
    VERSION, file_version, installer_filename, release_tag, validate_version,
    verify_installer, verify_notes, write_checksum,
)


class WorkerCommandTests(unittest.TestCase):
    def test_development_worker_commands_use_python_and_script_paths(self):
        expected = {
            "manual": ng_config.SCRIPT_TRANSLATOR,
            "qa": ng_config.SCRIPT_QA,
            "glossary": ng_config.SCRIPT_GLOSSARY,
        }
        for mode, script in expected.items():
            with self.subTest(mode=mode), mock.patch.object(sys, "frozen", False, create=True):
                command = ng_config.worker_command(mode, ["folder with spaces/input.ass"])
                self.assertEqual(command[:3], [sys.executable, "-u", script])
                self.assertEqual(command[3:], ["folder with spaces/input.ass"])

    def test_frozen_worker_commands_dispatch_through_the_executable(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            command = ng_config.worker_command("qa", ["input.ass"])
            self.assertEqual(
                command,
                [sys.executable, "--nexus-worker", "qa", "input.ass"],
            )

    def test_worker_environment_resets_pyinstaller_only_for_frozen_children(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            development_env = ng_config.prepare_worker_env({"KEEP": "yes"})
        self.assertEqual(development_env["KEEP"], "yes")
        self.assertEqual(development_env["PYTHONUNBUFFERED"], "1")
        self.assertEqual(development_env["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(development_env["NO_COLOR"], "1")
        self.assertNotIn("PYINSTALLER_RESET_ENVIRONMENT", development_env)

        with mock.patch.object(sys, "frozen", True, create=True):
            frozen_env = ng_config.prepare_worker_env({"KEEP": "yes"})
        self.assertEqual(frozen_env["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        self.assertEqual(frozen_env["KEEP"], "yes")

    def test_unknown_worker_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            ng_config.worker_command("not-a-worker")

    def test_dispatcher_handles_worker_mode_before_importing_nicegui(self):
        result = subprocess.run(
            [
                sys.executable,
                str(UI_DIR / "ng_app.py"),
                "--nexus-worker",
                "__invalid_test_mode__",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown NEXUS worker mode", result.stderr)
        self.assertNotIn("No module named 'nicegui'", result.stderr)

    def test_single_file_qa_worker_reports_the_selected_ass_srt_and_vtt(self):
        for extension in ("ass", "srt", "vtt"):
            with self.subTest(extension=extension), tempfile.TemporaryDirectory() as tmp:
                directory = Path(tmp)
                subtitle = directory / f"Different Show - S01E01.tr.{extension}"
                shutil.copyfile(ROOT / "tests" / "fixtures" / f"qa_smoke.{extension}", subtitle)
                original = subtitle.read_bytes()
                env = os.environ.copy()
                env["NEXUS_USER_DIR"] = str(directory / "user data")
                result = subprocess.run(
                    ng_config.worker_command("qa", [str(subtitle)]),
                    cwd=directory, env=env, capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=120,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, (result.stdout + result.stderr)[-4000:])
                self.assertIn("QA_OK=", result.stdout)
                self.assertEqual(subtitle.read_bytes(), original)
                report = report_html_path(str(subtitle))
                self.assertTrue(report.is_file(), result.stdout)
                metadata = json.loads(report.with_suffix(".json").read_text(encoding="utf-8"))
                self.assertEqual(metadata["output_file"], subtitle.name)
                self.assertEqual(metadata["series_title"], "Different Show")
                self.assertEqual(metadata["qa_stats"]["total_tr"], 1)

    def test_qa_worker_does_not_use_an_example_path_when_none_is_supplied(self):
        result = subprocess.run(
            ng_config.worker_command("qa"), cwd=ROOT, capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("Usage", result.stderr)

    def test_two_file_qa_still_uses_the_optional_source_in_report_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            translated = work / "Different Show - S01E01.tr.srt"
            original = work / "Different Show - S01E01.en.srt"
            for path in (translated, original):
                shutil.copyfile(ROOT / "tests" / "fixtures" / "qa_smoke.srt", path)
            env = dict(os.environ, NEXUS_USER_DIR=str(work / "user data"))
            result = subprocess.run(
                ng_config.worker_command("qa", [str(translated), str(original)]),
                cwd=work, env=env, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=120,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = report_html_path(str(translated))
            metadata = json.loads(report.with_suffix(".json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["source_file"], original.name)
            self.assertEqual(metadata["output_file"], translated.name)

    def test_worker_reconfigures_cp1254_before_colorama_prints_unicode(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1254:strict", PYTHONUTF8="0")
        result = subprocess.run(
            [sys.executable, str(UI_DIR / "ng_app.py"), "--nexus-worker", "smoke-io"],
            cwd=ROOT, env=env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("→ Türkçe çıktı", result.stdout)
        self.assertIn("stderr → güvenli", result.stderr)
        self.assertNotIn("UnicodeEncodeError", result.stderr)

    def test_native_ui_does_not_bind_a_fixed_or_public_port_or_kill_other_apps(self):
        source = (UI_DIR / "ng_app.py").read_text(encoding="utf-8")
        self.assertIn('host        = "127.0.0.1"', source)
        self.assertIn('port        = _SMOKE_SERVER_PORT', source)
        self.assertNotIn('port        = 8765', source)
        self.assertNotIn('"/IM"', source)


class BuildInputTests(unittest.TestCase):
    def test_supplied_brand_icons_are_complete_and_bundled(self):
        verify_source_icons()
        self.assertIn("assets/nexus_icon.ico", REQUIRED_RUNTIME_FILES)
        self.assertIn("assets/nexus_icon.png", REQUIRED_RUNTIME_FILES)
        spec = (ROOT / "packaging" / "nexus.spec").read_text(encoding="utf-8")
        self.assertIn('icon=str(ROOT / "assets" / "nexus_icon.ico")', spec)
        self.assertIn('"assets/**/*"', spec)

    def test_native_window_browser_and_shortcuts_use_brand_icon(self):
        ui_source = (UI_DIR / "ng_app.py").read_text(encoding="utf-8")
        self.assertIn('app.native.start_args["icon"] = str(_BRAND_ICON_ICO)', ui_source)
        self.assertIn('favicon     = _BRAND_ICON_PNG', ui_source)
        self.assertIn('bundled_root() / "assets" / "nexus_icon.ico"', ui_source)
        installer = (ROOT / "packaging" / "nexus.iss").read_text(encoding="utf-8")
        self.assertIn("SetupIconFile=..\\assets\\nexus_icon.ico", installer)
        self.assertEqual(installer.count('IconFilename: "{app}\\assets\\nexus_icon.ico"'), 2)
        requirements = (ROOT / "requirements_full.txt").read_text(encoding="utf-8")
        self.assertIn("pywebview>=6.2.1,<7.0", requirements)

    def test_detector_reads_data_from_the_repository_data_folder(self):
        from detector.freq_tools import _DATA_DIR

        self.assertEqual(_DATA_DIR.resolve(), (ROOT / "data").resolve())

    def test_required_runtime_paths_are_relative_and_contain_the_ui_entrypoint(self):
        self.assertIn("Sadece Çeviri/ng_app.py", REQUIRED_RUNTIME_FILES)
        for name in REQUIRED_RUNTIME_FILES:
            path = Path(name)
            self.assertFalse(path.is_absolute(), name)
            self.assertNotIn("..", path.parts, name)

    def test_missing_asset_report_contains_only_paths_still_absent(self):
        expected = [name for name in REQUIRED_RUNTIME_FILES if not (ROOT / name).is_file()]
        self.assertEqual(missing_runtime_files(ROOT), expected)


class VersionAndInstallerTests(unittest.TestCase):
    def test_version_is_one_source_for_app_tag_exe_and_win32_metadata(self):
        self.assertEqual(release_tag(), f"v{VERSION}")
        self.assertEqual(installer_filename(), f"NEXUS-Setup-v{VERSION}.exe")
        self.assertRegex(file_version(), r"^\d+\.\d+\.\d+\.\d+$")
        self.assertEqual(file_version("0.1.0-beta.1"), "0.1.0.1")
        self.assertEqual(file_version("0.1.0"), "0.1.0.65535")
        for invalid in ("", "v0.1.0", "0.1.0-beta.0", "0.1.0-beta.65535",
                        "0.1.0.exe", "0.1.0\nINJECT", "1.2", "65536.1.0"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_version(invalid)

    def test_notes_are_bilingual_and_match_exact_app_version(self):
        path = verify_notes()
        self.assertEqual(path.name, f"v{VERSION}.md")
        self.assertTrue(path.is_file())

    def test_only_a_versioned_pe_exe_can_receive_a_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / installer_filename()
            path.write_bytes(b"MZ" + b"0" * 100_000)
            self.assertEqual(verify_installer(path), path)
            checksum = write_checksum(path)
            self.assertTrue(checksum.read_text(encoding="ascii").endswith(f"  {path.name}\n"))
            with self.assertRaises(ValueError):
                verify_installer(path.with_name("NEXUS-Portable.zip"))
            path.write_bytes(b"NOT-AN-EXE" + b"0" * 100_000)
            with self.assertRaises(ValueError):
                verify_installer(path)

    def test_installer_is_per_user_and_does_not_remove_user_data(self):
        script = (ROOT / "packaging" / "nexus.iss").read_text(encoding="utf-8")
        self.assertIn("AppName=NEXUS", script)
        self.assertIn("AppId={{", script)
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn("DefaultDirName={localappdata}\\Programs\\NEXUS", script)
        self.assertIn("OutputBaseFilename=NEXUS-Setup-v{#MyAppVersion}", script)
        self.assertIn("VersionInfoVersion={#MyFileVersion}", script)
        self.assertIn("compiler:Languages\\Turkish.isl", script)
        self.assertNotIn("[UninstallDelete]\n", script)


class UserDataPathTests(unittest.TestCase):
    def test_frozen_uses_local_appdata_and_seeds_but_never_overwrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            bundle = home / "read-only bundle"
            bundle.mkdir()
            (bundle / "translator_config.json").write_text('{"clean": true}', encoding="utf-8")
            (bundle / "series_glossary.json").write_text("{}", encoding="utf-8")
            (bundle / "glossary").mkdir()
            (bundle / "glossary" / "series_glossary.json").write_text("{}", encoding="utf-8")
            (bundle / "termbase").mkdir()
            (bundle / "termbase" / "seed_base.json").write_text("{}", encoding="utf-8")
            exe = home / "Program Files" / "NEXUS" / "NEXUS.exe"
            appdata = home / "Local AppData"
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(exe)), \
                 mock.patch.object(sys, "_MEIPASS", str(bundle), create=True), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": str(appdata), "NEXUS_USER_DIR": ""}):
                self.assertEqual(nexus_paths.bundled_root(), bundle)
                self.assertEqual(nexus_paths.user_root(), appdata / "NEXUS")
                root = nexus_paths.initialize_runtime()
                self.assertEqual(root, appdata / "NEXUS")
                self.assertEqual(os.environ["NEXUS_USER_DIR"], str(root))
                self.assertTrue((root / "glossary" / "series_glossary.json").is_file())
                self.assertTrue((root / "termbase" / "seed_base.json").is_file())
                (root / "translator_config.json").write_text("USER SETTINGS", encoding="utf-8")
                (root / "user_preferences.json").write_text("PREFERENCES", encoding="utf-8")
                nexus_paths.initialize_runtime()
                self.assertEqual((root / "translator_config.json").read_text(), "USER SETTINGS")
                self.assertEqual((root / "user_preferences.json").read_text(), "PREFERENCES")
                self.assertFalse((bundle / "user_preferences.json").exists())

    def test_episode_context_follows_user_data_root(self):
        import episode_context

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(sys, "frozen", True, create=True), \
             mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}):
            self.assertEqual(episode_context._ctx_path(), str(Path(tmp) / "episode_context.json"))

    def test_portable_marker_or_explicit_override_selects_writable_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe_dir = Path(tmp) / "extracted"
            exe_dir.mkdir()
            (exe_dir / "portable.txt").touch()
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(exe_dir / "NEXUS.exe")), \
                 mock.patch.dict(os.environ, {"NEXUS_USER_DIR": "", "LOCALAPPDATA": tmp}):
                self.assertEqual(nexus_paths.user_root(), exe_dir / "userdata")
                with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(Path(tmp) / "override")}):
                    self.assertEqual(nexus_paths.user_root(), Path(tmp) / "override")

    def test_frozen_ui_config_never_creates_reports_inside_installation(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "installation"
            bundle.mkdir()
            appdata = Path(tmp) / "Local AppData"
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(bundle / "NEXUS.exe")), \
                 mock.patch.object(sys, "_MEIPASS", str(bundle), create=True), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": str(appdata), "NEXUS_USER_DIR": ""}):
                spec = importlib.util.spec_from_file_location("_ng_config_frozen_test", UI_DIR / "ng_config.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                self.assertEqual(module.BASE_DIR, str(bundle))
                self.assertEqual(module.PARENT_DIR, str(appdata / "NEXUS"))
                self.assertTrue((appdata / "NEXUS" / "reports").is_dir())
                self.assertFalse((bundle / "reports").exists())


class ReportAndNotificationTests(unittest.TestCase):
    def test_notification_exports_follow_writable_local_appdata(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            installation = home / "Installed NEXUS"
            installation.mkdir()
            data = home / "Local AppData" / "NEXUS"
            # A pre-upgrade/raw notification must not be re-exported, even if
            # callers bypass notif_bus.get_history's read-time redaction.
            history = [{"ts": 0, "type": "info", "msg": "PRIVATE-SUBTITLE-TEXT <b>"}]
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "executable", str(installation / "NEXUS.exe")), \
                 mock.patch.dict(os.environ, {"LOCALAPPDATA": str(data.parent), "NEXUS_USER_DIR": ""}):
                exported_json = export_history(history, "json")
                exported_txt = export_history(history, "txt")
            self.assertEqual(exported_json.parent, data)
            self.assertEqual(exported_txt.parent, data)
            exported = json.loads(exported_json.read_text(encoding="utf-8"))
            self.assertEqual(exported[0]["code"], "redacted")
            self.assertIn("ayrıntılar gizli", exported[0]["msg"])
            self.assertEqual(exported[0]["type"], "info")
            self.assertNotIn("PRIVATE-SUBTITLE-TEXT", exported_txt.read_text(encoding="utf-8"))
            self.assertNotIn("PRIVATE-SUBTITLE-TEXT", exported_json.read_text(encoding="utf-8"))
            self.assertFalse((installation / "_notif_export.json").exists())
            with self.assertRaises(ValueError):
                export_history(history, "html", data)

    def test_translation_copies_only_generated_reports_not_other_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            subtitles = home / "subtitles"
            subtitles.mkdir()
            report = subtitles / "show.report.html"
            report.write_text("QA report", encoding="utf-8")
            (subtitles / "private.html").write_text("private web page", encoding="utf-8")
            central = home / "NEXUS" / "reports"
            central.mkdir(parents=True)
            (subtitles / "show.ass").write_text("subtitle", encoding="utf-8")
            with mock.patch.object(ng_config, "REPORTS_CENTRAL_DIR", str(central)):
                copied = ng_config.collect_html_reports(str(subtitles / "show.ass"))
            self.assertEqual(copied, [str(central / report.name)])
            self.assertFalse((central / "private.html").exists())

    def test_qa_report_copy_matches_actual_companion_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            central = home / "data" / "reports"
            for extension in ("ass", "srt", "vtt"):
                subtitle = home / f"Example-{extension}.{extension}"
                source = report_html_path(str(subtitle))
                source.write_text(f"QA-{extension}", encoding="utf-8")
                source.with_suffix(".json").write_text("{}", encoding="utf-8")
                copied = copy_qa_report(str(subtitle), str(central))
                self.assertEqual(copied, central / source.name)
                self.assertEqual(copied.read_text(encoding="utf-8"), f"QA-{extension}")
                self.assertEqual(copied.with_suffix(".json").read_text(encoding="utf-8"), "{}")
            self.assertIsNone(copy_qa_report(str(home / "missing.ass"), str(central)))

    def test_report_server_rejects_sibling_prefix_traversal_and_non_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            reports = home / "NEXUS" / "reports"
            reports.mkdir(parents=True)
            accepted = reports / "sample.report.html"
            accepted.write_text("report", encoding="utf-8")
            secret = home / "NEXUS" / "api_keys.txt"
            secret.write_text("secret", encoding="utf-8")
            sibling = home / "NEXUS" / "reports-evil"
            sibling.mkdir()
            other = sibling / "other.report.html"
            other.write_text("not a report", encoding="utf-8")
            self.assertTrue(is_report_path_allowed(str(accepted), [str(reports)]))
            self.assertFalse(is_report_path_allowed(str(secret), [str(reports)]))
            self.assertFalse(is_report_path_allowed(str(other), [str(reports)]))
            self.assertFalse(is_report_path_allowed(str(reports / ".." / "api_keys.html"), [str(reports)]))
            self.assertFalse(is_report_path_allowed("\0", [str(reports)]))
            try:
                (reports / "linked.report.html").symlink_to(other)
            except OSError:  # symlink privileges vary on Windows
                pass
            else:
                self.assertFalse(is_report_path_allowed(str(reports / "linked.report.html"), [str(reports)]))


if __name__ == "__main__":
    unittest.main()
