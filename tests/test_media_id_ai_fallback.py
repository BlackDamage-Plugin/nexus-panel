"""media_id: Antigravity timeout/JSON hatalarında kesintisiz fallback.

Gerçekleşen hata: 12 bölümlük oturumda her bölüm için AI sınıflandırma
yeniden deneniyor ve Antigravity proxy'si ReadTimeout / JSONDecodeError
veriyordu; aynı seri oturumda tekrar tekrar başarısız AI çağrısı yapılıyordu.
"""
from __future__ import annotations

import json
import os
import sys

import pytest
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from media_id import ai_tools


@pytest.fixture(autouse=True)
def clean_ai_session():
    ai_tools._reset_ai_session_state()
    yield
    ai_tools._reset_ai_session_state()


def _patch_antigravity_route(monkeypatch, provider_post):
    import model_catalog
    monkeypatch.setattr(model_catalog, 'preparation_routes',
                        lambda pref, tcfg: ('antigravity',))
    monkeypatch.setattr(model_catalog, 'auxiliary_model',
                        lambda *a, **k: 'AG:test-model')
    monkeypatch.setattr(model_catalog, 'ag_chat_url',
                        lambda u='': 'http://proxy.local/v1/chat/completions')
    monkeypatch.setattr(ai_tools, 'provider_halted', lambda p: False)
    monkeypatch.setattr(ai_tools, 'provider_post', provider_post)


def test_classify_failure_is_deduped_per_series_in_session(monkeypatch, capsys):
    attempts = []
    monkeypatch.setattr(
        ai_tools, '_ai_query_direct',
        lambda *a, **k: attempts.append(a) or None,
    )
    results = [
        ai_tools._ai_classify_media(f'Girly Air Force / Girly.Air.Force.S01E{n:02d}.ass')
        for n in (4, 5, 6)
    ]
    assert results == [None, None, None]
    assert len(attempts) == 1, 'aynı seri için AI sınıflandırma oturumda yalnızca 1 kez denenmeli'
    out = capsys.readouterr().out
    assert out.count('AI siniflandirma bu oturumda daha once basarisiz') == 1


def test_classify_success_is_cached_per_file(monkeypatch):
    payload = json.dumps({
        'title': 'Girly Air Force', 'alt_title': None,
        'search_hint': 'Girly Air Force', 'media_type': 'anime',
        'season': 1, 'season_title': None, 'part': None,
    })
    attempts = []
    monkeypatch.setattr(ai_tools, '_ai_query_direct',
                        lambda *a, **k: attempts.append(1) or payload)
    first = ai_tools._ai_classify_media('Girly Air Force / Girly.Air.Force.S01E04.ass')
    second = ai_tools._ai_classify_media('Girly Air Force / Girly.Air.Force.S01E04.ass')
    assert first is not None and first['title'] == 'Girly Air Force'
    assert second == first
    assert len(attempts) == 1


def test_unknown_title_is_not_retried_in_session(monkeypatch):
    attempts = []
    monkeypatch.setattr(
        ai_tools, '_ai_query_direct',
        lambda *a, **k: attempts.append(1) or 'UNKNOWN',
    )
    assert ai_tools._ai_classify_media('Girly Air Force / E04.ass') is None
    assert ai_tools._ai_classify_media('Girly Air Force / E05.ass') is None
    assert len(attempts) == 1


def test_antigravity_read_timeout_logs_cleanly_and_returns_none(monkeypatch, capsys):
    def timeout_post(*a, **k):
        raise requests.exceptions.ReadTimeout('read timed out')

    _patch_antigravity_route(monkeypatch, timeout_post)
    assert ai_tools._ai_query_direct('prompt') is None   # kırılmadan döner
    out = capsys.readouterr().out
    assert 'zaman asimi' in out and 'fallback' in out
    assert 'Traceback' not in out


def test_antigravity_invalid_json_body_logs_cleanly_and_returns_none(monkeypatch, capsys):
    class FakeResp:
        status_code = 200

        def json(self):
            raise json.JSONDecodeError('Expecting value', '<html>', 0)

    _patch_antigravity_route(monkeypatch, lambda *a, **k: FakeResp())
    assert ai_tools._ai_query_direct('prompt') is None   # kırılmadan döner
    out = capsys.readouterr().out
    assert 'gecersiz JSON yaniti' in out and 'fallback' in out


def test_identify_title_failure_is_deduped_per_series(monkeypatch):
    attempts = []
    monkeypatch.setattr(ai_tools, '_ai_query_direct',
                        lambda *a, **k: attempts.append(1) or None)
    assert ai_tools._ai_identify_title('Girly Air Force S01E04.ass') is None
    assert ai_tools._ai_identify_title('Girly Air Force S01E05.ass') is None
    assert len(attempts) == 1, 'aynı seri için AI dosya-adı analizi oturumda 1 kez denenmeli'


def test_other_episode_file_still_classified_after_other_series_failure(monkeypatch):
    """Seri çapası ayrı seri dosyalarını kilitlememeli."""
    attempts = []
    monkeypatch.setattr(ai_tools, '_ai_query_direct',
                        lambda *a, **k: attempts.append(1) or None)
    assert ai_tools._ai_classify_media('Girly Air Force / E04.ass') is None
    assert ai_tools._ai_classify_media('Other Show / E01.ass') is None
    assert len(attempts) == 2
