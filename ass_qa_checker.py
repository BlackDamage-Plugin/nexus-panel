#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ass_qa_checker.py — Post-Çeviri Kalite Doğrulama + Rescue Pass
===============================================================
subtitle_processor.py tarafından çağrılır. Ayrıca standalone çalışır.

Kullanım (modül):
    from ass_qa_checker import run_qa_rescue_pass
    qa_stats = run_qa_rescue_pass(subs, en_file, translator, prefs, output_path, report)

Kullanım (standalone):
    python ass_qa_checker.py TR_DOSYA [EN_DOSYA]
"""

import os, re, sys, json, time
from collections.abc import Mapping
from typing import Optional, List, Dict, Tuple

# ── Base dir ──────────────────────────────────────────────────────────────────
_HERE = os.path.dirname(os.path.abspath(__file__))
from nexus_diagnostics import configure_diagnostics, record
from provider_guard import ProviderHalt
from translation_report import (DEFAULT_JOURNAL_SUBFOLDER, redact_secrets,
                                report_file_paths, resolve_report_output_dir)
if __name__ == "__main__":
    configure_diagnostics("qa")

# ── Modül yükleme (lazy, graceful) ───────────────────────────────────────────
try:
    from ass_content_classifier import classify_line as _classify_line
    _ACC_OK = True
except Exception:
    _ACC_OK = False
    def _classify_line(text, style_name='', **kw):
        class _R:
            action = 'translate'; reason = 'fallback'; confidence = 0.5
        if re.search(r'\\p[1-9]', text): _R.action = 'skip'
        elif re.search(r'\\k[oKF]?\d+', text, re.I): _R.action = 'skip'
        return _R()

try:
    from tr_lang_detector import turkish_score as _turkish_score
    _TLD_OK = True
except Exception:
    _TLD_OK = False
    def _turkish_score(t): return 0.5

try:
    from romaji_detector import style_is_definitely_romaji as _rom_style_jp
    _ROM_OK = True
except Exception:
    _ROM_OK = False
    def _rom_style_jp(s): return False

try:
    from romaji_filter import is_romaji_sentence as _is_romaji_sentence
    _RF_OK = True
except Exception:
    _RF_OK = False
    def _is_romaji_sentence(t): return False

try:
    from translation_verifier import verify_translation as _verify_tr
    _VER_OK = True
except Exception:
    _VER_OK = False
    _verify_tr = None


# ── Hedef dil desteği: QA artık seçili hedef dili kontrol eder ─────────────
# (Eski davranış: sabit Türkçe. Artık prefs.target_language_code ne ise o.)
_TARGET_LANG = "tr"


def _set_target_lang(code) -> None:
    """QA'nın bakacağı hedef dili ayarla (ISO kod veya ad — ikisi de olur)."""
    global _TARGET_LANG
    try:
        from lang_registry import resolve_code
        _TARGET_LANG = resolve_code(code, "tr")
    except Exception:
        _TARGET_LANG = "tr"


def _tgt_score(text: str) -> float:
    """Metnin hedef dil skoru (0-1). Türkçe için eski kalibre skor korunur."""
    if _TARGET_LANG == "tr":
        return _turkish_score(text)
    try:
        from lang_detector import language_score
        return language_score(text, _TARGET_LANG)
    except Exception:
        return 0.5

try:
    from subtitle_processor import is_song_style_name as _song_style_fn
    _SONG_OK = True
except Exception:
    _SONG_OK = False
    def _song_style_fn(s): return any(k in s.lower() for k in ('sing','song','kara','music','lyric'))

try:
    import pysubs2 as _pysubs2
    _PS_OK = True
except ImportError:
    _pysubs2 = None
    _PS_OK = False

# ── Renk çıktısı (colorama) ──────────────────────────────────────────────────
try:
    from colorama import Fore, Style
    _COL = True
except ImportError:
    _COL = False
    class _Dummy:
        GREEN=YELLOW=CYAN=RED=RESET_ALL=MAGENTA=WHITE=''
    Fore = Style = _Dummy()

# ── Glossary yükleme (kelimeler + cümle seti) ────────────────────────────────
_PNOUNS_CACHE:  Dict[str, set]       = {}   # kelime seti
_PHRASES_CACHE: Dict[str, frozenset] = {}   # cümle seti (küçük harf)

def _load_pnouns(anime_title: str, extra: list = None) -> set:
    """
    Kelime seti ve cümle seti yükler.
    Kaynaklar (öncelik sırasıyla):
      1. Termbase: EN=TR olanlar → gerçek özel isimler (Elucidator, Aincrad vb.)
      2. series_glossary.json: Fandom cache
      3. Evrensel Japonca/kısaltmalar
    """
    if anime_title in _PNOUNS_CACHE:
        return _PNOUNS_CACHE[anime_title]

    pn      = set()
    phrases = set()

    # ── 1. Termbase'den özel isimleri yükle (EN=TR → çevrilmez) ─────────────
    try:
        from termbase_manager import _split_title_season, TERMBASE_DIR as _TB_DIR
        import json as _json
        _clean_title, _snum = _split_title_season(anime_title)
        _safe = re.sub(r'[^a-z0-9]', '_', _clean_title.lower())[:50].rstrip('_')

        for _fname in (os.listdir(_TB_DIR) if _safe else []):
            if _fname.startswith(_safe) and _fname.endswith('.json'):
                try:
                    _path = os.path.join(_TB_DIR, _fname)
                    with open(_path, encoding='utf-8') as handle:
                        _data = _json.load(handle)
                    # 1. Terms
                    if isinstance(_data, dict) and 'terms' in _data:
                        for cat, mp in _data['terms'].items():
                            for en, tr in mp.items():
                                if en.lower().strip() == tr.lower().strip():
                                    tl = en.lower().strip()
                                    phrases.add(tl)
                                    pn.add(tl)
                                    for w in re.findall(r'[a-zA-Z]+', tl):
                                        if len(w) >= 2:
                                            pn.add(w)
                    # 2. Characters
                    if isinstance(_data, dict) and 'characters' in _data:
                        for entry in _data['characters']:
                            for part in re.findall(r'[A-Za-z][a-z]+', str(entry)):
                                if len(part) >= 3:
                                    pn.add(part.lower())
                    # 3. Flat dict (legacy/overrides)
                    if isinstance(_data, dict) and 'terms' not in _data and 'characters' not in _data:
                        for en, tr in _data.items():
                            if isinstance(tr, str) and en.lower().strip() == tr.lower().strip():
                                tl = en.lower().strip()
                                phrases.add(tl)
                                pn.add(tl)
                                for w in re.findall(r'[a-zA-Z]+', tl):
                                    if len(w) >= 2:
                                        pn.add(w)
                except Exception:
                    pass
    except Exception:
        pass


    # ── 2. series_glossary.json'dan oku ─────────────────────────────────────
    gpath = os.path.join(os.environ.get('NEXUS_USER_DIR') or _HERE,
                         'series_glossary.json')
    if os.path.exists(gpath):
        try:
            with open(gpath, 'r', encoding='utf-8') as handle:
                data = json.load(handle)
            title_stripped = _clean_title.lower().replace(' ','').replace('-','')

            best_entry = None
            best_terms = 0
            for k, v in data.items():
                k_clean = k.lower().replace(' ','').replace('-','')
                term_cnt = sum(len(lst) for lst in v.get('terms',{}).values())
                if k_clean == title_stripped and term_cnt > best_terms:
                    best_entry = v
                    best_terms = term_cnt

            if best_entry:
                for cat, lst in best_entry.get('terms', {}).items():
                    for term in lst:
                        t = term.strip()
                        if not t: continue
                        tl = t.lower()
                        phrases.add(tl)
                        pn.add(tl)
                        for w in re.findall(r"[a-zA-Z'\\-]+", tl):
                            if len(w) >= 2:
                                pn.add(w)
                                pn.add(w.replace('-','').replace("'",''))
        except Exception:
            pass

    # ── 3. Evrensel eklemeler ────────────────────────────────────────────────
    _univ = {'sensei','senpai','chan','kun','san','sama','hai',
             'ok','tv','pc','dvd','cm','bgm','op','ed','mc','sns'}
    pn.update(_univ)
    phrases.update(_univ)
    if extra:
        pn.update(w.lower() for w in extra)
        phrases.update(w.lower() for w in extra)

    _PNOUNS_CACHE[anime_title]  = pn
    _PHRASES_CACHE[anime_title] = frozenset(phrases)
    return pn



