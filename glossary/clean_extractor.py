"""
glossary/clean_extractor.py
===========================
Sıfır-Çöp terim & infobox çıkarımı.

Akış: allcategories keşfi → generator=categorymembers + prop=categories|
pageprops|redirects (tek sorgu/kategori) → L1-L6 gürültü filtresi →
rvsection=0 wikitext (lead + infobox) batch'li → infobox alan çıkarımı.

Katmanlar (rapor Bölüm 5 — hedef %99,9 isabet):
  L1 Başlık regex   : sayısal, List of, OST/Album/Song, Volume/Chapter/Episode,
                      Gallery/Images/Merchandise, Voice Actors/Staff,
                      Disambiguation/Stub, oyun listeleri
  L2 Sayfa özelliği : pageprops.disambiguation, ns≠0, alt-sayfa bloğu
  L3 Kategori çapraz: pozitif kategori şartı + negatif kategori vetosu
                      (gruplar arası sızıntıyı öldürür)
  L4 Biçim          : 2≤uzunluk≤60, en az 1 harf, saf sayı/noktalama yok
  L5 Kanonik        : _norm ile tekilleştirme
  L6 Puanlama       : infobox +3, Characters +2, Non-Canon/Game-Original −2
                      → eşik altı: low_confidence (silinmez, varsayılan listede yok)

İzole modül — HTTP enjekte edilebilir; glossary.cache.CATEGORY_GROUPS ile
karışmaz (kendi tablolarını taşır, testlerde deterministik).
"""
from __future__ import annotations

import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from glossary.mw_client import MwClient, TITLES_PER_BATCH

MAX_TERMS_PER_CAT = 200
MIN_TITLE_LEN = 2
MAX_TITLE_LEN = 60

# ── Grup kalıpları (pozitif kanıt — L3) ────────────────────────────────────

GROUP_PATTERNS: dict = {
    "characters": re.compile(
        r"(characters?|personajes?|personnages?|protagonists?|antagonists?|"
        r"登場人物|キャラクター|karakter)", re.I),
    "organizations": re.compile(
        r"(organizations?|organisations?|groups?|factions?|guilds?|clans?|"
        r"teams?|armies|kingdoms?|companies|agencies|"
        r"organizaciones?|組織|ギルド)", re.I),
    "skills": re.compile(
        r"(skills?|sword[_ ]skills?|abilities|magic|techniques?|powers?|spells?|"
        r"arts|combat|habilidades?|magia|técnicas?|スキル|能力|魔法|技)", re.I),
    "locations": re.compile(
        r"(locations?|places?|settings?|areas?|worlds?|realms?|dungeons?|cities?|towns?|"
        r"districts?|schools?|buildings?|geography|geographies|"
        r"lugares?|ubicaciones?|場所|世界|学校)", re.I),
    "items": re.compile(
        r"(items?|weapons?|equipment|objects?|artifacts?|tools?|gear|"
        r"objetos?|armas?|アイテム|武器)", re.I),
    "terminology": re.compile(
        r"(terminology|terms?|glossary|concepts?|mechanics?|"
        r"terminología|conceptos?|用語)", re.I),
}

# ── Negatif kategoriler (L3 veto) ──────────────────────────────────────────

NEGATIVE_CATEGORY_RE = re.compile(
    r"(cast|crew|actor|actress|director|producer|writer|staff|seiyuu|"
    r"voice[_ ]actors?|real[_ ]people|real-life|personaggi[_ ]reali|"
    r"births|deaths|doğumlular|ölenler|"
    r"albums?|songs?|music|soundtrack|discography|ost|"
    r"openings?|endings?|themes?|insert[_ ]songs?|lyrics?|"
    r"volumes?|chapters?|episodes?|episode[_ ]lists?|"
    r"galler(y|ies)|images?|photos?|merchandise|figures?|cosplay|"
    r"disambiguation|stubs?|"
    r"video[_ ]games?|mobile[_ ]games?|collab|crossovers?|"
    r"dubs?|dubbing|seiyuu|voice[_ ]cast)", re.I)

# ── L1 başlık gürültüsü ────────────────────────────────────────────────────

