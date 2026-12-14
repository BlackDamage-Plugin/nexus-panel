"""
glossary/prescan_orchestrator.py
================================
P10-P11 — "ÖNCE TARA, SADECE GEÇEN YENİ TERİMLERİ KÜÇÜK PARTİLERLE ÇEVİR"
akış orkestratörü (rapor Bölüm 9.1).

DOĞRU SIRA:
  (A) scan_corpus / scan_subtitle_files
      → altyazı korpusu baştan sona taranır (kelime kümesi + occurrence haritası)
  (B) select_active_terms → YALNIZCA gerçekten geçen terimler (~15-40)
      select_missing_terms → termbase'de karşılığı OLMAYAN yeni terimler
  (C) plan_translation_batches → ≤15 terim / ≤6 KB kompakt batch'ler
      (eski hatalı akış: 1.430 terim × 60'lık dev batch → 24 dev çağrı / 15 sn TTFT)
  (D) select_for_dialogue_batch → her 10 satırlık diyalog batch'ine YALNIZCA
      o batch'te geçen terimler, ÖNEM PUANLI sırayla (dict sırasına göre kesme YOK)

Bölüm 9.2 morfolojik eşleştirme glossary.inflection_matcher üzerine kuruludur
(R1-R7: Art≠Party, Cat≠Category, Rath≠Wrath, Ice≠Alice; iyelik, honorific,
çekim/çoğul, çok kelimeli/tireli/bitişik formlar).

Karar #2 backend desteği: feature_banner_payload() — use_fandom_glossary
varsayılan kapalıyken UI'ın göstereceği bilgilendirme bandı + tek tıkla açma
aksiyonunun hazır verisi (UI katmanı ayrı dosyada bağlanır).

İzole modül — glossary.inflection_matcher dışında bağımlılık yoktur.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from glossary.inflection_matcher import (
    Match, TermMatcher, filter_glossary_to_active, normalize_term,
)

# ── Sabitler (rapor §9.3 bütçesi) ──────────────────────────────────────────

MAX_TERMS_PER_BATCH = 15       # ≤15 terim / parti
MAX_PROMPT_CHARS = 6000        # ≤6 KB kompakt prompt
MAX_CONTEXT_CHARS = 120        # abstract kırpma (200 → 120)
DIALOGUE_BATCH_SIZE = 10       # her 10 satır → kendi terim enjeksiyonu
MAX_TERMS_PER_CAT_BATCH = 10   # batch enjeksiyonunda kategori başı tavan
MAX_INJECTION_CHARS = 900

# ASS/SRT temizleme (glossary_prescanner ile uyumlu davranış, izole kopya)
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")
_PLACEHOLDER_RE = re.compile(r"__[A-Z0-9]+__")
_KARA_TAG_RE = re.compile(r"\\[Kk][fFoO]?\d*")
_SONG_STYLE_RE = re.compile(
    r"karaoke|kara(?!oke)|\bop\b|\bed\b|opening|ending|lyric|song|"
    r"credit|staff|romaji|jp[-_]?song|en[-_]?song|insert", re.I)
_CJK_RE = re.compile(r"[\u3000-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF]")
_WORD_RE = re.compile(r"[A-Za-z0-9À-ɏğşıüöçĞŞİÜÖÇ'’\-]{2,}")

_GROUP_LABELS = {
    "skills": "Yetenekler", "locations": "Lokasyonlar",
    "organizations": "Organizasyonlar", "items": "Eşyalar",
    "terminology": "Özel terimler",
}


# ═══════════════════════════════════════════════════════════════════════════
# (A) Korpus taraması
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class CorpusIndex:
    """Korpus: satırlar + kelime occurrence haritası (R6 kanıtları için)."""
    lines: list = field(default_factory=list)
    word_counts: dict = field(default_factory=dict)      # kelime → adet
    capitalized_words: set = field(default_factory=set)  # büyük harfle geçti mi

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def word_count(self) -> int:
        return sum(self.word_counts.values())

    def count(self, word: str) -> int:
        return self.word_counts.get(word.casefold(), 0)


def _clean_dialogue_line(text: str) -> str:
    clean = _ASS_TAG_RE.sub(" ", text or "")
    clean = _PLACEHOLDER_RE.sub(" ", clean)
    clean = _KARA_TAG_RE.sub(" ", clean)
    return clean.replace(r"\N", " ").replace(r"\n", " ").strip()


def scan_corpus(dialogue_lines: Iterable[str]) -> CorpusIndex:
    """(A) Diyalog satırlarından korpus + occurrence haritası üretir."""
    index = CorpusIndex()
    for raw in dialogue_lines:
        line = _clean_dialogue_line(str(raw))
        if not line:
            continue
        if _CJK_RE.search(line) and len(_CJK_RE.findall(line)) > max(2, len(line) * 0.3):
            continue                                    # CJK baskın satır → atla
        index.lines.append(line)
        for m in _WORD_RE.finditer(line):
            word = m.group(0).strip("-'")
            if len(word) < 2:
                continue
            key = word.casefold()
            index.word_counts[key] = index.word_counts.get(key, 0) + 1
            if word[:1].isupper():
                index.capitalized_words.add(key)
    return index


def scan_subtitle_files(file_paths: Iterable[str]) -> CorpusIndex:
    """
    (A) Dosya düzeyinde tarama: .ass/.ssa Dialogue satırları, .srt metin
    satırları (indeks/süre satırları atlanır); şarkı/karaoke stilleri elenir.
    """
    import os
    lines: list = []
    for path in file_paths or []:
        if not os.path.isfile(path):
            continue
        ext = os.path.splitext(path)[1].lower()
        if ext not in (".ass", ".ssa", ".srt"):
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
        except OSError:
            continue
        if ext in (".ass", ".ssa"):
            for raw in content.splitlines():
                if not raw.startswith("Dialogue:"):
                    continue
                parts = raw.split(",", 9)
                if len(parts) < 10:
                    continue
                if _SONG_STYLE_RE.search(parts[3]):
                    continue                            # şarkı/karaoke stili
                lines.append(parts[9])
        else:                                           # .srt
            for raw in content.splitlines():
                s = raw.strip()
                if not s or s.isdigit() or "-->" in s:
                    continue
                lines.append(s)
    return scan_corpus(lines)


# ═══════════════════════════════════════════════════════════════════════════
# (B) Süzme — gerçekten geçen + henüz çevrilmemiş terimler
# ═══════════════════════════════════════════════════════════════════════════

def select_active_terms(terms_by_group: dict, corpus,
                        strict: bool = True,
                        common_words: Optional[frozenset] = None) -> dict:
    """
    (B) Yalnızca korpusda GERÇEKTEN geçen terimler (R1-R7 morfolojik eşleşme).
    Eski OR-kelime kuralının yerine geçer — kalıp geçmediyse terim girmez.
    """
    if isinstance(corpus, CorpusIndex):
        source = corpus.text
    elif isinstance(corpus, str):
        source = corpus
    else:
        source = "\n".join(str(l) for l in corpus)
    return filter_glossary_to_active(terms_by_group, source,
                                     strict=strict, common_words=common_words)


def select_missing_terms(active_terms: dict,
                         existing_translations: Optional[dict]) -> dict:
    """
    (B) Aktif terimlerden termbase'de karşılığı BULUNMAYANLAR.
    existing: {group: {en: tr}} — 'tr' boş veya en==tr ise EKSİK sayılır.
    """
    out: dict = {}
    for group, terms in (active_terms or {}).items():
        existing = (existing_translations or {}).get(group) or {}
        missing = []
        for term in terms:
            tr = existing.get(term)
            if not tr or str(tr).strip().casefold() == str(term).strip().casefold():
                missing.append(term)
        if missing:
            out[group] = missing
    return out


# ═══════════════════════════════════════════════════════════════════════════
# (C) Küçük parti çeviri planı — ≤15 terim / ≤6 KB
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class TranslationBatch:
    index: int
    terms: dict                      # group -> [term]
    prompt: str
    term_count: int = 0
    prompt_chars: int = 0

    def __post_init__(self):
        self.term_count = sum(len(v) for v in self.terms.values())
        self.prompt_chars = len(self.prompt)


_COMPACT_HEADER = (
    "Sen Türkçe anime/dizi yerelleştirme terim sözlüğü uzmanısın.\n"
    "Yapıt: {ctx}\n"
    "GÖREV: Aşağıdaki İngilizce terimleri bu yapıta en uygun Türkçe karşılıklarına çevir.\n"
    "KURALLAR:\n"
    "1. Kurgusal özel isimler (karakter/yer/uydurma ad) OLDUĞU GİBİ kalır: "
    "Kirito→Kirito, Aincrad→Aincrad.\n"
    "2. Tanımlayıcı İngilizce ifadeler Türkçe dil kurallarıyla çevrilir: "
    "Teleport Crystal→Işınlanma Kristali, Dragon Slayer→Ejderha Avcısı.\n"
    "3. Türkçe isim tamlaması eklerini doğru kullan: Shadow Magic→Gölge Büyüsü.\n"
    "4. Bağlam satırlarını (Context) mutlaka oku; ezbere kelime kelime çeviri yapma.\n"
    "ÇIKTI (yalnızca bu format, açıklama yok):\n"
    "İngilizce Terim = Türkçe Karşılık\n"
    "(karşılığı yoksa: İngilizce Terim = İngilizce Terim)\n"
)


def build_compact_prompt(anime_title: str, media_type: str,
                         terms_chunk: dict,
                         metadata: Optional[dict] = None) -> str:
    """
    Kompakt çeviri prompt'u: başlık ~1,2 KB + terim satırları;
    bağlam (abstract) 120 karaktere kırpılır — toplam ≤6 KB hedefi.
    """
    ctx = anime_title or "?"
    if media_type and media_type != "anime":
        ctx += f" ({media_type})"
    out = [_COMPACT_HEADER.format(ctx=ctx)]
    for group in ("characters", "skills", "locations", "organizations",
                  "items", "terminology"):
        terms = (terms_chunk or {}).get(group) or []
        if not terms:
            continue
        out.append(f"# {_GROUP_LABELS.get(group, group)}")
        for term in terms:
            meta = (metadata or {}).get(term) or {}
            abstract = str(meta.get("abstract") or "").strip()
            if abstract:
                abstract = abstract[:MAX_CONTEXT_CHARS]
                out.append(f"  # Context: {abstract}")
            out.append(f"{term} = ?")
        out.append("")
    prompt = "\n".join(out)
    if len(prompt) > MAX_PROMPT_CHARS:
        # güvenli küçülme: bağlamsız dene, yetmezse prompt'u satır sınırından kes
        stripped: list = []
        for line in prompt.splitlines():
            if line.strip().startswith("# Context:"):
                continue
            stripped.append(line)
        prompt = "\n".join(stripped)
        if len(prompt) > MAX_PROMPT_CHARS:
            prompt = prompt[:MAX_PROMPT_CHARS].rsplit("\n", 1)[0]
    return prompt


def plan_translation_batches(new_terms: dict, anime_title: str = "",
                             media_type: str = "anime",
                             metadata: Optional[dict] = None,
                             max_terms: int = MAX_TERMS_PER_BATCH,
                             max_chars: int = MAX_PROMPT_CHARS
                             ) -> list:
    """
    (C) Yeni terimleri ≤15'lik partilere böl, her parti için kompakt prompt üret.
    Kategori önceliği: characters (adlar zaten = kendisi, yine de listede),
    sonra terminology > skills > items > locations > organizations (isim
    tamlaması riski yüksek gruplar önce — önem puanlı, dict sırası DEĞİL).
    """
    priority = ("terminology", "skills", "items", "locations",
                "organizations", "characters")
    flat: list = []
    for group in priority:
        for term in (new_terms or {}).get(group) or []:
            flat.append((group, term))
    batches: list = []
    for start in range(0, len(flat), max_terms):
        chunk = flat[start:start + max_terms]
        by_group: dict = {}
        for group, term in chunk:
            by_group.setdefault(group, []).append(term)
        prompt = build_compact_prompt(anime_title, media_type, by_group, metadata)
        # 6 KB aşıyorsa bağlamlar zaten kırpıldı; yine de aşıyorsa partiyi böl
        if len(prompt) > max_chars and len(chunk) > 1:
            half = len(chunk) // 2
            for sub in (chunk[:half], chunk[half:]):
                sub_by_group: dict = {}
                for group, term in sub:
                    sub_by_group.setdefault(group, []).append(term)
                batches.append(TranslationBatch(
                    index=len(batches),
                    terms=sub_by_group,
                    prompt=build_compact_prompt(anime_title, media_type,
                                                sub_by_group, metadata)))
            continue
        batches.append(TranslationBatch(index=len(batches), terms=by_group,
                                        prompt=prompt))
    return batches


# ═══════════════════════════════════════════════════════════════════════════
# (D) Diyalog batch'i başına terim enjeksiyonu — önem puanlı
# ═══════════════════════════════════════════════════════════════════════════

def _rank_matches(matches: list, occurrence_bonus: Optional[dict] = None) -> list:
    """
    Önem sıralaması (dict sırası DEĞİL):
      1. tam eşleşme > ek-sökümlü eşleşme (R7)
      2. çok kelimeli > tek kelimeli
      3. korpusda sıklık (varsa)
      4. alfabetik (stabil)
    """
    counts: dict = {}
    best: dict = {}
    for m in matches:
        counts[m.term] = counts.get(m.term, 0) + 1
        cur = best.get(m.term)
        if cur is None or (m.exact and not cur.exact):
            best[m.term] = m

    def _key(term: str):
        m = best[term]
        freq = counts.get(term, 0) + ((occurrence_bonus or {}).get(
            normalize_term(term).split(" ")[0], 0) // 2)
        return (0 if m.exact else 1, -len(term.split()), -freq, term)

    return sorted(best.keys(), key=_key)


def select_for_dialogue_batch(active_terms: dict, batch_lines,
                              translations: Optional[dict] = None,
                              max_per_cat: int = MAX_TERMS_PER_CAT_BATCH,
                              max_chars: int = MAX_INJECTION_CHARS,
                              labels: Optional[dict] = None,
                              occurrence_bonus: Optional[dict] = None) -> str:
    """
    (D) Her diyalog batch'i için YALNIZCA o batch'te geçen terimler.
    translations verilirse "EN → TR" (termbase enjeksiyonu), verilmezse
    düz terim listesi (Fandom aktif-terim enjeksiyonu). Tavan, önem
    sıralamasından SONRA uygulanır — önemli terim asla "ilk 10'a girmedi"
    diye düşmez.
    """
    source = "\n".join(str(l) for l in (batch_lines or []))
    if not source.strip() or not active_terms:
        return ""
    labels = labels or _GROUP_LABELS
    out_lines = ["BATCH TERMBANK — yalnızca mevcut satırlardaki eşleşmeleri uygula:"]
    for group in ("characters", "skills", "locations", "organizations",
                  "items", "terminology"):
        terms = (active_terms or {}).get(group) or []
        if not terms:
            continue
        matcher = TermMatcher({group: list(terms)})
        ranked = _rank_matches(matcher.match_text(source), occurrence_bonus)
        picked: list = []
        for term in ranked:
            if translations:
                tr = str((translations.get(group) or {}).get(term, "")).strip()
                if not tr or tr.casefold() == term.casefold():
                    continue
                picked.append(f"{term} → {tr}")
            else:
                picked.append(term)
            if len(picked) >= max_per_cat:
                break
        if picked:
            label = labels.get(group, group)
            joined = "; ".join(picked) if translations else ", ".join(picked)
            out_lines.append(f"{label}: {joined}")
    if len(out_lines) <= 1:
        return ""
    output: list = []
    for line in out_lines:
        candidate = "\n".join(output + [line])
        if len(candidate) > max_chars:
            break
        output.append(line)
    return "\n".join(output) if len(output) > 1 else ""


def iter_dialogue_batches(dialogue_lines, batch_size: int = DIALOGUE_BATCH_SIZE):
    """Diyalog satırlarını 10'lik (varsayılan) batch'lere böler."""
    lines = [str(l) for l in (dialogue_lines or [])]
    for start in range(0, len(lines), batch_size):
        yield start // batch_size, lines[start:start + batch_size]


# ═══════════════════════════════════════════════════════════════════════════
# Orkestratör — (A) → (B) → (C)
# ═══════════════════════════════════════════════════════════════════════════

@dataclass
class PrescanResult:
    corpus: CorpusIndex
    active_terms: dict
    new_terms: dict
    batches: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def total_new(self) -> int:
        return sum(len(v) for v in self.new_terms.values())


def run_prescan(anime_title: str, dialogue_lines: Iterable[str],
                all_terms: dict,
                existing_translations: Optional[dict] = None,
                metadata: Optional[dict] = None,
                media_type: str = "anime",
                max_terms_per_batch: int = MAX_TERMS_PER_BATCH,
                max_prompt_chars: int = MAX_PROMPT_CHARS,
                strict: bool = True) -> PrescanResult:
    """
    Tam akış: (A) tara → (B) süz (geçen − çevrili) → (C) partile.
    Dönen PrescanResult; AI çağrıları yalnızca batches[].prompt ile yapılır.
    """
    corpus = scan_corpus(dialogue_lines)
    active = select_active_terms(all_terms, corpus, strict=strict)
    missing = select_missing_terms(active, existing_translations)
    batches = plan_translation_batches(
        missing, anime_title=anime_title, media_type=media_type,
        metadata=metadata, max_terms=max_terms_per_batch,
        max_chars=max_prompt_chars)
    total_all = sum(len(v) for v in (all_terms or {}).values())
    total_active = sum(len(v) for v in active.values())
    return PrescanResult(
        corpus=corpus, active_terms=active, new_terms=missing, batches=batches,
        stats={
            "total_terms": total_all,
            "active_terms": total_active,
            "new_terms": sum(len(v) for v in missing.values()),
            "batch_count": len(batches),
            "max_prompt_chars": max((b.prompt_chars for b in batches), default=0),
            "saved_pct": round((1 - total_active / total_all) * 100, 1) if total_all else 0.0,
        })


# ═══════════════════════════════════════════════════════════════════════════
# Karar #2 — bilgilendirme bandı backend verisi (UI ayrı katmanda bağlanır)
# ═══════════════════════════════════════════════════════════════════════════

def feature_banner_payload(enabled: bool = False) -> dict:
    """
    use_fandom_glossary=False iken gösterilecek bilgilendirme bandı + tek
    tıkla açma aksiyonu. UI katmanı bu dict'i render eder.
    """
    return {
        "kind": "info_band",
        "visible": not enabled,
        "severity": "info",
        "message": ("Wiki Terim Motoru kapalı — karakter, mekan ve evren "
                    "terimleri otomatik toplanmıyor."),
        "action": {
            "label": "Tek tıkla aç",
            "set_pref": {"use_fandom_glossary": True},
            "icon": "auto_awesome",
        },
    }
