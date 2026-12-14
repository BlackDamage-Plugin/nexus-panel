"""Persistent pre-translation media selection store & confidence gate.

Stores user-confirmed media identifications, batch-selected context items
(characters, terms, factions, episode notes), and scope bindings (file / folder /
series) under the writable NEXUS user directory so translations never have to
guess blindly on ambiguous filenames like ``E21 - Beyond Time.mkv``.

Automatically integrates with optional extended source modules when present:
- ``media_id.extended_sources`` (Arena AI #1: multi-catalog + episode reverse lookup)
- ``glossary.extended_lore_sources`` (Arena AI #2: multi-wiki + selectable lore bundle)
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from nexus_paths import user_root

STORE_FILENAME = "media_selections.json"
STORE_VERSION = 1

# Generic folders where saving a folder-wide binding by default would pollute
# unrelated files (users can still explicitly opt in if they want).
GENERIC_FOLDER_NAMES = frozenset({
    "downloads", "download", "indirilenler",
    "desktop", "masaüstü", "masaustu",
    "documents", "belgeler", "videos", "videolar",
    "movies", "filmler", "temp", "tmp", "new folder", "yeni klasör",
})

_EPISODE_ONLY_STEM_RE = re.compile(
    r"^(?:s\d{1,2}\s*[-_. ]*)?(?:e|ep|episode|bolum|bölüm|ova|sp|special)?\s*\d{1,4}"
    r"(?:\s*[-_. :]+.*)?$",
    re.IGNORECASE,
)


def selection_store_path(root: Path | str | None = None) -> Path:
    base = Path(root) if root is not None else user_root()
    return base / STORE_FILENAME


def _norm_path(path: str) -> str:
    try:
        return os.path.normcase(os.path.abspath(str(path).strip()))
    except Exception:
        return str(path).strip().lower()


def _norm_series_key(title: str, season: Any = None) -> str:
    clean = re.sub(r"[^a-z0-9]+", "_", str(title or "").lower()).strip("_")
    if season not in (None, "", 0, "0"):
        return f"{clean}__s{season}"
    return clean or "unknown"


def is_generic_folder(folder_path: str) -> bool:
    normalized = str(folder_path or "").replace("\\", "/").rstrip("/")
    name = normalized.rsplit("/", 1)[-1].strip().lower()
    return (not name) or (name in GENERIC_FOLDER_NAMES)


def load_selection_store(root: Path | str | None = None) -> dict[str, Any]:
    path = selection_store_path(root)
    empty = {"version": STORE_VERSION, "files": {}, "folders": {}, "series": {}}
    if not path.is_file():
        return empty
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return empty
        data.setdefault("version", STORE_VERSION)
        data.setdefault("files", {})
        data.setdefault("folders", {})
        data.setdefault("series", {})
        return data
    except Exception:
        return empty


def save_selection_store(data: dict[str, Any], root: Path | str | None = None) -> Path:
    path = selection_store_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
    return path


def build_selectable_items_from_metadata(
    metadata: dict[str, Any] | None,
    *,
    season: Any = None,
    episode: Any = None,
    fetch_extended: bool = True,
) -> list[dict[str, Any]]:
    """Build normalized selectable context items from standard metadata + optional Arena #2 bundle."""
    meta = metadata if isinstance(metadata, dict) else {}
    items: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(category: str, name: str, *, native: str = "", suggested_tr: str = "",
             gender: str = "unknown", role: str = "", desc: str = "",
             source: str = "", selected: bool = True):
        clean_name = " ".join(str(name or "").split()).strip()
        if not clean_name:
            return
        dedup_key = f"{category}:{clean_name.lower()}"
        if dedup_key in seen:
            return
        seen.add(dedup_key)
        item_id = hashlib.sha1(dedup_key.encode("utf-8")).hexdigest()[:10]
        items.append({
            "item_id": item_id,
            "category": category,
            "source_name": clean_name,
            "native_name": str(native or "").strip(),
            "suggested_tr": str(suggested_tr or "").strip(),
            "gender": str(gender or "unknown").strip(),
            "role": str(role or "").strip(),
            "description": " ".join(str(desc or "").split())[:180],
            "source": str(source or meta.get("source") or "metadata"),
            "selected": bool(selected),
        })

    # Optional Arena AI #2 extended lore bundle (auto-used when available)
    title = str(meta.get("title") or meta.get("english_title") or "").strip()
    if fetch_extended and title:
        try:
            from glossary.extended_lore_sources import build_selectable_context_bundle
            ext_ids = meta.get("external_ids") if isinstance(meta.get("external_ids"), dict) else {}
            bundle = build_selectable_context_bundle(
                title,
                media_type=str(meta.get("media_type") or meta.get("resolved_media_type") or "unknown"),
                season=int(season) if str(season or "").isdigit() else None,
                episode=int(episode) if str(episode or "").isdigit() else None,
                external_ids=ext_ids,
                timeout=6.0,
            )
            for it in getattr(bundle, "items", []) or []:
                _add(
                    getattr(it, "category", "term"),
                    getattr(it, "source_name", ""),
                    native=getattr(it, "native_name", ""),
                    suggested_tr=getattr(it, "suggested_tr", ""),
                    gender=getattr(it, "gender", "unknown"),
                    role=getattr(it, "role", ""),
                    desc=getattr(it, "description", ""),
                    source=getattr(it, "source", "extended_lore"),
                    selected=bool(getattr(it, "selected_by_default", True)),
                )
        except Exception:
            pass

    # Standard metadata characters
    chars = meta.get("characters") or []
    if isinstance(chars, list):
        for ch in chars[:40]:
            if isinstance(ch, dict):
                _add(
                    "character",
                    ch.get("name") or ch.get("full") or ch.get("en") or "",
                    native=ch.get("native") or ch.get("jp") or "",
                    suggested_tr=ch.get("tr") or "",
                    gender=ch.get("gender") or "unknown",
                    role=ch.get("role") or "",
                    desc=ch.get("description") or ch.get("desc") or "",
                    source=str(meta.get("source") or "metadata"),
                    selected=True,
                )
            elif isinstance(ch, str) and ch.strip():
                _add("character", ch.strip(), source=str(meta.get("source") or "metadata"), selected=True)

    # Genres / themes as lightweight tone hints
    genres = meta.get("genres") or []
    if isinstance(genres, list) and genres:
        _add(
            "episode_note",
            "Türler: " + ", ".join(str(g) for g in genres[:8] if g),
            source=str(meta.get("source") or "metadata"),
            selected=True,
        )

    # Synopsis snippet
    synopsis = str(meta.get("synopsis") or meta.get("overview") or "").strip()
    if synopsis:
        _add(
            "episode_note",
            "Özet: " + " ".join(synopsis.split())[:160],
            source=str(meta.get("source") or "metadata"),
            selected=True,
        )

    # Matched episode info if present
    matched_ep = meta.get("matched_episode")
    if isinstance(matched_ep, dict) and (matched_ep.get("title") or matched_ep.get("synopsis")):
        ep_label = f"Bölüm {matched_ep.get('number', episode or '?')}: {matched_ep.get('title', '')}".strip()
        _add(
            "episode_note",
            ep_label,
            desc=str(matched_ep.get("synopsis") or ""),
            source=str(meta.get("source") or "metadata"),
            selected=True,
        )

    return items


