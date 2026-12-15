"""
glossary/id_wiki_discovery.py
=============================
ID-çapalı wiki keşfi — SIFIR TAHMİN.

Arena AI #1'in VerifiedMediaIdentity paketindeki kesin ID'lerden:
  1. QID bulma     : haswbstatement hızlı arama (P8729/P4086/P4983/P4947/P345)
  2. Çapa çıkarma  : wbgetentities → P4073 (Fandom wiki ID), P6262 (Fandom
                     makalesi), P856 (resmi site: wiki.gg/miraheze keşfi),
                     sitelinks (enwiki/trwiki)
  3. Franchise tırmanışı: P179/P361/P144/P4969 bounded BFS
     (sezon → ana manga/LN/franchise kökü). Kök/ziyaret edilen DÜĞÜMLERDEKİ
     P4073 Fandom wiki'leri MUTLAKA adaylara eklenir.

Doğrulanmış özellik kimlikleri (bkz. rapor Bölüm 3):
  P8729 AniList anime ID · P4086 MyAnimeList anime ID · P4947 TMDB movie ID ·
  P4983 TMDB TV ID · P345 IMDb ID · P4073 Fandom wiki ID · P6262 Fandom
  article ID · P856 official website · P179 part of the series ·
  P361 part of · P144 based on · P4969 derivative work (uyarlama zinciri)

4. Düşük güvenli SON ÇARE (yalnız franchise_title verilmişse): ID'ler QID
   bulamazsa (a) wbsearchentities başlık araması ile QID → P4073/sitelinks;
   (b) hâlâ aday yoksa franchise_title'dan tireli+bitişik Fandom slug adayları
   (trust=0.50, source='slug-fallback'). Yanlış/sahte wikileri CharGate
   (H=0 mutlak ret) %100 eler. franchise_title YOKSA tahmin YAPILMAZ.

İzole modül: glossary paketinin geri kalanına bağımlı değildir; HTTP enjekte
edilebilir (offline testler sahte http ile koşar).
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Callable, Iterable, Optional

from glossary.mw_client import (
    ApiResponse, DEFAULT_TIMEOUT, MwError, WikiTarget, _default_http,
)

WD_API = "https://www.wikidata.org/w/api.php"

# ID → Wikidata property (öncelik sırası)
ID_PROPS: tuple = (
    ("anilist", "P8729"),
    ("mal", "P4086"),
    ("themoviedb", "P4983"),   # TV
    ("themoviedb", "P4947"),   # movie
    ("imdb", "P345"),
)

FRANCHISE_PROPS: tuple = ("P179", "P361", "P144", "P4969")  # part of series / part of / based on / derivative work
MAX_TRAVERSAL_DEPTH = 3
MAX_TRAVERSAL_NODES = 8


HttpGetter = Callable[..., ApiResponse]


@dataclass
class WikiCandidate:
    """Keşfedilen aday wiki — kaynak kodu güven sırasını belirler."""
    target: WikiTarget
    source: str            # wikidata-p4073 | wikidata-p856 | wikidata-sitelinks
    slug: str = ""

    @property
    def trust(self) -> float:
        return self.target.trust


@dataclass
class WikiAnchor:
    """QID çapası: wiki keşfi için tüm kanıtlar tek nesnede."""
    qid: str = ""
    franchise_qid: str = ""
    fandom_slugs: list = field(default_factory=list)      # [(slug, lang)]
    fandom_articles: list = field(default_factory=list)   # ["slug:Sayfa"]
    official_urls: list = field(default_factory=list)
    enwiki: str = ""
    trwiki: str = ""
    label: str = ""
    traversal_path: list = field(default_factory=list)    # BFS yolu (QID'ler)

    def to_dict(self) -> dict:
        return {
            "qid": self.qid, "franchise_qid": self.franchise_qid,
            "fandom_slugs": [list(t) for t in self.fandom_slugs],
            "fandom_articles": self.fandom_articles,
            "official_urls": self.official_urls,
            "enwiki": self.enwiki, "trwiki": self.trwiki,
            "label": self.label, "traversal_path": self.traversal_path,
        }


@dataclass
class DiscoveryResult:
    anchor: WikiAnchor
    candidates: list = field(default_factory=list)   # [WikiCandidate]

    def best(self) -> Optional[WikiCandidate]:
        return self.candidates[0] if self.candidates else None


# ── Yardımcılar ─────────────────────────────────────────────────────────────

def parse_fandom_id(value: str) -> tuple:
    """P4073/P6262 değerini (slug, lang) çöz: 'es.thecampione' → ('thecampione','es')."""
    value = (value or "").split(":", 1)[0]
    if "." in value:
        lang, slug = value.split(".", 1)
        if len(lang) <= 7 and lang.isalpha():
            return slug, ("" if lang == "en" else lang)
    return value, ""


def _fuzzy(a: str, b: str) -> float:
    a, b = (a or "").casefold().strip(), (b or "").casefold().strip()
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _claims_values(entity: dict, prop: str) -> list:
    """Rütbe filtresi: deprecated elenir; preferred varsa yalnızca preferred."""
    out: list = []
    for stmt in (entity.get("claims") or {}).get(prop) or []:
        if stmt.get("rank") == "deprecated":
            continue
        mainsnak = (stmt.get("mainsnak") or {})
        datavalue = mainsnak.get("datavalue") or {}
        value = datavalue.get("value")
        if isinstance(value, dict):
            value = value.get("id") or value.get("text") or ""
        if value:
            out.append(str(value))
    preferred = [
        stmt for stmt in (entity.get("claims") or {}).get(prop) or []
        if stmt.get("rank") == "preferred"
    ]
    if preferred:
        pref_vals: list = []
        for stmt in preferred:
            dv = (stmt.get("mainsnak") or {}).get("datavalue") or {}
            v = dv.get("value")
            if isinstance(v, dict):
                v = v.get("id") or v.get("text") or ""
            if v:
                pref_vals.append(str(v))
        return pref_vals
    return out


# ── 1. QID bulma (haswbstatement — SPARQL'siz tek GET) ──────────────────────

def find_qid_by_ids(ids: dict, http: Optional[HttpGetter] = None,
                    timeout: float = DEFAULT_TIMEOUT) -> Optional[str]:
    """
    ID → QID ters arama. ids: {'anilist': 2001, 'mal': 2001, 'themoviedb': 1399,
    'imdb': 'tt0123456'} — önceki prop sırasıyla ilk tutan döner.
    """
    http = http or _default_http
    for key, prop in ID_PROPS:
        raw = ids.get(key)
        if raw in (None, "", 0):
            continue
        try:
            resp = http(WD_API, params={
                "action": "query", "list": "search",
                "srsearch": f"haswbstatement:{prop}={raw}",
                "srlimit": 1, "format": "json", "formatversion": 2,
            }, timeout=timeout)
        except Exception:
            continue
        if resp.status_code != 200 or not isinstance(resp.payload, dict):
            continue
        hits = (resp.payload.get("query") or {}).get("search") or []
        if hits:
            title = hits[0].get("title", "")
            if title.startswith("Q"):
                return title
    return None


def search_qid_by_title(title: str, http: Optional[HttpGetter] = None,
                        timeout: float = DEFAULT_TIMEOUT,
                        limit: int = 5) -> list:
    """Son çare (a): wbsearchentities ile başlık araması → QID adayları.

    ID'lerden QID bulunamadığında ve franchise_title verilmişse çağrılır;
    dönen QID'ler normal akışa (P4073/sitelinks çekimi + tırmanma) girer.
    """
    http = http or _default_http
    try:
        resp = http(WD_API, params={
            "action": "wbsearchentities", "search": title,
            "language": "en", "uselang": "en", "type": "item",
            "limit": limit, "format": "json",
        }, timeout=timeout)
    except Exception:
        return []
    if resp.status_code != 200 or not isinstance(resp.payload, dict):
        return []
    out: list = []
    for hit in resp.payload.get("search") or []:
        qid = str(hit.get("id") or "")
        if qid.startswith("Q"):
            out.append(qid)
    return out


# ── 2. Çapa çıkarma (wbgetentities) ────────────────────────────────────────

def fetch_entity(qid: str, http: Optional[HttpGetter] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Tek wbgetentities ile claims + sitelinks + labels çeker."""
    http = http or _default_http
    resp = http(WD_API, params={
        "action": "wbgetentities", "ids": qid,
        "props": "claims|sitelinks|labels", "languages": "en|tr",
        "format": "json",
    }, timeout=timeout)
    if resp.status_code != 200 or not isinstance(resp.payload, dict):
        raise MwError(f"wbgetentities başarısız: {qid} (HTTP {resp.status_code})")
    raw = (resp.payload.get("entities") or {}).get(qid) or {}
    sitelinks = raw.get("sitelinks") or {}
    labels = raw.get("labels") or {}
    return {
        "qid": qid,
        "fandom": _claims_values(raw, "P4073"),
        "fandom_articles": _claims_values(raw, "P6262"),
        "official": _claims_values(raw, "P856"),
        "series_refs": (
            _claims_values(raw, "P179") + _claims_values(raw, "P361")
            + _claims_values(raw, "P144") + _claims_values(raw, "P4969")
        ),
        "enwiki": (sitelinks.get("enwiki") or {}).get("title", ""),
        "trwiki": (sitelinks.get("trwiki") or {}).get("title", ""),
        "label": (labels.get("en") or {}).get("value", ""),
    }


