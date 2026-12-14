"""Offline adversarial tests for the subtitle-only model boundary."""

import pytest

from subtitle_safety import (protect_inline, same_control_spans, translate_cues,
                             visible_text)
from ass_tags_database import classify_by_tag_content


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


def test_webvtt_class_markup_stays_opaque_while_caption_text_translates():
    spy = Spy()
    source = '<c.japanese>Hello</c> world'

    result = translate_cues(spy, [source], dialect='vtt')

    assert result == ['<c.japanese>TR_Hello</c> TR_world']
    assert spy.calls == [['Hello', 'world']]


def test_webvtt_classed_standard_tags_translate_but_nonstandard_closers_fail_closed():
    spy = Spy()
    source = '<i.blue>Hello</i> <b.red>world</b>'
    assert translate_cues(spy, [source], dialect='vtt') == [
        '<i.blue>TR_Hello</i> <b.red>TR_world</b>']
    assert spy.calls == [['Hello', 'world']]
    invalid = '<i.blue>Hello</i.blue>'
    assert translate_cues(spy, [invalid], dialect='vtt') == [invalid]
    assert spy.calls == [['Hello', 'world']]


def test_srt_nested_html_controls_are_balanced_and_dialogue_alone_reaches_provider():
    spy = Spy()
    source = '<i>One <b>two</b></i> &amp; three<br>four'

    result = translate_cues(spy, [source], dialect='srt')

    assert result == ['<i>TR_One <b>TR_two</b></i> &amp; TR_three<br>TR_four']
    assert spy.calls == [['One', 'two', 'three', 'four']]

    quoted_spy = Spy()
    quoted = '<font color="a>b">Color</font>'
    assert translate_cues(quoted_spy, [quoted], dialect='srt') == [
        '<font color="a>b">TR_Color</font>']
    assert quoted_spy.calls == [['Color']]


def test_srt_webvtt_style_voice_class_and_language_tags_keep_annotations_opaque():
    spy = Spy()
    source = '<v Aslı><c.japanese>Hello</c> <lang en-US>world</lang></v>'

    assert translate_cues(spy, [source], dialect='srt') == [
        '<v Aslı><c.japanese>TR_Hello</c> <lang en-US>TR_world</lang></v>']
    assert spy.calls == [['Hello', 'world']]


@pytest.mark.parametrize('source', [
    '<i>Unclosed',
    '</i>Unmatched close',
    '<i><b>Wrong order</i></b>',
    '<font color="red>broken>Text</font>',
    '<vendor-code>Unreviewed control</vendor-code>',
    '<font onclick="run()">Unsafe attribute</font>',
    '<font color="red" color="blue">Duplicate attribute</font>',
    '<i/>Self-closing non-void tag',
])
def test_srt_malformed_or_mismatched_html_is_preserved_without_provider_call(source):
    spy = Spy()

    assert translate_cues(spy, [source], dialect='srt') == [source]
    assert spy.calls == []


def test_srt_ass_alignment_override_is_opaque_and_survives_translation():
    spy = Spy()
    source = r'{\an8}<i>Hello</i> world'
    result = translate_cues(spy, [source], dialect='srt')
    assert result == [r'{\an8}<i>TR_Hello</i> TR_world']
    assert spy.calls == [['Hello', 'world']]


def test_explicit_srt_dialogue_that_looks_like_a_format_label_is_still_text():
    protected = protect_inline('Dialogue: tell me what happened', dialect='srt')
    assert protected.chunks == ('Dialogue: tell me what happened',)
    assert protected.reason is None


def test_quarantined_w16_ass_extension_candidates_remain_opaque():
    spy = Spy()
    source = r'{\xblur2\yblur1}Hello{\f}world'

    result = translate_cues(spy, [source], dialect='ass')

    assert result == [r'{\xblur2\yblur1}TR_Hello{\f}TR_world']
    assert spy.calls == [['Hello', 'world']]


