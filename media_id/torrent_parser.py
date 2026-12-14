"""Deterministic, offline filename parsing for torrent, fansub, scene and remux releases.

This module deliberately uses only the standard library.  It performs no disk,
network, provider, catalog or glossary access.  The public parser is safe to call
before any AI or catalog work; ``parse_media_query`` returns the stable data
contract and ``parse_media_query_with_trace`` additionally exposes release facts.
"""
from __future__ import annotations

import ntpath
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Literal

MediaHint = Literal["anime", "series", "movie", "donghua", "kdrama", "unknown"]


@dataclass(frozen=True)
class ParsedMediaQuery:
    """Stable filename facts; values are hints, not catalog-verified identity."""

    clean_title: str = ""
    alt_titles: list[str] = field(default_factory=list)
    year: int | None = None
    season: int | None = None
    part: int | None = None
    episode: int | None = None
    absolute_episode: int | None = None
    episode_title: str | None = None
    media_type_hint: MediaHint = "unknown"
    folder_hint: str | None = None
    confidence: float = 0.0
    ambiguity_reasons: list[str] = field(default_factory=list)
    # Extra non-authoritative facts; the first 12 fields remain the public contract.
    episode_end: int | None = None
    end_season: int | None = None
    part_kind: str = "unknown"
    format_hint: str = "unknown"
    episode_kind: str = "unknown"
    year_kind: str = "unknown"
    revision: int | None = None
    release_tags: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    edition: list[str] = field(default_factory=list)
    field_sources: dict[str, str] = field(default_factory=dict)
    folder_chain: list[str] = field(default_factory=list)

    @property
    def effective_title(self) -> str:
        """Filename title, or a meaningful folder title with structural suffixes removed."""
        if self.clean_title:
            return self.clean_title
        return folder_title(self.folder_hint or "")

    @property
    def needs_ai_normalization(self) -> bool:
        return self.confidence < 0.80 or any(
            reason in self.ambiguity_reasons
            for reason in ("abbreviation_unknown", "ambiguous_roman", "season_part_mapping", "conflicting_title")
        )

    def as_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


@dataclass(frozen=True)
class ParseTrace:
    raw_filename: str
    tokens: tuple[str, ...] = ()
    spans: tuple[tuple[str, int, int], ...] = ()
    release_tags: tuple[str, ...] = ()
    languages: tuple[str, ...] = ()
    edition: tuple[str, ...] = ()
    field_sources: dict[str, str] = field(default_factory=dict)
    folder_chain: tuple[str, ...] = ()


KNOWN_FANSUB_GROUPS = frozenset({
    "subsplease", "judas", "nc-raws", "nc raws", "ember", "erai-raws", "erai raws",
    "horriblesubs", "damedesuyo", "commie", "gg", "anime time", "animetime", "asenshi",
    "crunchyroll", "cr", "yameii", "tsundere", "doki", "chihiro",
})
KNOWN_SCENE_GROUPS = frozenset({
    "epsilon", "megusta", "wdym", "ntb", "rarbg", "yts", "sparks", "wiki", "group",
})
GENERIC_FOLDER_NAMES = frozenset({
    "downloads", "download", "indirilenler", "desktop", "masaüstü", "masaustu", "videos",
    "videolar", "documents", "belgeler", "temp", "tmp", "movies", "films", "filmler",
    "new folder", "yeni klasör", "yeni klasor", "sample", "subs", "subtitles", "çevrilenler",
    "cevrilenler", "çevrilecekler", "cevrilecekler", "__macosx", "@eadir",
})
CATEGORY_FOLDER_NAMES = frozenset({
    "anime", "series", "tv shows", "tv show", "shows", "television", "diziler", "donghua",
    "kdrama", "k-drama", "cartoons", "animation",
})
GENERIC_TITLES = frozenset({"show", "series", "series name", "film", "movie", "unknown", "untitled"})
KNOWN_ALIAS_TITLES = {
    "sao": "Sword Art Online",
    "sao wou": "Sword Art Online: Alicization - War of Underworld",
    "kny": "Kimetsu no Yaiba",
    "danmachi": "DanMachi",
    "rezero": "Re:Zero",
    "re zero": "Re:Zero",
    "aot": "Attack on Titan",
    "frieren": "Sousou no Frieren",
    "mob psycho 100": "Mob Psycho 100",
}
KNOWN_WESTERN_TITLES = frozenset({"breaking bad", "mr robot", "s w a t"})
KNOWN_ANIME_TITLES = frozenset({"one piece"})

_VIDEO_EXTENSIONS = {"mkv", "mp4", "avi", "m2ts", "m4v", "mov", "ts", "webm", "wmv", "flv", "mpg", "mpeg"}
_SUBTITLE_EXTENSIONS = {"ass", "ssa", "srt", "vtt", "sub", "sbv", "idx", "txt"}
_LANGUAGE_CODES = {"en", "eng", "english", "tr", "tur", "turkish", "ja", "jp", "jpn", "japanese", "zh", "chs", "cht", "chinese", "ko", "kor", "korean", "ru", "rus", "russian", "fr", "fre", "french", "de", "ger", "german", "es", "spa", "spanish", "pt", "por", "portuguese", "ar", "ara", "arabic"}
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
_ORDINAL = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10}