# ── 3. Franchise tırmanışı (bounded BFS) ───────────────────────────────────

def climb_franchise(start_qid: str, fetch_entity_fn: Callable[[str], dict],
                    franchise_title: str = "",
                    max_depth: int = MAX_TRAVERSAL_DEPTH,
                    max_nodes: int = MAX_TRAVERSAL_NODES) -> tuple:
    """
    Sezon QID'sinden P179/P361/P144/P4969 üzerinden franchise kökünü bul.
    Döner: (root_qid, traversal_path, nodes_explored)
    Sıralama: P4073'ü olan düğüm önce, sonra franchise_title fuzzy, sonra derinlik.
    """
    visited: dict = {}
    queue = deque([(start_qid, 0, [start_qid])])
    best_qid = start_qid
    best_score = (-1.0, -1.0, 0)     # (has_fandom, fuzzy, -depth)
    best_path = [start_qid]

    while queue and len(visited) < max_nodes:
        qid, depth, path = queue.popleft()
        if qid in visited:
            continue
        try:
            entity = fetch_entity_fn(qid)
        except Exception:
            continue
        visited[qid] = entity
        has_fandom = 1.0 if entity.get("fandom") or entity.get("fandom_articles") else 0.0
        fuzzy = _fuzzy(entity.get("label", ""), franchise_title) if franchise_title else 0.0
        # P4073'ü olan düğüm önce, sonra franchise_title fuzzy, sonra DERİN kök
        score = (has_fandom, fuzzy, depth)
        if score > best_score:
            best_score, best_qid, best_path = score, qid, path
        if depth < max_depth:
            for ref in entity.get("series_refs") or []:
                if ref.startswith("Q") and ref not in visited:
                    queue.append((ref, depth + 1, path + [ref]))
    return best_qid, best_path, visited


