"""Isolated multi-source lore gathering and selectable prompt-context bundles.

This module deliberately does not depend on the production glossary builder or
MediaWiki client. Network access is best-effort; each source fails independently.
Only public, keyless endpoints are used (MediaWiki, AniList and Jikan).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from hashlib import sha1
from html import unescape
from html.parser import HTMLParser
import re
import threading
import time
import unicodedata
from typing import Any, Iterable
from urllib.parse import unquote, urlparse

import requests


_CATEGORY_VALUES = {"character", "location", "term", "faction", "episode_note", "honorific_rule"}
_GENDER_VALUES = {"male", "female", "neutral", "unknown"}
_ROLE_VALUES = {"main", "supporting", "minor", ""}
_HEADERS = {"User-Agent": "NEXUS-Panel-LoreContext/1.0 (public API client)"}
_NOISE_RE = re.compile(
    r"^(?:category:|list of\b|gallery\b|merchandise\b|media\b|images?\b|"
    r"file:|template:|user:|talk:|portal:|recent changes\b|special:|"
    r"copyright\b|staff\b|credits\b|trivia\b|navigation\b|main page\b)", re.I
)
_WIKIPEDIA_NOISE_RE = re.compile(
    r"^(?:18|19|20)\d{2}(?:\b|['’])|\b(?:listesi|list of|lists of|video oyunları listesi)\b|"
    r"\b(?:video oyunları|video games)\s*(?:listesi|list|by year)|"
    r"\b(?:playstation|xbox|nintendo|game boy|wii|switch)\s*\d*\b.*\b(?:oyunları|games)\b|"
    r"\b(?:oyunları|games)\s*(?:listesi|list)\b", re.I
)
_WIKIPEDIA_PERSON_CATEGORY_RE = re.compile(
    r"\b(?:voice actors?|seslendirmenler|actors?|actress(?:es)?|people|living people|"
    r" doğumlular|ölenler|births|deaths)\b", re.I
)
_HTML_RE = re.compile(r"<[^>]*>")
_REF_RE = re.compile(r"<ref\b[^>]*>.*?</ref\s*>|<ref\b[^>]*/\s*>", re.I | re.S)
_TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")
_WIKI_LINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
_CITATION_RE = re.compile(r"\[(?:\d+|citation needed|note\s+\d+)\]", re.I)
_SPACE_RE = re.compile(r"\s+")
_REQUEST_CONTEXT = threading.local()


def clean_wiki_text(value: Any, *, limit: int = 600) -> str:
    """Return compact plain text from common HTML/MediaWiki markup."""
    if value is None:
        return ""
    text = unescape(str(value))
    text = _REF_RE.sub(" ", text)
    # Nested templates are removed from the inside out, with a bounded loop.
    for _ in range(8):
        cleaned = _TEMPLATE_RE.sub(" ", text)
        if cleaned == text:
            break
        text = cleaned
    text = _WIKI_LINK_RE.sub(lambda m: m.group(1).split("|")[-1].split("#", 1)[0], text)
    text = re.sub(r"\[https?://[^\s\]]+(?:\s+([^\]]+))?\]", lambda m: m.group(1) or " ", text)
    text = _HTML_RE.sub(" ", text)
    text = _CITATION_RE.sub(" ", text)
    text = re.sub(r"'''?", "", text)
    text = text.replace("&nbsp;", " ")
    text = _SPACE_RE.sub(" ", text).strip(" \t\r\n|;,-")
    return text[:max(0, limit)].rstrip()


def _norm(value: str) -> str:
    # Keep Unicode letters and digits: Japanese, Cyrillic, Arabic and other
    # non-Latin names must remain distinct and match synopsis mentions too.
    value = unicodedata.normalize("NFKD", value or "").casefold()
    value = "".join(c for c in value if not unicodedata.combining(c))
    return _SPACE_RE.sub(" ", "".join(c if c.isalnum() else " " for c in value)).strip()


def _stable_id(category: str, name: str) -> str:
    digest = sha1(f"{category}\0{_norm(name)}".encode("utf-8")).hexdigest()[:12]
    return f"{category}-{digest}"


def _gender(value: Any) -> str:
    text = str(value or "").strip().casefold()
    if text in {"male", "man", "boy", "m"}:
        return "male"
    if text in {"female", "woman", "girl", "f"}:
        return "female"
    if text in {"non-binary", "nonbinary", "non binary", "other", "agender", "genderfluid"}:
        return "neutral"
    return "unknown"


def _role(value: Any) -> str:
    text = str(value or "").strip().casefold()
    if text in {"main", "main character", "protagonist"}:
        return "main"
    if text in {"supporting", "supporting character", "secondary"}:
        return "supporting"
    if text in {"minor", "background", "cameo"}:
        return "minor"
    return ""


def _slug(value: str) -> str:
    value = unicodedata.normalize("NFKD", value)
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"[^A-Za-z0-9]+", "-", value).strip("-").lower()
    return re.sub(r"-+", "-", value)[:70]


def _slug_title_stems(title: str) -> list[str]:
    """Peel common sequel/season subtitles, preserving most-specific first."""
    stems = []
    current = clean_wiki_text(title, limit=250)
    patterns = (
        r"\s+(?:season\s*\d+|s\s*\d+|part\s*\d+|final\s+season)$",
        r"\s+(?:ii|iii|iv|v|vi|vii|viii|ix|x|\d{1,2})$",
        r"\s*[:：]\s*[^:：]+$",
        r"\s+[–—]\s+[^–—]+$",
    )
    for _ in range(5):
        slug = _slug(current)
        if slug and slug not in stems:
            stems.append(slug)
        shortened = current
        for pattern in patterns:
            candidate = re.sub(pattern, "", current, flags=re.I).strip()
            if candidate and candidate != current:
                shortened = candidate
                break
        if shortened == current:
            break
        current = shortened
    return stems


def _page_is_noise(title: str) -> bool:
    clean = clean_wiki_text(title, limit=150)
    return not clean or bool(_NOISE_RE.search(clean)) or len(clean) > 100


def _wikipedia_noise_title(title: str) -> bool:
    clean = clean_wiki_text(title, limit=180)
    return not clean or bool(_WIKIPEDIA_NOISE_RE.search(clean)) or _page_is_noise(clean)


def _wikipedia_noise_categories(categories: Iterable[str]) -> bool:
    joined = " ".join(clean_wiki_text(value, limit=150) for value in categories)
    return bool(_WIKIPEDIA_PERSON_CATEGORY_RE.search(joined))


def _category_for_page(title: str, categories: Iterable[str], description: str,
                       episode: int | None = None) -> str:
    text = " ".join([title, *categories]).casefold()
    title_low = title.casefold()
    if episode is not None and re.search(rf"\b(?:episode|chapter|season\s*\d+\s*episode)\s*{episode}\b", title_low):
        return "episode_note"
    text = re.sub(r"\bcategory\s*:\s*", "", text)
    if re.search(r"\b(characters?|cast|protagonists?|antagonists?|voice actors?)\b", text):
        return "character"
    if re.search(r"\b(locations?|places?|cities|countries|regions?|islands?|villages?|settings?)\b", text):
        return "location"
    if re.search(r"\b(organizations?|organisations?|factions?|clans?|guilds?|families|groups?|teams?|armies|kingdoms?)\b", text):
        return "faction"
    if re.search(r"\b(techniques?|abilities|skills?|weapons?|items?|magic|spells?|terms?|glossary|powers?)\b", text):
        return "term"
    episode_title = re.match(r"^(?:episode|season|chapter)\s*(\d+)\b", title_low)
    if episode_title:
        return "episode_note" if episode is None or int(episode_title.group(1)) == episode else "term"
    if episode is not None and description and re.search(
            rf"\b(?:episode|chapter)\s*{episode}\b", description, re.I):
        return "episode_note"
    return "term"


class _WikiSectionParser(HTMLParser):
    """Small, tolerant extractor for headings and list entries in parse HTML."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.heading = ""
        self._heading_depth = 0
        self._heading_buffer: list[str] = []
        self._li_depth = 0
        self._li_buffer: list[str] = []
        self._tr_depth = 0
        self._tr_buffer: list[str] = []
        self.entries: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("h2", "h3", "h4"):
            self._heading_depth = 1
            self._heading_buffer = []
        elif self._heading_depth and tag in ("h2", "h3", "h4"):
            self._heading_depth += 1
        if tag == "li":
            if self._li_depth == 0:
                self._li_buffer = []
            self._li_depth += 1
        if tag == "tr":
            self._tr_depth = 1
            self._tr_buffer = []
        elif tag in ("td", "th") and self._tr_depth:
            self._tr_buffer.append(" \t ")

    def handle_endtag(self, tag):
        if tag == "tr" and self._tr_depth:
            text = clean_wiki_text(" ".join(self._tr_buffer), limit=600)
            if text:
                self.entries.append((self.heading, text))
            self._tr_depth = 0
        if tag == "li" and self._li_depth:
            self._li_depth -= 1
            if self._li_depth == 0:
                text = clean_wiki_text(" ".join(self._li_buffer), limit=600)
                if text:
                    self.entries.append((self.heading, text))
        if tag in ("h2", "h3", "h4") and self._heading_depth:
            self._heading_depth -= 1
            if not self._heading_depth:
                self.heading = clean_wiki_text(" ".join(self._heading_buffer), limit=120)

    def handle_data(self, data):
        if self._heading_depth:
            self._heading_buffer.append(data)
        if self._li_depth:
            self._li_buffer.append(data)
        if self._tr_depth:
            self._tr_buffer.append(data)