NUMERIC_TITLE_RE = re.compile(r"^\d+([.:·.\-]\d+)*[a-z]?$")

NOISE_TITLE_RE = re.compile(
    r"(^list of\b|lists of\b|"
    r"\b(ost|soundtrack|album|song collection|discography|single)\b|"
    r"\b(opening|ending|insert song|theme song|lyrics?)\b|"
    r"\b(manga volume|volume \d+|chapter \d+|episode \d+|ep\.? \d+)\b|"
    r"\b(gallery|image gallery|images?|photos?|merchandise|figures?|cosplay)\b|"
    r"\b(voice actors?|seiyuu|staff|cast|cv|dubbing)\b|"
    r"\b(disambiguation|stub)\b|"
    r"\b(video games?|mobile games?|game list|collab)\b)", re.I)

SUBPAGE_RE = re.compile(
    r"/(Relationships|Image Gallery|Gallery|History|Quotes|Trivia|"
    r"Abilities|Synopsis|Plot|Images)$", re.I)


# ── Veri nesneleri ──────────────────────────────────────────────────────────

@dataclass
class PageRecord:
    title: str
    categories: list = field(default_factory=list)
    pageprops: dict = field(default_factory=dict)
    infobox: Optional[dict] = None
    abstract: str = ""
    requested_group: str = ""      # hangi kategori grubundan geldi


@dataclass
class ExtractResult:
    terms: dict = field(default_factory=dict)          # group -> [title]
    metadata: dict = field(default_factory=dict)       # title -> {aliases,categories,abstract,infobox,flags,confidence}
    low_confidence: dict = field(default_factory=dict) # group -> [title]
    dropped: list = field(default_factory=list)        # [(title, reason)]
    stats: dict = field(default_factory=dict)
    selected_by_default: dict = field(default_factory=dict)  # Karar #1

    def total_terms(self) -> int:
        return sum(len(v) for v in self.terms.values())


# ── Normalizasyon ───────────────────────────────────────────────────────────

def _norm(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in value.casefold()).split())


# ── L1 + L4: başlık kontrolleri ────────────────────────────────────────────

def title_noise_reason(title: str) -> Optional[str]:
    """Temizse None; değilse elenme sebebi."""
    t = (title or "").strip()
    if not t:
        return "empty"
    if SUBPAGE_RE.search(t):
        return "subpage"
    if len(t) < MIN_TITLE_LEN or len(t) > MAX_TITLE_LEN:
        return "length"
    if NUMERIC_TITLE_RE.match(t):
        return "numeric"
    if not re.search(r"[A-Za-zÀ-ɏğşıüöçĞŞİÜÖÇ]", t):
        return "no-letter"
    if NOISE_TITLE_RE.search(t):
        return "title-noise"
    return None


# ── L3: kategori çapraz kontrol ────────────────────────────────────────────

def category_groups(categories: Iterable[str]) -> list:
    """Kategorilerden pozitif grupları bul (L3 kanıtı)."""
    groups: list = []
    for cat in categories or []:
        name = re.sub(r"^category\s*:\s*", "", str(cat), flags=re.I).strip()
        if NEGATIVE_CATEGORY_RE.search(name):
            continue
        for group, pat in GROUP_PATTERNS.items():
            if pat.search(name) and group not in groups:
                groups.append(group)
    return groups


def has_negative_category(categories: Iterable[str]) -> bool:
    return any(NEGATIVE_CATEGORY_RE.search(re.sub(r"^category\s*:\s*", "", str(c), flags=re.I))
               for c in categories or [])


# ── İnfobox + lead çıkarımı ────────────────────────────────────────────────

_FIELD_ALIASES = {
    "native_name": ("jpn", "japanese", "ja-kanji", "kanji", "native name",
                    "native_name", "jp name", "nihongo"),
    "aliases": ("aka", "alias", "aliases", "nicknames", "nickname", "other names"),
    "gender": ("gender", "sex"),
    "groups": ("affiliation", "affiliations", "organization", "organizations",
               "guild", "team", "group", "groups", "faction", "factions"),
    "role": ("role", "occupation", "title", "position"),
    "name": ("name", "full name", "title name"),
}

