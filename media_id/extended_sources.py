"""
media_id/extended_sources.py
===========================================================================
Extended, multi-source media candidate search + reverse episode lookup.

NEXUS Panel detects which anime / series / movie / donghua / K-drama a
subtitle or video file actually belongs to *before* translation begins.

This module is intentionally ISOLATED from the production pipeline
(`media_id/fetcher.py`, `Sadece Çeviri/*`, `manual_translator.py`). It only
depends on the Python standard library plus `requests`, and never mutates or
imports those production files. A parallel UI team can import it directly as
``media_id.extended_sources``.

Sources integrated (key-free ones are enabled by default; keyed ones are
opt-in through ``enabled_sources``):
  * Wikipedia REST / MediaWiki API (EN + TR + JA) -- summaries, infobox /
    category based media-type detection, and "List of ... episodes" tables.
  * Wikidata SPARQL-style Entity API -- IMDb / MAL / AniList / TMDB ids,
    official titles (EN/JA/TR), season-episode relations, type verification.
  * Bangumi (api.bgm.tv) -- Japanese anime + Chinese donghua + OVA/film.
  * Shikimori (shikimori.one/api) -- anime relations, alt names, ratings.
  * TVMaze -- western series + episode-title reverse lookup.
  * Jikan (MAL) / AniList -- anime search + episode-list reverse lookup.
  * OMDb / Trakt -- optional extra verification layers when an API key is set.

Hard reliability rules enforced everywhere:
  * Every network call runs behind a strict timeout.
  * 403 / 429 / timeouts / broken JSON are swallowed silently and the next
    source is tried -- no API call is ever allowed to block translation.
  * Sources run in parallel; results are normalised, de-duplicated (merging
    the same series reported by several sources *boosts* confidence) and
    sorted by confidence.
  * PyInstaller frozen Windows ``.exe`` compatibility: no writes to a
    read-only bundle; any optional cache lives under ``nexus_paths.user_root()``
    and every write is guarded so it can never raise.
===========================================================================
"""
from __future__ import annotations

import os
import re
import sys
import json
import time
import difflib
import threading
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional

import requests

__all__ = [
    "MediaCandidate",
    "search_media_candidates",
    "find_series_by_episode_title",
    "evaluate_identification_confidence",
    "parse_media_filename",
    "identify_media_from_filename",
    "DEFAULT_ENABLED_SOURCES",
]


# ──────────────────────────────────────────────────────────────────────────
# Data model
# ──────────────────────────────────────────────────────────────────────────

_ALLOWED_TYPES = ("anime", "series", "movie", "donghua", "kdrama", "unknown")


@dataclass
class MediaCandidate:
    """A normalised, de-duplicated candidate media identity.

    Confidence is a float in 0.0..1.0. ``matched_episode`` is populated only
    by reverse (episode-title) lookups, e.g.
    ``{"number": 21, "title": "Beyond Time", "synopsis": "..."}``.
    """

    title: str = ""
    native_title: str = ""
    english_title: str = ""
    synonyms: list = field(default_factory=list)
    media_type: str = "unknown"  # anime|series|movie|donghua|kdrama|unknown
    year: Optional[int] = None
    season: Optional[int] = None
    episode_count: Optional[int] = None
    synopsis: str = ""
    genres: list = field(default_factory=list)
    source: str = ""
    source_id: str = ""
    external_ids: dict = field(default_factory=dict)
    confidence: float = 0.0
    match_reasons: list = field(default_factory=list)
    matched_episode: Optional[dict] = None
    poster_url: str = ""


# ──────────────────────────────────────────────────────────────────────────
# Configuration
# ──────────────────────────────────────────────────────────────────────────

DEFAULT_ENABLED_SOURCES = {
    "wikipedia": True,
    "wikidata": True,
    "bangumi": True,
    "shikimori": True,
    "tvmaze": True,
    "jikan": True,
    "anilist": True,
    "omdb": False,   # requires omdb_key
    "trakt": False,  # requires trakt_key
}

# Generous but strict-per-call timeout (seconds) used when a caller does not
# pass one. The pipeline never waits on any single source for long.
_DEFAULT_TIMEOUT = 8.0

# Rate-limit protection between successive calls. Kept at 0 by default so
# offline tests are not slowed; production may raise it via the env var.
_RATE_LIMIT_DELAY = float(os.environ.get("NEXUS_EXT_RATE_LIMIT", "0") or 0)
_rate_lock = threading.Lock()
_rate_last = 0.0

# User-Agent shared by every request so key-free APIs (Bangumi, Shikimori,
# Wikipedia) do not 403 us.
_DEFAULT_HEADERS = {
    "User-Agent": "nexus-panel/1.0 (subtitle media identification; +https://github.com/BlackDamage-Plugin/nexus-panel)",
    "Accept": "application/json",
}

# Wikidata property id -> external id key used in ``external_ids``.
_WIKIDATA_EXT_ID_PROPS = {
    "P345": "imdb",
    "P4083": "mal",
    "P8723": "anilist",
    "P4947": "tmdb_movie",
    "P4983": "tmdb_series",
    "P4772": "bgm",
}

# Wikidata "instance of" (P31) entity id -> our media_type.
_WIKIDATA_TYPE_MAP = {
    "Q1107": "anime",        # anime
    "Q24862": "anime",       # anime television series
    "Q5398426": "series",    # television series
    "Q506240": "kdrama",     # television drama
    "Q15602145": "kdrama",   # South Korean drama
    "Q11424": "movie",       # film
    "Q24869": "movie",       # animated film
    "Q7725317": "donghua",   # Chinese animation
    "Q45231": "donghua",     # animation (China) -- best effort
}


# ──────────────────────────────────────────────────────────────────────────
# Small helpers
# ──────────────────────────────────────────────────────────────────────────

_WORD_RE = re.compile(r"[^\w]+", re.UNICODE)


def _identity_key(value: str) -> str:
    """Lower-cased, punctuation-stripped key for fuzzy series identity."""
    if not value:
        return ""
    return _WORD_RE.sub(" ", str(value).casefold()).strip()


def _norm_media_type(media_type: str) -> str:
    mt = (media_type or "unknown").lower().strip()
    return mt if mt in _ALLOWED_TYPES else "unknown"


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = low
    return max(low, min(high, v))


def _safe_int(value) -> Optional[int]:
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def _looks_chinese(value: str) -> bool:
    if not value:
        return False
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(value))


def _make_candidate(
    *,
    title="",
    native_title="",
    english_title="",
    synonyms=None,
    media_type="unknown",
    year=None,
    season=None,
    episode_count=None,
    synopsis="",
    genres=None,
    source="",
    source_id="",
    external_ids=None,
    confidence=0.5,
    match_reasons=None,
    matched_episode=None,
    poster_url="",
):
    return MediaCandidate(
        title=title or "",
        native_title=native_title or "",
        english_title=english_title or "",
        synonyms=list(synonyms or []),
        media_type=_norm_media_type(media_type),
        year=year,
        season=season,
        episode_count=episode_count,
        synopsis=synopsis or "",
        genres=list(genres or []),
        source=source or "",
        source_id=str(source_id or ""),
        external_ids=dict(external_ids or {}),
        confidence=float(_clamp(confidence)),
        match_reasons=list(match_reasons or []),
        matched_episode=matched_episode,
        poster_url=poster_url or "",
    )