def _load_phrases(anime_title: str) -> frozenset:
    """Cümle setini döndürür (eğer _load_pnouns çağrıldıysa hazırdır)."""
    if anime_title not in _PHRASES_CACHE:
        _load_pnouns(anime_title)
    return _PHRASES_CACHE.get(anime_title, frozenset())


# ── Yardımcı: temizleme ───────────────────────────────────────────────────────
_TAG_RE = re.compile(r'\{[^{}]*\}')

def _strip(t: str) -> str:
    if not isinstance(t, str):
        return ''
    return _TAG_RE.sub('', t).replace('\\N', ' ').replace('\\n', ' ').strip()


_NUMERIC_LIST_RE = re.compile(r'^\s*\d+[.\)]\s+')
_MISSING = object()
_LEADING_TAG_RE = re.compile(r'^(?:\s*\{[^{}]*\})*')
_ASS_BLOCK_RE = re.compile(r'\{[^{}]*\}')
_STATIC_ASS_TAG_RE = re.compile(
    r"\\(?:fad\(\s*\d+\s*(?:,\s*\d+\s*)?\)|an[1-9]|[ibus][01]|"
    r"b[1-9]\d*|bord[-+]?\d+(?:\.\d+)?|shad[-+]?\d+(?:\.\d+)?|"
    r"be[0-9]+|blur[0-9]+(?:\.[0-9]+)?|fs[-+]?\d+(?:\.\d+)?|"
    r"fsp[-+]?\d+(?:\.\d+)?|fn[^\\{}]+|[1-4]?c&H[0-9A-Fa-f]{1,8}&?|"
    r"alpha&H[0-9A-Fa-f]{1,8}&?|[1-4]a&H[0-9A-Fa-f]{1,8}&?|q[0-3]|r)",
    re.IGNORECASE,
)


def _is_static_ass_block(block: str) -> bool:
    """Validate a block's static tags incrementally instead of with a
    backtracking ``(...)+`` expression over whitespace-bearing font names.
    """
    if len(block) < 3 or block[0] != "{" or block[-1] != "}":
        return False
    inner = block[1:-1]
    cursor = 0
    matched = False
    while cursor < len(inner):
        while cursor < len(inner) and inner[cursor].isspace():
            cursor += 1
        if cursor == len(inner):
            break
        if inner[cursor] != "\\":
            return False
        tag = _STATIC_ASS_TAG_RE.match(inner, cursor)
        if tag is None:
            return False
        cursor = tag.end()
        if cursor < len(inner) and not (inner[cursor].isspace() or inner[cursor] == "\\"):
            return False
        matched = True
    return matched

def _visible_text(text: str) -> str:
    text = _strip(text) if isinstance(text, str) else ''
    text = re.sub(r'<[^<>]+>', '', text)
    return text.replace('\\h', ' ').replace('\\H', ' ').strip()


def strip_ai_numeric_prefix(source: str, translated=_MISSING) -> str:
    """Remove an AI-added list marker, but preserve source-owned numbering/tags."""
    if translated is _MISSING:
        source, translated = '', source
    if not isinstance(translated, str):
        return ''
    if _NUMERIC_LIST_RE.match(_visible_text(source)):
        return translated
    leading = _LEADING_TAG_RE.match(translated).group(0)
    remainder = translated[len(leading):]
    return leading + _NUMERIC_LIST_RE.sub('', remainder, count=1)


# Private spelling is convenient for callers that used QA cleanup helpers.
_strip_ai_numeric_prefix = strip_ai_numeric_prefix


def _rescue_prefix(text: str) -> Optional[str]:
    """Return only a safe leading ASS prefix; never move inline/timed controls."""
    if not isinstance(text, str):
        return None
    from subtitle_safety import protect_inline
    check = protect_inline(text, dialect='ass')
    if check.reason:
        return None
    if not any(kind == 'opaque' for kind, _ in check.parts):
        return ''
    start = 0
    while start < len(text) and text[start] in ' \t':
        start += 1
    cursor = start
    while cursor < len(text):
        block = _ASS_BLOCK_RE.match(text, cursor)
        if not block:
            break
        if not _is_static_ass_block(block.group(0)):
            return None
        cursor = block.end()
        while cursor < len(text) and text[cursor] in ' \t':
            cursor += 1
    if cursor == start or cursor == len(text):
        return None
    remainder = text[cursor:]
    remainder_check = protect_inline(remainder, dialect='ass')
    if remainder_check.reason or any(kind == 'opaque' for kind, _ in remainder_check.parts):
        return None
    return text[:cursor]


