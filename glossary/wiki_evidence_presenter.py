#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
glossary/wiki_evidence_presenter.py
===================================
CharGate Kanıt Kartı Sunucusu — "Neden Bu Wiki Seçildi?"

char_gate (GateEvidence.to_dict()) + franchise_cache (franchises/{key}.json)
verisinden UI'a hazır kanıt kartı üretir:
  * Durum rozeti: Doğrulandı / Koşullu / Reddedildi (+ EN karşılığı)
  * H/N karakter eşleşme rozeti (örn. "H3/N5")
  * Platform (fandom | wiki.gg | miraheze | wikipedia | unknown)
  * Keşif kaynağı (wikidata-p4073, wikidata-sitelinks, slug-fallback, ...)
  * Kategori terim sayıları (franchise terms)
  * TR/EN açıklama metinleri

Sözleşmeler:
  * build_evidence_card(verification_dict, franchise_dict=None) — EKSİK ya da
    BOZUK veride ASLA çökmez; eksik alanlar güvenli varsayılanlarla dolar.
  * load_evidence_card_from_cache(wiki_slug, franchise_key="", cache_root=None)
    — franchise_cache yerleşimini okur; dosya yoksa "unknown" kart döner.
  * build_glossary_feature_banner(use_fandom_glossary=False, active_card=None)
    — Karar #2: varsayılan-kapalı bilgi bandı + tek tıkla açma eylemi.

Yalnızca standart kütüphane + glossary.franchise_cache (iç modül). Çevrimdışı.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

__all__ = [
    "WikiEvidenceCard",
    "build_evidence_card",
    "load_evidence_card_from_cache",
    "build_glossary_feature_banner",
]

_STATUS_LABELS = {
    "accepted": ("Doğrulandı", "Verified"),
    "provisional": ("Koşullu", "Conditional"),
    "rejected": ("Reddedildi", "Rejected"),
    "unknown": ("Bilinmiyor", "Unknown"),
}

_FANDOM_ONLY_SOURCES = ("wikidata-p4073", "wikidata-p6262", "slug-fallback")


# ── Veri nesnesi ────────────────────────────────────────────────────────────

@dataclass
class WikiEvidenceCard:
    """UI'a hazır "Neden bu wiki?" kanıt kartı."""

    status: str = "unknown"          # accepted | provisional | rejected | unknown
    status_tr: str = "Bilinmiyor"
    status_en: str = "Unknown"
    wiki_slug: str = ""
    platform: str = "unknown"        # fandom | wiki.gg | miraheze | wikipedia | unknown
    rule: str = ""
    source: str = ""                 # keşif kaynağı (wikidata-p4073, ...)
    hits: int = 0
    total: int = 0
    ratio: float = 0.0
    badge: str = "H0/N0"
    extra_evidence: bool = False
    category_counts: dict = field(default_factory=dict)   # {grup: adet}
    term_total: int = 0
    description_tr: str = ""
    description_en: str = ""
    warnings: tuple = ()
    checked_at: str = ""

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "status_tr": self.status_tr,
            "status_en": self.status_en,
            "wiki_slug": self.wiki_slug,
            "platform": self.platform,
            "rule": self.rule,
            "source": self.source,
            "hits": self.hits,
            "total": self.total,
            "ratio": self.ratio,
            "badge": self.badge,
            "extra_evidence": self.extra_evidence,
            "category_counts": dict(self.category_counts),
            "term_total": self.term_total,
            "description_tr": self.description_tr,
            "description_en": self.description_en,
            "warnings": list(self.warnings),
            "checked_at": self.checked_at,
        }


# ── Güvenli yardımcılar ─────────────────────────────────────────────────────

def _as_dict(obj: Any) -> dict:
    """dict / GateEvidence-benzeri → dict; bozuk girdi → {} (asla çökmez)."""
    if isinstance(obj, dict):
        return obj
    if obj is None:
        return {}
    to_dict = getattr(obj, "to_dict", None)
    if callable(to_dict):
        try:
            out = to_dict()
            return out if isinstance(out, dict) else {}
        except Exception:
            return {}
    return {}