# ──────────────────────────────────────────────────────────────────────────
# HTTP layer (single choke point -> easy to mock, easy to guard)
# ──────────────────────────────────────────────────────────────────────────

def _acquire_rate_limit():
    global _rate_last
    deadline = getattr(_request_context, "deadline", None)
    if _RATE_LIMIT_DELAY <= 0:
        return deadline is None or _monotonic() < deadline
    remaining = deadline - _monotonic() if deadline is not None else None
    if remaining is not None and remaining <= 0:
        return False
    if remaining is None:
        acquired = _rate_lock.acquire()
    else:
        acquired = _rate_lock.acquire(timeout=remaining)
    if not acquired:
        return False
    try:
        now = _monotonic()
        wait = max(0.0, _RATE_LIMIT_DELAY - (now - _rate_last))
        if wait > 0:
            if deadline is not None:
                remaining = deadline - now
                if remaining <= 0 or wait >= remaining:
                    return False
            time.sleep(wait)
        if deadline is not None and _monotonic() >= deadline:
            return False
        _rate_last = _monotonic()
        return True
    finally:
        _rate_lock.release()


def _monotonic():
    import time
    return time.monotonic()


_request_context = threading.local()


def _effective_timeout(timeout):
    """Clamp each HTTP timeout to the calling search's remaining time budget."""
    try:
        value = max(0.001, float(timeout))
    except (TypeError, ValueError):
        value = _DEFAULT_TIMEOUT
    deadline = getattr(_request_context, "deadline", None)
    if deadline is not None:
        remaining = deadline - _monotonic()
        if remaining <= 0:
            return None
        value = min(value, remaining)
    return value


def _request_json(
    url,
    *,
    params=None,
    headers=None,
    timeout=_DEFAULT_TIMEOUT,
    method="get",
    json_body=None,
):
    """Return parsed JSON, or ``None`` on *any* failure.

    A 403 / 429 / timeout / connection error / broken body all collapse to
    ``None`` so the caller silently moves on to the next source. This is the
    core "no API call may block translation" guarantee.
    """
    try:
        hdrs = dict(_DEFAULT_HEADERS)
        if headers:
            hdrs.update(headers)
        effective_timeout = _effective_timeout(timeout)
        if effective_timeout is None:
            return None
        if not _acquire_rate_limit():
            return None
        # Rate-limit waiting consumes the same overall budget.
        effective_timeout = _effective_timeout(effective_timeout)
        if effective_timeout is None:
            return None
        if method == "post":
            r = requests.post(
                url, params=params, json=json_body, headers=hdrs, timeout=effective_timeout
            )
        else:
            r = requests.get(url, params=params, headers=hdrs, timeout=effective_timeout)
        if r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            # Body present but not JSON -> treat as unusable, not fatal.
            return None
    except Exception:
        return None


def _request_text(url, *, params=None, headers=None, timeout=_DEFAULT_TIMEOUT):
    try:
        hdrs = dict(_DEFAULT_HEADERS)
        if headers:
            hdrs.update(headers)
        effective_timeout = _effective_timeout(timeout)
        if effective_timeout is None:
            return None
        if not _acquire_rate_limit():
            return None
        effective_timeout = _effective_timeout(effective_timeout)
        if effective_timeout is None:
            return None
        r = requests.get(url, params=params, headers=hdrs, timeout=effective_timeout)
        if r.status_code == 200:
            return r.text
    except Exception:
        pass
    return None


# ──────────────────────────────────────────────────────────────────────────
# Frozen / read-only safety: optional cache lives under nexus_paths.user_root()
# ──────────────────────────────────────────────────────────────────────────

_DISK_CACHE_ENABLED = (
    os.environ.get("NEXUS_EXT_MEDIA_CACHE") == "1"
    or getattr(sys, "frozen", False)
)


def _ensure_cache_dir():
    """Return a writable cache dir under ``nexus_paths.user_root()`` or None.

    Never writes to the frozen bundle / read-only location. Any failure
    returns ``None`` (callers simply skip persistence).
    """
    if not _DISK_CACHE_ENABLED:
        return None
    try:
        from nexus_paths import user_root

        d = user_root() / ".nexus_ext_media_cache"
        try:
            d.mkdir(parents=True, exist_ok=True)
        except OSError:
            return None
        return d
    except Exception:
        return None


def _cache_get(key: str):
    d = _ensure_cache_dir()
    if not d:
        return None
    try:
        p = d / (re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".json")
        if p.is_file():
            with p.open("r", encoding="utf-8") as fh:
                return json.load(fh)
    except Exception:
        return None
    return None


def _cache_set(key: str, value) -> None:
    d = _ensure_cache_dir()
    if not d:
        return
    try:
        p = d / (re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".json")
        with p.open("w", encoding="utf-8") as fh:
            json.dump(value, fh, ensure_ascii=False)
    except Exception:
        # Writes are strictly best-effort; never raise into the pipeline.
        pass


# ──────────────────────────────────────────────────────────────────────────
# Wikipedia (EN / TR / JA)
# ──────────────────────────────────────────────────────────────────────────

_WIKI_LANGS = [
    ("en", "https://en.wikipedia.org/w/api.php"),
    ("tr", "https://tr.wikipedia.org/w/api.php"),
    ("ja", "https://ja.wikipedia.org/w/api.php"),
]


def _wiki_type_from_categories(categories) -> str:
    text = " ".join(categories).lower()
    if "korean drama" in text or "south korean television" in text:
        return "kdrama"
    if "donghua" in text or "chinese animation" in text:
        return "donghua"
    if "anime" in text:
        return "anime"
    if "television series" in text or "tv series" in text:
        return "series"
    if "film" in text or "movie" in text:
        return "movie"
    return "unknown"


def _wiki_guess_type_from_title(title: str) -> str:
    low = (title or "").lower()
    if "anime" in low:
        return "anime"
    if "korean" in low or "kdrama" in low:
        return "kdrama"
    if "chinese" in low or "donghua" in low:
        return "donghua"
    return "series"


def _wiki_fetch_page(api: str, title: str, timeout: float):
    data = _request_json(
        api,
        params={
            "action": "query",
            "prop": "extracts|categories|pageprops",
            "exintro": 1,
            "explaintext": 1,
            "exlimit": 1,
            "titles": title,
            "format": "json",
            "cllimit": 20,
            "redirects": 1,
        },
        timeout=timeout,
    )
    pages = (data or {}).get("query", {}).get("pages") or {}
    for pid, page in pages.items():
        if str(pid) == "-1":
            continue
        cats = [c.get("title", "") for c in (page.get("categories") or [])]
        wbid = (page.get("pageprops") or {}).get("wikibase_item")
        return _make_candidate(
            title=page.get("title", title),
            synopsis=(page.get("extract") or "")[:600],
            media_type=_wiki_type_from_categories(cats),
            source="Wikipedia",
            source_id=wbid or title,
            external_ids={"wikidata": wbid} if wbid else {},
            match_reasons=["wikipedia summary"],
            confidence=0.5,
        )
    return None


def _wiki_fetch_wikitext(api: str, title: str, timeout: float):
    data = _request_json(
        api,
        params={
            "action": "query",
            "prop": "revisions",
            "titles": title,
            "rvprop": "content",
            "rvslots": "main",
            "format": "json",
            "redirects": 1,
        },
        timeout=timeout,
    )
    pages = (data or {}).get("query", {}).get("pages") or {}
    for _pid, page in pages.items():
        revs = page.get("revisions") or []
        if revs:
            slot = revs[0].get("slots", {}).get("main", {})
            return slot.get("*", "")
    return None