def _translation_payload(translated: str, source: str) -> str:
    """Remove only an exact source-owned leading prefix from a model echo."""
    if not isinstance(translated, str):
        return ''
    prefix = _rescue_prefix(source)
    if prefix:
        # A model may put its list number before the original tag as well.
        candidate = strip_ai_numeric_prefix(source, translated)
        source_tags = ''.join(_ASS_BLOCK_RE.findall(prefix))
        candidate_tags = ''.join(_ASS_BLOCK_RE.findall(_LEADING_TAG_RE.match(candidate).group(0)))
        if source_tags and candidate_tags == source_tags:
            leading = _LEADING_TAG_RE.match(candidate).group(0)
            return candidate[len(leading):]
        if translated.startswith(prefix):
            return translated[len(prefix):]
    return translated


def _dedup_key(t: str) -> str:
    return _strip(t).lower()

def _all_pnouns(text: str, pn: set, phrases: frozenset = None) -> bool:
    """
    Metnin tamamı özel isimlerden mi oluşuyor?
    2 Aşama:
    1. Çok kelimeli terimleri çıkar (Tokyo Blade, Aqua Hoshino vb.) — greedy, uzundan kısaya
    2. Kalan kısım sadece bilinen kelimelerden mi?
    """
    raw = text.strip()
    if not raw: return True
    raw_lower = raw.lower()

    # Aşama 1: Çok kelimeli phrase'leri çıkar
    if phrases:
        remaining = raw_lower
        for ph in sorted(phrases, key=len, reverse=True):  # en uzun önce
            if len(ph) >= 3 and ph in remaining:
                remaining = remaining.replace(ph, ' ')
        remaining = re.sub(r"[^a-z0-9\u00c0-\u024f]+", ' ', remaining).strip()
        if not remaining:
            return True
        rem_words = [w for w in remaining.split() if len(w) >= 2]
        if rem_words and all(w in pn for w in rem_words):
            return True

    # Aşama 2: Kelime bazında kontrol
    words = re.findall(r"[a-zA-Z]+", raw_lower)
    sig   = [w for w in words if len(w) >= 2]
    return bool(sig) and all(w in pn for w in sig)


_TR_COMMON_WORDS = frozenset([
    # Zamirler
    'ben','sen','o','biz','siz','onlar','benim','senin','onun','bizim',
    'sizi','bana','sana','bize','size','onu','bunu','beni','seni',
    # Temel kelimeler
    'bir','bu','su','ne','kim','var','yok','da','de','mi','mu','mu',
    'ama','ile','icin','kadar','gibi','daha','cok','az','bile','hep',
    'evet','hayir','tamam','peki','iyi','kotu','buyuk','kucuk','geri',
    've','veya','ya','hem','ise','ki','diye','olarak','artik','zaten',
    'yani','sonra','once','simdi','zaman','burada','orada','neden','nasil',
    # Fiiller (emir/genis/gecmis)
    'gel','git','ver','al','bak','dur','bekle','yap','de','bil','kal',
    'git','gel','bak','sor','san','tut','calis','gul','agla','sus',
    # Fiil cekimleri
    'istiyorum','gidiyorum','geliyorum','yapiyorum','biliyorum','goruyorum',
    'istedi','geldi','gitti','yapti','aldi','verdi','dedi','bildi','gordu',
    'yapabilirim','gidebilirim','gelebilirim','bilebilirim','gorebilirim',
    'yapamam','gidemem','gelemem','bilemem','goremem',
    'yapacak','gidecek','gelecek','bilecek','gorecek',
    # Yaygin isimler/zarflar
    'temelde','aslinda','belki','kesinlikle','tabii','elbette','mutlaka',
    'hemen','simdi','sonra','once','yine','tekrar','artik','hala','hic',
    'cok','biraz','fazla','daha','en','hem','bile','sadece','ancak',
    'nerede','nasil','neden','ne','kim','hangi','kac','ne kadar',
    # Selamlama/gunluk
    'selam','merhaba','hosgeldin','gule','sagol','tesekkur','ozur',
    'tamam','peki','hay','vay','aman','yahu','lan','be','ya','ha',
    # Ozel (bu projede gelen)
    'kalbini','yerdim','gibilerle','yapmak','bilmek','gelmek',
    'etmek','olmak','demek','gitmek','almak','vermek','bakmak',
])

_AI_REFUSE_PATTERNS = [
    'i am an ai', 'i\'m an ai', 'as an ai', 'i cannot translate',
    'i am unable', 'this line is already', 'already in turkish',
    'already translated', 'the text is already', 'this is already',
    'cannot provide', 'i apologize', 'i\'m sorry, but',
    're-translate', 'retranslate', 'this text is in turkish',
]

def _is_ai_refuse(text: str) -> bool:
    """AI'nin meta/refuse cevabi mi diye kontrol eder."""
    tl = text.strip().lower()
    return any(pat in tl for pat in _AI_REFUSE_PATTERNS)


# Rescue'ya hic gitmemesi gereken marker/kod satirlar
_SKIP_MARKER_RE = re.compile(
    r'^[#@]\d+$'           # #3, #13, @5 gibi kodlar
    r'|^\d+[.):]?$'         # 1, 2., 3: gibi sadece rakam
    r'|^[.!?,;:\-\'"]+$'    # Sadece noktalama
    r'|^[\u266a\u266b\u2605\u2606]+$'  # Sadece muzik notalari
)

def _is_skip_marker(text: str) -> bool:
    """Rescue'ya gitmemesi gereken kod/marker satirlari tespit eder."""
    raw = text.strip()
    return bool(_SKIP_MARKER_RE.match(raw))


def _is_valid_translation(original: str, translated: str) -> bool:
    r"""
    Ceviri sonucunu dogrular. Asagidaki durumlarda REJECT eder:
    1. ASS tag iceriyorsa ({\an8}, {\pos...} vb.)
    2. Orijinalin 3x'inden uzunsa (AI hallusinasyon)
    3. Cok satir iceriyorsa ama orijinal tek satirsa
    """
    if not translated or not translated.strip():
        return False
    # ASS tag kontrolu
    if re.search(r'\{\\[^{}]+\}', translated):
        return False
    # Uzunluk kontrolu: ceviri orijinalin 3 katindan uzunsa red
    orig_len = len(original.strip())
    tr_len   = len(translated.strip())
    if orig_len > 0 and tr_len > orig_len * 3 and tr_len > 80:
        return False
    # Satir sayisi kontrolu: orijinal 1 satirsa ceviri 1-2 satir olmali
    orig_lines = original.count('\n') + 1
    tr_lines   = translated.count('\n') + 1
    if orig_lines == 1 and tr_lines > 3:
        return False
    return True


