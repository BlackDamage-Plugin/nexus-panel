"""
tests/test_wiki_evidence_and_quality_report.py
==============================================
WikiEvidenceCard sunucusu + Çeviri Kalite/Güvenlik Denetim Raporu — OFFLINE.

Kapsam:
  * glossary/wiki_evidence_presenter.py     — kanıt kartı, cache okuma, karar #2 bandı
  * processor/translation_quality_report.py — 0-100 puan + S/A/B/C/D, markdown sızıntısız

processor/__init__.py üretim zincirini import ettiği için rapor modülü
importlib ile DOSYADAN yüklenir (paket __init__'i hiç çalıştırılmaz) —
böylece test %100 offline ve stdlib kalır.

Çalıştırma:
    python -m unittest tests/test_wiki_evidence_and_quality_report.py -v
"""
from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from glossary.wiki_evidence_presenter import (  # noqa: E402
    WikiEvidenceCard, build_evidence_card, build_glossary_feature_banner,
    load_evidence_card_from_cache,
)
from glossary import franchise_cache as fc  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "translation_quality_report",
    _REPO / "processor" / "translation_quality_report.py")
tqr = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("translation_quality_report", tqr)  # dataclass (Py3.11) için
_spec.loader.exec_module(tqr)

CuePair = tqr.CuePair
evaluate_translation_quality = tqr.evaluate_translation_quality


def _full_verification(**over):
    """GateEvidence.to_dict() biçiminde tam doğrulama sözlüğü."""
    data = {
        "wiki": "swordartonline", "decision": "accepted",
        "rule": "h2-or-ratio30", "probed": 5, "hits": 3, "ratio": 0.6,
        "extra_evidence": True, "source": "wikidata-p4073",
        "evidence": [{"name": "Kirito", "resolved": "Kirito", "pageid": 1,
                      "hit": True}],
        "warnings": ["w1"], "at": "2026-12-14T00:00:00Z",
    }
    data.update(over)
    return data


def _franchise_dict(**over):
    data = {"wiki": "swordartonline",
            "terms": {"characters": ["Kirito", "Asuna"], "items": ["Anneal Blade"]},
            "metadata": {"abstract": "gizli franchise özeti"}}
    data.update(over)
    return data


# ═══════════════════════════════════════════════════════════════════════════
# 1) WikiEvidenceCard — build_evidence_card
# ═══════════════════════════════════════════════════════════════════════════

