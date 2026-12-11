"""
lang_registry.py — Desteklenen dillerin merkezi kayıt defteri.
==============================================================

Bu modül, çeviri motorunun **10 popüler dil** için dil tanıma (detection)
ve doğrulama (verification) davranışını tek yerden yönetir.

Her kayıt şunları içerir:
  * ISO kodu, adı, GUI'de görünecek ad
  * O dilin alfabesinin karakter sınıfları (unique-script tespiti için)
  * Dil'e özgü ek/sufiks sinyalleri (morphology hints)
  * Sözlük dosyası (lang_data/words_<kod>.txt.gz, hazır frekans listesi)

Yeni dil eklemek için:
  1. lang_data/words_<kod>.txt.gz dosyasını ekle (bkz. lang_data/LICENSES.md)
  2. LANGUAGES sözlüğüne bir LangSpec ekle.

Kullanım:
    from lang_registry import LANGUAGES, resolve_lang
    spec = resolve_lang("Turkish")   # -> LangSpec(kod="tr", ...)
    spec = resolve_lang("tr")
"""

from __future__ import annotations

import gzip
import os
import threading
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Optional, Tuple

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lang_data")


# ── Yardımcılar ────────────────────────────────────────────────────────────

def _rng(a: int, b: int) -> FrozenSet[str]:
    """Unicode aralık -> karakter kümesi."""
    return frozenset(chr(c) for c in range(a, b + 1))


# Yaygın karakter blokları (Unicode 15.0)
_LATIN_LOWER = frozenset("abcdefghijklmnopqrstuvwxyz")
_LATIN_UPPER = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
_LATIN_ALL = _LATIN_LOWER | _LATIN_UPPER

_CYRILLIC = _rng(0x0400, 0x04FF)
_ARABIC = _rng(0x0600, 0x06FF)
_HIRAGANA = _rng(0x3040, 0x309F)
_KATAKANA = _rng(0x30A0, 0x30FF)
_CJK = _rng(0x4E00, 0x9FFF)
_HANGUL = _rng(0xAC00, 0xD7AF) | _rng(0x1100, 0x11FF) | _rng(0x3130, 0x318F)
_CJK_PUNCT = _rng(0x3000, 0x303F)


@dataclass(frozen=True)
class LangSpec:
    """Bir dilin tanım kaydı."""

    kod: str                       # ISO 639-1 ('tr', 'en', ...)
    ad: str                        # 'Türkçe'
    en_ad: str                     # 'Turkish' — AI prompt & config değeri
    sozluk: str                    # lang_data/words_<kod>.txt.gz
    unique_chars: FrozenSet[str]   # Bu dile özgü karakterler (script göstergesi)
    char_class: str                # 'latin' | 'cyrillic' | 'arabic' | 'han' | 'kana' | 'hangul' | 'mixed'
    # Dil'e özgü ek/sufiks sinyalleri (küçük harf, sondan eşleşir)
    suffixes: Tuple[str, ...] = ()
    # Doğrulama: bu dilde "çevrilmemiş/kopya" sayılabilecek eşikler
    # (kopya oranı: çok yüksekse = çevrilmedi)
    # Not: dilsel eşikler verify_translation içinde hesaplanır.
    stopwords: FrozenSet[str] = field(default_factory=frozenset)

    @property
    def words_path(self) -> str:
        return os.path.join(DATA_DIR, self.sozluk)


# ── Stopword listeleri (küçük ama güçlü sinyal) ────────────────────────────