def _series_from_list_title(title: str) -> str:
    s = re.sub(r"^List of\s+", "", title or "", flags=re.I)
    s = re.sub(r"\s+episodes\s*$", "", s, flags=re.I)
    return s.strip()


def _extract_episode_synopsis(block: str) -> str:
    m = re.search(r"\|\s*(?:Short)?Summary\s*=\s*([^|\n}]+)", block)
    return (m.group(1).strip()[:400] if m else "")


def _parse_wikipedia_episode_list(wikitext, episode_number, episode_title):
    """Find ``episode_number`` / ``episode_title`` inside an episode table.

    Returns ``{"number", "title", "synopsis"}`` or ``None`` when nothing
    matches (so we never fabricate a series from a wrong page).
    """
    if episode_number is None and not episode_title:
        return None
    blocks = re.split(r"\{\{[Ee]pisode list", wikitext or "")
    for block in blocks[1:]:
        num = None
        m = re.search(r"[Ee]pisode[Nn]umber2?\s*=\s*(\d+)", block)
        if m:
            num = int(m.group(1))
        if num is None:
            m = re.search(r"\|\s*Number\s*=\s*(\d+)", block)
            if m:
                num = int(m.group(1))
        title = None
        mt = re.search(r"\|\s*Title\s*=\s*([^|\n}]+)", block)
        if mt:
            title = mt.group(1).strip()
        if num is None:
            continue
        if episode_number is not None and num != episode_number:
            continue
        if episode_title and title:
            if _similarity(title, episode_title) < 0.55:
                continue
        return {
            "number": num,
            "title": title or "",
            "synopsis": _extract_episode_synopsis(block),
        }
    return None


# Categories that mean the page is NOT an episodic series we want (podcast,
# radio, album, song, ...). Used to drop noise like "Radiolab" from reverse
# lookups so we never surface a podcast/album as an anime/drama episode.
_NON_EPISODIC_CAT_HINTS = (
    "podcast", "album", "song", "musical", "radio program", "webcast",
    "extended play", "single",
)


def _wiki_is_non_episodic(categories) -> bool:
    text = " ".join(categories or []).lower()
    return any(hint in text for hint in _NON_EPISODIC_CAT_HINTS)


def _wiki_fetch_wikitext_and_categories(api: str, title: str, timeout: float):
    """Return (wikitext, categories) for a Wikipedia page in one request."""
    data = _request_json(
        api,
        params={
            "action": "query",
            "prop": "revisions|categories",
            "titles": title,
            "rvprop": "content",
            "rvslots": "main",
            "cllimit": 20,
            "format": "json",
            "redirects": 1,
        },
        timeout=timeout,
    )
    pages = (data or {}).get("query", {}).get("pages") or {}
    for _pid, page in pages.items():
        revs = page.get("revisions") or []
        wikitext = ""
        if revs:
            wikitext = revs[0].get("slots", {}).get("main", {}).get("*", "")
        cats = [c.get("title", "") for c in (page.get("categories") or [])]
        return wikitext, cats
    return "", []


def _wiki_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    out = []
    seen = set()
    # Two complementary queries: a "List of ... episodes" scoped search, plus a
    # direct "title episode N" search that surfaces the right franchise page.
    queries = ['"{}" "List of" episodes'.format(episode_title)]
    if episode is not None:
        try:
            queries.append('"{}" episode {}'.format(episode_title, int(episode)))
        except (TypeError, ValueError):
            pass
    for _lang, api in _WIKI_LANGS:
        for q in queries:
            data = _request_json(
                api,
                params={
                    "action": "query",
                    "list": "search",
                    "srsearch": q,
                    "format": "json",
                    "srlimit": 8,
                },
                timeout=timeout,
            )
            if not data:
                continue
            for hit in (data.get("query", {}).get("search") or []):
                t = hit.get("title", "")
                # Only "List of <Seri> episodes" articles are valid reverse targets.
                if not t or "list of" not in t.lower() or "episode" not in t.lower():
                    continue
                if t in seen:
                    continue
                wikitext, cats = _wiki_fetch_wikitext_and_categories(api, t, timeout)
                # Drop podcast / radio / album / song noise.
                if _wiki_is_non_episodic(cats):
                    seen.add(t)
                    continue
                if not wikitext:
                    continue
                ep = _parse_wikipedia_episode_list(wikitext, episode, episode_title)
                if not ep:
                    continue
                seen.add(t)
                series = _series_from_list_title(t)
                title_match = bool(ep.get("title")) and _similarity(
                    ep["title"], episode_title
                ) >= 0.6
                c = _make_candidate(
                    title=series,
                    media_type=_wiki_guess_type_from_title(t),
                    source="Wikipedia",
                    source_id=t,
                    matched_episode=ep,
                    match_reasons=["wikipedia episode-list reverse match"],
                    confidence=0.45 + (0.25 if title_match else 0.1),
                )
                out.append(c)
    return out


def _src_wikipedia(query, opts):
    if opts.get("reverse"):
        return _wiki_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    out = []
    for _lang, api in _WIKI_LANGS:
        data = _request_json(
            api,
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "format": "json",
                "srlimit": 5,
            },
            timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
        )
        if not data:
            continue
        for hit in (data.get("query", {}).get("search") or [])[:5]:
            det = _wiki_fetch_page(api, hit.get("title", ""), opts.get("timeout", _DEFAULT_TIMEOUT))
            if det:
                out.append(det)
    return out


# ──────────────────────────────────────────────────────────────────────────
# Wikidata
# ──────────────────────────────────────────────────────────────────────────

_WIKIDATA_API = "https://www.wikidata.org/w/api.php"


def _wd_get_entity_raw(qid: str, timeout: float):
    data = _request_json(
        _WIKIDATA_API,
        params={
            "action": "wbgetentities",
            "ids": qid,
            "props": "labels|claims|descriptions",
            "languages": "en|ja|tr",
            "format": "json",
        },
        timeout=timeout,
    )
    return ((data or {}).get("entities") or {}).get(qid)


def _wd_type_from_claims(claims) -> str:
    inst = claims.get("P31") or []
    qids = []
    for cl in inst:
        v = cl.get("mainsnak", {}).get("datavalue", {}).get("value", {})
        if isinstance(v, dict):
            qids.append(v.get("id"))
    for q in qids:
        if q in _WIKIDATA_TYPE_MAP:
            return _WIKIDATA_TYPE_MAP[q]
    return "unknown"


def _wd_fetch_entity(qid: str, timeout: float):
    e = _wd_get_entity_raw(qid, timeout)
    if not e:
        return None
    labels = e.get("labels") or {}
    title = (
        (labels.get("en") or {}).get("value")
        or (labels.get("ja") or {}).get("value")
        or qid
    )
    native = (labels.get("ja") or {}).get("value", "")
    en = (labels.get("en") or {}).get("value", "")
    tr = (labels.get("tr") or {}).get("value", "")
    claims = e.get("claims") or {}
    ext = {}
    for pid, key in _WIKIDATA_EXT_ID_PROPS.items():
        cl = claims.get(pid)
        if cl:
            val = cl[0].get("mainsnak", {}).get("datavalue", {}).get("value")
            if isinstance(val, str) and val:
                ext[key] = val
    c = _make_candidate(
        title=title,
        native_title=native,
        english_title=en,
        media_type=_wd_type_from_claims(claims),
        source="Wikidata",
        source_id=qid,
        external_ids=ext,
        match_reasons=["wikidata entity"],
        confidence=0.5,
    )
    if tr and tr != title:
        c.synonyms.append(tr)
    return c


