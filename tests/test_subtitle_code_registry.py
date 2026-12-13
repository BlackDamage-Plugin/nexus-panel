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
        self.assertEqual(checked['grammar_family_count'], 10)
        self.assertEqual(checked['entry_count'], len(ASS_TAG_DATABASE) + 10)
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


if __name__ == '__main__':
    unittest.main()