_COMMON_EN_WORDS_TO_TRANSLATE = frozenset({
    "yes", "no", "go", "stop", "wait", "look", "listen", "run", "come", 
    "help", "kill", "die", "left", "right", "please", "thanks", "hello", 
    "hi", "sorry", "sure", "why", "what", "who", "when", "where", "how", 
    "maybe", "perhaps", "indeed", "correct", "fine", "okay", "ok", 
    "good", "bad", "great", "awesome", "beautiful", "really", "seriously",
    "dammit", "shit", "fuck", "damn", "he", "she", "it", "they", "we",
    "you", "i", "me", "him", "her", "us", "them", "my", "your", "his",
    "our", "their", "this", "that", "these", "those", "here", "there",
    "up", "down", "in", "out", "on", "off", "over", "under", "again",
    "then", "now", "later", "never", "always", "sometimes", "often"
})

def _is_proper_noun_line(raw: str) -> bool:
    """
    Metnin sadece özel isimler, selamlamalar ve noktalama işaretlerinden
    oluşup oluşmadığını denetler (örn: "Yuuto!", "Hey, Issei!", "Rias-sama!").
    Çevrilmesi gereken genel İngilizce kelimeleri/zamirleri filtreler.
    """
    words = re.findall(r"[a-zA-Z]+", raw)
    if not words:
        return False
    allowed_particles = {"hey", "oh", "ah", "uh", "chan", "kun", "san", "sama"}
    for w in words:
        wl = w.lower()
        if wl in allowed_particles:
            continue
        if not w[0].isupper():
            return False
        if wl in _COMMON_EN_WORDS_TO_TRANSLATE:
            return False
    return True


def _is_turkish_ev(text: str, style: str, pn: set, phrases: frozenset = None) -> bool:
    """
    Metin HEDEF DİLDE mi (çevrilmiş sayılır)?
    Hedef Türkçe ise eski Türkçe sinyalleri korunur; başka dil ise
    lang_detector ile o dil kontrol edilir.
    """
    raw = _strip(text)
    if not raw: return True
    if _TARGET_LANG == "tr" and re.search(r'[ğşçöüıİĞŞÇÖÜ]', raw):
        return True  # Turkce ozel karakter
    if _is_proper_noun_line(raw): return True
    if _all_pnouns(raw, pn, phrases): return True
    if _rom_style_jp(style): return True
    if _is_romaji_sentence(raw): return True
    if _TARGET_LANG == "tr":
        # Ozel karakter icermeyen yaygin Turkce kelimeleri kontrol et
        words_lc = [w.lower() for w in re.findall(r'[a-zA-Z]+', raw) if len(w) >= 2]
        if words_lc and all(w in _TR_COMMON_WORDS or w in pn for w in words_lc):
            return True
        sc = _turkish_score(raw)
        th = 0.12 if len(raw.split()) <= 2 else 0.18
    else:
        sc = _tgt_score(raw)
        th = 0.30 if len(raw.split()) <= 2 else 0.40
    return sc >= th


