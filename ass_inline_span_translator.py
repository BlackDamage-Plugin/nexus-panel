#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ass_inline_span_translator — Cümle İçi Tag Bölünmesini Önleme Motoru
====================================================================

Problemden:
    Çevirilecek diyalog satırında geçen ``{\\i1}``, ``{\\b1}``, ``{\\c&H..&}`` gibi
    satır içi ASS etiketleri cümleyi yapay olarak parçalıyor; çevirmen (insan ya
    da AI) parçaları ayrı ayrı görüp bütünlüğü bozuyor ya da tag'leri kaybediyor.

Çözüm:
    1. ``prepare_whole_sentence`` — satırın BAŞINDAKİ genel stil bloğunu
       (``{\\pos\\fad\\an8...}``) ``leading_prefix`` olarak ayırır (AI'ya asla
       gönderilmez); kalan tüm satır içi tag bloklarını ve ``\\N`` gibi baskı
       karakterlerini kompakt ``⟪NX_0001⟫`` yer tutucularıyla maskeler. Maskeli
       metin TEK BÜTÜN CÜMLE olarak AI'ya gider.

    2. ``restore_whole_sentence`` — çevrilmiş maskeli metinden tüm yer
       tutucuları orijinal ASS söz dizimiyle birebir geri oturtur. Eksik ya da
       bozuk yer tutucularda güvenli fallback uygular (strict=False): eksik
       etiketler cümlenin sonuna orijinal sırayla eklenir, bilinmeyen yer
       tutucular ve sızıntı yapmış ham etiketler temizlenir. Çıktıda asla ham
       etiket sızıntısı ya da ``\\n`` üretilmez.

Yalnızca standart kütüphane. Hiçbir üretim dosyasına dokunmaz.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

__all__ = [
    "PreparedSentence",
    "prepare_whole_sentence",
    "restore_whole_sentence",
    "PLACEHOLDER_RE",
]

# ---------------------------------------------------------------------------
# Desenler
# ---------------------------------------------------------------------------

#: Yer tutucu biçimi: ⟪NX_0001⟫, ⟪NX_0002⟫ ...
_PLACEHOLDER_FMT = "⟪NX_%04d⟫"

#: Geçerli yer tutucu (yalnız 4 haneli, sıfır dolgulu).
PLACEHOLDER_RE = re.compile(r"⟪NX_(\d{4})⟫")

#: Bozuk / bilinmeyen yer tutucu kalıntısı: ⟪ ... ⟫ arası (kısa).
_GARBAGE_RE = re.compile(r"⟪[^⟫]{0,16}⟫")

#: Bir ASS tag bloğu {\\...} ya da tek başına baskı komutu \\N, \\n, \\h.
_TOKEN_RE = re.compile(r"\{[^{}]*\}|\\[Nnh]")

#: Cümle başında (boşlukla) ilk tag bloğu.
_LEADING_BLOCK_RE = re.compile(r"\s*\{[^{}]*\}")

#: Ham etiket sızıntısı: maskeleme sonrası metinde asla bulunmaması gerekenler.
_RAW_TAG_RE = re.compile(r"\{[^{}]*\}|\\[Nnh]")


# ---------------------------------------------------------------------------
# Veri yapıları
# ---------------------------------------------------------------------------

@dataclass
class PreparedSentence:
    """``prepare_whole_sentence`` çıktısı.

    Alanlar:
        leading_prefix  — baştaki genel stil bloğu (birebir korunur, AI'ya gitmez)
        masked_text     — AI'ya gidecek TEK BÜTÜN cümle (tag'ler ⟪NX_..⟫ ile maskeli)
        placeholders    — (yer_tutucu,_orijinal_tag) sıralı eşleşmeleri
        original_text   — girdinin normalize edilmiş hâli (tek satır)
    """

    leading_prefix: str
    masked_text: str
    placeholders: tuple = ()
    original_text: str = ""

    @property
    def placeholder_map(self) -> dict:
        """Yer tutucu -> orijinal tag sözlüğü."""
        return dict(self.placeholders)


# ---------------------------------------------------------------------------
# Hazırlık (AI'ya gönderim öncesi)
# ---------------------------------------------------------------------------

def _normalize_line(cue_text: str) -> str:
    """Satır sonlarını boşluğa çevirir; girdi tek satır olarak sabitlenir."""
    text = cue_text if cue_text is not None else ""
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return text