def _parse_list_item(text: str) -> tuple[str, str]:
    for delimiter in ("\t", " — ", " – ", " - ", ": "):
        if delimiter in text:
            name, description = text.split(delimiter, 1)
            if len(name.strip()) <= 90:
                return name.strip(), description.strip()
    return text.strip(), ""


@dataclass
class SelectableContextItem:
    item_id: str
    category: str
    source_name: str
    native_name: str = ""
    suggested_tr: str = ""
    gender: str = "unknown"
    role: str = ""
    description: str = ""
    source: str = ""
    selected_by_default: bool = False
    confidence: float = 0.0

    def __post_init__(self) -> None:
        if self.category not in _CATEGORY_VALUES:
            raise ValueError(f"Unsupported context category: {self.category}")
        if self.gender not in _GENDER_VALUES:
            self.gender = _gender(self.gender)
        if self.role not in _ROLE_VALUES:
            self.role = _role(self.role)
        self.confidence = max(0.0, min(1.0, float(self.confidence or 0.0)))
        for field_name in ("source_name", "native_name", "suggested_tr", "description", "source"):
            setattr(self, field_name, clean_wiki_text(getattr(self, field_name), limit=800))


def _context_part(value: str, count: int = 120) -> str:
    value = clean_wiki_text(value, limit=count)
    return value.replace("\n", " ")