def render_selected_context_text(
    metadata: dict[str, Any],
    selected_items: list[dict[str, Any]] | None = None,
    *,
    season: Any = None,
    episode: Any = None,
    max_chars: int = 2400,
) -> str:
    """Render a compact, token-efficient translation context block from user-confirmed choices."""
    meta = metadata if isinstance(metadata, dict) else {}
    title = str(meta.get("title") or meta.get("english_title") or "Unknown").strip()
    native = str(meta.get("native_title") or meta.get("title_japanese") or "").strip()
    mtype = str(meta.get("media_type") or meta.get("resolved_media_type") or "unknown").strip()
    year = meta.get("year") or ""

    header = f"MEDIA CONTEXT (USER CONFIRMED): {title}"
    if native and native.lower() != title.lower():
        header += f" ({native})"
    tags = []
    if mtype and mtype != "unknown":
        tags.append(f"Type={mtype}")
    if year:
        tags.append(f"Year={year}")
    if season not in (None, "", 0, "0"):
        tags.append(f"Season={season}")
    if episode not in (None, "", 0, "0"):
        tags.append(f"Episode={episode}")
    if tags:
        header += " | " + ", ".join(tags)

    lines = [header]
    active = [it for it in (selected_items or []) if it.get("selected", True)]

    by_cat: dict[str, list[dict[str, Any]]] = {}
    for it in active:
        by_cat.setdefault(str(it.get("category") or "term"), []).append(it)

    cat_labels = (
        ("character", "CHARACTERS"),
        ("faction", "FACTIONS / ORGS"),
        ("location", "LOCATIONS"),
        ("term", "TERMS / SKILLS"),
        ("honorific_rule", "HONORIFICS / SPEECH"),
        ("episode_note", "NOTES"),
    )
    for cat_key, label in cat_labels:
        group = by_cat.get(cat_key)
        if not group:
            continue
        rendered_entries = []
        for it in group[:30]:
            piece = str(it.get("source_name") or "").strip()
            if not piece:
                continue
            if it.get("suggested_tr"):
                piece += f" -> {it['suggested_tr']}"
            g = str(it.get("gender") or "")
            if g in ("male", "female"):
                piece += f" [{g}]"
            if it.get("description") and cat_key != "episode_note":
                piece += f" ({it['description'][:60]})"
            rendered_entries.append(piece)
        if rendered_entries:
            lines.append(f"{label}: " + "; ".join(rendered_entries))

    out = "\n".join(lines)
    if len(out) > max_chars:
        out = out[: max_chars - 3].rstrip() + "..."
    return out


