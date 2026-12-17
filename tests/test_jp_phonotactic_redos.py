"""Regression tests for linear-time O(N) Japanese phonotactic matching (ReDoS fix)."""

import time
import unittest

from detector.classifier import score_word
from detector.freq_tools import is_jp_phonotactic


class JpPhonotacticRedosTests(unittest.TestCase):
    def test_known_short_word_classifications(self):
        japanese_like = (
            "sakura", "arigatou", "konnichiwa", "nani", "tsukiyo", "aaaaa",
            "nanana", "shinjuku", "kyoto", "chotto", "n", "na", "nn",
            "kya", "gya", "jya", "ryu", "kanpai", "onsen", "honto", "aiueo",
            "shinbun",
        )
        non_japanese_like = ("", "hello", "world", "ab", "x", "123")
        for word in japanese_like:
            with self.subTest(word=word):
                self.assertTrue(is_jp_phonotactic(word))
        for word in non_japanese_like:
            with self.subTest(word=word):
                self.assertFalse(is_jp_phonotactic(word))

    def test_adversarial_redos_inputs_finish_immediately(self):
        # Warm up lazy frequency-DB loading before timing the O(N) matcher.
        score_word("hello")
        adversarial = [
            "a" * 40 + "x",
            "nananana" * 8 + "x",
            "kaka" * 15 + "q",
            "ououou" * 12 + "z",
            "a" * 500,
            "a" * 500 + "x",
        ]
        for word in adversarial:
            with self.subTest(length=len(word)):
                started = time.perf_counter()
                self.assertFalse(is_jp_phonotactic(word))
                self.assertLess(time.perf_counter() - started, 0.05)

                started = time.perf_counter()
                score, _ = score_word(word)
                self.assertLess(time.perf_counter() - started, 0.05)
                self.assertIsInstance(score, float)


if __name__ == "__main__":
    unittest.main()
