"""Regression tests for PyInstaller frozen-mode constants and MKV track analysis."""
from __future__ import annotations

import ast
import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CONSTANTS_PATH = ROOT / "media_id" / "constants.py"
MANUAL_TRANSLATOR_PATH = ROOT / "Sadece Çeviri" / "manual_translator.py"


class FrozenMediaIdTests(unittest.TestCase):
    def test_media_id_constants_imports_cleanly_when_frozen(self):
        with tempfile.TemporaryDirectory(prefix="nexus-frozen-media-id-") as tmp:
            with (
                mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}, clear=False),
                mock.patch.object(sys, "frozen", True, create=True),
            ):
                spec = importlib.util.spec_from_file_location(
                    "_test_media_id_constants_frozen", CONSTANTS_PATH
                )
                assert spec is not None and spec.loader is not None
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)

                self.assertEqual(Path(mod._SCRIPT_DIR).resolve(), Path(tmp).resolve())
                self.assertEqual(Path(mod._CONFIG_DIR).resolve(), Path(tmp).resolve())
                self.assertEqual(
                    Path(mod.CONFIG_FILE).resolve(),
                    (Path(tmp) / "translator_config.json").resolve(),
                )
                self.assertEqual(
                    Path(mod.CACHE_FILE).resolve(),
                    (Path(tmp) / "anime_context_cache.json").resolve(),
                )

    def test_no_frozen_if_else_branch_misses_variable_assignment(self):
        missing: list[str] = []
        for py_file in sorted(ROOT.rglob("*.py")):
            if ".git" in py_file.parts or "tests" in py_file.parts:
                continue
            source = py_file.read_text(encoding="utf-8")
            if "getattr(sys" not in source or "frozen" not in source:
                continue
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.If) and node.orelse:
                    test_src = ast.unparse(node.test)
                    if "frozen" in test_src:
                        body_assigns = {
                            t.id
                            for s in node.body
                            if isinstance(s, ast.Assign)
                            for t in s.targets
                            if isinstance(t, ast.Name)
                        }
                        else_assigns = {
                            t.id
                            for s in node.orelse
                            if isinstance(s, ast.Assign)
                            for t in s.targets
                            if isinstance(t, ast.Name)
                        }
                        diff = sorted(else_assigns - body_assigns)
                        if diff:
                            missing.append(
                                f"{py_file.relative_to(ROOT)}:{node.lineno} missing {diff}"
                            )
        self.assertEqual(missing, [], f"Frozen branches missing variables: {missing}")

    def test_manual_translator_imports_score_subtitle_file_in_video_track_block(self):
        source = MANUAL_TRANSLATOR_PATH.read_text(encoding="utf-8")
        marker = "if is_video:"
        idx = source.find(marker)
        self.assertGreater(idx, 0)
        video_block = source[idx : idx + 2500]
        self.assertIn("from subtitle_tracks import (", video_block)
        self.assertIn("score_subtitle_file", video_block.split("extract_all_tracks")[1][:400])


if __name__ == "__main__":
    unittest.main()
