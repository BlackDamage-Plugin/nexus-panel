"""Prompt edits in an installed build go to user data, not the read-only EXE."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Sadece Çeviri'))
from pages import settings


class PromptTemplateTests(unittest.TestCase):
    def test_frozen_style_user_override_preserves_examples_and_never_edits_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, data = Path(tmp) / 'Read Only Bundle', Path(tmp) / 'Local AppData' / 'NEXUS'
            bundle.mkdir()
            bundled = bundle / 'prompt_template.json'
            original = {'system_prompt': 'bundled default', 'few_shot_examples': [{'example': 'keep me'}]}
            bundled.write_text(json.dumps(original), encoding='utf-8')
            with mock.patch.object(settings, 'bundled_root', return_value=bundle), \
                 mock.patch.object(settings, 'user_root', return_value=data):
                self.assertEqual(settings._prompt_template_path(), data / 'prompt_template.json')
                self.assertEqual(settings._load_prompt_template('previous config'), {})
                self.assertEqual(settings._load_prompt_template(), original)
                self.assertIsNone(settings._save_prompt_template('new user prompt'))
                saved = json.loads((data / 'prompt_template.json').read_text(encoding='utf-8'))
                self.assertEqual(saved['system_prompt'], 'new user prompt')
                self.assertEqual(saved['few_shot_examples'], original['few_shot_examples'])
                self.assertEqual(settings._load_prompt_template('previous config'), saved)
                self.assertEqual(json.loads(bundled.read_text(encoding='utf-8')), original)

    def test_source_mode_saved_config_wins_over_bundled_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            bundled = bundle / 'prompt_template.json'
            bundled.write_text('{"system_prompt":"bundled default"}', encoding='utf-8')
            with mock.patch.object(settings, 'bundled_root', return_value=bundle), \
                 mock.patch.object(settings, 'user_root', return_value=bundle):
                self.assertEqual(settings._load_prompt_template('saved config'), {})
                self.assertEqual(settings._load_prompt_template()['system_prompt'], 'bundled default')
                self.assertIsNone(settings._save_prompt_template('new config prompt'))
                self.assertIn('bundled default', bundled.read_text(encoding='utf-8'))

    def test_corrupt_user_override_does_not_get_silently_replaced(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle, data = Path(tmp) / 'bundle', Path(tmp) / 'data'
            bundle.mkdir()
            data.mkdir()
            (bundle / 'prompt_template.json').write_text('{"system_prompt":"default"}', encoding='utf-8')
            override = data / 'prompt_template.json'
            override.write_text('{invalid json', encoding='utf-8')
            with mock.patch.object(settings, 'bundled_root', return_value=bundle), \
                 mock.patch.object(settings, 'user_root', return_value=data), \
                 mock.patch.object(settings, 'record') as record:
                error = settings._save_prompt_template('new config prompt')
                self.assertIsInstance(error, ValueError)
                self.assertEqual(override.read_text(encoding='utf-8'), '{invalid json')
                record.assert_called_once()
                self.assertEqual(record.call_args.args, ('ui_action_failed',))
                self.assertNotIn('new config prompt', str(record.call_args))


if __name__ == '__main__':
    unittest.main()
