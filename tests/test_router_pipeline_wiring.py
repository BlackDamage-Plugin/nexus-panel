"""Regression tests proving subtitle_safety is wired to SubtitleProtectionRouter,
dedups stacked clip/animation layers, and rescues per-character `{*...}` ASS gradients.
"""
from __future__ import annotations

import re
import unittest

from subtitle_safety import protect_inline, same_control_spans, translate_cues


class RouterPipelineWiringTests(unittest.TestCase):
    def test_per_character_ass_comment_gradient_is_rescued_and_translated(self):
        line = (
            r"{\fad(280,0)\fs70\fnFutura\b0\c&HFFFFFF&\blur0.85\frz1\pos(973,927)\yshad3.5}"
            r"w{*\frz360.891}h{*\frz360.783}a{*\frz360.674}t "
            r"{*\frz360.457}t{*\frz360.348}h{*\frz360.239}e "
            r"{*\frz360.111}r{*\frz360.050}i{*\frz360.010}g{*\frz359.950}h{*\frz359.900}t "
            r"answer is"
        )
        p = protect_inline(line, dialect="ass")
        self.assertIsNone(p.reason)
        self.assertEqual(p.chunks, ("what the right answer is",))

        calls = []
        def fake_translate(batch):
            calls.append(list(batch))
            return ["doğru cevabın ne olduğunu" for _ in batch]

        out = translate_cues(fake_translate, [line], dialect="ass")
        self.assertEqual(len(calls), 1)
        self.assertIn(r"\fad(280,0)\fs70\fnFutura", out[0])
        self.assertEqual(re.sub(r"\{[^}]*\}", "", out[0]), "doğru cevabın ne olduğunu")
        self.assertIn(r"\frz", out[0])
        self.assertTrue(same_control_spans(line, out[0]))
        self.assertNotIn("what the right answer is", out[0])

    def test_36_layer_clip_gradient_dedups_to_single_api_call_and_broadcasts(self):
        layers = [
            rf"{{\clip(301,{249 + i*5},1616,{254 + i*5})\pos(960,318.6)\c&HE7FBF9&}}Time Beyond Time"
            for i in range(36)
        ]
        calls = []
        def fake_translate(batch):
            calls.append(list(batch))
            return ["Zamanın Ötesinde Zaman" for _ in batch]

        out = translate_cues(fake_translate, layers, dialect="ass")
        # All 36 layers collapsed into ONE single API chunk!
        self.assertEqual(calls, [["Time Beyond Time"]])
        self.assertEqual(len(out), 36)
        for i, line in enumerate(out):
            self.assertIn(rf"\clip(301,{249 + i*5},1616,{254 + i*5})", line)
            self.assertTrue(line.endswith("Zamanın Ötesinde Zaman"))

    def test_vtt_classed_tags_translated_via_upgraded_safety_engine(self):
        line = "<i.blue>Hello world</i>"
        def fake_translate(batch):
            return [s.replace("Hello world", "Merhaba dünya") for s in batch]

        out = translate_cues(fake_translate, [line], dialect="vtt")
        self.assertEqual(out[0], "<i.blue>Merhaba dünya</i>")

    def test_huge_vector_iclip_op_layers_are_protected_deduped_and_translated(self):
        huge_clip = "m 552.33 175 l " + " ".join(f"{550 + i} {170 + (i % 7)}" for i in range(400))
        layers = [
            rf"{{\fad(150,150)\pos(960,220)\fnTriggering Fanfares\bord2\blur0.85\iclip({huge_clip})}}"
            r'"What is the color of your soul?"'
            for _ in range(5)
        ]
        calls = []
        def fake_translate(batch):
            calls.append(list(batch))
            return ['"Ruhunun rengi ne?"' for _ in batch]

        out = translate_cues(fake_translate, layers, dialect="ass")
        self.assertEqual(calls, [['"What is the color of your soul?"']])
        self.assertEqual(len(out), 5)
        for line in out:
            self.assertIn(r"\iclip(m 552.33 175 l ", line)
            self.assertTrue(line.endswith('"Ruhunun rengi ne?"'))


if __name__ == "__main__":
    unittest.main()
