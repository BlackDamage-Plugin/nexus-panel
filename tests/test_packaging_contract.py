"""Fast, dependency-free checks for the PyInstaller/runtime contract."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "Sadece Çeviri"
for import_path in (UI_DIR, ROOT / "packaging"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import ng_config  # noqa: E402
from build_config import REQUIRED_RUNTIME_FILES, missing_runtime_files  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