_INFOBOX_HEAD_RE = re.compile(r"\{\{\s*Infobox\s+([\w ]+)", re.I)
_FIELD_RE = re.compile(r"\|\s*([A-Za-z][\w \-]{0,30}?)\s*=\s*([^|}]*)")
_PORTABLE_RE = re.compile(
    r'<data\s+source="([^"]+)"[^>]*>\s*(?:<label>[^<]*</label>\s*)?'
    r"<value>(.*?)</value>", re.I | re.S)


def parse_infobox(wikitext: str) -> Optional[dict]:
    """Klasik + Portable Infobox alanlarını çıkar (native ad, takma ad, cinsiyet...)."""
    if not wikitext:
        return None
    out: dict = {}
    head = _INFOBOX_HEAD_RE.search(wikitext)
    if head:
        out["type"] = head.group(1).strip().lower()
    # klasik: | key = value
    raw_fields: dict = {}
    for m in _FIELD_RE.finditer(wikitext[:4000]):
        key, val = m.group(1).strip().lower(), m.group(2).strip()
        if val:
            raw_fields[key] = val
    # portable: <data source="x"><value>..</value>
    for m in _PORTABLE_RE.finditer(wikitext[:6000]):
        key, val = m.group(1).strip().lower(), re.sub(r"<[^>]+>", "", m.group(2)).strip()
        if val:
            raw_fields.setdefault(key, val)

    def _clean_val(v: str) -> str:
        v = re.sub(r"\{\{[^{}]*\}\}", "", v)
        v = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", v)
        v = re.sub(r"<[^>]+>", "", v)
        return re.sub(r"\s+", " ", v).strip(" |")

    for out_key, aliases in _FIELD_ALIASES.items():
        for alias in aliases:
            if alias in raw_fields:
                val = _clean_val(raw_fields[alias])
                if not val:
                    continue
                if out_key in ("aliases", "groups"):
                    parts = re.split(r"[,;]|<br\s*/?>", val)
                    out[out_key] = [p.strip() for p in parts if p.strip()][:6]
                else:
                    out[out_key] = val[:120]
                break
    return out or None