_TR_STOP = frozenset(
    "ve bir bu da de mi mi ne için ile çok ama olan olur gibi daha en"
    " o ben sen biz siz onlar ne ki ya da mı mı mı".split()
    + "değil vardı yoktu hep şu".split()
)
_EN_STOP = frozenset(
    "the a an and or but if of to in on at by for with as is are was were"
    "be been it this that these those i you he she we they not no so"
    "what who when where how why can will would should could there here"
    "from with his her its our your their".split()
)
_DE_STOP = frozenset(
    "der die das den dem des ein eine einer eines und oder aber wenn von"
    "zu mit auf für ist sind war waren nicht ich du er sie es wir ihr"
    "sich mir mir ihm dass wie was wo warum denn auch noch schon".split()
)
_FR_STOP = frozenset(
    "le la les un une des de du et ou mais si dans sur pour avec est"
    "sont étaient être ce cet cette ces je tu il elle nous vous ils"
    "elles pas ne que qui quoi où quand pourquoi comment aussi bien".split()
)
_ES_STOP = frozenset(
    "el la los las un una unos unas de del al y o pero si en por para"
    "con es son era fueron ser este esta estos estas yo tu el ella"
    "nosotros ellos no que quien donde cuando porque cómo también muy".split()
)
_PT_STOP = frozenset(
    "o a os as um uma uns unas de do da dos das e ou mas se em no na"
    "por para com é são era foram ser este esta estes estas eu tu ele"
    "ela nós eles não que quem onde quando porque como também muito".split()
)
_IT_STOP = frozenset(
    "il lo la i gli le un uno una uno di del della dei delle e o ma se"
    "in su per con è sono era erano essere questo questa questi queste"
    "io tu lui lei noi voi loro non che chi dove quando perché come anche".split()
)
_RU_STOP = frozenset(
    "и в не я он она мы вы они что как но а из к по с для то это да"
    "же ли бы при за от до без о об был была было были все так же тоже".split()
)
_AR_STOP = frozenset(
    "في من على عن إلى مع هذا هذه ذلك تلك الذي التي أن إن لا ما هو هي"
    "نحن هم كان كانت هناك هنا عندما حيث كيف لماذا أيضا".split()
)
_JA_STOP = frozenset(
    "の は が に を で と から まで も の です ます した して いる "
    "いる ある ない という この その あの それ この こと より よう けど".split()
)
_KO_STOP = frozenset(
    "의 를 에서 로 년 월 일 이 가 는 은 한 그리고 또는 그러나 그래서 "
    "보다 매우 모두 우리 그 그녀 이렇게 저렇게".split()
)
_ZH_STOP = frozenset(
    "的 了 是 在 和 我 有 就 不 人 都 一 上 下 好 来 这 那 什么 因为 所以 "
    "但是 而且 如果 可以 没有 自己 他们 我们 一个".split()
)


# ── 10 Popüler Dil ─────────────────────────────────────────────────────────
# Sıralama: GUI'de görünecek popülerlik sırası (Türkçe önce — varsayılan hedef).

LANGUAGES: Dict[str, LangSpec] = {}


def _reg(spec: LangSpec) -> LangSpec:
    LANGUAGES[spec.kod] = spec
    LANGUAGES[spec.en_ad.lower()] = spec   # 'turkish' -> tr
    LANGUAGES[spec.ad.lower()] = spec      # 'türkçe'  -> tr
    return spec


_reg(LangSpec(
    kod="tr", ad="Türkçe", en_ad="Turkish", sozluk="words_tr.txt.gz",
    unique_chars=frozenset("çÇğĞıİöÖşŞüÜ"),
    char_class="latin",
    suffixes=("lar", "ler", "dır", "dir", "dır", "cum", "cüm", "ken", "yor",
              "miş", "muş", "muş", "dı", "di", "du", "dü", "sı", "si", "sı",
              "çe", "ca", "lık", "lik", "luk", "lük", "nca", "ince"),
    stopwords=_TR_STOP,
))

_reg(LangSpec(
    kod="en", ad="İngilizce", en_ad="English", sozluk="words_en.txt.gz",
    unique_chars=frozenset(),
    char_class="latin",
    suffixes=("ing", "ed", "ly", "tion", "sion", "ness", "ment", "able",
              "ible", "ful", "less", "ous", "ive", "al", "er", "est"),
    stopwords=_EN_STOP,
))

_reg(LangSpec(
    kod="de", ad="Almanca", en_ad="German", sozluk="words_de.txt.gz",
    unique_chars=frozenset("äÄöÖüßẞ"),
    char_class="latin",
    suffixes=("ung", "heit", "keit", "lich", "isch", "en", "er", "es", "em",
              "chen", "lein", "schaft", "tum", "nis", "sal", "bar"),
    stopwords=_DE_STOP,
))

_reg(LangSpec(
    kod="fr", ad="Fransızca", en_ad="French", sozluk="words_fr.txt.gz",
    unique_chars=frozenset("àÂçÉèêëîïôùûüÿœŒ"),
    char_class="latin",
    suffixes=("ment", "tion", "sion", "eur", "euse", "ance", "ence", "ique",
              "able", "ible", "aux", "eux", "euse", "ière", "ais", "aise"),
    stopwords=_FR_STOP,
))

_reg(LangSpec(
    kod="es", ad="İspanyolca", en_ad="Spanish", sozluk="words_es.txt.gz",
    unique_chars=frozenset("áéíóúñÑ¿¡"),
    char_class="latin",
    suffixes=("ción", "dad", "dad", "mente", "ando", "iendo", "aba", "ía",
              "ar", "er", "ir", "oso", "osa", "ísimo", "ísima"),
    stopwords=_ES_STOP,
))

