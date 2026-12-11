"""
lang_detector.py — 10+ popüler dil için genel dil tanıma motoru
================================================================

`tr_lang_detector` (Türkçe-özel) yerine/yanına gelen, **tüm desteklenen
dilleri** aynı skorlama mantığıyla ayırt eden motordur.

Sinyaller (dil sınıfına göre ağırlıklandırılır):
  * **Sözlük isabeti**   — metindeki kelimelerin o dilin 50K frekans
                           sözlüğünde bulunma oranı  (lang_data/words_*.gz)
  * **Stopword isabeti** — dil'e özgü sık kelimeler ("ve", "the", "der"...)
  * **Özel karakterler** — 'çğıöşü' (tr), 'äöüß' (de), 'ñ' (es)...
                           gibi o alfabeye özgü karakter oranı
  * **Ek/sufiks sinyali** — "-tion" (en), "-lar/-ler" (tr), "-UNG" (de)...
  * **Yazı sistemi oranı** — Kiril (ru), Arap (ar), Kana (ja),
                           Hangul (ko), Han (zh) karakter oranı + karakter
                           kapsaması (CJK dillerinde token yok, char coverage)

API:
    language_score(text, "tr")   -> 0.0..1.0   (metin gerçekten Türkçe mi?)
    detect_language(text)        -> (kod, skor, {tüm skorlar})
    is_language(text, "de")      -> bool

Türkçe-özel geri uyumluluk için `tr_lang_detector.turkish_score()` artık
bu motoru çağırır (tek doğruluk kaynağı).
"""

from __future__ import annotations

import re
import threading
from typing import Dict, Optional, Tuple

from lang_registry import (
    LANGUAGES,
    LangSpec,
    resolve_lang,
    load_dictionary,
    _LATIN_ALL,
    _CYRILLIC,
    _ARABIC,
    _HIRAGANA,
    _KATAKANA,
    _CJK,
    _HANGUL,
)

# Kelime token'ları: harfler (unicode), rakam/punct yok
_TOKEN_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

# ── Char-coverage cache (CJK için) ─────────────────────────────────────────

_cov_cache: Dict[str, frozenset] = {}
_lock = threading.Lock()

# ── Rank-kontrastif kelime ağırlığı ────────────────────────────────────────
# Frekans listeleri Wikipedia/OpenSubtitles kaynaklı olduğundan İngilizce
# kelimeler (the, party, tonight...) HER dilin listesinde geçer — ama
# kendi dilinde sıraları 1-50, başkalarında 500-40000 arasında.
# Ağırlık = (diğer dillerdeki en iyi sıra) / (bu dildeki sıra):
#   * kendi dilinde çok üst sıradaysa ve başka dilde gerilerse → ~1.0
#   * her dilde aynı civardaysa → ~0 (ayırt edici değil)
#   * sadece bu dilde varsa → 1.0

from lang_registry import rank_of, _RANK_CUTOFF as _RANK_CUTOFF_INTERNAL  # noqa: E402

_ALL_CODES = ("tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh")
_CODE_IDX = {k: i for i, k in enumerate(_ALL_CODES)}
_rank_cache: Dict[str, tuple] = {}


def _rank_tuple(tok: str) -> tuple:
    """Token'ın 12 dildeki sırası (None = listede yok). Cache'li."""
    rt = _rank_cache.get(tok)
    if rt is None:
        rt = tuple(rank_of(k, tok) for k in _ALL_CODES)
        _rank_cache[tok] = rt
    return rt


def _token_weight(tok: str, kod: str) -> float:
    """Kelimenin `kod` diline ayırt edici gücü: 0.0 .. 1.0."""
    rt = _rank_tuple(tok)
    idx = _CODE_IDX.get(kod, -1)
    if idx < 0:
        return 0.0
    rL = rt[idx]
    if rL is None:
        return 0.0
    others = [r for i, r in enumerate(rt) if i != idx and r is not None]
    if not others:
        return 1.0  # sadece bu dilde var
    best = min(others)
    w = best / rL
    if w > 1.0:
        w = 1.0
    if rL > _RANK_CUTOFF_INTERNAL:
        # Nadir kendi-kelimeleri: tavanı kısıtla (isim vb. nötr kalsın)
        w = min(w, 0.6)
    return w


def _dict_chars(kod: str) -> frozenset:
    """Sözlükteki tüm harflerin kümesi (CJK coverage için)."""
    with _lock:
        c = _cov_cache.get(kod)
        if c is not None:
            return c
    chars = set()
    for w in load_dictionary(kod):
        for ch in w:
            if ch.isalpha():
                chars.add(ch)
    frozen = frozenset(chars)
    with _lock:
        _cov_cache[kod] = frozen
    return frozen


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


