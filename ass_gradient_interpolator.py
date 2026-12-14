#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ass_gradient_interpolator — Harf Gradient Yeniden Dağıtıcı
=========================================================

Problemden:
    Fansub'larda satır içi harf-bazlı renk gradientleri (``{\\c&H..&}`` her harfte
    ya da harf gruplarında) ya da açı gradientleri (``\\frz``) kullanılıyor.
    Çeviri sonrası harf sayısı değiştiği için gradient çöpüyor: renk durakları
    artık harflere denk gelmiyor, görsel bütünlük bozuluyor.

Çözüm:
    1. ``detect_per_char_gradient`` — satır içi aktif harf-bazlı renk
       (``\\c``/``\\1c``/``\\3c``/``\\4c``) veya açı (``\\frz``) gradientlerini
       tespit eder. Baştaki ana stil bloğu korunur; ``\\p1..9`` vektör çizimi ve
       ``\\k`` karaoke tag'leri hariç tutulur. Temiz metin (tag'siz, çizimsiz)
       da çıkarılır. Gradient yoksa ``None``.

    2. ``reapply_gradient`` — orijinal renk duraklarını (BGR → RGB → lineer
       interpolasyon → BGR) veya ``\\frz`` açılarını yeni Türkçe metnin harf
       sayısına göre (Türkçe çğıöşüÇĞİÖŞÜ dahil) pürüzsüz yeniden dağıtır:
       her harften hemen önce o harfin interpolasyonla hesaplanmış ``\\c&H..&``
       / ``\\frz..`` bloğu basılır; boşluklara GEREKSİZ TAG BASILMAZ.

Yalnızca standart kütüphane. Hiçbir üretim dosyasına dokunmaz.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "GradientTrack",
    "GradientCue",
    "detect_per_char_gradient",
    "reapply_gradient",
]

# ---------------------------------------------------------------------------
# Desenler
# ---------------------------------------------------------------------------

_BLOCK_RE = re.compile(r"\{[^{}]*\}")
_LEADING_BLOCK_RE = re.compile(r"\s*\{[^{}]*\}")

#: Renk komutları: \\c, \\1c, \\3c, \\4c (&HBBGGRR& ya da 8 hane &HAABBGGRR)
_COLOR_CMD_RE = re.compile(r"\\(1c|3c|4c|c)&?[Hh]?([0-9A-Fa-f]{6,8})&?")

#: Açı komutu: \\frz
_FRZ_CMD_RE = re.compile(r"\\frz(-?\d+(?:\.\d+)?)")

#: Vektör çizim modu: \\p1..9 (hariç tutulur)
_PMODE_RE = re.compile(r"\\p(\d)")

#: Karaoke tag'leri: \\k, \\kf, \\ko, \\K (hariç tutulur)
_KTAG_RE = re.compile(r"\\(?:k|ko|kf|K)\d")

#: Baskı komutları (temiz metne dahil edilmez)
_PRESS_RE = re.compile(r"\\[Nnh]")

#: Kanonik kanal sırası (çıktı bloğu içi düzen)
_CHANNEL_ORDER = ("c", "3c", "4c", "frz")


# ---------------------------------------------------------------------------
# Veri yapıları
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class GradientTrack:
    """Tek kanaldaki gradient durakları.

    channel — "c" (\\c/\\1c), "3c", "4c" ya da "frz"
    stops   — orijinal değerler, göründükleri sırayla:
              renk kanallarında "&HBBGGRR&" (BGR, büyük harf),
              frz'de float açı.
    """

    channel: str
    stops: tuple


@dataclass(frozen=True)
class GradientCue:
    """Tespit edilen gradientli satır.

    leading_prefix — baştaki ana stil bloğu (reapply'te birebir korunur)
    clean_text     — tag'siz/çizimsiz temiz metin
    tracks         — GradientTrack demeti (her birinde ≥2 durak)
    original_text  — normalize edilmiş girdi
    """

    leading_prefix: str
    clean_text: str
    tracks: tuple
    original_text: str


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------