_reg(LangSpec(
    kod="pt", ad="Portekizce", en_ad="Portuguese", sozluk="words_pt.txt.gz",
    unique_chars=frozenset("áâãàçéêíóôõú"),
    char_class="latin",
    suffixes=("ção", "ções", "mente", "ando", "endo", "indo", "ava", "ia",
              "ar", "er", "ir", "oso", "osa", "inho", "inha"),
    stopwords=_PT_STOP,
))

_reg(LangSpec(
    kod="it", ad="İtalyanca", en_ad="Italian", sozluk="words_it.txt.gz",
    unique_chars=frozenset("àèéìòù"),
    char_class="latin",
    suffixes=("zione", "zioni", "mente", "ando", "endo", "ivo", "iva",
              "are", "ere", "ire", "oso", "osa", "issimo", "issima"),
    stopwords=_IT_STOP,
))

_reg(LangSpec(
    kod="ru", ad="Rusça", en_ad="Russian", sozluk="words_ru.txt.gz",
    unique_chars=frozenset(),
    char_class="cyrillic",
    suffixes=("ов", "ев", "ей", "ом", "ем", "ах", "ях", "ам", "ям",
              "ть", "тся", "ется", "утся", "кий", "ная", "ное", "ные"),
    stopwords=_RU_STOP,
))

_reg(LangSpec(
    kod="ar", ad="Arapça", en_ad="Arabic", sozluk="words_ar.txt.gz",
    unique_chars=frozenset(),
    char_class="arabic",
    suffixes=("ون", "ين", "ات", "ان", "ية", "ية", "ال", "بما", "كما"),
    stopwords=_AR_STOP,
))

_reg(LangSpec(
    kod="ja", ad="Japonca", en_ad="Japanese", sozluk="words_ja.txt.gz",
    unique_chars=frozenset(),
    char_class="kana",
    suffixes=(),  # Kana/CJK sinyalleri script oranıyla yakalanır
    stopwords=_JA_STOP,
))

_reg(LangSpec(
    kod="ko", ad="Korece", en_ad="Korean", sozluk="words_ko.txt.gz",
    unique_chars=frozenset(),
    char_class="hangul",
    suffixes=(),
    stopwords=_KO_STOP,
))

_reg(LangSpec(
    kod="zh", ad="Çince", en_ad="Chinese", sozluk="words_zh.txt.gz",
    unique_chars=frozenset(),
    char_class="han",
    suffixes=(),
    stopwords=_ZH_STOP,
))


# ── Çözümleme (resolve) ────────────────────────────────────────────────────

# Kullanıcı dostu takma adlar (GUI, config, prompt ne derse desin)
_ALIASES = {
    "tr": "tr", "turkce": "tr", "türkçe": "tr", "turkish": "tr", "tur": "tr",
    "en": "en", "ingilizce": "en", "english": "en", "eng": "en",
    "de": "de", "almanca": "de", "german": "de", "deutsch": "de",
    "fr": "fr", "fransizca": "fr", "fransızca": "fr", "french": "fr",
    "es": "es", "ispanyolca": "es", "spanish": "es", "espanol": "es", "español": "es",
    "pt": "pt", "portekizce": "pt", "portuguese": "pt", "portugues": "pt", "português": "pt",
    "it": "it", "italyanca": "it", "italian": "it", "italiano": "it",
    "ru": "ru", "rusca": "ru", "rusça": "ru", "russian": "ru", "russkii": "ru",
    "ar": "ar", "arapca": "ar", "arapça": "ar", "arabic": "ar",
    "ja": "ja", "japonca": "ja", "japanese": "ja", "japon": "ja",
    "ko": "ko", "korece": "ko", "korean": "ko",
    "zh": "zh", "cince": "zh", "çince": "zh", "chinese": "zh", "cn": "zh",
    "zh_cn": "zh", "zh-cn": "zh", "mandarin": "zh",
}


def resolve_lang(value: Optional[str]) -> Optional[LangSpec]:
    """
    Serbest formatta dil girdisini LangSpec'e çözer.
    'Turkish', 'turkish', 'Türkçe', 'tr', 'TR' hepsi -> tr LangSpec.
    Bulamazsa None döner.
    """
    if not value:
        return None
    key = str(value).strip()
    # Direkt kayıt var mı? (kod veya ad)
    spec = LANGUAGES.get(key) or LANGUAGES.get(key.lower())
    if spec:
        return spec
    # Alias kontrolü
    code = _ALIASES.get(key.lower())
    if code:
        return LANGUAGES.get(code)
    return None