# ── ANA FONKSİYON ─────────────────────────────────────────────────────────────
def run_qa_rescue_pass(
    pysubs2_subs,           # pysubs2.SSAFile objesi (bellekte, henüz değişebilir)
    en_file_path: str,      # Kaynak EN dosyası
    translator,             # subtitle_processor'daki translator nesnesi
    prefs: dict,
    output_path: str,       # TR çıktı dosyasının yolu (yeniden kaydetmek için)
    report=None,            # TranslationReport nesnesi (varsa)
    anime_title: str = '',
    verbose: bool = True,
    save_output: bool = False,  # Only the pipeline's validated writer may save.
) -> dict:
    """Rescue plain dialogue in memory; the pipeline validates and publishes it.

    Complex/timed cues are excluded. Direct pysubs2 serialization is disabled:
    it would rewrite unrelated headers, styles, unknown fields and metadata.
    Returns: {'rescued':int, 'remaining':int, 'signs_missed':int, 'total_checked':int}
    """
    if save_output:
        raise ValueError('QA cannot save directly; publish with the source-preserving writer')
    if pysubs2_subs is None:
        return {}
    if not isinstance(prefs, Mapping):
        prefs = {}
    try:
        pysubs2_subs = list(pysubs2_subs)
    except Exception:
        return {}

    # Hedef dil: prefs'tan (çok dilli QA desteği)
    try:
        _set_target_lang(prefs.get('target_language_code')
                         or prefs.get('target_lang') or 'tr')
    except Exception:
        _set_target_lang('tr')

    _title = anime_title or prefs.get('media_title', '') or ''
    pn      = _load_pnouns(_title)
    phrases = _load_phrases(_title)

    # ── Termbase TR değerlerini bilinen Türkçe kelimelere ekle ───────────────
    # Tüm JSON dosyalarındaki (base, chars, overrides, season) TR karşılıklarını
    # pn setine ekler. Böylece çevrilmiş özel isimler/terimler Türkçe kabul edilir.
    try:
        from termbase_manager import _split_title_season, TERMBASE_DIR as _TB_DIR
        _ct, _sn = _split_title_season(_title)
        _safe2 = re.sub(r'[^a-z0-9]', '_', _ct.lower())[:50].rstrip('_')
        for _fname in (os.listdir(_TB_DIR) if _safe2 else []):
            if _fname.startswith(_safe2) and _fname.endswith('.json'):
                try:
                    _path = os.path.join(_TB_DIR, _fname)
                    with open(_path, encoding='utf-8') as handle:
                        _data = json.load(handle)
                    # 1. Terms
                    if isinstance(_data, dict) and 'terms' in _data:
                        for cat, mp in _data['terms'].items():
                            for _en, _tr in mp.items():
                                if isinstance(_tr, str):
                                    for _w in re.findall(r'[a-zA-ZğşçöüıİĞŞÇÖÜ]+', _tr.lower()):
                                        if len(_w) >= 2:
                                            pn.add(_w)
                    # 2. Characters
                    if isinstance(_data, dict) and 'characters' in _data:
                        for _c in _data['characters'].values():
                            if isinstance(_c, str):
                                for _w in re.findall(r'[a-zA-ZğşçöüıİĞŞÇÖÜ]+', _c.lower()):
                                    if len(_w) >= 2:
                                        pn.add(_w)
                    # 3. Flat dict (overrides)
                    if isinstance(_data, dict) and 'terms' not in _data and 'characters' not in _data:
                        for _key, _val in _data.items():
                            if isinstance(_val, str):
                                for _w in re.findall(r'[a-zA-ZğşçöüıİĞŞÇÖÜ]+', _val.lower()):
                                    if len(_w) >= 2:
                                        pn.add(_w)
                except Exception:
                    pass
    except Exception:
        pass


    # ── EN kaynak dosyasını yükle → timestamp bazında karşılaştırma ──────────
    # TR satır metni != EN satır metni ise → KESİN çevrilmiş (dil dedektörü gerek yok)
    _en_map: Dict[int, str] = {}   # start_ms → temiz EN metin
    if en_file_path and os.path.exists(en_file_path) and _PS_OK:
        try:
            _en_subs = _pysubs2.load(en_file_path, encoding='utf-8-sig')
            for _ev in _en_subs:
                if getattr(_ev, 'type', '') == 'Dialogue':
                    _en_map[_ev.start] = _strip(_ev.text).strip().lower()
        except Exception:
            pass

    if verbose:
        print(f"{Fore.CYAN}\n   [QA-Rescue] Post-çeviri kalite kontrolü başlıyor...{Style.RESET_ALL}")
        print(f"   [QA-Rescue] Glossary: {len(pn)} kelime, {len(phrases)} çok kelimeli terim | "
              f"EN karşılaştırma: {len(_en_map)} satır yüklendi.")

    # ── Adım 1: Untranslated ve kaçırılan sign'ları bul ──────────────────────
    candidates_untr:  List[Tuple[object, str]] = []  # (ev_obj, clean_text)
    candidates_sign:  List[object]             = []  # Comment ama çevrilmesi gereken
    qa_untranslated_report = []
    qa_signs_report        = []

    for ev in pysubs2_subs:
        text  = getattr(ev, 'text', '') or ''
        style = getattr(ev, 'style', '') or ''
        if not isinstance(text, str):
            continue
        if not isinstance(style, str):
            style = str(style)
        # Only plain text and a fixed, static leading ASS prefix are eligible.
        # Inline/timed controls and malformed cues retain their original layout.
        from subtitle_safety import protect_inline as _protect_rescue
        if _rescue_prefix(text) is None:
            continue

        # Comment → sadece sign tespiti
        if getattr(ev, 'type', '') == 'Comment':
            raw = _strip(text)
            if not raw or len(raw) < 4: continue
            if _all_pnouns(raw, pn, phrases): continue
            if _song_style_fn(style) or _rom_style_jp(style): continue
            cr = _classify_line(text, style_name=style)
            if getattr(cr, 'action', 'translate') in ('translate', 'translate_sign'):
                if not _is_turkish_ev(text, style, pn, phrases):
                    candidates_sign.append(ev)
                    qa_signs_report.append({
                        'start': str(getattr(ev, 'start', '')), 'style': style,
                        'text': text[:120], 'action': getattr(cr, 'action', 'translate')
                    })
            continue

        # Dialogue → ass_content_classifier ile sınıflandır
        cr = _classify_line(text, style_name=style)
        if getattr(cr, 'action', 'translate') == 'skip':
            continue

        raw = _strip(text)
        if not raw: continue
        if _is_skip_marker(raw): continue   # #3, #13, rakamlar vb. marker → atla
        if _all_pnouns(raw, pn, phrases): continue

        # ── EN KAYNAK KARŞILAŞTIRMASI (en güçlü kontrol) ──────────────────────
        # Aynı timestamp'deki EN metin ile karşılaştır.
        # TR metin != EN metin → KESİN çevrilmiş, rescue'ya ekleme.
        if _en_map:
            _en_src = _en_map.get(getattr(ev, 'start', ''), '')
            _tr_raw = raw.strip().lower()
            if _en_src and _tr_raw and _tr_raw != _en_src:
                continue  # Farklı → zaten çevrilmiş, atla
        # ─────────────────────────────────────────────────────────────────────

        if not _is_turkish_ev(text, style, pn, phrases):
            try:
                sc = float(_tgt_score(raw))
            except (TypeError, ValueError):
                sc = 0.0
            candidates_untr.append((ev, raw))
            qa_untranslated_report.append({
                'start': str(getattr(ev, 'start', '')), 'style': style,
                'text': text[:120], 'score': round(sc, 3)
            })

    # ── Adım 2: Kaçırılan Sign'ları Dialogue'a dönüştür ve rescue'ya ekle ──
    if candidates_sign and prefs.get('qa_rescue_signs', True):
        for _sev in candidates_sign:
            raw = _strip(_sev.text)
            if raw:
                _sev.type = 'Dialogue'       # Comment → Dialogue yaparak aktif et
                candidates_untr.append((_sev, raw))

    total_checked = len(candidates_untr)

    if verbose:
        if total_checked == 0:
            print(f"{Fore.GREEN}   [QA-Rescue] ✓ Tüm satırlar çevrilmiş — kurtarma gerekmedi.{Style.RESET_ALL}")
        else:
            print(f"{Fore.YELLOW}   [QA-Rescue] {total_checked} çevrilmemiş satır bulundu → kurtarma başlıyor...{Style.RESET_ALL}")
            print(f"   [QA-Rescue] {len(candidates_sign)} kaçırılan sign Dialogue'a dönüştürüldü.")

    if total_checked == 0 or translator is None:
        reason = ('Tüm satırlar çevrilmiş; kurtarma gerekmedi' if not total_checked else
                  'Çevirmen yok; kurtarma yapılamadı')
        code = 'no_candidates' if not total_checked else 'translator_unavailable'
        rescue_stats = {'reason': reason, 'reason_code': code, 'rescued': 0,
                        'remaining': total_checked, 'total_checked': total_checked,
                        'signs_missed': len(candidates_sign)}
        _finalize_qa_report(report, output_path, qa_untranslated_report,
                            qa_signs_report, [], pysubs2_subs, rescue_stats)
        return {'rescued': 0, 'remaining': total_checked, 'signs_missed': len(candidates_sign),
                'total_checked': total_checked}

    # ── Adım 3: DEDUP — Aynı metni grupla, tek temsilci çevir ────────────────
    dedup: Dict[str, List[object]] = {}  # clean_key → [ev_obj, ...]
    for ev, clean in candidates_untr:
        key = clean.strip().lower()
        if key not in dedup:
            dedup[key] = []
        dedup[key].append(ev)

    unique_items = [(key, group[0], group) for key, group in dedup.items()]
    skipped_dedup = total_checked - len(unique_items)

    if verbose and skipped_dedup > 0:
        print(f"{Fore.GREEN}   [QA-DEDUP] {skipped_dedup} kopya birleştirildi "
              f"({len(unique_items)} unique metin çevrilecek){Style.RESET_ALL}")

    # ── Adım 4: Unique metinleri çevir ───────────────────────────────────────
    rescued     = 0
    still_en    = 0
    qa_vfail    = []
    rescue_errors = 0

    for clean_key, rep_ev, group in unique_items:
        raw_text = _strip(rep_ev.text)
        try:
            _subtitle_line = getattr(translator, 'translate_subtitle_line', None)
            if _subtitle_line is None:
                _subtitle_line = translator.translate_single_line
            translated = _subtitle_line(raw_text, retries=3)
        except ProviderHalt:
            raise  # Never resend a denied subtitle or keep rescuing other cues.
        except Exception as ex:
            rescue_errors += 1
            if report is not None and hasattr(report, 'add_ai_error'):
                try:
                    report.add_ai_error('QA-Rescue', ex)
                except Exception:
                    pass
            if verbose:
                print(f"{Fore.RED}     [QA-Rescue] HATA ({type(ex).__name__}); içerik gizli{Style.RESET_ALL}")
            still_en += len(group)
            time.sleep(0.5)
            continue

        if not isinstance(translated, str) or not translated.strip():
            still_en += len(group)
            continue
        if redact_secrets(translated) != translated:
            still_en += len(group)
            continue
        translated = _translation_payload(translated, rep_ev.text)
        translated = strip_ai_numeric_prefix(rep_ev.text, translated)
        if not translated or translated.strip().lower() == raw_text.strip().lower():
            if verbose:
                print(f"{Fore.CYAN}     [QA-Rescue] Değişmedi (içerik gizli){Style.RESET_ALL}")
            still_en += len(group)
            time.sleep(0.5)
            continue

        # AI meta/refuse cevabi filtrele
        if _is_ai_refuse(translated):
            if verbose:
                print(f"{Fore.YELLOW}     [QA-Rescue] Yanıt kullanılamadı → kaynak korundu (içerik gizli){Style.RESET_ALL}")
            still_en += len(group)
            time.sleep(0.5)
            continue

        # An API must not create new instructions even for a formerly plain
        # line. The writer checks again before the final atomic publication.
        _translated_check = _protect_rescue(translated, dialect='ass')
        if (_translated_check.reason or '\n' in translated or '\r' in translated or
                any(kind == 'opaque' for kind, _ in _translated_check.parts)):
            still_en += len(group)
            continue

        # Ceviri gecerlilik kontrolu: ASS tag, 3x uzunluk, cok satir
        if not _is_valid_translation(raw_text, translated):
            if verbose:
                print(f"{Fore.RED}     [QA-Rescue] GECERSIZ ceviri (tag/uzunluk) → kaynak korundu (içerik gizli){Style.RESET_ALL}")
            still_en += len(group)
            time.sleep(0.5)
            continue

        # Restore each event's own leading static prefix; never copy the model's tags.
        for ev in group:
            prefix = _rescue_prefix(ev.text) or ''
            ev.text = prefix + strip_ai_numeric_prefix(ev.text, translated)

        rescued += len(group)
        if verbose:
            print(f"{Fore.GREEN}     [QA-Rescue OK] İçerik gizli (+{len(group)-1} kopya){Style.RESET_ALL}")
        time.sleep(0.8)  # Rate limit koruması

    # Publication is owned by the pipeline after its source-event validation.
    # Özet
    if verbose:
        print(f"{Fore.CYAN}   [QA-Rescue] Sonuç: {rescued}/{total_checked} kurtarıldı, "
              f"{still_en} hâlâ İngilizce{Style.RESET_ALL}")

    # ── Adım 6: Rapor verilerini doldur ve HTML'e enjekte et ─────────────────
    reason = ('Kurtarma tamamlandı; kalan satır yok' if not still_en else
              'Kurtarma denendi; bazı satırlar hâlâ çevrilmedi')
    rescue_stats = {'reason': reason, 'reason_code': 'completed' if not still_en else 'partial',
                    'rescued': rescued, 'remaining': still_en, 'total_checked': total_checked,
                    'signs_missed': len(candidates_sign), 'errors': rescue_errors}
    _finalize_qa_report(report, output_path, qa_untranslated_report,
                        qa_signs_report, qa_vfail, pysubs2_subs, rescue_stats)

    return {
        'rescued':      rescued,
        'remaining':    still_en,
        'signs_missed': len(candidates_sign),
        'total_checked': total_checked,
    }