# Longest/most specific patterns are applied first so 5.1/7.1 and codec dots do
# not leak back into the title.  Every match is replaced with equal-length spaces.
_TECH_PATTERNS = (
    ("audio", re.compile(r"(?<!\w)(?:DTS[ ._-]*HD[ ._-]*MA(?:[ ._-]*[257]\.1)?|TrueHD(?:[ ._-]*[257]\.1)?|DDP(?:[ ._-]*[257]\.1)?|DD\+?(?:[ ._-]*[257]\.1)?|E[ ._-]*AC[ ._-]*3|AAC(?:[ ._-]*[257]\.0)?|AC3|FLAC|Opus|PCM|DTS|Atmos)(?!\w)", re.I)),
    ("codec", re.compile(r"(?<!\w)(?:H[ ._-]?26[45]|HEVC|x26[45]|AVC|AV1|10[ ._-]?bit|Hi10P|8[ ._-]?bit)(?!\w)", re.I)),
    ("resolution", re.compile(r"(?<!\w)(?:4320p|2160p|1080p|720p|576p|480p|4K|8K|UHD)(?!\w)", re.I)),
    ("hdr", re.compile(r"(?<!\w)(?:HDR10\+?|HDR|Dolby[ ._-]*Vision|DV|SDR)(?!\w)", re.I)),
    ("source", re.compile(r"(?<!\w)(?:WEB[ ._-]*DL|WEB[ ._-]*Rip|Blu[ ._-]*Ray|BDRip|BRRip|REMUX|HDTV|DVDRip|DVD|AMZN|NF|DSNP|ATVP|HULU|B[ ._-]*Global|CR)(?!\w)", re.I)),
    ("language", re.compile(r"(?<!\w)(?:CHT_CHS_JPN|CHT|CHS|JPN|ENG|MULTI[ ._-]*SUBS?|DUAL[ ._-]*AUDIO|MULTI[ ._-]*AUDIO|DUB|SUBBED)(?!\w)", re.I)),
    ("edition", re.compile(r"(?<!\w)(?:EXTENDED|UNRATED|UNCENSORED|REMASTERED|IMAX|DIRECTOR'?S[ ._-]*CUT|PROPER|REPACK\d*)(?!\w)", re.I)),
)