# ── 4. Aday kümesi kurulumu ────────────────────────────────────────────────

def _wiki_targets_from_anchor(anchor: WikiAnchor) -> list:
    out: list = []
    seen: set = set()

    # A: P4073 — en güçlü çapa (0.95)
    for slug, lang in anchor.fandom_slugs:
        key = f"{slug}:{lang}"
        if not slug or key in seen:
            continue
        seen.add(key)
        out.append(WikiCandidate(
            target=WikiTarget.from_fandom_slug(slug, lang, trust=0.95,
                                               source_label="wikidata-p4073"),
            source="wikidata-p4073", slug=slug))

    # B: P856 — wiki.gg / miraheze / diğer resmi wiki'ler (0.90)
    for url in anchor.official_urls:
        host = url.lower()
        if "wiki.gg" in host:
            kind = "wiki.gg"
        elif "miraheze.org" in host:
            kind = "miraheze"
        elif "wiki" in host or "fandom" in host:
            kind = "other"
        else:
            continue          # mağaza/sosyal medya vb. — wiki değil
        key = url.split("//", 1)[-1].rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append(WikiCandidate(
            target=WikiTarget.from_url(url, kind=kind, trust=0.90,
                                       source_label="wikidata-p856"),
            source="wikidata-p856", slug=""))

    # C: sitelinks — Wikipedia EN/TR (0.70, terminoloji kaynağı)
    for lang, title in (("en", anchor.enwiki), ("tr", anchor.trwiki)):
        if not title:
            continue
        api = f"https://{lang}.wikipedia.org/w/api.php"
        if api in seen:
            continue
        seen.add(api)
        out.append(WikiCandidate(
            target=WikiTarget(api_base=api, kind="wikipedia", lang=lang,
                              trust=0.70, label="wikidata-sitelinks",
                              name=title),
            source="wikidata-sitelinks", slug=""))

    out.sort(key=lambda c: -c.trust)
    return out


# ── Son çare slug adayları (b) — CharGate arkasında ─────────────────────────

def slug_variants(title: str) -> list:
    """franchise_title → tireli + bitişik Fandom slug adayları (küçük harf).

    'Solo Leveling' → ['solo-leveling', 'sololeveling']
    'Baccano!'      → ['baccano']
    """
    # Preserve non-Latin letters so a directly supplied Japanese title still
    # reaches the low-trust CharGate candidate path instead of disappearing.
    # ASCII-only IDs/labels continue to produce the same stable variants.
    words = re.findall(r"[^\W_]+", title or "", flags=re.UNICODE)
    if not words:
        return []
    hyphen = "-".join(words).casefold()
    concat = "".join(words).casefold()
    out = [hyphen]
    if concat != hyphen:
        out.append(concat)
    return out


