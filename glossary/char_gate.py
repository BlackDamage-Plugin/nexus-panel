"""
glossary/char_gate.py
=====================
Karakter Çapraz Doğrulama Kapısı — SIFIR YANLIŞ WİKİ.

Tek HTTP isteğiyle aday wikide main_characters sayfalarının gerçekten var
olduğunu doğrular; matematiksel karar tablosu:

  N = kişi sayısı, H = isabet sayısı (redirect'le çözülenler dahil)
  1. H = 0                         → REJECTED   (mutlak ret)
  2. N ≤ 2 (tek karakterli film)   → extra_evidence ? ACCEPTED : PROVISIONAL
  3. N ≥ 8 ve H ≥ 2 ve H/N < 0.30  → PROVISIONAL (franchise seyrelmesi şüphesi)
  4. H ≥ 2 veya H/N ≥ 0.30         → ACCEPTED
  5. diğer (H = 1, N ≥ 4)          → PROVISIONAL

Crossover blocklist → mutlak veto. Sonuç "Neden bu wiki?" kanıt nesnesidir.
İzole modül — HTTP enjekte edilebilir.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable, Optional

from glossary.mw_client import DEFAULT_TIMEOUT, MwClient, MwError, _default_http

ACCEPTED = "accepted"
PROVISIONAL = "provisional"
REJECTED = "rejected"

MAX_PROBE_NAMES = 20

# Mevcut wiki_api.CROSSOVER_BLOCKLIST ile uyumlu (evrensel-crossover wikiler)
CROSSOVER_BLOCKLIST = re.compile(
    r"^(hero|heroes|villains?|protagonist|antagonists?|characters?|allfiction|"
    r"listofdeaths|love-interest|vsbattles|powerlisting|superpower|"
    r"deathbattle.*|fictional-battle.*|dubbing.*|.*-fanon|fanon.*|ideas)$"
)


# ── Veri nesneleri ──────────────────────────────────────────────────────────

@dataclass
class GateEvidence:
    """'Neden bu wiki?' kanıt nesnesi — UI rozeti ve audit için."""
    wiki: str = ""
    decision: str = REJECTED
    rule: str = ""
    probed: int = 0
    hits: int = 0
    ratio: float = 0.0
    extra_evidence: bool = False
    source: str = ""
    evidence: list = field(default_factory=list)   # [{name, resolved, pageid, hit}]
    warnings: list = field(default_factory=list)
    at: str = ""

    def to_dict(self) -> dict:
        return {
            "wiki": self.wiki, "decision": self.decision, "rule": self.rule,
            "probed": self.probed, "hits": self.hits, "ratio": round(self.ratio, 4),
            "extra_evidence": self.extra_evidence, "source": self.source,
            "evidence": self.evidence, "warnings": self.warnings, "at": self.at,
        }


# ── İsim varyantları ve normalizasyon ──────────────────────────────────────

def name_variants(names: Iterable[str]) -> list:
    """'Godou Kusanagi' → hem kendisi hem 'Kinanagi Godou' (romaji sıra farkı)."""
    out: list = []
    seen: set = set()
    for n in names:
        n = (n or "").strip()
        if not n:
            continue
        for cand in (n, *(_flip(n),)):
            key = normalize_name(cand)
            if key and key not in seen:
                seen.add(key)
                out.append(cand)
    return out


def _flip(full_name: str) -> str:
    parts = full_name.split()
    return f"{parts[1]} {parts[0]}" if len(parts) == 2 else ""


def normalize_name(value: str) -> str:
    """Casefold + diakritik-strip + boşluk sadeleştirme (karşılaştırma için)."""
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = value.casefold()
    for tail in ("'s", "’s", "'", "’"):
        if value.endswith(tail):
            value = value[: -len(tail)]
    return " ".join(value.split())


# ── Formal karar fonksiyonu (saf) ──────────────────────────────────────────

def evaluate_gate(hits: int, total: int, extra_evidence: bool = False) -> tuple:
    """Karar tablosu → (decision, rule). Tek doğruluk kaynağı."""
    if total <= 0:
        return REJECTED, "no-characters"
    if hits <= 0:
        return REJECTED, "h0-absolute-reject"
    if total <= 2:
        # tek karakterli film / niş eser: ikinci kanıt şart (P6262, rare-term vb.)
        if extra_evidence:
            return ACCEPTED, "degenerate-film-with-evidence"
        return PROVISIONAL, "degenerate-film-needs-evidence"
    ratio = hits / total
    if total >= 8 and hits >= 2 and ratio < 0.30:
        return PROVISIONAL, "franchise-dilution-suspect"
    if hits >= 2 or ratio >= 0.30:
        return ACCEPTED, "h2-or-ratio30"
    return PROVISIONAL, "single-hit-insufficient"


# ── Kapı ────────────────────────────────────────────────────────────────────

def _wiki_slug_from_api_base(api_base: str) -> str:
    m = re.search(r"https?://([a-z0-9-]+)\.", api_base or "", re.I)
    return (m.group(1) if m else "").lower()


def run_gate(api_base: str, main_characters: Iterable[str],
             source: str = "", extra_evidence: bool = False,
             rare_terms: Optional[Iterable[str]] = None,
             http=None, client: Optional[MwClient] = None) -> GateEvidence:
    """
    Tek HTTP isteğiyle karakter kapısı. main_characters: 5-15 kesin ana karakter
    (N<5 olabilir — film vakaları). Sonuç her zaman GateEvidence.
    """
    names = [n.strip() for n in (main_characters or []) if n and n.strip()]
    slug = _wiki_slug_from_api_base(api_base)
    now = datetime.now(timezone.utc).isoformat()

    if CROSSOVER_BLOCKLIST.match(slug):
        return GateEvidence(wiki=slug, decision=REJECTED, rule="crossover-blocklist",
                            source=source, at=now)

    if not names:
        return GateEvidence(wiki=slug, decision=REJECTED, rule="no-characters",
                            source=source, at=now)

    if client is None:
        client = MwClient(api_base, http=http or _default_http, timeout=DEFAULT_TIMEOUT)

    # kişi → varyantlar (≤20 probe sınırı)
    person_variants: list = []
    for person in names:
        person_variants.append((person, name_variants([person])))
    probe_to_persons: dict = {}
    for idx, (_person, variants) in enumerate(person_variants):
        for v in variants[:2]:                     # öz + sıra tersi
            probe_to_persons.setdefault(v, set()).add(idx)

    probes = list(probe_to_persons.keys())[:MAX_PROBE_NAMES]
    rare_list = [r.strip() for r in (rare_terms or []) if r and r.strip()][:3]
    if rare_list:
        for r in rare_list:
            probe_to_persons.setdefault(r, set())   # nadir terim — kanıt satırı

    all_titles = probes + [r for r in rare_list if r not in probes]

    try:
        result = client.probe_existing(all_titles)
    except MwError as exc:
        return GateEvidence(wiki=slug, decision=REJECTED, rule=f"probe-failed:{exc}",
                            source=source, at=now)

    # kişi bazında isabet
    person_hit: dict = {}
    evidence_rows: list = []
    for probe, persons in probe_to_persons.items():
        info = result.get(probe) or {"hit": False, "resolved": probe, "pageid": None}
        evidence_rows.append({"name": probe, "resolved": info.get("resolved"),
                              "pageid": info.get("pageid"), "hit": bool(info.get("hit"))})
        if info.get("hit"):
            for pidx in persons:
                person_hit[pidx] = True

    hits = sum(1 for idx in range(len(person_variants)) if person_hit.get(idx))
    total = len(person_variants)
    ratio = hits / total if total else 0.0

    rare_hit = any(result.get(r, {}).get("hit") for r in rare_list)
    extra = bool(extra_evidence or rare_hit or
                 (slug and any(e["hit"] for e in evidence_rows
                               if ":" in (e.get("name") or ""))))  # P6262 tarzı kanıt satırı

    decision, rule = evaluate_gate(hits, total, extra_evidence=extra)

    warnings: list = []
    if decision == ACCEPTED and total >= 8 and ratio < 0.30:
        warnings.append("dilution: H>=2 fakat oran <%30")
    if decision == ACCEPTED and hits < total:
        missing = [p for i, (p, _v) in enumerate(person_variants) if not person_hit.get(i)]
        warnings.append(f"eksik karakterler: {', '.join(missing[:5])}")

    return GateEvidence(
        wiki=slug, decision=decision, rule=rule,
        probed=total, hits=hits, ratio=ratio,
        extra_evidence=extra, source=source,
        evidence=evidence_rows, warnings=warnings, at=now,
    )


# ── UX: varsayılan seçim politikası (Karar #1) ─────────────────────────────

def default_selections(groups: dict, decision: str) -> dict:
    """
    Karar #1: PROVISIONAL wikilerde characters dışı gruplar
    selected_by_default=False; kullanıcı checkbox ile açabilir.
    Döner: {group: selected_by_default_bool}
    """
    out: dict = {}
    for group in groups:
        if decision == PROVISIONAL and group != "characters":
            out[group] = False
        else:
            out[group] = True
    return out
