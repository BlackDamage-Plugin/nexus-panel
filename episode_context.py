# episode_context.py
# ─────────────────────────────────────────────────────────────────────────────
# Bölümler arası çeviri devamlılığı.
#
# Her bölüm bittikten sonra son N (kaynak, çeviri) satır çiftini
# episode_context.json'a kaydeder. Bir sonraki bölüm başında bu çiftler
# translator'ın sliding window'una "ön yükleme" olarak eklenir.
# Böylece AI ilk batch'te önceki bölümün sonunu görür ve tutarlı devam eder.
# ─────────────────────────────────────────────────────────────────────────────

import os
import re
import json
from datetime import datetime, timezone
from typing import List, Tuple, Optional

CONTEXT_FILE  = None   # lazy init → os.getcwd() kullanır
KEEP_PAIRS    = 25     # kaç (src, tr) çifti sakla / yükle (8'den 25'e çıkarıldı)
MAX_PAIR_CHARS = 200   # çift başına maks. karakter (120'den 200'e çıkarıldı)

# ── File path ────────────────────────────────────────────────────────────────

def _ctx_path() -> str:
    # Never write episode memory into the frozen installation directory.
    from nexus_paths import user_root
    return os.path.join(str(user_root()), "episode_context.json")


def _load() -> dict:
    p = _ctx_path()
    if os.path.isfile(p):
        try:
            return json.load(open(p, "r", encoding="utf-8"))
        except Exception:
            pass
    return {}


def _save(data: dict) -> None:
    try:
        json.dump(data, open(_ctx_path(), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[EpisodeCtx] Kayıt hatası: {e}")


# ── Seri anahtarı ─────────────────────────────────────────────────────────────

def _make_key(series_title: str, season: Optional[int] = None) -> str:
    """
    "Sword Art Online" + season=1  →  "Sword Art Online|S01"
    "Sword Art Online" + season=None  →  "Sword Art Online"
    """
    key = " ".join(str(series_title or "").split())
    if season not in (None, ""):
        try:
            season_num = int(season)
        except (TypeError, ValueError):
            return ""
        if not 1 <= season_num <= 99:
            return ""
        key += f"|S{season_num:02d}"
    return key


# ── Ana API ──────────────────────────────────────────────────────────────────

def save_episode_context(
    series_title: str,
    pairs: List[Tuple[str, str]],
    season: Optional[int] = None,
    episode: Optional[int] = None,
) -> None:
    """
    Bölüm bitince çağrılır.
    pairs: translator._context_window'dan alınan [(src, tr), ...] listesi.
    """
    if not series_title or not pairs:
        return
    clean_pairs = [
        (pair[0], pair[1]) for pair in pairs
        if isinstance(pair, (list, tuple)) and len(pair) == 2
        and isinstance(pair[0], str) and isinstance(pair[1], str)
        and pair[0].strip() and pair[1].strip()
    ]
    if not clean_pairs:
        return
    try:
        episode_num = int(episode)
    except (TypeError, ValueError):
        return
    if not 1 <= episode_num <= 9999:
        return

    key = _make_key(series_title, season)
    if not key:
        return
    store = _load()

    # Eğer aynı bölüm yeniden işleniyorsa (diff==0) mevcut kaydi KORUMA, üstune yazma
    existing = store.get(key, {})
    existing_ep = existing.get("episode")
    if existing_ep is not None and episode is not None:
        try:
            if int(existing_ep) == int(episode) and len(existing.get("pairs", [])) >= KEEP_PAIRS // 2:
                # Aynı bölüm yeterli bağlam var, üstune yazma
                print(f"[EpisodeCtx] '{key}' Bölüm {episode} zaten kayitli — korunuyor.")
                return
        except (ValueError, TypeError):
            pass

    # Son KEEP_PAIRS çifti sakla; çok uzun metinleri kırp
    trimmed = [
        (src[:MAX_PAIR_CHARS], tr[:MAX_PAIR_CHARS])
        for src, tr in clean_pairs[-KEEP_PAIRS:]
    ]

    store[key] = {
        "pairs":      trimmed,
        "episode":    episode_num,
        "saved_at":   datetime.now(timezone.utc).isoformat(),
    }
    _save(store)
    print(f"[EpisodeCtx] '{key}' — {len(trimmed)} çift kaydedildi "
          f"(bölüm {episode or '?'})")


def load_episode_context(
    series_title: str,
    season: Optional[int] = None,
    current_episode: Optional[int] = None,
) -> List[Tuple[str, str]]:
    """
    Bir sonraki bölüm başında çağrılır.
    Önceki bölümün son çiftlerini döndürür.
    Kayıt yoksa boş liste döner.

    Bölüm numarası zorunludur. Yalnızca aynı bölümün tekrarı veya hemen
    sonraki bölüm için bağlam yüklenir; boş, geriye dönük ya da arada bölüm
    atlanan durumlarda eski bağlam atlanır.
    """
    if not series_title:
        return []
    try:
        current_num = int(current_episode)
    except (TypeError, ValueError):
        # Without an episode number, continuity cannot be ordered safely.
        return []
    if not 1 <= current_num <= 9999:
        return []

    key = _make_key(series_title, season)
    if not key:
        return []
    store = _load()
    entry = store.get(key)
    if not entry:
        return []

    # ── Sıra güvenlik kontrolü ───────────────────────────────────────────────
    try:
        saved_num = int(entry.get("episode"))
    except (TypeError, ValueError):
        return []
    if not 1 <= saved_num <= 9999:
        return []
    diff = current_num - saved_num
    if diff < 0:
        print(f"[EpisodeCtx] Geriye gidis: kayit E{saved_num}, "
              f"simdi E{current_num} → baglam atlanıyor.")
        return []
    if diff > 1:
        print(f"[EpisodeCtx] Arada bolum var (E{saved_num} → E{current_num}); "
              f"eski baglam güvenlik için atlandı.")
        return []
    # diff == 0: same episode reprocessing; diff == 1: immediate next episode.
    # ────────────────────────────────────────────────────────────────────────

    raw_pairs = entry.get("pairs", [])
    if not isinstance(raw_pairs, list):
        return []
    pairs = [
        (pair[0], pair[1]) for pair in raw_pairs
        if isinstance(pair, (list, tuple)) and len(pair) == 2
        and isinstance(pair[0], str) and isinstance(pair[1], str)
    ]
    if pairs:
        ep = entry.get("episode", "?")
        print(f"[EpisodeCtx] '{key}' — bölüm {ep}'den {len(pairs)} bağlam çifti yüklendi")
    return pairs


def clear_series_context(series_title: str, season: Optional[int] = None) -> None:
    """Bir seri/sezon kaydını siler."""
    key   = _make_key(series_title, season)
    store = _load()
    if key in store:
        del store[key]
        _save(store)
        print(f"[EpisodeCtx] '{key}' temizlendi.")
