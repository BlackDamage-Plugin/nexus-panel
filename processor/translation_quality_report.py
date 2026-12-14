#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
processor/translation_quality_report.py
=======================================
Çeviri Kalite / Güvenlik Denetim Raporu — 0–100 puan + harf notu (S/A/B/C/D).

Bileşenler:
  * Tag bütünlüğü      %40 — dengesiz ``{``/``}`` veya satır içi gerçek ``\\n``
    AĞIR ceza; harf-gradient (``\\c&H``, ``\\1c``, ``\\3c``, ``\\4c``, ``\\frz``)
    ve karaoke (``\\k``, ``\\kf``, ``\\ko``, ``\\K``) tag'leri SAYILIR (stat).
  * Tamamlanma         %30 — boş çevrilmemiş ipucu (cue) oranı.
  * Terim sözlüğü uyumu %15 — active_termbase: {kaynak_terim: beklenen_çeviri};
    kaynakta geçen terimin çevirisi hedefte bulunmalı (normalize eşleşme).
  * Türkçe okunabilirlik/CPS %15 — satır başına max_line_chars, saniyede
    max_cps karakter (görünen metin; tag'ler hariç).

GÜVENLİK: to_markdown() HAM altyazı metnini ASLA sızdırmaz — yalnız istatistik,
satır no ve kural kodu üretir. Sorun (issue) kayıtları da metin taşımaz.

Yalnızca standart kütüphane; hiçbir iç/ dış bağımlılık yok, çevrimdışı çalışır.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

__all__ = [
    "CuePair",
    "QualityReport",
    "evaluate_translation_quality",
    "GRADE_THRESHOLDS",
    "TAG_WEIGHT",
    "COMPLETION_WEIGHT",
    "TERMBASE_WEIGHT",
    "READABILITY_WEIGHT",
]

TAG_WEIGHT = 40.0
COMPLETION_WEIGHT = 30.0
TERMBASE_WEIGHT = 15.0
READABILITY_WEIGHT = 15.0

#: (harf_notu, alt_sınır) — puan >= alt_sınır
GRADE_THRESHOLDS = (("S", 95.0), ("A", 85.0), ("B", 70.0), ("C", 50.0), ("D", 0.0))

_BLOCK_RE = re.compile(r"\{[^{}]*\}")
_BREAK_RE = re.compile(r"\\[Nn]")
_GRADIENT_TAG_RE = re.compile(r"\\(?:[134]?c)&?[Hh]?[0-9A-Fa-f]{6,8}|\\frz-?\d")
_KARAOKE_TAG_RE = re.compile(r"\\(?:k|ko|kf|K)\d")
_PLACEHOLDER_RE = re.compile(r"[⟪⟫]")


# ── Veri nesneleri ──────────────────────────────────────────────────────────

@dataclass
class CuePair:
    """Bir altyazı ipucu: kaynak, çeviri ve süre (saniye — CPS için)."""

    index: int
    source: str = ""
    target: str = ""
    duration: float = 0.0


@dataclass
class QualityReport:
    """Değerlendirme sonucu — puan, not, kırılım, istatistik ve sorunlar."""

    score: float = 0.0
    grade: str = "D"
    breakdown: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    issues: list = field(default_factory=list)      # [{cue, rule, severity}]
    context: dict = field(default_factory=dict)     # wiki kartı özeti (varsa)

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "grade": self.grade,
            "breakdown": dict(self.breakdown),
            "stats": dict(self.stats),
            "issues": [dict(i) for i in self.issues],
            "context": dict(self.context),
        }

    def to_markdown(self) -> str:
        """Yalnız istatistik/satır no/kural kodu — HAM METİN SIZINTISI YOK."""
        lines = ["# Çeviri Kalite Raporu", ""]
        lines.append(f"**Puan: {self.score:.1f} / 100 — Harf notu: {self.grade}**")
        lines.append("")
        ctx = self.context or {}
        if ctx.get("wiki_slug") or ctx.get("wiki_status"):
            lines.append("## Kaynak Wiki Bağlamı")
            lines.append(f"- Wiki: `{ctx.get('wiki_slug', '-')}` — durum: "
                         f"{ctx.get('wiki_status', '-')}")
            lines.append("")
        lines.append("## Bileşen Kırılımı")
        lines.append("| Bileşen | Ağırlık | Puan |")
        lines.append("|---|---|---|")
        for name, weight in (("tag", TAG_WEIGHT), ("completion", COMPLETION_WEIGHT),
                             ("termbase", TERMBASE_WEIGHT),
                             ("readability", READABILITY_WEIGHT)):
            got = self.breakdown.get(name, 0.0)
            lines.append(f"| {name} | {weight:.0f} | {got:.1f} |")
        lines.append("")
        lines.append("## İstatistikler")
        for key in sorted(self.stats):
            lines.append(f"- {key}: {self.stats[key]}")
        lines.append("")
        lines.append("## Sorunlar (satır no + kural kodu)")
        if not self.issues:
            lines.append("- yok")
        else:
            lines.append("| Satır | Kural | Şiddet |")
            lines.append("|---|---|---|")
            for iss in self.issues:
                lines.append(f"| {iss.get('cue', '-')} | {iss.get('rule', '-')} "
                             f"| {iss.get('severity', '-')} |")
        lines.append("")
        return "\n".join(lines)