class TestBuildEvidenceCard(unittest.TestCase):

    def test_accepted_status_labels(self):
        card = build_evidence_card({"decision": "accepted"})
        self.assertEqual(card.status, "accepted")
        self.assertEqual(card.status_tr, "Doğrulandı")
        self.assertEqual(card.status_en, "Verified")

    def test_provisional_status_labels(self):
        card = build_evidence_card({"decision": "provisional"})
        self.assertEqual(card.status_tr, "Koşullu")
        self.assertEqual(card.status_en, "Conditional")

    def test_rejected_status_labels(self):
        card = build_evidence_card({"decision": "rejected"})
        self.assertEqual(card.status_tr, "Reddedildi")
        self.assertEqual(card.status_en, "Rejected")

    def test_unknown_decision_maps_to_unknown(self):
        card = build_evidence_card({"decision": "onaylandi"})
        self.assertEqual(card.status, "unknown")
        self.assertEqual(card.status_tr, "Bilinmiyor")

    def test_none_input_never_crashes(self):
        card = build_evidence_card(None, None)
        self.assertEqual(card.status, "unknown")
        self.assertEqual(card.badge, "H0/N0")

    def test_non_dict_input_never_crashes(self):
        card = build_evidence_card(42, "bozuk")
        self.assertEqual(card.status, "unknown")

    def test_broken_field_types_never_crash(self):
        card = build_evidence_card({"decision": 123, "hits": "x", "total": None,
                                    "ratio": "yarım", "warnings": "sagmal",
                                    "extra_evidence": "evet"})
        self.assertEqual(card.hits, 0)
        self.assertEqual(card.warnings, ())
        self.assertEqual(card.ratio, 0.0)

    def test_gate_evidence_to_dict_shape_total_from_probed(self):
        card = build_evidence_card(_full_verification())
        self.assertEqual(card.total, 5)          # 'total' yok → probed
        self.assertEqual(card.hits, 3)
        self.assertEqual(card.badge, "H3/N5")

    def test_ratio_computed_when_missing(self):
        card = build_evidence_card({"decision": "provisional", "hits": 1,
                                    "probed": 4})
        self.assertAlmostEqual(card.ratio, 0.25)

    def test_ratio_preserved_when_given(self):
        card = build_evidence_card(_full_verification())
        self.assertAlmostEqual(card.ratio, 0.6)

    def test_extra_evidence_and_warnings_and_timestamp(self):
        card = build_evidence_card(_full_verification())
        self.assertTrue(card.extra_evidence)
        self.assertEqual(card.warnings, ("w1",))
        self.assertEqual(card.checked_at, "2026-12-14T00:00:00Z")

    def test_platform_fandom_from_p4073_source(self):
        card = build_evidence_card(_full_verification())
        self.assertEqual(card.platform, "fandom")

    def test_platform_from_api_base_url(self):
        card = build_evidence_card({"decision": "accepted",
                                    "api_base": "https://x.wiki.gg/api.php"})
        self.assertEqual(card.platform, "wiki.gg")

    def test_platform_miraheze_from_url(self):
        card = build_evidence_card({"decision": "accepted", "url": "https://tr.miraheze.org/wiki/X"})
        self.assertEqual(card.platform, "miraheze")

    def test_platform_wikipedia_from_api_base(self):
        card = build_evidence_card({"decision": "accepted",
                                    "api_base": "https://en.wikipedia.org/w/api.php"})
        self.assertEqual(card.platform, "wikipedia")

    def test_platform_explicit_key_wins(self):
        card = build_evidence_card({"decision": "accepted", "platform": "wiki.gg"})
        self.assertEqual(card.platform, "wiki.gg")

    def test_platform_unknown_without_evidence(self):
        card = build_evidence_card({"decision": "accepted", "wiki": "somewiki"})
        self.assertEqual(card.platform, "unknown")

    def test_platform_fandom_from_slug_fallback_source(self):
        card = build_evidence_card({"decision": "rejected", "source": "slug-fallback"})
        self.assertEqual(card.platform, "fandom")

    def test_source_and_rule_preserved(self):
        card = build_evidence_card(_full_verification())
        self.assertEqual(card.source, "wikidata-p4073")
        self.assertEqual(card.rule, "h2-or-ratio30")

    def test_category_counts_from_franchise_terms(self):
        card = build_evidence_card(_full_verification(), _franchise_dict())
        self.assertEqual(card.category_counts, {"characters": 2, "items": 1})
        self.assertEqual(card.term_total, 3)

    def test_category_counts_broken_terms_survives(self):
        card = build_evidence_card({}, {"terms": "bozuk", "wiki": "w"})
        self.assertEqual(card.category_counts, {})

    def test_franchise_none_counts_empty(self):
        card = build_evidence_card(_full_verification(), None)
        self.assertEqual(card.category_counts, {})
        self.assertEqual(card.term_total, 0)

    def test_descriptions_contain_badge_and_slug(self):
        card = build_evidence_card(_full_verification(), _franchise_dict())
        self.assertIn("H3/N5", card.description_tr)
        self.assertIn("Doğrulandı", card.description_tr)
        self.assertIn("swordartonline", card.description_tr)
        self.assertIn("H3/N5", card.description_en)
        self.assertIn("Verified", card.description_en)

    def test_descriptions_do_not_leak_franchise_metadata(self):
        card = build_evidence_card(_full_verification(), _franchise_dict())
        self.assertNotIn("gizli franchise özeti", card.description_tr)
        self.assertNotIn("gizli franchise özeti", card.description_en)

    def test_to_dict_roundtrip_keys(self):
        d = build_evidence_card(_full_verification(), _franchise_dict()).to_dict()
        for key in ("status", "status_tr", "status_en", "wiki_slug", "platform",
                    "rule", "source", "hits", "total", "ratio", "badge",
                    "extra_evidence", "category_counts", "term_total",
                    "description_tr", "description_en", "warnings", "checked_at"):
            self.assertIn(key, d)
        self.assertEqual(d["warnings"], ["w1"])

    def test_gate_evidence_object_accepted(self):
        class _Ev:
            def to_dict(self):
                return _full_verification()

        card = build_evidence_card(_Ev(), None)
        self.assertEqual(card.status, "accepted")
        self.assertEqual(card.badge, "H3/N5")

    def test_gate_evidence_object_broken_to_dict(self):
        class _Ev:
            def to_dict(self):
                raise RuntimeError("patladı")

        card = build_evidence_card(_Ev(), None)
        self.assertEqual(card.status, "unknown")


