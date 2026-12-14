"""
glossary/franchise_cache.py
===========================
Franchise bazlı kalıcı önbellek — şema v3 (rapor Bölüm 6).

Yerleşim (PyInstaller frozen: nexus_paths.user_root() altı):
  {user_root}/glossary_cache/
    index.json                    # stable_key → franchise_key eşlemesi + işaretler
    franchises/{key}.json         # franchise ana verisi (tüm sezonlar paylaşır)
    seasons/{key}.json            # sezon katmanı (aktif terimler, sezon cast)
    verification/{slug}.json      # karakter kapısı kanıtı ("Neden bu wiki?")

Hız hedefi: franchise başına tek JSON okuması < 20 ms; oturum içi bellek
önbelleği ile tekrar okuma < 1 ms. Atomic yazma (tempfile + os.replace).

Migrasyon KARARI #3: eski series_glossary.json SİLİNMEZ — franchiselara
taşındıktan sonra series_glossary.json.bak olarak yedeklenir (.bak varsa
üstüne yazılmaz; zaman damgalı yedek üretilir).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

_MEM: dict = {}
_MEM_LOCK = threading.Lock()
MEM_LIMIT = 32

LEGACY_NAME = "series_glossary.json"


def cache_root(override: Optional[os.PathLike] = None) -> Path:
    """Önbellek kökü: override > NEXUS_USER_DIR/user_root > paket dizini."""
    if override is not None:
        return Path(override)
    try:
        from nexus_paths import user_root
        return Path(str(user_root())) / "glossary_cache"
    except Exception:
        return Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) / "glossary_cache"


def _safe_name(key: str, prefix: str = "") -> str:
    key = (key or "").strip()
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", key)[:80].strip("_")
    return f"{prefix}{safe or 'unnamed'}"


def _atomic_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, str(path))
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _read_json(path: Path) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


# ── Bellek önbelleği (< 20 ms hedefi) ──────────────────────────────────────

def _mem_get(path: Path) -> Optional[dict]:
    with _MEM_LOCK:
        entry = _MEM.get(str(path))
    if entry is None:
        return None
    mtime, data = entry
    try:
        if path.stat().st_mtime != mtime:
            return None
    except OSError:
        return None
    return data


def _mem_put(path: Path, data: dict) -> None:
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = time.time()
    with _MEM_LOCK:
        if len(_MEM) >= MEM_LIMIT:
            _MEM.pop(next(iter(_MEM)), None)
        _MEM[str(path)] = (mtime, data)


def clear_memory() -> None:
    with _MEM_LOCK:
        _MEM.clear()


# ── Dosya yolları ──────────────────────────────────────────────────────────

def franchise_path(root: Path, franchise_key: str) -> Path:
    return Path(root) / "franchises" / f"{_safe_name(franchise_key)}.json"


def season_path(root: Path, season_key: str) -> Path:
    return Path(root) / "seasons" / f"{_safe_name(season_key)}.json"


def verification_path(root: Path, wiki_slug: str) -> Path:
    return Path(root) / "verification" / f"{_safe_name(wiki_slug)}.json"


def index_path(root: Path) -> Path:
    return Path(root) / "index.json"


# ── Franchise (ana veri — tüm sezonlar paylaşır) ───────────────────────────

def get_franchise(root: Optional[os.PathLike], franchise_key: str) -> Optional[dict]:
    root = cache_root(root)
    path = franchise_path(root, franchise_key)
    cached = _mem_get(path)
    if cached is not None:
        return cached
    data = _read_json(path)
    if data is not None:
        _mem_put(path, data)
    return data


def put_franchise(root: Optional[os.PathLike], franchise_key: str,
                  data: dict) -> Path:
    root = cache_root(root)
    payload = dict(data or {})
    payload.setdefault("franchise_key", franchise_key)
    payload["fetched_at"] = payload.get("fetched_at") or \
        datetime.now(timezone.utc).isoformat()
    path = franchise_path(root, franchise_key)
    _atomic_write(path, payload)
    _mem_put(path, payload)
    _update_index(root, {"franchises": {franchise_key: path.name}})
    return path


# ── Sezon katmanı ──────────────────────────────────────────────────────────

def get_season(root: Optional[os.PathLike], season_key: str) -> Optional[dict]:
    root = cache_root(root)
    path = season_path(root, season_key)
    cached = _mem_get(path)
    if cached is not None:
        return cached
    data = _read_json(path)
    if data is not None:
        _mem_put(path, data)
    return data


def put_season(root: Optional[os.PathLike], season_key: str, data: dict) -> Path:
    root = cache_root(root)
    payload = dict(data or {})
    payload.setdefault("season_key", season_key)
    payload["fetched_at"] = payload.get("fetched_at") or \
        datetime.now(timezone.utc).isoformat()
    path = season_path(root, season_key)
    _atomic_write(path, payload)
    _mem_put(path, payload)
    _update_index(root, {"seasons": {season_key: path.name}})
    return path


# ── Karakter kapısı kanıtı ─────────────────────────────────────────────────

def get_verification(root: Optional[os.PathLike], wiki_slug: str) -> Optional[dict]:
    root = cache_root(root)
    return _read_json(verification_path(root, wiki_slug))


def put_verification(root: Optional[os.PathLike], wiki_slug: str,
                     evidence: dict) -> Path:
    root = cache_root(root)
    path = verification_path(root, wiki_slug)
    _atomic_write(path, dict(evidence or {}))
    return path


# ── İndeks ─────────────────────────────────────────────────────────────────

def _update_index(root: Path, patch: dict) -> None:
    path = index_path(root)
    data = _read_json(path) or {}
    for key, value in patch.items():
        if isinstance(value, dict):
            data.setdefault(key, {}).update(value)
        else:
            data[key] = value
    _atomic_write(path, data)


def load_index(root: Optional[os.PathLike]) -> dict:
    root = cache_root(root)
    return _read_json(index_path(root)) or {}


# ── Migrasyon (Karar #3: .bak yedekleme) ───────────────────────────────────

def _backup_path(legacy: Path) -> Path:
    bak = legacy.with_name(legacy.name + ".bak")
    if not bak.exists():
        return bak
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return legacy.with_name(f"{legacy.name}.{stamp}.bak")


def migrate_legacy_series_glossary(root: Optional[os.PathLike] = None,
                                   legacy_path: Optional[os.PathLike] = None
                                   ) -> dict:
    """
    Eski series_glossary.json içeriğini franchises/ altına taşır ve dosyayı
    series_glossary.json.bak olarak YEDEKLER (silinecek DEĞİL).

    Döner: {"migrated": n, "skipped": n, "backup": str, "already": bool}
    """
    root = cache_root(root)
    index = load_index(root)
    if index.get("legacy_migrated") and legacy_path is None:
        return {"migrated": 0, "skipped": 0,
                "backup": str(index.get("legacy_backup", "")), "already": True}

    legacy = Path(legacy_path) if legacy_path else _find_legacy()
    if legacy is None or not legacy.is_file():
        _update_index(root, {"legacy_migrated": True})
        return {"migrated": 0, "skipped": 0, "backup": "", "already": False}

    data = _read_json(legacy) or {}
    migrated = skipped = 0
    for key, entry in data.items():
        if key == "__canonical_titles__" or not isinstance(entry, dict):
            skipped += 1
            continue
        wiki = (entry.get("wiki") or "").strip()
        terms = entry.get("terms") or {}
        if not wiki or not terms:
            skipped += 1
            continue
        franchise_key = f"wiki_{wiki.lower()}"
        existing = get_franchise(root, franchise_key) or {}
        merged_terms = dict(existing.get("terms") or {})
        for group, values in terms.items():
            bucket = merged_terms.setdefault(group, [])
            for term in values:
                if term not in bucket:
                    bucket.append(term)
        meta = dict(existing.get("metadata") or {})
        meta.update(entry.get("metadata") or {})
        put_franchise(root, franchise_key, {
            "wiki": wiki, "terms": merged_terms, "metadata": meta,
            "source": "legacy-migration",
            "fetched_at": entry.get("fetched_at"),
        })
        _update_index(root, {"map": {key: franchise_key}})
        migrated += 1

    backup = _backup_path(legacy)
    try:
        os.replace(str(legacy), str(backup))
    except OSError:
        backup = legacy
    _update_index(root, {"legacy_migrated": True, "legacy_backup": str(backup)})
    return {"migrated": migrated, "skipped": skipped,
            "backup": str(backup), "already": False}


def _find_legacy() -> Optional[Path]:
    candidates: list = []
    try:
        from nexus_paths import user_root
        candidates.append(Path(str(user_root())) / "glossary" / LEGACY_NAME)
    except Exception:
        pass
    pkg_dir = Path(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(pkg_dir / LEGACY_NAME)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


# ── Okuma hızı yardımcısı (T5 performans smoke için) ───────────────────────

def timed_read(root: Optional[os.PathLike], franchise_key: str) -> tuple:
    """(data, elapsed_ms) — disk soğuk okuma ölçümü."""
    root = cache_root(root)
    clear_memory()
    t0 = time.perf_counter()
    data = get_franchise(root, franchise_key)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return data, elapsed_ms
