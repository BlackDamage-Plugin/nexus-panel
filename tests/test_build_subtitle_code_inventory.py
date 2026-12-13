import json
import tempfile
import unittest
from pathlib import Path

import pytest

from tools.build_subtitle_code_inventory import build_inventory


@pytest.fixture(autouse=True)
def _isolate_local_ass_tag_telemetry(monkeypatch, tmp_path):
    import subtitle_syntax_registry as registry

    registry.flush_ass_tag_candidates()
    monkeypatch.setenv('NEXUS_USER_DIR', str(tmp_path))
    registry.invalidate_registry_cache()
    yield
    registry.flush_ass_tag_candidates()


class BuildSubtitleCodeInventoryTests(unittest.TestCase):
    def test_inventory_uses_runtime_families_and_quarantines_collisions(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            catalog = root / 'catalog.jsonl'
            manifest = root / 'manifest.jsonl'
            output = root / 'inventory.jsonl'
            rows = [
                {'type': 'meta', 'total_unique_patterns': 6, 'total_pattern_occurrences': 19},
                {'kind': 'ass_tag', 'pattern': r'\an', 'occurrences': 8, 'files_seen': 2,
                 'example_locations': [{'file': '/private/name.ass', 'line': 4}]},
                {'kind': 'unknown_or_rare_ass_token', 'pattern': r'\bord0', 'occurrences': 5,
                 'files_seen': 2},
                {'kind': 'unknown_or_rare_ass_token', 'pattern': r'\Nto', 'occurrences': 2,
                 'files_seen': 1},
                {'kind': 'angle_tag', 'pattern': '<i>', 'occurrences': 2, 'files_seen': 1},
                {'kind': 'music_symbol', 'pattern': 'music', 'occurrences': 1, 'files_seen': 1},
                {'kind': 'ass_tag', 'pattern': r'\vr', 'occurrences': 1, 'files_seen': 1}, 
            ]
            catalog.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
            manifest.write_text(json.dumps({'type': 'meta', 'checked_line_by_line_count': 1}) + '\n', encoding='utf-8')

            summary = build_inventory(
                catalog, manifest, output,
                Path(__file__).resolve().parents[1] / 'data' / 'subtitle_code_families.json')
            result = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(summary['signature_rows'], 6)
            self.assertEqual(summary['occurrences'], 19)
            by_pattern = {row['observed_pattern']: row for row in result[1:]}
            self.assertEqual(by_pattern[r'\an']['family_id'], 'ass.override_block')
            self.assertEqual(by_pattern[r'\bord0']['classification'], 'recognized_parameter_variant')
            self.assertEqual(by_pattern[r'\Nto']['classification'], 'collision_candidate')
            self.assertEqual(by_pattern['<i>']['family_id'], 'inline.markup_entities')
            self.assertEqual(by_pattern['music']['classification'], 'content_not_syntax')
            self.assertEqual(by_pattern[r'\vr']['classification'], 'candidate')
            self.assertEqual(by_pattern[r'\vr']['runtime_entrypoint'], 'subtitle_safety.protect_inline')
            serialized = output.read_text(encoding='utf-8')
            self.assertNotIn('/private/name.ass', serialized)
            self.assertNotIn('example_locations', serialized)
            self.assertEqual(result[0]['runtime_rule_promotion'], 'forbidden_without_review')
            self.assertTrue(result[0]['candidate_patterns_may_contain_dialogue_or_personal_text'])
            self.assertFalse(result[0]['contains_source_paths'])
            self.assertFalse(result[0]['contains_full_subtitle_lines'])

    def test_data_registry_has_explicitly_distinct_supported_and_unknown_policies(self):
        data_path = Path(__file__).resolve().parents[1] / 'data' / 'subtitle_code_families.json'
        data = json.loads(data_path.read_text(encoding='utf-8'))
        families = {entry['id']: entry for entry in data['runtime_families']}
        self.assertEqual(families['ass.override_block']['translation_action'], 'opaque_preserve')
        self.assertEqual(families['ass.karaoke_timing']['translation_action'], 'preserve_cue_fail_closed')
        self.assertEqual(families['unknown_or_ambiguous_candidate']['runtime_status'],
                         'generic_protection_not_promoted_as_specific_rule')
        self.assertEqual(families['unknown_or_ambiguous_candidate']['translation_action'],
                         'preserve_in_recognized_container_or_fail_closed_outside')
        self.assertEqual(families['broadcast_binary_or_unimplemented']['runtime_status'], 'not_supported')

    def test_every_claimed_runtime_entrypoint_exists(self):
        import importlib
        data_path = Path(__file__).resolve().parents[1] / 'data' / 'subtitle_code_families.json'
        data = json.loads(data_path.read_text(encoding='utf-8'))
        for family in data['runtime_families']:
            for entrypoint in family['runtime_entrypoint'].split(', '):
                module_name, attribute = entrypoint.rsplit('.', 1)
                module = importlib.import_module(module_name)
                self.assertTrue(hasattr(module, attribute), entrypoint)

    def test_v10_ass_code_families_are_handled_by_live_translation_boundary(self):
        from subtitle_safety import protect_inline

        expected_text = {
            r'{\an5}Hello': ('Hello', None),
            r'{\bord0}Hello': ('Hello', None),
            r'{\blur1}Hello': ('Hello', None),
            r'{\vr40}Hello': ('Hello', None),  # unknown extension: whole block still opaque
            r'\Nto': ('to', None),  # only the two-character escape is protected
            r'{\k20}Hello': ('', 'timed ASS karaoke'),
            r'{\p1}m 0 0 l 10 10': ('', 'ASS drawing mode'),
        }
        for source, (chunk, reason) in expected_text.items():
            with self.subTest(source=source):
                protected = protect_inline(source, dialect='ass')
                self.assertEqual(protected.reason, reason)
                self.assertEqual(' '.join(protected.chunks), chunk)
                if reason is None and '{' in source:
                    self.assertEqual(protected.rebuild(['Merhaba']), source.replace('Hello', 'Merhaba'))


if __name__ == '__main__':
    unittest.main()