def save_user_selection(
    target_path: str,
    metadata: dict[str, Any],
    *,
    selected_items: list[dict[str, Any]] | None = None,
    season: Any = None,
    episode: Any = None,
    save_for_folder: bool = False,
    context_text: str | None = None,
    root: Path | str | None = None,
) -> dict[str, Any]:
    """Persist user-confirmed media selection for file, optional folder, and series."""
    store = load_selection_store(root)
    meta = dict(metadata or {})
    if season not in (None, ""):
        meta["season"] = season
    if episode not in (None, ""):
        meta["episode"] = episode

    items = list(selected_items) if selected_items is not None else build_selectable_items_from_metadata(
        meta, season=season, episode=episode
    )
    rendered_ctx = (context_text or "").strip() or render_selected_context_text(
        meta, items, season=season, episode=episode
    )

    record_obj = {
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "title": str(meta.get("title") or meta.get("english_title") or "").strip(),
        "media_type": str(meta.get("media_type") or meta.get("resolved_media_type") or "unknown"),
        "season": season,
        "episode": episode,
        "source": str(meta.get("source") or "user_confirmed"),
        "metadata": meta,
        "selected_items": items,
        "context_text": rendered_ctx,
        "approved": True,
    }

    norm_target = _norm_path(target_path)
    if os.path.isdir(target_path):
        store["folders"][norm_target] = record_obj
    else:
        store["files"][norm_target] = record_obj
        if save_for_folder:
            parent_dir = os.path.dirname(os.path.abspath(target_path))
            folder_record = dict(record_obj)
            # Folder-level binding keeps series+season, not a single episode number
            folder_record["episode"] = None
            store["folders"][_norm_path(parent_dir)] = folder_record

    if record_obj["title"]:
        skey = _norm_series_key(record_obj["title"], season=season)
        store["series"][skey] = record_obj

    save_selection_store(store, root)
    return record_obj


def resolve_selection_for_path(
    target_path: str,
    root: Path | str | None = None,
) -> dict[str, Any] | None:
    """Look up a previously confirmed selection for an exact file or its parent folder."""
    if not target_path or not str(target_path).strip():
        return None
    store = load_selection_store(root)
    norm_target = _norm_path(target_path)

    # 1. Exact file match
    if norm_target in store.get("files", {}):
        hit = dict(store["files"][norm_target])
        hit["_matched_scope"] = "file"
        return hit

    # 2. Exact directory match (if target itself is a directory)
    if norm_target in store.get("folders", {}):
        hit = dict(store["folders"][norm_target])
        hit["_matched_scope"] = "folder"
        return hit

    # 3. Parent directory match (so confirming once for a series folder covers all episodes!)
    try:
        parent = _norm_path(os.path.dirname(os.path.abspath(target_path)))
        if parent in store.get("folders", {}):
            hit = dict(store["folders"][parent])
            hit["_matched_scope"] = "folder"
            return hit
    except Exception:
        pass

    return None