def test_youtube_shake_chroma_and_ruby_spans_preserve_format_specific_mechanics():
    spy = Spy()
    result = translate_cues(spy, [r'{\ytshake(20)\ytchroma}Hello world'], dialect='ass')
    assert result == [r'{\ytshake(20)\ytchroma}TR_Hello world']
    assert spy.calls == [['Hello world']]

    ruby_spy = Spy()
    ruby = r'{\ytruby}Start [漢/かん] middle [字/じ] end'
    ruby_result = translate_cues(ruby_spy, [ruby], dialect='ass')
    assert ruby_result == [r'{\ytruby}TR_Start [漢/かん] TR_middle [字/じ] TR_end']
    assert ruby_spy.calls == [['Start', 'middle', 'end']]
    assert same_control_spans(ruby, ruby_result[0])

    for variant in ('2', '8'):
        variant_source = r'{\\ytruby' + variant + r'}[漢/かん] tail'
        variant_spy = Spy()
        assert translate_cues(variant_spy, [variant_source], dialect='ass') == [
            r'{\\ytruby' + variant + r'}[漢/かん] TR_tail']
        assert variant_spy.calls == [['tail']]

    malformed_spy = Spy()
    malformed_ruby = r'{\ytruby}Visible [unfinished'
    assert translate_cues(malformed_spy, [malformed_ruby], dialect='ass') == [malformed_ruby]
    assert malformed_spy.calls == []
    assert protect_inline(malformed_ruby, dialect='ass').reason == 'malformed ASS ruby annotation'

    injected_spy = Spy(lambda _: [r'[forged/annotation]'])
    source = r'{\ytruby}Visible text'
    assert translate_cues(injected_spy, [source], dialect='ass') == [source]

    karaoke_spy = Spy()
    karaoke = r'{\ytktFade}syllables'
    assert translate_cues(karaoke_spy, [karaoke], dialect='ass') == [karaoke]
    assert karaoke_spy.calls == []
    assert classify_by_tag_content(karaoke) == 'karaoke'


def test_unverified_ass_roots_stay_inside_opaque_block_and_never_reach_provider():
    spy = Spy()
    source = r'{\vr40\facx65\ofrz265\fap-1}Visible words'
    result = translate_cues(spy, [source], dialect='ass')
    assert result == [r'{\vr40\facx65\ofrz265\fap-1}TR_Visible words']
    assert spy.calls == [['Visible words']]


def test_unknown_markup_and_nonstandard_webvtt_close_fail_closed():
    srt_spy = Spy()
    srt_source = '<whispers>Stay here</whispers>'
    assert translate_cues(srt_spy, [srt_source], dialect='srt') == [srt_source]
    assert srt_spy.calls == []

    vtt_spy = Spy()
    vtt_source = '<c.japanese>Read this</c.japanese>'
    assert translate_cues(vtt_spy, [vtt_source], dialect='vtt') == [vtt_source]
    assert vtt_spy.calls == []


def test_v4_corpus_angle_signature_stays_opaque_and_out_of_provider_payload():
    # The v4 catalogue adds this rare angle-delimited form. It is kept as an
    # opaque span by the existing ASS path, rather than learned as executable syntax.
    spy = Spy()
    source = 'Hello <omggg ...>world'

    result = translate_cues(spy, [source], dialect='ass')

    assert result == ['TR_Hello <omggg ...>TR_world']
    assert spy.calls == [['Hello', 'world']]


def test_v5_corpus_ass_extensions_and_extreme_rotation_stay_opaque():
    # These v5-only high-frequency ASS forms are data values within override
    # blocks. They are never provider text, regardless of registry membership.
    spy = Spy()
    source = r'{\\fnLeckerliOne\\frz900}Hello{\\fnAshley}world'

    result = translate_cues(spy, [source], dialect='ass')

    assert result == [r'{\\fnLeckerliOne\\frz900}TR_Hello{\\fnAshley}TR_world']
    assert spy.calls == [['Hello', 'world']]


