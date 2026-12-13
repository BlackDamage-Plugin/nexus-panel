"""Byte-level SRT/WebVTT document-boundary tests; no API required."""

import pytest

from subtitle_document import (SubtitleDocumentError, translate_document,
                               translate_ytt_document)


class CapturingTranslator:
    def __init__(self, response=None):
        self.calls = []
        self.response = response

    def translate_batch(self, chunks):
        self.calls.append(list(chunks))
        if self.response is not None:
            return self.response(chunks)
        return ['TR_' + chunk for chunk in chunks]


def test_srt_bom_crlf_and_inline_html_roundtrip(tmp_path):
    source = tmp_path / 'original.srt'
    target = tmp_path / 'translated.srt'
    original = b'\xef\xbb\xbf' + (
                '1\r\n00:00:01,000 --> 00:00:03,000 X1:50 X2:300\r\n'
                '<i>Hello</i> world\r\nagain\r\n\r\n'
                '2\r\n00:00:03,000 --> 00:00:05,000\r\n'
                '<font color="#FF00AA">Merhaba</font> friend\r\n').encode('utf-8')
    source.write_bytes(original)
    spy = CapturingTranslator()
    info = translate_document(str(source), str(target), spy)
    actual = target.read_bytes()
    assert info['cues'] == 2 and info['translated'] == 2
    assert actual.startswith(b'\xef\xbb\xbf')
    assert b'\r\n' in actual and b'\n\n' not in actual
    assert '00:00:01,000 --> 00:00:03,000 X1:50 X2:300'.encode() in actual
    assert '<i>TR_Hello</i> TR_world\r\nTR_again'.encode() in actual
    assert '<font color="#FF00AA">TR_Merhaba</font> TR_friend'.encode() in actual
    assert source.read_bytes() == original
    assert spy.calls == [['Hello', 'world', 'again', 'Merhaba', 'friend']]


def test_srt_per_character_multiline_cue_is_preserved_without_provider_call(tmp_path):
    source = tmp_path / 'original.srt'
    target = tmp_path / 'translated.srt'
    original = (
        '1\n00:00:01,000 --> 00:00:02,000\nSafe caption\n\n'
        '2\n00:00:02,000 --> 00:00:03,000\n'
        '{\\b1}L\no\nr\nd\n'
    )
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    info = translate_document(str(source), str(target), spy)

    assert spy.calls == [['Safe caption']]
    assert info['cues'] == 2 and info['translated'] == 1 and info['skipped'] == 1
    assert info['reasons']['per-character typesetting across cue rows'] == 1
    output = target.read_text(encoding='utf-8')
    assert 'TR_Safe caption' in output
    assert '{\\b1}L\no\nr\nd' in output
    assert source.read_text(encoding='utf-8') == original


def test_webvtt_notes_settings_unknown_tags_and_timed_cue(tmp_path):
    source = tmp_path / 'original.vtt'
    target = tmp_path / 'translated.vtt'
    original = b'\xef\xbb\xbf' + (
                'WEBVTT\nKind: captions\nLanguage: en\n\n'
                'NOTE untranslatable metadata\nhello from note\n\n'
                'STYLE\n::cue(.red) { color: #f00; }\n\n'
                'REGION\nid: bottom\nwidth: 80%\n\n'
                'speaker-1\n00:01.000 --> 00:04.000 line:90% position:20% align:start\n'
                '<v Aslı><c.red>Hello</c></v> &amp; <ruby>world<rt>reading</rt></ruby>\n\n'
                'speaker-2\n00:04.000 --> 00:05.000\n'
                '<00:04.500>Timed should not be translated\n').encode('utf-8')
    source.write_bytes(original)
    spy = CapturingTranslator()
    info = translate_document(str(source), str(target), spy)
    output = target.read_bytes().decode('utf-8-sig')
    assert info['cues'] == 2 and info['translated'] == 1 and info['skipped'] == 1
    assert 'NOTE untranslatable metadata\nhello from note' in output
    assert 'STYLE\n::cue(.red) { color: #f00; }' in output
    assert 'REGION\nid: bottom\nwidth: 80%' in output
    assert 'speaker-1\n00:01.000 --> 00:04.000 line:90% position:20% align:start' in output
    assert '<v Aslı><c.red>TR_Hello</c></v> &amp; <ruby>TR_world<rt>reading</rt></ruby>' in output
    assert 'speaker-2\n00:04.000 --> 00:05.000\n<00:04.500>Timed should not be translated' in output
    assert spy.calls == [['Hello', 'world']]
    assert source.read_bytes() == original