def assess_path_confidence(
    target_path: str,
    *,
    root: Path | str | None = None,
    override_file: str | None = None,
) -> dict[str, Any]:
    """Decide whether NEXUS is confident enough to translate or must pause & ask the user.

    Returns:
        {
            "needs_confirmation": bool,
            "reason": str,
            "saved_selection": dict | None,
            "parsed": dict,
            "default_save_for_folder": bool,
        }
    """
    saved = resolve_selection_for_path(target_path, root=root)
    parent_dir = os.path.dirname(os.path.abspath(target_path)) if target_path else ""
    default_folder_save = bool(parent_dir) and (not is_generic_folder(parent_dir))

    if saved and saved.get("approved") and saved.get("title"):
        return {
            "needs_confirmation": False,
            "reason": f"Kayıtlı kullanıcı seçimi bulundu ({saved.get('_matched_scope', 'saved')}): {saved['title']}",
            "saved_selection": saved,
            "parsed": {},
            "default_save_for_folder": default_folder_save,
        }

    # Check legacy one-shot override file if provided
    if override_file and os.path.exists(override_file):
        try:
            ov = json.loads(Path(override_file).read_text(encoding="utf-8"))
            if isinstance(ov, dict) and ov.get("approved") and ov.get("use_override"):
                ov_src = str(ov.get("source_path") or "").strip()
                if not ov_src or _norm_path(ov_src) == _norm_path(target_path):
                    return {
                        "needs_confirmation": False,
                        "reason": "Onaylı bağlam override aktif",
                        "saved_selection": ov,
                        "parsed": {},
                        "default_save_for_folder": default_folder_save,
                    }
        except Exception:
            pass

    parsed: dict[str, Any] = {}
    stem = Path(target_path).stem if target_path else ""
    title_candidate = ""
    ep_title_hint = ""
    try:
        from media_id.torrent_parser import parse_media_query as _pmq
        _pq = _pmq(target_path)
        parsed = {
            "season": _pq.season,
            "episode": _pq.episode,
            "year": _pq.year,
            "media_type": _pq.media_type_hint or "unknown",
            "title": _pq.clean_title or "",
            "episode_title_hint": _pq.episode_title or "",
            "confidence": float(_pq.confidence),
            "has_series_name": bool(_pq.has_series_name),
        }
        title_candidate = str(_pq.clean_title or "").strip()
        ep_title_hint = str(_pq.episode_title or "").strip()
    except Exception:
        try:
            from media_id.episode import parse_episode_info, detect_media_type, _clean_title
            parsed = dict(parse_episode_info(target_path) or {})
            parsed["media_type"] = detect_media_type(target_path)
            title_candidate = str(_clean_title(stem) or "").strip()
        except Exception:
            parsed = {}
            title_candidate = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", stem)
            title_candidate = re.sub(r"(?i)\bS\d{1,2}E\d{1,4}\b.*", "", title_candidate).strip(" -_.")

    # Extract possible episode number & subtitle from "E21 - Beyond Time" if still empty
    m_ep = re.match(
        r"^(?:s(?P<sn>\d{1,2})\s*[-_. ]*)?(?:e|ep|episode|bolum|bölüm)\s*(?P<ep>\d{1,4})(?:\s*[-_. :]+\s*(?P<title>.+))?$",
        stem.strip(),
        re.IGNORECASE,
    )
    if m_ep:
        if not parsed.get("season") and m_ep.group("sn"):
            parsed["season"] = int(m_ep.group("sn"))
        if not parsed.get("episode") and m_ep.group("ep"):
            parsed["episode"] = int(m_ep.group("ep"))
        if not ep_title_hint:
            ep_title_hint = (m_ep.group("title") or "").strip()
    parsed["episode_title_hint"] = ep_title_hint
    parsed["title"] = title_candidate

    # Case 0: torrent_parser explicitly flagged no series name (e.g. [X264].ass, track3_eng.ass, 69.ger.ass)
    if parsed.get("has_series_name") is False:
        return {
            "needs_confirmation": True,
            "reason": (
                "Dosya adında seri adı tespit edilemedi (teknik/yalnızca bölüm adı). "
                "Yanlış seri tahminini önlemek için çeviri duraklatıldı."
            ),
            "saved_selection": None,
            "parsed": parsed,
            "default_save_for_folder": default_folder_save,
        }

    # Case 1: Filename is episode-only (e.g. "E21 - Beyond Time.mkv") and parent folder is generic (e.g. Downloads)
    if _EPISODE_ONLY_STEM_RE.match(stem.strip()) and (
        not title_candidate
        or title_candidate.lower() == ep_title_hint.lower()
        or is_generic_folder(parent_dir)
    ):
        return {
            "needs_confirmation": True,
            "reason": (
                "Dosya adında seri adı tespit edilemedi (yalnızca bölüm kodu/başlığı var). "
                "Yanlış seri tahminini önlemek için çeviri duraklatıldı."
            ),
            "saved_selection": None,
            "parsed": parsed,
            "default_save_for_folder": default_folder_save,
        }

    # Case 2: No usable title parsed at all or too short
    if len(re.sub(r"[^a-zA-Z0-9\u3040-\u30ff\u4e00-\u9fff]", "", title_candidate)) < 3:
        return {
            "needs_confirmation": True,
            "reason": "Dosya adından güvenilir bir seri/film başlığı çıkarılamadı.",
            "saved_selection": None,
            "parsed": parsed,
            "default_save_for_folder": default_folder_save,
        }

    # Case 3: Folder is generic and parsed title is empty/suspiciously numeric
    if title_candidate.isdigit():
        return {
            "needs_confirmation": True,
            "reason": "Başlık yalnızca sayısal değer içeriyor; doğrulama gerekli.",
            "saved_selection": None,
            "parsed": parsed,
            "default_save_for_folder": default_folder_save,
        }

    return {
        "needs_confirmation": False,
        "reason": f"Seri başlığı tespit edildi: {title_candidate}",
        "saved_selection": None,
        "parsed": parsed,
        "default_save_for_folder": default_folder_save,
    }


