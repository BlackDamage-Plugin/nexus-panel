"""QA-Rescue öncesi eleme: Safety uyumu + gereksiz AI çağrısının kesilmesi.

Gerçekleşen hata: her bölümde ~5 satır QA'ya gidiyor ama Safety (opak/etiket
parçası) veya içerik (kısa isim/ünlem/SFX) gerekçesiyle reddediliyordu —
boş API çağrısı + ``[Safety] N QA edit(s) rejected`` / ``Değişmedi`` gürültüsü.
"""
from __future__ import annotations

import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tests._run_golden import _isolate_side_effects
from tests.fake_translator import FakeTranslator
from tests.test_pipeline_safety import HEADER


def _event(text, ev_type='Dialogue'):
    return types.SimpleNamespace(text=text, type=ev_type)


# ── Birim: filter_rescue_subs ─────────────────────────────────────────────────

def test_filter_drops_styled_and_trivial_keeps_plain_sentences():
    from processor.qa_rescue import filter_rescue_subs

    styled = _event(r'{\an8}Open your eyes my friend')
    trivial = _event('Eren!')
    plain = _event('The boy and the girl will be here.')
    cues = {id(ev): ev.text for ev in (styled, trivial, plain)}

    kept, excluded = filter_rescue_subs([styled, trivial, plain], cues,
                                        {'qa_rescue_signs': True})
    assert kept == [plain]
    assert excluded == 2, 'stil/kod-korumalı ve kısa isim/ünlem/SFX satırları elenmeli'


def test_filter_respects_source_cues_for_control_spans():
    from processor.qa_rescue import filter_rescue_subs

    # Aday düz görünüyor ama KAYNAK etiketli → yayın öncesi denetim reddeder.
    ev = _event('Hello there')
    cues = {id(ev): r'Hello{\i1}there{\i0}'}
    kept, excluded = filter_rescue_subs([ev], cues, {'qa_rescue_signs': True})
    assert kept == [] and excluded == 1


def test_filter_comment_rules_follow_signs_preference():
    from processor.qa_rescue import filter_rescue_subs

    sign = _event('English credit line here', 'Comment')
    cues = {id(sign): sign.text}

    kept, excluded = filter_rescue_subs([sign], cues, {'qa_rescue_signs': True})
    assert kept == [sign] and excluded == 0

    # Kapalıyken QA zaten dokunmaz → israf yok, sayıma dahil değil.
    kept, excluded = filter_rescue_subs([sign], cues, {'qa_rescue_signs': False})
    assert kept == [] and excluded == 0


def test_worth_rescuing_classification():
    from processor.qa_rescue import worth_rescuing

    # Çevrilmemesi gerekenler: kısa özel isim / ünlem / ses efekti
    for text in ('Eren!', 'Misaki', 'Tch.', 'Gasp!', 'DOOM', 'Hello!',
                 'Oh God', 'Mr. Smith'):
        assert not worth_rescuing(text), text
    # Gerçek cümleler çevrilmeli
    for text in ('The boy and the girl will be here.', 'Come on!',
                 'GET OUT NOW', 'W-wait', 'No way'):
        assert worth_rescuing(text), text


# ── Boru hattı: QA model'e yalnızca uygun satırları göndermeli ───────────────

# Batch yanıtları: her satır DÜŞÜK benzerlikli farklı bir metinle "çevrilir"
# (retry/fallback yoluna düşmeden) — kaçırmış/gözden kaçırılmış satırlar
# senaryosu: adaylar İngilizce kalır ve QA'ya düşer.
_REPLY_MAP = {
    'English credit line here': 'Several different english words appear',
    '{\\i1}Styled credit text{\\i0}': 'Entirely other caption letters go',
    'Eren!': 'Go Now!',
}


