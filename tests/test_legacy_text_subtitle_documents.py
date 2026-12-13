"""Lossless same-format adapters for subtitle formats in the real corpus."""

import pytest

from subtitle_document import (SubtitleDocumentError, translate_document,
                               translate_elrc_document, translate_lrc_document,
                               translate_microdvd_document, translate_sami_document,
                               translate_sub_document,
                               translate_ttml_document)


class CapturingTranslator:
    def __init__(self, transform=lambda value: 'TR ' + value):
        self.calls = []
        self.transform = transform

    def translate_batch(self, chunks):
        self.calls.append(list(chunks))
        return [self.transform(value) for value in chunks]


def test_microdvd_frame_codes_fps_line_styles_and_pipe_roundtrip(tmp_path):
    source = tmp_path / 'source.sub'
    target = tmp_path / 'target.sub'
    original = ('{1}{1}23.976\r\n'
                '{100}{150}{y:i}Hello|world{y:i}\r\n'
                '{151}{190}♪ Singing ♪\r\n').encode('utf-8')
    source.write_bytes(original)
    translator = CapturingTranslator()

    stats = translate_microdvd_document(str(source), str(target), translator)

    assert stats['cues'] == 2
    assert stats['translated'] == 2
    assert translator.calls == [['Hello', 'world', '♪ Singing ♪']]
    assert target.read_bytes() == (
        '{1}{1}23.976\r\n'
        '{100}{150}{y:i}TR Hello|TR world{y:i}\r\n'
        '{151}{190}TR ♪ Singing ♪\r\n').encode('utf-8')
    assert source.read_bytes() == original


def test_sub_extension_autodetects_microdvd_and_srt_payloads(tmp_path):
    translator = CapturingTranslator()
    micro = tmp_path / 'micro.sub'
    micro_out = tmp_path / 'micro-tr.sub'
    micro.write_text('{73}{148}Merhaba|dünya\n', encoding='utf-8')
    stats = translate_sub_document(str(micro), str(micro_out), translator)
    assert stats['translated'] == 1
    assert micro_out.read_text(encoding='utf-8') == '{73}{148}TR Merhaba|TR dünya\n'

    srt = tmp_path / 'mislabelled-srt.sub'
    srt_out = tmp_path / 'mislabelled-srt-tr.sub'
    srt.write_text('1\n00:00:01,000 --> 00:00:02,000\nHello\n', encoding='utf-8')
    stats = translate_sub_document(str(srt), str(srt_out), translator)
    assert stats['translated'] == 1
    assert 'TR Hello' in srt_out.read_text(encoding='utf-8')

    dot_srt = tmp_path / 'mislabelled-dot-time.sub'
    dot_srt_out = tmp_path / 'mislabelled-dot-time-tr.sub'
    dot_srt.write_text('1\n00:00:01.000 --> 00:00:02.000\nHello\n', encoding='utf-8')
    stats = translate_sub_document(str(dot_srt), str(dot_srt_out), translator)
    assert stats['translated'] == 1
    assert '00:00:01.000 --> 00:00:02.000' in dot_srt_out.read_text(encoding='utf-8')
    assert 'TR Hello' in dot_srt_out.read_text(encoding='utf-8')


def test_unclassified_srt_markup_without_a_valid_cue_is_never_sent_to_provider(tmp_path):
    source, target = tmp_path / 'unknown.srt', tmp_path / 'unknown-out.srt'
    original = '<unclassified-markup-candidate> {unknown-code}\n'
    source.write_text(original, encoding='utf-8')
    translator = CapturingTranslator()

    with pytest.raises(SubtitleDocumentError, match='No valid SubRip cues'):
        translate_document(str(source), str(target), translator)

    assert translator.calls == []
    assert not target.exists()
    assert source.read_text(encoding='utf-8') == original


def test_vobsub_binary_and_malformed_microdvd_fail_closed(tmp_path):
    source = tmp_path / 'vobsub.sub'
    target = tmp_path / 'out.sub'
    source.write_bytes(b"\x00\x00\x01\xba\x01\x02")
    translator = CapturingTranslator()
    with pytest.raises(SubtitleDocumentError):
        translate_sub_document(str(source), str(target), translator)
    assert not translator.calls and not target.exists()

    source.write_text('not a MicroDVD record\n', encoding='utf-8')
    with pytest.raises(SubtitleDocumentError, match='Unrecognized'):
        translate_sub_document(str(source), str(target), translator)
    assert not translator.calls and not target.exists()