def _wd_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    data = _request_json(
        _WIKIDATA_API,
        params={
            "action": "wbsearchentities",
            "search": episode_title,
            "language": "en",
            "format": "json",
            "limit": 6,
        },
        timeout=timeout,
    )
    out = []
    if not data:
        return out
    for ent in (data.get("search") or [])[:6]:
        qid = ent.get("id")
        if not qid:
            continue
        e = _wd_get_entity_raw(qid, timeout)
        if not e:
            continue
        claims = e.get("claims") or {}
        series_qid = None
        ep_num = None
        for pid in ("P361", "P179"):  # part of / series
            arr = claims.get(pid)
            if arr:
                v = arr[0].get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if isinstance(v, dict) and v.get("id"):
                    series_qid = v["id"]
                    break
        ordc = claims.get("P1545")  # series ordinal
        if ordc:
            ov = ordc[0].get("mainsnak", {}).get("datavalue", {}).get("value")
            try:
                ep_num = int(ov)
            except (TypeError, ValueError):
                ep_num = None
        if not series_qid:
            continue
        if episode is not None and ep_num is not None and ep_num != episode:
            continue
        sdet = _wd_fetch_entity(series_qid, timeout)
        if not sdet:
            continue
        sdet.matched_episode = {
            "number": ep_num or episode,
            "title": ent.get("label") or (e.get("labels", {}).get("en", {}).get("value", "")),
            "synopsis": "",
        }
        sdet.match_reasons.append("wikidata episode->series reverse")
        sdet.confidence = 0.45 + (0.2 if (episode is not None and ep_num == episode) else 0.1)
        out.append(sdet)
    return out


