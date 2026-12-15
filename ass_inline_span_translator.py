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
       gönderilmez); kalan tüm dengeli/iç içe/fazla süslü parantez spans'lerini,
       satır içi tag bloklarını ve ``\\N`` gibi baskı karakterlerini kompakt
       ``⟪NX_0001⟫`` yer tutucularıyla maskeler. Ham ``{``/``}`` AI'ya sızmaz.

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

#: Geçerli yer tutucu (en az 4 hane; eski 4 haneli biçimle uyumlu).
PLACEHOLDER_RE = re.compile(r"⟪NX_([0-9]{4,})⟫")

#: Bozuk / bilinmeyen yer tutucu kalıntısı, tek taraflı ayraçlar dâhil.
_GARBAGE_RE = re.compile(r"⟪[^⟫\r\n]{0,40}⟫|⟪NX_[0-9]{0,12}|(?<!\w)NX_[0-9]{1,12}|[⟪⟫]", re.I)

#: Tek başına baskı komutu \\N, \\n veya \\h. Süslü parantez blokları
#: iç içe olabildiği için regex yerine aşağıdaki dengeli tarayıcıyla ayrılır.
_BREAK_TOKEN_RE = re.compile(r"\\[Nnh]")

#: Cümle başında (boşlukla) ilk basit tag bloğu. İç içe yorumlar bu prefix'e
#: alınmaz; gövde tarayıcısında tek opak token olarak korunur.
_LEADING_BLOCK_RE = re.compile(r"\s*\{[^{}]*\}")

#: Ham brace sızıntısı, _brace_token_spans ile; break komutları yukarıdaki regex ile bulunur.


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


def _brace_token_spans(text: str):
    """Yield balanced, nested, or stray brace spans without normalizing bytes.

    A matched outer pair owns all nested pairs as one indivisible token. An
    unmatched opening brace consumes through end-of-line, while an unmatched
    closing brace is its own token. This both hides literal braces from the
    translator and makes exact restoration possible.
    """
    i = 0
    while i < len(text):
        if text[i] == "{":
            start = i
            depth = 0
            while i < len(text):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                i += 1
            yield start, i
        elif text[i] == "}":
            yield i, i + 1
            i += 1
        else:
            i += 1


def _iter_body_tokens(text: str):
    """Yield each opaque brace construct and ASS hard-break token in order."""
    i = 0
    while i < len(text):
        if text[i] in "{}":
            start = i
            if text[i] == "}":
                i += 1
            else:
                depth = 0
                while i < len(text):
                    if text[i] == "{":
                        depth += 1
                    elif text[i] == "}":
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
            yield start, i, text[start:i]
        elif text[i] == "\\" and i + 1 < len(text) and text[i + 1] in "Nnh":
            yield i, i + 2, text[i:i + 2]
            i += 2
        else:
            i += 1


def prepare_whole_sentence(cue_text: str) -> PreparedSentence:
    """ASS satırını AI'ya gönderime hazırlar.

    * Baştaki genel stil bloğu ``{\\pos\\fad\\an8...}`` ``leading_prefix`` olarak
      ayrılır; AI'ya hiç gönderilmez.
    * Kalan tüm dengeli/iç içe/fazla ``{``/``}`` blokları ve
      ``\\N``/``\\n``/``\\h`` baskı komutları cümle bölünmeden
      ``⟪NX_0001⟫``, ``⟪NX_0002⟫`` ... yer tutucularıyla maskelenir; ham
      süslü parantez AI'ya gönderilmez.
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
    for start, end, token in _iter_body_tokens(body):
        parts.append(body[cursor:start])
        counter += 1
        ph = _PLACEHOLDER_FMT % counter
        placeholders.append((ph, token))
        parts.append(ph)
        cursor = end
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
    """Strip or reject all raw braces and hard-break tags from AI output.

    The scanner removes nested blocks as a whole rather than deleting only an
    inner ``{...}`` and leaking its surrounding braces into the restored cue.
    """
    spans = list(_brace_token_spans(text))
    spans.extend((match.start(), match.end()) for match in _BREAK_TOKEN_RE.finditer(text))
    if not spans:
        return text
    if strict:
        raise ValueError("çeviride ham ASS etiketi veya süslü parantez sızıntısı var")

    spans.sort()
    out: list[str] = []
    cursor = 0
    for start, end in spans:
        if start < cursor:
            continue
        out.append(text[cursor:start])
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _handle_placeholders(text: str, prepared: PreparedSentence, strict: bool):
    """Yer tutucuları doğrular; (temiz_metin, eksik_tagler) döndürür."""
    known = prepared.placeholder_map
    found: set = set()
    ordered = []

    def _check(m: re.Match) -> str:
        token = m.group(0)
        if PLACEHOLDER_RE.fullmatch(token) and token in known:
            found.add(token)
            ordered.append(token)
            return token  # geçerli — aşağıda değiştirilecek
        if strict:
            raise ValueError("bilinmeyen/bozuk yer tutucu")
        return ""

    # Geçerli yer tutucuları korunur; bozuk/bilinmeyen kalıntılar temizlenir.
    text = _GARBAGE_RE.sub(_check, text)
    expected = [ph for ph, _ in prepared.placeholders]
    if ordered and (len(ordered) != len(set(ordered)) or
                     ordered != [ph for ph in expected if ph in found]):
        if strict:
            raise ValueError("yer tutucu sırası veya tekrar hatası")
        # Reordered/duplicated known tokens are not safely restorable.
        return prepared.original_text[len(prepared.leading_prefix):], []

    missing_tags = [tag for ph, tag in prepared.placeholders if ph not in found]
    if missing_tags and strict:
        raise ValueError("eksik yer tutucu")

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
    * Bilinen yer tutucuların sırası veya tekrarı bozulursa kaynak korunur.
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