def test_webvtt_escape_generated_angle_brackets_but_keep_original_markup(tmp_path):
    source = tmp_path / 'a.vtt'
    target = tmp_path / 'b.vtt'
    source.write_text('WEBVTT\n\n00:01.000 --> 00:03.000\n<b>Hello</b> &amp; world\n', encoding='utf-8')
    spy = CapturingTranslator(lambda _chunks: ['Merhaba', 'dünya < 3'])
    translate_document(str(source), str(target), spy)
    assert '<b>Merhaba</b> &amp; dünya &lt; 3' in target.read_text(encoding='utf-8')


def test_srt_legacy_turkish_cp1254_decodes_without_mojibake(tmp_path):
    source = tmp_path / 'legacy.srt'
    target = tmp_path / 'translated.srt'
    original = '1\n00:00:01,000 --> 00:00:02,000\nIşık gitti.\n'.encode('cp1254')
    source.write_bytes(original)
    spy = CapturingTranslator(lambda fragments: ['Işık geri geldi.'])
    translate_document(str(source), str(target), spy)
    assert spy.calls == [['Işık gitti.']]
    assert 'Işık geri geldi.' in target.read_bytes().decode('cp1254')
    assert source.read_bytes() == original


def test_srt_cp1252_is_used_when_cp1254_is_invalid(tmp_path):
    source = tmp_path / 'legacy-cp1252.srt'
    target = tmp_path / 'translated.srt'
    original = '1\n00:00:01,000 --> 00:00:02,000\nŽlutý živel\n'.encode('cp1252')
    source.write_bytes(original)
    spy = CapturingTranslator(lambda _fragments: ['Žlutý result'])
    translate_document(str(source), str(target), spy)
    assert spy.calls == [['Žlutý živel']]
    assert target.read_bytes().decode('cp1252').endswith('Žlutý result\n')
    assert source.read_bytes() == original


def test_srt_nonrepresentable_output_upgrades_to_utf8_bom(tmp_path):
    source = tmp_path / 'legacy.srt'
    target = tmp_path / 'translated.srt'
    source.write_bytes('1\n00:00:01,000 --> 00:00:02,000\nIşık gitti.\n'.encode('cp1254'))
    spy = CapturingTranslator(lambda _: ['🎬 Işık geri geldi.'])
    info = translate_document(str(source), str(target), spy)
    assert target.read_bytes().startswith(b'\xef\xbb\xbf')
    assert '🎬 Işık geri geldi.' in target.read_text(encoding='utf-8-sig')
    assert info['reasons']['upgraded source encoding to UTF-8'] == 1


def test_srt_parser_recovers_blank_lines_between_every_record_row(tmp_path):
    source = tmp_path / 'irregular.srt'
    target = tmp_path / 'translated.srt'
    original = ('1\n\n00:00:01,000 --> 00:00:02,000\n\nHello there\n\n\n'
                '2\n\n00:00:02,000 --> 00:00:03,000\n\nGoodbye\n\n\n')
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    stats = translate_document(str(source), str(target), spy)

    assert stats['cues'] == 2 and stats['translated'] == 2
    assert spy.calls == [['Hello there', 'Goodbye']]
    assert target.read_text(encoding='utf-8') == original.replace(
        'Hello there', 'TR_Hello there').replace('Goodbye', 'TR_Goodbye')


def test_srt_merged_cues_without_blank_separator_are_split_and_rebuilt(tmp_path):
    source = tmp_path / 'merged.srt'
    target = tmp_path / 'translated.srt'
    original = (
        '813\n00:00:01,000 --> 00:00:02,000\nFirst cue\n'
        '814\n00:00:02,000 --> 00:00:03,000\nSecond cue\n'
    )
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    info = translate_document(str(source), str(target), spy)

    assert spy.calls == [['First cue', 'Second cue']]
    assert info['cues'] == 2 and info['translated'] == 2
    assert target.read_text(encoding='utf-8') == original.replace(
        'First cue', 'TR_First cue').replace('Second cue', 'TR_Second cue')


def test_out_of_cue_orphan_rows_are_preserved_and_never_sent(tmp_path):
    source = tmp_path / 'source.srt'
    target = tmp_path / 'target.srt'
    original = (
        '1\n00:00:01,000 --> 00:00:02,000\nSafe caption\n\n'
        'R\ne\nv\na\nn\n&\nK\nm\nE\n\n'
        '- Unscoped caption row\n\n'
        '<i>Unscoped title</i>\n\n</i>\n\n'
        'Unscoped intertitle\n\n'
        '2\n00:00:02,000 --> 00:00:03,000\nSafe again\n'
    )
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    info = translate_document(str(source), str(target), spy)

    assert spy.calls == [['Safe caption', 'Safe again']]
    assert info['cues'] == 2 and info['translated'] == 2 and info['skipped'] == 0
    output = target.read_text(encoding='utf-8')
    assert 'R\ne\nv\na\nn\n&\nK\nm\nE' in output
    assert '- Unscoped caption row' in output
    assert '<i>Unscoped title</i>' in output and '</i>' in output
    assert 'Unscoped intertitle' in output
    assert source.read_text(encoding='utf-8') == original


