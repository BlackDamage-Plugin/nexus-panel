"""Safety contract for every quarantined signature in the checked-in WAVE16 register."""

import hashlib
import json
from pathlib import Path
import unittest


REGISTER = (Path(__file__).resolve().parents[1] /
            'docs' / 'subtitle-intelligence' / 'research' /
            'W16_CODE_SIGNATURE_REGISTER_V1.jsonl')
RECONCILIATION = (Path(__file__).resolve().parents[1] /
                  'docs' / 'subtitle-intelligence' / 'research' /
                  'W16_CODE_SIGNATURE_RECONCILIATION_V2.jsonl')
FAMILIES = (Path(__file__).resolve().parents[1] / 'data' / 'subtitle_code_families.json')
EXPECTED_QUARANTINED = {
    ('ass_ssa', 'ass_unbalanced_brace', '<ASS_UNBALANCED_BRACE>'),
    ('ass_ssa', 'malformed_ass_event', '<MALFORMED_ASS_EVENT>'),
    ('ass_ssa', 'unknown_ass_tag', '<UNKNOWN_ASS_TAG:f>'),
    ('ass_ssa', 'unknown_ass_tag', '<UNKNOWN_ASS_TAG:ofrz>'),
    ('ass_ssa', 'unknown_ass_tag', '<UNKNOWN_ASS_TAG:xblur>'),
    ('ass_ssa', 'unknown_ass_tag', '<UNKNOWN_ASS_TAG:yblur>'),
    ('ass_ssa', 'unknown_ass_tag', '<UNKNOWN_ASS_TAG>'),
    ('srt', 'unclosed_markup_candidate', '<UNCLOSED_MARKUP_CANDIDATE>'),
    ('srt', 'unknown_markup_tag', '</UNKNOWN_TAG:ii>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:Predecir>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:Subs>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:THE>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:lndistinct>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:murmuring>'),
    ('srt', 'unknown_markup_tag', '<UNKNOWN_TAG:whispers>'),
    ('unknown(.srt)', 'unknown_candidate', '<unclassified-markup-candidate>'),
    ('unknown(.txt)', 'unknown_candidate', '{unclassified-brace-candidate}'),
    ('webvtt', 'unknown_markup_tag', '</UNKNOWN_TAG:c.japanese>'),
}


class W16CandidateSafetyRegisterTests(unittest.TestCase):
    def test_current_knowledge_crosswalk_resolves_only_documented_extension_roots(self):
        rows = [json.loads(line) for line in RECONCILIATION.read_text(encoding='utf-8').splitlines()]
        meta, signatures = rows[0], rows[1:]
        self.assertTrue(meta['reconciliation_only_not_rescan'])
        self.assertEqual(meta['derived_from'], 'W16_CODE_SIGNATURE_REGISTER_V1.jsonl')
        self.assertEqual(meta['unique_normalized_signatures'], 126)
        self.assertEqual(meta['known_family_observation_count'], 110)
        self.assertEqual(meta['remaining_historical_candidate_count'], 16)
        self.assertEqual(meta['resolved_historical_ass_candidates'], [r'\xblur', r'\yblur'])
        self.assertEqual(sum(row.get('review_state') == 'quarantined_candidate' for row in signatures), 16)
        for row in signatures:
            key = (row['format_detected'], row['classification'], row['kind'], row['canonical_pattern'])
            self.assertEqual(row['signature_id'], hashlib.sha256('\x1f'.join(key).encode()).hexdigest())
            if row['canonical_pattern'] in {r'\xblur', r'\yblur'}:
                self.assertEqual(row['kind'], 'ass_tag')
                self.assertEqual(row['classification'], 'identified_code')
                self.assertEqual(row['family_id'], 'ass.position_animation_clip_style')
                self.assertEqual(row['mechanical_action'], 'opaque_preserve')
                self.assertEqual(row['review_state'], 'known_family_observation')

    def test_all_snapshot_candidates_remain_quarantined_and_have_a_safe_action(self):
        rows = [json.loads(line) for line in REGISTER.read_text(encoding='utf-8').splitlines()]
        meta, signatures = rows[0], rows[1:]
        candidates = [row for row in signatures
                      if row.get('review_state') == 'quarantined_candidate']
        observed = {(row['format_detected'], row['kind'], row['canonical_pattern'])
                    for row in candidates}

        self.assertEqual(meta['unique_normalized_signatures'], len(signatures))
        self.assertEqual(meta['unique_normalized_signatures'], 126)
        family_rows = json.loads(FAMILIES.read_text(encoding='utf-8'))['runtime_families']
        families = {family['id']: family for family in family_rows}
        for row in signatures:
            family = families[row['family_id']]
            signature_key = (row['format_detected'], row['classification'],
                             row['kind'], row['canonical_pattern'])
            expected_id = hashlib.sha256('\x1f'.join(signature_key).encode('utf-8')).hexdigest()
            self.assertEqual(row['signature_id'], expected_id)
            self.assertEqual(row['mechanical_action'], family['translation_action'])
            self.assertEqual(row['runtime_status'], family['runtime_status'])
            self.assertEqual(row['runtime_entrypoint'], family['runtime_entrypoint'])
        self.assertEqual(observed, EXPECTED_QUARANTINED)
        self.assertEqual(len(candidates), 18)
        self.assertEqual(len({row['signature_id'] for row in candidates}), 18)
        self.assertEqual(meta['runtime_promotion'],
                         'none; candidates remain quarantined and family actions are closed-code mappings')
        self.assertFalse(meta['contains_raw_dialogue'])
        self.assertFalse(meta['contains_member_filenames'])

        for row in candidates:
            self.assertTrue(row['candidate_safety_guidance'])
            self.assertIn(row['signature_runtime_effect'], {
                'generic_fail_closed_only',
                'candidate_not_promoted; existing_family_behavior_only',
            })
            if row['family_id'] == 'unknown_or_ambiguous_candidate':
                self.assertEqual(row['signature_runtime_effect'], 'generic_fail_closed_only')
                self.assertEqual(row['mechanical_action'],
                                 'preserve_in_recognized_container_or_fail_closed_outside')
            else:
                self.assertEqual(row['signature_runtime_effect'],
                                 'candidate_not_promoted; existing_family_behavior_only')


if __name__ == '__main__':
    unittest.main()
