import json
import tempfile
import unittest
from pathlib import Path

from ass_tags_database import ASS_TAG_DATABASE
from tools.build_subtitle_code_registry import build_registry


class SubtitleCodeRegistryTests(unittest.TestCase):
    def test_checked_in_registry_is_deterministic_and_covers_ass_database(self):
        root = Path(__file__).resolve().parents[1]
        checked = json.loads((root / 'data' / 'subtitle_code_registry.json').read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as directory:
            generated_path = Path(directory) / 'registry.json'
            generated = build_registry(generated_path)
            generated_file = json.loads(generated_path.read_text(encoding='utf-8'))
        self.assertEqual(generated_file, checked)
        self.assertEqual(checked['known_ass_tag_count'], len(ASS_TAG_DATABASE))
        self.assertEqual(checked['grammar_family_count'], 13)
        self.assertEqual(checked['entry_count'], len(ASS_TAG_DATABASE) + 13)
        ass = {row['code']: row for row in checked['runtime_families']
               if row['kind'] == 'ass_tag'}
        self.assertEqual(set(ass), set(ASS_TAG_DATABASE))
        self.assertEqual(ass[r'\N']['family_id'], 'ass.text_escape')
        self.assertEqual(ass[r'\N']['mechanical_action'],
                         'preserve_separator_and_translate_adjacent_text')
        self.assertEqual(ass[r'\p']['family_id'], 'ass.drawing_mode')
        self.assertEqual(ass[r'\k']['family_id'], 'ass.karaoke_timing')
        self.assertEqual(ass[r'\K']['family_id'], 'ass.karaoke_timing')
        self.assertNotEqual(ass[r'\k']['id'], ass[r'\K']['id'])
        self.assertTrue(all(not row['dynamic_rule'] for row in checked['runtime_families']))
        srt = next(row for row in checked['runtime_families']
                   if row['id'] == 'srt.cue_timing')
        self.assertIn('comma-or-period millisecond timestamp separators preserved verbatim',
                      srt['logical_feature'])
        self.assertEqual(srt['runtime_entrypoint'], 'subtitle_document.translate_document')
        anomaly = next(row for row in checked['runtime_families']
                       if row['id'] == 'srt.timing_anomalies')
        self.assertEqual(anomaly['family_id'], 'srt.timing_anomaly')
        self.assertEqual(anomaly['mechanical_action'],
                         'preserve_ambiguous_cue_fail_closed')
        self.assertIn('unknown nonblank timing suffixes remain quarantined',
                      anomaly['logical_feature'])
        braced = next(row for row in checked['runtime_families']
                      if row['id'] == 'srt.braced_ass_controls')
        self.assertEqual(braced['family_id'], 'srt.braced_ass_control')
        self.assertEqual(braced['mechanical_action'],
                         'preserve_balanced_control_translate_adjacent_text_fail_closed_when_unbalanced')
        self.assertEqual(braced['runtime_entrypoint'], 'subtitle_safety.protect_inline')
        inline_time = next(row for row in checked['runtime_families']
                           if row['id'] == 'srt.inline_timestamp_candidate')
        self.assertEqual(inline_time['family_id'], 'srt.inline_timestamp_candidate')
        self.assertEqual(inline_time['mechanical_action'], 'preserve_ambiguous_cue_fail_closed')
        self.assertEqual(inline_time['runtime_entrypoint'], 'subtitle_safety.protect_inline')


if __name__ == '__main__':
    unittest.main()