def test_malformed_timing_like_payload_skips_the_entire_srt_cue(tmp_path):
    source = tmp_path / 'source.srt'
    target = tmp_path / 'target.srt'
    original = (
        '1\n00:00:01,000 --> 00:00:03,000\n'
        '01:12:08:257 --> 01:12:10:000\n\n'
        '2\n00:00:03,000 --> 00:00:04,000\nSafe caption\n'
    )
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    info = translate_document(str(source), str(target), spy)

    assert spy.calls == [['Safe caption']]
    assert info['cues'] == 2 and info['translated'] == 1 and info['skipped'] == 1
    assert info['reasons']['timing-like control in cue payload'] == 1
    assert '01:12:08:257 --> 01:12:10:000' in target.read_text(encoding='utf-8')


def test_loose_srt_parser_skips_per_character_rows_before_provider_submission(tmp_path):
    source = tmp_path / 'irregular.srt'
    target = tmp_path / 'translated.srt'
    original = (
        '1\n\n00:00:01,000 --> 00:00:02,000\n\nSafe caption\n\n'
        '2\n\n00:00:02,000 --> 00:00:03,000\n\n'
        '{\\b1}L\n\no\n\nr\n\nd\n\n'
        '3\n\n00:00:03,000 --> 00:00:04,000\n\nSafe again\n'
    )
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()

    info = translate_document(str(source), str(target), spy)

    assert spy.calls == [['Safe caption', 'Safe again']]
    assert info['cues'] == 3 and info['translated'] == 2 and info['skipped'] == 1
    assert info['reasons']['per-character typesetting across cue rows'] == 1
    output = target.read_text(encoding='utf-8')
    assert 'TR_Safe caption' in output and 'TR_Safe again' in output
    assert '{\\b1}L\n\no\n\nr\n\nd' in output
    assert source.read_text(encoding='utf-8') == original


def test_failed_alignment_and_malformed_cue_are_not_modified(tmp_path):
    source = tmp_path / 'original.srt'
    target = tmp_path / 'translated.srt'
    original = ('1\n00:00:01,000 --> 00:00:03,000\nHello\nworld\n\n'
                '2\n00:00:BAD --> 00:00:04,000\nMalformed text\n')
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator(lambda _: ['Only one reply'])
    info = translate_document(str(source), str(target), spy)
    assert target.read_text(encoding='utf-8') == original
    assert spy.calls == [['Hello', 'world']]
    assert info['cues'] == 1 and info['translated'] == 0


def test_any_unsafe_line_rejects_whole_cue(tmp_path):
    source = tmp_path / 'original.srt'
    target = tmp_path / 'translated.srt'
    original = ('1\n00:00:01,000 --> 00:00:03,000\nHello\nWorld {broken\n\n'
                '2\n00:00:04,000 --> 00:00:05,000\nSafe line\n')
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()
    info = translate_document(str(source), str(target), spy)
    text = target.read_text(encoding='utf-8')
    assert 'Hello\nWorld {broken' in text and 'TR_Safe line' in text
    assert spy.calls == [['Safe line']]
    assert info['cues'] == 2 and info['translated'] == 1 and info['skipped'] == 1


def test_oversized_fragment_and_wrong_output_format_fail_safely(tmp_path):
    source = tmp_path / 'long.srt'
    source.write_text('1\n00:00:01,000 --> 00:00:02,000\n' + 'a' * 3000 + '\n', encoding='utf-8')
    target = tmp_path / 'translated.srt'
    spy = CapturingTranslator()
    info = translate_document(str(source), str(target), spy)
    assert target.read_bytes() == source.read_bytes()
    assert not spy.calls
    assert info['reasons']['oversize dialogue fragment'] == 1
    with pytest.raises(SubtitleDocumentError):
        translate_document(str(source), str(tmp_path / 'wrong.ass'), spy)


def test_mislabelled_webvtt_is_not_parsed_as_srt(tmp_path):
    source = tmp_path / 'not-srt.srt'
    target = tmp_path / 'output.srt'
    source.write_text('WEBVTT\n\n00:01.000 --> 00:02.000\nHello\n', encoding='utf-8')
    spy = CapturingTranslator()
    with pytest.raises(SubtitleDocumentError, match='WebVTT file has'):
        translate_document(str(source), str(target), spy)
    assert not spy.calls and not target.exists()