def _src_wikidata(query, opts):
    if opts.get("reverse"):
        return _wd_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    data = _request_json(
        _WIKIDATA_API,
        params={
            "action": "wbsearchentities",
            "search": query,
            "language": "en",
            "format": "json",
            "limit": 5,
        },
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not data:
        return out
    for ent in (data.get("search") or [])[:5]:
        det = _wd_fetch_entity(ent.get("id"), opts.get("timeout", _DEFAULT_TIMEOUT))
        if det:
            out.append(det)
    return out


# ──────────────────────────────────────────────────────────────────────────
# Bangumi
# ──────────────────────────────────────────────────────────────────────────

_BANGUMI_SEARCH = "https://api.bgm.tv/search/subject/"


def _bgm_to_candidate(s) -> MediaCandidate:
    sid = s.get("id")
    name = s.get("name", "")
    name_cn = s.get("name_cn", "")
    summary = s.get("summary") or ""
    air = (s.get("air_date") or "")[:4]
    imgs = s.get("images") or {}
    poster = imgs.get("large") or imgs.get("common") or ""
    tags = [t.get("name") for t in (s.get("tags") or []) if isinstance(t, dict)]
    eps = s.get("eps")
    c = _make_candidate(
        title=name,
        native_title=name,
        english_title=name_cn,
        synonyms=[v for v in (name_cn,) if v and v != name],
        media_type="donghua" if _looks_chinese(name_cn) else "anime",
        year=_safe_int(air) if air.isdigit() else None,
        episode_count=eps if isinstance(eps, int) else None,
        synopsis=summary[:600],
        genres=tags,
        source="Bangumi",
        source_id=str(sid) if sid else "",
        external_ids={"bgm": str(sid)} if sid else {},
        match_reasons=["bangumi subject"],
        confidence=0.5,
        poster_url=poster,
    )
    return c


def _bgm_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    headers = {"User-Agent": _DEFAULT_HEADERS["User-Agent"], "Accept": "application/json"}
    data = _request_json(
        _BANGUMI_SEARCH + requests.utils.quote(episode_title),
        params={"type": 2, "responseGroup": "large", "max_results": 5},
        headers=headers,
        timeout=timeout,
    )
    out = []
    if not data:
        return out
    items = (
        data.get("list")
        or data.get("result")
        or data.get("subjects")
        or (data if isinstance(data, list) else [])
    )
    for s in items[:5]:
        sid = s.get("id")
        if not sid:
            continue
        eps = _request_json(
            "https://api.bgm.tv/episodes?subject_id={}".format(sid),
            headers=headers,
            timeout=timeout,
        )
        matched = _match_episode_list(
            eps or [], episode, episode_title, numkey="ep", titlekey="name"
        )
        if not matched:
            continue
        c = _bgm_to_candidate(s)
        c.matched_episode = matched
        c.match_reasons.append("bangumi episode reverse")
        c.confidence = 0.45 + (0.25 if matched.get("title") else 0.1)
        out.append(c)
    return out


def _src_bangumi(query, opts):
    if opts.get("reverse"):
        return _bgm_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    headers = {"User-Agent": _DEFAULT_HEADERS["User-Agent"], "Accept": "application/json"}
    data = _request_json(
        _BANGUMI_SEARCH + requests.utils.quote(query),
        params={"type": 2, "responseGroup": "large", "max_results": 5},
        headers=headers,
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not data:
        return out
    items = (
        data.get("list")
        or data.get("result")
        or data.get("subjects")
        or (data if isinstance(data, list) else [])
    )
    for s in items[:5]:
        out.append(_bgm_to_candidate(s))
    return out


# ──────────────────────────────────────────────────────────────────────────
# Shikimori
# ──────────────────────────────────────────────────────────────────────────

_SHIKIMORI_API = "https://shikimori.one/api/animes"


def _shiki_to_candidate(a) -> MediaCandidate:
    aid = a.get("id")
    name = a.get("name") or a.get("russian") or ""
    en = a.get("english") or a.get("name") or ""
    jp = a.get("japanese") or ""
    genres = [g.get("name") for g in (a.get("genres") or []) if isinstance(g, dict)]
    img = a.get("image") or {}
    poster = img.get("original") or img.get("preview") or ""
    aired = (a.get("aired_on") or "")[:4]
    c = _make_candidate(
        title=name,
        native_title=jp,
        english_title=en,
        synonyms=[v for v in (en, jp) if v and v != name],
        media_type="anime",
        year=_safe_int(aired) if aired.isdigit() else None,
        episode_count=a.get("episodes"),
        synopsis=(a.get("description") or "")[:600],
        genres=genres,
        source="Shikimori",
        source_id=str(aid) if aid else "",
        external_ids={"shikimori": str(aid)} if aid else {},
        match_reasons=["shikimori anime"],
        confidence=0.5,
        poster_url=poster,
    )
    return c


def _shiki_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    headers = {"User-Agent": _DEFAULT_HEADERS["User-Agent"], "Accept": "application/json"}
    data = _request_json(
        _SHIKIMORI_API,
        params={"search": episode_title, "limit": 5},
        headers=headers,
        timeout=timeout,
    )
    out = []
    if not isinstance(data, list):
        return out
    for a in data[:5]:
        aid = a.get("id")
        if not aid:
            continue
        eps = _request_json(
            "https://shikimori.one/api/animes/{}/episodes".format(aid),
            headers=headers,
            timeout=timeout,
        )
        matched = _match_episode_list(
            eps or [], episode, episode_title, numkey="episode", titlekey="name"
        )
        if not matched:
            continue
        c = _shiki_to_candidate(a)
        c.matched_episode = matched
        c.match_reasons.append("shikimori episode reverse")
        c.confidence = 0.45 + (0.25 if matched.get("title") else 0.1)
        out.append(c)
    return out


def _src_shikimori(query, opts):
    if opts.get("reverse"):
        return _shiki_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    headers = {"User-Agent": _DEFAULT_HEADERS["User-Agent"], "Accept": "application/json"}
    data = _request_json(
        _SHIKIMORI_API,
        params={"search": query, "limit": 5, "order": "popularity"},
        headers=headers,
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not isinstance(data, list):
        return out
    for a in data[:5]:
        out.append(_shiki_to_candidate(a))
    return out


# ──────────────────────────────────────────────────────────────────────────
# TVMaze
# ──────────────────────────────────────────────────────────────────────────

_TVMAZE_SEARCH = "https://api.tvmaze.com/search/shows"


def _tvmaze_to_candidate(show) -> MediaCandidate:
    sid = show.get("id")
    name = show.get("name", "")
    genres = show.get("genres") or []
    summary = re.sub(r"<[^>]+>", "", show.get("summary") or "")
    year = (show.get("premiered") or "")[:4]
    country = (show.get("network") or {}).get("country", {}).get("code", "")
    media_type = "kdrama" if country == "KR" else "series"
    img = show.get("image") or {}
    poster = img.get("medium") or img.get("original") or ""
    return _make_candidate(
        title=name,
        media_type=media_type,
        year=_safe_int(year) if year.isdigit() else None,
        episode_count=None,
        synopsis=summary[:600],
        genres=genres,
        source="TVMaze",
        source_id=str(sid) if sid else "",
        external_ids={"tvmaze": str(sid)} if sid else {},
        match_reasons=["tvmaze show"],
        confidence=0.5,
        poster_url=poster,
    )


def _tvmaze_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    data = _request_json(
        _TVMAZE_SEARCH, params={"q": episode_title}, timeout=timeout
    )
    out = []
    if not isinstance(data, list):
        return out
    for entry in data[:4]:
        show = entry.get("show") or {}
        sid = show.get("id")
        if not sid:
            continue
        eps = _request_json(
            "https://api.tvmaze.com/shows/{}/episodes".format(sid), timeout=timeout
        )
        matched = _match_episode_list(
            eps or [], episode, episode_title, numkey="number", titlekey="name"
        )
        if not matched:
            continue
        c = _tvmaze_to_candidate(show)
        c.matched_episode = matched
        c.match_reasons.append("tvmaze episode reverse")
        c.confidence = 0.4 + (0.25 if matched.get("title") else 0.1)
        out.append(c)
    return out


def _src_tvmaze(query, opts):
    if opts.get("reverse"):
        return _tvmaze_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    data = _request_json(
        _TVMAZE_SEARCH, params={"q": query}, timeout=opts.get("timeout", _DEFAULT_TIMEOUT)
    )
    out = []
    if not isinstance(data, list):
        return out
    for entry in data[:5]:
        show = entry.get("show") or {}
        out.append(_tvmaze_to_candidate(show))
    return out


# ──────────────────────────────────────────────────────────────────────────
# Jikan (MAL) -- self-contained copy, never imports the production apis.py
# ──────────────────────────────────────────────────────────────────────────

_JIKAN_SEARCH = "https://api.jikan.moe/v4/anime"


def _jikan_to_candidate(a) -> MediaCandidate:
    titles = a.get("titles") or []
    title = a.get("title", "")
    title_en = a.get("title_english") or title
    title_jp = a.get("title_japanese") or ""
    syn = [t.get("title") for t in titles if t.get("title")]
    aired = (a.get("aired") or {}).get("prop", {}).get("from", {}).get("year")
    return _make_candidate(
        title=title_en,
        native_title=title_jp,
        english_title=title_en,
        synonyms=syn,
        media_type="anime",
        year=aired,
        episode_count=a.get("episodes"),
        synopsis=(a.get("synopsis") or "")[:600],
        genres=[g.get("name") for g in (a.get("genres") or []) if isinstance(g, dict)],
        source="Jikan",
        source_id=str(a.get("mal_id") or a.get("id") or ""),
        external_ids={"mal": str(a.get("mal_id"))} if a.get("mal_id") else {},
        match_reasons=["jikan anime"],
        confidence=0.5,
    )


def _jikan_reverse_lookup(episode_title, episode, timeout) -> list:
    if not episode_title:
        return []
    data = _request_json(
        _JIKAN_SEARCH + "?q=" + requests.utils.quote(episode_title) + "&limit=5",
        timeout=timeout,
    )
    out = []
    if not data:
        return out
    for a in (data.get("data") or [])[:5]:
        mid = a.get("mal_id") or a.get("id")
        if not mid:
            continue
        eps = _request_json(
            "https://api.jikan.moe/v4/anime/{}/episodes".format(mid), timeout=timeout
        )
        items = (eps or {}).get("data") or []
        matched = _match_episode_list(
            items, episode, episode_title, numkey="episode", titlekey="title"
        )
        if not matched:
            continue
        c = _jikan_to_candidate(a)
        c.matched_episode = matched
        c.match_reasons.append("jikan episode reverse")
        c.confidence = 0.45 + (0.25 if matched.get("title") else 0.1)
        out.append(c)
    return out


def _src_jikan(query, opts):
    if opts.get("reverse"):
        return _jikan_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    data = _request_json(
        _JIKAN_SEARCH + "?q=" + requests.utils.quote(query) + "&limit=5",
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not data:
        return out
    for a in (data.get("data") or [])[:5]:
        out.append(_jikan_to_candidate(a))
    return out


# ──────────────────────────────────────────────────────────────────────────
# AniList (GraphQL, key-free)
# ──────────────────────────────────────────────────────────────────────────

_ANILIST_URL = "https://graphql.anilist.co"
_ANILIST_QUERY = (
    "query ($s: String) { Media(search: $s, type: ANIME) { "
    "id title { romaji english native } synonyms format episodes "
    "startDate { year } genres description(asHtml: false) averageScore } }"
)


def _anilist_to_candidate(m) -> MediaCandidate:
    t = m.get("title") or {}
    title = t.get("english") or t.get("romaji") or ""
    native = t.get("native") or ""
    return _make_candidate(
        title=title,
        native_title=native,
        english_title=t.get("english") or title,
        synonyms=list(m.get("synonyms") or []),
        media_type="anime",
        year=(m.get("startDate") or {}).get("year"),
        episode_count=m.get("episodes"),
        synopsis=(m.get("description") or "")[:600],
        genres=list(m.get("genres") or []),
        source="AniList",
        source_id=str(m.get("id") or ""),
        external_ids={"anilist": str(m.get("id"))} if m.get("id") else {},
        match_reasons=["anilist anime"],
        confidence=0.5,
    )


def _anilist_reverse_lookup(episode_title, episode, timeout) -> list:
    # AniList's public API does not expose episode titles; it can only
    # corroborate a series/episode number after another source has matched the
    # actual episode title. The reverse-search orchestrator performs that
    # candidate-aware verification below.
    return []


def _anilist_verify_episode_candidate(candidate, opts):
    matched = candidate.matched_episode or {}
    number = _safe_int(matched.get("number"))
    if not candidate.title or number is None:
        return None
    verify_opts = dict(opts)
    verify_opts["reverse"] = False
    for verified in _src_anilist(candidate.title, verify_opts):
        if _similarity(candidate.title, verified.title) < 0.55:
            continue
        if verified.episode_count is None or number > verified.episode_count:
            continue
        verified.matched_episode = dict(matched)
        verified.match_reasons.append("anilist series and episode-number verification")
        verified.confidence = max(verified.confidence, min(0.78, candidate.confidence + 0.05))
        return verified
    return None


def _src_anilist(query, opts):
    if opts.get("reverse"):
        return _anilist_reverse_lookup(
            opts.get("episode_title"), opts.get("episode"), opts.get("timeout", _DEFAULT_TIMEOUT)
        )
    if not query:
        return []
    data = _request_json(
        _ANILIST_URL,
        method="post",
        json_body={"query": _ANILIST_QUERY, "variables": {"s": query}},
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not data:
        return out
    m = (data.get("data") or {}).get("Media")
    if m:
        out.append(_anilist_to_candidate(m))
    return out


# ──────────────────────────────────────────────────────────────────────────
# OMDb / Trakt (optional, key-gated)
# ──────────────────────────────────────────────────────────────────────────

def _src_omdb(query, opts):
    key = (opts.get("keys") or {}).get("omdb_key")
    if not key or not query:
        return []
    data = _request_json(
        "https://www.omdbapi.com/",
        params={"apikey": key, "t": query, "plot": "short"},
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if data and data.get("Response") == "True":
        ttype = data.get("Type")
        mt = (
            "movie"
            if ttype == "movie"
            else "series"
            if ttype in ("series", "tv")
            else "unknown"
        )
        c = _make_candidate(
            title=data.get("Title", ""),
            year=_safe_int(data.get("Year")),
            media_type=mt,
            synopsis=(data.get("Plot") or "")[:600],
            genres=[g.strip() for g in (data.get("Genre") or "").split(",") if g.strip()],
            source="OMDb",
            source_id=data.get("imdbID", ""),
            external_ids={"imdb": data.get("imdbID")} if data.get("imdbID") else {},
            match_reasons=["omdb verification"],
            confidence=0.5,
        )
        out.append(c)
    return out


def _src_trakt(query, opts):
    key = (opts.get("keys") or {}).get("trakt_key")
    if not key or not query:
        return []
    headers = {
        "Content-Type": "application/json",
        "trakt-api-version": "2",
        "Authorization": "Bearer {}".format(key),
    }
    data = _request_json(
        "https://api.trakt.tv/search?query="
        + requests.utils.quote(query)
        + "&type=show,movie&limit=5",
        headers=headers,
        timeout=opts.get("timeout", _DEFAULT_TIMEOUT),
    )
    out = []
    if not isinstance(data, list):
        return out
    for item in data[:5]:
        kind = item.get("type")
        obj = item.get(kind) or {}
        mt = "movie" if kind == "movie" else "series" if kind == "show" else "unknown"
        c = _make_candidate(
            title=obj.get("title", ""),
            year=_safe_int(obj.get("year")),
            media_type=mt,
            source="Trakt",
            source_id=str((obj.get("ids") or {}).get("trakt") or ""),
            external_ids={k: v for k, v in (obj.get("ids") or {}).items() if v},
            match_reasons=["trakt verification"],
            confidence=0.5,
        )
        out.append(c)
    return out


# ──────────────────────────────────────────────────────────────────────────
# Shared episode-list matcher (Bangumi / Shikimori / TVMaze / Jikan)
# ──────────────────────────────────────────────────────────────────────────

def _match_episode_list(items, episode, episode_title, numkey="ep", titlekey="name"):
    best = None
    for it in items or []:
        if not isinstance(it, dict):
            continue
        num = it.get(numkey)
        try:
            num = int(num)
        except (TypeError, ValueError):
            num = None
        title = it.get(titlekey, "") or ""
        if episode is not None and num == episode:
            if not episode_title or _similarity(title, episode_title) >= 0.5:
                return {
                    "number": episode,
                    "title": title,
                    "synopsis": it.get("description") or it.get("summary") or "",
                }
        if episode_title and title and _similarity(title, episode_title) >= 0.7:
            best = {
                "number": num,
                "title": title,
                "synopsis": it.get("description") or it.get("summary") or "",
            }
    return best


# ──────────────────────────────────────────────────────────────────────────
# Source registry
# ──────────────────────────────────────────────────────────────────────────

_SOURCE_REGISTRY = [
    ("wikipedia", _src_wikipedia),
    ("wikidata", _src_wikidata),
    ("bangumi", _src_bangumi),
    ("shikimori", _src_shikimori),
    ("tvmaze", _src_tvmaze),
    ("jikan", _src_jikan),
    ("anilist", _src_anilist),
    ("omdb", _src_omdb),
    ("trakt", _src_trakt),
]


def _active_sources(enabled_sources):
    # None means use defaults. An explicitly supplied mapping is an allowlist:
    # omitted keys and false/non-boolean values are disabled.
    if enabled_sources is None:
        return [
            (name, fn) for name, fn in _SOURCE_REGISTRY
            if DEFAULT_ENABLED_SOURCES.get(name, False)
        ]
    return [
        (name, fn) for name, fn in _SOURCE_REGISTRY
        if enabled_sources.get(name) is True
    ]


def _safe_run(fn, query, opts, deadline=None):
    previous_deadline = getattr(_request_context, "deadline", None)
    _request_context.deadline = deadline
    try:
        if deadline is not None and _monotonic() >= deadline:
            return []
        result = fn(query, opts)
        return list(result) if result else []
    except Exception:
        return []
    finally:
        if previous_deadline is None:
            try:
                del _request_context.deadline
            except AttributeError:
                pass
        else:
            _request_context.deadline = previous_deadline


# ──────────────────────────────────────────────────────────────────────────
# Confidence scoring (applied uniformly after every source)
# ──────────────────────────────────────────────────────────────────────────

def _apply_scoring(cand: MediaCandidate, query: str, opts: dict) -> MediaCandidate:
    base = cand.confidence if 0.0 < cand.confidence <= 1.0 else 0.5
    reasons = list(cand.match_reasons)
    q = (query or "").strip()
    if q:
        qk = _identity_key(q)
        hay = " ".join(
            [cand.title, cand.english_title, cand.native_title] + list(cand.synonyms)
        ).casefold()
        if qk and qk in _identity_key(hay):
            base += 0.12
            if "title match" not in reasons:
                reasons.append("title match")
        elif any(_identity_key(s) == qk for s in cand.synonyms):
            base += 0.10
            if "synonym match" not in reasons:
                reasons.append("synonym match")
    yh = opts.get("year_hint")
    if yh and cand.year and abs(int(cand.year) - int(yh)) <= 1:
        base += 0.05
        if "year match" not in reasons:
            reasons.append("year match")
    mt = (opts.get("media_type") or "unknown").lower()
    if mt != "unknown" and cand.media_type == mt:
        base += 0.05
        if "media type match" not in reasons:
            reasons.append("media type match")
    cand.confidence = _clamp(base, 0.3, 0.92)
    cand.match_reasons = reasons
    return cand


# ──────────────────────────────────────────────────────────────────────────
# De-duplication / merge
# ──────────────────────────────────────────────────────────────────────────

def _candidates_linked(a: MediaCandidate, b: MediaCandidate) -> bool:
    if _identity_key(a.title) and _identity_key(a.title) == _identity_key(b.title):
        return True
    a_syn = {_identity_key(s) for s in a.synonyms}
    b_syn = {_identity_key(s) for s in b.synonyms}
    if a_syn & b_syn:
        return True
    if _identity_key(a.title) in b_syn or _identity_key(b.title) in a_syn:
        return True
    for k in (a.external_ids or {}):
        av = a.external_ids.get(k)
        bv = (b.external_ids or {}).get(k)
        if av and bv and str(av) == str(bv):
            return True
    return False


def _first_non_unknown(group, attr):
    for c in group:
        v = getattr(c, attr, None)
        if v and v != "unknown":
            return v
    return getattr(group[0], attr, None) if group else "unknown"


def _merge_group(group: list) -> MediaCandidate:
    base = max(group, key=lambda c: c.confidence)
    sources = []
    for c in group:
        if c.source and c.source not in sources:
            sources.append(c.source)
    synonyms, genres, reasons, ext = [], [], [], {}
    for c in group:
        for s in c.synonyms:
            if s and s not in synonyms:
                synonyms.append(s)
        for g in c.genres:
            if g and g not in genres:
                genres.append(g)
        for r in c.match_reasons:
            if r and r not in reasons:
                reasons.append(r)
        for k, v in (c.external_ids or {}).items():
            if v not in (None, ""):
                ext.setdefault(k, v)
    n = len(group)
    conf = base.confidence
    if n > 1:
        # Independent corroboration from several sources raises trust.
        conf = min(1.0, conf + 0.05 * (n - 1))
    matched = next((c.matched_episode for c in group if c.matched_episode), None)
    return MediaCandidate(
        title=base.title or _first_non_unknown(group, "title"),
        native_title=_first_non_unknown(group, "native_title"),
        english_title=_first_non_unknown(group, "english_title"),
        synonyms=synonyms,
        media_type=_first_non_unknown(group, "media_type"),
        year=_first_non_unknown(group, "year"),
        season=base.season,
        episode_count=_first_non_unknown(group, "episode_count"),
        synopsis=base.synopsis,
        genres=genres,
        source="+".join(sources),
        source_id=base.source_id,
        external_ids=ext,
        confidence=_clamp(conf),
        match_reasons=reasons,
        matched_episode=matched,
        poster_url=base.poster_url,
    )


def _merge_candidates(cands: list) -> list:
    groups: list = []
    for c in cands:
        placed = False
        for g in groups:
            if _candidates_linked(c, g[0]):
                g.append(c)
                placed = True
                break
        if not placed:
            groups.append([c])
    return [_merge_group(g) for g in groups]


def _run_parallel(sources, query, opts) -> list:
    results = []
    if not sources:
        return results
    try:
        timeout = max(0.001, float(opts.get("timeout", _DEFAULT_TIMEOUT)))
    except (TypeError, ValueError):
        timeout = _DEFAULT_TIMEOUT
    deadline = opts.get("_deadline") or (_monotonic() + timeout)
    wait_timeout = max(0.0, deadline - _monotonic())
    if wait_timeout <= 0:
        return results
    ex = ThreadPoolExecutor(max_workers=min(len(sources), 8))
    futures = {
        ex.submit(_safe_run, fn, query, opts, deadline): name for name, fn in sources
    }
    try:
        for fut in as_completed(futures, timeout=wait_timeout):
            try:
                out = fut.result()
            except Exception:
                out = []
            if out:
                results.extend(out)
    except TimeoutError:
        # Do not wait for a wedged source during executor shutdown. Its network
        # requests also carry the same absolute deadline and will time out.
        pass
    finally:
        for fut in futures:
            if not fut.done():
                fut.cancel()
        ex.shutdown(wait=False, cancel_futures=True)
    return results


# ──────────────────────────────────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────────────────────────────────

def search_media_candidates(
    query: str = "",
    *,
    media_type: str = "unknown",
    season: Optional[int] = None,
    episode: Optional[int] = None,
    episode_title: str = "",
    year_hint: Optional[int] = None,
    enabled_sources: Optional[dict] = None,
    limit: int = 10,
    timeout: float = _DEFAULT_TIMEOUT,
) -> list:
    """Search every active source in parallel and return ranked candidates.

    When ``query`` is empty but ``episode_title`` is supplied, the call is
    delegated to :func:`find_series_by_episode_title` (reverse lookup).
    """
    query = (query or "").strip()

    # Reverse / episode-only path.
    if not query and (episode_title or "").strip():
        return find_series_by_episode_title(
            episode,
            episode_title,
            media_type=media_type,
            year_hint=year_hint,
            enabled_sources=enabled_sources,
            limit=limit,
            timeout=timeout,
        )

    opts = {
        "media_type": media_type,
        "season": season,
        "episode": episode,
        "episode_title": (episode_title or "").strip(),
        "year_hint": year_hint,
        "timeout": timeout,
        "keys": {
            k: v for k, v in (enabled_sources or {}).items() if k.endswith("_key")
        },
    }
    sources = _active_sources(enabled_sources)

    source_scope = ",".join(name for name, _fn in sources)
    cache_key = "search|{}|{}|{}|{}|{}".format(
        _identity_key(query), media_type, season, year_hint, source_scope
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return [MediaCandidate(**c) for c in cached]

    raw = _run_parallel(sources, query, opts)
    for c in raw:
        _apply_scoring(c, query, opts)
    merged = _merge_candidates(raw)
    merged.sort(key=lambda c: (-c.confidence, c.title.lower()))
    if limit and limit > 0:
        merged = merged[:limit]

    try:
        _cache_set(cache_key, [c.__dict__ for c in merged])
    except Exception:
        pass
    return merged


def find_series_by_episode_title(
    episode,
    episode_title,
    *,
    media_type: str = "unknown",
    year_hint: Optional[int] = None,
    enabled_sources: Optional[dict] = None,
    limit: int = 10,
    timeout: float = _DEFAULT_TIMEOUT,
) -> list:
    """Reverse lookup: given only an episode number + title, find the series.

    Example: ``find_series_by_episode_title(21, "Beyond Time")`` can surface
    ``Sword Art Online II — Episode 21: Beyond Time`` with a ``matched_episode``
    attached and a confidence score.
    """
    episode_title = (episode_title or "").strip()
    opts = {
        "media_type": media_type,
        "season": None,
        "episode": episode,
        "episode_title": episode_title,
        "year_hint": year_hint,
        "timeout": timeout,
        "reverse": True,
        "keys": {
            k: v for k, v in (enabled_sources or {}).items() if k.endswith("_key")
        },
    }
    sources = _active_sources(enabled_sources)

    source_scope = ",".join(name for name, _fn in sources)
    cache_key = "reverse|{}|{}|{}|{}".format(
        episode, _identity_key(episode_title), media_type, source_scope
    )
    cached = _cache_get(cache_key)
    if cached is not None:
        return [MediaCandidate(**c) for c in cached]

    try:
        timeout_budget = max(0.001, float(timeout))
    except (TypeError, ValueError):
        timeout_budget = _DEFAULT_TIMEOUT
    deadline = _monotonic() + timeout_budget
    opts["_deadline"] = deadline
    raw = _run_parallel(sources, "", opts)

    # AniList has no episode-title field, but can corroborate the series and
    # episode number for matches established by Wikipedia/Jikan/TVMaze.
    if any(name == "anilist" for name, _fn in sources):
        previous_deadline = getattr(_request_context, "deadline", None)
        _request_context.deadline = deadline
        try:
            for candidate in list(raw):
                if _monotonic() >= deadline:
                    break
                if candidate.matched_episode:
                    verified = _anilist_verify_episode_candidate(candidate, opts)
                    if verified:
                        raw.append(verified)
        finally:
            if previous_deadline is None:
                try:
                    del _request_context.deadline
                except AttributeError:
                    pass
            else:
                _request_context.deadline = previous_deadline

    for c in raw:
        _apply_scoring(c, "", opts)
    merged = _merge_candidates(raw)
    merged.sort(key=lambda c: (-c.confidence, c.title.lower()))
    if limit and limit > 0:
        merged = merged[:limit]

    try:
        _cache_set(cache_key, [c.__dict__ for c in merged])
    except Exception:
        pass
    return merged


def evaluate_identification_confidence(candidates: list, parsed_info: dict) -> dict:
    """Decide whether automatic identification can be trusted.

    Returns a dict with keys:
      ``status``                -> "confident" | "ambiguous" | "unknown"
      ``top_confidence``        -> float 0.0..1.0
      ``needs_user_confirmation`` -> bool
      ``reason``                -> str
      ``suggested_questions``   -> list[str]

    Crucial rule: when the file name carries *no* series name, or the top two
    candidates' scores are very close, ``needs_user_confirmation`` is True and
    we never blindly guess the wrong anime.
    """
    parsed_info = parsed_info or {}
    cands = sorted(candidates or [], key=lambda c: c.confidence, reverse=True)

    if not cands:
        return {
            "status": "unknown",
            "top_confidence": 0.0,
            "needs_user_confirmation": False,
            "reason": "No candidates were returned by any media source.",
            "suggested_questions": [
                "Dosya adı bir seri içermiyor ve hiçbir kaynak eşleşmedi; "
                "seri adını manuel olarak girebilir misiniz?"
            ],
        }

    top = cands[0]
    top_conf = top.confidence
    has_name = parsed_info.get("has_series_name", True)

    if len(cands) >= 2:
        gap = top_conf - cands[1].confidence
    else:
        gap = 1.0
    close = (len(cands) >= 2) and (gap < 0.12)
    no_name = has_name is False
    needs = bool(close or no_name)

    if close:
        status = "ambiguous"
    elif top_conf >= 0.8 and gap >= 0.2 and not no_name:
        status = "confident"
    elif top_conf >= 0.65 and gap >= 0.15 and not no_name:
        status = "confident"
    else:
        status = "ambiguous"

    if no_name and not close:
        reason = (
            "Dosya adında seri adı yok; yalnızca bölüm bilgisiyle adaylar üretildi."
        )
    elif close:
        reason = (
            "En iyi iki adayın güven skoru birbirine çok yakın; otomatik seçim riskli."
        )
    elif top_conf >= 0.8:
        reason = "Tek bir aday yüksek güvenle eşleşti."
    else:
        reason = "En iyi aday orta güvenle eşleşti; doğrulama önerilir."

    questions = []
    if no_name:
        questions.append(
            "Bu dosya yalnızca bölüm başlığı içeriyor. Hangi seri olduğunu biliyor musunuz?"
        )
    if close:
        questions.append(
            '"{top}" (%{t:.0f}) ve "{second}" (%{s:.0f}) birbirine çok yakın. '
            "Hangisi doğru?".format(
                top=top.title,
                t=top.confidence * 100,
                second=cands[1].title,
                s=cands[1].confidence * 100,
            )
        )
    if top.matched_episode:
        questions.append(
            'Bölüm {n} "{t}" eşleşmesi doğru seri mi?'.format(
                n=top.matched_episode.get("number"),
                t=top.matched_episode.get("title"),
            )
        )
    if not questions:
        questions.append("Bu tespit doğru mu?")

    return {
        "status": status,
        "top_confidence": round(float(top_conf), 4),
        "needs_user_confirmation": needs,
        "reason": reason,
        "suggested_questions": questions,
    }


# ──────────────────────────────────────────────────────────────────────────
# Filename parsing helper
# ──────────────────────────────────────────────────────────────────────────

_EP_TITLE_PAT = re.compile(
    r"(?:^|[\s\-_\[])(?:e(?:p(?:isode)?)?\.?\s*)?0*(\d{1,3})\s*[\-–—:]\s*"
    r"([A-Za-z0-9][\w\s'\":!?&()\-.]{1,80}?)"
    r"(?=\s*[\-–—(\[]|\s*\.\w{2,4}$|\s*$)",
    re.I,
)


def parse_media_filename(filepath: str) -> dict:
    """Extract a searchable query + episode context from a file name.

    For ``E21 - Beyond Time.mkv`` this yields
    ``{"query": "", "episode": 21, "episode_title": "Beyond Time",
       "has_series_name": False, ...}``.
    """
    raw = os.path.basename(filepath or "")
    stem = os.path.splitext(raw)[0]
    info = {
        "query": "",
        "episode": None,
        "episode_title": None,
        "season": None,
        "year_hint": None,
        "has_series_name": True,
        "media_type": "unknown",
    }

    ym = re.search(r"(?:19|20)\d{2}", stem)
    if ym:
        info["year_hint"] = int(ym.group(0))

    epm = _EP_TITLE_PAT.search(stem)
    if epm:
        info["episode"] = int(epm.group(1))
        info["episode_title"] = epm.group(2).strip(" -_")
        stem2 = stem[: epm.start()] + " " + stem[epm.end():]
    else:
        stem2 = stem
        em = re.search(r"(?:^|[\s\-_\[])(?:ep(?:isode)?\.?\s*)0*(\d{1,3})\b", stem2, re.I)
        if em:
            info["episode"] = int(em.group(1))
            stem2 = stem2[: em.start()] + " " + stem2[em.end():]

    sm = re.search(r"[Ss](\d{1,2})[Ee](\d{1,3})", stem2)
    if sm:
        info["season"] = int(sm.group(1))
        info["episode"] = int(sm.group(2))
        stem2 = stem2[: sm.start()] + " " + stem2[sm.end():]

    cleaned = re.sub(r"(19|20)\d{2}", " ", stem2)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = re.sub(r"[._]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -_")
    info["query"] = cleaned
    if len(cleaned) < 2:
        info["has_series_name"] = False
    return info


def identify_media_from_filename(filepath: str, **kwargs) -> dict:
    """Convenience: parse the file name, search, then evaluate confidence.

    Returns ``{"candidates": [...], "evaluation": {...}, "parsed": {...}}``.
    """
    parsed = parse_media_filename(filepath)
    candidates = search_media_candidates(
        parsed.get("query", ""),
        media_type=kwargs.get("media_type", "unknown"),
        season=parsed.get("season"),
        episode=parsed.get("episode"),
        episode_title=parsed.get("episode_title") or "",
        year_hint=parsed.get("year_hint"),
        enabled_sources=kwargs.get("enabled_sources"),
        limit=kwargs.get("limit", 10),
        timeout=kwargs.get("timeout", _DEFAULT_TIMEOUT),
    )
    evaluation = evaluate_identification_confidence(candidates, parsed)
    return {"candidates": candidates, "evaluation": evaluation, "parsed": parsed}