def test_microdvd_unsafe_code_span_retains_entire_record(tmp_path):
    source = tmp_path / 'input.sub'
    target = tmp_path / 'output.sub'
    source.write_text('{10}{20}Safe text\n{21}{30}Unsafe {unfinished\n', encoding='utf-8')
    translator = CapturingTranslator()
    stats = translate_microdvd_document(str(source), str(target), translator)
    assert translator.calls == [['Safe text']]
    assert 'TR Safe text' in target.read_text(encoding='utf-8')
    assert '{21}{30}Unsafe {unfinished' in target.read_text(encoding='utf-8')
    assert stats['skipped'] == 1


def test_subviewer2_preserves_information_style_time_and_br_tokens(tmp_path):
    source = tmp_path / 'source.sub'
    target = tmp_path / 'target.sub'
    original = ('[INFORMATION]\r\n[AUTHOR]\r\n[END INFORMATION]\r\n'
                '[SUBTITLE]\r\n[COLF]&HFFFFFF,[STYLE]no,[SIZE]18,[FONT]Arial\r\n'
                '00:05:46.85,00:05:50.27\r\n'
                'Hello[br]world\r\n\r\n'
                '00:05:50.94,00:05:56.03\r\nSecond cue\r\n')
    source.write_text(original, encoding='cp1254', newline='')
    translator = CapturingTranslator()

    stats = translate_sub_document(str(source), str(target), translator)

    assert stats['cues'] == 2 and stats['translated'] == 2
    assert translator.calls == [['Hello', 'world', 'Second cue']]
    output = target.read_bytes().decode('cp1254')
    assert '[INFORMATION]\r\n[AUTHOR]\r\n[END INFORMATION]' in output
    assert '[COLF]&HFFFFFF,[STYLE]no,[SIZE]18,[FONT]Arial' in output
    assert '00:05:46.85,00:05:50.27\r\nTR Hello[br]TR world' in output
    assert '00:05:50.94,00:05:56.03\r\nTR Second cue' in output
    assert source.read_bytes() == original.encode('cp1254')


def test_legacy_separators_keep_empty_slots_duplicates_and_punctuation(tmp_path):
    source = tmp_path / 'source.sub'
    target = tmp_path / 'target.sub'
    source.write_text('[INFORMATION]\n[END INFORMATION]\n[SUBTITLE]\n'
                      '00:00:01.00,00:00:03.00\n'
                      'Alpha[br][br], beta\n', encoding='utf-8')
    translator = CapturingTranslator()

    stats = translate_sub_document(str(source), str(target), translator)

    output = target.read_text(encoding='utf-8')
    assert stats['translated'] == 1
    assert translator.calls == [['Alpha', ', beta']]
    assert 'TR Alpha[br][br]TR , beta' in output
    assert source.read_text(encoding='utf-8') == (
        '[INFORMATION]\n[END INFORMATION]\n[SUBTITLE]\n'
        '00:00:01.00,00:00:03.00\nAlpha[br][br], beta\n')


def test_vobsub_and_unknown_sub_extensions_are_never_guessed(tmp_path):
    source = tmp_path / 'unknown.sub'
    target = tmp_path / 'out.sub'
    source.write_text('[NOT A FORMAT]\n', encoding='utf-8')
    translator = CapturingTranslator()
    with pytest.raises(SubtitleDocumentError, match='Unrecognized'):
        translate_sub_document(str(source), str(target), translator)
    assert not translator.calls and not target.exists()


