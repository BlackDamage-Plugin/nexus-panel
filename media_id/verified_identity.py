"""Catalog-backed media identity, confirmation decisions and persistent scope reuse.

This module is isolated from the GUI and glossary.  It never treats AI output as
identity; a trusted catalog source and a validated ID/bridge are required.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import os
import re
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlencode

try:
    from .torrent_parser import KNOWN_ALIAS_TITLES, ParsedMediaQuery, folder_title, parse_media_query
    from .ai_normalizer import NormalizationResult, normalize_media_query, normalization_scope, should_normalize
except ImportError:  # pragma: no cover - standalone file loading
    import importlib.util
    import sys

    def _sibling(name):
        key = "_nexus_standalone_" + name
        if key not in sys.modules:
            spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(name + ".py"))
            module = importlib.util.module_from_spec(spec)
            sys.modules[key] = module
            spec.loader.exec_module(module)
        return sys.modules[key]

    _parser = _sibling("torrent_parser")
    _normalizer = _sibling("ai_normalizer")
    KNOWN_ALIAS_TITLES = _parser.KNOWN_ALIAS_TITLES
    ParsedMediaQuery = _parser.ParsedMediaQuery
    folder_title = _parser.folder_title
    parse_media_query = _parser.parse_media_query
    NormalizationResult = _normalizer.NormalizationResult
    normalize_media_query = _normalizer.normalize_media_query
    normalization_scope = _normalizer.normalization_scope
    should_normalize = _normalizer.should_normalize


TRUSTED_CATALOGS = frozenset({"anilist", "jikan", "mal", "myanimelist", "tmdb", "tvmaze", "wikidata"})
CHARACTER_SOURCES = ("anilist", "jikan", "mal", "tmdb", "tvmaze")
DEFAULT_ENABLED_SOURCES = {"anilist": True, "jikan": True, "tvmaze": True, "tmdb": True, "wikidata": True}
_STORE_NAMESPACE = "hybrid_media_id"
_STORE_VERSION = 1
_STORE_LOCK = threading.RLock()


def _norm(value: Any) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _valid_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip())
    except (ValueError, TypeError):
        return None
    return number if number > 0 else None


def _valid_imdb(value: Any) -> str | None:
    text = str(value or "").strip()
    return text if re.fullmatch(r"tt\d{7,}", text, re.I) else None


def _valid_qid(value: Any) -> str | None:
    text = str(value or "").strip()
    return text if re.fullmatch(r"Q[1-9]\d*", text) else None


def _source_names(value: Any) -> set[str]:
    return {part.strip().casefold() for part in re.split(r"[+/,;]", str(value or "")) if part.strip()}


def _trusted(record: Any) -> bool:
    source = _source_names(getattr(record, "source", ""))
    if source & {"ai", "manual", "legacy", "legacy_unverified", "wikipedia", "fandom", "wiki", "kitsu", "bangumi", "shikimori"}:
        return bool(source & TRUSTED_CATALOGS)  # an explicit trusted bridge may coexist with an auxiliary source
    return bool(source & TRUSTED_CATALOGS) or bool(getattr(record, "catalog_verified", False) and (not source or "catalog" in source))


def _unique(values: Iterable[str]) -> list[str]:
    out = []
    seen = set()
    for value in values:
        value = str(value or "").strip()
        key = _norm(value)
        if value and key and key not in seen:
            out.append(value)
            seen.add(key)
    return out


@dataclass(frozen=True)
class VerifiedMediaIdentity:
    canonical_title: str
    franchise_title: str | None = None
    native_title: str | None = None
    media_type: str = "unknown"
    year: int | None = None
    season: int | None = None
    episode: int | None = None
    anilist_id: int | None = None
    mal_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    wikidata_qid: str | None = None
    main_characters: list[str] = field(default_factory=list)
    confidence: float = 0.0
    # Additive provenance; it does not replace the public contract above.
    tmdb_kind: str | None = None
    part: int | None = None
    format_hint: str = "unknown"
    absolute_episode: int | None = None
    character_status: str = "unavailable"
    character_sources: dict[str, list[str]] = field(default_factory=dict)
    source_ids: dict[str, str] = field(default_factory=dict)
    verification: str = "catalog_verified"

    def __post_init__(self):
        object.__setattr__(self, "anilist_id", _valid_int(self.anilist_id))
        object.__setattr__(self, "mal_id", _valid_int(self.mal_id))
        object.__setattr__(self, "tmdb_id", _valid_int(self.tmdb_id))
        object.__setattr__(self, "imdb_id", _valid_imdb(self.imdb_id))
        object.__setattr__(self, "wikidata_qid", _valid_qid(self.wikidata_qid))
        media_type = str(self.media_type or "unknown").casefold()
        if media_type in {"tv", "tv series", "scripted"}:
            media_type = "series"
        elif media_type in {"film", "movie"}:
            media_type = "movie"
        elif media_type in {"ova", "ona", "special", "tv short"}:
            media_type = "anime"
        object.__setattr__(self, "media_type", media_type)
        if self.tmdb_id and not self.tmdb_kind and media_type in {"movie", "series"}:
            object.__setattr__(self, "tmdb_kind", "movie" if media_type == "movie" else "tv")
        object.__setattr__(self, "main_characters", _unique(self.main_characters)[:15])
        try:
            confidence = float(self.confidence)
        except (ValueError, TypeError):
            confidence = 0.0
        object.__setattr__(self, "confidence", max(0.0, min(0.99, confidence)))
        if not self.character_status or self.character_status == "unavailable":
            count = len(self.main_characters)
            object.__setattr__(self, "character_status", "complete" if count >= 5 else ("partial" if count else "unavailable"))

    @property
    def identity_key(self) -> str:
        if self.anilist_id:
            return f"anilist:{self.anilist_id}"
        if self.mal_id:
            return f"mal:{self.mal_id}"
        if self.tmdb_id:
            return f"tmdb:{self.tmdb_kind or 'unknown'}:{self.tmdb_id}"
        if self.imdb_id:
            return f"imdb:{self.imdb_id}"
        if self.wikidata_qid:
            return f"wikidata:{self.wikidata_qid}"
        for key, value in self.source_ids.items():
            if value and str(key).casefold() == "tvmaze" and _valid_int(value):
                return f"tvmaze:{_valid_int(value)}"
        return ""

    def as_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)

    def for_lore(self) -> dict[str, Any]:
        """Additive #2 handoff; IDs use keys already accepted by glossary adapters."""
        external = {}
        for key, value in (("anilist_id", self.anilist_id), ("mal_id", self.mal_id), ("tmdb", self.tmdb_id),
                           ("imdb", self.imdb_id), ("wikidata", self.wikidata_qid)):
            if value is not None:
                external[key] = value
        return {"canonical_title": self.canonical_title, "franchise_title": self.franchise_title,
                "native_title": self.native_title, "media_type": self.media_type, "season": self.season,
                "episode": self.episode, "external_ids": external, "verified_character_seeds": list(self.main_characters),
                "character_status": self.character_status, "verification": self.verification}


@dataclass(frozen=True)
class CatalogCharacter:
    name: str
    role: str = "main"
    source: str = ""
    source_id: str | None = None
    aliases: list[str] = field(default_factory=list)
    order: int | None = None
    episode_count: int | None = None
    source_character_id: str | None = None

    def __post_init__(self):
        if not self.source_id and self.source_character_id:
            object.__setattr__(self, "source_id", str(self.source_character_id))


