"""Offline adversarial tests for the subtitle-only model boundary."""

import pytest

from subtitle_safety import (protect_inline, same_control_spans, translate_cues,
                             visible_text)


class Spy:
    def __init__(self, reply=None):
        self.calls = []
        self.reply = reply

    def __call__(self, chunks):
        self.calls.append(list(chunks))
        if self.reply is not None:
            return self.reply(chunks)
        return ['TR_' + value for value in chunks]


@pytest.mark.parametrize('text, fragments, reason', [
    (r'{\an7\pos(160,300)\t(0,900,\c&H0000FF&)}Hello{\i1}world{\i0}\Nagain\hfriend',
     ('Hello', 'world', 'again', 'friend'), None),
    (r'{\xFansub2027}Hello{-proofreading-note} world', ('Hello', 'world'), None),
    ('<v Aslı><c.yellow>Hello</c> world</v> &amp; <ruby>friend<rt>furigana</rt></ruby>',
     ('Hello', 'world', 'friend'), None),
    ('First\u200bsecond\u200e third\u00a0fourth', ('First', 'second', 'third', 'fourth'), None),
    (r'__T0__Hello ⟦SEP⟧ world__ASSNL__!', ('Hello', 'world'), None),
    (r'Hello &H00FF00& 00:00:01.000 world', ('Hello', 'world'), None),
    (r'{\p12}m 0 0 l 100 0 100 80{\p0}Speak', (), 'ASS drawing mode'),
    (r'{\k20}Hel{\kf30}lo', (), 'timed ASS karaoke'),
    ('<00:01:02.003>Hello', (), 'timed WebVTT cue'),
    (r'{\pos(10,20)Broken', (), 'unbalanced ASS override block'),
    (r'\t(0,500,\c&HFF&)Do not read these coordinates', (), 'unbraced or unknown ASS escape'),
    (r'\p1m 0 0 l 100 100', (), 'unbraced or unknown ASS escape'),
    ('<c.yellow Broken', (), 'unclosed or nested markup'),
    (r'm 0 0 l 200 0 200 100', (), 'drawing without a valid text span'),
    ('WEBVTT\n\n00:01.000 --> 00:02.000\nHello', (), 'file-level metadata, not cue text'),
])
def test_protect_unknown_and_known_control_spans(text, fragments, reason):
    protected = protect_inline(text)
    assert protected.chunks == fragments
    assert protected.reason == reason
    assert protected.rebuild(fragments) == text
    if fragments:
        assert protect_inline(text).rebuild(['TR_' + chunk for chunk in fragments]) != text


def test_no_ass_or_internal_markers_reach_any_translator():
    spy = Spy()
    source = (r'{\an7\pos(160,300)\fade(0,255,0,100,200,800,900)}Hello'
              r'{\i1}world{\i0}{-hidden editor comment}\Nagain\hfriend')
    result = translate_cues(spy, [source, r'__T0__One⟦SEP⟧two__NL__',
                                  r'{\p1}m 0 0 l 1 2{\p0}No'])
    assert result == [
        r'{\an7\pos(160,300)\fade(0,255,0,100,200,800,900)}TR_Hello'
        r'{\i1}TR_world{\i0}{-hidden editor comment}\NTR_again\hTR_friend',
        r'__T0__TR_One⟦SEP⟧TR_two__NL__',
        r'{\p1}m 0 0 l 1 2{\p0}No',
    ]
    assert spy.calls == [['Hello', 'world', 'again', 'friend', 'One', 'two']]
    assert same_control_spans(source, result[0])


def test_response_alignment_and_generated_markup_fail_closed():
    source = r'{\i1}Hello{\i0} world'
    for response in ([r'{\an8}Injected', 'dünya'], ['Merhaba'],
                     ['Merhaba', r'\Nwindow'], ['Merhaba', ''],
                     ['Merhaba\n[Events]', 'dünya']):
        spy = Spy(lambda _: response)
        assert translate_cues(spy, [source]) == [source]
    # A truncated response must not be shifted onto the next cue.
    assert translate_cues(Spy(lambda _: ['Merhaba']), ['Hello', 'world']) == ['Hello', 'world']