def _qa_report_candidates(output_path, report=None):
    """Prefer a configured/journal report, then the historical sibling path."""
    if not output_path and report is not None:
        output_path = getattr(report, 'output_file', '')
    if not output_path:
        return []
    candidates = []
    if report is not None:
        try:
            configured = report.report_paths() if hasattr(report, 'report_paths') else None
            if isinstance(configured, (list, tuple)) and len(configured) == 2 and configured[0]:
                candidates.append(str(configured[0]))
        except Exception:
            pass
    try:
        journal = report_file_paths(output_path, True)[0]
        if journal:
            candidates.append(journal)
    except Exception:
        pass
    try:
        from nexus_reports import report_html_path
        legacy = str(report_html_path(output_path))
        if legacy:
            candidates.append(legacy)
    except Exception:
        legacy = report_file_paths(output_path, False)[0]
        if legacy:
            candidates.append(legacy)
    return list(dict.fromkeys(candidates))


def _qa_report_path(output_path, report=None):
    candidates = _qa_report_candidates(output_path, report)
    if not candidates:
        return ''
    return next((path for path in candidates if os.path.isfile(path)), candidates[0])


def _finalize_qa_report(report, output_path, untr_list, signs_list, vfail_list, pysubs2_subs,
                        rescue_stats=None):
    """QA verilerini TranslationReport'a yaz ve mevcut HTML/JSON'u güncelle."""
    if report is None:
        return
    try:
        total_tr = sum(1 for e in pysubs2_subs if getattr(e, 'type', '') != 'Comment') if pysubs2_subs else 0
        previous = getattr(report, 'qa_stats', {})
        previous = dict(previous) if isinstance(previous, dict) else {}
        stats = {**previous, 'total_tr': total_tr, 'total_en': previous.get('total_en', 0),
                 'ok': max(0, total_tr - len(untr_list)), 'proper': previous.get('proper', 0),
                 'skip': previous.get('skip', 0), 'untranslated': len(untr_list),
                 'signs': len(signs_list), 'vfail': len(vfail_list)}
        if rescue_stats:
            stats.update({key: rescue_stats[key] for key in ('rescued', 'remaining', 'total_checked', 'signs_missed', 'reason') if key in rescue_stats})
            stats['qa_rescue'] = rescue_stats
        report.set_qa_untranslated(untr_list)
        report.set_qa_signs_missed(signs_list)
        report.set_qa_verify_fail(vfail_list)
        report.set_qa_stats(stats)
        if rescue_stats and hasattr(report, 'set_qa_rescue_stats'):
            report.set_qa_rescue_stats(rescue_stats)
        target = output_path or getattr(report, 'output_file', '')
        if target:
            rpath = _qa_report_path(target, report)
            if rpath and os.path.isfile(rpath):
                _inject_qa_html(rpath, report)
            elif getattr(report, 'finalized', False) and hasattr(report, 'save'):
                report.save()
    except Exception:
        pass  # Rapor hatası pipeline'ı durdurmasın