@dataclass
class CatalogRecord:
    title: str = ""
    aliases: list[str] = field(default_factory=list)
    native_title: str | None = None
    franchise_title: str | None = None
    media_type: str = "unknown"
    year: int | None = None
    season: int | None = None
    part: int | None = None
    episode_count: int | None = None
    season_year: int | None = None
    format_hint: str = "unknown"
    format: str | None = field(default=None, kw_only=True)
    source: str = ""
    source_id: str = ""
    external_ids: dict[str, Any] = field(default_factory=dict)
    main_characters: list[Any] = field(default_factory=list)
    characters: list[Any] = field(default_factory=list)
    confidence: float = 0.0
    matched_episode: dict[str, Any] | None = None
    relations: list[dict[str, Any]] = field(default_factory=list)
    tmdb_kind: str | None = None
    catalog_verified: bool = False
    instance_of: list[str] = field(default_factory=list)
    franchise_qid: str | None = None
    evidence: list[str] = field(default_factory=list)
    anilist_id: int | None = None
    mal_id: int | None = None
    tmdb_id: int | None = None
    imdb_id: str | None = None
    wikidata_qid: str | None = None

    def __post_init__(self):
        sources = _source_names(self.source)
        self.anilist_id = _valid_int(self.anilist_id) or (_valid_int(self.source_id) if sources == {"anilist"} else None)
        self.mal_id = _valid_int(self.mal_id) or (_valid_int(self.source_id) if sources and sources <= {"jikan", "mal", "myanimelist"} else None)
        self.tmdb_id = _valid_int(self.tmdb_id) or (_valid_int(self.source_id) if sources == {"tmdb"} else None)
        self.imdb_id = _valid_imdb(self.imdb_id)
        self.wikidata_qid = _valid_qid(self.wikidata_qid) or (_valid_qid(self.source_id) if sources == {"wikidata"} else None)
        if not self.tmdb_kind and self.tmdb_id:
            self.tmdb_kind = "movie" if self.media_type == "movie" else ("tv" if self.media_type == "series" else None)
        if self.media_type == "unknown":
            if sources & {"anilist", "jikan", "mal", "myanimelist"}:
                self.media_type = "anime"
            elif "tvmaze" in sources:
                self.media_type = "series"
            elif self.tmdb_kind:
                self.media_type = "movie" if self.tmdb_kind == "movie" else "series"
        if self.format and self.format_hint == "unknown":
            self.format_hint = self.format
        self.year = _valid_int(self.year)
        self.season_year = _valid_int(self.season_year)
        self.episode_count = _valid_int(self.episode_count)
        for key in ("season", "part"):
            value = getattr(self, key)
            if isinstance(value, bool) or not isinstance(value, int) or value < (0 if key == "season" else 1):
                setattr(self, key, None)

    def ids(self) -> dict[str, Any]:
        ids = {"anilist_id": _valid_int(self.anilist_id), "mal_id": _valid_int(self.mal_id),
               "tmdb_id": _valid_int(self.tmdb_id), "imdb_id": _valid_imdb(self.imdb_id),
               "wikidata_qid": _valid_qid(self.wikidata_qid)}
        sources = _source_names(self.source)
        if self.source_id:
            if "anilist" in sources and not sources & {"jikan", "mal", "myanimelist", "tmdb", "tvmaze", "wikidata"}:
                ids["anilist_id"] = ids["anilist_id"] or _valid_int(self.source_id)
            if sources & {"jikan", "mal", "myanimelist"} and not sources & {"anilist", "tmdb", "tvmaze", "wikidata"}:
                ids["mal_id"] = ids["mal_id"] or _valid_int(self.source_id)
            if "tmdb" in sources and not sources & {"anilist", "jikan", "mal", "myanimelist", "tvmaze", "wikidata"}:
                ids["tmdb_id"] = ids["tmdb_id"] or _valid_int(self.source_id)
            if "wikidata" in sources and not sources & {"anilist", "jikan", "mal", "myanimelist", "tmdb", "tvmaze"}:
                ids["wikidata_qid"] = ids["wikidata_qid"] or _valid_qid(self.source_id)
        for key, value in self.external_ids.items():
            normalized = str(key).casefold()
            if normalized in {"anilist", "anilist_id"}:
                ids["anilist_id"] = ids["anilist_id"] or _valid_int(value)
            elif normalized in {"mal", "mal_id", "jikan", "jikan_id", "myanimelist"}:
                ids["mal_id"] = ids["mal_id"] or _valid_int(value)
            elif normalized in {"tmdb", "tmdb_id", "tmdb_movie", "tmdb_series", "tmdb_tv"}:
                ids["tmdb_id"] = ids["tmdb_id"] or _valid_int(value)
            elif normalized in {"imdb", "imdb_id"}:
                ids["imdb_id"] = ids["imdb_id"] or _valid_imdb(value)
            elif normalized in {"wikidata", "wikidata_qid", "qid"}:
                ids["wikidata_qid"] = ids["wikidata_qid"] or _valid_qid(value)
        return {key: value for key, value in ids.items() if value is not None}

    def identity_key(self) -> str:
        ids = self.ids()
        if ids.get("anilist_id"):
            return f"anilist:{ids['anilist_id']}"
        if ids.get("mal_id"):
            return f"mal:{ids['mal_id']}"
        if ids.get("tmdb_id"):
            return f"tmdb:{self.tmdb_kind or 'unknown'}:{ids['tmdb_id']}"
        if ids.get("imdb_id"):
            return f"imdb:{ids['imdb_id']}"
        if ids.get("wikidata_qid"):
            return f"wikidata:{ids['wikidata_qid']}"
        if self.source_id and _trusted(self):
            sources = _source_names(self.source)
            if "tvmaze" in sources and _valid_int(self.source_id):
                return f"tvmaze:{_valid_int(self.source_id)}"
        return ""


@dataclass(frozen=True)
class CatalogVerification:
    verified: bool
    confidence: float
    record: CatalogRecord | None = None
    reason_codes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ResolutionDecision:
    status: str
    needs_user_confirmation: bool
    parsed: Any
    identity: VerifiedMediaIdentity | None = None
    candidates: list[CatalogRecord] = field(default_factory=list)
    ai_proposal: dict[str, Any] | None = None
    reason_codes: list[str] = field(default_factory=list)
    from_cache: bool = False
    cache_scope: str | None = None
    character_status: str = "unavailable"

    @property
    def needs_confirmation(self) -> bool:
        return self.needs_user_confirmation

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "needs_user_confirmation": self.needs_user_confirmation,
                "needs_confirmation": self.needs_user_confirmation, "parsed": getattr(self.parsed, "as_dict", lambda: self.parsed)(),
                "identity": self.identity.as_dict() if self.identity else None,
                "candidates": [record.__dict__ if hasattr(record, "__dict__") else record for record in self.candidates],
                "ai_proposal": self.ai_proposal, "reason_codes": list(self.reason_codes),
                "from_cache": self.from_cache, "cache_scope": self.cache_scope, "character_status": self.character_status}


def _record(value: Any) -> CatalogRecord:
    if isinstance(value, CatalogRecord):
        return value
    if isinstance(value, VerifiedMediaIdentity):
        return CatalogRecord(title=value.canonical_title, native_title=value.native_title, franchise_title=value.franchise_title,
                             media_type=value.media_type, year=value.year, season=value.season, part=value.part,
                             anilist_id=value.anilist_id, mal_id=value.mal_id, tmdb_id=value.tmdb_id,
                             imdb_id=value.imdb_id, wikidata_qid=value.wikidata_qid, main_characters=list(value.main_characters),
                             source="+".join(value.source_ids.keys()) or "catalog", catalog_verified=value.verification == "catalog_verified",
                             confidence=value.confidence, tmdb_kind=value.tmdb_kind)
    data = value if isinstance(value, dict) else (value.__dict__ if hasattr(value, "__dict__") else {})
    source = str(data.get("source") or data.get("provider") or "")
    title = str(data.get("title") or data.get("canonical_title") or data.get("english_title") or "").strip()
    raw_aliases = data.get("aliases") or data.get("synonyms") or []
    aliases = list(raw_aliases) if isinstance(raw_aliases, (list, tuple, set)) else ([raw_aliases] if isinstance(raw_aliases, str) else [])
    if data.get("english_title") and data.get("english_title") != title:
        aliases.append(data.get("english_title"))
    if data.get("native_title") and data.get("native_title") != title:
        aliases.append(data.get("native_title"))
    ext = data.get("external_ids") or {}
    ext = dict(ext) if isinstance(ext, dict) else {}
    for key in ("anilist_id", "mal_id", "tmdb_id", "imdb_id", "wikidata_qid"):
        if data.get(key) not in (None, ""):
            ext[key] = data[key]
    for key in ("anilist", "mal", "jikan", "myanimelist", "tmdb", "imdb", "wikidata", "qid", "tmdb_movie", "tmdb_series", "tmdb_tv"):
        if data.get(key) not in (None, "") and key not in ext:
            ext[key] = data[key]
    kind = data.get("tmdb_kind") or ("movie" if "tmdb_movie" in ext else ("tv" if "tmdb_series" in ext or "tmdb_tv" in ext else None))
    media_type = str(data.get("media_type") or data.get("resolved_media_type") or data.get("type") or "unknown").casefold()
    if media_type in {"tv", "tv series", "tvseries", "scripted"}:
        media_type = "series"
    elif media_type in {"film", "movie"}:
        media_type = "movie"
    elif media_type in {"ova", "ona", "special", "tv short"}:
        media_type = "anime"
    source_id = str(data.get("source_id") or data.get("id") or "")
    source_names = _source_names(source)
    if source_id and source_names == {"anilist"} and not data.get("anilist_id"):
        data = dict(data)
        data["anilist_id"] = source_id
    if source_id and source_names <= {"jikan", "mal", "myanimelist"} and source_names and not data.get("mal_id"):
        data = dict(data)
        data["mal_id"] = source_id
    if source_id and source_names == {"tmdb"} and not data.get("tmdb_id"):
        data = dict(data)
        data["tmdb_id"] = source_id
    if source_id and source_names == {"wikidata"} and not data.get("wikidata_qid"):
        data = dict(data)
        data["wikidata_qid"] = source_id
    franchise = data.get("franchise_title")
    if not franchise and isinstance(data.get("belongs_to_collection"), dict):
        franchise = data["belongs_to_collection"].get("name")
    if not franchise:
        for relation in data.get("relations") or []:
            if not isinstance(relation, dict):
                continue
            kind = str(relation.get("relationType") or relation.get("relation") or "").casefold()
            if kind in {"parent", "parent story"}:
                entries = relation.get("entry") or []
                node = relation.get("node") or (entries[0] if isinstance(entries, list) and entries else {})
                if isinstance(node, dict):
                    titles = node.get("title") or {}
                    franchise = (titles.get("english") or titles.get("romaji")) if isinstance(titles, dict) else node.get("name")
                if franchise:
                    break
    return CatalogRecord(title=title, aliases=_unique(aliases), native_title=data.get("native_title") or data.get("title_jp"),
                         franchise_title=franchise, media_type=media_type,
                         year=_valid_int(data.get("year")) if data.get("year") not in (None, "") else None,
                         season=data.get("season") if isinstance(data.get("season"), int) and not isinstance(data.get("season"), bool) else None,
                         part=data.get("part") if isinstance(data.get("part"), int) and not isinstance(data.get("part"), bool) else None,
                         episode_count=_valid_int(data.get("episode_count") or data.get("episodes")),
                         season_year=_valid_int(data.get("season_year")), format_hint=str(data.get("format_hint") or data.get("format") or "unknown"),
                         format=data.get("format"), source=source, source_id=str(data.get("source_id") or data.get("id") or ""), external_ids=ext,
                         main_characters=list(data.get("main_characters") or []), characters=list(data.get("characters") or []),
                         confidence=float(data.get("confidence") or 0.0), matched_episode=data.get("matched_episode"),
                         relations=list(data.get("relations") or []), tmdb_kind=kind, catalog_verified=bool(data.get("catalog_verified") or data.get("verified")),
                         instance_of=list(data.get("instance_of") or []), franchise_qid=_valid_qid(data.get("franchise_qid")),
                         evidence=list(data.get("evidence") or []),
                         anilist_id=_valid_int(data.get("anilist_id")), mal_id=_valid_int(data.get("mal_id")),
                         tmdb_id=_valid_int(data.get("tmdb_id")), imdb_id=_valid_imdb(data.get("imdb_id")),
                         wikidata_qid=_valid_qid(data.get("wikidata_qid")))