def test_sami_translates_only_caption_text_and_preserves_markup_and_metadata(tmp_path):
    source = tmp_path / 'source.smi'
    target = tmp_path / 'target.smi'
    original = ('<SAMI>\r\n<HEAD><STYLE>p { color: red; }</STYLE></HEAD>\r\n'
                '<BODY>\r\n'
                '<SYNC Start="0"><P Class=ENCC>&nbsp;\r\n'
                '<SYNC Start="1000"><P Class="ENCC"><i>Hello</i><br>world &amp; you</P>\r\n'
                '</BODY></SAMI>')
    source.write_text(original, encoding='utf-8', newline='')
    translator = CapturingTranslator()

    stats = translate_sami_document(str(source), str(target), translator)

    assert stats['translated'] == 2
    assert translator.calls == [['Hello', 'world', 'you']]
    output = target.read_text(encoding='utf-8')
    assert '<STYLE>p { color: red; }</STYLE>' in output
    assert '<SYNC Start="0"><P Class=ENCC>&nbsp;' in output
    assert '<SYNC Start="1000"><P Class="ENCC"><i>TR Hello</i><br>TR world &amp; TR you</P>' in output
    assert output.endswith('</BODY></SAMI>')
    assert source.read_bytes() == original.encode('utf-8')


def test_sami_literal_less_than_is_not_a_hang_or_markup_injection(tmp_path):
    source = tmp_path / 'math.smi'
    target = tmp_path / 'math-out.smi'
    source.write_text('<SAMI><BODY><SYNC Start=1><P>x < 3</P></BODY></SAMI>', encoding='utf-8')
    translator = CapturingTranslator()
    stats = translate_sami_document(str(source), str(target), translator)
    assert stats['translated'] == 1
    assert target.read_text(encoding='utf-8') == '<SAMI><BODY><SYNC Start=1><P>TR x < 3</P></BODY></SAMI>'


def test_sami_malformed_or_non_sami_html_is_never_sent_to_model(tmp_path):
    source = tmp_path / 'bad.smi'
    target = tmp_path / 'out.smi'
    translator = CapturingTranslator()
    for content in ('<html><body><p>Not SAMI</p></body></html>',
                    '<SAMI><BODY><SYNC Start=1><P>unfinished <font'):
        source.write_text(content, encoding='utf-8')
        with pytest.raises(SubtitleDocumentError):
            translate_sami_document(str(source), str(target), translator)
    assert not translator.calls and not target.exists()


def test_same_extension_is_required_for_legacy_adapters(tmp_path):
    source = tmp_path / 'input.sub'
    source.write_text('{1}{2}Hello', encoding='utf-8')
    with pytest.raises(SubtitleDocumentError, match='Same-format'):
        translate_microdvd_document(str(source), str(tmp_path / 'out.srt'), CapturingTranslator())


def test_sbv_preserves_timecodes_inline_markup_and_newlines(tmp_path):
    source, target = tmp_path / 'captions.sbv', tmp_path / 'translated.sbv'
    original = ('0:00:01.000,0:00:02.000\r\n'
                '<i>Hello</i> world\r\n\r\n'
                '0:00:03.000,0:00:04.000\r\nBye\r\n').encode()
    source.write_bytes(original)
    translator = CapturingTranslator()

    stats = translate_document(str(source), str(target), translator)

    assert stats['translated'] == 2
    assert translator.calls == [['Hello', 'world', 'Bye']]
    output = target.read_bytes()
    assert b'0:00:01.000,0:00:02.000\r\n<i>TR Hello</i> TR world\r\n\r\n' in output
    assert b'0:00:03.000,0:00:04.000\r\nTR Bye\r\n' in output
    assert source.read_bytes() == original


def test_lrc_preserves_metadata_timestamps_and_inline_sync_markers(tmp_path):
    source, target = tmp_path / 'song.lrc', tmp_path / 'translated.lrc'
    original = ('[ti:Song title]\n[ar:Artist]\n[00:12.34][00:15.20]<00:12.34>Hello world\n'
                '[offset:120]\n[00:20.00]Goodbye\n').encode()
    source.write_bytes(original)
    translator = CapturingTranslator()

    stats = translate_lrc_document(str(source), str(target), translator)

    output = target.read_text(encoding='utf-8')
    assert stats['translated'] == 2
    assert translator.calls == [['Hello world', 'Goodbye']]
    assert '[ti:Song title]\n[ar:Artist]\n' in output
    assert '[00:12.34][00:15.20]<00:12.34>TR Hello world\n' in output
    assert '[offset:120]\n[00:20.00]TR Goodbye\n' in output
    assert source.read_bytes() == original