def resolve_code(value: Optional[str], default: str = "tr") -> str:
    """Herhangi bir dil girdisini ISO koda çevirir; bulamazsa default."""
    spec = resolve_lang(value)
    return spec.kod if spec else default


def supported_codes() -> Tuple[str, ...]:
    """GUI listeleri için sıralı ISO kodları (tr önce, en ikinci, ...)."""
    order = ["tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh"]
    return tuple(c for c in order if c in LANGUAGES and not isinstance(LANGUAGES[c], tuple))


def gui_options() -> Dict[str, str]:
    """GUI select için {ISO kod: görünecek ad} — popülerlik sırasında."""
    order = ["tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh"]
    return {c: LANGUAGES[c].ad for c in order if c in LANGUAGES}


def gui_options_en(for_target: bool = False) -> Dict[str, str]:
    """
    GUI select için {ISO kod: İngilizce ad} — config/prompt ile uyumlu
    ('Turkish', 'English'...). for_target=True ise hedef dil listesi
    (Türkçe önce), False ise kaynak dil listesi (İngilizce önce).
    """
    if for_target:
        order = ["tr", "en", "de", "fr", "es", "pt", "it", "ru", "ar", "ja", "ko", "zh"]
    else:
        order = ["en", "tr", "ja", "ko", "zh", "de", "fr", "es", "pt", "it", "ru", "ar"]
    return {c: LANGUAGES[c].en_ad for c in order if c in LANGUAGES}


# ── Sözlük yükleme (lazy + cache) ─────────────────────────────────────────

_dict_cache: Dict[str, FrozenSet[str]] = {}
_top_cache: Dict[str, Dict[str, int]] = {}
_lock = threading.Lock()

# Frekans listesinde "ilk N kelime" tam sırasını tutar (kontrastif ağırlık için).
# 15000, hafıza/kalite dengesi için: native stopword'ler ve sık kelimeler
# sıralar 1-200 civarında, kirlilik (İngilizce) genelde 500+ sıralarda.
_RANK_CUTOFF = 15000


def load_dictionary(kod: str) -> FrozenSet[str]:
    """
    lang_data/words_<kod>.txt.gz dosyasını yükle (tek seferlik, cache'li).
    Dosya yoksa boş küme döner (detector yine çalışır, sadece sözlük sinyali yok).
    """
    spec = LANGUAGES.get(kod)
    if not spec:
        return frozenset()
    with _lock:
        cached = _dict_cache.get(kod)
        if cached is not None:
            return cached
    words: set = set()
    path = spec.words_path
    if os.path.exists(path):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for line in f:
                    w = line.strip().lower()
                    if w:
                        words.add(w)
        except Exception:
            pass
    frozen = frozenset(words)
    with _lock:
        _dict_cache[kod] = frozen
    return frozen


def load_top_ranks(kod: str) -> Dict[str, int]:
    """
    İlk _RANK_CUTOFF kelimenin {kelime: sıra} eşlemesini döner.
    Dosya frekans azalan sıralı olduğu için sıra = dosyadaki pozisyon.
    """
    spec = LANGUAGES.get(kod)
    if not spec:
        return {}
    with _lock:
        cached = _top_cache.get(kod)
        if cached is not None:
            return cached
    ranks: Dict[str, int] = {}
    path = spec.words_path
    if os.path.exists(path):
        try:
            with gzip.open(path, "rt", encoding="utf-8") as f:
                for i, line in enumerate(f, 1):
                    if i > _RANK_CUTOFF:
                        break
                    parts = line.strip().split()
                    if parts:
                        ranks[parts[0].lower()] = i
        except Exception:
            pass
    with _lock:
        _top_cache[kod] = ranks
    return ranks


def rank_of(kod: str, tok: str) -> Optional[int]:
    """
    Kelimenin o dildeki sırası.
    Returns: 1.._RANK_CUTOFF (tam sıra) | _RANK_CUTOFF+1 (listede ama geride)
             | None (listedeki değil).
    """
    top = load_top_ranks(kod)
    r = top.get(tok)
    if r is not None:
        return r
    if tok in load_dictionary(kod):
        return _RANK_CUTOFF + 1
    return None


if __name__ == "__main__":
    print("Desteklenen diller:")
    for code, name in gui_options().items():
        spec = LANGUAGES[code]
        d = load_dictionary(code)
        print(f"  {code:3s} {name:12s} ({spec.en_ad:11s}) sözlük: {len(d):,} kelime")
