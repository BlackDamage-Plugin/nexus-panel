"""offline_db: tekrar-indirme oturum sentinel'i + başarısız indirme backoff'u.

Gerçekleşen hata: 12 bölümlük bir oturumda AniDB indirmesi (403 / ağ hatası
nedeniyle dosya hiç yazılmadan) her bölümde "İlk kurulum: AniDB Titles
indiriliyor" ile tekrar tekrar deneniyordu.
"""
from __future__ import annotations

import datetime
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import offline_db.constants as C
import offline_db.lookup as L


@pytest.fixture
def offline_env(tmp_path, monkeypatch):
    anidb = tmp_path / 'offline_anidb.json'
    meta = tmp_path / 'offline_db_meta.json'
    monkeypatch.setattr(C, 'ANIDB_JSON_PATH', str(anidb))
    monkeypatch.setattr(L, 'ANIDB_JSON_PATH', str(anidb))   # checks listesi
    monkeypatch.setattr(C, 'META_PATH', str(meta))
    real_needs = C._needs_update
    # anidb için GERÇEK backoff/TTL mantığını çalıştır; diğer anahtarlar bu
    # testlerde hiç denemesin.
    monkeypatch.setattr(
        L, '_needs_update',
        lambda key, ttl: real_needs(key, ttl) if key == 'anidb' else False,
    )
    L._reset_session_state()
    yield {'anidb': anidb, 'meta': meta}
    L._reset_session_state()


def _read_meta(meta_path):
    if not os.path.exists(meta_path):
        return {}
    with open(meta_path, encoding='utf-8') as f:
        return json.load(f)


def _write_meta(meta_path, meta):
    with open(meta_path, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def test_failed_download_runs_once_per_session_then_backs_off(offline_env, monkeypatch, capsys):
    calls = []

    def failing(verbose=True):
        calls.append(1)
        raise RuntimeError('network down')

    monkeypatch.setattr(L, '_download_anidb', failing)

    # Aynı çalıştırmada 3 "bölüm":
    L.update_databases(verbose=True)
    L.update_databases(verbose=True)
    L.update_databases(verbose=True)
    assert calls == [1], 'aynı oturumda ikinci bir indirme denemesi yapılmamalı'
    assert capsys.readouterr().out.count('İlk kurulum: AniDB Titles') == 1

    # Yeni oturum (ör. sonraki süreç): meta backoff penceresi devrede.
    L._reset_session_state()
    L.update_databases(verbose=True)
    assert calls == [1]
    assert 'İlk kurulum' not in capsys.readouterr().out

    # Backoff penceresi dolunca tekrar denenir.
    meta = _read_meta(offline_env['meta'])
    meta['anidb']['last_attempt_at'] = (
        datetime.datetime.now()
        - datetime.timedelta(hours=C.DOWNLOAD_FAILURE_BACKOFF_HOURS + 1)
    ).isoformat()
    _write_meta(offline_env['meta'], meta)
    L.update_databases(verbose=True)
    assert calls == [1, 1]


def test_blocked_403_without_data_is_treated_as_failure(offline_env, monkeypatch):
    """AniDB 403: fonksiyon True döner ama dosya YAZILMAZ → backoff gerekir."""
    calls = []

    def blocked(verbose=True):
        calls.append(1)
        return True  # "hata değil, sessizce geç" — ama dosya yok

    monkeypatch.setattr(L, '_download_anidb', blocked)

    L.update_databases(verbose=True)
    meta = _read_meta(offline_env['meta'])
    assert meta.get('anidb', {}).get('last_ok') is False, \
        'dosya yazılmayan deneme başarısız sayılmalı (backoff kaynağı)'

    # Yeni oturum: dosya yok + backoff → tekrar deneme yok.
    L._reset_session_state()
    L.update_databases(verbose=True)
    assert calls == [1]


def test_successful_download_is_not_repeated(offline_env, monkeypatch, capsys):
    calls = []

    def ok_download(verbose=True):
        calls.append(1)
        offline_env['anidb'].write_text('{"hello": {"title": "x"}}', encoding='utf-8')
        C._mark_updated('anidb', '1_entries')
        return True

    monkeypatch.setattr(L, '_download_anidb', ok_download)

    L.update_databases(verbose=True)
    L._reset_session_state()   # sonraki bölüm / sonraki süreç
    L.update_databases(verbose=True)
    assert calls == [1], 'TTL tazeyken ikinci indirme yapılmamalı'
    assert capsys.readouterr().out.count('İlk kurulum: AniDB Titles') == 1
    assert _read_meta(offline_env['meta'])['anidb']['last_ok'] is True


def test_failed_attempt_records_backoff_meta(offline_env, monkeypatch):
    monkeypatch.setattr(L, '_download_anidb', lambda verbose=True: False)
    L.update_databases(verbose=True)
    entry = _read_meta(offline_env['meta'])['anidb']
    assert entry['last_ok'] is False
    # Zaman damgası okunabilir (backoff penceresi hesaplanabiliyor).
    datetime.datetime.fromisoformat(entry['last_attempt_at'])