class _SingleLineSpy(FakeTranslator):
    """Batch'e düşük-benzerli reply üretir; tekil (QA) çağrıları kaydeder."""

    def __init__(self, replies=None):
        super().__init__()
        self.replies = dict(replies or _REPLY_MAP)
        self.batch_calls = []
        self.single_calls = []

    def translate_batch(self, texts, **kwargs):
        self.batch_calls.append(list(texts))
        out = []
        for text in texts:
            prefix = ''
            key = text
            if key.startswith('[SIGN] '):
                prefix, key = '[SIGN] ', key[len('[SIGN] '):]
            # Bilinmeyen satırlar sözde-Türkçe ile değişir (retry tetiklemez).
            value = self.replies.get(key)
            out.append(prefix + value if value is not None
                       else FakeTranslator.translate_batch(self, [key])[0])
        return out

    def translate_single_line(self, text, retries=3, **kwargs):
        self.single_calls.append(text)
        return super().translate_single_line(text, retries)


def _run_pipeline(tmp_path, source_text, prefs_extra=None):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'source.ass'
    output = tmp_path / 'output.ass'
    source.write_text(HEADER + source_text, encoding='utf-8')
    prefs = load_prefs()
    prefs.update({
        'translate': True, 'force_translate': True,
        'use_fandom_glossary': False, 'qa_rescue_pass': True,
        'qa_rescue_signs': True, 'rescue_pass': False,
        'use_song_lyrics_pass': False, 'generate_html_report': False,
        'validate_cps_cpl': False, 'check_timing_overlaps': False,
        'cps_shorten': False, 'fail_safe_translation': False,
        'media_title': '', 'series_title': '',
    })
    prefs.update(prefs_extra or {})
    spy = _SingleLineSpy()
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=spy, output_path=str(output))
    assert result['success'] is True, result
    return source, output, spy, result


def test_pipeline_qa_never_sends_filtered_lines_and_never_rejects(
        monkeypatch, tmp_path, capsys):
    source_text = (
        'Comment: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,'
        'English credit line here\n'
        'Comment: 0,0:00:04.00,0:00:06.00,Default,,0,0,0,,'
        r'{\i1}Styled credit text{\i0}' '\n'
        'Dialogue: 0,0:00:07.00,0:00:09.00,Default,,0,0,0,,Eren!\n'
    )
    _source, _output, spy, _result = _run_pipeline(tmp_path, source_text)
    out = capsys.readouterr().out

    # 1) Safety reddi oluşmaz: eleme, QA öncesinde yapılmıştır.
    assert 'QA edit(s) rejected' not in out
    # 2) 2 satır önceden elendi (etiketli comment + kısa "Eren!").
    assert '2 satır önceden elendi' in out
    # 3) Model'e yalnızca uygun, düz İngilizce satır gitti (batch'in
    #    bıraktığı hâliyle — kısa isim/etikli satır asla tekil çağrıya uğramadı).
    expected_candidate = _REPLY_MAP['English credit line here']
    assert spy.single_calls == [expected_candidate]
    for blocked in ('Styled credit text', 'Go Now!', 'Eren!'):
        assert all(blocked not in call for call in spy.single_calls)


def test_pipeline_qa_report_totals_stay_consistent_after_prefilter(
        monkeypatch, tmp_path):
    """Filtreleme rapor sayaçlarını bozmasın: total_tr tüm Dialogue'ları sayar."""
    source_text = (
        'Comment: 0,0:00:01.00,0:00:03.00,Default,,0,0,0,,'
        'English credit line here\n'
        'Dialogue: 0,0:00:07.00,0:00:09.00,Default,,0,0,0,,Eren!\n'
    )
    _source, _output, spy, _result = _run_pipeline(tmp_path, source_text)
    from translation_report import get_report
    report = get_report()
    assert report is not None
    stats = getattr(report, 'qa_stats', None) or {}
    # QA yalnızca uygun adayı (comment) gördü; eleme nedeniyle eksik görmemesi
    # gereken sayaç, dosyadaki tüm Dialogue satırlarıyla hizalı kalmalı:
    # "Go Now!" (QA'ya gitmeyen kısa satır) + QA'nın Dialogue'a çevirdiği
    # comment = 2.
    assert int(stats.get('total_tr') or 0) == 2
    # Güvenlik reddi üretmeden tekil kurtarma çalıştı.
    assert spy.single_calls == [_REPLY_MAP['English credit line here']]
