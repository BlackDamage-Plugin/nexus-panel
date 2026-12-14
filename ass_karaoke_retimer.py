#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ass_karaoke_retimer — Opsiyonel Karaoke Süre Dağıtıcı
=====================================================

Problemden:
    Karaoke satırlarında ``{\\kf20}He{\\kf12}ce`` gibi hece süreleri var.
    Çeviri sonrası kelime/hece yapısı değiştiği için süreler ya kayboluyor ya da
    toplam süre sapıyor; vurgu zamanlaması bozuluyor.

Çözüm:
    1. ``parse_karaoke_line`` — ``\\k``/``\\kf``/``\\ko``/``\\K`` hece sürelerini
       (santisaniye), toplam santisaniye süresini ve baştaki stil bloğunu
       ayrıştırır. Karaoke etiketi içermeyen satırda ``None``.

    2. ``retime_karaoke_line`` — toplam santisaniye süresini 1 cs BİLE SAPMADAN
       koruyarak Türkçe kelimelere orantılı (kelime uzunluğu ağırlıklı, en büyük
       kalan yöntemi — deterministik) süre dağıtır. Seçilebilir tag modu:
       ``kf`` (varsayılan), ``k``, ``ko``, ``K``.

Yalnızca standart kütüphane. Hiçbir üretim dosyasına dokunmaz.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "KaraokeSyllable",
    "KaraokeLine",
    "parse_karaoke_line",
    "retime_karaoke_line",
]

# ---------------------------------------------------------------------------
# Desenler
# ---------------------------------------------------------------------------

_BLOCK_RE = re.compile(r"\{[^{}]*\}")

#: Karaoke komutları: \\k, \\ko, \\kf, \\K + santisaniye
_K_CMD_RE = re.compile(r"\\(k|ko|kf|K)(\d+)")

#: Cümle başında (boşlukla) ilk tag bloğu — karaoke komutu taşımıyorsa stil bloğudur.
_LEADING_BLOCK_RE = re.compile(r"\s*\{[^{}]*\}")

_VALID_MODES = ("k", "ko", "kf", "K")


# ---------------------------------------------------------------------------
# Veri yapıları
# ---------------------------------------------------------------------------

@dataclass
class KaraokeSyllable:
    """Tek karaoke hecesi: mod, süre (cs) ve ham metni (iç tag'ler korunur)."""

    mode: str          # "k" | "ko" | "kf" | "K"
    duration: int      # santisaniye (cs)
    text: str


@dataclass
class KaraokeLine:
    """Ayrıştırılmış karaoke satırı."""

    leading_prefix: str
    syllables: tuple
    total_cs: int
    original_text: str

    @property
    def mode(self) -> str:
        """İlk hecenin karaoke modu (yoksa "kf")."""
        return self.syllables[0].mode if self.syllables else "kf"


# ---------------------------------------------------------------------------
# Ayrıştırma
# ---------------------------------------------------------------------------

def parse_karaoke_line(cue_text: str):
    """Karaoke satırını ayrıştırır; karaoke yoksa ``None``.

    * Baştaki stil bloğu (karaoke komutu içermeyen ilk blok) ``leading_prefix``.
    * Her ``\\k``/``\\kf``/``\\ko``/``\\K`` bloğu bir hece başlatır; hece metni
      bir sonraki karaoke bloğuna kadar (ya da sona kadar) olan ham metindir —
      içerdeki karaoke olmayan tag'ler aynen korunur.
    * ``total_cs`` = tüm hece sürelerinin toplamı.
    """
    text = cue_text if cue_text is not None else ""

    leading = ""
    start = 0
    m_lead = _LEADING_BLOCK_RE.match(text)
    if m_lead and not _K_CMD_RE.search(m_lead.group(0)):
        leading = m_lead.group(0)
        start = m_lead.end()

    rest = text[start:]
    if not _K_CMD_RE.search(rest):
        return None

    syllables: list = []
    cursor = 0
    for bm in _BLOCK_RE.finditer(rest):
        km = _K_CMD_RE.search(bm.group(0))
        if not km:
            continue
        seg = rest[cursor:bm.start()]
        mode, dur = km.group(1), int(km.group(2))
        if syllables:
            syllables[-1] = KaraokeSyllable(syllables[-1].mode,
                                            syllables[-1].duration,
                                            syllables[-1].text + seg)
        elif seg:
            # İlk karaoke etiketinden ÖNCE zamanlanmamış metin varsa ilk heceye eklenir.
            pending_prefix = seg
            syllables.append(KaraokeSyllable(mode, dur, pending_prefix))
            cursor = bm.end()
            continue
        syllables.append(KaraokeSyllable(mode, dur, ""))
        cursor = bm.end()

    if syllables:
        tail = rest[cursor:]
        syllables[-1] = KaraokeSyllable(syllables[-1].mode,
                                        syllables[-1].duration,
                                        syllables[-1].text + tail)

    # İlk heceye eklenen ön- metin ile ilk gerçek heceyi birleştir (yukarıdaki
    # 'elif seg' dalı ilk heceyi zaten oluşturdu; tekrarlısyllable yok).
    total = sum(s.duration for s in syllables)
    return KaraokeLine(
        leading_prefix=leading,
        syllables=tuple(syllables),
        total_cs=total,
        original_text=text,
    )


# ---------------------------------------------------------------------------
# Yeniden zamanlama
# ---------------------------------------------------------------------------

def _largest_remainder(total: int, weights: list) -> list:
    """Ağırlıklı en büyük kalan dağıtımı — toplam 1 cs bile sapmaz, deterministik."""
    w_sum = sum(weights)
    if w_sum <= 0:
        n = len(weights)
        base = total // n
        alloc = [base] * n
        for i in range(total - base * n):
            alloc[i] += 1
        return alloc

    raw = [total * w / w_sum for w in weights]
    alloc = [int(x) for x in raw]
    rem = total - sum(alloc)
    fracs = sorted(range(len(weights)), key=lambda i: (-(raw[i] - alloc[i]), i))
    for i in fracs[:rem]:
        alloc[i] += 1
    return alloc


def retime_karaoke_line(translated_text: str,
                        karaoke: KaraokeLine,
                        *,
                        mode: str = "kf") -> str:
    """Toplam santisaniye süresini koruyarak kelimelere orantılı karaoke dağıtır.

    * Süreler kelime uzunluğuyla orantılı; artakalan cs'ler en büyük kesirli
      paya (eşitlikte önce gelen kelimeye) verilir — deterministik.
    * Çıktı biçimi: ``leading_prefix`` + ``{\\kf<cs>}kelime1 {\\kf<cs>}kelime2 ...``
    * Çeviri boşsa orijinal satır birebir döner (güvenli fallback).
    """
    if mode not in _VALID_MODES:
        raise ValueError("geçersiz karaoke modu: %r (izin: %s)" % (mode, "/".join(_VALID_MODES)))

    words = (translated_text or "").split()
    if not words:
        return karaoke.original_text

    weights = [len(w) for w in words]
    alloc = _largest_remainder(karaoke.total_cs, weights)

    parts = ["{\\%s%d}%s" % (mode, cs, w) for w, cs in zip(words, alloc)]
    out = karaoke.leading_prefix + " ".join(parts)
    return out.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
