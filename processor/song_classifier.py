# -*- coding: utf-8 -*-
"""
processor/song_classifier.py
============================

NEXUS Ayrı OP / ED / Insert Şarkı & Karaoke Tespit, Dil Ayrımı ve
Katman Gruplama (Dedup) Motoru.

Bu modül **stdlib-only**'dir; hiçbir dış bağımlılık yoktur ve tamamen
offline test edilebilir. Mevcut üretim dosyalarına (``processor/pipeline/*``,
``Sadece Çeviri/*``, ``glossary/*``, ``media_id/*``, ``subtitle_safety.py``)
dokunmaz; yalnızca bu yeni modül olarak var olur.

Görev:
  1. Anime/dizi ASS/SSA altyazılarında jenerik giriş (OP), kapanış (ED) ve ara
     şarkı (Insert) satırlarını ana diyalogdan %100 kesin ayırmak.
  2. Katmanlarını (onlarca-yüzlerce ``\\clip``/``\\iclip``/gölge/gradient)
     tekilleştirmek (dedup).
  3. Açılıp kapanabilir ``translate_songs`` anahtarına göre temiz bir şarkı
     planı üretmek.

Gerçek korpus verisi (docs/REAL_CORPUS_SONG_KARAOKE_CATALOG.md — 2.500 gerçek
.ass dosyası, 1.244.779 şarkı satırı) temel alınmıştır; tüm gerçek fansub
stil kalıpları (OP-E, OPE, OP-R, edjp, OPJP, OP - Kanji, Signs - ED, ...) ve
sahte-pozitif tuzakları (Option, Top, Stop, Reed sign, Credits, ...) desteklenir.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Dict, Tuple


# =============================================================================
# 1. VERİ YAPILARI
# =============================================================================

@dataclass
class SongCueInput:
    """Tek bir ASS olayını (dialogue/song) temsil eden girdi yapısı."""
    index: int
    start_ms: int
    end_ms: int
    style: str
    text: str
    effect: str = ""
    actor: str = ""


@dataclass
class SongLyricGroup:
    """Aynı görünür metne ve aynı şarkı bloğuna (section) ait tüm katmanların
    tekilleştirilmiş hali (dedup)."""
    group_id: str
    section: str                      # "OP" | "ED" | "INSERT" | "SONG"
    canonical_text: str
    member_indices: List[int]
    has_karaoke: bool
    has_gradient: bool
    has_clip_layers: bool
    start_ms: int
    end_ms: int


@dataclass
class SongPartitionResult:
    """partition_dialogue_and_songs() çıktısı."""
    dialogue_indices: List[int]
    song_groups: List[SongLyricGroup]
    skipped_jp_song_indices: List[int]
    skipped_disabled_song_indices: List[int]
    stats: Dict[str, object] = field(default_factory=dict)


# =============================================================================
# 2. YARDIMCI SABİTLER & REGEX'LER
# =============================================================================

# --- Şarkı bölüm (section) ön ekleri (token olarak veya compact başlangıç) ---
_SECTION_PREFIX_TOKENS = {
    "op": "OP", "opening": "OP", "opn": "OP",
    "ed": "ED", "ending": "ED", "end": "ED",
    "insert": "INSERT", "ins": "INSERT", "image": "INSERT",
}

# --- Kesin şarkı kelimeleri (SONG section) ---
_SECTION_WORD_TOKENS = {
    "song": "SONG", "lyrics": "SONG", "kara": "SONG",
    "karaoke": "SONG", "theme": "SONG", "oped": "SONG", "op_ed": "SONG",
}

# --- Dil ipucu token'ları (style içinde taşınan) ---
_LANG_HINT_TOKENS = {
    "e": "en", "eng": "en", "en": "en", "english": "en",
    "tl": "en", "tran": "en", "tr": "en", "trans": "en", "translation": "en",
    "r": "jp", "rom": "jp", "romaji": "jp", "j": "jp", "jp": "jp", "jpn": "jp",
    "kanji": "jp", "k": "jp",
    "cn": "cn", "chs": "ch", "ch": "ch",
}

# Compact stil başlangıcı: op/ed/insert + (boş | büyük harf | rakam | ayraç)
_PREFIX_RE = re.compile(r"^(op|opening|opn|ed|ending|end|insert|ins)", re.IGNORECASE)

# Compact devamında dil ipucu (qualifier)
_QUALIFIER_RE = re.compile(
    r"^(e|eng|en|english|tl|tran|tr|trans|translation|r|rom|romaji|"
    r"j|jp|jpn|kanji|k|cn|chs|ch|up|down|black|white)",
    re.IGNORECASE,
)

# Dil işaretçileri (style string'i üzerinde substring taraması için)
_MARKER_LANG = {
    "jpn": "jp", "romaji": "jp", "kanji": "jp", "rom": "jp", "jp": "jp", "r": "jp",
    "cn": "cn", "chs": "ch", "ch": "ch",
    "english": "en", "translation": "en", "trans": "en", "tran": "en",
    "tl": "en", "eng": "en", "en": "en", "e": "en",
}
_NON_TRANS_MARKERS = ["jpn", "romaji", "kanji", "rom", "jp", "r", "cn", "chs", "ch"]
_TRANS_MARKERS = ["english", "translation", "trans", "tran", "tl", "eng", "en", "e"]

# --- Sahte-pozitif (ASLA şarkı sayılmayacak) stil token'ları ---
_NEGATIVE_STYLE_TOKENS = {
    "option", "top", "stop", "credit", "credits", "default", "sign", "signs",
    "schedule", "reed", "edited", "speed", "overlay", "red", "bed", "copy",
    "main", "note", "overlay", "logo", "title", "watermark",
}

# --- ASS kod sinyalleri ---
_VISIBLE_TAG_RE = re.compile(r"\{[^{}]*\}")          # {\...} override blokları
_KARAOKE_TAG_RE = re.compile(r"\\[kK](?:f|o|t)?\d")   # \k \kf \ko \kt \K
_GRADIENT_TAG_RE = re.compile(r"\\\d?c&H[0-9A-Fa-f]+&|\\frz", re.IGNORECASE)
_CLIP_TAG_RE = re.compile(r"\\i?clip", re.IGNORECASE)
_VECTOR_DRAW_RE = re.compile(r"\\p[1-9]")
_MUSIC_NOTE_RE = re.compile(r"[♪♫♬~～]")
_JP_CHAR_RE = re.compile(
    r"[\u3040-\u309F\u30A0-\u30FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF]"
)

# Romaji hece yapısı. A bounded token trie/DP avoids the ambiguous repeated
# alternatives in the former ``(...|n|...)+`` regex (e.g. ``nka`` can be split
# in multiple valid ways before a failing suffix).
_ROMAJI_ONSETS = (
    "sh", "ch", "ts", "ky", "ny", "my", "hy", "ry", "gy", "by", "py", "j",
) + tuple("bcdfghjklmpqrstvwxyz")
_ROMAJI_SYLLABLES = frozenset(
    set("aiueo")
    | {"n"}
    | {
        prefix + onset + vowel + suffix
        for prefix in ("", "n")
        for onset in _ROMAJI_ONSETS
        for vowel in "aiueo"
        for suffix in ("", "y")
    }
)
_ROMAJI_SYLLABLES_BY_LENGTH = {
    length: frozenset(syllable for syllable in _ROMAJI_SYLLABLES if len(syllable) == length)
    for length in range(1, 6)
}


def _is_romaji_syllable_sequence(word: str) -> bool:
    """Return whether ASCII ``word`` is a concatenation of Romaji syllables.

    Each position is visited once and checks at most five bounded token lengths,
    so even adversarial 500+ character runs have linear, bounded work.
    """
    normalized = (word or "").lower()
    if not normalized or not normalized.isascii():
        return False
    reachable = bytearray(len(normalized) + 1)
    reachable[0] = 1
    for start in range(len(normalized)):
        if not reachable[start]:
            continue
        for length, syllables in _ROMAJI_SYLLABLES_BY_LENGTH.items():
            end = start + length
            if end <= len(normalized) and normalized[start:end] in syllables:
                reachable[end] = 1
    return bool(reachable[-1])

# Romaji yerine İngilizce olduğunu işaretleyen içerik kelimeleri
_ENGLISH_WORDS = {
    "the", "is", "are", "you", "your", "what", "color", "colour", "soul",
    "even", "just", "putting", "brave", "face", "love", "heart", "world",
    "time", "dream", "light", "night", "day", "who", "how", "when", "where",
    "why", "with", "for", "this", "that", "have", "will", "can", "and",
    "but", "not", "all", "out", "from", "was", "were", "they", "their",
    "our", "into", "more", "than", "over", "away",
}

# Zaman penceresi (tipik ~24 dk bölüm varsayımı)
OP_WINDOW_MS = 5 * 60 * 1000       # 300_000  (ilk 5 dk -> OP)
ED_WINDOW_MS = 20 * 60 * 1000      # 1_200_000 (son ~4 dk -> ED)


# =============================================================================
# 3. TEMEL METİN / KOD YARDIMCILARI
# =============================================================================

def normalize_visible_text(text: str) -> str:
    """ASS ``{...}`` override bloklarını, ``\\N``/``\\n`` satır sonlarını ve
    fazla boşlukları temizleyerek *görünür* metni döndürür.

    Katman dedup'ında aynı görünür metni bulmak için kullanılır; bu sayede
    269 katmanlı ``\\iclip`` gölge + ön katman tek bir metne indirgenir.
    """
    s = text or ""
    s = _VISIBLE_TAG_RE.sub("", s)
    s = s.replace("\\N", " ").replace("\\n", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _has_karaoke(text: str) -> bool:
    return bool(_KARAOKE_TAG_RE.search(text or ""))


def _has_gradient(text: str) -> bool:
    return bool(_GRADIENT_TAG_RE.search(text or ""))


def _has_clip_layers(text: str) -> bool:
    return bool(_CLIP_TAG_RE.search(text or ""))


def _has_vector_draw(text: str) -> bool:
    return bool(_VECTOR_DRAW_RE.search(text or ""))


def _has_music_note(text: str) -> bool:
    return bool(_MUSIC_NOTE_RE.search(text or ""))


def _has_japanese_chars(text: str) -> bool:
    return bool(_JP_CHAR_RE.search(text or ""))


def _is_pure_romaji(text: str) -> bool:
    """Metnin saf romaji hecelerinden (kimi no koe ga, yume wo mite) oluştuğunu
    bulur. İçerik İngilizce kelimesi ya da Japonca karakter içeriyorsa False."""
    words = re.findall(r"[A-Za-z]+", text or "")
    if len(words) < 2:
        return False
    for w in words:
        if w.lower() in _ENGLISH_WORDS:
            return False
        if not _is_romaji_syllable_sequence(w):
            return False
    return True


def _lang_from_string(s: str):
    """Bir style (ya da compact remainder) string'i içinde dil işaretçisi arar.
    Önce çevrilmeyen (jp/cn/ch) işaretçilerine bakar; yoksa çevrilebilir
    (en) işaretçisine bakar. Bulamazsa None."""
    if not s:
        return None
    sl = s.lower()
    for m in _NON_TRANS_MARKERS:
        if re.search(r"(?:^|[^a-z])" + re.escape(m) + r"(?:$|[^a-z])", sl):
            return _MARKER_LANG[m]
    for m in _TRANS_MARKERS:
        if re.search(r"(?:^|[^a-z])" + re.escape(m) + r"(?:$|[^a-z])", sl):
            return _MARKER_LANG[m]
    return None


def _try_compact(token: str):
    """Compact stil (OPE, OPR, OpCima, OPup, edeng, OPJP ...) için bölüm + dil
    döndürür. Eşleşme yoksa (örn. 'option') None."""
    m = _PREFIX_RE.match(token)
    if not m:
        return None
    prefix = m.group(1).lower()
    rem = token[m.end():]
    if rem == "":
        return (_SECTION_PREFIX_TOKENS[prefix], None)
    ch0 = rem[0]
    # Büyük harf / rakam / ayraç ile devam ediyorsa bu bir isimdir (OpCima, OPJP)
    if ch0.isupper() or ch0.isdigit() or ch0 in "-_/ ":
        return (_SECTION_PREFIX_TOKENS[prefix], None)
    lang = _lang_from_string(rem)
    if lang:
        return (_SECTION_PREFIX_TOKENS[prefix], lang)
    return None


def _estimate_section_by_time(start_ms: int) -> str:
    if start_ms < OP_WINDOW_MS:
        return "OP"
    if start_ms > ED_WINDOW_MS:
        return "ED"
    return "INSERT"


def _in_song_time_window(start_ms: int) -> bool:
    return start_ms < OP_WINDOW_MS or start_ms > ED_WINDOW_MS


# =============================================================================
# 4. STİL TABANLI ŞARKI TESPİTİ
# =============================================================================

def _classify_style(style: str) -> Tuple[bool, str, str]:
    """Stil adından şarkı olup olmadığını, bölümü ve nedeni döndürür:
    (is_song, section, reason)."""
    s = (style or "").strip()
    if not s:
        return (False, "", "empty_style")

    raw_tokens = [t for t in re.split(r"[\s_\-–—/]+", s) if t]
    section = None
    for t in raw_tokens:
        tl = t.lower()
        # 1) Kesin şarkı kelimesi (song/lyrics/karaoke/theme/oped)
        if tl in _SECTION_WORD_TOKENS:
            if section is None:
                section = _SECTION_WORD_TOKENS[tl]
            continue
        # 2) Bölüm ön eki token'ı (op/ed/insert ...)
        if tl in _SECTION_PREFIX_TOKENS:
            if section is None:
                section = _SECTION_PREFIX_TOKENS[tl]
            continue
        # 3) Dil ipucu token'ı (e/eng/rom/jp ...)
        if tl in _LANG_HINT_TOKENS:
            continue
        # 4) Compact stil (OPE, OPR, OpCima, OPup, edeng, OPJP ...)
        comp = _try_compact(t)
        if comp is not None:
            if section is None:
                section = comp[0]
            continue

    if section is not None:
        return (True, section, "style")

    # 5) Sahte-pozitif koruması (Option/Top/Stop/Reed sign/Credits/...)
    for t in raw_tokens:
        if t.lower() in _NEGATIVE_STYLE_TOKENS:
            return (False, "", "negative_style:" + t.lower())

    return (False, "", "no_signal")


# =============================================================================
# 5. ÇOKLU SİNYAL İLE ŞARKI TESPİTİ
# =============================================================================

def classify_song_cue(cue: SongCueInput) -> Tuple[bool, str, str]:
    """Bir cue'un şarkı (OP/ED/Insert) olup olmadığını çoklu sinyalle tespit eder.

    Dönüş: ``(is_song, section, reason)``
      - section: "OP" | "ED" | "INSERT" | "SONG" | "" (şarkı değilse)
      - reason:  hangi sinyalin tetiklediği ("style", "karaoke_tag",
                 "music_note", "clip_layer", "effect:...", "no_signal", ...)

    Sinyaller (öncelik sırasıyla):
      1. Stil adı (OP/ED/Insert/Song/Lyrics/Kara/Theme/OP-E/ED-TL/OP_Romaji ...)
         — yanlış pozitif engeli: Option/Top/Stop/Credit/Default/Signs ASLA şarkı!
      2. ASS kod sinyali: ``\\k``/``\\kf``/``\\ko``/``\\K`` karaoke etiketleri,
         ``♪``/``♬`` müzik simgeleri, OP/ED zaman penceresindeki ``\\clip(m)``/
         ``\\iclip(m)`` katmanları.
      3. Effect işaretçileri: ``karaoke`` / ``!Effect`` / ``gradient``.
    """
    style = (cue.style or "").strip()
    text = cue.text or ""
    effect = (cue.effect or "").strip()

    # 1) Stil sinyali
    is_song, section, reason = _classify_style(style)
    if is_song:
        return (True, section, "style")

    # 2) Karaoke zaman etiketleri
    if _has_karaoke(text):
        return (True, _estimate_section_by_time(cue.start_ms), "karaoke_tag")

    # 3) Müzik simgeleri (♪ ♬ ~)
    if _has_music_note(text):
        return (True, _estimate_section_by_time(cue.start_ms), "music_note")

    # 4) OP/ED zaman penceresindeki yığılmış clip katmanları
    if _has_clip_layers(text) and _in_song_time_window(cue.start_ms):
        return (True, _estimate_section_by_time(cue.start_ms), "clip_layer")

    # 5) Effect işaretçileri
    eff_l = effect.lower()
    if eff_l in ("karaoke", "!effect", "gradient") or "gradient" in eff_l:
        return (True, _estimate_section_by_time(cue.start_ms), "effect:" + eff_l)

    return (False, "", "no_signal")


# =============================================================================
# 6. DİL AYRIMI (ÇEVİRİLEBİLİR Mİ?)
# =============================================================================

def is_translatable_song_line(clean_text: str, style: str = "") -> bool:
    """Bir şarkı satırının çevrilip çevrilmeyeceğini (kaynak/İngilizce mi, yoksa
    dokunulmaz Japonca/Kanji/Romaji mi) belirler.

    Dönüş:
      - False -> Japonca Kanji/Kana ve Romaji (JP/JPN/ROM/Romaji/Kanji stilleri
        veya saf romaji heceleri). ASLA Türkçeye zorlanmaz; skipped_jp'ye gider.
      - True  -> İngilizce (veya kaynak dil) şarkı sözleri.
    """
    style_l = (style or "").lower()
    # Stil zorla çevrilmeyen (JP/Romaji/Kanji/CN) işaretçisi taşıyorsa -> False
    if _lang_from_string(style_l) in ("jp", "cn", "ch"):
        return False

    text = (clean_text or "").strip()
    if not text:
        return False

    # Japonca karakterler -> dokunulmaz
    if _has_japanese_chars(text):
        return False

    # Saf romaji heceleri -> dokunulmaz
    if _is_pure_romaji(text):
        return False

    # Geriye kalan Latin metin -> çevrilebilir (İngilizce / kaynak dil)
    if re.search(r"[A-Za-z]", text):
        return True

    return False


# =============================================================================
# 7. KATMAN TEKİLLEŞTİRME (DEDUP) & TOGGLE
# =============================================================================

def partition_dialogue_and_songs(
    cues: List[SongCueInput],
    *,
    translate_songs: bool = True,
) -> SongPartitionResult:
    """Diyalog ve şarkı satırlarını tamamen ayrık böler; şarkı katmanlarını
    (section + görünür metin bazında) tekilleştirir.

    Davranış:
      - ``translate_songs=False`` -> tespit edilen TÜM şarkı satırları
        ``skipped_disabled_song_indices``'e gider, ``song_groups=[]`` (0 token!).
      - ``translate_songs=True`` -> çevrilebilir şarkılar aynı (section, metin)
        anahtarına göre TEK ``SongLyricGroup`` altında toplanır; JP/Romaji/
        vektör-çizim satırları ``skipped_jp_song_indices``'e gider; diyalog
        satırları ``dialogue_indices``'te kalır (ana çeviri şarkılara dokunmaz).
    """
    dialogue_indices: List[int] = []
    skipped_jp: List[int] = []
    skipped_disabled: List[int] = []
    groups: Dict[Tuple[str, str], dict] = {}

    for cue in cues:
        is_song, section, _reason = classify_song_cue(cue)
        if not is_song:
            dialogue_indices.append(cue.index)
            continue

        # Actor 'rom' / 'R' -> Romaji, atla
        actor_l = (cue.actor or "").strip().lower()
        if actor_l in ("rom", "r"):
            skipped_jp.append(cue.index)
            continue

        # Vektör çizim (\p1..9) -> her zaman atla, 0 token
        if _has_vector_draw(cue.text):
            skipped_jp.append(cue.index)
            continue

        visible = normalize_visible_text(cue.text)

        # Dil ayrımı: JP/Romaji/Kanji/CN -> atla
        if not is_translatable_song_line(visible, cue.style):
            skipped_jp.append(cue.index)
            continue

        # Çeviri kapalıysa -> devre dışı bırakılmış şarkıya yönlendir
        if not translate_songs:
            skipped_disabled.append(cue.index)
            continue

        # Aynı (section, görünür metin) -> tek grup
        key = (section, visible)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {
                "section": section,
                "canonical": visible,
                "members": [],
                "has_karaoke": False,
                "has_gradient": False,
                "has_clip_layers": False,
                "start_ms": cue.start_ms,
                "end_ms": cue.end_ms,
            }
        g["members"].append(cue.index)
        g["has_karaoke"] = g["has_karaoke"] or _has_karaoke(cue.text)
        g["has_gradient"] = g["has_gradient"] or _has_gradient(cue.text)
        g["has_clip_layers"] = g["has_clip_layers"] or _has_clip_layers(cue.text)
        if cue.start_ms < g["start_ms"]:
            g["start_ms"] = cue.start_ms
        if cue.end_ms > g["end_ms"]:
            g["end_ms"] = cue.end_ms

    # Grupları SongLyricGroup listesine çevir
    song_groups: List[SongLyricGroup] = []
    for i, (key, g) in enumerate(groups.items(), start=1):
        song_groups.append(SongLyricGroup(
            group_id=f"{g['section']}-{i:03d}",
            section=g["section"],
            canonical_text=g["canonical"],
            member_indices=sorted(g["members"]),
            has_karaoke=g["has_karaoke"],
            has_gradient=g["has_gradient"],
            has_clip_layers=g["has_clip_layers"],
            start_ms=g["start_ms"],
            end_ms=g["end_ms"],
        ))

    stats = {
        "total_cues": len(cues),
        "dialogue": len(dialogue_indices),
        "song_groups": len(song_groups),
        "song_member_lines": sum(len(g.member_indices) for g in song_groups),
        "skipped_jp_song": len(skipped_jp),
        "skipped_disabled_song": len(skipped_disabled),
        "groups_with_karaoke": sum(1 for g in song_groups if g.has_karaoke),
        "groups_with_gradient": sum(1 for g in song_groups if g.has_gradient),
        "groups_with_clip": sum(1 for g in song_groups if g.has_clip_layers),
        "translate_songs": translate_songs,
    }

    return SongPartitionResult(
        dialogue_indices=dialogue_indices,
        song_groups=song_groups,
        skipped_jp_song_indices=skipped_jp,
        skipped_disabled_song_indices=skipped_disabled,
        stats=stats,
    )


__all__ = [
    "SongCueInput",
    "SongLyricGroup",
    "SongPartitionResult",
    "classify_song_cue",
    "is_translatable_song_line",
    "normalize_visible_text",
    "partition_dialogue_and_songs",
]
