import json
import tempfile
import unittest
from pathlib import Path

from tools.compile_subtitle_code_registry import compile_registry


class CompileSubtitleCodeRegistryTests(unittest.TestCase):
    def test_single_scan_inventory_can_claim_hash_deduped_file_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / 'inventory.jsonl'
            output = root / 'compiled.jsonl'
            rows = [
                {'type': 'meta', 'files_scanned': 10, 'unique_source_hashes': 10,
                 'unique_signatures': 1, 'coverage_status': 'source_index_complete'},
                {'type': 'signature', 'format_detected': 'ass_ssa',
                 'classification': 'identified_code', 'kind': 'ass_tag',
                 'canonical_pattern': r'\an', 'occurrences': 30, 'files_seen': 10},
            ]
            inventory.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
            meta = compile_registry([inventory], output)
            signature = json.loads(output.read_text(encoding='utf-8').splitlines()[1])
            self.assertIn('sha256-deduplicated', meta['source_file_deduplication'])
            self.assertEqual(meta['unique_source_hashes_input_scope_sum'], 10)
            self.assertEqual(meta['scan_coverage_statuses'], ['source_index_complete'])
            self.assertEqual(signature['files_seen_in_scope'], 10)

    def test_format_specific_separators_and_sami_xml_link_without_candidate_promotion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / 'inventory.jsonl'
            output = root / 'compiled.jsonl'
            rows = [
                {'type': 'meta', 'files_scanned': 4, 'unique_signatures': 4},
                {'type': 'signature', 'format_detected': 'microdvd',
                 'classification': 'candidate_code', 'kind': 'semantic_line_separator',
                 'canonical_pattern': '<SEMANTIC_LINE_SEPARATOR>', 'occurrences': 8, 'files_seen': 1},
                {'type': 'signature', 'format_detected': 'subviewer2',
                 'classification': 'candidate_code', 'kind': 'semantic_line_separator',
                 'canonical_pattern': '<SEMANTIC_LINE_SEPARATOR>', 'occurrences': 4, 'files_seen': 1},
                {'type': 'signature', 'format_detected': 'sami',
                 'classification': 'candidate_code', 'kind': 'xml_entity_reference',
                 'canonical_pattern': '<XML_ENTITY_REFERENCE>', 'occurrences': 12, 'files_seen': 1},
                {'type': 'signature', 'format_detected': 'unknown(.txt)',
                 'classification': 'candidate_code', 'kind': 'unknown_candidate',
                 'canonical_pattern': '{unclassified-brace-candidate}',
                 'occurrences': 3, 'files_seen': 1},
            ]
            inventory.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
            compile_registry([inventory], output)
            signatures = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()[1:]]
            by_format = {row['format_detected']: row for row in signatures}
            self.assertEqual(by_format['microdvd']['family_id'], 'microdvd.frame_controls')
            self.assertEqual(by_format['microdvd']['logical_feature'], 'pipe_line_separator')
            self.assertEqual(by_format['microdvd']['mechanical_action'],
                             'preserve_controls_translate_payload_segments')
            self.assertEqual(by_format['microdvd']['candidate_safety_guidance'],
                             'candidate_only; no_signature_specific_behavior_until_review_and_tests_pass')
            self.assertEqual(by_format['subviewer2']['family_id'], 'subviewer2.timing_controls')
            self.assertEqual(by_format['subviewer2']['logical_feature'], 'br_line_separator')
            self.assertEqual(by_format['sami']['family_id'], 'sami.xml_structure')
            self.assertEqual(by_format['sami']['runtime_entrypoint'],
                             'subtitle_document.translate_sami_document')
            self.assertTrue(all(row['review_state'] == 'quarantined_candidate'
                                for row in signatures))
            self.assertTrue(all(row['signature_runtime_effect'] ==
                                'candidate_not_promoted; existing_family_behavior_only'
                                for row in signatures if row['family_id'] !=
                                'unknown_or_ambiguous_candidate'))
            unknown = by_format['unknown(.txt)']
            self.assertEqual(unknown['signature_runtime_effect'], 'generic_fail_closed_only')
            self.assertEqual(unknown['candidate_safety_guidance'],
                             'keep_file_unclassified_until_format_and_delimiter_grammar_are_validated')
            self.assertEqual(unknown['review_state'], 'quarantined_candidate')

    def test_srt_timing_anomaly_candidates_link_to_fail_closed_mechanic(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / 'inventory.jsonl'
            output = root / 'compiled.jsonl'
            rows = [
                {'type': 'meta', 'files_scanned': 4, 'unique_signatures': 3,
                 'coverage_status': 'source_index_complete'},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'srt_malformed_timing_candidate',
                 'canonical_pattern': '<SRT_MALFORMED_TIMING_CANDIDATE>',
                 'occurrences': 18, 'files_seen': 7},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'srt_timing_suffix_candidate',
                 'canonical_pattern': '<SRT_TIMING_SUFFIX_CANDIDATE>',
                 'occurrences': 4, 'files_seen': 2},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'srt_cue_boundary_candidate',
                 'canonical_pattern': '<SRT_CUE_BOUNDARY_CANDIDATE>',
                 'occurrences': 9, 'files_seen': 3},
            ]
            inventory.write_text(''.join(json.dumps(row) + '\n' for row in rows),
                                 encoding='utf-8')
            compile_registry([inventory], output)
            signatures = [json.loads(line) for line in
                          output.read_text(encoding='utf-8').splitlines()[1:]]
            self.assertEqual(len(signatures), 3)
            self.assertTrue(all(row['family_id'] == 'srt.timing_anomaly'
                                for row in signatures))
            self.assertTrue(all(row['mechanical_action'] ==
                                'preserve_ambiguous_cue_fail_closed'
                                for row in signatures))
            self.assertTrue(all(row['review_state'] == 'quarantined_candidate'
                                for row in signatures))
            self.assertTrue(all(row['runtime_entrypoint'] ==
                                'subtitle_document.translate_document'
                                for row in signatures))

    def test_srt_markup_candidates_link_to_specific_fail_safe_runtime_families(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / 'inventory.jsonl'
            output = root / 'compiled.jsonl'
            rows = [
                {'type': 'meta', 'files_scanned': 3, 'unique_signatures': 2,
                 'coverage_status': 'source_index_complete'},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'srt_ass_override_candidate',
                 'canonical_pattern': '<SRT_ASS_OVERRIDE_CANDIDATE>',
                 'occurrences': 51210, 'files_seen': 714},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'srt_inline_timestamp_candidate',
                 'canonical_pattern': '<SRT_INLINE_TIMESTAMP_CANDIDATE>',
                 'occurrences': 289588, 'files_seen': 57},
            ]
            inventory.write_text(''.join(json.dumps(row) + '\n' for row in rows),
                                 encoding='utf-8')
            compile_registry([inventory], output)
            signatures = [json.loads(line) for line in
                          output.read_text(encoding='utf-8').splitlines()[1:]]
            by_kind = {row['kind']: row for row in signatures}
            braced = by_kind['srt_ass_override_candidate']
            self.assertEqual(braced['family_id'], 'srt.braced_ass_control')
            self.assertEqual(braced['mechanical_action'],
                             'preserve_balanced_control_translate_adjacent_text_fail_closed_when_unbalanced')
            self.assertEqual(braced['runtime_entrypoint'], 'subtitle_safety.protect_inline')
            self.assertEqual(braced['candidate_safety_guidance'],
                             'preserve_balanced_brace_block_opaque; fail_closed_if_unbalanced')
            inline_time = by_kind['srt_inline_timestamp_candidate']
            self.assertEqual(inline_time['family_id'], 'srt.inline_timestamp_candidate')
            self.assertEqual(inline_time['mechanical_action'], 'preserve_ambiguous_cue_fail_closed')
            self.assertEqual(inline_time['runtime_entrypoint'], 'subtitle_safety.protect_inline')
            self.assertEqual(inline_time['candidate_safety_guidance'],
                             'fail_closed_entire_srt_cue_until_inline_timestamp_dialect_is_supported')
            self.assertTrue(all(row['review_state'] == 'quarantined_candidate'
                                for row in signatures))

    def test_deduplicates_normalized_signatures_and_links_mechanics(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / 'first.jsonl'
            second = root / 'second.jsonl'
            output = root / 'compiled.jsonl'
            first_rows = [
                {'type': 'meta', 'files_scanned': 2, 'unique_signatures': 2},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'identified_code', 'kind': 'markup_tag',
                 'canonical_pattern': '<TAG:i>', 'occurrences': 5, 'files_seen': 2},
                {'type': 'signature', 'format_detected': 'ass_ssa',
                 'classification': 'identified_code', 'kind': 'ass_tag',
                 'canonical_pattern': r'\an', 'occurrences': 4, 'files_seen': 1},
            ]
            second_rows = [
                {'type': 'meta', 'files_scanned': 1, 'unique_signatures': 2},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'identified_code', 'kind': 'markup_tag',
                 'canonical_pattern': '<TAG:i>', 'occurrences': 3, 'files_seen': 1},
                {'type': 'signature', 'format_detected': 'srt',
                 'classification': 'candidate_code', 'kind': 'unknown_markup_tag',
                 'canonical_pattern': '<UNKNOWN_TAG:x-tag>', 'occurrences': 2, 'files_seen': 1},
            ]
            for path, rows in ((first, first_rows), (second, second_rows)):
                path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')

            meta = compile_registry([first, second], output)
            records = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
            signatures = {row['canonical_pattern']: row for row in records[1:]}
            markup = signatures['<TAG:i>']
            self.assertEqual(meta['unique_normalized_signatures'], 3)
            self.assertEqual(markup['observed_occurrences_in_scope'], 8)
            self.assertEqual(markup['files_seen_in_scope'], 3)
            self.assertEqual(markup['family_id'], 'inline.markup_entities')
            self.assertEqual(markup['runtime_entrypoint'], 'subtitle_safety.protect_inline')
            self.assertEqual(signatures[r'\an']['logical_feature'], 'alignment')
            candidate = signatures['<UNKNOWN_TAG:x-tag>']
            self.assertEqual(candidate['review_state'], 'quarantined_candidate')
            self.assertEqual(candidate['family_id'], 'inline.markup_entities')
            self.assertEqual(candidate['signature_runtime_effect'],
                             'candidate_not_promoted; existing_family_behavior_only')
            self.assertEqual(candidate['candidate_safety_guidance'],
                             'keep_opaque_or_fail_closed_until_lexeme_and_adjacent_text_are_reviewed')
            self.assertEqual(records[0]['source_file_deduplication'],
                             'not proven across multiple inventory inputs; input scopes are summed')
            self.assertFalse(records[0]['contains_raw_dialogue'])
            self.assertFalse(records[0]['contains_member_filenames'])


if __name__ == '__main__':
    unittest.main()