def normalize_catalog_record(value: Any) -> CatalogRecord:
    return _record(value)


def _same_identity(a: CatalogRecord, b: CatalogRecord) -> bool:
    ai, bi = a.ids(), b.ids()
    if a.tmdb_kind and b.tmdb_kind and a.tmdb_kind != b.tmdb_kind:
        return False
    if a.season is not None and b.season is not None and a.season != b.season:
        return False
    if a.part is not None and b.part is not None and a.part != b.part:
        return False
    if a.year and b.year and abs(a.year - b.year) > 1:
        return False
    if a.media_type not in {"unknown", ""} and b.media_type not in {"unknown", ""} and a.media_type != b.media_type:
        return False
    if _trusted(a) != _trusted(b):
        return False
    if a.format_hint not in {"unknown", ""} and b.format_hint not in {"unknown", ""} and _norm(a.format_hint) != _norm(b.format_hint):
        if not (a.format_hint.casefold() == "movie" and b.media_type == "movie" or b.format_hint.casefold() == "movie" and a.media_type == "movie"):
            return False
    shared = [key for key in ("anilist_id", "mal_id", "tmdb_id", "imdb_id", "wikidata_qid") if ai.get(key) and bi.get(key)]
    if shared:
        if any(ai[key] != bi[key] for key in shared):
            return False
        return True
    if a.source_id and b.source_id and _source_names(a.source) & _source_names(b.source) & TRUSTED_CATALOGS:
        return a.source_id == b.source_id
    return bool(_norm(a.title) and _norm(a.title) == _norm(b.title) and (a.year == b.year or not a.year or not b.year))


def merge_catalog_records(records: Iterable[Any]) -> list[CatalogRecord]:
    groups: list[list[CatalogRecord]] = []
    for raw in records:
        record = _record(raw)
        if not record.title:
            continue
        for group in groups:
            if _same_identity(record, group[0]):
                group.append(record)
                break
        else:
            groups.append([record])
    merged = []
    for group in groups:
        base = max(group, key=lambda item: item.confidence)
        external = {}
        aliases = []
        chars = []
        raw_chars = []
        sources = []
        for item in group:
            external.update({key: value for key, value in item.external_ids.items() if value not in (None, "")})
            aliases.extend(item.aliases)
            for char in item.main_characters:
                if isinstance(char, str) and item.source:
                    chars.append(CatalogCharacter(char, source=item.source))
                elif isinstance(char, dict) and not char.get("source") and item.source:
                    chars.append(dict(char, source=item.source))
                else:
                    chars.append(char)
            for char in item.characters:
                if isinstance(char, dict) and not char.get("source") and item.source:
                    raw_chars.append(dict(char, source=item.source))
                else:
                    raw_chars.append(char)
            for source in re.split(r"[+/,;]", item.source):
                source = source.strip()
                if source and source not in sources:
                    sources.append(source)
        ids = {}
        for item in group:
            ids.update(item.ids())
        merged.append(replace(base, aliases=_unique(aliases), external_ids=external, main_characters=chars, characters=raw_chars,
                              source="+".join(sources) or base.source, anilist_id=ids.get("anilist_id"),
                              mal_id=ids.get("mal_id"), tmdb_id=ids.get("tmdb_id"), imdb_id=ids.get("imdb_id"),
                              wikidata_qid=ids.get("wikidata_qid"), confidence=min(.99, base.confidence + .05 * (len(group)-1))))
    return merged


def _title_score(query: str, record: CatalogRecord) -> float:
    q = _norm(query)
    if not q:
        return 0.0
    forms = [_norm(record.title)] + [_norm(alias) for alias in record.aliases]
    if q in forms:
        return 1.0
    q_words = set(q.split())
    for form in forms:
        if not form:
            continue
        if len(q_words) >= 2 and (f" {q} " in f" {form} " or f" {form} " in f" {q} "):
            return .82
        overlap = len(q_words & set(form.split()))
        if len(q_words) >= 2 and overlap >= 2 and overlap / len(q_words) >= .60:
            return .70
    return 0.0


def _effective_title(parsed: Any) -> str:
    title = str(getattr(parsed, "clean_title", "") or "").strip()
    if title:
        return title
    if getattr(parsed, "has_series_name", None) is False:
        return ""
    return folder_title(str(getattr(parsed, "folder_hint", "") or ""))


def _alias_related(original: str, record: CatalogRecord) -> bool:
    key = _norm(original)
    if key in KNOWN_ALIAS_TITLES:
        expanded = KNOWN_ALIAS_TITLES[key]
        if key == "sao wou":
            forms = [_norm(record.title)] + [_norm(alias) for alias in record.aliases]
            return any("war of underworld" in form or "wou" in form.split() for form in forms)
        if key == "danmachi":
            forms = [_norm(record.title)] + [_norm(alias) for alias in record.aliases]
            if any(re.match(r"^danmachi(?:\s+(?:ii|iii|iv|v|season\s*\d+))?\b", form) for form in forms):
                return True
        return _title_score(expanded, record) >= .82
    return any(_norm(alias) == key for alias in record.aliases)


def _anchor_matches(parsed: Any, record: CatalogRecord, proposal: dict[str, Any] | None) -> bool:
    original = _effective_title(parsed)
    if not original:
        episode_title = str(getattr(parsed, "episode_title", "") or "")
        matched = record.matched_episode or {}
        return bool(episode_title and _norm(matched.get("title", "")) == _norm(episode_title))
    if _title_score(original, record) >= .82:
        return True
    if _alias_related(original, record):
        return True
    if proposal and proposal.get("title"):
        return bool(_alias_related(original, record) or _title_score(proposal["title"], record) >= .82 and _norm(original) in {_norm(x) for x in record.aliases})
    return False


