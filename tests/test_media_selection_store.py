"""Tests for persistent pre-translation media selection store & confidence gate."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from media_selection_store import (
    assess_path_confidence,
    build_selectable_items_from_metadata,
    is_generic_folder,
    render_selected_context_text,
    resolve_selection_for_path,
    save_user_selection,
)


class MediaSelectionStoreTests(unittest.TestCase):
    def test_episode_only_filename_in_downloads_triggers_pause_confirmation(self):
        with tempfile.TemporaryDirectory(prefix="nexus-sel-") as tmp:
            fake_path = str(Path(tmp) / "Downloads" / "E21 - Beyond Time.mkv")
            res = assess_path_confidence(fake_path, root=tmp)
            self.assertTrue(res["needs_confirmation"])
            self.assertFalse(res["default_save_for_folder"])
            self.assertEqual(res["parsed"].get("episode_title_hint"), "Beyond Time")

    def test_clear_series_filename_does_not_pause(self):
        with tempfile.TemporaryDirectory(prefix="nexus-sel-") as tmp:
            fake_path = str(Path(tmp) / "Sword Art Online II" / "Sword Art Online II - S02E21.mkv")
            res = assess_path_confidence(fake_path, root=tmp)
            self.assertFalse(res["needs_confirmation"])
            self.assertTrue(res["default_save_for_folder"])

    def test_save_and_resolve_folder_selection_covers_other_episodes(self):
        with tempfile.TemporaryDirectory(prefix="nexus-sel-") as tmp:
            series_dir = Path(tmp) / "SAO_S2"
            series_dir.mkdir()
            ep21 = str(series_dir / "E21 - Beyond Time.mkv")
            ep22 = str(series_dir / "E22 - Mother's Rosario.mkv")

            meta = {
                "title": "Sword Art Online II",
                "native_title": "ソードアート・オンラインII",
                "media_type": "anime",
                "year": 2014,
                "genres": ["Action", "Adventure", "Fantasy"],
                "characters": [
                    {"name": "Kirito", "gender": "male", "role": "main"},
                    {"name": "Asuna", "gender": "female", "role": "main"},
                    {"name": "Yuuki Konno", "gender": "female", "role": "main"},
                ],
                "source": "AniList",
            }
            items = build_selectable_items_from_metadata(
                meta, season=2, episode=21, fetch_extended_lore=False
            )
            # Deselect one item to verify selective rendering
            for it in items:
                if it["source_name"] == "Kirito":
                    it["selected"] = False

            saved = save_user_selection(
                ep21,
                meta,
                selected_items=items,
                season=2,
                episode=21,
                save_for_folder=True,
                root=tmp,
            )
            self.assertEqual(saved["title"], "Sword Art Online II")
            self.assertIn("Asuna [female]", saved["context_text"])
            self.assertNotIn("Kirito [male]", saved["context_text"])

            # Exact file hit
            hit21 = resolve_selection_for_path(ep21, root=tmp)
            self.assertIsNotNone(hit21)
            self.assertEqual(hit21["_matched_scope"], "file")

            # Another episode in the same folder inherits the saved folder selection!
            hit22 = resolve_selection_for_path(ep22, root=tmp)
            self.assertIsNotNone(hit22)
            self.assertEqual(hit22["_matched_scope"], "folder")
            self.assertEqual(hit22["title"], "Sword Art Online II")

            # Confidence gate now passes automatically without pausing again!
            gate22 = assess_path_confidence(ep22, root=tmp)
            self.assertFalse(gate22["needs_confirmation"])

    def test_generic_folder_detection(self):
        self.assertTrue(is_generic_folder(r"C:\Users\Administrator\Downloads"))
        self.assertTrue(is_generic_folder(r"C:\Users\Administrator\Desktop"))
        self.assertFalse(is_generic_folder(r"D:\Anime\Sword Art Online II"))

    def test_render_selected_context_respects_max_chars(self):
        meta = {"title": "Test Series", "media_type": "anime"}
        items = [
            {"category": "character", "source_name": f"Char{i}", "description": "x" * 50, "selected": True}
            for i in range(40)
        ]
        rendered = render_selected_context_text(meta, items, max_chars=300)
        self.assertLessEqual(len(rendered), 300)


if __name__ == "__main__":
    unittest.main()