# ── Latin sınıfı skorlaması (tr, en, de, fr, es, pt, it) ──────────────────

def _score_latin(spec: LangSpec, text: str, tokens: list, letters: list) -> float:
    n_tok = len(tokens)
    if not tokens and not letters:
        return 0.0

    dict_weight = 0.0   # Rank-kontrastif sözlük ağırlığı
    stop_hits = 0
    suf_hits = 0
    for t in tokens:
        dict_weight += _token_weight(t, spec.kod)
        if t in spec.stopwords:
            stop_hits += 1
        if spec.suffixes and any(t.endswith(s) for s in spec.suffixes):
            suf_hits += 1

    uniq_hits = sum(1 for c in letters if c in spec.unique_chars)
    uniq_ratio = uniq_hits / len(letters) if letters else 0.0

    if n_tok:
        raw = (1.0 * dict_weight + 1.6 * stop_hits + 0.4 * suf_hits) / n_tok
    else:
        raw = 0.0

    # Özel karakter bonusu: ~%6+ oran native metinde anlamlı katkı verir
    raw += min(0.45, uniq_ratio * 7.0)

    # Kısa metin belirsizliği: çok az token varsa skoru aşağı çek
    if n_tok == 1:
        raw *= 0.75
    elif n_tok == 2:
        raw *= 0.85

    # Native tipik aralık ~0.9-1.4, yabancı ~0.15-0.4 → 0..1'e normalize
    return _clamp(raw / 1.35)


# ── Yazı sistemi sınıfları ─────────────────────────────────────────────────

def _score_cyrillic(spec: LangSpec, text: str, tokens: list, letters: list) -> float:
    if not letters:
        return 0.0
    ratio = sum(1 for c in letters if c in _CYRILLIC) / len(letters)
    if ratio < 0.50:  # Kiril baskın değilse Rusça olamaz
        return _clamp(ratio * 0.2)
    dic = load_dictionary(spec.kod)
    cyr_tokens = [t for t in tokens if t and t[0] in _CYRILLIC]
    if not cyr_tokens:
        return _clamp(ratio * 0.4)
    dict_hits = sum(1 for t in cyr_tokens if t in dic)
    stop_hits = sum(1 for t in cyr_tokens if t in spec.stopwords)
    raw = (0.50 * ratio
           + 0.40 * (dict_hits / len(cyr_tokens))
           + 0.30 * min(1.0, stop_hits / max(1, len(cyr_tokens) * 0.25)))
    return _clamp(raw)


def _score_arabic(spec: LangSpec, text: str, tokens: list, letters: list) -> float:
    if not letters:
        return 0.0
    ratio = sum(1 for c in letters if c in _ARABIC) / len(letters)
    if ratio < 0.50:
        return _clamp(ratio * 0.2)
    dic = load_dictionary(spec.kod)
    ar_tokens = [t for t in tokens if t and t[0] in _ARABIC]
    if not ar_tokens:
        return _clamp(ratio * 0.4)
    dict_hits = sum(1 for t in ar_tokens if t in dic)
    stop_hits = sum(1 for t in ar_tokens if t in spec.stopwords)
    raw = (0.50 * ratio
           + 0.40 * (dict_hits / len(ar_tokens))
           + 0.30 * min(1.0, stop_hits / max(1, len(ar_tokens) * 0.25)))
    return _clamp(raw)


def _score_cjk(spec: LangSpec, text: str, kind: str) -> float:
    """
    kind: 'ja' | 'zh' | 'ko'
    Token yok — karakter oranı + sözlük karakter kapsaması.
    """
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    n = len(letters)
    kana = sum(1 for c in letters if c in _HIRAGANA or c in _KATAKANA)
    han = sum(1 for c in letters if c in _CJK)
    hang = sum(1 for c in letters if c in _HANGUL)
    cov_set = _dict_chars(spec.kod)
    cov = sum(1 for c in letters if c in cov_set) / n

    if kind == "ja":
        kana_r, han_r = kana / n, han / n
        if kana_r < 0.05 and han_r < 0.30:
            return 0.0
        raw = 0.45 * kana_r + 0.25 * min(1.0, han_r * 1.4) + 0.30 * cov
        # Kana yoksa Çince ile karışır; kana varsa kesin Japonca
        if kana_r > 0.10:
            raw = max(raw, 0.55 + 0.4 * min(1.0, raw))
        return _clamp(raw)

    if kind == "zh":
        han_r = han / n
        if han_r < 0.30:
            return 0.0
        # Kana varsa Japonca'dır — Çince skorunu ciddi bastır
        penalty = 0.15 if kana / n > 0.05 else 1.0
        raw = (0.55 * han_r + 0.45 * cov) * penalty
        return _clamp(raw)

    if kind == "ko":
        hang_r = hang / n
        if hang_r < 0.30:
            return 0.0
        raw = 0.65 * hang_r + 0.35 * cov
        return _clamp(raw)

    return 0.0