# ── Güvenli yardımcılar ─────────────────────────────────────────────────────

def _coerce_pair(item: Any, fallback_index: int) -> Optional[CuePair]:
    """CuePair / dict / nitelikli nesne → CuePair; tanınmazsa None."""
    try:
        if isinstance(item, CuePair):
            return item
        if isinstance(item, dict):
            return CuePair(
                index=_safe_int(item.get("index"), fallback_index),
                source=_as_str(item.get("source")),
                target=_as_str(item.get("target")),
                duration=_safe_float(item.get("duration")),
            )
        if not any(hasattr(item, a) for a in ("index", "source", "target", "duration")):
            return None                      # tanınmayan öğe — atlanır
        return CuePair(
            index=_safe_int(getattr(item, "index", None), fallback_index),
            source=_as_str(getattr(item, "source", "")),
            target=_as_str(getattr(item, "target", "")),
            duration=_safe_float(getattr(item, "duration", None)),
        )
    except Exception:
        return None


def _safe_int(value: Any, fallback: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return fallback


def _safe_float(value: Any) -> float:
    try:
        out = float(value)
        return out if out == out and out not in (float("inf"), float("-inf")) else 0.0
    except Exception:
        return 0.0


def _as_str(value: Any) -> str:
    return value if isinstance(value, str) else ("" if value is None else str(value))


def _norm(text: str) -> str:
    return " ".join((_as_str(text)).casefold().split())


def _visible_text(text: str) -> str:
    """ASS tag bloklarını ve baskı kırılmalarını atıp GÖRÜNEN metni verir."""
    out = _BLOCK_RE.sub(" ", _as_str(text))
    out = _BREAK_RE.sub(" ", out)
    return out


def _visual_lines(text: str) -> list:
    """\\N/\\n baskı kırılmalarından bölünmüş görünür satırlar."""
    parts = _BREAK_RE.split(_as_str(text))
    return [_visible_text(p).strip() for p in parts]


def _flatten_termbase(active_termbase: Any) -> dict:
    """{terim: çeviri} veya {grup: {terim: çeviri}} → düz sözlük (dayanıklı)."""
    out: dict = {}
    if not isinstance(active_termbase, dict):
        return out
    for key, value in active_termbase.items():
        if isinstance(value, str):
            term, expected = _as_str(key), value
        elif isinstance(value, dict):
            for term, expected in value.items():
                if isinstance(expected, str):
                    out[_norm(term)] = expected
            continue
        else:
            continue
        out[_norm(term)] = expected
    return out


# ── Değerlendirme ───────────────────────────────────────────────────────────

def evaluate_translation_quality(pairs: Iterable[Any], *,
                                 active_termbase: Optional[dict] = None,
                                 wiki_card=None,
                                 max_line_chars: int = 42,
                                 max_cps: float = 25.0) -> QualityReport:
    """0–100 puan + S/A/B/C/D notu üretir.

    pairs: CuePair (ya da {index, source, target, duration} dict'leri).
    active_termbase: {kaynak_terim: beklenen_çeviri} — verilmezse terim
      bileşeni TAM puan (15/15).
    wiki_card: WikiEvidenceCard/dict — yalnız bağlam (context) için; puanı
      DEĞİŞTİRMEZ.
    """
    if _safe_int(max_line_chars, 0) < 1:
        raise ValueError("max_line_chars >= 1 olmalı")
    if _safe_float(max_cps) <= 0:
        raise ValueError("max_cps > 0 olmalı")

    cues: list = []
    for i, item in enumerate(pairs or []):
        p = _coerce_pair(item, i)
        if p is not None:
            cues.append(p)

    issues: list = []
    n = len(cues)
    if n == 0:
        issues.append({"cue": -1, "rule": "no-cues", "severity": "heavy"})
        report = QualityReport(
            score=0.0, grade="D",
            breakdown={"tag": 0.0, "completion": 0.0, "termbase": 0.0,
                       "readability": 0.0},
            stats={"cues": 0}, issues=issues,
            context=_card_context(wiki_card),
        )
        return report

    # ── 1) Tag bütünlüğü (40) ──────────────────────────────────────────────
    q_sum = 0.0
    gradient_tags = 0
    karaoke_tags = 0
    src_gradient_tags = 0
    src_karaoke_tags = 0
    brace_imbalance = 0
    newline_chars = 0
    placeholder_leftovers = 0

    for p in cues:
        tgt = _as_str(p.target)
        src = _as_str(p.source)
        gradient_tags += len(_GRADIENT_TAG_RE.findall(tgt))
        karaoke_tags += len(_KARAOKE_TAG_RE.findall(tgt))
        src_gradient_tags += len(_GRADIENT_TAG_RE.findall(src))
        src_karaoke_tags += len(_KARAOKE_TAG_RE.findall(src))

        q = 1.0
        if tgt.count("{") != tgt.count("}"):
            q = 0.0
            brace_imbalance += 1
            issues.append({"cue": p.index, "rule": "brace-imbalance",
                           "severity": "heavy"})
        if "\n" in tgt or "\r" in tgt:
            q = 0.0
            newline_chars += 1
            issues.append({"cue": p.index, "rule": "newline-char",
                           "severity": "heavy"})
        if _PLACEHOLDER_RE.search(tgt):
            if q > 0.5:
                q = 0.5
            placeholder_leftovers += 1
            issues.append({"cue": p.index, "rule": "placeholder-leftover",
                           "severity": "minor"})
        q_sum += q

    tag_score = TAG_WEIGHT * (q_sum / n)

    # ── 2) Tamamlanma (30) ─────────────────────────────────────────────────
    completed = 0
    unchanged = 0
    for p in cues:
        tgt = _as_str(p.target).strip()
        if not tgt:
            issues.append({"cue": p.index, "rule": "empty-target",
                           "severity": "info"})
            continue
        completed += 1
        if tgt == _as_str(p.source).strip():
            unchanged += 1
            issues.append({"cue": p.index, "rule": "identical-unchanged",
                           "severity": "info"})
    completion_score = COMPLETION_WEIGHT * (completed / n)

    # ── 3) Terim sözlüğü uyumu (15) ────────────────────────────────────────
    tb = _flatten_termbase(active_termbase)
    if not tb:
        termbase_score = TERMBASE_WEIGHT
        affected = 0
        term_ok_count = 0
    else:
        affected = 0
        term_ok_count = 0
        for p in cues:
            src_n = _norm(p.source)
            tgt_n = _norm(p.target)
            expected = [exp for term, exp in tb.items()
                        if term and term in src_n and _norm(exp)]
            if not expected:
                continue
            affected += 1
            if all(_norm(exp) in tgt_n for exp in expected):
                term_ok_count += 1
            else:
                issues.append({"cue": p.index, "rule": "term-mismatch",
                               "severity": "minor"})
        termbase_score = (TERMBASE_WEIGHT if affected == 0
                          else TERMBASE_WEIGHT * (term_ok_count / affected))

    # ── 4) Türkçe okunabilirlik / CPS (15) ─────────────────────────────────
    checks = 0
    passed = 0
    long_lines = 0
    cps_violations = 0
    for p in cues:
        lines = [ln for ln in _visual_lines(p.target)]
        checks += 1
        if lines and all(len(ln) <= max_line_chars for ln in lines):
            passed += 1
        else:
            long_lines += 1
            issues.append({"cue": p.index, "rule": "line-too-long",
                           "severity": "minor"})
        if p.duration > 0:
            checks += 1
            cps = len(_visible_text(p.target).strip()) / p.duration
            if cps <= max_cps:
                passed += 1
            else:
                cps_violations += 1
                issues.append({"cue": p.index, "rule": "cps-high",
                               "severity": "minor"})
    readability_score = (READABILITY_WEIGHT * (passed / checks)
                         if checks else 0.0)

    score = round(tag_score + completion_score + termbase_score
                  + readability_score, 1)
    grade = "D"
    for letter, threshold in GRADE_THRESHOLDS:
        if score >= threshold:
            grade = letter
            break

    return QualityReport(
        score=score,
        grade=grade,
        breakdown={
            "tag": round(tag_score, 1),
            "completion": round(completion_score, 1),
            "termbase": round(termbase_score, 1),
            "readability": round(readability_score, 1),
        },
        stats={
            "cues": n,
            "completed": completed,
            "unchanged": unchanged,
            "empty_targets": n - completed,
            "brace_imbalance": brace_imbalance,
            "newline_chars": newline_chars,
            "placeholder_leftovers": placeholder_leftovers,
            "gradient_tags": gradient_tags,
            "karaoke_tags": karaoke_tags,
            "source_gradient_tags": src_gradient_tags,
            "source_karaoke_tags": src_karaoke_tags,
            "term_affected_cues": affected,
            "term_ok_cues": term_ok_count,
            "long_lines": long_lines,
            "cps_violations": cps_violations,
        },
        issues=issues,
        context=_card_context(wiki_card),
    )


def _card_context(wiki_card) -> dict:
    """wiki_card → yalnızca güvenli özet alanları (metin sızıntısı yok)."""
    try:
        if wiki_card is None:
            return {}
        data = wiki_card if isinstance(wiki_card, dict) else None
        if data is None:
            to_dict = getattr(wiki_card, "to_dict", None)
            if callable(to_dict):
                out = to_dict()
                data = out if isinstance(out, dict) else {}
        if not isinstance(data, dict):
            return {}
        return {
            "wiki_slug": _as_str(data.get("wiki_slug")),
            "wiki_status": _as_str(data.get("status_tr") or data.get("status")),
            "wiki_rule": _as_str(data.get("rule")),
            "wiki_source": _as_str(data.get("source")),
        }
    except Exception:
        return {}