def clean_lead(wikitext: str, limit: int = 200) -> str:
    """Wikitext'ten temiz lead özeti (infobox sonrası ilk cümleler)."""
    text = wikitext or ""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    for _ in range(5):
        cleaned = re.sub(r"\{\{[^{}]*\}\}", " ", text, flags=re.S)
        if cleaned == text:
            break
        text = cleaned
    text = re.sub(r"\{\|.*?\|\}", " ", text, flags=re.S)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"<ref\b[^>]*>.*?</ref\s*>|<ref\b[^>]*/\s*>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"'''?", "", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


# ── L2-L6: sınıflandırma ───────────────────────────────────────────────────

def classify(page: PageRecord) -> tuple:
    """
    (keep, confidence, flags, groups) — L2..L6 uygulanır.
    keep=False → dropped (sebebiyle); confidence<1.0 → low_confidence listesi.
    """
    flags: list = []
    # L2
    if str(page.pageprops.get("disambiguation", "")).lower() in ("", "1", "true") \
            and "disambiguation" in page.pageprops:
        return False, 0.0, ["disambiguation"], []
    if title_noise_reason(page.title):
        return False, 0.0, [f"l1:{title_noise_reason(page.title)}"], []

    # L3
    groups = category_groups(page.categories)
    if not groups:
        return False, 0.0, ["l3:no-positive-category"], []
    if has_negative_category(page.categories):
        flags.append("negative-category")

    # L6 puanlama
    score = 0
    if page.infobox:
        score += 3
    if "characters" in groups:
        score += 2
    score += min(len(groups), 2)              # her pozitif grup kanıtı +1
    joined_cats = " ".join(page.categories).lower()
    if "non-canon" in joined_cats or "non canon" in joined_cats:
        flags.append("non-canon")
        score -= 2
    if "game-original" in joined_cats or "game original" in joined_cats:
        flags.append("game-original")
        score -= 2
    if "negative-category" in flags:
        score -= 1

    if score >= 1:
        confidence = 1.0
    else:
        confidence = 0.4
        flags.append("low-score")
    # grup seçimi: istenen grup pozitif kanıtla destekleniyorsa o, yoksa kanıtlı gruplar
    if page.requested_group and page.requested_group in groups:
        groups = [page.requested_group] + [g for g in groups if g != page.requested_group]
    return True, confidence, flags, groups


def extract(pages: Iterable[PageRecord]) -> ExtractResult:
    """L1-L6 boru hattı: ham sayfa kayıtları → temiz ExtractResult."""
    result = ExtractResult()
    seen: dict = {}
    pages = list(pages)
    for page in pages:
        reason = title_noise_reason(page.title)
        if reason:
            result.dropped.append((page.title, f"l1:{reason}"))
            continue
        key = _norm(page.title)
        if not key:
            result.dropped.append((page.title, "l4:normalized-empty"))
            continue
        keep, confidence, flags, groups = classify(page)
        if not keep:
            result.dropped.append((page.title, flags[0] if flags else "rejected"))
            continue
        if key in seen:                              # L5 kanonik
            continue
        seen[key] = page.title
        result.metadata[page.title] = {
            "aliases": [], "categories": sorted(page.categories),
            "abstract": page.abstract, "infobox": page.infobox or {},
            "flags": flags, "confidence": confidence,
        }
        for group in groups:
            bucket = result.terms if confidence >= 1.0 else result.low_confidence
            bucket.setdefault(group, [])
            if page.title not in bucket[group]:
                bucket[group].append(page.title)
    result.stats = {
        "input": len(list(pages)) if not isinstance(pages, list) else len(pages),
        "kept": result.total_terms(),
        "low_confidence": sum(len(v) for v in result.low_confidence.values()),
        "dropped": len(result.dropped),
    }
    return result


# ── Kategori keşfi (S4 çözümü — ~10 istek) ─────────────────────────────────

DEFAULT_PREFIXES = (
    "Char", "Main", "Major", "Support", "Protag",
    "Org", "Group", "Fact", "Guild", "Clan", "Team",
    "Loc", "Place", "World", "Realm", "Dungeon",
    "Set", "Cit", "Tow", "Distr", "School", "Build", "Geog",
    "Item", "Weapon", "Equip", "Skill", "Abil", "Magic", "Tech",
    "Term", "Gloss", "Concept",
)

# Çekirdek 8 öncelikli prefix — bütçe daralsa da önce bunlar çekilir.
CORE_PREFIXES = (
    "Char", "Main", "Protag", "Org", "Loc", "Item", "Skill", "Term",
)


def _prioritize_core(prefixes: Iterable[str]) -> list:
    """Prefix listesini çekirdek 8'e göre sırala (kararlı: özgün sıra korunur)."""
    seen: set = set()
    ordered: list = []
    for p in prefixes:
        if p not in seen:
            seen.add(p)
            ordered.append(p)
    core = {c.casefold() for c in CORE_PREFIXES}
    indexed = list(enumerate(ordered))
    indexed.sort(key=lambda t: (0 if t[1].casefold() in core else 1, t[0]))
    return [p for _i, p in indexed]


class _Budget:
    """Duvar saati bütçesi — süresi dolunca YENİ HTTP isteği başlatılmaz."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self.deadline = clock() + max(0.0, float(seconds))

    def expired(self) -> bool:
        return self._clock() >= self.deadline


def _parallel_map(fn, items: list, max_workers: int) -> list:
    """Sıra koruyan paralel eşleme (ThreadPoolExecutor)."""
    if not items:
        return []
    if max_workers <= 1 or len(items) == 1:
        return [fn(it) for it in items]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as ex:
        return list(ex.map(fn, items))


def match_existing_categories(category_names: Iterable[str]) -> dict:
    """Var olan kategori adlarını gruplara eşle (negatifler hariç)."""
    out: dict = {}
    for name in category_names or []:
        clean = re.sub(r"^category\s*:\s*", "", str(name), flags=re.I).strip()
        if not clean or NEGATIVE_CATEGORY_RE.search(clean):
            continue
        for group, pat in GROUP_PATTERNS.items():
            if pat.search(clean):
                out.setdefault(group, [])
                if name not in out[group]:
                    out[group].append(name)
    return out


# ── Hasat orkestrasyonu (MwClient ile) ─────────────────────────────────────

def harvest(client: MwClient, prefixes: Iterable[str] = DEFAULT_PREFIXES,
            fetch_texts: bool = True,
            budget_sec: float = 5.0,
            max_workers: int = 6,
            _clock: Callable[[], float] = time.monotonic) -> ExtractResult:
    """allcategories keşfi → kategori hasadı (generator+prop tek sorgu) →
    L1-L6 filtre → rvsection=0 infobox/özet → ExtractResult.

    Canlı hızlandırma:
      * ThreadPoolExecutor(max_workers=6) — prefix/kategori/metin istekleri paralel;
        sonuçlar özgün sırada birleştirildiği için çıktı DETERMİNİSTİKTİR.
      * Çekirdek 8 prefix (CORE_PREFIXES) önce çekilir.
      * budget_sec: float = 5.0 — duvar saati bütçesi; dolunca yeni HTTP isteği
        başlamaz, eldeki kısmi sonuçla döner (asla takılmaz).
    """
    budget = _Budget(budget_sec, clock=_clock)
    ordered_prefixes = _prioritize_core(prefixes)

    # Faz 1 — allcategories (paralel, çekirdek prefix önce; sıra korunur)
    def _fetch_prefix(p: str) -> list:
        if budget.expired():
            return []
        try:
            return client.all_categories(p)
        except Exception:
            return []

    found_categories: list = []
    for names in _parallel_map(_fetch_prefix, ordered_prefixes, max_workers):
        found_categories.extend(names)

    group_cats = match_existing_categories(found_categories)

    # Faz 2 — kategori sayfaları (paralel; grup/kategori sırası korunur)
    tasks: list = [(group, cat)
                   for group, cats in group_cats.items()
                   for cat in cats[:6]]                 # grup başına en fazla 6 kategori

    def _fetch_pages(task: tuple) -> list:
        _group, cat = task
        if budget.expired():
            return []
        try:
            return client.category_pages(cat)
        except Exception:
            return []

    raw_pages: dict = {}
    for (group, _cat), pages in zip(tasks, _parallel_map(_fetch_pages, tasks, max_workers)):
        for p in pages[:MAX_TERMS_PER_CAT]:
            title = p.get("title", "")
            if not title:
                continue
            rec = raw_pages.setdefault(title, PageRecord(
                title=title,
                categories=[c.get("title", "") for c in (p.get("categories") or [])],
                pageprops=p.get("pageprops") or {},
                requested_group=group))
            rec.categories = sorted(set(rec.categories) |
                                    {c.get("title", "") for c in (p.get("categories") or [])})

    # infobox + lead (rvsection=0 = lead + infobox wikitext) — 50'lik batch paralel
    if fetch_texts and raw_pages:
        candidates = [t for t in raw_pages if not title_noise_reason(t)]
        chunks = [candidates[i:i + TITLES_PER_BATCH]
                  for i in range(0, len(candidates), TITLES_PER_BATCH)]

        def _fetch_texts(chunk: list) -> dict:
            if budget.expired():
                return {}
            try:
                return client.page_texts(chunk, section=0)
            except Exception:
                return {}

        for texts in _parallel_map(_fetch_texts, chunks, max_workers):
            for title, wikitext in texts.items():
                rec = raw_pages.get(title)
                if rec is None:
                    continue
                rec.infobox = parse_infobox(wikitext)
                rec.abstract = clean_lead(wikitext)

    result = extract(list(raw_pages.values()))
    # grup/kategori dağılım özeti
    result.stats["groups"] = {g: len(v) for g, v in result.terms.items()}
    result.stats["budget_expired"] = budget.expired()
    return result


# ── UX Karar #1: varsayılan seçim (PROVISIONAL → characters dışı kapalı) ───

def apply_default_selection(result: ExtractResult, decision: str = "accepted") -> ExtractResult:
    for group in set(list(result.terms) + list(result.low_confidence)):
        if decision == "provisional" and group != "characters":
            result.selected_by_default[group] = False
        else:
            result.selected_by_default[group] = True
    return result
