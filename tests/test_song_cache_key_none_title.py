"""Regression tests for SongPass when media_context has None/empty title."""
from __future__ import annotations

import unittest

from processor.song_detect import _make_song_cache_key


class SongCacheKeyNoneTitleTests(unittest.TestCase):
    def test_none_title_does_not_raise_type_error(self):
        key = _make_song_cache_key(
            None,
            None,
            ["Beyond time we stand together", "Shining through the night"],
            song_type="Ending Song",
        )
        self.assertIsInstance(key, str)
        self.assertTrue(key.startswith("Unknown Anime|S0|ENDINGSONG|"))

    def test_empty_title_and_none_song_type(self):
        key = _make_song_cache_key("", "", ["Line one"], song_type=None)
        self.assertIsInstance(key, str)
        self.assertTrue(key.startswith("Unknown Anime|S0|SONG|"))

    def test_normal_title_preserved(self):
        key = _make_song_cache_key(
            "Frieren - 21",
            1,
            ["Line one"],
            song_type="Opening Song",
        )
        self.assertIn("|S1|OPENINGSONG|", key)


if __name__ == "__main__":
    unittest.main()