@dataclass
class SelectableContextBundle:
    series_title: str
    season: int | None = None
    episode: int | None = None
    media_type: str = "unknown"
    sources_used: list[str] = field(default_factory=list)
    episode_synopsis: str = ""
    items: list[SelectableContextItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "series_title": self.series_title,
            "season": self.season,
            "episode": self.episode,
            "media_type": self.media_type,
            "sources_used": list(self.sources_used),
            "episode_synopsis": self.episode_synopsis,
            "items": [asdict(item) for item in self.items],
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SelectableContextBundle":
        if not isinstance(data, dict):
            raise TypeError("Bundle data must be a mapping")
        items = []
        for raw in data.get("items", []):
            if isinstance(raw, dict):
                fields = {key: raw[key] for key in SelectableContextItem.__dataclass_fields__ if key in raw}
                items.append(SelectableContextItem(**fields))
        return cls(
            series_title=clean_wiki_text(data.get("series_title", ""), limit=250),
            season=data.get("season"), episode=data.get("episode"),
            media_type=clean_wiki_text(data.get("media_type", "unknown"), limit=40) or "unknown",
            sources_used=list(dict.fromkeys(str(x) for x in data.get("sources_used", []) if x)),
            episode_synopsis=clean_wiki_text(data.get("episode_synopsis", ""), limit=1500),
            items=items,
            warnings=[clean_wiki_text(x, limit=240) for x in data.get("warnings", []) if x],
        )

    def render_prompt_context(self, selected_item_ids: set[str] | None = None,
                              max_chars: int = 2500) -> str:
        """Render chosen/default items with a hard character budget."""
        budget = max(0, int(max_chars))
        if not budget:
            return ""
        title = _context_part(self.series_title, 100)
        header = f"Lore context: {title}"
        if self.season is not None or self.episode is not None:
            header += f" S{self.season if self.season is not None else '?'}E{self.episode if self.episode is not None else '?'}"
        lines = [header]
        chosen = [item for item in self.items if (
            item.item_id in selected_item_ids if selected_item_ids is not None else item.selected_by_default
        )]
        episode_notes = [item for item in self.items if item.category == "episode_note"]
        include_synopsis = (not episode_notes or any(item in chosen for item in episode_notes))
        if self.episode_synopsis and include_synopsis:
            lines.append("Episode: " + _context_part(self.episode_synopsis, 500))
        category_order = {name: index for index, name in enumerate(
            ("character", "honorific_rule", "term", "faction", "location", "episode_note"))}
        chosen.sort(key=lambda item: (category_order.get(item.category, 99), not item.selected_by_default,
                                      -item.confidence, _norm(item.source_name), item.item_id))
        for item in chosen:
            name = _context_part(item.source_name or item.native_name, 90)
            if item.suggested_tr and _norm(item.suggested_tr) != _norm(name):
                name += " → " + _context_part(item.suggested_tr, 60)
            if item.native_name and _norm(item.native_name) not in {_norm(item.source_name), _norm(item.suggested_tr)}:
                name += f" [{_context_part(item.native_name, 50)}]"
            attrs = []
            if item.gender != "unknown":
                attrs.append(item.gender)
            if item.role:
                attrs.append(item.role)
            line = f"- {item.category}: {name}"
            if attrs:
                line += " (" + ", ".join(attrs) + ")"
            if item.description:
                line += " — " + _context_part(item.description, 180)
            lines.append(line)
        output = "\n".join(lines)
        if len(output) <= budget:
            return output
        # Prefer keeping the header and synopsis, then complete item lines only.
        fixed = [lines[0]]
        if len(lines) > 1 and lines[1].startswith("Episode:"):
            fixed.append(lines[1])
        prefix = "\n".join(fixed)
        if len(prefix) > budget:
            return prefix[:budget].rstrip()
        kept = prefix
        for line in lines[len(fixed):]:
            candidate = kept + "\n" + line
            if len(candidate) > budget:
                break
            kept = candidate
        return kept


def _item(category: str, name: str, source: str, *, native: str = "", suggested_tr: str = "",
          gender: str = "unknown", role: str = "", description: str = "", confidence: float = 0.5,
          selected: bool = False) -> SelectableContextItem | None:
    name = clean_wiki_text(name, limit=180)
    if not name or _page_is_noise(name):
        return None
    return SelectableContextItem(
        item_id=_stable_id(category, name), category=category, source_name=name,
        native_name=native, suggested_tr=suggested_tr, gender=gender, role=role,
        description=description, source=source, confidence=confidence,
        selected_by_default=selected,
    )


def _response_json(response: Any) -> dict[str, Any]:
    if getattr(response, "status_code", 200) != 200:
        raise RuntimeError(f"http_{getattr(response, 'status_code', 'error')}")
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("invalid_json_shape")
    if data.get("error"):
        raise ValueError("api_error")
    return data


def _request_timeout(timeout: float) -> float:
    deadline = getattr(_REQUEST_CONTEXT, "deadline", None)
    if deadline is None:
        return min(5.5, max(0.1, float(timeout)))
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise requests.Timeout("source deadline exceeded")
    return min(5.5, max(0.1, float(timeout)), remaining)


def _get_json(url: str, params: dict[str, Any], timeout: float) -> dict[str, Any]:
    response = requests.get(url, params=params, headers=_HEADERS,
                            timeout=_request_timeout(timeout))
    return _response_json(response)


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    headers = {**_HEADERS, "Accept": "application/json", "Content-Type": "application/json"}
    response = requests.post(url, json=payload, headers=headers,
                             timeout=_request_timeout(timeout))
    return _response_json(response)


def _wiki_endpoints(source: str, title: str, external_ids: dict[str, Any] | None) -> list[str]:
    ext = external_ids or {}
    aliases = []
    source_keys = {
        "wiki_gg": ("wiki_gg_slug", "wiki_gg"),
        "miraheze": ("miraheze_slug", "miraheze"),
        "fandom": ("fandom_slug", "fandom"),
    }
    for key in source_keys.get(source, ()):
        value = ext.get(key)
        if isinstance(value, str) and value:
            host = urlparse(value if "://" in value else "https://" + value).hostname or ""
            if source == "wiki_gg" and host.endswith(".wiki.gg"):
                aliases.append(host[:-8])
            elif source == "miraheze" and host.endswith(".miraheze.org"):
                aliases.append(host[:-13])
            elif source == "fandom" and host.endswith(".fandom.com"):
                aliases.append(host[:-11])
            elif re.fullmatch(r"[A-Za-z0-9_-]{2,70}", value):
                aliases.append(value)
    for stem in _slug_title_stems(title):
        aliases.extend((stem, stem.replace("-", "")))
    seen = set()
    out = []
    for alias in aliases:
        alias = alias.strip().lower()
        if not re.fullmatch(r"[a-z0-9_-]{2,70}", alias) or alias in seen:
            continue
        seen.add(alias)
        if source == "wiki_gg":
            out.append(f"https://{alias}.wiki.gg/api.php")
        elif source == "miraheze":
            out.append(f"https://{alias}.miraheze.org/w/api.php")
        else:
            out.append(f"https://{alias}.fandom.com/api.php")
    return out[:12]


def _wiki_collect(endpoint: str, source: str, series_title: str, episode: int | None,
                  timeout: float) -> tuple[list[SelectableContextItem], str]:
    params = {"action": "query", "list": "search", "srsearch": series_title,
              "srnamespace": 0, "srlimit": 35, "format": "json", "utf8": 1}
    data = _get_json(endpoint, params, timeout)
    search = data.get("query", {}).get("search", [])
    titles = [clean_wiki_text(row.get("title", ""), limit=180) for row in search if isinstance(row, dict)]
    titles = list(dict.fromkeys(title for title in titles if title and not _page_is_noise(title)))[:30]
    if not titles:
        return [], ""
    detail_params = {"action": "query", "prop": "extracts|categories", "exintro": 1,
                     "explaintext": 1, "cllimit": "max", "titles": "|".join(titles),
                     "format": "json", "utf8": 1}
    detail_data = _get_json(endpoint, detail_params, timeout)
    pages = detail_data.get("query", {}).get("pages", {})
    values = pages.values() if isinstance(pages, dict) else pages if isinstance(pages, list) else []
    items = []
    synopsis = ""
    source_label = {"wiki_gg": "wiki.gg", "miraheze": "miraheze", "fandom": "fandom"}.get(source, source)
    parsed_entries: list[tuple[str, str]] = []
    # Parse a few promising pages as well as querying extracts/categories. This
    # exposes structured Character/Locations/Techniques sections without
    # scraping a full wiki or trusting its HTML as prompt content.
    for page_title in titles[:3]:
        try:
            parsed = _get_json(endpoint, {"action": "parse", "page": page_title,
                                          "prop": "text", "format": "json", "utf8": 1}, timeout)
            html = parsed.get("parse", {}).get("text", "")
            if isinstance(html, dict):
                html = html.get("*", "")
            parser = _WikiSectionParser()
            parser.feed(str(html))
            parsed_entries.extend(parser.entries)
        except Exception:
            continue
    for page in values:
        if not isinstance(page, dict):
            continue
        title = clean_wiki_text(page.get("title", ""), limit=180)
        if not title or _page_is_noise(title):
            continue
        cats = [c.get("title", "") for c in page.get("categories", []) if isinstance(c, dict)]
        extract = clean_wiki_text(page.get("extract", ""), limit=600)
        category = _category_for_page(title, cats, extract, episode)
        confidence = 0.79 if cats else 0.62
        item = _item(category, title, source_label, description=extract, confidence=confidence,
                     selected=category == "episode_note")
        if item:
            items.append(item)
        if category == "episode_note" and extract and not synopsis:
            synopsis = extract
    for heading, entry in parsed_entries:
        if _WIKIPEDIA_PERSON_CATEGORY_RE.search(heading):
            continue
        category = _category_for_page(heading, [], entry, episode)
        if category == "term" and not re.search(r"\b(techniques?|abilities|skills?|weapons?|items?|magic|spells?|powers?)\b", heading, re.I):
            continue
        name, description = _parse_list_item(entry)
        item = _item(category, name, source_label, description=description,
                     confidence=0.77, selected=category == "episode_note")
        if item:
            items.append(item)
    return items, synopsis


def _mediawiki_source(source: str, title: str, external_ids: dict[str, Any] | None,
                      episode: int | None, timeout: float) -> tuple[list[SelectableContextItem], str]:
    warnings = []
    reachable = False
    for endpoint in _wiki_endpoints(source, title, external_ids):
        try:
            items, synopsis = _wiki_collect(endpoint, source, title, episode, timeout)
            reachable = True
            if items or synopsis:
                return items, synopsis
        except Exception as exc:
            warnings.append(_error_note(source, exc))
            # Keep testing the other deterministic slug candidates after 404/403.
    if warnings and not reachable:
        raise RuntimeError(warnings[-1])
    return [], ""


def _error_note(source: str, exc: Exception) -> str:
    text = str(exc).casefold()
    if "timeout" in text or isinstance(exc, requests.Timeout):
        kind = "timeout"
    elif "429" in text:
        kind = "rate limited (429)"
    elif "403" in text:
        kind = "forbidden (403)"
    elif "404" in text:
        kind = "not found (404)"
    else:
        kind = "unavailable or malformed response"
    label = {"wiki_gg": "wiki.gg"}.get(source, source)
    return f"{label}: {kind}; skipped"


_ANILIST_QUERY = """query ($id: Int, $search: String) {
  Media(id: $id, search: $search, type: ANIME) {
    id title { romaji english native } description(asHtml: false)
    characters(sort: [ROLE, RELEVANCE], page: 1, perPage: 25) {
      edges {
        role
        voiceActors(language: JAPANESE) { name { full } }
        node { id name { full native } gender description(asHtml: false) }
      }
    }
  }
}"""


def _anilist_collect(title: str, timeout: float,
                     external_ids: dict[str, Any] | None = None) -> tuple[list[SelectableContextItem], str]:
    raw_id = _requested_external_id(external_ids, "anilist_id", "anilist")
    if isinstance(raw_id, dict):
        raw_id = raw_id.get("id")
    try:
        anilist_id = int(raw_id) if raw_id not in (None, "") else None
        if anilist_id is not None and anilist_id <= 0:
            anilist_id = None
    except (TypeError, ValueError):
        anilist_id = None
    data = _post_json("https://graphql.anilist.co", {"query": _ANILIST_QUERY,
                       "variables": {"id": anilist_id, "search": None if anilist_id else title}}, timeout)
    if data.get("errors"):
        raise ValueError("graphql_api_error")
    media = data.get("data", {}).get("Media")
    if not isinstance(media, dict):
        return [], ""
    out = []
    for edge in media.get("characters", {}).get("edges", []):
        if not isinstance(edge, dict) or not isinstance(edge.get("node"), dict):
            continue
        node = edge["node"]
        name = node.get("name") or {}
        full = name.get("full") or name.get("native") or ""
        native = name.get("native") or ""
        description = clean_wiki_text(node.get("description", ""), limit=420)
        voices = [v.get("name", {}).get("full", "") for v in edge.get("voiceActors", [])
                  if isinstance(v, dict) and isinstance(v.get("name"), dict)]
        if voices:
            voice_line = "Voice: " + ", ".join(v for v in voices if v)
            description = (description + " " + voice_line).strip()
        role = _role(edge.get("role"))
        item = _item("character", full, "anilist", native=native, gender=_gender(node.get("gender")),
                     role=role, description=description,
                     confidence=0.94 if role == "main" else 0.86,
                     selected=role == "main")
        if item:
            out.append(item)
    return out, ""


def _mal_id(external_ids: dict[str, Any] | None) -> int | None:
    ext = external_ids or {}
    value = ext.get("mal_id", ext.get("jikan_id", ext.get("myanimelist")))
    if isinstance(value, dict):
        value = value.get("id")
    try:
        parsed = int(value)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _jikan_collect(title: str, external_ids: dict[str, Any] | None, episode: int | None,
                   timeout: float) -> tuple[list[SelectableContextItem], str]:
    anime_id = _mal_id(external_ids)
    if anime_id is None:
        found = _get_json("https://api.jikan.moe/v4/anime", {"q": title, "limit": 1}, timeout)
        rows = found.get("data", [])
        if not rows or not isinstance(rows[0], dict):
            return [], ""
        try:
            anime_id = int(rows[0].get("mal_id"))
        except (TypeError, ValueError):
            return [], ""
    chars = _get_json(f"https://api.jikan.moe/v4/anime/{anime_id}/characters", {}, timeout)
    out = []
    for row in chars.get("data", []):
        if not isinstance(row, dict):
            continue
        character = row.get("character") or {}
        name = character.get("name", "")
        native = character.get("name_kanji", "") or ""
        about = clean_wiki_text(character.get("about", ""), limit=400)
        voices = [v.get("person", {}).get("name", "") for v in row.get("voice_actors", [])
                  if isinstance(v, dict) and isinstance(v.get("person"), dict)]
        if voices:
            about = (about + " Voice: " + ", ".join(x for x in voices if x)).strip()
        role = _role(row.get("role"))
        item = _item("character", name, "jikan", native=native,
                     gender=_gender(character.get("gender")), role=role,
                     description=about, confidence=0.79 if role == "main" else 0.70,
                     selected=role == "main")
        if item:
            out.append(item)
    synopsis = ""
    if episode is not None:
        ep_data = _get_json(f"https://api.jikan.moe/v4/anime/{anime_id}/episodes/{episode}", {}, timeout)
        ep = ep_data.get("data", {})
        if isinstance(ep, dict):
            synopsis = clean_wiki_text(ep.get("synopsis", ""), limit=900)
            if synopsis:
                note = _item("episode_note", f"Episode {episode}", "jikan", description=synopsis,
                             confidence=0.81, selected=True)
                if note:
                    out.append(note)
    return out, synopsis


def _wikipedia_collect(language: str, title: str, season: int | None, episode: int | None,
                       timeout: float) -> tuple[list[SelectableContextItem], str]:
    """Fetch EN articles; TR rows are resolved only through exact langlinks.

    The Turkish Wikipedia free-text search is intentionally not used: it tends
    to return broad year/game lists and unrelated voice-actor biographies.
    """
    source = f"wikipedia_{language}"
    en_api = "https://en.wikipedia.org/w/api.php"
    tr_api = "https://tr.wikipedia.org/w/api.php"
    query = title
    if episode is not None:
        query += f" episode {episode}"
        if season is not None:
            query += f" season {season}"
    search = _get_json(en_api, {"action": "query", "list": "search", "srsearch": query,
                                "srnamespace": 0, "srlimit": 8, "format": "json", "utf8": 1}, timeout)
    rows = search.get("query", {}).get("search", [])
    titles = [clean_wiki_text(row.get("title", ""), limit=180) for row in rows
              if isinstance(row, dict) and not _page_is_noise(row.get("title", ""))
              and not _wikipedia_noise_title(row.get("title", ""))]
    if not titles:
        return [], ""
    en_detail = _get_json(en_api, {"action": "query", "prop": "extracts|langlinks|categories",
                                   "exintro": 1, "explaintext": 1, "lllang": "tr", "lllimit": 1,
                                   "cllimit": "max", "titles": "|".join(titles[:8]),
                                   "format": "json", "utf8": 1}, timeout)
    en_pages = en_detail.get("query", {}).get("pages", {})
    en_values = list(en_pages.values()) if isinstance(en_pages, dict) else en_pages if isinstance(en_pages, list) else []

    if language == "tr":
        # Resolve only direct English -> Turkish interwiki targets. Never add a
        # Turkish free-search result that has no exact paired English article.
        tr_to_en: dict[str, str] = {}
        tr_titles = []
        for page in en_values:
            if not isinstance(page, dict):
                continue
            en_name = clean_wiki_text(page.get("title", ""), limit=180)
            for link in page.get("langlinks", []):
                if isinstance(link, dict) and link.get("lang") == "tr":
                    tr_name = clean_wiki_text(link.get("*", link.get("title", "")), limit=180)
                    if tr_name and not _page_is_noise(tr_name) and not _wikipedia_noise_title(tr_name):
                        tr_titles.append(tr_name)
                        tr_to_en[_norm(tr_name)] = en_name
                    break
        tr_titles = list(dict.fromkeys(tr_titles))[:8]
        if not tr_titles:
            return [], ""
        localized = _get_json(tr_api, {"action": "query", "prop": "extracts|categories",
                                       "exintro": 1, "explaintext": 1, "cllimit": "max",
                                       "titles": "|".join(tr_titles), "format": "json", "utf8": 1}, timeout)
        localized_pages = localized.get("query", {}).get("pages", {})
        values = localized_pages.values() if isinstance(localized_pages, dict) else localized_pages if isinstance(localized_pages, list) else []
        api = tr_api
    else:
        values = en_values
        api = en_api

    out = []
    synopsis = ""
    for page in values:
        if not isinstance(page, dict):
            continue
        page_name = clean_wiki_text(page.get("title", ""), limit=180)
        if not page_name or _page_is_noise(page_name) or _wikipedia_noise_title(page_name):
            continue
        english_name = tr_to_en.get(_norm(page_name), page_name) if language == "tr" else page_name
        cats = [c.get("title", "") for c in page.get("categories", []) if isinstance(c, dict)]
        if _wikipedia_noise_categories(cats):
            continue
        extract = clean_wiki_text(page.get("extract", ""), limit=800)
        category = _category_for_page(english_name, cats, extract, episode)
        if language == "tr":
            suggested_tr = page_name
        else:
            suggested_tr = ""
            for link in page.get("langlinks", []):
                if isinstance(link, dict) and link.get("lang") == "tr":
                    suggested_tr = clean_wiki_text(link.get("*", link.get("title", "")), limit=180)
                    break
        if not synopsis and extract and (category == "episode_note" or
                                         (episode is None and _norm(english_name) == _norm(title))):
            synopsis = extract
        item = _item(category, english_name, source, suggested_tr=suggested_tr,
                     description=extract, confidence=0.82 if cats else 0.76,
                     selected=category == "episode_note")
        if item:
            out.append(item)

    # Pull only the already matched article pages' sections; this gives clean
    # character/cast lists without turning unrelated search results into terms.
    parse_titles = [clean_wiki_text(page.get("title", ""), limit=180) for page in values
                    if isinstance(page, dict) and page.get("title")][:3]
    for page_title in parse_titles:
        try:
            parsed = _get_json(api, {"action": "parse", "page": page_title,
                                     "prop": "text", "format": "json", "utf8": 1}, timeout)
            html = parsed.get("parse", {}).get("text", "")
            if isinstance(html, dict):
                html = html.get("*", "")
            parser = _WikiSectionParser()
            parser.feed(str(html))
            for heading, entry in parser.entries:
                if _WIKIPEDIA_PERSON_CATEGORY_RE.search(heading):
                    continue
                category = _category_for_page(heading, [], entry, episode)
                if category == "term" and not re.search(
                        r"\\b(techniques?|abilities|skills?|weapons?|items?|magic|spells?|powers?)\\b",
                        heading, re.I):
                    continue
                name, description = _parse_list_item(entry)
                item = _item(category, name, source, description=description,
                             confidence=0.76, selected=category == "episode_note")
                if item:
                    out.append(item)
        except Exception:
            continue
    return out, synopsis


def _source_enabled(enabled_sources: dict[str, Any] | None, key: str) -> bool:
    if enabled_sources is None:
        return True
    value = enabled_sources.get(key, None)
    if value is None:
        # accept common short keys without forcing a particular UI schema
        aliases = {"wiki_gg": "wiki.gg", "wikipedia_en": "wikipedia", "wikipedia_tr": "wikipedia",
                   "anilist": "ani_list", "miraheze": "miraheze", "fandom": "fandom", "jikan": "jikan"}
        alt = aliases.get(key)
        if alt:
            value = enabled_sources.get(alt)
    return bool(value) if value is not None else False


def _merge_items(records: Iterable[SelectableContextItem]) -> list[SelectableContextItem]:
    """Merge same-name and known translated-name aliases into stable items."""
    groups: list[SelectableContextItem] = []
    aliases: list[set[str]] = []
    for incoming in sorted(records, key=lambda x: (-x.confidence, x.item_id, x.source)):
        keys = {_norm(incoming.source_name), _norm(incoming.native_name), _norm(incoming.suggested_tr)} - {""}
        match_indexes = [i for i, existing in enumerate(groups)
                         if existing.category == incoming.category and keys & aliases[i]]
        if not match_indexes:
            groups.append(incoming)
            aliases.append(keys)
            continue
        first = match_indexes[0]
        current = groups[first]
        aliases[first].update(keys)
        for idx in reversed(match_indexes[1:]):
            aliases[first].update(aliases.pop(idx))
            groups.pop(idx)
        if not current.native_name and incoming.native_name:
            current.native_name = incoming.native_name
        if not current.suggested_tr and incoming.suggested_tr:
            current.suggested_tr = incoming.suggested_tr
        if current.gender == "unknown" and incoming.gender != "unknown":
            current.gender = incoming.gender
        if not current.role or (_role(incoming.role) == "main" and current.role != "main"):
            current.role = incoming.role
        if incoming.description and len(incoming.description) > len(current.description):
            current.description = incoming.description
        current.selected_by_default = current.selected_by_default or incoming.selected_by_default
        current.confidence = max(current.confidence, incoming.confidence)
        if current.source != incoming.source and incoming.source and incoming.source not in current.source.split("+"):
            # Keep the highest-confidence source as primary; provenance across
            # the full bundle remains available through sources_used.
            pass
    # IDs are based on canonical English/source name and category, not source order.
    for item in groups:
        item.item_id = _stable_id(item.category, item.source_name or item.native_name)
    groups.sort(key=lambda x: (x.category, _norm(x.source_name), x.item_id))
    return groups


def _episode_relevance(items: list[SelectableContextItem], synopsis: str,
                       episode: int | None) -> None:
    text = _norm(synopsis)

    def is_mentioned(name: str) -> bool:
        key = _norm(name)
        if not key:
            return False
        if any(ord(char) > 127 for char in key):
            # CJK scripts commonly have no whitespace boundaries between names.
            return len(key) >= 2 and key in text
        return bool(re.search(rf"(?<!\w){re.escape(key)}(?!\w)", text))

    for item in items:
        mentioned = any(is_mentioned(name) for name in
                        (item.source_name, item.native_name, item.suggested_tr))
        if item.role == "main" or mentioned or item.category == "episode_note":
            item.selected_by_default = True


def _requested_external_id(external_ids: dict[str, Any] | None, *names: str) -> Any:
    ext = external_ids or {}
    for name in names:
        if ext.get(name) not in (None, ""):
            return ext[name]
    return None


def build_selectable_context_bundle(series_title: str, *, media_type: str = "unknown",
                                    season: int | None = None, episode: int | None = None,
                                    external_ids: dict | None = None,
                                    enabled_sources: dict | None = None,
                                    timeout: float = 5.0) -> SelectableContextBundle:
    """Fetch available lore concurrently; errors become short bundle warnings."""
    title = clean_wiki_text(series_title, limit=250)
    bundle = SelectableContextBundle(title, season, episode,
                                     clean_wiki_text(media_type, limit=40) or "unknown")
    if not title:
        bundle.warnings.append("series title is empty; no sources queried")
        return bundle
    try:
        requested_timeout = float(timeout)
    except (TypeError, ValueError):
        requested_timeout = 5.0
    request_timeout = min(5.5, max(0.1, requested_timeout))
    tasks = {}
    warnings: list[str] = []
    source_result: list[tuple[str, list[SelectableContextItem], str]] = []

    def add_task(key: str, fn):
        if _source_enabled(enabled_sources, key):
            tasks[key] = fn

    for key, src in (("wiki_gg", "wiki_gg"), ("miraheze", "miraheze"), ("fandom", "fandom")):
        add_task(key, lambda src=src: _mediawiki_source(src, title, external_ids, episode, request_timeout))
    for lang in ("en", "tr"):
        key = f"wikipedia_{lang}"
        add_task(key, lambda lang=lang: _wikipedia_collect(lang, title, season, episode, request_timeout))
    add_task("anilist", lambda: _anilist_collect(title, request_timeout, external_ids))
    add_task("jikan", lambda: _jikan_collect(title, external_ids, episode, request_timeout))

    if not tasks:
        return bundle
    def run_with_deadline(fn):
        _REQUEST_CONTEXT.deadline = time.monotonic() + request_timeout
        try:
            return fn()
        finally:
            try:
                del _REQUEST_CONTEXT.deadline
            except AttributeError:
                pass

    pool = ThreadPoolExecutor(max_workers=min(8, len(tasks)), thread_name_prefix="lore")
    futures = {pool.submit(run_with_deadline, fn): key for key, fn in tasks.items()}
    done, pending = wait(futures, timeout=request_timeout + 0.35)
    for future in done:
        key = futures[future]
        try:
            items, synopsis = future.result()
            if items or synopsis:
                source_result.append((key, items, synopsis))
        except Exception as exc:
            warnings.append(_error_note(key, exc))
    for future in pending:
        key = futures[future]
        future.cancel()
        warnings.append(f"{key}: timeout; skipped")
    # Do not let a slow API hold the caller past the aggregate deadline. Running
    # requests have their own deadline and will stop before starting another call.
    pool.shutdown(wait=False, cancel_futures=True)
    all_items = [item for _, items, _ in source_result for item in items]
    synopsis_candidates = [(key, synopsis) for key, _, synopsis in source_result if synopsis]
    # Jikan's endpoint is episode-specific; Wikipedia excerpts are the fallback.
    synopsis_rank = {"jikan": 0, "wikipedia_en": 1, "wikipedia_tr": 2}
    synopsis_candidates.sort(key=lambda pair: (synopsis_rank.get(pair[0], 3), pair[0]))
    synopsis = synopsis_candidates[0][1] if synopsis_candidates else ""
    if synopsis:
        note_name = f"Episode {episode}" if episode is not None else "Episode synopsis"
        note = _item("episode_note", note_name, synopsis_candidates[0][0],
                     description=synopsis, confidence=0.83, selected=True)
        if note:
            all_items.append(note)
    merged = _merge_items(all_items)
    _episode_relevance(merged, synopsis, episode)
    # Sort for UI determinism and episode focus.
    merged.sort(key=lambda item: (not item.selected_by_default,
                                  {"character": 0, "honorific_rule": 1, "term": 2,
                                   "faction": 3, "location": 4, "episode_note": 5}.get(item.category, 9),
                                  {"main": 0, "supporting": 1, "minor": 2, "": 3}.get(item.role, 4),
                                  -item.confidence, _norm(item.source_name), item.item_id))
    bundle.items = merged
    bundle.episode_synopsis = synopsis
    bundle.sources_used = sorted({"wiki.gg" if key == "wiki_gg" else key
                                  for key, _, _ in source_result})
    bundle.warnings = sorted(set(warnings))
    return bundle