def verify_catalog_candidate(parsed: Any, candidate: Any, *, proposal: dict[str, Any] | None = None) -> CatalogVerification:
    """Hard-gate a catalog candidate; AI suggestions cannot bypass the original anchor."""
    record = _record(candidate)
    reasons = []
    if not _trusted(record):
        return CatalogVerification(False, 0.0, record, ["untrusted_source"])
    if not record.identity_key():
        reasons.append("missing_catalog_id")
    if _source_names(record.source) == {"wikidata"} and not record.instance_of and record.media_type == "unknown" and not (set(record.ids()) - {"wikidata_qid"}):
        reasons.append("wikidata_instance_missing")
    if any(value.endswith(":conflict") for value in record.evidence):
        reasons.append("catalog_claim_conflict")
    if not _anchor_matches(parsed, record, proposal):
        reasons.append("title_anchor_mismatch")
    parser_reasons = set(getattr(parsed, "ambiguity_reasons", []) or [])
    if "invalid_episode_range" in parser_reasons:
        reasons.append("invalid_episode_range")
    if "cross_season_range" in parser_reasons:
        reasons.append("cross_season_range")
    hint = str(getattr(parsed, "media_type_hint", "unknown") or "unknown")
    if hint != "unknown" and record.media_type not in {"unknown", hint}:
        reasons.append("media_type_conflict")
    parsed_year = getattr(parsed, "year", None)
    if parsed_year and record.year and getattr(parsed, "year_kind", "unknown") != "season_or_release" and abs(int(parsed_year) - int(record.year)) > 1:
        reasons.append("year_conflict")
    if parsed_year and record.season_year and getattr(parsed, "year_kind", "unknown") == "season_or_release" and abs(int(parsed_year) - int(record.season_year)) > 1:
        reasons.append("season_year_conflict")
    parsed_season = getattr(parsed, "season", None)
    if parsed_season is not None and record.season is not None and parsed_season != record.season:
        reasons.append("season_conflict")
    if parsed_season is not None and record.season is None and record.media_type == "anime":
        roman = {1: "i", 2: "ii", 3: "iii", 4: "iv", 5: "v", 6: "vi", 7: "vii", 8: "viii", 9: "ix", 10: "x"}.get(parsed_season, "")
        title = _norm(record.title)
        season_title = bool(re.search(rf"(?:season|s)\s*{parsed_season}\b", title, re.I))
        roman_title = bool(roman and re.search(rf"\b{roman}\b", title, re.I) and _norm(_effective_title(parsed)) in {"danmachi", "mob psycho 100"})
        if not season_title and not roman_title:
            reasons.append("season_mapping_missing")
    parsed_part = getattr(parsed, "part", None)
    if parsed_part is not None and record.part is not None and parsed_part != record.part:
        reasons.append("part_conflict")
    if parsed_part is not None and record.part is None and record.media_type == "anime":
        if not re.search(rf"(?:part|cour)\s*{parsed_part}\b", _norm(record.title), re.I):
            reasons.append("part_mapping_missing")
    episode = getattr(parsed, "episode", None)
    if episode is not None and record.episode_count and record.media_type == "anime" and episode > record.episode_count:
        reasons.append("episode_out_of_range")
    matched = record.matched_episode or {}
    if episode is not None and matched.get("number") is not None:
        try:
            if int(matched["number"]) != int(episode):
                reasons.append("episode_number_conflict")
        except (ValueError, TypeError):
            reasons.append("episode_number_conflict")
    parsed_ep_title = str(getattr(parsed, "episode_title", "") or "")
    if parsed_ep_title and matched.get("title") and _norm(parsed_ep_title) != _norm(matched["title"]):
        reasons.append("episode_title_conflict")
    if proposal:
        for key in ("year", "season", "part"):
            explicit = getattr(parsed, key, None)
            suggested = proposal.get(key)
            if explicit is not None and suggested is not None and explicit != suggested:
                reasons.append("ai_parser_conflict:" + key)
    if reasons:
        return CatalogVerification(False, 0.0, record, reasons)
    title_score = _title_score(_effective_title(parsed) or (proposal or {}).get("title", ""), record)
    if not title_score and _alias_related(_effective_title(parsed), record):
        title_score = .95
    confidence = .50 + (.20 if title_score >= .95 else (.12 if title_score >= .82 else .05))
    if hint == "unknown" or record.media_type == hint:
        confidence += .10
    if parsed_season is None and parsed_part is None and not parsed_year:
        confidence += .10
    elif not any(code.endswith("missing") for code in reasons):
        confidence += .10
    if len(record.ids()) >= 2:
        confidence += .10
    if parsed_ep_title and matched.get("title") and _norm(parsed_ep_title) == _norm(matched["title"]):
        confidence += .05
    confidence = min(.99, round(confidence, 2))
    return CatalogVerification(True, confidence, record, [])


def _character_name(value: Any, source: str) -> str:
    source = next(iter(_source_names(source)), "")
    if isinstance(value, CatalogCharacter):
        value = value.name
    if isinstance(value, dict):
        if source in {"tmdb", "tvmaze"}:
            if "character" in value:
                value = value.get("character") or ""
            elif "person" in value or "cast" in value:
                value = ""
            else:
                value = value.get("name") or value.get("full") or ""
        else:
            value = value.get("name") or value.get("full") or value.get("character") or ""
        if isinstance(value, dict):
            value = value.get("name") or value.get("full") or ""
    name = " ".join(str(value or "").split()).strip()
    name = re.sub(r"\s*\((?:voice|uncredited|archive footage)\)\s*$", "", name, flags=re.I).strip()
    if name.isdigit():
        return ""
    if source in {"jikan", "mal", "myanimelist"} and name.count(",") == 1:
        left, right = [part.strip() for part in name.split(",", 1)]
        if left and right:
            name = f"{right} {left}"
    if name.casefold() in {"self", "himself", "herself", "narrator", "various", "unknown", "additional voices"}:
        return ""
    return name


def collect_main_characters(records: Iterable[Any]) -> tuple[list[str], dict[str, list[str]], str]:
    names: list[str] = []
    provenance: dict[str, list[str]] = {}
    seen: dict[str, str] = {}
    ids: dict[str, str] = {}
    def priority(record):
        sources = _source_names(record.source)
        return next((index for index, name in enumerate(CHARACTER_SOURCES) if name in sources), len(CHARACTER_SOURCES))
    for raw in sorted((_record(value) for value in records), key=priority):
        record = raw
        if not _trusted(record):
            continue
        sources = _source_names(record.source)
        source = next((s for s in CHARACTER_SOURCES if s in sources), "")
        entries = list(record.main_characters)
        for item in record.characters:
            if isinstance(item, dict) and str(item.get("role") or "").casefold() in {"main", "leading", "protagonist"}:
                entries.append(item)
            elif isinstance(item, CatalogCharacter) and item.role.casefold() in {"main", "leading", "protagonist"}:
                entries.append(item)
        for item in entries:
            item_source = source
            role = "main"
            aliases = []
            source_id = ""
            if isinstance(item, CatalogCharacter):
                role = item.role
                item_source = item.source or source
                aliases = item.aliases
                source_id = str(item.source_id or "")
            elif isinstance(item, dict):
                role = str(item.get("role") or "main")
                item_source = str(item.get("source") or source)
                aliases = item.get("aliases") or item.get("alternative") or []
                source_id = str(item.get("source_character_id") or item.get("id") or "")
            elif not isinstance(item, str):
                continue
            source_names = _source_names(item_source)
            if role.casefold() not in {"main", "leading", "protagonist"} or not source_names & set(CHARACTER_SOURCES):
                continue
            source_key = next((s for s in CHARACTER_SOURCES if s in source_names), "")
            item_source = source_key
            name = _character_name(item, item_source)
            key = _norm(name)
            if not name:
                continue
            id_key = f"{source_key}:{source_id}" if source_key and source_id else ""
            alias_keys = {_norm(alias) for alias in aliases if isinstance(alias, str)}
            existing = seen.get(key) or (ids.get(id_key) if id_key else "") or next((seen[a] for a in alias_keys if a in seen), "")
            if existing:
                if item_source and item_source not in provenance[existing]:
                    provenance[existing].append(item_source)
                seen[key] = existing
                for alias in alias_keys:
                    seen.setdefault(alias, existing)
                if id_key:
                    ids[id_key] = existing
                continue
            names.append(name)
            seen[key] = name
            for alias in alias_keys:
                seen.setdefault(alias, name)
            if id_key:
                ids[id_key] = name
            provenance[name] = [item_source] if item_source else []
            if len(names) >= 15:
                break
        if len(names) >= 15:
            break
    status = "complete" if len(names) >= 5 else ("partial" if names else "unavailable")
    return names, provenance, status


def _franchise_from_relations(relations: list[dict]) -> str | None:
    for relation in relations or []:
        if not isinstance(relation, dict):
            continue
        kind = str(relation.get("relationType") or relation.get("relation") or "").casefold()
        if kind not in {"parent", "parent story"}:
            continue
        entries = relation.get("entry") or []
        node = relation.get("node") or (entries[0] if isinstance(entries, list) and entries else {})
        if isinstance(node, dict):
            titles = node.get("title") or {}
            title = (titles.get("english") or titles.get("romaji") or titles.get("native")) if isinstance(titles, dict) else node.get("name")
            if title:
                return str(title)
    return None


def build_verified_identity(parsed: Any, record: Any, *, confidence: float | None = None,
                            characters: list[str] | None = None) -> VerifiedMediaIdentity | None:
    verification = verify_catalog_candidate(parsed, record)
    if not verification.verified or not verification.record:
        return None
    rec = verification.record
    chars, provenance, status = collect_main_characters([rec])
    if characters is not None:
        # Optional caller input may select catalog names, never invent new seeds.
        supplied = {_norm(value) for value in characters if isinstance(value, str)}
        chars = [name for name in chars if _norm(name) in supplied]
        provenance = {name: value for name, value in provenance.items() if name in chars}
        status = "complete" if len(chars) >= 5 else ("partial" if chars else "unavailable")
    ids = rec.ids()
    return VerifiedMediaIdentity(
        canonical_title=rec.title, franchise_title=rec.franchise_title or _franchise_from_relations(rec.relations), native_title=rec.native_title,
        media_type=rec.media_type, year=rec.year, season=getattr(parsed, "season", None) if getattr(parsed, "season", None) is not None else rec.season,
        episode=getattr(parsed, "episode", None), anilist_id=ids.get("anilist_id"), mal_id=ids.get("mal_id"),
        tmdb_id=ids.get("tmdb_id"), imdb_id=ids.get("imdb_id"), wikidata_qid=ids.get("wikidata_qid"),
        main_characters=chars, confidence=verification.confidence if confidence is None else confidence,
        tmdb_kind=rec.tmdb_kind, part=getattr(parsed, "part", None) if getattr(parsed, "part", None) is not None else rec.part,
        format_hint=getattr(parsed, "format_hint", "unknown"), absolute_episode=getattr(parsed, "absolute_episode", None),
        character_status=status, character_sources=provenance, source_ids={rec.source: rec.source_id} if rec.source_id else {},
    )