def _slug_fallback_candidates(franchise_title: str) -> list:
    """Son çare adayları: trust=0.50, source='slug-fallback' (CharGate eler)."""
    out: list = []
    for slug in slug_variants(franchise_title):
        out.append(WikiCandidate(
            target=WikiTarget.from_fandom_slug(slug, "", trust=0.50,
                                               source_label="slug-fallback"),
            source="slug-fallback", slug=slug))
    return out


# ── Orkestratör ─────────────────────────────────────────────────────────────

def discover(ids: dict, franchise_title: str = "",
             http: Optional[HttpGetter] = None,
             timeout: float = DEFAULT_TIMEOUT,
             given_qid: str = "") -> DiscoveryResult:
    """
    ID-çapalı keşif tam akışı (sıfır tahmin).
    ids: {'anilist','mal','themoviedb','imdb'} — hiçbiri yoksa ve given_qid
    verilmemişse boş DiscoveryResult döner (slug tahmini YAPILMAZ).
    franchise_title verilmişse ve QID bulunamazsa: wbsearchentities başlık
    araması (a), hâlâ aday yoksa tireli+bitişik slug fallback (b) — trust=0.50,
    source='slug-fallback'; CharGate arkasında yanlış wikileri %100 eler.
    """
    http = http or _default_http

    def _fetch(qid: str) -> dict:
        return fetch_entity(qid, http=http, timeout=timeout)

    entity: Optional[dict] = None
    qid = given_qid or find_qid_by_ids(ids, http=http, timeout=timeout)
    if not qid and franchise_title:
        # (a) Son çare — başlık araması: bulunan QID normal akışa girer.
        for cand_qid in search_qid_by_title(franchise_title, http=http,
                                            timeout=timeout)[:3]:
            try:
                entity = _fetch(cand_qid)
                qid = cand_qid
                break
            except Exception:
                continue
    if not qid:
        # (b) Son çare — slug adayları (yalnız franchise_title varsa).
        return DiscoveryResult(anchor=WikiAnchor(),
                               candidates=_slug_fallback_candidates(franchise_title))

    if entity is None:
        try:
            entity = _fetch(qid)
        except MwError:
            return DiscoveryResult(
                anchor=WikiAnchor(qid=qid),
                candidates=_slug_fallback_candidates(franchise_title))

    anchor = WikiAnchor(
        qid=qid,
        fandom_slugs=[parse_fandom_id(v) for v in entity.get("fandom") or []],
        fandom_articles=entity.get("fandom_articles") or [],
        official_urls=entity.get("official") or [],
        enwiki=entity.get("enwiki", ""),
        trwiki=entity.get("trwiki", ""),
        label=entity.get("label", ""),
    )

    root_qid, path, nodes = climb_franchise(
        qid, _fetch, franchise_title=franchise_title or anchor.label)
    anchor.franchise_qid = root_qid
    anchor.traversal_path = path

    # Tırmanma boyunca ziyaret edilen TÜM düğümlerin (ana manga/LN/franchise
    # QID'leri dahil) P4073/P6262/P856 kanıtları MUTLAKA adaylara girer —
    # mevcut QID'de P4073 yoksa franchise wiki'leri kaybolmaz.
    for node_qid, node_entity in nodes.items():
        if node_qid == qid:
            continue  # başlangıç kanıtı zaten anchor'da
        for v in node_entity.get("fandom") or []:
            slug_lang = parse_fandom_id(v)
            if slug_lang not in anchor.fandom_slugs:
                anchor.fandom_slugs.append(slug_lang)
        for v in node_entity.get("fandom_articles") or []:
            if v not in anchor.fandom_articles:
                anchor.fandom_articles.append(v)
        for v in node_entity.get("official") or []:
            if v not in anchor.official_urls:
                anchor.official_urls.append(v)
        if not anchor.enwiki:
            anchor.enwiki = node_entity.get("enwiki", "")
        if not anchor.trwiki:
            anchor.trwiki = node_entity.get("trwiki", "")
        if not anchor.label:
            anchor.label = node_entity.get("label", "")

    candidates = _wiki_targets_from_anchor(anchor)
    if not candidates and franchise_title:
        # Hiç kanıt yoksa bile CharGate'e aday gönder: H=0 mutlak ret ile eler.
        candidates = _slug_fallback_candidates(franchise_title)
    return DiscoveryResult(anchor=anchor, candidates=candidates)
