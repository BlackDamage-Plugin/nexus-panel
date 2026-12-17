"""Adversarial timing regressions for ASS/JP parsing hot paths."""

import ast
import importlib.util
import pathlib
import re
import sys
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ass_content_classifier as content_classifier
import ass_protection_engine as protection_engine
import ass_tags_database as tags_database
from detector import freq_tools

# Load the isolated sanitizer source without initializing unrelated processor
# dependencies, matching the existing sanitizer unit-test contract.
_SANITIZER_PATH = ROOT / "processor" / "ass_effect_sanitizer.py"
_SPEC = importlib.util.spec_from_file_location("_ass_redos_sanitizer", _SANITIZER_PATH)
_SANITIZER = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _SANITIZER
_SPEC.loader.exec_module(_SANITIZER)


def _load_static_ass_block_validator():
    """Load the QA validator definitions without importing its provider stack."""
    tree = ast.parse((ROOT / "ass_qa_checker.py").read_text(encoding="utf-8"))
    wanted = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "_STATIC_ASS_TAG_RE"
            for target in node.targets
        ):
            wanted.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "_is_static_ass_block":
            wanted.append(node)
    namespace = {"re": re}
    isolated = ast.Module(body=wanted, type_ignores=[])
    exec(compile(isolated, "ass_qa_checker.py", "exec"), namespace)
    return namespace["_is_static_ass_block"]


_IS_STATIC_ASS_BLOCK = _load_static_ass_block_validator()


class AssRegexRedosTests(unittest.TestCase):
    @staticmethod
    def _assert_under_50ms(testcase, callback, value):
        started = time.perf_counter()
        result = callback(value)
        elapsed = time.perf_counter() - started
        testcase.assertLess(elapsed, 0.05, f"matcher took {elapsed:.3f}s for {len(value)} chars")
        return result

    def test_classifier_drawing_text_scanner_is_linear(self):
        self.assertTrue(content_classifier._looks_like_drawing_command_text(" m 0 0 l 10 10 "))
        self.assertFalse(content_classifier._looks_like_drawing_command_text("m 0 0 dialogue"))
        malicious = ("m 1 1  " * 100) + "!"
        self.assertGreaterEqual(len(malicious), 500)
        self.assertFalse(self._assert_under_50ms(
            self, content_classifier._looks_like_drawing_command_text, malicious
        ))

    def test_tag_database_drawing_matcher_is_linear(self):
        malicious = ("m 1 1  " * 100) + "!"
        self.assertGreaterEqual(len(malicious), 500)
        self.assertIsNone(self._assert_under_50ms(
            self, tags_database.DRAWING_CMD_PATTERN.match, malicious
        ))
        self.assertTrue(tags_database.DRAWING_CMD_PATTERN.match("m 0 0 l 10 10"))

    def test_protection_drawing_and_number_matchers_are_linear(self):
        draw_attack = "m" + "1" * 600 + "x"
        number_attack = "1" * 600 + "x"
        self.assertIsNone(self._assert_under_50ms(
            self, protection_engine._DRAW_COMMAND_RE.search, draw_attack
        ))
        self.assertIsNone(self._assert_under_50ms(
            self, protection_engine._NUMBER_PAIRS_RE.fullmatch, number_attack
        ))
        self.assertTrue(protection_engine._DRAW_COMMAND_RE.search("m 0 0 l 10 10"))
        self.assertTrue(protection_engine._NUMBER_PAIRS_RE.fullmatch("0 0 10 10"))

    def test_ruby_scanners_reject_slash_ambiguous_input_linearly(self):
        malicious = "[" + "a/" * 350 + "x"
        self.assertGreaterEqual(len(malicious), 500)
        self.assertIsNone(self._assert_under_50ms(
            self, protection_engine._RUBY_IN_TEXT.search, malicious
        ))
        self.assertIsNotNone(protection_engine._RUBY_IN_TEXT.search("[漢字/かんじ]"))

    def test_malformed_override_braces_do_not_rescan_nested_openers(self):
        malformed = "{" * 700
        self.assertEqual(self._assert_under_50ms(
            self, tags_database.extract_tag_names_from_text, malformed
        ), set())
        self.assertEqual(self._assert_under_50ms(
            self, lambda text: freq_tools._ASS_TAG_RE.sub("", text), malformed
        ), malformed)
        self.assertIsNone(self._assert_under_50ms(
            self, freq_tools._KARAOKE_TAG_RE.search, malformed
        ))
        self.assertEqual(self._assert_under_50ms(
            self, _SANITIZER._BLOCK_RE.findall, malformed
        ), [])

    def test_qa_static_tag_validator_is_linear_and_keeps_valid_prefixes(self):
        valid = r"{\fnArial Narrow\an8\bord2}"
        self.assertTrue(_IS_STATIC_ASS_BLOCK(valid))
        malformed = "{" + (r"\fnArial   " * 70) + r"\an8x}"
        self.assertGreaterEqual(len(malformed), 500)
        self.assertFalse(self._assert_under_50ms(
            self, _IS_STATIC_ASS_BLOCK, malformed
        ))


if __name__ == "__main__":
    unittest.main()