def _inject_qa_html(report_path: str, report) -> None:
    """Mevcut HTML raporuna QA bölümünü güvenle ekle; JSON'u da onar/güncelle."""
    try:
        qa_html = report._build_qa_section()
        if not isinstance(qa_html, str) or not qa_html:
            return
        qa_html = redact_secrets(qa_html)
        if not os.path.isfile(report_path):
            os.makedirs(os.path.dirname(os.path.abspath(report_path)), exist_ok=True)
            document = report._build_html() if hasattr(report, '_build_html') else '<html><body></body></html>'
        else:
            with open(report_path, 'r', encoding='utf-8', errors='replace') as handle:
                document = handle.read()
        start_marker = '<!-- POST-ÇEVİRİ KALİTE DOĞRULAMA (QA) -->'
        end_marker = '<!-- /QA -->'
        block = f"\n{start_marker}\n{qa_html}\n{end_marker}\n"
        start = document.find(start_marker)
        if start >= 0:
            end = document.find(end_marker, start)
            if end >= 0:
                document = document[:start] + block + document[end + len(end_marker):]
            else:
                footer = document.find('Otomatik Altyazı Çeviri Motoru', start)
                footer = document.rfind('<div', start, footer) if footer >= 0 else -1
                if footer < 0:
                    footer = document.find('</div>\n</body>', start)
                if footer < 0:
                    footer = document.find('</body>', start)
                if footer < 0:
                    footer = len(document)
                document = document[:start] + block + document[footer:]
        elif '</body>' in document:
            document = document.replace('</body>', block + '</body>', 1)
        elif '</html>' in document:
            document = document.replace('</html>', block + '</html>', 1)
        else:
            document += block
        with open(report_path, 'w', encoding='utf-8') as handle:
            handle.write(redact_secrets(document))
        print(f"{Fore.CYAN}   [QA-Rapor] HTML raporuna QA bölümü eklendi.{Style.RESET_ALL}")
    except Exception as ex:
        record("worker_error", level="WARNING", worker="qa", stage="reports", exc=ex)
        print(f"   [QA-Rapor] HTML enjeksiyon hatası ({type(ex).__name__}); ayrıntılar gizli")

    # The companion may be missing, malformed or a non-object JSON value.
    # Rebuild from the report in that case rather than leaving invalid JSON.
    try:
        json_path = os.path.splitext(report_path)[0] + '.json'
        if report_path.lower().endswith('.report.html'):
            json_path = report_path[:-len('.report.html')] + '.report.json'
        existing = {}
        if os.path.isfile(json_path):
            try:
                with open(json_path, 'r', encoding='utf-8', errors='replace') as handle:
                    parsed = json.load(handle)
                if isinstance(parsed, dict):
                    existing = parsed
            except (OSError, ValueError, TypeError):
                pass
        snapshot = report.to_dict() if hasattr(report, 'to_dict') else {}
        if not isinstance(snapshot, dict):
            snapshot = {}
        merged = {**snapshot, **existing}
        for key in ('duration_sec', 'total_events', 'cache_hits', 'translated_lines', 'batch_count',
                    'total_retries', 'successful_retries', 'failed_retries', 'quality_flags',
                    'cps_violations', 'color_lost', 'timing_overlaps', 'sim_events', 'sim_fixed', 'score'):
            if key in snapshot and key in existing:
                value = existing[key]
                try:
                    valid = isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0
                    if isinstance(value, float):
                        import math
                        valid = valid and math.isfinite(value)
                except Exception:
                    valid = False
                if not valid:
                    merged[key] = snapshot[key]
        for key in ('qa_stats', 'qa_untranslated', 'qa_signs_missed', 'qa_verify_fail',
                    'qa_rescue', 'qa_rescue_stats'):
            if key in snapshot:
                merged[key] = snapshot[key]
            elif hasattr(report, key):
                merged[key] = getattr(report, key)
        if 'qa_rescue' not in merged and isinstance(merged.get('qa_stats'), dict):
            nested = merged['qa_stats'].get('qa_rescue')
            if isinstance(nested, dict):
                merged['qa_rescue'] = nested
        with open(json_path, 'w', encoding='utf-8') as handle:
            json.dump(redact_secrets(merged), handle, ensure_ascii=False, indent=2, allow_nan=False)
        print(f"{Fore.CYAN}   [QA-Rapor] JSON raporu da güncellendi.{Style.RESET_ALL}")
    except Exception as ex:
        record("worker_error", level="WARNING", worker="qa", stage="reports", exc=ex)
        print(f"   [QA-Rapor] JSON enjeksiyon hatası ({type(ex).__name__}); ayrıntılar gizli")