def _safe_int(value: Any) -> int:
    try:
        return int(value)
    except Exception:
        return 0


def _safe_float(value: Any) -> float:
    try:
        return float(value)
    except Exception:
        return 0.0


def _detect_platform(v: dict, f: dict) -> str:
    """Kanıta dayalı platform tespiti — kanıt yoksa 'unknown' (tahmin yok)."""
    for d in (v, f):
        p = str(d.get("platform") or d.get("kind") or "").strip().lower()
        if p:
            return p
    for d in (v, f):
        for key in ("api_base", "url", "wiki_url", "target"):
            val = d.get(key)
            if isinstance(val, str) and val:
                low = val.lower()
                if "fandom.com" in low:
                    return "fandom"
                if "wiki.gg" in low:
                    return "wiki.gg"
                if "miraheze" in low:
                    return "miraheze"
                if "wikipedia.org" in low:
                    return "wikipedia"
    # P4073/P6262 Fandom'a özeldir; slug-fallback de Fandom slug'ı üretir.
    source = str(v.get("source") or f.get("source") or "").strip().lower()
    if any(source.startswith(p) for p in _FANDOM_ONLY_SOURCES):
        return "fandom"
    return "unknown"


def _category_counts(franchise: dict) -> dict:
    """franchise['terms'] → {grup: terim adedi} (bozuk yapıya dayanıklı)."""
    terms = franchise.get("terms")
    out: dict = {}
    if isinstance(terms, dict):
        for group, items in terms.items():
            if isinstance(items, (list, tuple, set, dict)):
                out[str(group)] = len(items)
            elif isinstance(items, str):
                out[str(group)] = 1 if items.strip() else 0
    return out


# ── Ana üretici ─────────────────────────────────────────────────────────────

def build_evidence_card(verification_dict, franchise_dict=None) -> WikiEvidenceCard:
    """char_gate doğrulama + franchise verisinden kanıt kartı üretir.

    Eksik/bozuk veride ASLA çökmez: bilinmeyen alanlar varsayılanla dolar,
    kart her zaman döner (durum 'unknown' olabilir).
    """
    try:
        v = _as_dict(verification_dict)
        f = _as_dict(franchise_dict)

        raw_decision = str(v.get("decision") or "").strip().lower()
        status = raw_decision if raw_decision in _STATUS_LABELS else "unknown"
        status_tr, status_en = _STATUS_LABELS[status]

        hits = max(0, _safe_int(v.get("hits")))
        total = max(0, _safe_int(v.get("total") if v.get("total") is not None
                                 else v.get("probed")))
        ratio = _safe_float(v.get("ratio"))
        if ratio <= 0.0 and total > 0:
            ratio = round(hits / total, 4)

        counts = _category_counts(f)
        term_total = sum(counts.values())
        wiki_slug = str(v.get("wiki") or f.get("wiki") or "").strip()

        raw_warnings = v.get("warnings")
        if not isinstance(raw_warnings, (list, tuple)):
            raw_warnings = []
        card = WikiEvidenceCard(
            status=status,
            status_tr=status_tr,
            status_en=status_en,
            wiki_slug=wiki_slug,
            platform=_detect_platform(v, f),
            rule=str(v.get("rule") or "").strip(),
            source=str(v.get("source") or "").strip(),
            hits=hits,
            total=total,
            ratio=ratio,
            badge=f"H{hits}/N{total}",
            extra_evidence=bool(v.get("extra_evidence")),
            category_counts=counts,
            term_total=term_total,
            checked_at=str(v.get("at") or "").strip(),
            warnings=tuple(str(w) for w in raw_warnings if w),
        )
        card.description_tr = (
            f"{status_tr} — {wiki_slug or 'bilinmeyen wiki'}: "
            f"{hits}/{total} ana karakter eşleşmesi ({card.badge}, "
            f"kural: {card.rule or '-'}), keşif kaynağı: {card.source or '-'}. "
            f"Toplam {term_total} terim, {len(counts)} kategori."
        )
        card.description_en = (
            f"{status_en} — {wiki_slug or 'unknown wiki'}: "
            f"{hits}/{total} main-character matches ({card.badge}, "
            f"rule: {card.rule or '-'}), discovery source: {card.source or '-'}. "
            f"{term_total} terms across {len(counts)} categories."
        )
        return card
    except Exception as exc:            # son savunma hattı — asla çökme
        return WikiEvidenceCard(
            warnings=(f"build-error:{type(exc).__name__}",),
        )