def test_unchanged_slots_and_control_order_are_validated():
    source = r'Hello{\i1}dear{\i0} friend'
    assert not same_control_spans(source, r'{\i1}Merhaba{\i0} canım dostum')
    assert not same_control_spans(source, r'Merhaba{\i1}{\i0} dostum')
    assert not same_control_spans(source, r'Merhaba{\i1}canım{\i0} dostum{\pos(0,0)}')
    assert visible_text(source) == 'Hello dear friend'
    assert visible_text(r'{\k20}Timed') == ''
    assert visible_text('Hello\nWorld') == ''  # A whole document is not a cue.
    assert not same_control_spans('Hello', 'Merhaba\nComment: injected')


def test_single_line_subtitle_api_does_not_alter_metadata_prompts():
    from translator_pkg.subtitle_translator import SubtitleTranslator
    translator = SubtitleTranslator.__new__(SubtitleTranslator)
    seen = []
    translator.translate_single_line = lambda text, retries=5: (seen.append(text), 'Merhaba')[1]
    metadata = 'Identify the title and return JSON: {"title": "X", "season": 1}'
    assert translator.translate_single_line(metadata) == 'Merhaba'
    assert seen == [metadata]  # Metadata is intentionally NOT parsed as a cue.
    seen.clear()
    translator.translate_batch = lambda chunks: [translator.translate_single_line(t) for t in chunks]
    assert translator.translate_subtitle_line(r'{\an8}Hello\NHello') == r'{\an8}Merhaba\NMerhaba'
    assert seen == ['Hello', 'Hello']


def test_batch_wrapper_guards_reference_lines_and_shortener():
    from translator_pkg.subtitle_translator import SubtitleTranslator
    translator = SubtitleTranslator.__new__(SubtitleTranslator)
    translator._reference_lines = [r'{\c&HFF&}Reference\Nline']
    seen = []

    def fake_batch(chunks):
        seen.append((list(chunks), list(translator._reference_lines)))
        return ['Türkçe' for _ in chunks]

    translator._translate_batch_unprotected = fake_batch
    result = translator.translate_batch([r'{\an8}Hello\Nworld'])
    assert result == [r'{\an8}Türkçe\NTürkçe']
    assert seen == [(['Hello', 'world'], ['Reference line', 'Reference line'])]
    assert translator._reference_lines == [r'{\c&HFF&}Reference\Nline']
    translator._shorten_line_unprotected = lambda *_: r'{\pos(3,4)}Yeni'
    assert translator.shorten_line('Hello', 30) is None
    assert translator.shorten_line(r'{\pos(10,20)}Hello', 30) is None


def test_context_window_excludes_codes_even_from_rejected_model_replies():
    from translator_pkg.subtitle_translator import SubtitleTranslator

    translator = SubtitleTranslator.__new__(SubtitleTranslator)
    translator._context_window = [
        (r'{\an8}Hello\Nworld', r'{\pos(1,2)}Merhaba\Ndünya'),
        ('Plain source', 'Injected\n[Events]'),
        ('A <c.red>subtitle</c>', 'Bir <font color="red">altyazı</font>'),
    ]
    assert translator.get_context_window() == [
        ('Hello world', 'Merhaba dünya'),
        ('A subtitle', 'Bir altyazı'),
    ]


def test_default_prompts_have_no_subtitle_control_examples():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    controls = (r'\N', r'\h', '__NL__', '__ASSNL__', '__T0__',
                '⟦SEP⟧', '[SIGN]', r'{\pos', '<br')
    for name in ('prompt_template.json', 'translator_config.json'):
        config = json.loads((root / name).read_text(encoding='utf-8'))
        fields = [config.get('system_prompt', '')]
        for example in config.get('few_shot_examples', []):
            fields.extend((example['original'], example['translation']))
            assert '\n' not in example['original'] and '\n' not in example['translation']
        for text in fields:
            assert not any(control in text for control in controls), name
