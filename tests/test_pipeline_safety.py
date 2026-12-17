"""Exercise the *real* ASS pipeline, including tag restoration and file writing."""

import os
import re

import pytest

from tests._run_golden import _isolate_side_effects
from tests.fake_translator import FakeTranslator


HEADER = """[Script Info]
Title: Safety fixture
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def dialogue(number, text):
    return f'Dialogue: 0,0:00:{number:02d}.00,0:00:{number+2:02d}.00,Default,,0,0,0,,{text}\n'


def lines(path):
    return [l.strip().split(',', 9)[9] for l in open(path, encoding='utf-8-sig')
            if l.startswith('Dialogue:')]


class SpyTranslator(FakeTranslator):
    def __init__(self, reply=None):
        super().__init__()
        self.calls = []
        self.reply = reply

    def translate_batch(self, texts, **kwargs):
        self.calls.append(list(texts))
        if self.reply is not None:
            return self.reply(texts)
        return super().translate_batch(texts, **kwargs)


def _run(tmp_path, texts, spy, monkeypatch, prefs_override=None):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'source.ass'
    output = tmp_path / 'output.ass'
    source.write_text(HEADER + ''.join(dialogue(i * 3 + 1, t) for i, t in enumerate(texts)),
                      encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False,
                  'media_title': '', 'series_title': ''})
    prefs.update(prefs_override or {})
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))
    assert result['success'] is True, result
    assert output.exists()
    return source, output, result


def test_production_dispatch_routes_srt_through_markup_safe_document_adapter(
        monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'production.srt'
    output = tmp_path / 'translated.srt'
    original = (
        '1\n00:00:01,000 --> 00:00:02,000\n'
        '<i>Safe words</i> stay styled\n\n'
        '2\n00:00:02,000 --> 00:00:03,000\n'
        '<script>Do not route as dialogue</script>\n'
    )
    source.write_text(original, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False})
    spy = SpyTranslator()

    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    assert result['success'] is True, result
    translated = output.read_text(encoding='utf-8')
    assert '<i>Geldi yolu</i> geldi yolu' in translated
    assert '<script>Do not route as dialogue</script>' in translated
    assert result['translated'] == 1 and result['skipped'] == 1
    assert spy.calls == [['Safe words', 'stay styled']]
    assert source.read_text(encoding='utf-8') == original


def test_production_dispatch_quarantines_unseparated_srt_timing_suffix(
        monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'unsafe-suffix.srt'
    output = tmp_path / 'safe-neighbor-translated.srt'
    original = (
        '1\n00:00:01,000 --> 00:00:02,000123\nUnsafe cue stays original\n\n'
        '2\n00:00:03,000 --> 00:00:04,000\nSafe neighboring cue\n'
    )
    source.write_text(original, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False})
    spy = SpyTranslator()

    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    translated = output.read_text(encoding='utf-8')
    assert result['success'] is True, result
    assert '00:00:02,000123\nUnsafe cue stays original' in translated
    assert 'Geldi yolu' in translated
    assert result['translated'] == 1
    assert spy.calls == [['Safe neighboring cue']]
    assert source.read_text(encoding='utf-8') == original


def test_production_pipeline_accepts_mixed_srt_millisecond_separators_losslessly(
        monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'mixed-times.srt'
    output = tmp_path / 'mixed-times-translated.srt'
    original = (
        '1\n00:00:01,800 --> 00:00:03.802\nFirst cue\n\n'
        '2\n00:00:04.060 --> 00:00:05.780\nSecond cue\n'
    ).encode('utf-8')
    source.write_bytes(original)
    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False})
    spy = SpyTranslator()

    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    assert result['success'] is True, result
    translated = output.read_bytes()
    assert b'00:00:01,800 --> 00:00:03.802' in translated
    assert b'00:00:04.060 --> 00:00:05.780' in translated
    assert b'Geldi yolu' in translated
    assert source.read_bytes() == original
    assert result['translated'] == 2 and result['skipped'] == 0
    assert spy.calls == [['First cue', 'Second cue']]


def test_mojibake_repair_candidate_is_skipped_without_blocking_other_cues(
        monkeypatch, tmp_path):
    from types import SimpleNamespace
    import ass_reader.reader as ass_reader_module

    # Deterministically model a repair candidate without relying on locale or
    # the ftfy release's heuristics; the production pipeline must not apply it.
    monkeypatch.setattr(ass_reader_module, '_FTFY_OK', True)
    monkeypatch.setattr(ass_reader_module, '_ftfy', SimpleNamespace(
        fix_text=lambda value: value.replace('cafÃ©', 'café')), raising=False)
    spy = SpyTranslator()

    source, output, result = _run(
        tmp_path, ['cafÃ©', 'Hello there.'], spy, monkeypatch)

    assert result['skipped'] == 1
    assert lines(source) == ['cafÃ©', 'Hello there.']
    translated = lines(output)
    assert translated[0] == 'cafÃ©'
    assert translated[1] != 'Hello there.'
    sent = [chunk for call in spy.calls for chunk in call]
    assert all('cafÃ©' not in chunk and 'café' not in chunk for chunk in sent)
    assert any('Hello' in chunk for chunk in sent)


def test_ass_pipeline_never_sends_opaque_codes(monkeypatch, tmp_path):
    from subtitle_safety import same_control_spans
    texts = [
        r'{\an8\pos(960,150)\t(0,1000,\c&HFF00AA&)}The door is open.'
        r'{\i1}Come quickly{\i0}\Nright now.',
        r'{\xFansubVendor2027}Lights are on{-editor comment} everywhere.',
        r'{\p1}m 0 0 l 200 0 200 80{\p0}',
        r'{\kf24}He{\ko24}llo',
        'Plain English words can be translated here.',
    ]
    spy = SpyTranslator()
    source, output, info = _run(tmp_path, texts, spy, monkeypatch)
    from_source = lines(source)
    produced = lines(output)
    assert len(from_source) == len(produced)
    assert produced[0] != from_source[0] and produced[1] != from_source[1]
    assert produced[2:4] == from_source[2:4]
    assert produced[4] != from_source[4]
    assert all(same_control_spans(a, b) for a, b in zip(from_source, produced))
    for call in spy.calls:
        for chunk in call:
            assert not any(token in chunk for token in ('{', '}', '\\N', '\\n', '\\h',
                     '__T', '__NL__', '__ASSNL__', '⟦SEP⟧', '<font', '<c.'))
    assert any('Come quickly' in chunk for call in spy.calls for chunk in call)
    assert os.path.getsize(source) > 0


def test_unbalanced_override_candidate_is_restored_without_provider_call(monkeypatch, tmp_path):
    source_text = r'{\xblur2}Visible{unfinished'
    spy = SpyTranslator()

    source, output, result = _run(tmp_path, [source_text], spy, monkeypatch)

    assert lines(source) == [source_text]
    assert lines(output) == [source_text]
    assert spy.calls == []
    assert result['skipped'] >= 1


def test_malformed_ass_event_candidate_never_reaches_provider(tmp_path, monkeypatch):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    original = ('[Script Info]\n[Events]\nFormat: Text\n'
                'Dialogue: code-shaped content\n')
    source = tmp_path / 'malformed.ass'
    output = tmp_path / 'malformed-out.ass'
    source.write_text(original, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'generate_html_report': False,
                  'use_fandom_glossary': False, 'qa_rescue_pass': False})
    spy = SpyTranslator()

    pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    assert spy.calls == []
    assert source.read_text(encoding='utf-8') == original
    if output.exists():
        assert output.read_text(encoding='utf-8') == original


def test_injected_control_or_missing_fragment_keeps_entire_original_cue(monkeypatch, tmp_path):
    text = r'{\an8\pos(400,100)}Hello{\i1}world{\i0}\Nagain'
    for kind, answer in enumerate((
            lambda chunks: [r'{\move(0,0,10,10)}New' for _ in chunks],
            lambda chunks: chunks[:1],
    )):
        folder = tmp_path / f'case_{kind}'
        folder.mkdir(exist_ok=True)
        spy = SpyTranslator(answer)
        source, output, _ = _run(folder, [text], spy, monkeypatch)
        assert lines(source) == lines(output)
        # Whole-sentence inline masking: model satırı bütün olarak, yalnızca
        # ⟪NX_..⟫ yer tutucularıyla görür — ham { / \N asla çıkmaz ve üç
        # metin parçası da masked satırda korunur.
        assert spy.calls
        sent = ' '.join(spy.calls[0])
        assert '{' not in sent and r'\N' not in sent
        assert 'Hello' in sent and 'world' in sent and 'again' in sent


def test_srt_vtt_pipeline_entry_keeps_format_and_rejects_cross_format(monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    prefs = load_prefs()
    prefs.update({'translate': True, 'generate_html_report': False})
    source = tmp_path / 'source.vtt'
    output = tmp_path / 'output.vtt'
    source.write_text('WEBVTT\n\nSTYLE\n::cue { color: yellow; }\n\n'
                      'a cue\n00:01.000 --> 00:02.000 position:10%\n'
                      '<i>Hello</i> world\n', encoding='utf-8')
    spy = SpyTranslator()
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))
    assert result['success'] is True and result['translated'] == 1
    assert 'STYLE\n::cue { color: yellow; }' in output.read_text(encoding='utf-8')
    assert '<i>Geldi</i>' in output.read_text(encoding='utf-8')
    assert spy.calls == [['Hello', 'world']]
    cross = tmp_path / 'not-actually-ass.ass'
    failure = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(cross))
    assert failure['success'] is False and not cross.exists()
    before = list(spy.calls)
    for extension, data in (('.stl', b'\x00EBU-STL binary sample'),
                            ('.cap', b'caption data'), ('.rt', b'<window>text</window>'),
                            ('.txt', b'{unclassified-brace-candidate}'),
                            ('.scc', b'SCC1\n00:00:01:00;9420'),
                            ('.ytt', b'<?xml version="1.0"?><timedtext format="3"/>')):
        unsupported = tmp_path / ('source' + extension)
        unsupported.write_bytes(data)
        rejected = pipeline.process_and_replace_subtitle(
            str(unsupported), prefs, translator=spy,
            output_path=str(tmp_path / ('out' + extension)))
        assert rejected['success'] is False and spy.calls == before
        assert not (tmp_path / ('out' + extension)).exists()


@pytest.mark.parametrize('extension,source_text,expected_payload', [
    ('.sub', '{1}{1}23.976\n{10}{20}{y:i}Hello world|again{y:i}\n',
     '{10}{20}{y:i}'),
    ('.smi', '<SAMI><BODY><SYNC Start=1><P Class=ENCC><i>Hello world</i></BODY></SAMI>',
     '<SYNC Start=1><P Class=ENCC><i>'),
    ('.sami', '<SAMI><BODY><SYNC Start=1><P Class=ENCC>Hello world</P></BODY></SAMI>',
     '<SYNC Start=1><P Class=ENCC>TR Hello world'),
    ('.sbv', '0:00:01.000,0:00:02.000\nHello world\n',
     '0:00:01.000,0:00:02.000\nTR Hello world'),
    ('.lrc', '[ti:Song]\n[00:12.34]Hello world\n',
     '[00:12.34]TR Hello world'),
    ('.ttml', '<tt><body><p begin="1s" end="2s">Hello world</p></body></tt>',
     '<p begin="1s" end="2s">TR Hello world</p>'),
    ('.dfxp', '<tt><body><p begin="1s" end="2s">Hello world</p></body></tt>',
     '<p begin="1s" end="2s">TR Hello world</p>'),
    ('.xml', '<tt xmlns="http://www.w3.org/ns/ttml"><body>'
             '<p begin="1s" end="2s">Hello world</p></body></tt>',
     '<p begin="1s" end="2s">TR Hello world</p>'),
])
def test_pipeline_routes_legacy_corpus_formats_through_safe_adapters(
        tmp_path, extension, source_text, expected_payload):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / ('source' + extension)
    output = tmp_path / ('output' + extension)
    source.write_text(source_text, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'use_fandom_glossary': False, 'qa_rescue_pass': False,
                  'generate_html_report': False, 'fail_safe_translation': False})
    spy = SpyTranslator(lambda chunks: ['TR ' + chunk for chunk in chunks])

    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    assert result['success'] is True, result
    assert output.exists() and expected_payload in output.read_text(encoding='utf-8')
    assert spy.calls and all('\n' not in chunk for call in spy.calls for chunk in call)
    assert source.read_text(encoding='utf-8') == source_text


def test_pipeline_rejects_enhanced_lrc_before_provider_without_alignment(tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'song.elrc'
    output = tmp_path / 'song-tr.elrc'
    original = '[00:12.34]<00:12.34>We <00:12.80>made <00:13.10>it!\n'
    source.write_text(original, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'use_fandom_glossary': False, 'qa_rescue_pass': False,
                  'generate_html_report': False, 'fail_safe_translation': False})
    spy = SpyTranslator()

    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))

    assert result['success'] is False
    assert spy.calls == []
    assert not output.exists()
    assert source.read_text(encoding='utf-8') == original


def test_pipeline_webvtt_fail_safe_keeps_existing_output(tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    source = tmp_path / 'source.vtt'
    target = tmp_path / 'output.vtt'
    source.write_text('WEBVTT\n\n00:01.000 --> 00:02.000\nHello\n')
    target.write_bytes(b'PREVIOUS OUTPUT')
    prefs = load_prefs()
    prefs.update({'fail_safe_translation': True, 'translate': True})
    spy = SpyTranslator(lambda chunks: list(chunks))
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(target),
    )
    assert result['success'] is False and 'fail-safe' in result['error']
    assert spy.calls == [['Hello']]
    assert target.read_bytes() == b'PREVIOUS OUTPUT'


@pytest.mark.parametrize('source,malicious', [
    ('Hello there.', r'Kötü\Nkaçak'),
    ('Hello there.', r'{\pos(120,30)}Kötü'),
    ('Hello there.', 'Kötü\n[Vendor]'),
    (r'{\pos(400,100)}Hello{\i1}world{\i0}\Nagain',
     r'{\pos(400,100)}Kötü{\i1}bozdu{\i0}\N{\move(0,0,4,4)}'),
])
def test_post_qa_injection_cannot_publish_controls(monkeypatch, tmp_path, source, malicious):
    import ass_qa_checker
    from subtitle_safety import same_control_spans

    def unsafe_rescue(*, pysubs2_subs, output_path, save_output, **_kwargs):
        assert save_output is False
        assert not os.path.exists(output_path)  # Not published until QA is checked.
        pysubs2_subs[0].text = malicious
        return {'rescued': 1, 'remaining': 0}

    monkeypatch.setattr(ass_qa_checker, 'run_qa_rescue_pass', unsafe_rescue)
    original, output, _result = _run(
        tmp_path, [source], SpyTranslator(), monkeypatch,
        {'qa_rescue_pass': True, 'qa_rescue_signs': True})
    published = lines(output)[0]
    assert published != malicious and 'Kötü' not in published
    assert published != lines(original)[0]  # Keep the already-safe translation.
    assert same_control_spans(source, published)


def test_post_qa_plain_recovery_is_saved_once(monkeypatch, tmp_path):
    import ass_qa_checker

    def rescue(*, pysubs2_subs, output_path, save_output, **_kwargs):
        assert not os.path.exists(output_path) and not save_output
        pysubs2_subs[0].text = 'Güvenli Türkçe.'
        return {'rescued': 1, 'remaining': 0}

    monkeypatch.setattr(ass_qa_checker, 'run_qa_rescue_pass', rescue)
    _src, output, _result = _run(
        tmp_path, ['Hello there.'], SpyTranslator(), monkeypatch,
        {'qa_rescue_pass': True})
    assert lines(output) == ['Güvenli Türkçe.']


def test_bad_ass_layout_is_rejected_before_translation(monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'misordered.ass'
    target = tmp_path / 'out.ass'
    source.write_text(HEADER.replace(
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
        'Format: Layer, End, Start, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        + dialogue(1, 'Hello'), encoding='utf-8')
    spy = SpyTranslator()
    result = pipeline.process_and_replace_subtitle(
        str(source), load_prefs(), translator=spy, output_path=str(target))
    assert result['success'] is False and 'preflight' in result['error']
    assert not spy.calls and not target.exists()


def test_ssa_pipeline_preserves_marked_and_comments(monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'source.ssa'
    target = tmp_path / 'output.ssa'
    source.write_text('[Script Info]\nScriptType: v4.00\nTitle: Keep \u0130stanbul\n'
                      '[V4 Styles]\n; opaque SSA comment\n'
                      '[Events]\nFormat: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
                      r'Dialogue: Marked=1,0:00:01.00,0:00:02.00,Default,,0,0,0,,{\an8}Hello world'
                      '\n', encoding='utf-8')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'use_fandom_glossary': False, 'qa_rescue_pass': False,
                  'use_song_lyrics_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'fail_safe_translation': False,
                  'media_title': '', 'series_title': ''})
    spy = SpyTranslator()
    result = pipeline.process_and_replace_subtitle(str(source), prefs, translator=spy,
                                                   output_path=str(target))
    assert result['success'] is True, result
    assert spy.calls and all('{\\an8}' not in chunk for call in spy.calls for chunk in call)
    text = target.read_text(encoding='utf-8')
    assert 'Marked=1,0:00:01.00,0:00:02.00,Default' in text
    assert '[V4 Styles]\n; opaque SSA comment' in text
    assert '{\\an8}Geldi' in text and source.read_text(encoding='utf-8') != text


def test_song_pass_only_receives_plain_cues_and_cannot_invent_codes(monkeypatch, tmp_path):
    import processor.pipeline.main as pipeline
    seen = []

    def fake_song(events, _translator, media):
        assert media['use_karaoke_collapse'] is False
        seen.append([ev['parts'][9] for ev in events])
        for ev in events:
            ev['parts'][9] = r'Kötü\Nkaçak'
            ev['text'] = ev['parts'][9]
            ev['_pysubs2_ev'].text = ev['parts'][9]
        return len(events)

    monkeypatch.setattr(pipeline, 'translate_song_lyrics_pass', fake_song)
    source, target, _result = _run(
        tmp_path, [r'{\an8}Hello', 'This is plain English.'],
        SpyTranslator(), monkeypatch, {'use_song_lyrics_pass': True})
    assert len(seen) == 1 and len(seen[0]) == 1
    assert seen[0][0].startswith('Geldi yolu') and '{' not in seen[0][0]
    assert lines(target)[0].startswith(r'{\an8}')
    assert lines(target)[1] != r'Kötü\Nkaçak' and 'Kötü' not in lines(target)[1]
    assert lines(source)[1] != lines(target)[1]


def test_plain_rescue_rejects_generated_controls_and_excludes_styled_duplicates(monkeypatch, tmp_path):
    import time

    class EchoThenInject(SpyTranslator):
        def __init__(self):
            super().__init__()
            self.single_calls = []

        def translate_batch(self, texts, **kwargs):
            self.calls.append(list(texts))
            return list(texts)  # Main pass does not translate either cue.

        def translate_single_line(self, text, retries=3):
            self.single_calls.append(text)
            return r'Kötü\Nkaçak'  # Old rescue could publish this as a new break.

    monkeypatch.setattr(time, 'sleep', lambda _seconds: None)
    plain = 'The boy and the girl will be here.'
    styled = r'{\an8}' + plain
    spy = EchoThenInject()
    _source, target, result = _run(
        tmp_path, [plain, styled], spy, monkeypatch,
        {'rescue_pass': True, 'use_song_lyrics_pass': False},
    )
    assert spy.single_calls == [plain]
    assert all('\\' not in chunk and '{' not in chunk
               for batch in spy.calls for chunk in batch)
    assert lines(target) == [plain, styled]
    assert result['translated'] == 0


def test_fail_safe_checks_published_edits_before_touching_existing_output(monkeypatch, tmp_path):
    import time
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    monkeypatch.setattr(time, 'sleep', lambda _seconds: None)
    _isolate_side_effects(pipeline)
    source = tmp_path / 'source.ass'
    target = tmp_path / 'output.ass'
    original = HEADER + dialogue(1, 'The boy and the girl will be here.')
    source.write_text(original, encoding='utf-8')
    target.write_bytes(b'PREVIOUS OUTPUT')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'fail_safe_translation': True, 'rescue_pass': False,
                  'use_song_lyrics_pass': False, 'qa_rescue_pass': False,
                  'generate_html_report': False, 'validate_cps_cpl': False,
                  'check_timing_overlaps': False, 'cps_shorten': False,
                  'media_title': '', 'series_title': ''})
    spy = SpyTranslator(lambda texts: list(texts))  # An echoed line is not a translation.
    with pytest.raises(pipeline.SubtitleTranslationError, match='FAIL-SAFE'):
        pipeline.process_and_replace_subtitle(str(source), prefs, translator=spy,
                                              output_path=str(target))
    assert spy.calls and target.read_bytes() == b'PREVIOUS OUTPUT'
    assert source.read_text(encoding='utf-8') == original