@pytest.mark.parametrize('adjacent_text', ['Beautiful', 'Football', 'the next word'])
def test_corpus_reported_ass_newline_escape_is_not_greedily_absorbed_into_text(adjacent_text):
    # v2 flags forms like \NBeautiful and \NFootball as rare tokens;
    # ASS defines only the two-character escape, leaving adjacent dialogue intact.
    escape = chr(92) + 'N'
    source = 'First' + escape + adjacent_text
    protected = protect_inline(source, dialect='ass')

    assert protected.reason is None
    assert protected.parts == (('text', 'First'), ('opaque', escape),
                               ('text', adjacent_text))
    assert protected.chunks == ('First', adjacent_text)
    assert protected.rebuild(['Birinci', 'Çevrilmiş']) == 'Birinci' + escape + 'Çevrilmiş'



@pytest.mark.parametrize(('escape', 'tail'), [
    (r'\N', 'to'), (r'\N', 'the'), (r'\N', 'and'),
    (r'\N', 'world'), (r'\n', 'you'), (r'\h', 'I'),
])
def test_ass_separator_suffix_words_remain_translatable_dialogue(escape, tail):
    spy = Spy()
    source = 'Hello' + escape + tail

    result = translate_cues(spy, [source], dialect='ass')

    assert spy.calls == [['Hello', tail]]
    assert result == ['TR_Hello' + escape + 'TR_' + tail]
    assert protect_inline(source, dialect='ass').parts == (
        ('text', 'Hello'), ('opaque', escape), ('text', tail))


def test_real_corpus_ass_tag_families_are_opaque_and_restored_in_place():
    spy = Spy()
    source = (r'{\an8\pos(320,40)\move(1,2,3,4)\org(5,6)'
              r'\blur0.6\bord2\xbord1\ybord1\shad2\xshad-1\yshad1'
              r'\fs42\fscx110\fscy95\fsp1\fnArial\c&H00FF00&'
              r'\1c&H0000FF&\2c&H000000&\3c&HFFFFFF&\4c&H112233&'
              r'\alpha&H00&\1a&H00&\fade(0,255,0,100,200,300,400)'
              r'\t(0,500,\frz10)}Hello{\i1}world{\i0}\Nagain\hfriend')
    protected = protect_inline(source, dialect='ass')
    assert protected.reason is None
    assert protected.chunks == ('Hello', 'world', 'again', 'friend')
    translations = ['Merhaba', 'dünya', 'tekrar', 'dostum']
    assert protected.rebuild(translations) == (
        source.replace('Hello', 'Merhaba').replace('world', 'dünya')
              .replace('again', 'tekrar').replace('friend', 'dostum'))
    assert translate_cues(spy, [source], dialect='ass') == [
        protected.rebuild(['TR_Hello', 'TR_world', 'TR_again', 'TR_friend'])]
    assert spy.calls == [['Hello', 'world', 'again', 'friend']]


def test_html_break_controls_and_empty_adjacent_slots_are_preserved():
    spy = Spy()
    source = 'first<br><br>, second'

    result = translate_cues(spy, [source], dialect='srt')

    assert result == ['TR_first<br><br>TR_, second']
    assert spy.calls == [['first', ', second']]
    assert same_control_spans(source, result[0])


def test_sdh_bracket_music_and_parenthetical_cues_are_dialogue_not_markup():
    spy = Spy()
    source = '[DOOR SLAMS] ♪ I am here ♫ (whispering)'
    assert translate_cues(spy, [source], dialect='srt') == ['TR_' + source]
    assert spy.calls == [[source]]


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

    # A provider may not inject new SRT HTML controls into a dialogue fragment.
    html_source = '<i>Hello</i>'
    assert translate_cues(Spy(lambda _: ['<b>Injected</b>']),
                          [html_source], dialect='srt') == [html_source]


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