# ── Ana skorlayıcı ─────────────────────────────────────────────────────────

_SCRIPT_KIND = {"ja": "ja", "zh": "zh", "ko": "ko"}


def language_score(text: str, lang) -> float:
    """
    Metnin `lang` dilinde olduğunu ölçer: 0.0 (kesinlikle değil) .. 1.0 (evet).

    lang: ISO kod ('tr') veya ad ('Turkish', 'Türkçe') olabilir.
    """
    spec = resolve_lang(lang) if not isinstance(lang, LangSpec) else lang
    if spec is None or not text or not text.strip():
        return 0.0

    try:
        tokens = [t.lower() for t in _TOKEN_RE.findall(text)]
        letters = [c for c in text if c.isalpha()]

        if spec.char_class in ("latin",):
            return _score_latin(spec, text, tokens, letters)
        if spec.char_class == "cyrillic":
            return _score_cyrillic(spec, text, tokens, letters)
        if spec.char_class == "arabic":
            return _score_arabic(spec, text, tokens, letters)
        if spec.char_class in ("kana", "han", "hangul"):
            return _score_cjk(spec, text, _SCRIPT_KIND.get(spec.kod, spec.char_class))
        return 0.0
    except Exception:
        return 0.0


def detect_language(text: str) -> Tuple[Optional[str], float, Dict[str, float]]:
    """
    Metnin hangi dilde olduğunu tahmin eder.
    Returns: (kod | None, en_iyi_skor, {kod: skor})
    """
    if not text or not text.strip():
        return None, 0.0, {}
    scores: Dict[str, float] = {}
    for kod in ("tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh"):
        scores[kod] = language_score(text, kod)
    best = max(scores, key=scores.get)
    return best, scores[best], scores


def is_language(text: str, lang, threshold: float = 0.40) -> bool:
    """Metin `lang` dilinde mi? (varsayılan eşik 0.40)"""
    return language_score(text, lang) >= threshold


# ── Geri uyumluluk: Türkçe API ─────────────────────────────────────────────

def turkish_score(text: str) -> float:
    """[BACK-COMPAT] tr_lang_detector.turkish_score ile aynı imza."""
    return language_score(text, "tr")


def is_turkish(text: str, threshold: float = 0.40) -> bool:
    """[BACK-COMPAT] Metin Türkçe mi?"""
    return is_language(text, "tr", threshold)


if __name__ == "__main__":
    tests = [
        ("Bu cümle tamamen Türkçedir ve çeviri değildir.", "tr"),
        ("This sentence is completely in English language.", "en"),
        ("Das ist ein schöner Tag in der Stadt München.", "de"),
        ("C'est une belle journée à Paris avec ma famille.", "fr"),
        ("El niño está jugando en el jardín de la escuela.", "es"),
        ("O menino está brincando no jardim da escola.", "pt"),
        ("Il ragazzo sta giocando nel giardino della scuola.", "it"),
        ("Это красивый день в городе Москве с моей семьёй.", "ru"),
        "هذا يوم جميل في المدينة مع عائلتي".split("|")[0] if False else ("هذا يوم جميل في المدينة مع عائلتي", "ar"),
        ("今日は学校で友達と勉強しました。", "ja"),
        ("오늘 학교에서 친구와 함께 공부했어요.", "ko"),
        ("今天我在学校和朋友一起学习中文。", "zh"),
    ]
    print(f"{'Girdi':55s} {'Beklenen':8s} {'Skor':>6s}  {'Tespit':>7s}")
    ok = 0
    for text, want in tests:
        got_kod, got_score, allsc = detect_language(text)
        s = language_score(text, want)
        mark = "OK " if got_kod == want else "FAIL"
        if got_kod == want:
            ok += 1
        print(f"{text[:52]:55s} {want:8s} {s:6.2f}  {got_kod:>4s}/{got_score:.2f} {mark}")
    print(f"\n{ok}/{len(tests)} doğru tespit")
