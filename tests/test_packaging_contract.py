"""Fast, dependency-free checks for the PyInstaller/runtime contract."""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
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
from build_config import REQUIRED_RUNTIME_FILES, missing_runtime_files  # noqa: E402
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


class BuildInputTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
