"""Regression tests for linear-time O(N) Japanese phonotactic matching (ReDoS fix)."""

import time
import unittest

from detector.classifier import score_word
from detector.freq_tools import _JP_PHONOTACTIC, is_jp_phonotactic


class JpPhonotacticRedosTests(unittest.TestCase):
    def test_equivalence_with_legacy_regex_on_short_words(self):
        samples = [
            "",
            "sakura",
            "arigatou",
            "konnichiwa",
            "nani",
            "tsukiyo",
            "hello",
            "world",
            "aaaaa",
            "nanana",
            "shinjuku",
            "kyoto",
            "chotto",
            "n",
            "na",
            "nn",
            "ab",
            "x",
            "123",
            "kya",
            "gya",
            "jya",
            "ryu",
            "kanpai",
            "onsen",
            "honto",
            "aiueo",
            "shinbun",
        ]
        for word in samples:
            with self.subTest(word=word):
                self.assertEqual(
                    is_jp_phonotactic(word),
                    bool(_JP_PHONOTACTIC.match(word)),
                )

    def test_adversarial_redos_inputs_finish_immediately(self):
        # Warm up lazy frequency-DB loading before timing the O(N) matcher.
        score_word("hello")
        adversarial = [
            "a" * 40 + "x",
            "nananana" * 8 + "x",
            "kaka" * 15 + "q",
            "ououou" * 12 + "z",
            "a" * 500,
        ]
        t0 = time.perf_counter()
        for word in adversarial:
            self.assertFalse(is_jp_phonotactic(word))
            score, _ = score_word(word)
            self.assertIsInstance(score, float)
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    unittest.main()
