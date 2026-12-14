"""
tests/test_inflection_prescan.py
================================
P10-P11 test paketi — rapor Bölüm 9.4 T1-T5 senaryolarının TAMAMI + prescan
orkestratör birim testleri. %100 offline (ağ yok, mock HTTP gerekmez).

Çalıştırma:
    python -m unittest tests/test_wiki_v3_engine.py tests/test_inflection_prescan.py -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from glossary.inflection_matcher import (  # noqa: E402
    TermMatcher, filter_glossary_to_active, render_batch_injection,
    scan_and_filter,
)
from glossary.prescan_orchestrator import (  # noqa: E402
    CorpusIndex, MAX_PROMPT_CHARS, MAX_TERMS_PER_BATCH, TranslationBatch,
    build_compact_prompt, feature_banner_payload, iter_dialogue_batches,
    plan_translation_batches, run_prescan, scan_corpus, scan_subtitle_files,
    select_active_terms, select_for_dialogue_batch, select_missing_terms,
)

SAO_TERMS = {
    "characters": ["Kirito", "Asuna", "Alice", "Rath", "Don"],
    "skills": ["Sword Skill", "Ice"],
    "organizations": ["Knights of the Blood", "Integrity Knight"],
    "locations": ["Aincrad", "Underworld"],
    "items": ["Anneal Blade"],
    "terminology": ["Full Dive", "Fluctlight", "Fairy", "Swordsman",
                    "Art", "Party", "Cat", "Wind Blade", "Category"],
}


# ═══════════════════════════════════════════════════════════════════════════
# T1 — Morfolojik eşleşme (birebir görev örnekleri, rapor §9.4 T1)
# ═══════════════════════════════════════════════════════════════════════════

class TestT1Inflection(unittest.TestCase):
    def _hit(self, text, term):
        ms = TermMatcher(SAO_TERMS).match_text(text)
        return [m for m in ms if m.term == term]

    def test_t1_1_possessive_ascii(self):
        ms = self._hit("Kirito's sword broke.", "Kirito")
        self.assertTrue(ms and "possessive" in ms[0].suffixes)

    def test_t1_2_possessive_rath(self):
        self.assertTrue(self._hit("RATH's agents are here.", "Rath"))

    def test_t1_3_possessive_unicode(self):
        self.assertTrue(self._hit("Underworld’s border.", "Underworld"))

    def test_t1_4_plural_and_possessive(self):
        self.assertTrue(self._hit("The Integrity Knights attacked.", "Integrity Knight"))
        self.assertTrue(self._hit("Knights of the Blood's order held.", "Knights of the Blood"))

    def test_t1_5_honorific_set(self):
        cases = [
            ("Kirito-kun and Alice-chan ran.", ["Kirito", "Alice"]),
            ("Asuna-san and Kirito-senpai waved.", ["Asuna", "Kirito"]),
            ("Quinella-sama, Bercouli-dono listened.", []),
            ("Asuna-nee and Kirito-tachi left.", ["Asuna", "Kirito"]),
        ]
        for text, expected in cases:
            matched = {m.term for m in TermMatcher(SAO_TERMS).match_text(text)}
            for term in expected:
                self.assertIn(term, matched, text)

    def test_t1_6_plural_fluctlights(self):
        ms = self._hit("Fluctlights are fragile.", "Fluctlight")
        self.assertTrue(ms and "plural" in ms[0].suffixes)

    def test_t1_7_plural_ies_fairies(self):
        ms = self._hit("The Fairies gathered.", "Fairy")
        self.assertTrue(ms and "plural" in ms[0].suffixes)

    def test_t1_8_irregular_swordsmen(self):
        ms = self._hit("He met the Swordsmen.", "Swordsman")
        self.assertTrue(ms and "plural" in ms[0].suffixes)

    def test_t1_9_multiword_plural(self):
        self.assertTrue(self._hit("The Integrity Knights stood.", "Integrity Knight"))

    def test_t1_10_hyphen_and_concat(self):
        self.assertTrue(self._hit("It was Full-Dive technology.", "Full Dive"))
        self.assertTrue(self._hit("FullDive is absolute.", "Full Dive"))
        self.assertTrue(self._hit("Full Dive began.", "Full Dive"))

    def test_t1_11_verb_forms(self):
        self.assertTrue(self._hit("They Sword Skilling hard.", "Sword Skill"))
        self.assertTrue(self._hit("The system Full-Dived in.", "Full Dive"))

    def test_t1_honorific_bare_join(self):
        ms = self._hit("Asunasan desu.", "Asuna")
        self.assertTrue(ms and "honorific" in ms[0].suffixes)


# ═══════════════════════════════════════════════════════════════════════════
# T2 — Yanlış pozitif koruması (sıfır tolerans, rapor §9.4 T2)
# ═══════════════════════════════════════════════════════════════════════════

class TestT2FalsePositives(unittest.TestCase):
    def _terms(self, text):
        return {m.term for m in TermMatcher(SAO_TERMS).match_text(text)}

    def test_t2_1_art_not_party(self):
        matched = self._terms("A party was formed.")
        self.assertIn("Party", matched)
        self.assertNotIn("Art", matched)

    def test_t2_2_cat_not_category(self):
        # terim "Cat"; metinde "category" geçiyor → ASLA eşleşmemeli
        matcher = TermMatcher({"terminology": ["Cat"]})
        matched = {m.term for m in matcher.match_text("Open the category page.")}
        self.assertNotIn("Cat", matched)

    def test_t2_3_rath_not_wrath(self):
        self.assertNotIn("Rath", self._terms("Wrath consumed him."))

    def test_t2_4_ice_not_alice(self):
        self.assertNotIn("Alice", self._terms("Ice melted."))
        matched2 = self._terms("Alice smiled.")
        self.assertIn("Alice", matched2)
        self.assertNotIn("Ice", matched2)

    def test_t2_5_ice_low_confidence_lowercase(self):
        ms = [m for m in TermMatcher(SAO_TERMS).match_text("the ice melted.")
              if m.term == "Ice"]
        self.assertTrue(ms and ms[0].low_confidence)     # R6 sense collision

    def test_t2_6_party_full_confidence(self):
        # rapor T2.6: "Party" büyük harfle geçtiğinde tam güvenli
        ms = [m for m in TermMatcher(SAO_TERMS).match_text("The Party needs a knight.")
              if m.term == "Party"]
        self.assertTrue(ms and not ms[0].low_confidence)

    def test_t2_7_categorically_not_category(self):
        self.assertNotIn("Category", self._terms("Categorically wrong."))

    def test_t2_8_alices_plural_flagged(self):
        # "Alices" → Alice çoğul ekiyle eşleşir; R7 gereği suffix etiketli
        ms = [m for m in TermMatcher(SAO_TERMS).match_text("Alices are here.")
              if m.term == "Alice"]
        self.assertTrue(ms and "plural" in ms[0].suffixes and not ms[0].exact)

    def test_t2_dont_not_don(self):
        self.assertNotIn("Don", self._terms("Don't worry."))

    def test_t2_no_bogus_stems(self):
        from glossary.inflection_matcher import strip_candidates
        self.assertNotIn("art", [s for s, _ in strip_candidates("party")])
        self.assertNotIn("cat", [s for s, _ in strip_candidates("category")])
        self.assertNotIn("rath", [s for s, _ in strip_candidates("wrath")])


# ═══════════════════════════════════════════════════════════════════════════
# T3 — OR-kelime regresyonu (rapor §9.4 T3)
# ═══════════════════════════════════════════════════════════════════════════

class TestT3OrWordRegression(unittest.TestCase):
    def test_t3_1_phrase_absent_not_active(self):
        terms = {"skills": ["Sword Skill"]}
        active = select_active_terms(
            terms, "Sword Art Online is a game. A skill check.")
        self.assertNotIn("skills", active)       # kalıp geçmedi → çeviri israfı YOK

    def test_t3_2_phrase_present_active(self):
        terms = {"skills": ["Sword Skill"]}
        active = select_active_terms(
            terms, "He used a sword skill just now.")
        self.assertEqual(active.get("skills"), ["Sword Skill"])


# ═══════════════════════════════════════════════════════════════════════════
# T4 — Akış sırası: önce tara → süz → küçük parti (rapor §9.4 T4)
# ═══════════════════════════════════════════════════════════════════════════

def _fake_big_glossary(n_terms=1430, occurring=32):
    """
    1.430 terimlik sahte wiki glossary'si; ilk `occurring` tanesi altyazıda
    geçiyor (Full Dive gibi ek-farkında formlarla).
    """
    terms = {"terminology": [], "skills": [], "locations": [],
             "organizations": [], "items": []}
    for i in range(n_terms):
        group = ("terminology" if i % 3 == 0 else
                 "skills" if i % 3 == 1 else "locations")
        if i < occurring:
            terms["terminology" if i % 2 == 0 else "skills"].append(
                f"Unique Term {i:04d}")
        else:
            terms[group].append(f"Filler Term {i:04d}")
    # occurring terimleri diğer gruplardan temizle (tekrarlar olmasın)
    seen = set()
    for group in list(terms):
        uniq = []
        for t in terms[group]:
            if t not in seen:
                seen.add(t)
                uniq.append(t)
        terms[group] = uniq
    return terms


def _fake_dialogue(occurring=32):
    lines = []
    for i in range(occurring):
        word = "term" if i % 2 else "term"
        lines.append(f"Unique Term {i:04d} appears in dialogue line {i}.")
    lines.append("Nothing relevant in this line.")
    return lines


class TestT4FlowOrder(unittest.TestCase):
    def test_t4_1_only_occurring_terms_translated(self):
        glossary = _fake_big_glossary(1430, 32)
        result = run_prescan("Fake Show", _fake_dialogue(32), glossary)
        self.assertEqual(result.stats["total_terms"], 1430)
        self.assertEqual(result.total_new, 32)                # 1.430 → 32
        self.assertLessEqual(result.stats["batch_count"], 3)   # 32/15 → 3 parti
        flat = [t for v in result.new_terms.values() for t in v]
        self.assertTrue(all(t.startswith("Unique Term") for t in flat))
        self.assertFalse(any(t.startswith("Filler Term") for t in flat))

    def test_t4_2_prompts_under_6kb(self):
        glossary = _fake_big_glossary(1430, 32)
        result = run_prescan("Fake Show", _fake_dialogue(32), glossary,
                             metadata={f"Unique Term {i:04d}":
                                       {"abstract": "x" * 300} for i in range(32)})
        self.assertGreaterEqual(len(result.batches), 1)
        for batch in result.batches:
            self.assertLessEqual(batch.prompt_chars, MAX_PROMPT_CHARS)
            self.assertLessEqual(batch.term_count, MAX_TERMS_PER_BATCH)

    def test_t4_3_existing_translations_skip(self):
        glossary = _fake_big_glossary(1430, 32)
        existing = {"terminology": {}, "skills": {}}
        for i in range(20):                                   # 20/32 zaten çevrili
            group = "terminology" if i % 2 == 0 else "skills"
            existing[group][f"Unique Term {i:04d}"] = f"Terim {i}"
        result = run_prescan("Fake Show", _fake_dialogue(32), glossary,
                             existing_translations=existing)
        self.assertEqual(result.total_new, 12)
        self.assertEqual(result.stats["active_terms"], 32)

    def test_t4_3b_untranslated_counts_as_missing(self):
        active = {"skills": ["A", "B", "C"]}
        existing = {"skills": {"A": "A", "B": "", "C": "Ç"}}
        missing = select_missing_terms(active, existing)
        self.assertEqual(sorted(missing["skills"]), ["A", "B"])  # A=en=tr, B=boş

    def test_t4_4_batch_injection_only_batch_terms(self):
        # batch #5'te "Knights of the Blood" geçiyor, "Fireball" geçmiyor
        active = {"organizations": ["Knights of the Blood"],
                  "skills": ["Fireball"]}
        translations = {"organizations": {"Knights of the Blood": "Kan Şövalyeleri"},
                        "skills": {"Fireball": "Ateş Topu"}}
        batch5 = ["The Knights of the Blood arrived.", "They stood ready."]
        out = select_for_dialogue_batch(active, batch5, translations=translations)
        self.assertIn("Knights of the Blood → Kan Şövalyeleri", out)
        self.assertNotIn("Fireball", out)

    def test_t4_4b_importance_not_dict_order(self):
        # 13 eşleşen terim; tavan 10 — kesme ÖNEM sırasına göre:
        # çok kelimeli "Full Dive" tek kelimeli dolgulardan ÖNCE korunur.
        terms = {f"Fillerword{i:02d}": f"Dolgu {i}" for i in range(11)}
        terms["Full Dive"] = "Tam Dalış"                       # çok kelimeli, tam
        terms["Fluctlight"] = "Işık Titremesi"
        active = {"terminology": list(terms.keys())}
        lines = [" ".join(terms.keys()) + " all appear together."]
        out = select_for_dialogue_batch(active, lines, translations=translations_of(terms),
                                        max_per_cat=10)
        self.assertIn("Full Dive → Tam Dalış", out)            # kesilmedi
        self.assertLessEqual(out.count("→"), 10)
        # kesilenler olmalı: 13 eşleşme → en az 3 terim dışarıda
        dropped = [t for t in terms if f"{t} →" not in out]
        self.assertGreaterEqual(len(dropped), 3)

    def test_t4_5_run_prescan_stats(self):
        glossary = _fake_big_glossary(200, 10)
        result = run_prescan("Fake Show", _fake_dialogue(10), glossary)
        self.assertEqual(result.stats["batch_count"], 1)
        self.assertGreaterEqual(result.stats["saved_pct"], 90.0)
        self.assertTrue(result.corpus.lines)

    def test_batch_split_on_overflow(self):
        # parti prompt'u bütçeyi aşarsa ikiye bölünür (güvenli küçülme);
        # max_chars küçük tutularak bölünme dalı tetiklenir
        terms = {"terminology": [f"Long Term Name {i:02d}" for i in range(40)]}
        metadata = {f"Long Term Name {i:02d}": {"abstract": "A" * 120}
                    for i in range(40)}
        batches = plan_translation_batches(terms, anime_title="X",
                                           metadata=metadata,
                                           max_terms=40, max_chars=800)
        self.assertGreater(len(batches), 1)                   # bölünme oldu
        for b in batches:
            self.assertLessEqual(b.prompt_chars, MAX_PROMPT_CHARS)


def translations_of(mapping):
    return {"terminology": mapping}


# ═══════════════════════════════════════════════════════════════════════════
# T5 — Performans smoke (rapor §9.4 T5)
# ═══════════════════════════════════════════════════════════════════════════

class TestT5Performance(unittest.TestCase):
    def test_t5_1_large_corpus_fast_match(self):
        glossary = _fake_big_glossary(1430, 32)
        big_text = ("Filler dialogue line with ordinary words. " * 4000 +
                    " ".join(f"Unique Term {i:04d} appears." for i in range(32)))
        t0 = time.perf_counter()
        active = select_active_terms(glossary, big_text)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertEqual(sum(len(v) for v in active.values()), 32)
        self.assertLess(elapsed_ms, 2000.0)          # hedef <200 ms; smoke <2 sn

    def test_t5_2_matcher_build_fast(self):
        t0 = time.perf_counter()
        matcher = TermMatcher(_fake_big_glossary(1430, 32))
        build_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreater(len(matcher.term_map), 1400)
        self.assertLess(build_ms, 1000.0)


# ═══════════════════════════════════════════════════════════════════════════
# Prescan orkestratör birim testleri
# ═══════════════════════════════════════════════════════════════════════════

class TestPrescanOrchestrator(unittest.TestCase):
    def test_scan_corpus_counts_and_capitalized(self):
        corpus = scan_corpus(["Kirito's party went.", "kirito again."])
        self.assertEqual(corpus.count("kirito's") + corpus.count("kirito"), 2)
        self.assertIn("kirito's", corpus.capitalized_words)

    def test_scan_corpus_skips_cjk_dominant(self):
        corpus = scan_corpus(["これは日本語の行です。", "English line stays."])
        self.assertEqual(len(corpus.lines), 1)

    def test_scan_subtitle_files_ass_and_srt(self):
        with tempfile.TemporaryDirectory() as tmp:
            ass = os.path.join(tmp, "ep1.ass")
            srt = os.path.join(tmp, "ep1.srt")
            with open(ass, "w", encoding="utf-8") as f:
                f.write("[Events]\n"
                        "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,"
                        "{\\an8}Kirito's party moved.\n"
                        "Dialogue: 0,0:00:03.00,0:00:04.00,Song,,0,0,0,,la la la\n")
            with open(srt, "w", encoding="utf-8") as f:
                f.write("1\n00:00:01,000 --> 00:00:02,000\nAsuna-san smiled.\n\n")
            corpus = scan_subtitle_files([ass, srt])
            joined = corpus.text
            self.assertIn("Kirito's party moved.", joined)
            self.assertIn("Asuna-san smiled.", joined)
            self.assertNotIn("la la la", joined)             # şarkı stili elendi

    def test_select_missing_terms_empty_existing(self):
        active = {"skills": ["A"], "items": ["B"]}
        self.assertEqual(select_missing_terms(active, None), active)

    def test_plan_batches_respect_caps(self):
        terms = {"terminology": [f"Term {i}" for i in range(40)]}
        batches = plan_translation_batches(terms, anime_title="Show")
        total = sum(b.term_count for b in batches)
        self.assertEqual(total, 40)
        self.assertTrue(all(b.term_count <= 15 for b in batches))
        self.assertTrue(all(b.prompt_chars <= 6000 for b in batches))
        self.assertEqual(len(batches), 3)                     # 15+15+10

    def test_compact_prompt_format(self):
        prompt = build_compact_prompt("Show", "anime",
                                      {"skills": ["Fireball"]},
                                      {"Fireball": {"abstract": "A fire spell " + "x" * 200}})
        self.assertIn("Fireball = ?", prompt)
        self.assertIn("Context:", prompt)
        # abstract 120 karaktere kırpıldı
        for line in prompt.splitlines():
            if line.strip().startswith("# Context:"):
                self.assertLessEqual(len(line), 120 + len("  # Context: "))

    def test_compact_prompt_never_exceeds_budget(self):
        terms = {"terminology": [f"T{i}" for i in range(15)]}
        metadata = {f"T{i}": {"abstract": "B" * 400} for i in range(15)}
        prompt = build_compact_prompt("Show", "anime", terms, metadata)
        self.assertLessEqual(len(prompt), MAX_PROMPT_CHARS)

    def test_select_for_dialogue_batch_bare_terms(self):
        active = {"characters": ["Kirito", "Asuna"], "skills": ["Fireball"]}
        out = select_for_dialogue_batch(active, ["Kirito-kun and Asuna went."])
        self.assertIn("Kirito", out)
        self.assertIn("Asuna", out)
        self.assertNotIn("Fireball", out)
        self.assertNotIn("→", out)                            # çevirisiz mod

    def test_select_for_dialogue_batch_respects_max_chars(self):
        active = {"terminology": [f"Filler Term {i:02d}" for i in range(30)]}
        lines = [" ".join(f"Filler Term {i:02d}" for i in range(30))]
        out = select_for_dialogue_batch(active, lines, max_chars=120)
        self.assertLessEqual(len(out), 120)

    def test_iter_dialogue_batches(self):
        batches = list(iter_dialogue_batches([f"L{i}" for i in range(25)]))
        self.assertEqual(len(batches), 3)                     # 10+10+5
        self.assertEqual(batches[0][0], 0)
        self.assertEqual(len(batches[1][1]), 10)

    def test_feature_banner_payload_off(self):
        payload = feature_banner_payload(enabled=False)
        self.assertTrue(payload["visible"])
        self.assertIn("Wiki Terim Motoru kapalı", payload["message"])
        self.assertEqual(payload["action"]["set_pref"]["use_fandom_glossary"], True)

    def test_feature_banner_payload_on(self):
        self.assertFalse(feature_banner_payload(enabled=True)["visible"])

    def test_run_prescan_end_to_end(self):
        glossary = {
            "characters": ["Kirito", "Asuna"],
            "terminology": ["Full Dive", "Fluctlight", "Never Mentioned"],
            "skills": ["Sword Skill", "Fireball"],
        }
        lines = ["Kirito's Full-Dive failed.", "Asuna-san used a sword skill.",
                 "Fluctlights flickered.", "Boring ordinary sentence."]
        existing = {"terminology": {"Fluctlight": "Işık Titremesi"}}
        result = run_prescan("SAO", lines, glossary,
                             existing_translations=existing,
                             metadata={"Full Dive": {"abstract": "A dive format."}})
        self.assertIn("Kirito", result.active_terms.get("characters", []))
        self.assertIn("Full Dive", result.active_terms.get("terminology", []))
        self.assertNotIn("Never Mentioned",
                         sum(result.active_terms.values(), []))
        flat_new = [t for v in result.new_terms.values() for t in v]
        self.assertIn("Full Dive", flat_new)
        self.assertNotIn("Fluctlight", flat_new)              # zaten çevrili
        self.assertEqual(result.stats["batch_count"], 1)

    def test_translation_batch_dataclass(self):
        b = TranslationBatch(index=0, terms={"skills": ["A", "B"]}, prompt="x" * 10)
        self.assertEqual(b.term_count, 2)
        self.assertEqual(b.prompt_chars, 10)

    def test_select_active_terms_from_corpus_index(self):
        corpus = scan_corpus(["Kirito-kun appeared.", "Nothing else."])
        active = select_active_terms(SAO_TERMS, corpus)
        self.assertIn("Kirito", active.get("characters", []))

    def test_r7_exact_preferred_over_suffix(self):
        # aynı batch'te hem "Full Dive" (tam) hem "Full-Dived" (çekimli) geçse
        # de terim TEK kez, tam eşleşmenin span'ıyla temsil edilir
        ms = TermMatcher({"terminology": ["Full Dive"]}).match_text(
            "Full Dive and Full-Dived both appear.")
        exact = [m for m in ms if m.exact]
        self.assertTrue(exact)                                # R7: tercih kayıtlı
        self.assertEqual(len({m.term for m in ms}), 1)


# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    unittest.main(verbosity=2)