def _try_ai_or_alias_normalize(
    target_or_query: str,
    *,
    timeout: float = 6.0,
) -> dict[str, Any] | None:
    """Best-effort alias + optional AI Bilirkişi normalization (never treated as identity).

    Returns the validated 7-key proposal dict when available, or None on any failure.
    """
    if not target_or_query or not str(target_or_query).strip():
        return None
    try:
        from media_id.torrent_parser import parse_media_query as _pmq
        from media_id.ai_normalizer import normalize_media_query as _nmq, should_normalize as _sn
        pq = _pmq(target_or_query)
        # 1. Try zero-cost local alias table first
        res_alias = _nmq(pq, enabled=True, use_aliases=True, force_ai=False)
        if res_alias.status == "alias" and res_alias.proposal:
            return dict(res_alias.proposal)
        # 2. Only invoke AI if deterministic parser needs help (low conf / acronym / CJK)
        has_cjk = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", pq.clean_title or ""))
        if not (_sn(pq) or has_cjk):
            return None
        # Load local translator_config.json (never logs keys)
        cfg_path = user_root() / "translator_config.json"
        if not cfg_path.is_file():
            return None
        saved_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        if not isinstance(saved_cfg, dict):
            return None
        # Respect user's active provider/model without ever inventing paid routes
        ag_url = str(saved_cfg.get("antigravity_base_url") or saved_cfg.get("antigravity_url") or "").strip()
        ag_key = str(saved_cfg.get("antigravity_api_key") or "").strip()
        ag_model = str(saved_cfg.get("antigravity_model") or saved_cfg.get("active_model_id") or "").strip()
        if not ag_url or not ag_model:
            return None
        prefs = {
            "ai_provider": "antigravity",
            "ai_model": ag_model if ag_model.startswith("AG:") else f"AG:{ag_model}",
            "ai_fallback": True,
        }
        config = {
            "antigravity_url": ag_url,
            "antigravity_api_key": ag_key,
            "max_tokens": 300,
        }
        res_ai = _nmq(
            pq,
            enabled=True,
            prefs=prefs,
            config=config,
            provider="antigravity",
            timeout=timeout,
            use_aliases=True,
            force_ai=has_cjk,
        )
        if res_ai.status == "proposal" and res_ai.proposal:
            return dict(res_ai.proposal)
    except Exception:
        return None
    return None


