"""
glossary/inflection_matcher.py
==============================
PreScan-Önce + İngilizce ek/çekim/honorific farkında terim eşleştirme (O(n)).

DOĞRU SIRA (rapor Bölüm 9):
  (a) altyazıyı baştan sona tara → (b) yalnızca gerçekten geçen terimleri süz →
  (c) kalan yeni terimleri küçük partilerle çevir → (d) her batch'e yalnızca
  o batch'in terimlerini enjekte et.

EŞLEŞTİRME (R1-R7):
  - İyelik:      Kirito's, RATH's, Underworld’s, Knights'
  - Honorific:   Kirito-kun, Asuna-san, Alice-chan, Quinella-sama,
                 Bercouli-dono, Kirito-senpai, Asuna-nee, Kirito-tachi
  - Çoğul/çekim: Knights, Fluctlights, Fairies (y→ies), Swordsmen (men→man),
                 -ed/-ing/-er/-est/-ly
  - Çok kelimeli & tireli/bitişik: Integrity Knight ↔ Integrity Knights,
                 Full Dive ↔ Full-Dive ↔ FullDive
  - YANLIŞ POZİTİF KORUMASI: Art≠Party, Cat≠Category, Rath≠Wrath, Ice≠Alice

Mekanizma: tokenizer (kelime sınırları — R1) + kendini doğrulayan KAPALI ek
sökümü (R2+R3) + normalize öbek sözlüğü hash lookup. Toplam O(metin).
Sökülen kök ancak bilinen bir terim formuysa kabul edilir — bu yüzden
"party" asla "part"'a, "category" asla "cat"'e inmez.

İzole modül — bağımlılık yok, saf stdlib.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable, Optional

MIN_STEM_LEN = 3
MAX_STRIP_DEPTH = 3
MAX_PHRASE_LEN = 4

# ── Tokenizer ───────────────────────────────────────────────────────────────

WORD_RE = re.compile(r"[A-Za-z0-9À-ɏğşıüöçĞŞİÜÖÇ'’]+")

POSSESSIVE_LONG = ("'s", "’s")            # kirito's / underworld’s
POSSESSIVE_SHORT = ("'", "’")             # knights' (yalnızca SONDAN — don't değil!)

HONORIFICS = frozenset({
    "kun", "san", "sama", "chan", "chama", "dono", "senpai", "kouhai",
    "sensei", "tan", "tachi", "nii", "nee", "onee", "onii", "buchou", "kaichou",
})

IRREGULAR_PLURALS = {                      # terim tarafı üretim (men→man vb.)
    "man": "men", "woman": "women", "person": "people", "child": "children",
    "mouse": "mice", "tooth": "teeth", "foot": "feet", "ox": "oxen",
}
IRREGULAR_SINGULAR = {v: k for k, v in IRREGULAR_PLURALS.items()}

_VOWELS = set("aeiou")


def _norm_token(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    return value.casefold()


def normalize_term(value: str) -> str:
    """Terim anahtarı: NFKD + casefold + tire→boşluk + boşluk sadeleştirme."""
    value = _norm_token(value)
    value = value.replace("-", " ").replace("_", " ")
    for tail in POSSESSIVE_LONG:
        if value.endswith(tail):
            value = value[: -len(tail)]
    return " ".join(value.split())


def _undouble(stem: str) -> Optional[str]:
    """runn→run (ünsüz ikilemesi); değilse None."""
    if len(stem) >= 4 and stem[-1] == stem[-2] and stem[-1] not in _VOWELS:
        return stem[:-1]
    return None


# ── Kendini doğrulayan ek sökümü (R2 + R3) ────────────────────────────────

def strip_candidates(token: str) -> list:
    """
    Token'dan olası kökleri üret: [(stem, suffix_tags), ...] — orijinal dahil.
    Zincir derinliği ≤ 3 (ör. "knights'" → possessive + plural).
    Üretim cömerttir; doğrulama LOOKUP'ta yapılır (kök sözlükte olmalı).
    """
    token = _norm_token(token)
    if len(token) < 2:
        return [(token, ())]
    out: list = []
    seen: set = set()

    def _push(stem: str, tags: tuple) -> None:
        if len(stem) >= MIN_STEM_LEN and (stem, tags) not in seen:
            seen.add((stem, tags))
            out.append((stem, tags))

    # orijinal token HER ZAMAN adaydır (kısa bağlaçlar "of", "the" için);
    # asgari uzunluk yalnızca SÖKÜLEN köklere uygulanır (R4).
    if (token, ()) not in seen:
        seen.add((token, ()))
        out.append((token, ()))
    frontier = [(token, ())]
    for _depth in range(MAX_STRIP_DEPTH):
        nxt: list = []
        for word, tags in frontier:
            # iyelik — uzun ('s) önce; kısa (') YALNIZCA sonda (don't güvenliği)
            stripped = False
            for tail in POSSESSIVE_LONG:
                if word.endswith(tail) and len(word) - len(tail) >= MIN_STEM_LEN:
                    s = word[: -len(tail)]
                    _push(s, tags + ("possessive",))
                    nxt.append((s, tags + ("possessive",)))
                    stripped = True
                    break
            if not stripped and word.endswith(POSSESSIVE_SHORT):
                s = word[:-1]
                if len(s) >= MIN_STEM_LEN:
                    _push(s, tags + ("possessive",))
                    nxt.append((s, tags + ("possessive",)))
            # honorific (bitişik: kiritosan; tireli zaten tokenizer böler)
            for hon in HONORIFICS:
                if word.endswith(hon) and len(word) - len(hon) >= MIN_STEM_LEN:
                    s = word[: -len(hon)]
                    _push(s, tags + ("honorific",))
                    nxt.append((s, tags + ("honorific",)))
            # çoğul
            if word.endswith("ies") and len(word) > 4:            # fairies→fairy
                s = word[:-3] + "y"
                _push(s, tags + ("plural",))
                nxt.append((s, tags + ("plural",)))
            if word.endswith("ves") and len(word) > 4:            # wolves→wolf/wife
                for s in (word[:-3] + "f", word[:-3] + "fe"):
                    _push(s, tags + ("plural",))
                    nxt.append((s, tags + ("plural",)))
            if word.endswith("men") and len(word) > 4:            # swordsmen→swordsman
                s = word[:-3] + "man"
                _push(s, tags + ("plural",))
                nxt.append((s, tags + ("plural",)))
            if word in IRREGULAR_SINGULAR and len(word) > 3:      # people→person
                s = IRREGULAR_SINGULAR[word]
                _push(s, tags + ("plural",))
                nxt.append((s, tags + ("plural",)))
            if word.endswith("es") and len(word) > 4:             # boxes→box(+e)
                for s in (word[:-2], word[:-1]):
                    _push(s, tags + ("plural",))
                    nxt.append((s, tags + ("plural",)))
            if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
                s = word[:-1]                                     # knights→knight
                _push(s, tags + ("plural",))
                nxt.append((s, tags + ("plural",)))
            # fiilimsi çekim
            if word.endswith("ied") and len(word) > 4:            # carried→carry
                s = word[:-3] + "y"
                _push(s, tags + ("verb",))
                nxt.append((s, tags + ("verb",)))
            if word.endswith("ed") and len(word) > 4:
                for s in (word[:-2], word[:-1]):                  # walked / dived
                    _push(s, tags + ("verb",))
                    nxt.append((s, tags + ("verb",)))
                un = _undouble(word[:-2])
                if un:                                            # stopped→stop
                    _push(un, tags + ("verb",))
                    nxt.append((un, tags + ("verb",)))
            if word.endswith("ing") and len(word) > 5:
                base = word[:-3]
                for s in (base, base + "e"):                      # walking / diving
                    _push(s, tags + ("verb",))
                    nxt.append((s, tags + ("verb",)))
                un = _undouble(base)
                if un:                                            # running→run
                    _push(un, tags + ("verb",))
                    nxt.append((un, tags + ("verb",)))
            if word.endswith("er") and len(word) > 4:
                for s in (word[:-2], word[:-1]):
                    _push(s, tags + ("verb",))
                    nxt.append((s, tags + ("verb",)))
            if word.endswith("est") and len(word) > 4:
                for s in (word[:-3], word[:-2]):
                    _push(s, tags + ("verb",))
                    nxt.append((s, tags + ("verb",)))
            if word.endswith("ly") and len(word) > 4:             # knightly→knight
                s = word[:-2]
                _push(s, tags + ("adverb",))
                nxt.append((s, tags + ("adverb",)))
        frontier = nxt
    return out


# ── Terim sözlüğü ──────────────────────────────────────────────────────────

@dataclass
class Match:
    term: str
    group: str
    start: int
    end: int
    suffixes: tuple = ()
    capitalized: bool = False
    low_confidence: bool = False

    @property
    def exact(self) -> bool:
        return not self.suffixes


class TermMatcher:
    """O(n) matcher: terim sözlüğü + tokenizer + ek sökümü + hash lookup."""

    def __init__(self, terms_by_group: dict,
                 common_words: Optional[frozenset] = None):
        self.common_words = (common_words if common_words is not None
                             else DEFAULT_COMMON_WORDS)
        self.term_map: dict = {}        # norm key -> (term, group)
        self.single_index: dict = {}    # kelime -> [(term, group)]
        self.pair_index: dict = {}      # (ilk, ikinci) -> [(kuyruk, term, group)]
        self.term_words: dict = {}      # norm key -> kelime sayısı
        for group, terms in (terms_by_group or {}).items():
            for term in terms:
                self._add_term(str(term), group)
        self._r6_checked: set = set()

    def _add_term(self, term: str, group: str) -> None:
        key = normalize_term(term)
        if not key:
            return
        keys = {key}
        words = key.split()
        # çok kelimeli: bitişik varyant (Full Dive → fulldive)
        if len(words) > 1:
            keys.add("".join(words))
        # düzensiz çoğul varyantları (Swordsman → swordsmen)
        for k in list(keys):
            kw = k.split()
            for i, w in enumerate(kw):
                if w in IRREGULAR_PLURALS:
                    alt = list(kw)
                    alt[i] = IRREGULAR_PLURALS[w]
                    keys.add(" ".join(alt))
        for k in keys:
            if k not in self.term_map:
                self.term_map[k] = (term, group)
                words = k.split()
                self.term_words[k] = len(words)
                if len(words) == 1:
                    self.single_index.setdefault(words[0], []).append((term, group))
                else:
                    self.pair_index.setdefault((words[0], words[1]), []).append(
                        (tuple(words[2:]), term, group))

    # ── eşleştirme ─────────────────────────────────────────────────────────

    def match_text(self, text: str) -> list:
        tokens = [(m.group(0), m.start(), m.end()) for m in WORD_RE.finditer(text or "")]
        if not tokens:
            return []
        candidates = [strip_candidates(raw) for raw, _s, _e in tokens]
        raws = [raw for raw, _s, _e in tokens]
        matches: list = []
        seen_spans: set = set()
        n = len(tokens)

        def _emit(i: int, last: int, term: str, group: str, used_tags: list) -> None:
            span = (tokens[i][1], tokens[last][2], term)
            if span in seen_spans:
                return
            seen_spans.add(span)
            capitalized = raws[i][:1].isupper()
            low = self._low_confidence(term)
            matches.append(Match(
                term=term, group=group,
                start=tokens[i][1], end=tokens[last][2],
                suffixes=tuple(dict.fromkeys(used_tags)),
                capitalized=capitalized,
                low_confidence=low and not capitalized,
            ))

        for i in range(n):
            for stem, tags in candidates[i]:
                # tek kelimeli terimler — O(1) lookup
                for term, group in self.single_index.get(stem, ()):
                    _emit(i, i, term, group, list(tags))
                # çok kelimeli terimler — (ilk, ikinci) kovalarında O(1) lookup
                if i + 1 >= n:
                    continue
                for stem2, tags2 in candidates[i + 1]:
                    for tail, term, group in self.pair_index.get((stem, stem2), ()):
                        last = i + 1 + len(tail)
                        if last >= n:
                            continue
                        ok = True
                        used_tags = list(tags) + list(tags2)
                        for j, want in enumerate(tail, start=i + 2):
                            found = None
                            for s3, t3 in candidates[j]:
                                if s3 == want:
                                    found = t3
                                    break
                            if found is None:
                                ok = False
                                break
                            used_tags.extend(found)
                        if ok:
                            _emit(i, last, term, group, used_tags)
        # R6: yaygın kelime tek eşleşme + küçük harf → düşük güven (toplu doğrulama)
        self._apply_common_rule(matches)
        return matches

    def match_lines(self, lines: Iterable[str]) -> list:
        out: list = []
        offset = 0
        for line in lines:
            line = str(line)
            for m in self.match_text(line):
                out.append(Match(m.term, m.group, m.start + offset,
                                 m.end + offset, m.suffixes, m.capitalized,
                                 m.low_confidence))
            offset += len(line) + 1
        return out

    def _low_confidence(self, term: str) -> bool:
        key = normalize_term(term)
        return " " not in key and key in self.common_words

    def _apply_common_rule(self, matches: list) -> None:
        counts: dict = {}
        capitalized_terms: set = set()
        for m in matches:
            counts[m.term] = counts.get(m.term, 0) + 1
            if m.capitalized:
                capitalized_terms.add(m.term)
        for m in matches:
            if m.term in capitalized_terms:
                m.low_confidence = False
            elif counts.get(m.term, 0) >= 2:
                m.low_confidence = False


# ── Varsayılan duyusal-collision listesi (R6) ──────────────────────────────

DEFAULT_COMMON_WORDS = frozenset({
    "art", "ice", "cat", "party", "parties", "boss", "guild", "quest", "order",
    "system", "power", "blade", "sword", "shield", "master", "king", "queen",
    "world", "game", "player", "level", "skill", "magic", "tower", "gate",
    "school", "class", "team", "war", "peace", "light", "dark", "star", "moon",
    "sun", "rain", "snow", "fire", "water", "wind", "earth", "heart", "dream",
    "memory", "truth", "lie", "end", "beginning", "future", "past",
})


# ── Yüksek seviye API ──────────────────────────────────────────────────────

def filter_glossary_to_active(terms_by_group: dict, text_or_lines,
                              strict: bool = True,
                              common_words: Optional[frozenset] = None) -> dict:
    """
    Pre-scan süzmesi: yalnızca metinde GERÇEKTEN geçen terimler döner.
    (Eski OR-kelime kuralının yerine geçer — false positive yok.)
    """
    if isinstance(text_or_lines, str):
        text = text_or_lines
    else:
        text = "\n".join(str(l) for l in text_or_lines)
    matcher = TermMatcher(terms_by_group, common_words=common_words)
    matched_terms = set()
    for m in matcher.match_text(text):
        if strict and m.low_confidence:
            continue
        matched_terms.add(m.term)
    out: dict = {}
    for group, terms in (terms_by_group or {}).items():
        kept = [t for t in terms if t in matched_terms]
        if kept:
            out[group] = kept
    return out


def scan_and_filter(terms_by_group: dict, dialogue_lines,
                    strict: bool = True,
                    common_words: Optional[frozenset] = None) -> tuple:
    """(active_terms, stats) — akış (a)+(b): önce tara, sonra süz."""
    lines = [str(l) for l in (dialogue_lines or [])]
    active = filter_glossary_to_active(terms_by_group, lines,
                                       strict=strict, common_words=common_words)
    total = sum(len(v) for v in (terms_by_group or {}).values())
    active_count = sum(len(v) for v in active.values())
    return active, {
        "lines": len(lines), "total_terms": total,
        "active_terms": active_count,
        "saved_pct": round((1 - active_count / total) * 100, 1) if total else 0.0,
    }


def render_batch_injection(translations: dict, batch_lines,
                           max_per_cat: int = 10, max_chars: int = 900,
                           labels: Optional[dict] = None) -> str:
    """
    Batch içi enjeksiyon (akış d): yalnızca bu batch'teki terimler, önem
    puanlı sıralı (tam eşleşme > ek-sökümlü; çok kelimeli > tek kelime;
    tekrar sayısı). Tercüme edilmemiş (en==tr) satırlar atlanır.
    """
    source = "\n".join(str(l) for l in (batch_lines or []))
    if not source.strip() or not translations:
        return ""
    labels = labels or {
        "skills": "Yetenekler", "locations": "Lokasyonlar",
        "organizations": "Organizasyonlar", "items": "Eşyalar",
        "terminology": "Özel terimler",
    }
    lines_out = ["BATCH TERMBANK — yalnızca mevcut satırlardaki eşleşmeleri uygula:"]
    for category, label in labels.items():
        entries = translations.get(category) or {}
        if not isinstance(entries, dict) or not entries:
            continue
        matcher = TermMatcher({category: list(entries.keys())})
        matches = matcher.match_text(source)
        # önem: exact(0) > suffix(1); kelime sayısı↓; tekrar↓
        counts: dict = {}
        best: dict = {}
        for m in matches:
            counts[m.term] = counts.get(m.term, 0) + 1
            cur = best.get(m.term)
            if cur is None or (m.exact and not cur.exact):
                best[m.term] = m
        ranked = sorted(
            best.keys(),
            key=lambda t: (0 if best[t].exact else 1,
                           -len(t.split()), -counts.get(t, 0), t),
        )
        picked: list = []
        for term in ranked:
            tr = str(entries.get(term, "")).strip()
            if not tr or tr.casefold() == term.casefold():
                continue
            picked.append(f"{term} → {tr}")
            if len(picked) >= max_per_cat:
                break
        if picked:
            lines_out.append(f"{label}: " + "; ".join(picked))
    if len(lines_out) <= 1:
        return ""
    output: list = []
    for line in lines_out:
        candidate = "\n".join(output + [line])
        if len(candidate) > max_chars:
            break
        output.append(line)
    return "\n".join(output) if len(output) > 1 else ""