def _normalize_line(cue_text: str) -> str:
    text = cue_text if cue_text is not None else ""
    return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")


def _normalize_color(hex6_or_8: str) -> str:
    """Renk değerini '&HBBGGRR&' biçimine getirir (BGR, büyük harf).

    8 hane verilirse (AABBGGRR) ilk 2 hane alfa kanalı sayılır, son 6 hane
    BGR olarak alınır.
    """
    h = hex6_or_8.strip()
    if len(h) == 8:
        h = h[-6:]
    return "&H%s&" % h.upper()


def _parse_bgr(value: str):
    """'&HBBGGRR&' -> (b, g, r) int üçlüsü."""
    h = value[2:-1]
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _format_bgr(b: int, g: int, r: int) -> str:
    return "&H%02X%02X%02X&" % (max(0, min(255, b)),
                                max(0, min(255, g)),
                                max(0, min(255, r)))


def _round_half_up(x: float) -> int:
    """Yuvarlamada banka kuralı YOK: 127.5 -> 128 (deterministik)."""
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)


def _format_angle(v: float) -> str:
    v = round(v, 2)
    if v == int(v):
        return str(int(v))
    s = ("%.2f" % v).rstrip("0").rstrip(".")
    return s


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _is_letter(ch: str) -> bool:
    """Türkçe çğıöşüÇĞİÖŞÜ dahil tüm harfler (Unicode isalpha)."""
    return ch.isalpha()


# ---------------------------------------------------------------------------
# Tespit
# ---------------------------------------------------------------------------

def _extract_stops(text: str, leading: str, leading_end: int):
    """Baştaki blok + satır içi bloklardan kanal duraklarını toplar (çizim/karaoke hariç)."""
    stops: dict = {"c": [], "3c": [], "4c": [], "frz": []}
    clean_parts: list = []
    drawing = False
    cursor = leading_end

    def _scan_block(block: str) -> None:
        pm = _PMODE_RE.search(block)
        if pm:
            return  # \\p bloğu — hariç
        if _KTAG_RE.search(block):
            return  # karaoke tag'i — gradient adayı değil
        for cm in _COLOR_CMD_RE.finditer(block):
            ch = "c" if cm.group(1) == "c" or cm.group(1) == "1c" else cm.group(1)
            val = _normalize_color(cm.group(2))
            seq = stops[ch]
            if not seq or seq[-1] != val:
                seq.append(val)
        for fm in _FRZ_CMD_RE.finditer(block):
            val = float(fm.group(1))
            seq = stops["frz"]
            if not seq or seq[-1] != val:
                seq.append(val)

    def _flush_literal(chunk: str) -> None:
        if chunk and not drawing:
            clean_parts.append(_PRESS_RE.sub(" ", chunk))

    # Baştaki ana stil bloğu: çıktida korunur ama renk/açı değerleri ilk duraktır.
    if leading:
        _scan_block(leading)

    for m in _BLOCK_RE.finditer(text, leading_end):
        _flush_literal(text[cursor:m.start()])
        cursor = m.end()
        block = m.group(0)

        pm = _PMODE_RE.search(block)
        if pm:
            drawing = int(pm.group(1)) > 0
        if pm:
            continue  # \\p bloğu — hariç
        _scan_block(block)

    _flush_literal(text[cursor:])
    return stops, "".join(clean_parts)