# ═══════════════════════════════════════════════════════════════════════════
# 2) load_evidence_card_from_cache
# ═══════════════════════════════════════════════════════════════════════════

class TestLoadEvidenceCardFromCache(unittest.TestCase):

    def setUp(self):
        fc.clear_memory()
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        fc.clear_memory()
        self._tmp.cleanup()

    def test_load_full_card_from_cache(self):
        fc.put_verification(self.root, "saowiki", _full_verification(wiki="saowiki"))
        fc.put_franchise(self.root, "wd_Q1", _franchise_dict(wiki="saowiki"))
        card = load_evidence_card_from_cache("saowiki", "wd_Q1",
                                             cache_root=self.root)
        self.assertEqual(card.status, "accepted")
        self.assertEqual(card.wiki_slug, "saowiki")
        self.assertEqual(card.badge, "H3/N5")
        self.assertEqual(card.category_counts, {"characters": 2, "items": 1})

    def test_load_missing_verification_unknown_no_crash(self):
        card = load_evidence_card_from_cache("olmayanwiki", cache_root=self.root)
        self.assertEqual(card.status, "unknown")
        self.assertEqual(card.wiki_slug, "olmayanwiki")

    def test_load_empty_franchise_key_skips_franchise(self):
        fc.put_verification(self.root, "w1", _full_verification(wiki="w1"))
        card = load_evidence_card_from_cache("w1", "", cache_root=self.root)
        self.assertEqual(card.status, "accepted")
        self.assertEqual(card.category_counts, {})

    def test_load_missing_franchise_with_key_no_crash(self):
        fc.put_verification(self.root, "w2", _full_verification(wiki="w2"))
        card = load_evidence_card_from_cache("w2", "wd_yok", cache_root=self.root)
        self.assertEqual(card.status, "accepted")
        self.assertEqual(card.category_counts, {})

    def test_load_broken_json_no_crash(self):
        path = fc.verification_path(self.root, "kirliwiki")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{bu json değil", encoding="utf-8")
        card = load_evidence_card_from_cache("kirliwiki", cache_root=self.root)
        self.assertIsInstance(card, WikiEvidenceCard)
        self.assertEqual(card.status, "unknown")

    def test_load_empty_slug_no_crash(self):
        card = load_evidence_card_from_cache("", cache_root=self.root)
        self.assertIsInstance(card, WikiEvidenceCard)

    def test_load_default_cache_root_smoke(self):
        # Gerçek kök çözümlenir; dosya yok → unknown kart, çökme yok.
        card = load_evidence_card_from_cache("smoke-test-olmayan-slug")
        self.assertIsInstance(card, WikiEvidenceCard)
        self.assertEqual(card.status, "unknown")

    def test_load_partial_verification_counts(self):
        fc.put_verification(self.root, "kismi", {"decision": "provisional",
                                                 "hits": 2, "probed": 6})
        card = load_evidence_card_from_cache("kismi", cache_root=self.root)
        self.assertEqual(card.badge, "H2/N6")
        self.assertEqual(card.status_tr, "Koşullu")


# ═══════════════════════════════════════════════════════════════════════════
# 3) build_glossary_feature_banner (Karar #2)
# ═══════════════════════════════════════════════════════════════════════════

class TestFeatureBanner(unittest.TestCase):

    def test_default_off_visible_with_action(self):
        b = build_glossary_feature_banner()
        self.assertEqual(b["kind"], "info_band")
        self.assertTrue(b["visible"])
        self.assertEqual(b["severity"], "info")
        self.assertEqual(b["action"]["set_pref"], {"use_fandom_glossary": True})

    def test_enabled_hidden_without_action(self):
        b = build_glossary_feature_banner(use_fandom_glossary=True)
        self.assertFalse(b["visible"])
        self.assertIsNone(b["action"])
        self.assertEqual(b["severity"], "success")

    def test_messages_tr_en_present(self):
        off = build_glossary_feature_banner(False)
        on = build_glossary_feature_banner(True)
        for b in (off, on):
            self.assertTrue(b["message"])
            self.assertTrue(b["message_en"])

    def test_one_click_action_labels(self):
        b = build_glossary_feature_banner(False)
        self.assertEqual(b["action"]["label"], "Tek tıkla aç")
        self.assertEqual(b["action"]["icon"], "auto_awesome")

    def test_active_card_included_in_payload(self):
        card = build_evidence_card(_full_verification())
        b = build_glossary_feature_banner(False, active_card=card)
        self.assertEqual(b["card"]["status"], "accepted")
        self.assertEqual(b["card"]["badge"], "H3/N5")

    def test_active_card_dict_form(self):
        b = build_glossary_feature_banner(False,
                                          active_card={"status_tr": "Koşullu"})
        self.assertEqual(b["card"]["status_tr"], "Koşullu")

    def test_enabled_message_contains_card_summary(self):
        card = build_evidence_card(_full_verification())
        b = build_glossary_feature_banner(True, active_card=card)
        self.assertIn("Doğrulandı", b["message"])
        self.assertIn("H3/N5", b["message"])

    def test_broken_active_card_never_crashes(self):
        b = build_glossary_feature_banner(False, active_card=object())
        self.assertIsNone(b["card"])


# ═══════════════════════════════════════════════════════════════════════════
# 4) evaluate_translation_quality
# ═══════════════════════════════════════════════════════════════════════════

class TestQualityScoring(unittest.TestCase):

    def test_perfect_pair_score_100_grade_s(self):
        r = evaluate_translation_quality(
            [CuePair(0, "Merhaba dunya", "Merhaba dünya", 2.0)])
        self.assertEqual(r.score, 100.0)
        self.assertEqual(r.grade, "S")

    def test_grade_a_threshold(self):
        # 50 karakterlik satır → okunabilirlik 0 → 40+30+15+0 = 85 → A
        r = evaluate_translation_quality(
            [CuePair(0, "kaynak", "x" * 50, 0.0)], max_line_chars=42)
        self.assertEqual(r.score, 85.0)
        self.assertEqual(r.grade, "A")

    def test_grade_b_threshold(self):
        # iki ipucu: biri ağır tag hatası → tag 20 → 20+30+15+15 = 80 → B
        r = evaluate_translation_quality([
            CuePair(0, "a", "temiz çeviri", 1.0),
            CuePair(1, "b", "{{", 1.0),
        ])
        self.assertEqual(r.score, 80.0)
        self.assertEqual(r.grade, "B")

    def test_grade_c_threshold(self):
        # tek ipucu dengesiz parantez → 0+30+15+15 = 60 → C
        r = evaluate_translation_quality([CuePair(0, "x", "{{")])
        self.assertEqual(r.score, 60.0)
        self.assertEqual(r.grade, "C")

    def test_grade_d_empty_input(self):
        r = evaluate_translation_quality([])
        self.assertEqual(r.score, 0.0)
        self.assertEqual(r.grade, "D")
        self.assertEqual(r.issues[0]["rule"], "no-cues")

    def test_empty_pairs_breakdown_all_zero(self):
        r = evaluate_translation_quality([])
        self.assertEqual(r.breakdown,
                         {"tag": 0.0, "completion": 0.0, "termbase": 0.0,
                          "readability": 0.0})

    def test_brace_imbalance_heavy_penalty(self):
        r = evaluate_translation_quality([CuePair(0, "x", "{{")])
        self.assertEqual(r.breakdown["tag"], 0.0)
        self.assertIn("brace-imbalance", [i["rule"] for i in r.issues])
        self.assertEqual(r.stats["brace_imbalance"], 1)

    def test_newline_char_heavy_penalty(self):
        r = evaluate_translation_quality([CuePair(0, "x", "a\nb")])
        self.assertEqual(r.breakdown["tag"], 0.0)
        self.assertIn("newline-char", [i["rule"] for i in r.issues])

    def test_placeholder_leftover_minor_half(self):
        r = evaluate_translation_quality([CuePair(0, "x", "a ⟪NX_0001⟫ b")])
        self.assertEqual(r.breakdown["tag"], 20.0)     # 40 * 0.5

    def test_tag_mixed_cues_average(self):
        r = evaluate_translation_quality([
            CuePair(0, "a", "temiz", 1.0),
            CuePair(1, "b", "satır\nsonu", 1.0),
        ])
        self.assertEqual(r.breakdown["tag"], 20.0)     # (1+0)/2 * 40

    def test_balanced_tags_full_score(self):
        r = evaluate_translation_quality(
            [CuePair(0, "x", r"{\i1}dengeli{\i0} metin", 1.0)])
        self.assertEqual(r.breakdown["tag"], 40.0)

    def test_completion_partial(self):
        pairs = [CuePair(0, "a", "çeviri"), CuePair(1, "b", ""),
                 CuePair(2, "c", "   "), CuePair(3, "d", "dolu")]
        r = evaluate_translation_quality(pairs)
        self.assertEqual(r.breakdown["completion"], 15.0)   # 2/4
        self.assertEqual(r.stats["empty_targets"], 2)

    def test_completion_full(self):
        r = evaluate_translation_quality([CuePair(0, "a", "bir"),
                                          CuePair(1, "b", "iki")])
        self.assertEqual(r.breakdown["completion"], 30.0)

    def test_unchanged_counted_in_stats(self):
        r = evaluate_translation_quality([CuePair(0, "aynı metin", "aynı metin")])
        self.assertEqual(r.stats["unchanged"], 1)
        self.assertIn("identical-unchanged", [i["rule"] for i in r.issues])

    def test_termbase_compliance_full(self):
        r = evaluate_translation_quality(
            [CuePair(0, "Kirito geldi", "Kirito burada", 1.0)],
            active_termbase={"Kirito": "Kirito"})
        self.assertEqual(r.breakdown["termbase"], 15.0)

    def test_termbase_mismatch(self):
        r = evaluate_translation_quality(
            [CuePair(0, "Kirito geldi", "O burada", 1.0)],
            active_termbase={"Kirito": "Kirito"})
        self.assertEqual(r.breakdown["termbase"], 0.0)
        self.assertIn("term-mismatch", [i["rule"] for i in r.issues])

    def test_termbase_nested_group_form(self):
        r = evaluate_translation_quality(
            [CuePair(0, "Kirito geldi", "Kirito burada", 1.0)],
            active_termbase={"characters": {"Kirito": "Kirito"}})
        self.assertEqual(r.breakdown["termbase"], 15.0)

    def test_termbase_not_in_source_neutral_full(self):
        r = evaluate_translation_quality(
            [CuePair(0, "başka cümle", "başka çeviri", 1.0)],
            active_termbase={"Kirito": "Kirito"})
        self.assertEqual(r.breakdown["termbase"], 15.0)
        self.assertEqual(r.stats["term_affected_cues"], 0)

    def test_no_termbase_full_score(self):
        r = evaluate_translation_quality([CuePair(0, "a", "b", 1.0)])
        self.assertEqual(r.breakdown["termbase"], 15.0)

    def test_termbase_partial_two_cues(self):
        r = evaluate_translation_quality([
            CuePair(0, "Kirito geldi", "Kirito burada", 1.0),
            CuePair(1, "Asuna geldi", "O geldi", 1.0),
        ], active_termbase={"Kirito": "Kirito", "Asuna": "Asuna"})
        self.assertEqual(r.breakdown["termbase"], 7.5)      # 1/2

    def test_line_too_long_violation(self):
        r = evaluate_translation_quality([CuePair(0, "a", "x" * 50, 0.0)],
                                         max_line_chars=42)
        self.assertIn("line-too-long", [i["rule"] for i in r.issues])
        self.assertEqual(r.stats["long_lines"], 1)

    def test_cps_violation(self):
        r = evaluate_translation_quality(
            [CuePair(0, "a", "abcdefghij", 0.2)], max_cps=25.0)
        self.assertIn("cps-high", [i["rule"] for i in r.issues])
        self.assertEqual(r.stats["cps_violations"], 1)
        self.assertEqual(r.breakdown["readability"], 7.5)   # 1/2 kontrol geçti

    def test_cps_exact_boundary_passes(self):
        r = evaluate_translation_quality(
            [CuePair(0, "a", "x" * 25, 1.0)], max_cps=25.0)
        self.assertEqual(r.breakdown["readability"], 15.0)

    def test_cps_skipped_without_duration(self):
        r = evaluate_translation_quality([CuePair(0, "a", "kısa", 0.0)])
        self.assertEqual(r.stats["cps_violations"], 0)
        self.assertEqual(r.breakdown["readability"], 15.0)

    def test_visual_lines_split_on_breaks(self):
        r = evaluate_translation_quality([CuePair(0, "a", r"aa\Nbb", 1.0)],
                                         max_line_chars=42)
        self.assertEqual(r.breakdown["readability"], 15.0)  # iki kısa satır
        r2 = evaluate_translation_quality(
            [CuePair(0, "a", r"aa\N" + "b" * 50, 1.0)], max_line_chars=42)
        self.assertEqual(r2.breakdown["readability"], 0.0)  # ikinci satır uzun

    def test_gradient_and_karaoke_tags_counted(self):
        r = evaluate_translation_quality([CuePair(
            0, r"{\frz10}X{\k5}Y",
            r"{\c&HFF0000&}A{\c&H00FF00&}B{\kf20}C", 1.0)])
        self.assertEqual(r.stats["gradient_tags"], 2)
        self.assertEqual(r.stats["karaoke_tags"], 1)
        self.assertEqual(r.stats["source_gradient_tags"], 1)
        self.assertEqual(r.stats["source_karaoke_tags"], 1)

    def test_frz_counts_as_gradient(self):
        r = evaluate_translation_quality([CuePair(0, "a", r"{\frz-10.5}X{\frz20}Y")])
        self.assertEqual(r.stats["gradient_tags"], 2)


class TestQualityRobustness(unittest.TestCase):

    def test_dict_pairs_accepted(self):
        r = evaluate_translation_quality(
            [{"index": 7, "source": "a", "target": "b", "duration": 1.0}])
        self.assertEqual(r.stats["cues"], 1)
        self.assertEqual(r.score, 100.0)

    def test_dict_pair_none_target_no_crash(self):
        r = evaluate_translation_quality([{"index": 3, "source": "a", "target": None}])
        self.assertEqual(r.stats["empty_targets"], 1)
        self.assertEqual(r.issues[0]["cue"], 3)

    def test_attribute_objects_accepted(self):
        class _P:
            index = 9
            source = "kaynak"
            target = "hedef"
            duration = 1.0

        r = evaluate_translation_quality([_P()])
        self.assertEqual(r.score, 100.0)

    def test_unrecognized_items_skipped(self):
        r = evaluate_translation_quality([None, 42, CuePair(0, "a", "b", 1.0)])
        self.assertEqual(r.stats["cues"], 1)

    def test_invalid_max_line_chars_raises(self):
        with self.assertRaises(ValueError):
            evaluate_translation_quality([], max_line_chars=0)

    def test_invalid_max_cps_raises(self):
        with self.assertRaises(ValueError):
            evaluate_translation_quality([], max_cps=0)


class TestQualityReportOutput(unittest.TestCase):

    def _report(self):
        return evaluate_translation_quality([
            CuePair(0, "GizliKaynakCumlesi123", "GizliHedefCumlesi456", 1.0),
            CuePair(1, "ikinci kaynak", "", 0.0),
        ], active_termbase={"Kirito": "Kirito"},
            wiki_card=build_evidence_card(_full_verification()))

    def test_to_dict_keys(self):
        d = self._report().to_dict()
        for key in ("score", "grade", "breakdown", "stats", "issues", "context"):
            self.assertIn(key, d)

    def test_to_markdown_no_text_leak(self):
        md = self._report().to_markdown()
        self.assertNotIn("GizliKaynakCumlesi123", md)
        self.assertNotIn("GizliHedefCumlesi456", md)
        self.assertNotIn("ikinci kaynak", md)

    def test_to_markdown_has_score_and_grade(self):
        md = self._report().to_markdown()
        self.assertIn("Puan:", md)
        self.assertIn("Harf notu:", md)

    def test_to_markdown_breakdown_table(self):
        md = self._report().to_markdown()
        for name in ("tag", "completion", "termbase", "readability"):
            self.assertIn(f"| {name} |", md)

    def test_issues_carry_line_numbers_not_text(self):
        r = self._report()
        for iss in r.issues:
            self.assertIn("cue", iss)
            self.assertIn("rule", iss)
            self.assertNotIn("Gizli", str(iss))

    def test_wiki_card_context_in_report(self):
        r = self._report()
        self.assertEqual(r.context["wiki_slug"], "swordartonline")
        self.assertEqual(r.context["wiki_status"], "Doğrulandı")

    def test_wiki_card_dict_context(self):
        r = evaluate_translation_quality(
            [CuePair(0, "a", "b")], wiki_card={"wiki_slug": "w", "status": "accepted"})
        self.assertEqual(r.context["wiki_slug"], "w")

    def test_wiki_card_none_context_empty(self):
        r = evaluate_translation_quality([CuePair(0, "a", "b")])
        self.assertEqual(r.context, {})

    def test_context_does_not_affect_score(self):
        with_card = evaluate_translation_quality(
            [CuePair(0, "a", "b", 1.0)],
            wiki_card=build_evidence_card(_full_verification()))
        without = evaluate_translation_quality([CuePair(0, "a", "b", 1.0)])
        self.assertEqual(with_card.score, without.score)

    def test_markdown_stats_section_lists_counts(self):
        md = self._report().to_markdown()
        self.assertIn("cues: 2", md)
        self.assertIn("empty_targets: 1", md)

    def test_markdown_issues_table_rows(self):
        md = self._report().to_markdown()
        self.assertIn("| 1 | empty-target |", md)


if __name__ == "__main__":
    unittest.main()
