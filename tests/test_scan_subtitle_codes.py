import gzip
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.scan_subtitle_codes import (_canonical, _compact_report, _inventory_key,
                                       scan_bytes, scan_inputs)


class SubtitleCodeScannerTests(unittest.TestCase):
    def test_ass_fields_tags_escapes_and_dialogue_are_partitioned(self):
        source = (
            '[Script Info]\nTitle: private title\n[Events]\n'
            'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
            r'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello {\an5\blur1}world\Nto' + '\n'
        ).encode('utf-8')
        result = scan_bytes(source, 'sample.ass')
        report = result['report']
        self.assertEqual(report['format_detected'], 'ass_ssa')
        self.assertTrue(report['partition_complete'])
        segments = report['segments']
        text_segments = [x for x in segments if x['classification'] == 'translatable_text']
        text_hashes = {x['surface_sha256'] for x in text_segments}
        self.assertIn(hashlib.sha256(b'Hello ').hexdigest(), text_hashes)
        self.assertIn(hashlib.sha256(b'world').hexdigest(), text_hashes)
        self.assertIn(hashlib.sha256(b'to').hexdigest(), text_hashes)
        kinds = {x['kind'] for x in report['findings']}
        self.assertTrue({'ass_event_metadata', 'ass_override_block', 'ass_tag', 'ass_escape'} <= kinds)
        serialized = json.dumps(report)
        self.assertNotIn('private title', serialized)
        self.assertNotIn('Hello ', serialized)

    def test_compact_span_mode_matches_standard_compact_report(self):
        source = (
            '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
            'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hi {\\an5}there\\Nnext\n'
        ).encode()
        standard = scan_bytes(source, 'sample.ass', include_segment_hashes=False)
        compact = scan_bytes(source, 'sample.ass', include_segment_hashes=False,
                             include_public_findings=False, compact_spans=True)
        standard_out = _compact_report(standard['report'], standard['_findings'], standard['_text'])
        compact_out = _compact_report(compact['report'], compact['_findings'], compact['_text'],
                                      compact_segments=True)
        self.assertTrue(compact['report']['partition_complete'])
        self.assertEqual(standard_out['findings'], compact_out['findings'])
        self.assertEqual(standard_out['segments'], compact_out['segments'])
        self.assertEqual(standard['report']['segment_counts'], compact['report']['segment_counts'])

    def test_inventory_keeps_markup_identity_and_dialect_scope(self):
        self.assertEqual(_canonical('markup_tag', '<i>', 'srt'), '<TAG:i>')
        self.assertEqual(_canonical('markup_tag', '</i>', 'srt'), '</TAG:i>')
        self.assertEqual(_canonical('unknown_markup_tag', '<vendor-code x="1">', 'srt'),
                         '<UNKNOWN_TAG:vendor-code>')
        self.assertEqual(_canonical('unknown_ass_tag', r'\vendor7', 'ass'),
                         '<UNKNOWN_ASS_TAG:vendor>')
        finding = {'classification': 'identified_code', 'kind': 'markup_tag',
                   'start': 0, 'end': 3}
        srt_key = _inventory_key('srt', finding, '<i>')
        vtt_key = _inventory_key('webvtt', finding, '<i>')
        self.assertNotEqual(srt_key, vtt_key)
        self.assertEqual(srt_key[3], '<TAG:i>')

    def test_ass_newline_escape_does_not_absorb_the_following_dialogue(self):
        line = 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,First' + chr(92) + 'NBeautiful'
        source = ('[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
                  + line + '\n').encode()
        report = scan_bytes(source, 'sample.ass')['report']
        codes = [x for x in report['findings'] if x['kind'] == 'ass_escape']
        text_seg = [x for x in report['segments'] if x['classification'] == 'translatable_text']
        self.assertEqual(len(codes), 1)
        self.assertTrue(any(x['surface_sha256'] == hashlib.sha256(b'Beautiful').hexdigest() for x in text_seg))

    def test_ass_event_without_a_valid_text_field_is_an_unresolved_candidate(self):
        source = (b'[Script Info]\n[Events]\nFormat: Text\n'
                  b'Dialogue: code-shaped content\n')
        report = scan_bytes(source, 'malformed.ass')['report']
        self.assertEqual(report['format_detected'], 'ass_ssa')
        self.assertTrue(any(x['kind'] == 'malformed_ass_event' and
                            x['classification'] == 'candidate_code'
                            for x in report['findings']))
        self.assertFalse(any(x['classification'] == 'translatable_text'
                             for x in report['segments']))

    def test_srt_cue_timing_markup_and_unknown_markup_are_distinct(self):
        source = b'1\n00:00:01,000 --> 00:00:02,000\n<i>Hello</i> <oddtag>world</oddtag>\n'
        report = scan_bytes(source, 'sample.srt')['report']
        self.assertEqual(report['format_detected'], 'srt')
        self.assertTrue(any(x['kind'] == 'cue_timestamp' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'markup_tag' and x['classification'] == 'identified_code'
                            for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'unknown_markup_tag' and x['classification'] == 'candidate_code'
                            for x in report['findings']))
        self.assertTrue(any(x['classification'] == 'translatable_text' for x in report['segments']))
        self.assertTrue(report['partition_complete'])

    def test_url_in_caption_is_classified_as_local_code_not_payload(self):
        source = b'1\n00:00:01,000 --> 00:00:02,000\nVisit www.example.test now\n'
        report = scan_bytes(source, 'url.srt')['report']
        url_hash = hashlib.sha256(b'www.example.test').hexdigest()

        assert any(x['kind'] == 'url_literal' and
                   x['classification'] == 'identified_code' and
                   x['surface_sha256'] == url_hash for x in report['findings'])
        assert not any(x['surface_sha256'] == url_hash and
                       x['classification'] == 'translatable_text'
                       for x in report['segments'])

    def test_srt_multiple_cues_without_blank_separators_split_at_valid_timings(self):
        source = (b'813\n00:00:01,000 --> 00:00:02,000\nFirst cue\n'
                  b'814\n00:00:02,000 --> 00:00:03,000\nSecond cue\n')
        report = scan_bytes(source, 'merged.srt')['report']
        timestamps = [x for x in report['findings'] if x['kind'] == 'cue_timestamp']
        ids = [x for x in report['findings'] if x['kind'] == 'cue_identifier']
        texts = [x['surface_sha256'] for x in report['segments']
                 if x['classification'] == 'translatable_text']

        assert report['partition_complete']
        assert len(timestamps) == 2 and len(ids) == 2
        assert hashlib.sha256(b'First cue').hexdigest() in texts
        assert hashlib.sha256(b'Second cue').hexdigest() in texts
        assert not any(x['kind'] == 'timing_arrow_in_payload_candidate'
                       for x in report['findings'])

    def test_malformed_srt_timing_arrow_is_quarantined_inside_caption_payload(self):
        source = (b'1\n00:00:01,000 --> 00:00:03,000\n'
                  b'01:12:08:257 --> 01:12:10:000\n')
        report = scan_bytes(source, 'sample.srt')['report']

        assert any(x['kind'] == 'timing_arrow_in_payload_candidate' and
                   x['classification'] == 'candidate_code'
                   for x in report['findings'])
        assert not any(x['classification'] == 'translatable_text' and
                       x['start'] == 31 for x in report['segments'])

    def test_literal_editorial_reference_partitions_title_from_preserved_reference(self):
        source = "1\n00:00:01,000 --> 00:00:02,000\n<O’Brien's Chronicle 13:1-4>\n".encode()
        report = scan_bytes(source, 'sample.srt')['report']
        findings = report['findings']
        title_hash = hashlib.sha256("O’Brien's Chronicle".encode()).hexdigest()
        reference_hash = hashlib.sha256(b' 13:1-4').hexdigest()

        self.assertTrue(report['partition_complete'])
        self.assertTrue(any(x['classification'] == 'translatable_text' and
                            x['surface_sha256'] == title_hash for x in report['segments']))
        self.assertTrue(any(x['kind'] == 'editorial_reference_title' and
                            x['classification'] == 'translatable_text' and
                            x['surface_sha256'] == title_hash for x in findings))
        self.assertTrue(any(x['kind'] == 'editorial_reference_value' and
                            x['classification'] == 'identified_code' and
                            x['surface_sha256'] == reference_hash for x in findings))
        self.assertFalse(any(x['kind'] == 'unclosed_markup_candidate' for x in findings))
        self.assertNotIn("O’Brien's Chronicle", json.dumps(report))

    def test_vtt_header_note_cue_settings_and_inline_timestamp(self):
        source = (b'WEBVTT\n\nNOTE timing-looking note\n00:00:01.000 --> 00:00:02.000\nkeep as note\n\n'
                  b'cue-1\n00:00:03.000 --> 00:00:04.000 align:start\n<v Amy>Hello <00:00:03.500>world</v>\n')
        report = scan_bytes(source, 'sample.vtt')['report']
        self.assertEqual(report['format_detected'], 'webvtt')
        self.assertTrue(any(x['kind'] == 'webvtt_metadata_block' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'vtt_inline_timestamp' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'cue_timestamp' for x in report['findings']))

    def test_webvtt_class_open_tag_is_known_but_nonstandard_close_stays_candidate(self):
        source = (b'WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n'
                  b'<c.japanese>Hello</c>\n\n'
                  b'00:00:01.000 --> 00:00:02.000\n<c.japanese>Again</c.japanese>\n')
        report = scan_bytes(source, 'sample.vtt')['report']
        findings = report['findings']
        self.assertTrue(any(x['kind'] == 'markup_tag' and
                            x['classification'] == 'identified_code' and
                            _canonical(x['kind'], source[x['start']:x['end']].decode(), 'webvtt') ==
                            '<TAG:c.japanese>' for x in findings))
        self.assertTrue(any(x['kind'] == 'unknown_markup_tag' and
                            x['classification'] == 'candidate_code' and
                            _canonical(x['kind'], source[x['start']:x['end']].decode(), 'webvtt') ==
                            '</UNKNOWN_TAG:c.japanese>' for x in findings))

    def test_sami_and_ttml_separate_markup_metadata_and_caption_text(self):
        sami = b'<SAMI><HEAD><STYLE>.x { color:red }</STYLE></HEAD><BODY><SYNC Start=1><P>Hello</P></SYNC></BODY></SAMI>'
        sami_report = scan_bytes(sami, 'sample.smi')['report']
        self.assertEqual(sami_report['format_detected'], 'sami')
        self.assertTrue(any(x['classification'] == 'translatable_text' and
                            x['surface_sha256'] == hashlib.sha256(b'Hello').hexdigest()
                            for x in sami_report['segments']))
        self.assertFalse(any(x['kind'] == 'unknown_markup_tag'
                             for x in sami_report['findings']))
        ttml = b'<tt xmlns="http://www.w3.org/ns/ttml"><body><p begin="1s">Hello</p></body></tt>'
        ttml_report = scan_bytes(ttml, 'sample.ttml')['report']
        self.assertEqual(ttml_report['format_detected'], 'ttml_dfxp')
        self.assertTrue(any(x['kind'] == 'xml_tag' for x in ttml_report['findings']))
        self.assertTrue(any(x['classification'] == 'translatable_text' for x in ttml_report['segments']))

    def test_youtube_timedtext_ytt_partitions_timing_markup_and_caption_text(self):
        source = (b'<transcript><text start="0.0" dur="2.5">Hello &amp; '
                  b'<s>world</s></text></transcript>')
        report = scan_bytes(source, 'sample.ytt')['report']
        self.assertEqual(report['format_detected'], 'youtube_timedtext')
        self.assertTrue(report['partition_complete'])
        self.assertTrue(any(x['kind'] == 'xml_tag' for x in report['findings']))
        text_hashes = {x['surface_sha256'] for x in report['segments']
                       if x['classification'] == 'translatable_text'}
        self.assertIn(hashlib.sha256(b'Hello ').hexdigest(), text_hashes)
        self.assertIn(hashlib.sha256(b'world').hexdigest(), text_hashes)
        self.assertTrue(any(x['kind'] == 'xml_entity_reference'
                            for x in report['findings']))
        malformed = scan_bytes(b'<transcript><text>unsafe</text></transcript>',
                               'bad.ytt')['report']
        self.assertTrue(malformed['format_detected'].startswith('unknown('))
        self.assertFalse(any(x['classification'] == 'translatable_text'
                             for x in malformed['segments']))

    def test_microdvd_subviewer_and_elrc_keep_timing_as_codes(self):
        micro = scan_bytes(b'{12}{30}{y:i}Hello|world\n', 'sample.sub')['report']
        self.assertEqual(micro['format_detected'], 'microdvd')
        self.assertTrue(any(x['kind'] == 'microdvd_frame_range' for x in micro['findings']))
        self.assertTrue(any(x['kind'] == 'semantic_line_separator' for x in micro['findings']))
        subviewer = scan_bytes(b'[INFORMATION]\n[TITLE]Test\n[SUBTITLE]\n00:00:01.00,00:00:02.00\nHello[br]world\n', 'sample.sub')['report']
        self.assertEqual(subviewer['format_detected'], 'subviewer2')
        self.assertTrue(any(x['kind'] == 'subviewer_timestamp' for x in subviewer['findings']))
        elrc = scan_bytes(b'[00:01.00]<00:01.25>Hello\n', 'song.elrc')['report']
        self.assertEqual(elrc['format_detected'], 'elrc')
        self.assertTrue(any(x['kind'] == 'elrc_timestamp' for x in elrc['findings']))
        self.assertTrue(any(x['classification'] == 'visible_text_special' for x in elrc['segments']))

    def test_unknown_format_never_claims_dialogue_and_keeps_candidates(self):
        report = scan_bytes(b'words <maybe> more words\n', 'unknown.xyz')['report']
        self.assertTrue(report['format_detected'].startswith('unknown('))
        self.assertFalse(any(x['classification'] == 'translatable_text' for x in report['segments']))
        self.assertTrue(any(x['classification'] == 'candidate_code' for x in report['segments']))
        self.assertTrue(report['partition_complete'])

    def test_zip_manifest_scan_deduplicates_and_omits_private_names_and_text(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = b'1\n00:00:01,000 --> 00:00:02,000\nprivate dialogue &amp; <i>x</i>\n'
            digest = hashlib.sha256(data).hexdigest()
            archive_path = root / 'private_archive_name.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('private_member_name.srt', data)
            manifest_path = root / 'manifest.jsonl'
            manifest_path.write_text(
                json.dumps({'type': 'meta', 'checked_line_by_line_count': 1}) + '\n' +
                json.dumps({'status': 'CHECKED_LINE_BY_LINE', 'sha256': digest}) + '\n',
                encoding='utf-8')
            report_path, inventory_path = root / 'report.jsonl', root / 'inventory.jsonl'
            meta = scan_inputs([archive_path], report_path, inventory_path, manifest=manifest_path)
            report_rows = [json.loads(x) for x in report_path.read_text(encoding='utf-8').splitlines()]
            inventory_rows = [json.loads(x) for x in inventory_path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(meta['coverage_status'], 'manifest_complete')
            self.assertEqual(meta['files_scanned'], 1)
            self.assertEqual(report_rows[1]['file_sha256'], digest)
            self.assertNotIn('private dialogue', report_path.read_text(encoding='utf-8'))
            self.assertNotIn('private_member_name.srt', report_path.read_text(encoding='utf-8'))
            self.assertNotIn('private_archive_name.zip', report_path.read_text(encoding='utf-8'))
            self.assertFalse(any('surface' in row for row in inventory_rows[1:]))
            self.assertTrue(all(row['format_detected'] == 'srt' for row in inventory_rows[1:]))
            signatures = {(row['kind'], row['canonical_pattern']) for row in inventory_rows[1:]}
            self.assertIn(('markup_tag', '<TAG:i>'), signatures)
            self.assertIn(('markup_tag', '</TAG:i>'), signatures)
            self.assertIn(('encoded_text_entity', '<ENCODED_TEXT_ENTITY>'), signatures)
            inventory_text = inventory_path.read_text(encoding='utf-8')
            self.assertNotIn('private dialogue', inventory_text)
            self.assertNotIn('private_member_name.srt', inventory_text)
            self.assertTrue(all('representative_surface_sha256' in row for row in inventory_rows[1:]))

    def test_compressed_report_streams_rows_and_appends_coverage_meta(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            data = b'1\n00:00:01,000 --> 00:00:02,000\nhello\n'
            digest = hashlib.sha256(data).hexdigest()
            archive_path = root / 'input.zip'
            with zipfile.ZipFile(archive_path, 'w') as archive:
                archive.writestr('a.srt', data)
            manifest_path = root / 'manifest.jsonl'
            manifest_path.write_text(json.dumps({'status': 'SOURCE_SHA256_RECONCILED', 'sha256': digest}) + '\n')
            report_path, inventory_path = root / 'report.jsonl.gz', root / 'inventory.jsonl'
            scan_inputs([archive_path], report_path, inventory_path, manifest=manifest_path)
            with gzip.open(report_path, 'rt', encoding='utf-8') as stream:
                rows = [json.loads(line) for line in stream]
            self.assertEqual(rows[-1]['type'], 'meta')
            self.assertEqual(rows[-1]['coverage_status'], 'source_index_complete')
            self.assertEqual(rows[-1]['manifest_source_hash_reconciled_count'], 1)
            self.assertEqual(rows[0]['file_sha256'], digest)
            self.assertEqual(rows[0]['schema_version'], 4)

    def test_cp1254_legacy_srt_is_not_misdetected_as_utf16(self):
        source = '1\n00:00:01,000 --> 00:00:02,000\nTürkçe görüşürüz\n'.encode('cp1254')
        report = scan_bytes(source, 'legacy.srt')['report']
        self.assertEqual(report['encoding_detected'], 'cp1254')
        self.assertEqual(report['format_detected'], 'srt')
        self.assertTrue(report['partition_complete'])
        self.assertTrue(any(x['classification'] == 'translatable_text' for x in report['segments']))

    def test_bomless_utf16_is_detected_only_with_nul_parity_signature(self):
        source = '1\n00:00:01,000 --> 00:00:02,000\nHello\n'.encode('utf-16-le')
        report = scan_bytes(source, 'wide.srt')['report']
        self.assertEqual(report['encoding_detected'], 'utf-16-le')
        self.assertEqual(report['format_detected'], 'srt')
        self.assertTrue(report['partition_complete'])

    def test_checked_manifest_encoding_hint_is_used(self):
        source = '1\n00:00:01,000 --> 00:00:02,000\nTürkçe\n'.encode('cp1254')
        report = scan_bytes(source, 'legacy.srt', encoding_hint='cp1254')['report']
        self.assertEqual(report['encoding_detected'], 'cp1254')
        self.assertEqual(report['encoding_hint'], 'cp1254')
        self.assertEqual(report['format_detected'], 'srt')

    def test_invalid_bom_does_not_abort_and_unknown_text_stays_unclassified(self):
        report = scan_bytes(b'\xef\xbb\xbf\xff', 'unknown.data',
                            encoding_hint='utf-16')['report']
        self.assertTrue(report['format_detected'].startswith('unknown('))
        self.assertTrue(report['partition_complete'])
        self.assertEqual(report['encoding_hint'], 'utf-16')
        self.assertNotEqual(report['encoding_detected'], 'utf-8-sig')
        self.assertFalse(any(x['classification'] == 'translatable_text'
                             for x in report['segments']))

    def test_include_text_is_an_explicit_private_opt_in(self):
        report = scan_bytes(b'1\n00:00:01,000 --> 00:00:02,000\nhello\n', 's.srt', include_text=True)['report']
        self.assertTrue(any(x.get('text') == 'hello' for x in report['segments']))


if __name__ == '__main__':
    unittest.main()