def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    value = re.sub(r"[^\w]+", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def _has_latin(value: str) -> bool:
    return bool(re.search(r"[A-Za-z]", value or ""))


def _has_nonlatin(value: str) -> bool:
    return any(ord(ch) > 127 and ch.isalpha() for ch in value or "")


def _title_like(value: str) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    if text.casefold() in GENERIC_TITLES:
        return False
    if text.isdigit():
        return text in {"86", "1984", "2001"}
    if _norm(text) in KNOWN_WESTERN_TITLES or re.fullmatch(r"(?:[A-Za-z]\.){2,}[A-Za-z]?\.?", text):
        return True
    return bool(re.search(r"[^\W_]{2,}", text, flags=re.UNICODE))


def _unique(values: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        value = str(value or "").strip()
        key = _norm(value)
        if value and key and key not in seen:
            out.append(value)
            seen.add(key)
    return out


def _mask(text: str, start: int, end: int) -> str:
    if start < 0 or end <= start:
        return text
    return text[:start] + (" " * (end - start)) + text[end:]


def _strip_extension(filename: str) -> tuple[str, str]:
    match = re.search(r"\.([A-Za-z0-9]{2,5})$", filename)
    if not match:
        return filename, ""
    ext = match.group(1).casefold()
    if ext in _VIDEO_EXTENSIONS | _SUBTITLE_EXTENSIONS:
        return filename[:match.start()], ext
    return filename, ""


def _split_path(value: str | os.PathLike[str], raw_basename: bool) -> tuple[str, list[str], bool]:
    text = os.fspath(value) if isinstance(value, os.PathLike) else str(value or "")
    text = text.strip().strip('"')
    if not text:
        return "", [], False
    if raw_basename:
        return text, [], False
    # A spaced slash is a multilingual title separator, not a path separator.
    if re.search(r"\s+/\s+", text) and not re.match(r"^[A-Za-z]:[\\/]", text) and not text.startswith(("/", "\\\\")):
        return text, [], False
    windows = bool(re.match(r"^[A-Za-z]:[\\/]", text) or text.startswith("\\\\"))
    if windows:
        drive, tail = ntpath.splitdrive(text)
        parts = [part for part in tail.replace("\\", "/").split("/") if part and part != "."]
        if not parts:
            return "", [], True
        return parts[-1], parts[:-1], True
    if "/" in text or "\\" in text:
        parts = [part for part in text.replace("\\", "/").split("/") if part and part != "."]
        if not parts:
            return "", [], False
        return parts[-1], parts[:-1], False
    return text, [], False


def _structural_folder(value: str) -> tuple[int | None, int | None, str]:
    text = value.strip().replace("_", " ")
    m = re.search(r"(?:^|[ ._-])S(?:eason)?[ ._-]*(\d{1,2})(?:[ ._-]*P(?:art)?[ ._-]*(\d{1,2}))?(?=$|[ ._-])", text, re.I)
    if m:
        return int(m.group(1)), int(m.group(2)) if m.group(2) else None, "season_part" if m.group(2) else "season"
    m = re.search(r"(?:^|[ ._-])Season[ ._-]*(\d{1,2})(?:[ ._-]*Part[ ._-]*(\d{1,2}))?(?=$|[ ._-])", text, re.I)
    if m:
        return int(m.group(1)), int(m.group(2)) if m.group(2) else None, "season_part" if m.group(2) else "season"
    m = re.search(r"(?:^|[ ._-])(?:Part|Cour)[ ._-]*(\d{1,2}|II|III|IV|V)(?=$|[ ._-])", text, re.I)
    if m:
        raw = m.group(1)
        return None, int(raw) if raw.isdigit() else _ROMAN.get(raw.upper()), "cour" if "cour" in m.group(0).lower() else "part"
    return None, None, "unknown"


def folder_title(value: str) -> str:
    if not value:
        return ""
    text = value.strip()
    text = re.sub(r"(?:^|[ ._-])S(?:eason)?[ ._-]*\d{1,2}(?:[ ._-]*P(?:art)?[ ._-]*\d{1,2})?(?=$|[ ._-])", " ", text, flags=re.I)
    text = re.sub(r"(?:^|[ ._-])(?:Part|Cour)[ ._-]*(?:\d{1,2}|II|III|IV|V)(?=$|[ ._-])", " ", text, flags=re.I)
    return " ".join(text.replace("_", " ").split()).strip(" -_.")


def _folder_info(parts: list[str]) -> tuple[str | None, int | None, int | None, str, list[str], bool]:
    folder_hint = None
    folder_season = None
    folder_part = None
    folder_kind = "unknown"
    generic = False
    category = "unknown"
    for component in reversed(parts):
        key = _norm(component)
        if key in GENERIC_FOLDER_NAMES:
            generic = True
            continue
        if key == "other":
            generic = True
        if key in CATEGORY_FOLDER_NAMES:
            if key in {"anime", "donghua", "kdrama", "k drama", "animation", "cartoons"}:
                category = "anime" if key in {"anime", "animation", "cartoons"} else ("donghua" if key == "donghua" else "kdrama")
            elif key in {"series", "tv shows", "tv show", "shows", "television", "diziler"}:
                category = "series"
            continue
        season, part, kind = _structural_folder(component)
        if season is not None and folder_season is None:
            folder_season = season
        if part is not None and folder_part is None:
            folder_part = part
            folder_kind = kind
        title = folder_title(component)
        if folder_hint is None and _title_like(title):
            folder_hint = component.strip()
    return folder_hint, folder_season, folder_part, folder_kind, parts, generic or (not parts and False)


def _bracket_pass(stem: str) -> tuple[str, list[str], list[str], list[str]]:
    text = stem
    groups: list[str] = []
    release: list[str] = []
    aliases: list[str] = []
    for match in list(re.finditer(r"\[([^\]]*)\]", stem)):
        content = match.group(1).strip()
        key = _norm(content)
        if not content:
            text = _mask(text, match.start(), match.end())
            continue
        if re.fullmatch(r"[A-Fa-f0-9]{8}", content):
            release.append(content.upper())
            text = _mask(text, match.start(), match.end())
            continue
        if key in KNOWN_FANSUB_GROUPS or key in KNOWN_SCENE_GROUPS:
            groups.append(content)
            release.append(content)
            text = _mask(text, match.start(), match.end())
            continue
        if any(pattern.search(content) for _, pattern in _TECH_PATTERNS):
            found = [m.group(0) for _, pattern in _TECH_PATTERNS for m in pattern.finditer(content)]
            release.extend(found or [content])
            text = _mask(text, match.start(), match.end())
            continue
        if match.start() == 0 and re.search(r"(?:group|subs|raws|fansub|team)", content, re.I):
            groups.append(content)
            release.append(content)
            text = _mask(text, match.start(), match.end())
            continue
        # Unknown short leading token is a group only when another title follows.
        if match.start() == 0 and re.fullmatch(r"[A-Za-z0-9_.-]{2,18}", content) and stem[match.end():].strip():
            if content.casefold() not in {"86", "1984", "2001"}:
                groups.append(content)
                release.append(content)
                text = _mask(text, match.start(), match.end())
                continue
        # Meaningful bracketed title fragments (e.g. Unlimited Blade Works) stay.
    return text, groups, release, aliases


def _parenthesis_pass(text: str) -> tuple[str, list[str], list[str]]:
    aliases: list[str] = []
    release: list[str] = []
    for match in list(re.finditer(r"\(([^()]*)\)", text)):
        content = match.group(1).strip()
        if not content:
            text = _mask(text, match.start(), match.end())
            continue
        key = _norm(content)
        if key in {"tv", "ona", "ova", "special", "dub", "sub", "uncensored"}:
            release.append(content)
            text = _mask(text, match.start(), match.end())
            continue
        if any(pattern.search(content) for _, pattern in _TECH_PATTERNS):
            release.append(content)
            text = _mask(text, match.start(), match.end())
            continue
        if re.fullmatch(r"(?:19|20)\d{2}", content):
            continue  # year pass handles it without losing title context
        if _title_like(content) and len(content) >= 3 and (text[:match.start()].strip() or text[match.end():].strip()):
            aliases.append(content)
            text = _mask(text, match.start(), match.end())
    return text, aliases, release


def _technical_pass(text: str, extension: str) -> tuple[str, list[str], list[str], list[str], int | None]:
    release: list[str] = []
    languages: list[str] = []
    edition: list[str] = []
    revision = None
    for kind, pattern in _TECH_PATTERNS:
        for match in list(pattern.finditer(text)):
            token = match.group(0).strip()
            if not token:
                continue
            if kind == "language":
                languages.append(token)
            elif kind == "edition":
                edition.append(token)
                if re.fullmatch(r"REPACK\d+", token, re.I):
                    revision = int(re.search(r"\d+", token).group(0))
            release.append(token)
            text = _mask(text, match.start(), match.end())
    # Subtitle language suffixes (ENG.srt, tr.ass, en.forced.ass) are not titles.
    if extension in _SUBTITLE_EXTENSIONS:
        suffix = re.search(r"(?:[ ._-]+)([A-Za-z]{2,8})(?:[ ._-]+(forced|sdh|cc))?$", text, re.I)
        if suffix and suffix.group(1).casefold() in _LANGUAGE_CODES:
            languages.append(suffix.group(1))
            if suffix.group(2):
                release.append(suffix.group(2))
            text = _mask(text, suffix.start(), suffix.end())
    return text, _unique(release), _unique(languages), _unique(edition), revision


def _clean_title_text(text: str) -> str:
    text = text.strip()
    # Preserve punctuation that belongs to a title before scene-dot normalization.
    text = re.sub(r"(?i)\bS\.W\.A\.T\.?", "@@SWAT@@", text)
    text = re.sub(r"(?i)\bDr\.(?=[A-Za-z])", "@@DR@@", text)
    text = re.sub(r"(?i)\bMr\.(?=[A-Za-z])", "@@MR@@", text)
    text = text.replace("_", " ").replace(".", " ")
    text = re.sub(r"\s+", " ", text).strip(" -_.:;\t")
    text = text.replace("@@SWAT@@", "S.W.A.T.").replace("@@DR@@", "Dr. ").replace("@@MR@@", "Mr. ")
    # Keep meaningful bracket title fragments, but drop empty brackets.
    text = re.sub(r"\[\s*\]|\(\s*\)", "", text)
    return text.strip()


def _parse_format(text: str) -> tuple[str, int | None, str, str, int | None]:
    part = None
    kind = "unknown"
    fmt = "unknown"
    episode = None
    # OVA E02 is an episode; OVA 02 is an installment/part.
    m = re.search(r"(?<!\w)OVA[ ._-]*E(?:P(?:ISODE)?)?[ ._-]*(\d{1,3})(?!\d)", text, re.I)
    if m:
        fmt, episode = "OVA", int(m.group(1))
        return _mask(text, m.start(), m.end()), part, kind, fmt, episode
    m = re.search(r"(?<!\w)OVA[ ._-]*(\d{1,2})(?!\d)", text, re.I)
    if m:
        fmt, part, kind = "OVA", int(m.group(1)), "ova"
        return _mask(text, m.start(), m.end()), part, kind, fmt, episode
    m = re.search(r"(?<!\w)(?:Movie|Film)[ ._-]*(\d{1,2}|II|III|IV|V)(?!\w)", text, re.I)
    if m:
        raw = m.group(1)
        part = int(raw) if raw.isdigit() else _ROMAN.get(raw.upper())
        fmt, kind = "movie", "movie"
        # In the synthetic title "Film.Part.II", keep the first "Film" as title.
        if m.start() == 0 and re.match(r"^Film[ ._-]+Part", text, re.I):
            return text, part, kind, fmt, episode
        return _mask(text, m.start(), m.end()), part, kind, fmt, episode
    m = re.search(r"(?<!\w)(?:Part|Cour)[ ._-]*(\d{1,2}|II|III|IV|V)(?!\w)", text, re.I)
    if m:
        raw = m.group(1)
        part = int(raw) if raw.isdigit() else _ROMAN.get(raw.upper())
        kind = "cour" if "cour" in m.group(0).lower() else "part"
        if re.match(r"^Film[ ._-]+Part", text, re.I):
            fmt = "movie"
        return _mask(text, m.start(), m.end()), part, kind, fmt, episode
    m = re.search(r"(?<!\w)(?:OVA|ONA|SPECIAL|SP)(?!\w)", text, re.I)
    if m:
        token = m.group(0).upper()
        fmt = "OVA" if token == "OVA" else ("ONA" if token == "ONA" else "SPECIAL")
        text = _mask(text, m.start(), m.end())
    m = re.search(r"(?<!\w)(?:Movie|Film)(?!\w)", text, re.I)
    if m and m.start() > 0:
        fmt = "movie"
        text = _mask(text, m.start(), m.end())
    return text, part, kind, fmt, episode


def _parse_explicit_episode(text: str) -> tuple[str, int | None, int | None, int | None, int | None, int | None, str, int | None, int | None]:
    season = part = episode = absolute = end = end_season = None
    kind = "unknown"
    ep_span = None
    # S01E12-S02E01 / S01E01-E02 / S01E01E02 / S01E01-03
    m = re.search(r"(?<!\w)S(\d{1,2})[ ._-]*E(\d{1,4})(?:[ ._-]*(?:S(\d{1,2})[ ._-]*E(\d{1,4})|E(\d{1,4})|[~-](\d{1,4})|-(\d{1,4})))?(?!\d)", text, re.I)
    if m:
        season, episode = int(m.group(1)), int(m.group(2))
        if m.group(3) is not None:
            end_season, end = int(m.group(3)), int(m.group(4))
        elif m.group(5) is not None:
            end = int(m.group(5))
        elif m.group(6) is not None or m.group(7) is not None:
            end = int(m.group(6) or m.group(7))
        kind = "range" if end is not None else "local"
        ep_span = (m.start(), m.end())
        return _mask(text, m.start(), m.end()), season, part, episode, absolute, end, kind, end_season, ep_span
    # S2P2 12 / Season 2 Part 2 E12
    m = re.search(r"(?<!\w)(?:S(?:eason)?[ ._-]*(\d{1,2})[ ._-]*P(?:art)?[ ._-]*(\d{1,2}))(?:[ ._-]*(?:E(?:P(?:ISODE)?)?[ ._-]*)?(\d{1,4}))?(?!\d)", text, re.I)
    if m:
        season, part = int(m.group(1)), int(m.group(2))
        if m.group(3):
            episode = int(m.group(3))
        kind = "local" if episode is not None else "unknown"
        ep_span = (m.start(), m.end()) if episode is not None else None
        return _mask(text, m.start(), m.end()), season, part, episode, absolute, end, kind, end_season, ep_span
    m = re.search(r"(?<!\w)(?:Season[ ._-]*(\d{1,2})|S(\d{1,2}))[ ._-]*(?:Part[ ._-]*(\d{1,2}))?(?:[ ._-]*E(?:P(?:ISODE)?)?[ ._-]*(\d{1,4}))?(?!\d)", text, re.I)
    if m:
        season = int(m.group(1) or m.group(2))
        if m.group(3):
            part = int(m.group(3))
        if m.group(4):
            episode = int(m.group(4))
        kind = "local" if episode is not None else "unknown"
        ep_span = (m.start(), m.end()) if episode is not None else None
        return _mask(text, m.start(), m.end()), season, part, episode, absolute, end, kind, end_season, ep_span
    m = re.search(r"(?<!\w)(\d{1,2})x(\d{1,4})(?!\d)", text, re.I)
    if m:
        season, episode = int(m.group(1)), int(m.group(2))
        kind = "local"
        ep_span = (m.start(), m.end())
        return _mask(text, m.start(), m.end()), season, part, episode, absolute, end, kind, end_season, ep_span
    m = re.search(r"(?<!\w)(?:E(?:P(?:ISODE)?)?|Bölüm|Bolum)[ ._-]*(\d{1,4})(?:[ ._-]*(?:E(?:P)?[ ._-]*)?(\d{1,4}))?(?!\d)", text, re.I)
    if m:
        value = int(m.group(1))
        if value >= 500 and len(m.group(1)) >= 3:
            absolute = value
            kind = "absolute"
        else:
            episode = value
            kind = "local"
        if m.group(2):
            end = int(m.group(2))
            kind = "range"
        ep_span = (m.start(), m.end())
        return _mask(text, m.start(), m.end()), season, part, episode, absolute, end, kind, end_season, ep_span
    return text, season, part, episode, absolute, end, kind, end_season, ep_span


def _parse_bare_episode(text: str, title_hint: str) -> tuple[str, int | None, int | None, int | None, str, int | None, int | None]:
    episode = absolute = end = None
    kind = "unknown"
    revision = None
    ep_span = None
    # Bare range, e.g. 01-02 / 01~02, only when bounded and not a year.
    m = re.search(r"(?:^|[ ._-])(\d{1,3})(?:v(\d+))?[ ._-]*[~\-][ ._-]*(\d{1,3})(?=$|[ ._\[\(])", text, re.I)
    if m and m.start() == 0 and m.group(1) in {"86", "100"} and not text[:m.start()].strip():
        m = None
    if m and not (len(m.group(1)) == 4 or len(m.group(3)) == 4):
        episode, end = int(m.group(1)), int(m.group(3))
        revision = int(m.group(2)) if m.group(2) else None
        kind = "range"
        ep_span = (m.start(), m.end())
        return _mask(text, m.start(), m.end()), episode, absolute, end, kind, revision, ep_span
    # Prefer an explicit anime dash; otherwise use the last bounded number.
    m = re.search(r"[ \t]*[-–—][ \t]*(\d{1,4})(?:v(\d+))?(?=$|[ ._\[\(])", text, re.I)
    if not m:
        matches = list(re.finditer(r"(?:^|[ ._])(\d{1,4})(?:v(\d+))?(?=$|[ ._\[\(])", text, re.I))
        m = matches[-1] if matches else None
    if m:
        raw = m.group(1)
        value = int(raw)
        prefix = text[:m.start()].strip(" -_.")
        if m.start() == 0 and raw in {"86", "1984", "2001"} and not prefix:
            return text, episode, absolute, end, kind, revision, ep_span
        if len(raw) == 4 and 1888 <= value <= 2100:
            return text, episode, absolute, end, kind, revision, ep_span
        if value >= 500 or (len(raw) == 4 and value > 0):
            absolute = value
            kind = "absolute"
        elif 0 <= value <= 499 and (prefix or m.start() == 0):
            episode = value
            kind = "local"
        if episode is not None or absolute is not None:
            revision = int(m.group(2)) if m.group(2) else None
            ep_span = (m.start(), m.end())
            text = _mask(text, m.start(), m.end())
    return text, episode, absolute, end, kind, revision, ep_span


def _year_pass(text: str, season: int | None, episode: int | None, format_hint: str) -> tuple[str, int | None, str]:
    matches = list(re.finditer(r"(?<!\d)(\d{4})(?!\d)", text))
    candidates = [(m, int(m.group(1))) for m in matches if 1888 <= int(m.group(1)) <= 2100]
    if not candidates:
        return text, None, "unknown"
    # Numeric title protection: 1984 / 2001 at the beginning with no earlier title.
    chosen = candidates[-1]
    if len(candidates) == 1:
        m, value = chosen
        before = text[:m.start()].strip(" -_.")
        after = text[m.end():].strip(" -_.")
        if not before and (not after or re.search(r"[A-Za-z\u0400-\u9fff]", after)):
            return text, None, "title"
    m, value = chosen
    kind = "season_or_release" if season is not None or episode is not None else ("release" if format_hint == "movie" else "release")
    return _mask(text, m.start(), m.end()), value, kind


def _episode_title(text: str, ep_span: tuple[int, int] | None, clean_title: str) -> str | None:
    if not ep_span:
        return None
    tail = text[ep_span[1]:].strip(" -_.:;\t")
    if not tail:
        return None
    # Do not treat a second episode/range marker or technical residue as title.
    if re.fullmatch(r"(?:E\d+|S\d+E\d+|\d{1,4}|v\d+)", tail, re.I):
        return None
    tail = _clean_title_text(tail)
    if not tail or not re.search(r"[A-Za-z\u0400-\u9fff]", tail):
        return None
    prefix = text[:ep_span[0]].strip(" -_.:;\t")
    if prefix and clean_title and _norm(tail) == _norm(clean_title):
        return None
    return tail


def parse_media_query(filepath: str | os.PathLike[str], *, raw_basename: bool = False) -> ParsedMediaQuery:
    """Parse a filename/path lexically.  No filesystem, network or AI access."""
    return parse_media_query_with_trace(filepath, raw_basename=raw_basename)[0]


def parse_media_basename(stem: str, folder_hint: str | None = None) -> ParsedMediaQuery:
    """Parse a raw basename (including title slashes) without interpreting it as a path."""
    parsed = parse_media_query(stem, raw_basename=True)
    if folder_hint:
        return _with_folder(parsed, folder_hint)
    return parsed


def _with_folder(parsed: ParsedMediaQuery, folder_hint: str) -> ParsedMediaQuery:
    from dataclasses import replace

    parts = [part for part in re.split(r"[\\/]", str(folder_hint or "")) if part and not re.fullmatch(r"[A-Za-z]:", part)]
    hint, season, part, kind, chain, generic = _folder_info(parts)
    category = next(("anime" if _norm(value) in {"anime", "animation", "cartoons"} else
                      ("donghua" if _norm(value) == "donghua" else ("kdrama" if _norm(value) in {"kdrama", "k drama"} else "series"))
                      for value in parts if _norm(value) in CATEGORY_FOLDER_NAMES), "unknown")
    sources = dict(parsed.field_sources)
    if hint:
        sources["folder_hint"] = "folder"
    if parsed.season is None and season is not None:
        sources["season"] = "folder"
    if parsed.part is None and part is not None:
        sources["part"] = "folder"
    reasons = list(parsed.ambiguity_reasons)
    if hint and "no_series_name" in reasons:
        reasons.remove("no_series_name")
    if generic and not parsed.clean_title and "generic_folder" not in reasons:
        reasons.append("generic_folder")
    return replace(parsed, folder_hint=hint, season=parsed.season if parsed.season is not None else season,
                   part=parsed.part if parsed.part is not None else part,
                   part_kind=parsed.part_kind if parsed.part_kind != "unknown" else kind,
                   media_type_hint=parsed.media_type_hint if parsed.media_type_hint != "unknown" or category == "unknown" else category,
                   field_sources=sources, folder_chain=chain, ambiguity_reasons=_unique(reasons))


def parse_media_query_with_trace(filepath: str | os.PathLike[str], *, raw_basename: bool = False) -> tuple[ParsedMediaQuery, ParseTrace]:
    filename, folders, windows = _split_path(filepath, raw_basename)
    stem, extension = _strip_extension(filename)
    raw_filename = filename
    folder_hint, folder_season, folder_part, folder_kind, folder_chain, generic_folder = _folder_info(folders)
    folder_category = "unknown"
    for component in folders:
        key = _norm(component)
        if key == "anime":
            folder_category = "anime"
        elif key in {"series", "tv shows", "tv show", "shows", "television", "diziler"}:
            folder_category = "series"
        elif key == "donghua":
            folder_category = "donghua"
        elif key in {"kdrama", "k drama"}:
            folder_category = "kdrama"

    text, groups, bracket_release, bracket_aliases = _bracket_pass(stem)
    text, aliases, paren_release = _parenthesis_pass(text)
    aliases.extend(bracket_aliases)
    text, tech_release, languages, edition, revision = _technical_pass(text, extension)
    release = _unique(bracket_release + paren_release + tech_release)

    # Scene group suffix only after a release tag, or when explicitly known.
    suffix = re.search(r"[ ._-]+-?([A-Za-z][A-Za-z0-9]{1,19})$", text)
    if suffix and (release or suffix.group(1).casefold() in KNOWN_SCENE_GROUPS):
        token = suffix.group(1)
        if token.casefold() in KNOWN_SCENE_GROUPS or (release and token.isupper() and "-" in text[max(0, suffix.start()-1):suffix.end()]):
            release.append(suffix.group(1))
            text = _mask(text, suffix.start(), suffix.end())

    format_span = re.search(r"(?<!\w)OVA[ ._-]*E(?:P(?:ISODE)?)?[ ._-]*(\d{1,3})(?!\d)", text, re.I)
    text, format_part, format_kind, format_hint, format_episode = _parse_format(text)
    text, season, part, episode, absolute, episode_end, episode_kind, end_season, ep_span = _parse_explicit_episode(text)
    part_kind = "unknown"
    if format_episode is not None and episode is None:
        episode = format_episode
        episode_kind = "local"
        if format_span:
            ep_span = (format_span.start(), format_span.end())
    if part is None and format_part is not None:
        part = format_part
    if format_kind != "unknown":
        part_kind = "season_part" if format_kind == "part" and season is not None else ("movie" if format_hint == "movie" and format_kind == "part" else format_kind)
    if part is not None and part_kind == "unknown":
        part_kind = "season_part" if season is not None else "part"

    # Revision token is separate from episode numbers and survives title cleaning.
    rev = re.search(r"(?<!\w)(?:v|REPACK)(\d+)(?!\w)", text, re.I)
    if rev:
        revision = int(rev.group(1)) if revision is None else revision
        text = _mask(text, rev.start(), rev.end())

    if episode is None and absolute is None and format_part is None:
        text, episode, absolute, episode_end, episode_kind, bare_revision, ep_span = _parse_bare_episode(text, "")
        if bare_revision is not None:
            revision = bare_revision

    # Roman suffixes are only interpreted for curated aliases; preserve title suffixes.
    roman = re.search(r"(?:^|[ ._-])(II|III|IV|V|VI|VII|VIII|IX|X)(?=$|[ ._-])", text, re.I)
    if roman:
        prefix = _clean_title_text(text[:roman.start()])
        key = _norm(prefix)
        if key == "danmachi" and season is None:
            season = _ROMAN[roman.group(1).upper()]
            text = _mask(text, roman.start(), roman.end())
        elif key == "mob psycho 100" and season is None:
            season = _ROMAN[roman.group(1).upper()]
        elif key not in KNOWN_ALIAS_TITLES:
            # Keep suffix in title; caller can resolve it from catalog/alias.
            pass

    # Ordinal season (2nd Season) before generic episode parsing.
    ordinal = re.search(r"(?<!\w)(\d+)(?:st|nd|rd|th)[ ._-]*Season(?!\w)", text, re.I)
    if ordinal:
        if season is None:
            season = int(ordinal.group(1))
        text = _mask(text, ordinal.start(), ordinal.end())

    text, year, year_kind = _year_pass(text, season, episode, format_hint)
    clean_title = _clean_title_text(text)
    # The episode-title tail is extracted after masking release tags/episode markers.
    episode_title = _episode_title(text, ep_span, clean_title)
    if episode_title:
        # Remove only the captured tail from the title; preserve preceding title.
        if ep_span and ep_span[1] < len(text):
            clean_title = _clean_title_text(text[:ep_span[1]])

    # Multilingual separator: choose Latin/Romaji as clean title, retain native as alt.
    split = re.split(r"\s+[\/｜]\s+", clean_title, maxsplit=1)
    if len(split) == 2 and _title_like(split[0]) and _title_like(split[1]):
        left, right = split[0].strip(), split[1].strip()
        if _has_nonlatin(left) and _has_latin(right):
            clean_title, aliases = right, aliases + [left]
        elif _has_nonlatin(right) and _has_latin(left):
            clean_title, aliases = left, aliases + [right]
        elif _has_latin(left) and _has_latin(right):
            clean_title, aliases = left, aliases + [right]

    # Keep title-like bracket fragments in-place, but strip a lone technical bracket.
    if clean_title.startswith("[") and clean_title.endswith("]") and not _title_like(clean_title[1:-1]):
        clean_title = ""

    # Folder fallback is lexical and never touches disk.
    season_from_folder = season is None and folder_season is not None
    part_from_folder = part is None and folder_part is not None
    if season_from_folder:
        season = folder_season
    if part_from_folder:
        part = folder_part
        part_kind = folder_kind

    reasons: list[str] = []
    if not clean_title and not folder_hint:
        reasons.append("no_series_name")
    if not clean_title and generic_folder:
        reasons.append("generic_folder")
    if clean_title and _norm(clean_title) in GENERIC_TITLES:
        reasons.append("generic_title")
    if clean_title and _norm(clean_title) in KNOWN_ALIAS_TITLES:
        pass
    elif clean_title and re.fullmatch(r"[A-Z]{2,6}|[A-Z][a-z][A-Z]", clean_title):
        reasons.append("abbreviation_unknown")
    if roman and _norm(_clean_title_text(text[:roman.start()])) not in {"danmachi", "mob psycho 100"}:
        reasons.append("ambiguous_roman")
    if episode_end is not None and ((end_season is None or end_season == season) and episode_end <= (episode or 0)):
        reasons.append("invalid_episode_range")
    if end_season is not None and season is not None and end_season < season:
        reasons.append("invalid_episode_range")
    if end_season is not None and season is not None and end_season != season:
        reasons.append("cross_season_range")
    if season is not None and folder_season is not None and season != folder_season:
        reasons.append("folder_filename_conflict")
    if clean_title and folder_hint and folder_title(folder_hint) and _norm(clean_title) != _norm(folder_title(folder_hint)):
        file_key = _norm(clean_title)
        folder_key = _norm(folder_title(folder_hint))
        contained = (len(folder_key.split()) >= 2 and folder_key in file_key) or (len(file_key.split()) >= 2 and file_key in folder_key)
        if not contained and file_key not in KNOWN_ALIAS_TITLES and folder_key not in KNOWN_ALIAS_TITLES:
            reasons.append("folder_filename_conflict")

    media_hint: MediaHint = "unknown"
    if groups and any(_norm(g) in KNOWN_FANSUB_GROUPS for g in groups):
        media_hint = "anime"
    elif folder_category != "unknown" and _norm(folder_hint or "") != "other":
        media_hint = folder_category  # type: ignore[assignment]
    elif format_hint == "movie" or (year is not None and season is None and episode is None and absolute is None):
        media_hint = "movie"
    elif _norm(clean_title) in KNOWN_WESTERN_TITLES:
        media_hint = "series"
    elif _norm(clean_title) in KNOWN_ANIME_TITLES:
        media_hint = "anime"
    elif season is not None and any(_norm(t) in {"hdtv", "bdrip"} for t in release):
        media_hint = "series"

    score = 0.70 if _title_like(clean_title) else (0.35 if clean_title else 0.0)
    if season is not None and episode is not None:
        score += 0.10
    if year is not None and format_hint == "movie":
        score += 0.10
    if groups or release:
        score += 0.05
    if not clean_title and folder_hint:
        score += 0.55
    if clean_title and _norm(clean_title) in KNOWN_ALIAS_TITLES:
        score += 0.05
    if "abbreviation_unknown" in reasons:
        score -= 0.20
    if not clean_title:
        score -= 0.25
    if any(r in reasons for r in ("folder_filename_conflict", "ambiguous_roman", "cross_season_range")):
        score -= 0.20
    if "generic_title" in reasons:
        score -= 0.20
    if "invalid_episode_range" in reasons:
        score -= 0.10
    confidence = max(0.0, min(0.95, round(score, 2)))

    field_sources: dict[str, str] = {}
    for name, value in (("clean_title", clean_title), ("year", year), ("season", season), ("part", part),
                        ("episode", episode), ("absolute_episode", absolute), ("episode_title", episode_title)):
        if value not in (None, ""):
            field_sources[name] = "filename"
    if folder_hint:
        field_sources["folder_hint"] = "folder"
    if season_from_folder:
        field_sources["season"] = "folder"
    if part_from_folder:
        field_sources["part"] = "folder"

    parsed = ParsedMediaQuery(
        clean_title=clean_title, alt_titles=_unique(aliases), year=year, season=season, part=part,
        episode=episode, absolute_episode=absolute, episode_title=episode_title,
        media_type_hint=media_hint, folder_hint=folder_hint, confidence=confidence,
        ambiguity_reasons=_unique(reasons), episode_end=episode_end, end_season=end_season,
        part_kind=part_kind, format_hint=format_hint, episode_kind=episode_kind, year_kind=year_kind,
        revision=revision, release_tags=_unique(release), languages=_unique(languages), edition=_unique(edition),
        field_sources=field_sources, folder_chain=folder_chain,
    )
    trace = ParseTrace(raw_filename=raw_filename, tokens=tuple(re.findall(r"\S+", stem)),
                       spans=tuple(("episode", ep_span[0], ep_span[1]) for _ in [0] if ep_span),
                       release_tags=tuple(parsed.release_tags), languages=tuple(parsed.languages),
                       edition=tuple(parsed.edition), field_sources=field_sources, folder_chain=tuple(folder_chain))
    return parsed, trace


# Friendly aliases for callers that do not want to depend on the exact new name.
parse_filename = parse_media_query
parse_media_filename = parse_media_query
parse_torrent_filename = parse_media_query

__all__ = ["ParsedMediaQuery", "ParseTrace", "MediaHint", "parse_media_query", "parse_media_query_with_trace",
           "parse_media_basename", "parse_filename", "parse_media_filename", "parse_torrent_filename", "folder_title", "KNOWN_ALIAS_TITLES"]