# ── Standalone çalışma (C:\tmp_ass_compare.py ile aynı işlev) ────────────────
if __name__ == '__main__':
    import subprocess, sys as _sys
    _args = _sys.argv[1:]
    # Both UI QA buttons pass ONE selected file; a second source file is
    # optional for the standalone CLI. Never fall back to a developer's D: path.
    if not 1 <= len(_args) <= 2:
        record("qa_input_invalid", worker="qa", stage="qa")
        print("Kullanım / Usage: ass_qa_checker.py TR_DOSYA [EN_DOSYA]", file=_sys.stderr)
        _sys.exit(2)
    tr_f = os.path.abspath(_args[0])
    en_f = os.path.abspath(_args[1]) if len(_args) == 2 else tr_f
    if not os.path.isfile(tr_f) or (len(_args) == 2 and not os.path.isfile(en_f)):
        record("qa_input_invalid", worker="qa", stage="qa")
        print("QA dosyası bulunamadı / QA file not found", file=_sys.stderr)
        _sys.exit(2)
    if os.path.splitext(tr_f)[1].lower() not in ('.ass', '.srt', '.vtt'):
        record("qa_input_invalid", worker="qa", stage="qa")
        print("QA için ASS/SRT/VTT dosyası seçin / Select an ASS/SRT/VTT file", file=_sys.stderr)
        _sys.exit(2)

    # Standalone modda sadece analiz + rapor (rescue olmadan - translator yok)
    _sys.path.insert(0, _HERE)
    if _sys.stdout is not None and hasattr(_sys.stdout, 'reconfigure'):
        _sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    if not _PS_OK:
        record("worker_error", worker="qa", stage="startup", error_type="ImportError")
        print("pysubs2 bulunamadı!"); _sys.exit(1)

    import json as _json
    # A standalone QA run must use the selected subtitle, not a developer's
    # example anime (which would also load the wrong series glossary).
    _anime = os.path.splitext(os.path.basename(tr_f))[0]
    _anime = re.sub(r'\.(?:tr|tur|en|eng)$', '', _anime, flags=re.I)
    _anime = re.sub(r'^\[[^]]+\]\s*', '', _anime)
    _anime = re.split(r'\s*[-.]?\s*S\d{1,2}E\d{1,3}\b', _anime, maxsplit=1, flags=re.I)[0]
    _anime = _anime.strip(' ._-') or os.path.basename(tr_f)
    _pn      = _load_pnouns(_anime)
    _phrases = _load_phrases(_anime)

    from translation_report import TranslationReport
    _report = TranslationReport(source_file=en_f)
    _report.output_file = tr_f

    _subs = _pysubs2.load(tr_f, encoding='utf-8-sig')
    _untr = []; _signs = []

    for _ev in _subs:
        _text  = _ev.text
        _style = _ev.style
        if _ev.type == 'Comment':
            _raw = _strip(_text)
            if not _raw or len(_raw) < 4: continue
            if _all_pnouns(_raw, _pn, _phrases): continue
            if _song_style_fn(_style) or _rom_style_jp(_style): continue
            _cr = _classify_line(_text, style_name=_style)
            if _cr.action in ('translate','translate_sign') and not _is_turkish_ev(_text, _style, _pn, _phrases):
                _signs.append({'start':str(_ev.start),'style':_style,'text':_text[:120],'action':_cr.action})
            continue
        _cr = _classify_line(_text, style_name=_style)
        if _cr.action == 'skip': continue
        _raw = _strip(_text)
        if not _raw or _all_pnouns(_raw, _pn, _phrases): continue
        if not _is_turkish_ev(_text, _style, _pn, _phrases):
            _untr.append({'start':str(_ev.start),'style':_style,'text':_text[:120],'score':round(_tgt_score(_raw),3)})

    _report.set_qa_untranslated(_untr)
    _report.set_qa_signs_missed(_signs)
    _report.set_qa_verify_fail([])
    _report.set_qa_stats({
        'total_tr': len([e for e in _subs if e.type != 'Comment']),
        'total_en': 0, 'ok': len([e for e in _subs if e.type != 'Comment']) - len(_untr),
        'proper': 0, 'skip': 0,
        'untranslated': len(_untr), 'signs': len(_signs), 'vfail': 0,
    })

    _rpath = _qa_report_path(tr_f, _report)
    if _rpath and os.path.isfile(_rpath):
        _inject_qa_html(_rpath, _report)
        print(f"HTML raporu güncellendi: {_rpath}")
    else:
        _report.finalize(output_file=tr_f, duration_sec=0, mode='EN', series_title=_anime)
        _saved = _report.save()
        if not _saved:
            record("qa_report_missing", level="ERROR", worker="qa", stage="qa")
            print("QA raporu kaydedilemedi / Could not save QA report", file=_sys.stderr)
            _sys.exit(1)
        _rpath = _saved
        print(f"Yeni rapor oluşturuldu: {_saved}")

    # The legacy UI reads nexus_reports' sibling paths; retain a compatibility
    # copy for standalone QA while the canonical report remains in the journal.
    try:
        import shutil
        from nexus_reports import report_html_path
        _legacy = str(report_html_path(tr_f))
        _journal = report_file_paths(tr_f, True)[0]
        if _rpath and os.path.abspath(_journal) != os.path.abspath(_rpath) and not os.path.isfile(_journal):
            resolve_report_output_dir(tr_f, DEFAULT_JOURNAL_SUBFOLDER)
            shutil.copy2(_rpath, _journal)
            _json = os.path.splitext(_rpath)[0] + '.json'
            if os.path.isfile(_json):
                shutil.copy2(_json, os.path.splitext(_journal)[0] + '.json')
        if _rpath and os.path.abspath(_legacy) != os.path.abspath(_rpath):
            shutil.copy2(_rpath, _legacy)
            _json = os.path.splitext(_rpath)[0] + '.json'
            if os.path.isfile(_json):
                shutil.copy2(_json, os.path.splitext(_legacy)[0] + '.json')
    except Exception:
        pass

    print(f"\nÖzet:")
    print(f"  ❌ Çevrilmemiş : {len(_untr)}")
    print(f"  💬 Kaçırılan   : {len(_signs)}")
    # Both QA panels parse these explicit fields; prose/log messages are not
    # reliable machine-readable counters (and may contain unrelated numbers).
    if _untr or _signs:
        record("qa_issues", worker="qa", stage="qa",
               qa_errors=len(_untr), qa_warnings=len(_signs))
    print(f"QA_OK={_report.qa_stats['ok']} QA_WARN={len(_signs)} "
          f"QA_ERR={len(_untr)} QA_TAG={len(_signs)}")
