"""Offline regressions for HAR response, prompt and schema findings.

All examples are synthetic; this file never reads private HAR data.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from ass_inline_span_translator import prepare_whole_sentence, restore_whole_sentence
from media_id import ai_normalizer as media
from termbase import manager as term_manager
from termbase import paths as term_paths
from translator_pkg import subtitle_translator as translator_module
from translator_pkg.response_parser import (
    compact_prompt, has_malformed_nx, is_untranslated_english, marker_integrity,
    nx_markers, parse_batch_response, prompt_marker_rules, raw_subtitle_control,
    source_is_safe_for_nx, strip_nx_markers,
)


def numbered(sources, answers):
    return '\n\n'.join(
        f'#{index}\nOriginal> {source}\nTranslation> {answers.get(index, "")}'
        for index, source in enumerate(sources, 1)
    )


class Reply:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code = status
        self.payload = payload or {}
        self.headers = headers or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError('synthetic HTTP failure')


def openai(content):
    return Reply(payload={'choices': [{'message': {'content': content}}]})


def translator():
    obj = translator_module.SubtitleTranslator.__new__(translator_module.SubtitleTranslator)
    obj.model = 'demo-chat'
    obj._provider_route = 'openai_compatible'
    obj._is_antigravity = False
    obj._is_openai_compat = True
    obj._is_google_api = False
    obj.key_manager = None
    obj.antigravity_key = ''
    obj.api_url = 'http://example.invalid/v1/chat/completions'
    obj.ollama_url = ''
    obj.config = {
        'source_lang': 'English', 'target_lang': 'Turkish', 'max_retries': 1,
        'system_prompt': 'Translate subtitles naturally.', 'few_shot_examples': [],
        'english_only': True, 'use_glossary': False,
    }
    obj.nsfw_enabled = False
    obj.simple_mode = True
    obj._media_context = None
    obj._additional_context = None
    obj._reference_lines = None
    obj._reference_lang = 'Japanese'
    obj._jp_primary = False
    obj._context_window = []
    obj._context_window_size = 15
    obj._hstream_mode = False
    obj._model_402_keys = set()
    obj._fallback_checked = True
    obj._fallback_model = None
    obj._batch_recovery_depth = 0
    obj._using_bundled_prompt = False
    obj._http = None
    return obj


class ResponseParserTests(unittest.TestCase):
    def test_explicit_indices_ignore_echoed_original_and_keep_alignment(self):
        sources = ['Hello', 'Goodbye', 'See you']
        text = '#3\nOriginal> See you\nTranslation> Görüşürüz\n\n' \
               '#1\nOriginal> Hello\nTranslation> Merhaba\n\n' \
               '#2\nOriginal> changed echo\nTranslation> Güle güle'
        parsed = parse_batch_response(text, 3, sources)
        self.assertEqual(parsed.translations, {1: 'Merhaba', 2: 'Güle güle', 3: 'Görüşürüz'})
        self.assertEqual(parsed.originals[2], 'changed echo')
        self.assertIn('echoed_original_mismatch', parsed.issues)
        self.assertEqual(parsed.missing, ())

    def test_fences_bullets_numbers_and_emphasis_are_stripped(self):
        text = '```text\n#1\nOriginal> Hello\nTranslation> - 1. **Merhaba**\n```'
        parsed = parse_batch_response(text, 1, ['Hello'])
        self.assertEqual(parsed.translations, {1: 'Merhaba'})
        self.assertTrue({'markdown_fence', 'number_bullet_prefix', 'markdown_emphasis'} <= set(parsed.issues))
        self.assertEqual(parse_batch_response('1. Merhaba', 1, ['Hello']).translations, {1: 'Merhaba'})
        self.assertEqual(parse_batch_response('Translation> - Merhaba', 1, ['- Hello']).translations,
                         {1: '- Merhaba'})

    def test_missing_out_of_range_and_conflicting_duplicates_never_shift(self):
        text = '#1\nOriginal> A\nTranslation> Bir\n#3\nOriginal> C\nTranslation> Üç'
        parsed = parse_batch_response(text, 3, ['A', 'B', 'C'])
        self.assertEqual(parsed.translations, {1: 'Bir', 3: 'Üç'})
        self.assertEqual(parsed.missing, (2,))
        duplicate = '#1\nOriginal> A\nTranslation> Bir\n#1\nTranslation> İki'
        self.assertEqual(parse_batch_response(duplicate, 1, ['A']).translations, {})
        self.assertIn('conflicting_duplicate', parse_batch_response(duplicate, 1, ['A']).issues)
        same = '#1\nTranslation> Bir\n#1\nTranslation> Bir'
        self.assertEqual(parse_batch_response(same, 1, ['A']).translations, {1: 'Bir'})
        self.assertIn('out_of_range_index', parse_batch_response('#9\nTranslation> Dokuz', 1).issues)

    def test_multiline_plain_response_is_not_positionally_guessed(self):
        self.assertEqual(parse_batch_response('Bir\nİki', 2, ['One', 'Two']).translations, {})
        self.assertEqual(parse_batch_response('#1\nOriginal> One', 1, ['One']).translations, {})
        self.assertEqual(parse_batch_response('Merhaba', 1, ['Hello']).translations, {1: 'Merhaba'})
        self.assertEqual(parse_batch_response('I cannot assist with this request.', 1, ['Hello']).translations, {})

    def test_physical_continuation_is_joined_but_reported(self):
        parsed = parse_batch_response('#1\nOriginal> One\nTranslation> Bir\nİki', 1, ['One'])
        self.assertEqual(parsed.translations, {1: 'Bir İki'})
        self.assertIn('physical_newline', parsed.issues)
        structural = parse_batch_response('#1\nOriginal> One\nTranslation>\nBir', 1, ['One'])
        self.assertEqual(structural.translations, {1: 'Bir'})
        self.assertNotIn('physical_newline', structural.issues)

    def test_numeric_dialogue_is_not_a_reverse_index(self):
        text = '#1\nOriginal> 7 people\nTranslation> 7 kişi'
        self.assertEqual(parse_batch_response(text, 1, ['7 people']).translations, {1: '7 kişi'})
        self.assertEqual(parse_batch_response('Translation> #2 İki', 2).translations, {2: 'İki'})
        self.assertEqual(parse_batch_response('Translation> 2. İki', 2).translations, {2: 'İki'})

    def test_raw_ass_html_and_legacy_marker_corruption_are_rejected(self):
        for value in (r'{\i1}Merhaba', r'Merhaba\Nworld', r'Merhaba\pos', '<b>Merhaba</b>', '<vendor>Merhaba</vendor>'):
            with self.subTest(value=value):
                parsed = parse_batch_response(f'#1\nOriginal> Hello\nTranslation> {value}', 1, ['Hello'])
                self.assertEqual(parsed.translations, {})
                self.assertIn('raw_ass_html', parsed.issues)
        parsed = parse_batch_response('#1\nOriginal> A __NL__ B\nTranslation> A B', 1, ['A __NL__ B'])
        self.assertIn('legacy_marker_integrity', parsed.issues)
        self.assertEqual(parsed.translations, {})

    def test_nx_integrity_is_exact_ordered_and_ascii(self):
        source = 'A ⟪NX_0001⟫ B ⟪NX_0002⟫ C'
        good = 'Bir ⟪NX_0001⟫ İki ⟪NX_0002⟫ Üç'
        self.assertTrue(marker_integrity(source, good))
        for bad in ('Bir ⟪NX_0002⟫ İki ⟪NX_0001⟫ Üç', 'Bir ⟪NX_0001⟫ İki',
                    'Bir ⟪NX_0001⟫ İki ⟪NX_0001⟫ Üç', 'Bir ⟪NX_٠٠٠١⟫ İki',
                    'Bir NX_0001 İki', 'Bir ⟪NX_0001 İki'):
            with self.subTest(bad=bad):
                self.assertFalse(marker_integrity(source, bad))
        self.assertEqual(nx_markers(source), ('⟪NX_0001⟫', '⟪NX_0002⟫'))
        self.assertTrue(has_malformed_nx('⟪NX_0001'))
        self.assertTrue(source_is_safe_for_nx(source))
        self.assertFalse(source_is_safe_for_nx(source + '\nnext'))
        self.assertEqual(strip_nx_markers('A ⟪NX_0001⟫ B'), 'A  B')

    def test_english_detection_is_conservative(self):
        for source in ('Please open the door.', 'I see.', 'Hello!', 'Yes'):
            self.assertTrue(is_untranslated_english(source, source), source)
        for source in ('Kirito', 'Aqua Hoshino', 'Nii-san', 'W-Wait', 'Ah', 'Hey!',
                       'Merhaba, this is Turkish', 'Bu bir test', 'A-B'):
            self.assertFalse(is_untranslated_english(source, source), source)
        self.assertFalse(is_untranslated_english('Please open the door.', 'Lütfen kapıyı aç.'))

    def test_compact_prompt_removes_conflicts_duplicates_and_bounds_length(self):
        prompt = 'Translate naturally.\nTranslate naturally.\n8. Return the SAME [LN] prefix.\n' \
                 '7. Preserve ALL ASS/SSA formatting tags.\n9. NEVER refuse.\n' \
                 r'Example: {\i1}word{\i0}' + '\nKeep names.'
        compact = compact_prompt(prompt)
        self.assertEqual(compact.count('Translate naturally.'), 1)
        self.assertNotIn('[LN]', compact)
        self.assertNotIn('ASS/SSA', compact)
        self.assertNotIn('NEVER refuse', compact)
        self.assertNotIn(r'{\i1}', compact)
        self.assertIn('Keep names.', compact)
        self.assertEqual(compact_prompt('x' * 100, max_chars=20), 'x' * 20)
        self.assertEqual(prompt_marker_rules(['Hello']), '')
        self.assertIn('⟪NX_####⟫', prompt_marker_rules(['A ⟪NX_0001⟫ B']))


class TranslatorIntegrationTests(unittest.TestCase):
    def test_raw_ass_is_never_sent_and_is_rebuilt_locally(self):
        obj = translator()
        obj._post = mock.Mock(return_value=openai(numbered(['Hello', 'world'], {1: 'Merhaba', 2: 'dünya'})))
        source = r'{\an8}Hello\Nworld'
        self.assertEqual(obj.translate_batch([source]), [r'{\an8}Merhaba\Ndünya'])
        payload = obj._post.call_args.kwargs['json']
        system, user = [m['content'] for m in payload['messages']]
        self.assertNotIn(r'{\an8}', user)
        self.assertNotIn(r'\N', user)
        self.assertNotIn('[LN]', system)
        self.assertIn('Original> Hello', user)
        self.assertIn('Original> world', user)

    def test_whole_sentence_nx_stays_intact_and_prompt_rules_are_conditional(self):
        obj = translator()
        source = 'Hello ⟪NX_0001⟫world⟪NX_0002⟫!'
        answer = 'Merhaba ⟪NX_0001⟫dünya⟪NX_0002⟫!'
        obj._post = mock.Mock(return_value=openai(numbered([source], {1: answer})))
        self.assertEqual(obj.translate_batch([source]), [answer])
        payload = obj._post.call_args.kwargs['json']
        self.assertIn(source, payload['messages'][1]['content'])
        self.assertIn('⟪NX_####⟫', payload['messages'][0]['content'])
        self.assertEqual(payload['messages'][1]['content'].count('⟪NX_0001⟫'), 1)

    def test_corrupt_nx_recovery_is_bounded_and_preserves_source(self):
        obj = translator()
        source = 'Hello ⟪NX_0001⟫world'
        bad = 'Merhaba dünya'
        obj._post = mock.Mock(side_effect=[openai(numbered([source], {1: bad})),
                                            openai(numbered([source], {1: bad}))])
        self.assertEqual(obj.translate_batch([source]), [source])
        self.assertEqual(obj._post.call_count, 2)

    def test_missing_entry_recovers_only_missing_index(self):
        obj = translator()
        sources = ['One', 'Two', 'Three']
        obj._post = mock.Mock(return_value=openai('#1\nOriginal> One\nTranslation> Bir\n'
                                                   '#3\nOriginal> Three\nTranslation> Üç'))
        obj.translate_single_line = mock.Mock(return_value='2. İki')
        self.assertEqual(obj.translate_batch(sources), ['Bir', 'İki', 'Üç'])
        obj.translate_single_line.assert_called_once_with('Two', retries=1)
        obj = translator()
        source = 'Please open the door.'
        obj._post = mock.Mock(return_value=openai('#2\nOriginal> Goodbye\nTranslation> Güle güle'))
        obj.translate_single_line = mock.Mock(return_value=source)
        self.assertEqual(obj.translate_batch([source, 'Goodbye']), [source, 'Güle güle'])
        obj.translate_single_line.assert_called_once_with(source, retries=1)

    def test_unchanged_meaningful_english_gets_one_rescue(self):
        obj = translator()
        sources = ['Hello', 'Goodbye']
        obj._post = mock.Mock(return_value=openai(numbered(sources, {1: 'Hello', 2: 'Güle güle'})))
        obj.translate_single_line = mock.Mock(return_value='Merhaba')
        self.assertEqual(obj.translate_batch(sources), ['Merhaba', 'Güle güle'])
        obj.translate_single_line.assert_called_once_with('Hello', retries=1)

    def test_context_and_reference_never_expose_nx_or_raw_tags(self):
        obj = translator()
        obj._context_window = [('A ⟪NX_0001⟫ B', r'{\i1}Merhaba{\i0}')]
        self.assertEqual(obj.get_context_window(), [('A  B', 'Merhaba')])
        obj.set_reference_lines([r'{\an8}A\N B ⟪NX_0002⟫'])
        self.assertNotIn('⟪', obj._reference_lines[0])
        self.assertNotIn(r'\N', obj._reference_lines[0])
        self.assertNotIn(r'{\an8}', obj._reference_lines[0])

    def test_single_subtitle_boundary_strips_prefix_and_rejects_raw(self):
        obj = translator()
        obj.translate_single_line = mock.Mock(return_value='1. Merhaba')
        self.assertEqual(obj.translate_subtitle_line('Hello'), 'Merhaba')
        obj.translate_single_line = mock.Mock(return_value=r'{\i1}Merhaba')
        self.assertEqual(obj.translate_subtitle_line('Hello'), 'Hello')
        source = 'A ⟪NX_0001⟫ B'
        obj.translate_single_line = mock.Mock(return_value='Bir ⟪NX_0001⟫ İki')
        self.assertEqual(obj.translate_subtitle_line(source), 'Bir ⟪NX_0001⟫ İki')

    def test_active_termbase_after_idiom_is_not_dropped(self):
        context = 'IDIOM CONTEXT (synthetic):\n- "break the ice" means: begin\n' \
                  'BATCH TERMBANK — yalnızca mevcut satırlardaki eşleşmeleri uygula:\n' \
                  'Yetenekler: Star Eye → Yıldız Gözü'
        compact = translator_module._additional_context_for_batch(context, ['break the ice and Star Eye'])
        self.assertIn('break the ice', compact)
        self.assertIn('Star Eye', compact)

    def test_typed_content_and_google_thought_are_not_confused(self):
        payload = {'choices': [{'message': {'content': [
            {'type': 'reasoning', 'text': 'private reasoning'},
            {'type': 'text', 'text': {'value': 'Merhaba'}},
        ]}}]}
        self.assertEqual(translator_module._translation_content(payload), 'Merhaba')
        google = {'candidates': [{'content': {'parts': [
            {'thought': True, 'text': 'private reasoning'}, {'text': 'Merhaba'},
        ]}}]}
        self.assertEqual(translator_module._translation_content(google, google=True), 'Merhaba')
        self.assertIsNone(translator_module._translation_content(
            {'candidates': [{'content': {'parts': [{'thought': True, 'text': 'private'}]}}]}, google=True))


class MediaSchemaTests(unittest.TestCase):
    def proposal(self, **changes):
        value = {'title': 'Example', 'aliases': [], 'year': None, 'season': None,
                 'part': None, 'media_type': 'unknown', 'evidence': 'unknown'}
        value.update(changes)
        return value

    def test_strict_schema_reports_missing_and_unexpected_keys(self):
        good = self.proposal()
        self.assertEqual(media.parse_ai_response(json.dumps(good)), good)
        for value, reason in (({'title': 'Example'}, 'missing_keys'),
                              (dict(good, extra='bad'), 'unexpected_keys'),
                              ({'title': 'Example', 'year': 2020}, 'missing_keys'),
                              ('[]', 'invalid_schema'), ('{"title":', 'invalid_json'),
                              ('```json\n{}\n```', 'invalid_json')):
            with self.subTest(value=value), self.assertRaisesRegex(media.NormalizationError, reason):
                media.parse_ai_response(value)

    def test_typed_openai_google_thought_and_body_envelopes(self):
        proposal = self.proposal()
        raw = json.dumps(proposal)
        typed = {'choices': [{'message': {'content': [
            {'type': 'reasoning', 'text': 'private'}, {'type': 'output_text', 'text': {'value': raw}},
        ]}}]}
        self.assertEqual(media.parse_ai_response(media._extract_response(typed)), proposal)
        google = {'candidates': [{'content': {'parts': [
            {'thought': True, 'text': 'private'}, {'text': raw},
        ]}}]}
        self.assertEqual(media.parse_ai_response(media._extract_response(google)), proposal)
        self.assertEqual(media.parse_ai_response(media._extract_response(
            {'status_code': 200, 'body': json.dumps(typed)})), proposal)
        with self.assertRaises(media.ProviderError):
            media._extract_response({'choices': [{'message': {'thinking': 'private'}}]})

    def test_fences_are_consistent_for_direct_and_enveloped_output(self):
        raw = '```json\n' + json.dumps(self.proposal()) + '\n```'
        for response in (raw, {'choices': [{'message': {'content': raw}}]}):
            with self.subTest(response=response), self.assertRaisesRegex(media.NormalizationError, 'invalid_json'):
                media.parse_ai_response(media._extract_response(response))


class TermbaseTests(unittest.TestCase):
    def test_prompt_is_compact_dynamic_and_bounded(self):
        terms = {'skills': [f'Term {i}' for i in range(15)]}
        metadata = {f'Term {i}': {'abstract': 'x' * 300, 'aliases': ['A', 'B', 'C'],
                                  'categories': ['C', 'D', 'E']} for i in range(15)}
        prompt = term_paths._build_prompt('Synthetic\nTitle', 'anime', 2, terms, metadata)
        self.assertLess(len(prompt), 3500)
        self.assertNotIn('KATEGORİ ÖZEL REHBERİ', prompt)
        self.assertNotIn('Kirito', prompt)
        self.assertNotIn('Lokasyonlar', prompt)
        self.assertIn('Synthetic Title', prompt)
        for term in terms['skills']:
            self.assertIn(term + ' = ?', prompt)
        self.assertNotIn('x' * 101, prompt)

    def test_parser_rejects_conflicts_json_and_unrequested_terms(self):
        terms = {'skills': ['One', 'Two', 'Three', 'Four']}
        response = 'One = Bir\nTwo = İki\nTwo = Başka\nUnknown = Hayali\n' \
                   'Three = ?\nFour = <b>Dört</b>\n```text\n{"One":"Bir"}\n```'
        parsed = term_manager._parse(response, terms)
        self.assertEqual(parsed['skills'], {'One': 'Bir', 'Two': 'Two', 'Three': 'Three', 'Four': 'Four'})
        self.assertNotIn('Unknown', parsed['skills'])
        self.assertEqual(term_manager._parse('1. One = Bir\n- Two = İki', terms)['skills']['One'], 'Bir')
        self.assertEqual(term_manager._parse('one = ONE', terms)['skills']['One'], 'One')

    def test_response_extraction_filters_thought_and_typed_blocks(self):
        google = {'candidates': [{'content': {'parts': [
            {'thought': True, 'text': 'private'}, {'text': 'One = Bir'},
        ]}}]}
        self.assertEqual(term_paths._response_text(google, google=True), 'One = Bir')
        typed = {'choices': [{'message': {'content': [
            {'type': 'reasoning', 'text': 'private'}, {'type': 'text', 'text': {'value': 'One = Bir'}},
        ]}}]}
        self.assertEqual(term_paths._response_text(typed), 'One = Bir')
        self.assertIsNone(term_paths._response_text({'choices': [{'message': {'thinking': 'private'}}]}))

    def test_ag_500_retries_once_but_contentless_200_does_not(self):
        import model_catalog
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {'NEXUS_USER_DIR': tmp}), \
             mock.patch.object(model_catalog, 'preparation_routes', return_value=('antigravity',)), \
             mock.patch.object(model_catalog, 'auxiliary_model', return_value='AG:demo'), \
             mock.patch.object(term_paths, 'provider_halted', return_value=False), \
             mock.patch.object(term_paths, 'record'), \
             mock.patch.object(term_paths.time, 'sleep') as sleep:
            Path(tmp, 'translator_config.json').write_text(json.dumps({'antigravity_url': 'http://example.invalid'}))
            responses = [Reply(500, headers={'Retry-After': '2'}),
                         openai('One = Bir')]
            with mock.patch.object(term_paths, 'provider_post', side_effect=responses) as post:
                self.assertEqual(term_paths._call_api_with_keymanager('synthetic'), 'One = Bir')
                self.assertEqual(post.call_count, 2)
                sleep.assert_called_once_with(2)
            sleep.reset_mock()
            with mock.patch.object(term_paths, 'provider_post', return_value=Reply(200, {'choices': []})) as post:
                self.assertIsNone(term_paths._call_api_with_keymanager('synthetic'))
                post.assert_called_once()
                sleep.assert_not_called()


class AssMarkerTests(unittest.TestCase):
    def test_strict_rejects_reordered_duplicate_and_unmatched_markers(self):
        prepared = prepare_whole_sentence(r'A{\i1}B{\i0}C')
        for value in ('A ⟪NX_0002⟫ B ⟪NX_0001⟫ C',
                      'A ⟪NX_0001⟫ B ⟪NX_0001⟫ C', 'A ⟪NX_0001 B'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                restore_whole_sentence(value, prepared, strict=True)
        self.assertEqual(restore_whole_sentence('A ⟪NX_0002⟫ B ⟪NX_0001⟫ C', prepared),
                         prepared.original_text)

    def test_unmatched_delimiters_are_sanitized_without_leaking(self):
        prepared = prepare_whole_sentence(r'A{\i1}B')
        restored = restore_whole_sentence('A ⟪NX_0001 B', prepared)
        self.assertNotIn('⟪', restored)
        self.assertNotIn('NX_', restored)
        self.assertIn(r'{\i1}', restored)


if __name__ == '__main__':
    unittest.main()