def decide_confirmation(parsed: Any, candidates: Iterable[Any] | None = None, *, identity: VerifiedMediaIdentity | None = None,
                        ai_proposal: dict[str, Any] | None = None, require_characters: bool = False,
                        from_cache: bool = False, cache_scope: str | None = None) -> ResolutionDecision:
    records = merge_catalog_records(candidates or [])
    reasons = []
    if not _effective_title(parsed) and (not getattr(parsed, "folder_hint", None) or getattr(parsed, "has_series_name", None) is False):
        reasons.append("no_series_name")
    if "generic_title" in (getattr(parsed, "ambiguity_reasons", []) or []):
        reasons.append("generic_title")
    if "generic_folder" in (getattr(parsed, "ambiguity_reasons", []) or []) and not getattr(parsed, "clean_title", ""):
        reasons.append("generic_folder")
    if "cross_season_range" in (getattr(parsed, "ambiguity_reasons", []) or []):
        reasons.append("cross_season_range")
    if "invalid_episode_range" in (getattr(parsed, "ambiguity_reasons", []) or []):
        reasons.append("invalid_episode_range")
    if "folder_filename_conflict" in (getattr(parsed, "ambiguity_reasons", []) or []):
        reasons.append("folder_filename_conflict")
    if ai_proposal is not None and identity is None:
        reasons.append("ai_unverified")
    if not records and identity is None:
        reasons.append("no_catalog_candidates")
    if identity is not None:
        if identity.verification != "catalog_verified":
            reasons.append("unverified_identity")
        if not identity.identity_key:
            reasons.append("missing_catalog_id")
        if identity.confidence < .90:
            reasons.append("low_catalog_confidence")
        if require_characters and len(identity.main_characters) < 5:
            reasons.append("character_gate_incomplete")
        if not reasons:
            return ResolutionDecision("auto", False, parsed, identity, records, ai_proposal, [], from_cache, cache_scope,
                                      identity.character_status)
    if records and identity is None:
        verifications = [verify_catalog_candidate(parsed, record, proposal=ai_proposal) for record in records]
        verifications.sort(key=lambda item: item.confidence, reverse=True)
        if verifications and verifications[0].verified:
            top = verifications[0]
            gap = top.confidence - (verifications[1].confidence if len(verifications) > 1 else 0.0)
            if top.confidence >= .90 and (len(verifications) == 1 or gap >= .15) and not reasons:
                built = build_verified_identity(parsed, top.record, confidence=top.confidence)
                if built and (not require_characters or len(built.main_characters) >= 5):
                    return ResolutionDecision("auto", False, parsed, built, records, ai_proposal, [], from_cache, cache_scope,
                                              built.character_status)
                if built:
                    reasons.append("character_gate_incomplete")
            else:
                reasons.append("ambiguous_catalog_candidates")
        else:
            reasons.extend(verifications[0].reason_codes if verifications else ["catalog_verification_failed"])
    return ResolutionDecision("confirm", True, parsed, identity, records, ai_proposal, _unique(reasons), from_cache,
                              cache_scope, identity.character_status if identity else "unavailable")


def needs_user_confirmation(parsed: Any, candidates: Iterable[Any] | None = None, **kwargs) -> bool:
    return decide_confirmation(parsed, candidates, **kwargs).needs_user_confirmation


# ── Catalog gateway (injectable; default HTTP is lazy and bounded) ──────────────