def prepare_whole_sentence(cue_text: str) -> PreparedSentence:
    """ASS satırını AI'ya gönderime hazırlar.

    * Baştaki genel stil bloğu ``{\\pos\\fad\\an8...}`` ``leading_prefix`` olarak
      ayrılır; AI'ya hiç gönderilmez.
    * Kalan tüm ``{\\...}`` blokları ve ``\\N``/``\\n``/``\\h`` baskı komutları
      cümle bölünmeden ``⟪NX_0001⟫``, ``⟪NX_0002⟫`` ... yer tutucularıyla
      maskelenir; cümle TEK BÜTÜN string olarak kalır.
    """
    text = _normalize_line(cue_text)

    # Baştaki genel stil bloğu — ilk tag bloğu, varsa.
    leading = ""
    body_start = 0
    m_lead = _LEADING_BLOCK_RE.match(text)
    if m_lead:
        leading = m_lead.group(0)
        body_start = m_lead.end()

    body = text[body_start:]
    parts: list = []
    placeholders: list = []
    cursor = 0
    counter = 0
    for m in _TOKEN_RE.finditer(body):
        parts.append(body[cursor:m.start()])
        counter += 1
        ph = _PLACEHOLDER_FMT % counter
        placeholders.append((ph, m.group(0)))
        parts.append(ph)
        cursor = m.end()
    parts.append(body[cursor:])

    return PreparedSentence(
        leading_prefix=leading,
        masked_text="".join(parts),
        placeholders=tuple(placeholders),
        original_text=text,
    )


# ---------------------------------------------------------------------------
# Geri oturtma (çeviri sonrası)
# ---------------------------------------------------------------------------

def _sanitize_raw_tags(text: str, strict: bool) -> str:
    """Çeviride sızıntı yapmış ham ASS etiketlerini temizler (ya da strict'te hata verir)."""
    if not _RAW_TAG_RE.search(text):
        return text
    if strict:
        raise ValueError("çeviride ham ASS etiketi sızıntısı var")
    return _RAW_TAG_RE.sub("", text)


def _handle_placeholders(text: str, prepared: PreparedSentence, strict: bool):
    """Yer tutucuları doğrular; (temiz_metin, eksik_tagler) döndürür."""
    known = prepared.placeholder_map
    found: set = set()

    def _check(m: re.Match) -> str:
        token = m.group(0)
        if PLACEHOLDER_RE.fullmatch(token) and token in known:
            found.add(token)
            return token  # geçerli — aşağıda değiştirilecek
        if strict:
            raise ValueError(f"bilinmeyen/bozuk yer tutucu: {token}")
        return ""

    # Geçerli yer tutucular korunur; bozuk/bilinmeyen ⟪...⟫ kalıntıları temizlenir.
    text = _GARBAGE_RE.sub(_check, text)

    missing_tags = [tag for ph, tag in prepared.placeholders if ph not in found]
    if missing_tags and strict:
        missing = [ph for ph, _t in prepared.placeholders if ph not in found]
        raise ValueError(f"eksik yer tutucu(lar): {', '.join(missing)}")

    return text, missing_tags


def restore_whole_sentence(translated_masked: str,
                           prepared: PreparedSentence,
                           *,
                           strict: bool = False) -> str:
    """Çevrilmiş maskeli metinden ASS satırını yeniden kurar.

    * ``leading_prefix`` başa birebir oturtulur.
    * Tüm ``⟪NX_..⟫`` yer tutucuları orijinal tag söz dizimiyle geri gelir.
    * Eksik yer tutucu (strict=False): etiketleri cümlenin SONUNA orijinal
      sırayla eklenir — cümlenin anlamı korunur, tag dengesi bozulmaz.
    * Bozuk/bilinmeyen yer tutucu (strict=False): temizlenir (strict=True: ValueError).
    * Çeviride sızıntı yapmış ham tag blokları temizlenir (strict=True: ValueError).
    * Çıktıda asla ``\\n``/``\\r`` üretilmez; ham etiket sızıntısı olmaz.
    """
    text = translated_masked if translated_masked is not None else ""
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")

    # Ham etiket sızıntısı kontrolü (yer tutucu değişiminden ÖNCE).
    text = _sanitize_raw_tags(text, strict)

    text, missing_tags = _handle_placeholders(text, prepared, strict)

    # Geçerli yer tutucuları orijinal tag'lerle değiştir.
    for ph, tag in prepared.placeholders:
        text = text.replace(ph, tag)

    # Eksik etiketler: güvenli fallback — cümlenin sonuna, orijinal sırayla.
    if missing_tags:
        text = text.rstrip() + "".join(missing_tags)

    out = prepared.leading_prefix + text
    # Nihai garanti: satır sonu sızıntısı yok.
    out = out.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return out
