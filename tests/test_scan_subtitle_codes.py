import gzip
import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from subtitle_safety import protect_inline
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

    def test_srt_non_whitespace_unseparated_timing_suffix_is_quarantined(self):
        source = (
            b'1\n00:00:01,000 --> 00:00:02,000123\nUnsafe cue\n\n'
            b'2\n00:00:03,000 --> 00:00:04,000\nSafe cue\n'
        )
        report = scan_bytes(source, 'unseparated-suffix.srt')['report']
        self.assertTrue(any(item['kind'] == 'srt_malformed_timing_candidate' and
                            item['classification'] == 'candidate_code'
                            for item in report['findings']))
        self.assertTrue(report['partition_complete'])

    def test_srt_malformed_timestamp_like_rows_are_quarantined(self):
        source = (
            b'1\n00:00:01,000 --> 00:00:02,000\nSafe cue\n'
            b'00:00:BAD --> 00:00:03,000\nNot dialogue\n'
        )
        report = scan_bytes(source, 'malformed-row.srt')['report']
        self.assertTrue(any(item['kind'] == 'srt_malformed_timing_candidate' and
                            item['classification'] == 'candidate_code'
                            for item in report['findings']))
        self.assertTrue(report['partition_complete'])

    def test_srt_timing_trailing_whitespace_is_not_reported_as_unknown_code(self):
        source = b'1\n00:00:01,000 --> 00:00:02,000   \t\nHello\n'
        report = scan_bytes(source, 'trailing-space.srt')['report']
        self.assertTrue(any(item['kind'] == 'cue_timestamp'
                            for item in report['findings']))
        self.assertFalse(any(item['kind'] == 'srt_timing_suffix_candidate'
                             for item in report['findings']))
        self.assertTrue(report['partition_complete'])

    def test_srt_mixed_and_dot_millisecond_separators_are_structural_timestamps(self):
        source = (
            b'1\n00:00:01,800 --> 00:00:03.802\nFirst cue\n\n'
            b'2\n00:00:04.060 --> 00:00:05.780\nSecond cue\n'
        )
        report = scan_bytes(source, 'mixed-times.srt')['report']
        timestamps = [item for item in report['findings']
                      if item['kind'] == 'cue_timestamp']
        self.assertEqual(len(timestamps), 2)
        self.assertTrue(all(item['classification'] == 'identified_code'
                            for item in timestamps))
        self.assertTrue(report['partition_complete'])
        self.assertFalse(any(item['classification'] == 'unclassified_text'
                             for item in report['segments']))

    def test_srt_inline_timestamp_is_candidate_and_runtime_fails_closed(self):
        payload = 'Before <00:00:01.000>after'
        report = scan_bytes(
            ('1\n00:00:01,000 --> 00:00:02,000\n' + payload + '\n').encode(),
            'inline-time.srt')['report']
        self.assertTrue(any(item['kind'] == 'srt_inline_timestamp_candidate' and
                            item['classification'] == 'candidate_code'
                            for item in report['findings']))
        protected = protect_inline(payload, dialect='srt')
        self.assertEqual(protected.chunks, ())
        self.assertEqual(protected.reason, 'timed WebVTT cue')

    def test_vtt_header_note_cue_settings_and_inline_timestamp(self):
        source = (b'WEBVTT\n\nNOTE timing-looking note\n00:00:01.000 --> 00:00:02.000\nkeep as note\n\n'
                  b'cue-1\n00:00:03.000 --> 00:00:04.000 align:start\n<v Amy>Hello <00:00:03.500>world</v>\n')
        report = scan_bytes(source, 'sample.vtt')['report']
        self.assertEqual(report['format_detected'], 'webvtt')
        self.assertTrue(any(x['kind'] == 'webvtt_metadata_block' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'vtt_inline_timestamp' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'cue_timestamp' for x in report['findings']))

    def test_ass_vsfiltermod_extensions_are_identified_and_normalized_by_root(self):
        source = (b'[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
                  + r'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\xblur15\1vc(&H000000&,&H111111&,&H222222&,&H333333&)\jitter(1,2,3,4,50)}Hello\n'.encode())
        report = scan_bytes(source, 'vendor.ass')['report']
        codes = [x for x in report['findings'] if x['kind'] == 'ass_tag']
        roots = {source[x['start']:x['end']].decode() for x in codes}
        self.assertTrue({r'\xblur', r'\1vc', r'\jitter'} <= roots)
        self.assertFalse(any(x['kind'] == 'unknown_ass_tag' for x in report['findings']))
        self.assertTrue(report['partition_complete'])

    def test_ytsubconverter_extensions_are_catalogued_as_renderer_or_karaoke_controls(self):
        source = (b'[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
                  + r'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\ytshake(20)\ytchroma\ytruby\ytktFade}words\n'.encode())
        report = scan_bytes(source, 'youtube-ass.ass')['report']
        roots = {source[x['start']:x['end']].decode() for x in report['findings'] if x['kind'] == 'ass_tag'}
        self.assertTrue({r'\ytshake', r'\ytchroma', r'\ytruby', r'\ytktFade'} <= roots)
        self.assertFalse(any(x['kind'] == 'unknown_ass_tag' for x in report['findings']))

    def test_srt_coordinates_and_webvtt_settings_are_separated_from_dialogue(self):
        srt = (b'1\n00:00:01,000 --> 00:00:02,000 X1:10 X2:20 Y1:30 Y2:40\nHello\n')
        srt_findings = scan_bytes(srt, 'coords.srt')['report']['findings']
        self.assertTrue(any(x['kind'] == 'srt_coordinates' and
                            x['classification'] == 'identified_code' for x in srt_findings))

        vtt = (b'WEBVTT\n\n00:00:01.000 --> 00:00:02.000 vertical:rl line:90% position:25% size:80% align:start region:bottom\nHi\n')
        vtt_findings = scan_bytes(vtt, 'settings.vtt')['report']['findings']
        settings = [x for x in vtt_findings if x['kind'] == 'webvtt_cue_setting']
        self.assertEqual(len(settings), 6)
        self.assertFalse(any(x['kind'] == 'webvtt_cue_setting_candidate' for x in vtt_findings))
        invalid = scan_bytes(b'WEBVTT\n\n00:00:01.000 --> 00:00:02.000 position:101%\nHi\n',
                             'invalid-settings.vtt')['report']['findings']
        self.assertTrue(any(x['kind'] == 'webvtt_cue_setting_candidate' for x in invalid))
        self.assertTrue(any(x['classification'] == 'translatable_text' for x in
                            scan_bytes(vtt, 'settings.vtt')['report']['segments']))

    def test_invalid_microdvd_style_tokens_stay_quarantined_but_supported_controls_are_found(self):
        report = scan_bytes(b'{12}{24}{y:bi}{C:$00FFAA}Hi {y:blink} there\n',
                            'controls.sub')['report']
        kinds = [x['kind'] for x in report['findings']]
        self.assertGreaterEqual(kinds.count('microdvd_control'), 2)
        self.assertIn('unknown_microdvd_control', kinds)

    def test_srt_braced_ass_alignment_is_recognized_and_other_blocks_stay_opaque_candidates(self):
        source = b'1\n00:00:01,000 --> 00:00:02,000\n{\\an8}<i>Centered?</i> {\\vendorx}sign\n'
        report = scan_bytes(source, 'mixed.srt')['report']
        self.assertTrue(any(x['kind'] == 'srt_ass_alignment' and
                            x['classification'] == 'identified_code' for x in report['findings']))
        self.assertTrue(any(x['kind'] == 'srt_ass_override_candidate' and
                            x['classification'] == 'candidate_code' for x in report['findings']))
        self.assertTrue(any(x['classification'] == 'translatable_text' for x in report['segments']))
        self.assertTrue(report['partition_complete'])

    def test_srt_scanner_code_candidates_have_matching_runtime_protection(self):
        cases = [
            ('<vendor-code x="1">Visible</vendor-code>', 'unknown_markup_tag',
             (), 'unknown markup tag'),
            ('<v Aslı><c.japanese>Visible</c></v>', 'markup_tag', ('Visible',), None),
            (r'{\vendorx}Visible', 'srt_ass_override_candidate', ('Visible',), None),
            ('<i><b>Misnested</i></b>', 'markup_tag', (), 'mismatched markup nesting'),
            ('<vendor-code>Unclosed', 'unknown_markup_tag', (), 'unknown markup tag'),
            (r'{\vendorx Unclosed', 'srt_ass_override_candidate', (),
             'unbalanced ASS override block'),
        ]
        for payload, expected_kind, expected_chunks, expected_reason in cases:
            report = scan_bytes(
                ('1\n00:00:01,000 --> 00:00:02,000\n' + payload + '\n').encode(),
                'runtime-crosswalk.srt')['report']
            self.assertTrue(any(item['kind'] == expected_kind for item in report['findings']))
            protected = protect_inline(payload, dialect='srt')
            self.assertEqual(protected.chunks, expected_chunks, payload)
            self.assertEqual(protected.reason, expected_reason, payload)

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

    def test_microdvd_default_style_controls_are_separate_and_h_is_contextual(self):
        valid = scan_bytes(b'{DEFAULT}{F:Arial}{S:18}{Y:b,i}{P:1}{H:Greek}\n'
                           b'{12}{24}{y:i}Hello\n', 'defaults.sub')['report']
        self.assertTrue(any(x['kind'] == 'microdvd_default_directive' for x in valid['findings']))
        self.assertEqual(sum(x['kind'] == 'microdvd_control' for x in valid['findings']), 6)
        invalid = scan_bytes(b'{12}{24}{H:Greek}Hello\n', 'invalid-default.sub')['report']
        self.assertTrue(any(x['kind'] == 'unknown_microdvd_control' for x in invalid['findings']))

    def test_microdvd_subviewer_and_elrc_keep_timing_as_codes(self):
        micro = scan_bytes(b'{12}{30}{y:i}Hello|world\n', 'sample.sub')['report']
        self.assertEqual(micro['format_detected'], 'microdvd')
        self.assertTrue(any(x['kind'] == 'microdvd_frame_range' for x in micro['findings']))
        self.assertTrue(any(x['kind'] == 'semantic_line_separator' for x in micro['findings']))
        subviewer = scan_bytes(b'[INFORMATION]\n[TITLE]Test\n[COLF] $FFFFFF\n[STYLE] 1,0,0,0\n[SUBTITLE]\n00:00:01.00,00:00:02.00\nHello[br]world\n', 'sample.sub')['report']
        self.assertEqual(subviewer['format_detected'], 'subviewer2')
        self.assertTrue(any(x['kind'] == 'subviewer_timestamp' for x in subviewer['findings']))
        self.assertEqual(sum(x['kind'] == 'subviewer_style_control' for x in subviewer['findings']), 2)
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