class CatalogGateway:
    def __init__(self, *, searcher: Callable | None = None, reverse_searcher: Callable | None = None, http: Callable | None = None,
                 tmdb_key: str = "", enabled_sources: dict[str, bool] | None = None,
                 timeout: float = 8.0):
        self.searcher = searcher
        self.reverse_searcher = reverse_searcher
        self._http_injected = http is not None
        self.http = http or self._http
        self.tmdb_key = tmdb_key
        self.enabled_sources = dict(DEFAULT_ENABLED_SOURCES if enabled_sources is None else enabled_sources)
        self.timeout = timeout
        self.source_status: dict[str, str] = {}
        self._deadline: float | None = None

    @staticmethod
    def _http(method: str, url: str, *, params=None, json_body=None, headers=None, timeout=8.0):
        try:
            import requests
            response = requests.request(method, url, params=params, json=json_body, headers=headers, timeout=timeout)
            if response.status_code != 200:
                return {"_status": response.status_code}
            return response.json()
        except ImportError:
            from urllib.request import Request, urlopen
            if params:
                url += ("&" if "?" in url else "?") + urlencode(params)
            data = json.dumps(json_body).encode("utf-8") if json_body is not None else None
            request = Request(url, data=data, headers=headers or {}, method=method.upper())
            try:
                with urlopen(request, timeout=timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except Exception:
                return None
        except Exception:
            return None

    def _remaining(self, timeout=None):
        value = self.timeout if timeout is None else timeout
        if self._deadline is not None:
            value = min(value, max(.001, self._deadline - time.monotonic()))
        return value

    def _response(self, url, result):
        if isinstance(result, dict):
            status = result.get("_status", result.get("status_code"))
            if isinstance(status, int) and status != 200:
                source = "anilist" if "anilist" in url else ("jikan" if "jikan" in url else ("tvmaze" if "tvmaze" in url else ("tmdb" if "themoviedb" in url else ("wikidata" if "wikidata" in url else "catalog"))))
                self.source_status[source] = "http_" + str(status)
                return None
        return result

    def _get(self, url: str, params=None, timeout=None):
        return self._response(url, self.http("GET", url, params=params, json_body=None, headers={"Accept": "application/json"}, timeout=self._remaining(timeout)))

    def _post(self, url: str, body, timeout=None):
        return self._response(url, self.http("POST", url, params=None, json_body=body, headers={"Content-Type": "application/json"}, timeout=self._remaining(timeout)))

    def _jikan(self, query: str, opts: dict) -> list[CatalogRecord]:
        data = self._get("https://api.jikan.moe/v4/anime", {"q": query, "limit": 5}, opts.get("timeout")) or {}
        out = []
        for item in data.get("data", []) if isinstance(data, dict) else []:
            if not isinstance(item, dict):
                continue
            titles = [x.get("title") for x in item.get("titles", []) if isinstance(x, dict)]
            year = (item.get("aired") or {}).get("prop", {}).get("from", {}).get("year")
            out.append(CatalogRecord(title=item.get("title_english") or item.get("title") or "", aliases=_unique(titles + [item.get("title"), item.get("title_japanese")]),
                                     native_title=item.get("title_japanese"), media_type="anime", year=_valid_int(year),
                                     episode_count=_valid_int(item.get("episodes")), format_hint=str(item.get("type") or "unknown"),
                                     source="Jikan/MAL", source_id=str(item.get("mal_id") or ""), mal_id=_valid_int(item.get("mal_id")),
                                     confidence=.75))
        return out

    def _anilist(self, query: str, opts: dict) -> list[CatalogRecord]:
        gql = "query ($s:String){Page(perPage:5){media(search:$s,type:ANIME){id idMal title{romaji english native} synonyms format episodes startDate{year} relations{edges{relationType node{id title{romaji english native} format startDate{year}}}}}}}"
        data = self._post("https://graphql.anilist.co", {"query": gql, "variables": {"s": query}}, opts.get("timeout")) or {}
        rows = ((data.get("data") or {}).get("Page") or {}).get("media", []) if isinstance(data, dict) else []
        out = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            titles = item.get("title") or {}
            relations = item.get("relations", {}).get("edges", [])
            out.append(CatalogRecord(title=titles.get("english") or titles.get("romaji") or "", aliases=_unique([titles.get("romaji"), titles.get("native")] + list(item.get("synonyms") or [])),
                                     native_title=titles.get("native"), media_type="anime", year=_valid_int((item.get("startDate") or {}).get("year")),
                                     episode_count=_valid_int(item.get("episodes")), format_hint=str(item.get("format") or "unknown"),
                                     source="AniList", source_id=str(item.get("id") or ""), anilist_id=_valid_int(item.get("id")),
                                     mal_id=_valid_int(item.get("idMal")), relations=relations, confidence=.78))
        return out

    def _tvmaze(self, query: str, opts: dict) -> list[CatalogRecord]:
        data = self._get("https://api.tvmaze.com/search/shows", {"q": query}, opts.get("timeout")) or []
        out = []
        for row in data if isinstance(data, list) else []:
            show = row.get("show") if isinstance(row, dict) else None
            if not isinstance(show, dict):
                continue
            premiered = str(show.get("premiered") or "")[:4]
            imdb = (show.get("externals") or {}).get("imdb")
            out.append(CatalogRecord(title=show.get("name") or "", media_type="series", year=_valid_int(premiered),
                                     source="TVMaze", source_id=str(show.get("id") or ""), imdb_id=_valid_imdb(imdb), confidence=.75))
        return out

    def _tmdb(self, query: str, opts: dict) -> list[CatalogRecord]:
        if not self.tmdb_key:
            return []
        hint = str(opts.get("media_type") or "unknown")
        kinds = ("movie",) if hint == "movie" else (("tv",) if hint == "series" else ("movie", "tv"))
        out = []
        for kind in kinds:
            params = {"api_key": self.tmdb_key, "query": query, "page": 1}
            if opts.get("year") and kind == "movie":
                params["year"] = opts["year"]
            if opts.get("year") and kind == "tv":
                params["first_air_date_year"] = opts["year"]
            data = self._get(f"https://api.themoviedb.org/3/search/{kind}", params, opts.get("timeout")) or {}
            for row in data.get("results", []) if isinstance(data, dict) else []:
                title = row.get("title") if kind == "movie" else row.get("name")
                date = row.get("release_date") if kind == "movie" else row.get("first_air_date")
                out.append(CatalogRecord(title=title or "", media_type="movie" if kind == "movie" else "series",
                                         year=_valid_int(str(date or "")[:4]), source="TMDB", source_id=str(row.get("id") or ""),
                                         tmdb_id=_valid_int(row.get("id")), tmdb_kind=kind, confidence=.75))
        return out

    def _wikidata(self, query: str, opts: dict) -> list[CatalogRecord]:
        data = self._get("https://www.wikidata.org/w/api.php", {"action": "wbsearchentities", "search": query,
                         "language": "en", "format": "json", "limit": 5}, opts.get("timeout")) or {}
        ids = [row.get("id") for row in data.get("search", []) if isinstance(row, dict) and row.get("id")]
        if not ids:
            return []
        detail = self._get("https://www.wikidata.org/w/api.php", {"action": "wbgetentities", "ids": "|".join(ids),
                           "props": "labels|aliases|claims", "languages": "en|ja|tr|zh|ru", "format": "json"}, opts.get("timeout")) or {}
        out = []
        for qid, entity in (detail.get("entities") or {}).items():
            if not isinstance(entity, dict):
                continue
            labels = entity.get("labels") or {}
            title = (labels.get("en") or labels.get("ja") or labels.get("tr") or {}).get("value", "")
            aliases = [x.get("value", "") for values in (entity.get("aliases") or {}).values() for x in values if isinstance(x, dict)]
            claims = entity.get("claims") or {}
            def claim_values(prop):
                values = []
                for claim in claims.get(prop, []) or []:
                    if not isinstance(claim, dict):
                        continue
                    value = ((claim.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    if isinstance(value, dict):
                        value = value.get("id")
                    if value not in (None, "") and value not in values:
                        values.append(value)
                return values
            ids_map = {}
            evidence = []
            for prop, key in (("P345", "imdb"), ("P4083", "mal"), ("P8723", "anilist"), ("P4947", "tmdb_movie"), ("P4983", "tmdb_series")):
                values = claim_values(prop)
                if len(values) == 1:
                    ids_map[key] = values[0]
                    evidence.append(f"wikidata:{prop}:{values[0]}")
                elif len(values) > 1:
                    evidence.append(f"wikidata:{prop}:conflict")
            instances = [str(value) for value in claim_values("P31") if _valid_qid(value)]
            parents = [str(value) for prop in ("P179", "P361") for value in claim_values(prop) if _valid_qid(value)]
            evidence.extend(f"wikidata:P31:{value}" for value in instances)
            evidence.extend(f"wikidata:parent:{value}" for value in parents)
            kind = "movie" if ids_map.get("tmdb_movie") else ("tv" if ids_map.get("tmdb_series") else None)
            media_type = "movie" if kind == "movie" or set(instances) & {"Q11424", "Q211924"} else (
                "anime" if set(instances) & {"Q1107", "Q202866"} else ("series" if kind == "tv" or "Q5398426" in instances else "unknown"))
            out.append(CatalogRecord(title=title, aliases=_unique(aliases), native_title=(labels.get("ja") or {}).get("value"),
                                     source="Wikidata", source_id=qid, wikidata_qid=_valid_qid(qid), external_ids=ids_map,
                                     tmdb_kind=kind, media_type=media_type, instance_of=instances,
                                     franchise_qid=parents[0] if parents else None, evidence=evidence, confidence=.70))
        return out

    def search(self, query: str, parsed: Any = None, *, enabled_sources: dict[str, bool] | None = None,
               limit: int = 8, timeout: float | None = None) -> list[CatalogRecord]:
        query = " ".join(str(query or "").split())
        if not query:
            return []
        opts = {"timeout": self.timeout if timeout is None else timeout, "year": getattr(parsed, "year", None),
                "media_type": getattr(parsed, "media_type_hint", "unknown")}
        self._deadline = time.monotonic() + opts["timeout"]
        if self.searcher:
            try:
                result = self.searcher(query, parsed=parsed, **opts)
            except TypeError:
                result = self.searcher(query)
            return merge_catalog_records(result or [])[:limit]
        enabled = dict(self.enabled_sources)
        if enabled_sources is not None:
            enabled.update(enabled_sources)
        tasks = []
        if enabled.get("jikan"):
            tasks.append(self._jikan)
        if enabled.get("anilist"):
            tasks.append(self._anilist)
        if enabled.get("tvmaze") and opts["media_type"] in {"unknown", "series", "kdrama"}:
            tasks.append(self._tvmaze)
        if enabled.get("tmdb") and self.tmdb_key and opts["media_type"] in {"unknown", "series", "movie"}:
            tasks.append(self._tmdb)
        if enabled.get("wikidata"):
            tasks.append(self._wikidata)
        if not tasks:
            return []
        records = []
        pool = ThreadPoolExecutor(max_workers=min(5, len(tasks)))
        futures = {pool.submit(fn, query, opts): fn for fn in tasks}
        try:
            for future in as_completed(futures, timeout=opts["timeout"]):
                name = futures[future].__name__.lstrip("_")
                try:
                    result = future.result() or []
                    records.extend(result)
                    if result or not self.source_status.get(name, "").startswith("http_"):
                        self.source_status[name] = "ok" if result else "empty"
                except TimeoutError:
                    self.source_status[name] = "timeout"
                except Exception:
                    self.source_status[name] = "error"
        except TimeoutError:
            for future, fn in futures.items():
                if not future.done():
                    self.source_status[fn.__name__.lstrip("_")] = "timeout"
        finally:
            for future in futures:
                if not future.done():
                    future.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
        return merge_catalog_records(records)[:limit]

    def reverse(self, parsed: Any, *, enabled_sources: dict[str, bool] | None = None, limit: int = 8,
                timeout: float | None = None) -> list[CatalogRecord]:
        episode_title = str(getattr(parsed, "episode_title", "") or "").strip()
        if not episode_title:
            return []
        opts = {"timeout": self.timeout if timeout is None else timeout, "media_type": getattr(parsed, "media_type_hint", "unknown"),
                "year_hint": getattr(parsed, "year", None), "enabled_sources": self.enabled_sources if enabled_sources is None else enabled_sources,
                "limit": limit}
        if self.reverse_searcher:
            return merge_catalog_records(self.reverse_searcher(getattr(parsed, "episode", None), episode_title, **opts) or [])[:limit]
        if self.searcher:
            try:
                result = self.searcher(episode_title, parsed=parsed, reverse=True, **opts)
            except TypeError:
                result = self.searcher(episode_title)
            return merge_catalog_records(result or [])[:limit]
        try:
            from media_id.extended_sources import find_series_by_episode_title
        except ImportError:
            return []
        try:
            result = find_series_by_episode_title(getattr(parsed, "episode", None), episode_title, **opts)
        except Exception:
            return []
        return merge_catalog_records(result or [])[:limit]

    def enrich(self, record: CatalogRecord, parsed: Any = None) -> CatalogRecord:
        if self.searcher and not self._http_injected:
            return record
        sources = _source_names(record.source)
        if "anilist" in sources and record.anilist_id and (not record.main_characters or not record.mal_id):
            gql = "query ($id:Int){Media(id:$id,type:ANIME){id idMal title{english romaji native} characters(role:MAIN,sort:[ROLE,RELEVANCE],perPage:15){edges{role node{id name{full native alternative}}}}}}"
            data = self._post("https://graphql.anilist.co", {"query": gql, "variables": {"id": record.anilist_id}}, self.timeout) or {}
            media = (data.get("data") or {}).get("Media") if isinstance(data, dict) else None
            if isinstance(media, dict):
                chars = []
                for edge in (media.get("characters") or {}).get("edges", []):
                    node = edge.get("node") or {}
                    name = (node.get("name") or {}).get("full")
                    if name and str(edge.get("role") or "MAIN").casefold() == "main":
                        chars.append(CatalogCharacter(name, "main", "anilist", str(node.get("id") or ""), (node.get("name") or {}).get("alternative") or []))
                if not record.main_characters:
                    record.main_characters = chars
                record.mal_id = record.mal_id or _valid_int(media.get("idMal"))
        if ("jikan" in sources or "mal" in sources) and record.mal_id:
            if not record.main_characters:
                data = self._get(f"https://api.jikan.moe/v4/anime/{record.mal_id}/characters", {}, self.timeout) or {}
                chars = []
                for row in data.get("data", []) if isinstance(data, dict) else []:
                    if str(row.get("role") or "").casefold() != "main":
                        continue
                    char = row.get("character") or {}
                    if char.get("name"):
                        chars.append(CatalogCharacter(char["name"], "main", "jikan", str(char.get("mal_id") or "")))
                record.main_characters = chars
            number = getattr(parsed, "episode", None) if getattr(parsed, "episode", None) is not None else getattr(parsed, "absolute_episode", None)
            if number is not None and (getattr(parsed, "episode_title", None) or getattr(parsed, "absolute_episode", None) is not None) and not record.matched_episode:
                page = max(1, (int(number) - 1) // 100 + 1)
                data = self._get(f"https://api.jikan.moe/v4/anime/{record.mal_id}/episodes", {"page": page}, self.timeout) or {}
                for row in data.get("data", []) if isinstance(data, dict) else []:
                    if row.get("mal_id") == number or row.get("number") == number:
                        record.matched_episode = {"number": number, "title": row.get("title") or row.get("title_romanji") or ""}
                        break
        if "tvmaze" in sources and record.source_id:
            if getattr(parsed, "season", None) is not None and getattr(parsed, "episode", None) is not None and not record.matched_episode:
                ep = self._get(f"https://api.tvmaze.com/shows/{record.source_id}/episodebynumber", {"season": parsed.season, "number": parsed.episode}, self.timeout) or {}
                if isinstance(ep, dict) and ep.get("name"):
                    record.season = parsed.season
                    record.matched_episode = {"number": ep.get("number"), "title": ep.get("name"), "season": ep.get("season")}
            if not record.main_characters:
                data = self._get(f"https://api.tvmaze.com/shows/{record.source_id}/cast", {}, self.timeout) or []
                chars = []
                for row in data if isinstance(data, list) else []:
                    char = row.get("character") or {}
                    if char.get("name"):
                        chars.append(CatalogCharacter(char["name"], "main", "tvmaze", str(char.get("id") or ""), order=len(chars)))
                record.main_characters = chars[:15]
        if "tmdb" in sources and record.tmdb_id and record.tmdb_kind:
            kind = record.tmdb_kind
            if not record.imdb_id:
                external = self._get(f"https://api.themoviedb.org/3/{kind}/{record.tmdb_id}/external_ids", {"api_key": self.tmdb_key}, self.timeout) or {}
                record.imdb_id = record.imdb_id or _valid_imdb(external.get("imdb_id"))
            if not record.main_characters:
                credits = self._get(f"https://api.themoviedb.org/3/{kind}/{record.tmdb_id}/{'aggregate_credits' if kind == 'tv' else 'credits'}", {"api_key": self.tmdb_key}, self.timeout) or {}
                chars = []
                for row in credits.get("cast", []) if isinstance(credits, dict) else []:
                    role = row.get("character") or ""
                    if kind == "tv" and not role:
                        roles = row.get("roles") or []
                        role = roles[0].get("character", "") if roles and isinstance(roles[0], dict) else ""
                    if role and (row.get("order", 99) <= 14 or any((r.get("episode_count") or 0) >= 2 for r in (row.get("roles") or []) if isinstance(r, dict))):
                        chars.append(CatalogCharacter(role, "main", "tmdb", str(row.get("id") or ""), order=row.get("order")))
                record.main_characters = chars[:15]
        return record


# ── Persistent media_selections.json namespace (legacy data is preserved) ─────

@contextlib.contextmanager
def _file_lock(path: Path):
    lock_path = path.with_suffix(path.suffix + ".lock")
    with open(lock_path, "a", encoding="utf-8") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                if handle.read(1) == "":
                    handle.write("0")
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        except Exception:
            pass
        try:
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass


class MediaSelectionCache:
    def __init__(self, root: Path | str | None = None, *, path: Path | str | None = None, ttl_days: int = 30):
        if path is not None:
            self.path = Path(path)
        else:
            if root is None:
                try:
                    from nexus_paths import user_root
                    root = user_root()
                except Exception:
                    root = Path(os.environ.get("NEXUS_USER_DIR", Path.cwd()))
            self.path = Path(root) / "media_selections.json"
        self.ttl_days = ttl_days

    def _empty(self) -> dict[str, Any]:
        return {"version": 1, "files": {}, "folders": {}, "series": {}, _STORE_NAMESPACE: {"version": _STORE_VERSION, "identities": {}, "scopes": {}, "negative": {}}}

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("files", {})
                data.setdefault("folders", {})
                data.setdefault("series", {})
                data.setdefault(_STORE_NAMESPACE, {"version": _STORE_VERSION, "identities": {}, "scopes": {}, "negative": {}})
                return data
        except (OSError, ValueError, UnicodeError):
            pass
        return self._empty()

    def _save(self, mutate: Callable[[dict[str, Any]], None]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _STORE_LOCK, _file_lock(self.path):
            data = self.load()
            namespace = data.setdefault(_STORE_NAMESPACE, {"version": _STORE_VERSION, "identities": {}, "scopes": {}, "negative": {}})
            namespace.setdefault("identities", {})
            namespace.setdefault("scopes", {})
            namespace.setdefault("negative", {})
            mutate(data)
            temp = self.path.with_name(self.path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            try:
                with temp.open("rb") as handle:
                    os.fsync(handle.fileno())
            except OSError:
                pass
            os.replace(temp, self.path)

    def get(self, scope: str) -> VerifiedMediaIdentity | None:
        data = self.load()
        namespace = data.get(_STORE_NAMESPACE, {})
        entry = namespace.get("scopes", {}).get(scope)
        if not isinstance(entry, dict):
            return None
        identity_key = entry.get("identity_key")
        raw = namespace.get("identities", {}).get(identity_key)
        if not isinstance(raw, dict) or raw.get("verification") != "catalog_verified":
            return None
        try:
            updated = dt.datetime.fromisoformat(str(raw.get("updated_at", "")))
            if self.ttl_days and (dt.datetime.now(dt.timezone.utc) - updated).days > self.ttl_days:
                return None
        except (ValueError, TypeError):
            pass
        value = raw.get("identity")
        if not isinstance(value, dict) or not value.get("canonical_title") or value.get("verification") != "catalog_verified":
            return None
        try:
            identity = VerifiedMediaIdentity(**value)
            if not identity.identity_key:
                return None
            return replace(identity, season=entry.get("season", identity.season), part=entry.get("part", identity.part))
        except (TypeError, ValueError):
            return None

    def put(self, scope: str, identity: VerifiedMediaIdentity) -> None:
        if not identity.identity_key or identity.verification != "catalog_verified":
            return
        stored = replace(identity, episode=None, absolute_episode=None)
        def mutate(data):
            namespace = data[_STORE_NAMESPACE]
            namespace["identities"][identity.identity_key] = {"identity": stored.as_dict(), "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
                                                             "verification": "catalog_verified"}
            namespace["scopes"][scope] = {"identity_key": identity.identity_key, "season": identity.season, "part": identity.part,
                                           "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()}
            namespace["negative"].pop(scope, None)
        self._save(mutate)

    def put_negative(self, scope: str, reasons: list[str], proposal: dict[str, Any] | None = None, ttl_seconds: int = 300) -> None:
        def mutate(data):
            data[_STORE_NAMESPACE]["negative"][scope] = {"reasons": list(reasons), "proposal": proposal,
                                                           "expires_at": time.time() + ttl_seconds}
        self._save(mutate)

    def get_negative(self, scope: str) -> dict[str, Any] | None:
        entry = self.load().get(_STORE_NAMESPACE, {}).get("negative", {}).get(scope)
        try:
            if isinstance(entry, dict) and float(entry.get("expires_at", 0)) > time.time():
                return entry
        except (ValueError, TypeError):
            pass
        return None


def scope_key(parsed: Any) -> str:
    title = _norm(_effective_title(parsed))
    if not title:
        title = _norm(getattr(parsed, "episode_title", ""))
    fields = [title, str(getattr(parsed, "season", None) if getattr(parsed, "season", None) is not None else ""),
              str(getattr(parsed, "part", None) if getattr(parsed, "part", None) is not None else ""),
              str(getattr(parsed, "format_hint", "unknown") or "unknown")]
    if getattr(parsed, "media_type_hint", "unknown") == "movie" or not title:
        fields.append(str(getattr(parsed, "year", None)) if getattr(parsed, "year", None) is not None else "")
    editions = sorted({_norm(value) for value in (getattr(parsed, "edition", []) or []) if not re.match(r"(?i)^(proper|repack)", str(value))})
    if editions:
        fields.append("edition=" + ",".join(editions))
    if not _effective_title(parsed) or _norm(getattr(parsed, "folder_hint", "")) == "other":
        chain = getattr(parsed, "folder_chain", []) or []
        if chain:
            folder = "\x1f".join(_norm(part) for part in chain)
            fields.append(hashlib.sha256(folder.encode("utf-8")).hexdigest()[:16])
    return "|".join(fields)


class HybridMediaResolver:
    """Parser → catalog → optional AI → catalog verification → persistent scope cache."""

    def __init__(self, *, catalog: CatalogGateway | Callable | None = None, ai: Callable | None = None,
                 cache: MediaSelectionCache | None = None, prefs: dict | None = None, config: dict | None = None,
                 ai_enabled: bool = True, require_characters: bool = False, enabled_sources: dict[str, bool] | None = None):
        gateway_like = isinstance(catalog, CatalogGateway) or (catalog is not None and not callable(catalog) and hasattr(catalog, "search"))
        if callable(catalog) and "search" in (getattr(catalog, "_mock_methods", ()) or ()):
            gateway_like = True
        self.catalog = catalog if gateway_like else CatalogGateway(searcher=catalog if callable(catalog) else None,
                                                                    tmdb_key=(config or {}).get("tmdb_api_key", ""),
                                                                    enabled_sources=enabled_sources)
        self.ai = ai or normalize_media_query
        self.cache = cache
        self.prefs = prefs or {}
        self.config = config or {}
        self.ai_enabled = ai_enabled
        self.require_characters = require_characters
        self.enabled_sources = enabled_sources
        self._scope_locks: dict[str, threading.Lock] = {}
        self._scope_locks_guard = threading.Lock()
        self._memory: dict[str, tuple[float, Any]] = {}

    def _lock(self, scope: str):
        with self._scope_locks_guard:
            return self._scope_locks.setdefault(scope, threading.Lock())

    def _clone(self, identity: VerifiedMediaIdentity, parsed: Any) -> VerifiedMediaIdentity:
        return replace(identity, season=getattr(parsed, "season", None) if getattr(parsed, "season", None) is not None else identity.season,
                       episode=getattr(parsed, "episode", None), absolute_episode=getattr(parsed, "absolute_episode", None),
                       part=getattr(parsed, "part", None) if getattr(parsed, "part", None) is not None else identity.part)

    def _search(self, query: str, parsed: Any) -> list[CatalogRecord]:
        if not query:
            return []
        if not _effective_title(parsed) and getattr(parsed, "episode_title", None) and hasattr(self.catalog, "reverse"):
            return self.catalog.reverse(parsed, enabled_sources=self.enabled_sources)
        return self.catalog.search(query, parsed, enabled_sources=self.enabled_sources)

    def _enrich(self, record: CatalogRecord, parsed: Any) -> CatalogRecord:
        enrich = getattr(self.catalog, "enrich", None)
        return enrich(record, parsed) if callable(enrich) else record

    def _decisive(self, parsed: Any, records: list[CatalogRecord], proposal=None) -> tuple[CatalogVerification | None, list[str]]:
        verifications = [verify_catalog_candidate(parsed, rec, proposal=proposal) for rec in records]
        verifications.sort(key=lambda item: item.confidence, reverse=True)
        if not verifications:
            return None, ["no_catalog_candidates"]
        top = verifications[0]
        if not top.verified:
            return None, top.reason_codes or ["catalog_verification_failed"]
        gap = top.confidence - (verifications[1].confidence if len(verifications) > 1 else 0.0)
        if top.confidence < .90 or (len(verifications) > 1 and gap < .15):
            return None, ["ambiguous_catalog_candidates"]
        return top, []

    def resolve(self, path: str | os.PathLike[str] | Any, *, parsed: Any = None, user_choice: Any = None,
                skip: bool = False, require_characters: bool | None = None) -> ResolutionDecision:
        parsed = parsed or (path if not isinstance(path, (str, os.PathLike)) else parse_media_query(path))
        require_chars = self.require_characters if require_characters is None else require_characters
        scope = scope_key(parsed)
        if skip:
            return ResolutionDecision("skip", False, parsed, reason_codes=["user_skip"], cache_scope=scope)
        with self._lock(scope):
            if self.cache:
                cached = self.cache.get(scope)
                if cached:
                    identity = self._clone(cached, parsed)
                    return decide_confirmation(parsed, [], identity=identity, require_characters=require_chars,
                                               from_cache=True, cache_scope=scope)
                negative = self.cache.get_negative(scope)
                if negative and user_choice is None:
                    return ResolutionDecision("confirm", True, parsed, ai_proposal=negative.get("proposal"),
                                              reason_codes=list(negative.get("reasons") or []), from_cache=True, cache_scope=scope)
            if scope in self._memory and user_choice is None:
                expires, remembered = self._memory[scope]
                if expires > time.monotonic():
                    if isinstance(remembered, VerifiedMediaIdentity):
                        return decide_confirmation(parsed, [], identity=self._clone(remembered, parsed), require_characters=require_chars,
                                                   from_cache=True, cache_scope=scope)
                    if isinstance(remembered, dict):
                        return ResolutionDecision("confirm", True, parsed, ai_proposal=remembered.get("proposal"),
                                                  reason_codes=list(remembered.get("reasons") or []), from_cache=True, cache_scope=scope)
                else:
                    self._memory.pop(scope, None)
            if user_choice is not None:
                if isinstance(user_choice, str):
                    return ResolutionDecision("manual_unverified", False, parsed, reason_codes=["user_manual"], cache_scope=scope)
                chosen = _record(user_choice)
                verification = verify_catalog_candidate(parsed, chosen)
                if verification.verified and verification.record:
                    enriched = self._enrich(verification.record, parsed)
                    identity = build_verified_identity(parsed, enriched, confidence=verification.confidence)
                    if identity:
                        if self.cache:
                            self.cache.put(scope, identity)
                        self._memory[scope] = (time.monotonic() + 86400, identity)
                        return decide_confirmation(parsed, [enriched], identity=identity, require_characters=require_chars,
                                                   cache_scope=scope)
                return ResolutionDecision("manual_unverified", False, parsed, candidates=[chosen], reason_codes=["user_manual"], cache_scope=scope)
            if not _effective_title(parsed) and not getattr(parsed, "episode_title", None):
                return ResolutionDecision("confirm", True, parsed, reason_codes=["no_series_name"], cache_scope=scope)
            query = _effective_title(parsed) or str(getattr(parsed, "episode_title", "") or "")
            records = self._search(query, parsed) if query else []
            proposal = None
            top, reasons = self._decisive(parsed, records)
            if top is None and self.ai_enabled and self.prefs.get("ai_fallback") is not False and should_normalize(parsed):
                ai_result = self.ai(parsed, enabled=True, prefs=self.prefs, config=self.config)
                if isinstance(ai_result, NormalizationResult):
                    proposal = ai_result.proposal
                    if ai_result.conflicts:
                        reasons.extend(ai_result.conflicts)
                elif isinstance(ai_result, dict):
                    proposal = ai_result.get("proposal") if isinstance(ai_result.get("proposal"), dict) else (None if "status" in ai_result else ai_result)
                if isinstance(proposal, dict):
                    for key in ("year", "season", "part"):
                        explicit = getattr(parsed, key, None)
                        if explicit is not None and proposal.get(key) is not None and explicit != proposal[key]:
                            reasons.append("ai_parser_conflict:" + key)
                if proposal and proposal.get("title") and not any(code.startswith("ai_parser_conflict") for code in reasons):
                    # A local alias is deterministic; AI output remains an unverified proposal.
                    proposed_query = str(proposal["title"])
                    verified_records = self._search(proposed_query, parsed) if _norm(proposed_query) != _norm(query) else []
                    records = merge_catalog_records(records + verified_records)
                    top, reasons = self._decisive(parsed, records, proposal)
            if top and top.record:
                enriched = self._enrich(top.record, parsed)
                identity = build_verified_identity(parsed, enriched, confidence=top.confidence)
                if identity:
                    if self.cache:
                        self.cache.put(scope, identity)
                    self._memory[scope] = (time.monotonic() + 86400, identity)
                    return decide_confirmation(parsed, records, identity=identity, ai_proposal=proposal,
                                               require_characters=require_chars, cache_scope=scope)
            reasons = _unique(reasons or ["catalog_verification_failed"])
            if proposal is not None:
                reasons.append("ai_unverified")
            if self.cache:
                self.cache.put_negative(scope, reasons, proposal)
            self._memory[scope] = (time.monotonic() + 300, {"reasons": reasons, "proposal": proposal})
            return ResolutionDecision("confirm", True, parsed, candidates=records, ai_proposal=proposal,
                                      reason_codes=_unique(reasons), cache_scope=scope)

    def resolve_batch(self, paths: Iterable[str | os.PathLike[str]], **kwargs) -> list[ResolutionDecision]:
        decisions = []
        grouped: dict[str, ResolutionDecision] = {}
        for path in paths:
            parsed = parse_media_query(path)
            scope = scope_key(parsed)
            first_in_scope = scope not in grouped
            if first_in_scope:
                grouped[scope] = self.resolve(path, parsed=parsed, **kwargs)
            first = grouped[scope]
            if first.identity:
                identity = self._clone(first.identity, parsed)
                decisions.append(replace(first, parsed=parsed, identity=identity, from_cache=not first_in_scope or first.from_cache, cache_scope=scope))
            else:
                decisions.append(replace(first, parsed=parsed, from_cache=not first_in_scope or first.from_cache, cache_scope=scope))
        return decisions


def resolve_media_identity(path: str | os.PathLike[str] | Any, *, catalog=None, ai=None, cache=None, prefs=None,
                           config=None, ai_enabled=True, require_characters=False, enabled_sources=None, **kwargs) -> ResolutionDecision:
    resolver = HybridMediaResolver(catalog=catalog, ai=ai, cache=cache, prefs=prefs, config=config,
                                   ai_enabled=ai_enabled, require_characters=require_characters, enabled_sources=enabled_sources)
    return resolver.resolve(path, **kwargs)


def resolve_batch(paths: Iterable[str | os.PathLike[str]], *, catalog=None, ai=None, cache=None, prefs=None,
                  config=None, ai_enabled=True, require_characters=False, enabled_sources=None, **kwargs) -> list[ResolutionDecision]:
    resolver = HybridMediaResolver(catalog=catalog, ai=ai, cache=cache, prefs=prefs, config=config,
                                   ai_enabled=ai_enabled, require_characters=require_characters, enabled_sources=enabled_sources)
    return resolver.resolve_batch(paths, **kwargs)


# Backward-friendly names for callers that only need a boolean decision.
evaluate_identification_confidence = decide_confirmation
should_pause_and_ask = needs_user_confirmation

__all__ = ["VerifiedMediaIdentity", "CatalogCharacter", "CatalogRecord", "CatalogVerification", "ResolutionDecision",
           "CatalogGateway", "MediaSelectionCache", "HybridMediaResolver", "normalize_catalog_record",
           "merge_catalog_records", "verify_catalog_candidate", "collect_main_characters", "build_verified_identity",
           "decide_confirmation", "needs_user_confirmation", "evaluate_identification_confidence", "should_pause_and_ask",
           "scope_key", "resolve_media_identity", "resolve_batch", "DEFAULT_ENABLED_SOURCES"]