def test_elrc_word_timing_fails_closed_until_sentence_alignment_is_safe(tmp_path):
    source, target = tmp_path / 'song.elrc', tmp_path / 'translated.elrc'
    original = ('[ti:Song title]\n'
                '[00:12.34]<00:12.34>Hello <00:12.80>world\n'
                '[00:15.20]<00:15.20>Goodbye\n').encode()
    source.write_bytes(original)
    translator = CapturingTranslator()

    with pytest.raises(SubtitleDocumentError, match='word-level alignment'):
        translate_elrc_document(str(source), str(target), translator)

    assert translator.calls == []  # The uncertain timing alignment never reaches AI.
    assert not target.exists()
    assert source.read_bytes() == original


def test_elrc_without_word_timestamps_fails_closed_before_provider(tmp_path):
    source, target = tmp_path / 'song.elrc', tmp_path / 'translated.elrc'
    source.write_text('[00:12.34]Plain LRC line\n', encoding='utf-8')
    translator = CapturingTranslator()

    with pytest.raises(SubtitleDocumentError, match='No enhanced word timestamps'):
        translate_elrc_document(str(source), str(target), translator)

    assert translator.calls == []
    assert not target.exists()


def test_ttml_translates_only_timed_paragraph_text_without_reserializing_xml(tmp_path):
    source, target = tmp_path / 'episode.ttml', tmp_path / 'translated.ttml'
    original = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<tt xmlns="http://www.w3.org/ns/ttml"><head><metadata><title>Keep</title></metadata></head>'
                '<!-- <p begin="0s">Comment is not a cue</p> -->'
                '<body><div><p begin="00:00:01.000" end="00:00:02.000">'
                '<span style="s1">Hello</span> &amp; world</p>'
                '<p begin="00:00:03.000" dur="1s">Bye</p></div></body></tt>\n')
    source.write_text(original, encoding='utf-8', newline='')
    translator = CapturingTranslator()

    stats = translate_ttml_document(str(source), str(target), translator)

    output = target.read_text(encoding='utf-8')
    assert stats['translated'] == 2
    assert translator.calls == [['Hello', 'world', 'Bye']]
    assert '<title>Keep</title>' in output
    assert '<!-- <p begin="0s">Comment is not a cue</p> -->' in output
    assert '<span style="s1">TR Hello</span> &amp; TR world' in output
    assert 'begin="00:00:01.000" end="00:00:02.000"' in output
    assert output.endswith('</tt>\n')
    assert source.read_text(encoding='utf-8') == original


def test_generic_xml_requires_a_known_ttml_root_and_namespace(tmp_path):
    source, target = tmp_path / 'input.xml', tmp_path / 'output.xml'
    target.write_bytes(b'PREVIOUS')
    translator = CapturingTranslator()
    for content in (
        '<profile xmlns="http://www.w3.org/ns/ttml#parameter" designator="example"/>',
        '<tt xmlns="urn:unknown"><body><p begin="1s">Do not guess</p></body></tt>',
    ):
        source.write_text(content, encoding='utf-8')
        with pytest.raises(SubtitleDocumentError):
            translate_ttml_document(str(source), str(target), translator)
    assert translator.calls == []
    assert target.read_bytes() == b'PREVIOUS'


def test_ttml_dtd_malformed_and_untimed_paragraphs_fail_closed(tmp_path):
    source, target = tmp_path / 'bad.ttml', tmp_path / 'out.ttml'
    target.write_bytes(b'PREVIOUS')
    translator = CapturingTranslator()
    for content in (
        '<!DOCTYPE tt [<!ENTITY x "hello">]><tt><body><p begin="0s">&x;</p></body></tt>',
        '<tt><body><p begin="0s">unfinished</body></tt>',
        '<tt><body><p begin="0s"><![CDATA[opaque text]]></p></body></tt>',
        '<tt><body><p>Not explicitly timed</p></body></tt>',
    ):
        source.write_text(content, encoding='utf-8')
        with pytest.raises(SubtitleDocumentError):
            translate_ttml_document(str(source), str(target), translator)
    assert translator.calls == []
    assert target.read_bytes() == b'PREVIOUS'