def load_evidence_card_from_cache(wiki_slug: str, franchise_key: str = "",
                                  cache_root=None) -> WikiEvidenceCard:
    """franchise_cache yerleşiminden kanıt kartı üretir (dosya yok → unknown).

    Okunan dosyalar:
      {root}/verification/{wiki_slug}.json   — GateEvidence.to_dict() çıktısı
      {root}/franchises/{franchise_key}.json — {"wiki", "terms", "metadata"}
    cache_root verilmezse franchise_cache.cache_root() çözümler.
    Bozuk JSON / eksik dosya / kök hatası → çökmez, 'unknown'/'cache-error'
    kartı döner.
    """
    try:
        from glossary import franchise_cache as _fc
        root = _fc.cache_root(cache_root)
        verification = _fc.get_verification(root, wiki_slug) or {}
        franchise = _fc.get_franchise(root, franchise_key) if franchise_key else None
        card = build_evidence_card(verification, franchise)
        if not card.wiki_slug:
            card.wiki_slug = str(wiki_slug or "")
        return card
    except Exception as exc:
        card = build_evidence_card({}, None)
        card.wiki_slug = str(wiki_slug or "")
        card.warnings = card.warnings + (f"cache-error:{type(exc).__name__}",)
        return card


def build_glossary_feature_banner(use_fandom_glossary: bool = False,
                                  active_card=None) -> dict:
    """Karar #2 bilgi bandı: varsayılan-kapalı → küçük bilgi bandı + tek tıkla aç.

    Dönen payload UI katmanı tarafından render edilir:
      kind, visible, severity, message (TR), message_en, action, card.
    active_card: WikiEvidenceCard ya da dict — varsa özet bandın içine girer.
    """
    card_dict = None
    try:
        if active_card is not None:
            if hasattr(active_card, "to_dict"):
                out = active_card.to_dict()
                card_dict = out if isinstance(out, dict) else None
            elif isinstance(active_card, dict):
                card_dict = dict(active_card)
    except Exception:
        card_dict = None

    enabled = bool(use_fandom_glossary)
    if enabled:
        message = ("Wiki Terim Motoru açık — karakter, mekan ve evren terimleri "
                   "otomatik toplanıyor.")
        message_en = ("Wiki Glossary Engine is ON — character, location and lore "
                      "terms are collected automatically.")
        if card_dict:
            message += (f" ({card_dict.get('wiki_slug') or '?'}: "
                        f"{card_dict.get('status_tr') or '?'}, "
                        f"{card_dict.get('badge') or '?'})")
            message_en += (f" ({card_dict.get('wiki_slug') or '?'}: "
                           f"{card_dict.get('status_en') or '?'}, "
                           f"{card_dict.get('badge') or '?'})")
        severity = "success"
        action = None
    else:
        message = ("Wiki Terim Motoru kapalı — karakter, mekan ve evren terimleri "
                   "otomatik toplanmıyor.")
        message_en = ("Wiki Glossary Engine is OFF — character, location and lore "
                      "terms are not being collected.")
        severity = "info"
        action = {
            "label": "Tek tıkla aç",
            "label_en": "Enable in one click",
            "set_pref": {"use_fandom_glossary": True},
            "icon": "auto_awesome",
        }

    return {
        "kind": "info_band",
        "visible": not enabled,
        "severity": severity,
        "message": message,
        "message_en": message_en,
        "action": action,
        "card": card_dict,
    }