def search_media_candidates_unified(
    query: str = "",
    *,
    media_type: str = "unknown",
    season: int | None = None,
    episode: int | None = None,
    episode_title: str = "",
    limit: int = 8,
    timeout: float = 8.0,
) -> list[dict[str, Any]]:
    """Query all available catalogs in parallel and return ranked, deduplicated candidates.

    Automatically includes Arena AI #1's ``media_id.extended_sources`` when installed,
    plus built-in Jikan/MAL, AniList, Kitsu, TVMaze, TMDB, and OfflineDB.
    """
    candidates: list[dict[str, Any]] = []
    q = " ".join(str(query or "").split()).strip()
    ep_t = " ".join(str(episode_title or "").split()).strip()

    # 0. Optional AI Bilirkişi / local alias normalization for acronyms & CJK titles
    # (proposal is ONLY used to expand catalog search queries — never trusted as identity!)
    if q:
        _norm_prop = _try_ai_or_alias_normalize(q, timeout=min(6.0, float(timeout or 6.0)))
        if _norm_prop and _norm_prop.get("title"):
            _prop_title = " ".join(str(_norm_prop["title"]).split()).strip()
            if _prop_title and _prop_title.casefold() != q.casefold():
                q = _prop_title
            if not season and _norm_prop.get("season"):
                season = int(_norm_prop["season"])
            if media_type == "unknown" and _norm_prop.get("media_type") in ("anime", "series", "movie"):
                media_type = str(_norm_prop["media_type"])

    # 1. Optional Arena AI #1 extended_sources (Wikipedia, Wikidata, Bangumi, Shikimori, reverse ep lookup)
    try:
        from media_id.extended_sources import search_media_candidates as _ext_search
        ext_hits = _ext_search(
            q,
            media_type=media_type,
            season=season,
            episode=episode,
            episode_title=ep_t,
            limit=limit,
            timeout=timeout,
        )
        for c in ext_hits or []:
            if hasattr(c, "__dict__"):
                candidates.append(dict(c.__dict__))
            elif isinstance(c, dict):
                candidates.append(dict(c))
    except Exception:
        pass

    # 2. Built-in media_id APIs in parallel
    if q:
        try:
            from media_id.apis import (
                _query_jikan, _query_anilist, _query_anilist_season,
                _query_kitsu, _query_tvmaze, _query_tmdb,
            )
            from media_id.constants import _get_tmdb_key
            tmdb_key = _get_tmdb_key()

            tasks = []
            if media_type in ("anime", "unknown"):
                tasks.append(("Jikan/MAL", lambda: _query_jikan(q)))
                if season and int(season) >= 2:
                    tasks.append((f"AniList/S{season}", lambda: _query_anilist_season(q, int(season))))
                else:
                    tasks.append(("AniList", lambda: _query_anilist(q, None)))
                tasks.append(("Kitsu", lambda: _query_kitsu(q)))
            if media_type in ("series", "movie", "unknown"):
                tasks.append(("TVMaze", lambda: _query_tvmaze(q)))
                if tmdb_key:
                    _tm_kind = "movie" if media_type == "movie" else ("tv" if media_type == "series" else "auto")
                    tasks.append(("TMDB", lambda: _query_tmdb(q, tmdb_key, None, _tm_kind)))

            with ThreadPoolExecutor(max_workers=min(5, max(1, len(tasks)))) as pool:
                futs = {pool.submit(fn): src_name for src_name, fn in tasks}
                for fut in as_completed(futs, timeout=timeout + 2.0):
                    src_name = futs[fut]
                    try:
                        res = fut.result()
                        if isinstance(res, dict) and res.get("title"):
                            item = dict(res)
                            item.setdefault("source", src_name)
                            item.setdefault("confidence", 0.78)
                            item.setdefault("media_type", media_type if media_type != "unknown" else item.get("media_type", "unknown"))
                            candidates.append(item)
                    except Exception:
                        pass
        except Exception:
            pass

    # Deduplicate by normalized title + year, keeping richer entry & boosting confidence on multi-source match
    merged: dict[str, dict[str, Any]] = {}
    for cand in candidates:
        title = str(cand.get("title") or "").strip()
        if not title:
            continue
        key = re.sub(r"[^a-z0-9]+", "", title.lower()) + "_" + str(cand.get("year") or "")
        if key not in merged:
            merged[key] = dict(cand)
            merged[key]["_sources"] = [str(cand.get("source") or "unknown")]
        else:
            existing = merged[key]
            src = str(cand.get("source") or "unknown")
            if src not in existing["_sources"]:
                existing["_sources"].append(src)
                existing["confidence"] = min(0.99, float(existing.get("confidence") or 0.75) + 0.08)
            # Fill missing fields from secondary source
            for field in ("synopsis", "genres", "characters", "native_title", "poster_url", "episode_count"):
                if not existing.get(field) and cand.get(field):
                    existing[field] = cand[field]

    ranked = sorted(
        merged.values(),
        key=lambda x: (float(x.get("confidence") or 0.0), len(x.get("characters") or []), len(str(x.get("synopsis") or ""))),
        reverse=True,
    )
    return ranked[:limit]