def detect_per_char_gradient(cue_text: str):
    """Harf-bazlı renk/açı gradientini tespit eder; yoksa ``None`` döner.

    Kurallar:
    * Başta genel stil bloğu korunur (leading_prefix) — değerleri de durağa girer.
    * Bir kanalın gradient sayılması için ≥2 FARKLI durak gerekir
      (tekrarlanan düz renk gradient DEĞİLDİR).
    * ``\\p1..9`` vektör çizim içerikleri ve ``\\k`` karaoke tag'leri hariçtir.
    """
    text = _normalize_line(cue_text)

    leading = ""
    leading_end = 0
    m_lead = _LEADING_BLOCK_RE.match(text)
    if m_lead:
        leading = m_lead.group(0)
        leading_end = m_lead.end()

    stops, clean_text = _extract_stops(text, leading, leading_end)

    tracks = []
    for ch in _CHANNEL_ORDER:
        seq = stops[ch]
        if len(seq) >= 2:
            tracks.append(GradientTrack(channel=ch, stops=tuple(seq)))

    if not tracks:
        return None
    return GradientCue(
        leading_prefix=leading,
        clean_text=clean_text,
        tracks=tuple(tracks),
        original_text=text,
    )


# ---------------------------------------------------------------------------
# Yeniden dağıtım
# ---------------------------------------------------------------------------

def _track_value_at(track: GradientTrack, t: float):
    """t ∈ [0,1] noktasında durak rampası boyunca interpolasyon."""
    vals = track.stops
    m = len(vals)
    if m == 1:
        return vals[0]
    x = t * (m - 1)
    i0 = int(x)  # t ≥ 0 olduğu için taban
    if i0 >= m - 1:
        return vals[-1]
    frac = x - i0
    a, b = vals[i0], vals[i0 + 1]
    if track.channel == "frz":
        return _lerp(a, b, frac)
    # renk: BGR -> RGB lineer interpolasyon -> BGR
    ab, ag, ar = _parse_bgr(a)
    bb, bg, br = _parse_bgr(b)
    return _format_bgr(_round_half_up(_lerp(ab, bb, frac)),
                       _round_half_up(_lerp(ag, bg, frac)),
                       _round_half_up(_lerp(ar, br, frac)))


def _cmd_for(track: GradientTrack, t: float) -> str:
    val = _track_value_at(track, t)
    if track.channel == "frz":
        return "\\frz" + _format_angle(val)
    prefix = "\\c" if track.channel == "c" else "\\" + track.channel
    return prefix + val


def _build_block(tracks, t: float) -> str:
    return "{" + "".join(_cmd_for(tr, t) for tr in tracks) + "}"


def reapply_gradient(translated_text: str, gradient: GradientCue) -> str:
    """Gradienti yeni metnin harf sayısına göre pürüzsüz yeniden dağıtır.

    * Her HARFTEN hemen önce o harfe denk gelen interpolasyonlu tag bloğu basılır.
    * Boşluklara (ve harf olmayan diğer karakterlere) tag BASILMAZ.
    * ``\\N``/``\\n``/``\\h`` baskı komutları aynen korunur, rampayı ilerletmez.
    * Baştaki ana stil bloğu birebir korunur; satır sonu (\\n) üretilmez.
    """
    text = translated_text if translated_text is not None else ""
    text = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    tracks = tuple(gradient.tracks)

    # Harf sayısı (rampanın adım sayısı) — Türkçe çğıöşüÇĞİÖŞÜ dahil.
    n_letters = 0
    i = 0
    while i < len(text):
        two = text[i:i + 2]
        if two in ("\\N", "\\n", "\\h"):
            i += 2
            continue
        if _is_letter(text[i]):
            n_letters += 1
        i += 1

    if n_letters == 0 or not tracks:
        return gradient.leading_prefix + text

    out = [gradient.leading_prefix]
    letter_idx = -1
    i = 0
    while i < len(text):
        two = text[i:i + 2]
        if two in ("\\N", "\\n", "\\h"):
            out.append(two)
            i += 2
            continue
        ch = text[i]
        if _is_letter(ch):
            letter_idx += 1
            t = (letter_idx / (n_letters - 1)) if n_letters > 1 else 0.0
            out.append(_build_block(tracks, t))
        out.append(ch)
        i += 1

    out_str = "".join(out)
    return out_str.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