def test_unicode_line_separator_is_cue_text_not_a_physical_row(tmp_path):
    source = tmp_path / 'input.vtt'
    target = tmp_path / 'output.vtt'
    original = 'WEBVTT\n\n00:01.000 --> 00:02.000\nHello\u2028world\n'
    source.write_text(original, encoding='utf-8')
    spy = CapturingTranslator()
    info = translate_document(str(source), str(target), spy)
    assert spy.calls == [['Hello', 'world']]
    assert info['translated'] == 1
    assert target.read_text(encoding='utf-8') == original.replace(
        'Hello\u2028world', 'TR_Hello\u2028TR_world')


def test_webvtt_requires_complete_signature_before_any_api_request(tmp_path):
    source = tmp_path / 'input.vtt'
    target = tmp_path / 'output.vtt'
    source.write_text('WEBVTTSomething\n\n00:01.000 --> 00:02.000\nHello\n')
    spy = CapturingTranslator()
    with pytest.raises(SubtitleDocumentError, match='signature'):
        translate_document(str(source), str(target), spy)
    assert not spy.calls and not target.exists()


def test_atomic_in_place_writes_are_explicit(tmp_path):
    source = tmp_path / 'original.srt'
    source.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n', encoding='utf-8')
    spy = CapturingTranslator()
    translate_document(str(source), str(source), spy)
    assert 'TR_Hello' in source.read_text(encoding='utf-8')


def test_document_fail_safe_does_not_publish_untranslated_cues(tmp_path):
    source = tmp_path / 'source.vtt'
    target = tmp_path / 'output.vtt'
    source.write_text('WEBVTT\n\n00:01.000 --> 00:02.000\nHello\n')
    target.write_bytes(b'PREVIOUS OUTPUT')
    spy = CapturingTranslator(lambda chunks: list(chunks))
    with pytest.raises(SubtitleDocumentError, match='fail-safe'):
        translate_document(str(source), str(target), spy, require_translation=True)
    assert spy.calls == [['Hello']]
    assert target.read_bytes() == b'PREVIOUS OUTPUT'


@pytest.mark.parametrize('in_place', [False, True])
def test_document_does_not_overwrite_source_changed_while_translating(tmp_path, in_place):
    source = tmp_path / 'source.srt'
    target = source if in_place else tmp_path / 'output.srt'
    original = '1\n00:00:01,000 --> 00:00:02,000\nHello\n'
    edited = original.replace('Hello', 'Editor changed this')
    source.write_text(original)
    if not in_place:
        target.write_bytes(b'PREVIOUS OUTPUT')

    def changed_source(chunks):
        assert chunks == ['Hello']
        source.write_text(edited)
        return ['Merhaba']

    with pytest.raises(SubtitleDocumentError, match='Source changed'):
        translate_document(str(source), str(target), CapturingTranslator(changed_source))
    assert source.read_text() == edited
    if not in_place:
        assert target.read_bytes() == b'PREVIOUS OUTPUT'


def test_ytt_plain_timed_paragraphs_translate_and_restore_xml_losslessly(tmp_path):
    source = tmp_path / 'source.ytt'
    target = tmp_path / 'target.ytt'
    original = ('<?xml version="1.0" encoding="utf-8"?>\n'
                '<timedtext format="3"><head><ws id="0"/></head><body>'
                '<p t="0" d="2000" w="0">Hello &amp; world</p>'
                '<p t="2000" d="1000"><s t="0">Timed span</s></p>'
                '</body></timedtext>')
    source.write_text(original, encoding='utf-8', newline='')
    spy = CapturingTranslator()

    stats = translate_ytt_document(str(source), str(target), spy)

    output = target.read_text(encoding='utf-8')
    assert stats['cues'] == 2 and stats['translated'] == 1 and stats['skipped'] == 1
    assert '<p t="0" d="2000" w="0">TR_Hello &amp; TR_world</p>' in output
    assert '<p t="2000" d="1000"><s t="0">Timed span</s></p>' in output
    assert spy.calls == [['Hello', 'world']]
    assert source.read_text(encoding='utf-8') == original


def test_ytt_malformed_root_dtd_and_untimed_spans_fail_before_provider(tmp_path):
    from subtitle_document import SubtitleDocumentError

    source = tmp_path / 'source.ytt'
    target = tmp_path / 'target.ytt'
    spy = CapturingTranslator()
    for text, message in (
        ('<transcript><body><p t="0">Hello</p></body></transcript>', 'input must have'),
        ('<!DOCTYPE timedtext><timedtext><body><p t="0">Hello</p></body></timedtext>', 'DTD'),
        ('<timedtext><body><p>Hello</p></body></timedtext>', 'no timed'),
    ):
        source.write_text(text, encoding='utf-8')
        with pytest.raises(SubtitleDocumentError, match=message):
            translate_ytt_document(str(source), str(target), spy)
        assert spy.calls == []
        assert not target.exists()
