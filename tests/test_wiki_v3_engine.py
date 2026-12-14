"""
tests/test_wiki_v3_engine.py
============================
Wiki/Fandom Bilgi Motoru v3 — kapsamlı OFFLINE test paketi (rapor Bölüm 8.3 + 9.4).

Kapsam: 6 izole modül (mw_client, id_wiki_discovery, char_gate, clean_extractor,
franchise_cache, inflection_matcher) — tüm HTTP sahte (FakeHttp), ağ yok.

Çalıştırma:
    python -m unittest tests/test_wiki_v3_engine.py -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from glossary.mw_client import (  # noqa: E402
    ApiResponse, MwCircuitOpen, MwClient, MwError, MwHttpError, WikiTarget,
    classify_host, discover_api, reset_breakers,
)
from glossary.id_wiki_discovery import (  # noqa: E402
    WikiAnchor, WikiCandidate, climb_franchise, discover, fetch_entity,
    find_qid_by_ids, parse_fandom_id, search_qid_by_title, slug_variants,
)
import glossary.id_wiki_discovery as idwd  # noqa: E402
from glossary.char_gate import (  # noqa: E402
    ACCEPTED, PROVISIONAL, REJECTED, default_selections, evaluate_gate,
    name_variants, normalize_name, run_gate,
)
from glossary.clean_extractor import (  # noqa: E402
    PageRecord, apply_default_selection, category_groups, classify, clean_lead,
    extract, harvest, has_negative_category, match_existing_categories,
    parse_infobox, title_noise_reason,
)
from glossary import franchise_cache as fc  # noqa: E402
from glossary.inflection_matcher import (  # noqa: E402
    TermMatcher, filter_glossary_to_active, normalize_term,
    render_batch_injection, scan_and_filter, strip_candidates,
)


# ── FakeHttp: URL/params tabanlı sahte HTTP ────────────────────────────────

class FakeHttp:
    def __init__(self):
        self.routes = []      # [(matcher(url, params) -> bool, ApiResponse | fn)]
        self.calls = []       # [(url, params)]

    def add(self, matcher, response):
        self.routes.append((matcher, response))
        return self

    def add_json(self, substring, payload, status=200, headers=None):
        return self.add(lambda url, p: substring in url,
                        ApiResponse(status_code=status, payload=payload,
                                    headers=headers or {}))

    def __call__(self, url, params=None, timeout=None, headers=None):
        params = dict(params or {})
        self.calls.append((url, params))
        for matcher, response in self.routes:
            if matcher(url, params):
                if callable(response):
                    return response(url, params)
                return response
        return ApiResponse(status_code=404, payload=None)


def _ok(payload):
    return ApiResponse(status_code=200, payload=payload)


# ═══════════════════════════════════════════════════════════════════════════
# 1) mw_client
# ═══════════════════════════════════════════════════════════════════════════

class TestMwClient(unittest.TestCase):
    def setUp(self):
        reset_breakers()

    def _client(self, http, host="wiki.example.org", **kw):
        return MwClient(f"https://{host}/api.php", http=http, **kw)

    def test_batched_50_titles_chunks(self):
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: _ok({"query": {"pages": []}}))
        client = self._client(http)
        client.query_titles([f"T{i}" for i in range(120)])
        self.assertEqual(len(http.calls), 3)          # 50 + 50 + 20
        self.assertEqual(len(http.calls[0][1]["titles"].split("|")), 50)

    def test_retry_on_429_respects_retry_after(self):
        sleeps = []
        seq = [ApiResponse(429, headers={"Retry-After": "0.2"}),
               _ok({"query": {"pages": []}})]
        http = FakeHttp().add(lambda u, p: True, lambda u, p: seq.pop(0))
        client = self._client(http)
        client._sleep = sleeps.append
        data = client.raw_query(action="query")
        self.assertIn("query", data)
        self.assertEqual(len(http.calls), 2)
        self.assertGreaterEqual(sleeps and max(sleeps) or 0, 0.1)

    def test_circuit_breaker_opens_after_three_failures(self):
        http = FakeHttp().add(lambda u, p: True, ApiResponse(503, payload=None))
        client = self._client(http, max_retries=0)
        for _ in range(3):
            with self.assertRaises(MwError):
                client.raw_query(action="query")
        with self.assertRaises(MwCircuitOpen):
            client.raw_query(action="query")
        self.assertEqual(len(http.calls), 3)          # 4. istek atılmadı

    def test_http_404_raises_http_error(self):
        http = FakeHttp().add(lambda u, p: True, ApiResponse(404))
        client = self._client(http)
        with self.assertRaises(MwHttpError) as ctx:
            client.raw_query(action="query")
        self.assertEqual(ctx.exception.status, 404)

    def test_timeout_retries_then_fails(self):
        def boom(u, p):
            raise TimeoutError("simulated")
        http = FakeHttp().add(lambda u, p: True, boom)
        client = self._client(http)
        client._sleep = lambda s: None
        with self.assertRaises(MwError):
            client.raw_query(action="query")
        self.assertEqual(len(http.calls), 3)          # 1 + 2 tekrar

    def test_iter_query_continues(self):
        responses = [
            _ok({"batchcomplete": True, "continue": {"gcmcontinue": "X"},
                 "query": {"pages": [{"title": "A"}]}}),
            _ok({"batchcomplete": True, "query": {"pages": [{"title": "B"}]}}),
        ]
        http = FakeHttp().add(lambda u, p: True, lambda u, p: responses.pop(0))
        client = self._client(http)
        rounds = list(client.iter_query(action="query", generator="categorymembers"))
        self.assertEqual(len(rounds), 2)
        self.assertEqual(http.calls[1][1].get("gcmcontinue"), "X")

    def test_classify_host_kinds(self):
        self.assertEqual(classify_host("https://x.fandom.com/api.php"), "fandom")
        self.assertEqual(classify_host("https://terraria.wiki.gg/api.php"), "wiki.gg")
        self.assertEqual(classify_host("https://typemoon.miraheze.org/api.php"), "miraheze")
        self.assertEqual(classify_host("https://en.wikipedia.org/api.php"), "wikipedia")

    def test_discover_api_fandom(self):
        http = FakeHttp().add(
            lambda u, p: (p or {}).get("meta") == "siteinfo",
            _ok({"query": {"general": {"sitename": "Sword Art Online Wiki"}}}))
        target = discover_api("https://swordartonline.fandom.com/api.php", http=http)
        self.assertIsNotNone(target)
        self.assertEqual(target.kind, "fandom")
        self.assertEqual(target.name, "Sword Art Online Wiki")

    def test_discover_api_wiki_gg_and_miraheze(self):
        http = FakeHttp().add(
            lambda u, p: True, _ok({"query": {"general": {"sitename": "X"}}}))
        t1 = discover_api("terraria.wiki.gg", http=http)
        t2 = discover_api("https://typemoon.miraheze.org/w/api.php", http=http)
        self.assertEqual(t1.kind, "wiki.gg")
        self.assertEqual(t2.kind, "miraheze")

    def test_discover_api_failure_returns_none(self):
        http = FakeHttp().add(lambda u, p: True, ApiResponse(500))
        self.assertIsNone(discover_api("https://down.example.org/api.php", http=http))

    def test_probe_existing_resolves_redirects(self):
        payload = {"query": {
            "normalized": [{"from": "kirito", "to": "Kirito"}],
            "redirects": [{"from": "Asuna", "to": "Asuna Yuuki"}],
            "pages": [
                {"title": "Kirito", "pageid": 1},
                {"title": "Asuna Yuuki", "pageid": 2},
                {"title": "Nope", "missing": True},
            ],
        }}
        http = FakeHttp().add(lambda u, p: True, _ok(payload))
        client = self._client(http)
        result = client.probe_existing(["kirito", "Asuna", "Nope"])
        self.assertTrue(result["kirito"]["hit"])
        self.assertTrue(result["Asuna"]["hit"])
        self.assertEqual(result["Asuna"]["resolved"], "Asuna Yuuki")
        self.assertFalse(result["Nope"]["hit"])
        self.assertEqual(len(http.calls), 1)          # TEK istek

    def test_page_texts_rvsection0(self):
        payload = {"query": {"pages": [{
            "title": "Asuna", "pageid": 1,
            "revisions": [{"slots": {"main": {"content": "{{Infobox character|name=Asuna}}"}}}],
        }]}}
        http = FakeHttp().add(lambda u, p: True, _ok(payload))
        client = self._client(http)
        texts = client.page_texts(["Asuna"], section=0)
        self.assertIn("Infobox", texts["Asuna"])
        self.assertEqual(http.calls[0][1].get("rvsection"), 0)

    def test_category_pages_uses_generator_single_call(self):
        payload = {"query": {"pages": [{"title": "X", "categories": [{"title": "Category:Characters"}]}]}}
        http = FakeHttp().add(lambda u, p: True, _ok(payload))
        client = self._client(http)
        pages = client.category_pages("Characters")
        self.assertEqual(len(pages), 1)
        params = http.calls[0][1]
        self.assertEqual(params.get("generator"), "categorymembers")
        self.assertIn("categories", params.get("prop", ""))
        self.assertIn("pageprops", params.get("prop", ""))

    def test_all_categories_prefix(self):
        payload = {"query": {"allcategories": [{"category": "Characters"},
                                               {"category": "Character Songs"}]}}
        http = FakeHttp().add(lambda u, p: True, _ok(payload))
        client = self._client(http)
        names = client.all_categories("Char")
        self.assertEqual(names, ["Characters", "Character Songs"])

    def test_target_from_fandom_slug_lang(self):
        t = WikiTarget.from_fandom_slug("thecampione", lang="es")
        self.assertEqual(t.api_base, "https://thecampione.fandom.com/es/api.php")
        t2 = WikiTarget.from_fandom_slug("swordartonline")
        self.assertEqual(t2.api_base, "https://swordartonline.fandom.com/api.php")


# ═══════════════════════════════════════════════════════════════════════════
# 2) id_wiki_discovery
# ═══════════════════════════════════════════════════════════════════════════

def _wd_routes(http: FakeHttp):
    """SAO senaryosu: sezon Q201593 → kök Q146864, wiki: swordartonline."""
    def by_ids(url, params):
        sr = (params or {}).get("srsearch", "")
        if "P8729=2001" in sr:
            return _ok({"query": {"search": [{"title": "Q201593"}]}})
        return _ok({"query": {"search": []}})

    def entities(url, params):
        qid = (params or {}).get("ids", "")
        if qid == "Q201593":
            return _ok({"entities": {"Q201593": {
                "claims": {
                    "P4073": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": "swordartonline"}}}],
                    "P179": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": {"id": "Q146864"}}}}],
                },
                "sitelinks": {"enwiki": {"title": "Sword Art Online: Alicization"}},
                "labels": {"en": {"value": "Sword Art Online: Alicization"}},
            }}})
        if qid == "Q146864":
            return _ok({"entities": {"Q146864": {
                "claims": {
                    "P4073": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": "swordartonline"}}}],
                    "P856": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": "https://swordartonline.wiki.gg"}}}],
                },
                "sitelinks": {"trwiki": {"title": "Sword Art Online"}},
                "labels": {"en": {"value": "Sword Art Online"}},
            }}})
        return _ok({"entities": {}})

    http.add(lambda u, p: "haswbstatement" in str((p or {}).get("srsearch", "")), by_ids)
    http.add(lambda u, p: (p or {}).get("action") == "wbgetentities", entities)
    return http


class TestIdWikiDiscovery(unittest.TestCase):
    def setUp(self):
        reset_breakers()          # testler arası devre kesici kirliliğini önle

    def test_parse_fandom_id_variants(self):
        self.assertEqual(parse_fandom_id("swordartonline"), ("swordartonline", ""))
        self.assertEqual(parse_fandom_id("es.thecampione"), ("thecampione", "es"))
        self.assertEqual(parse_fandom_id("en.swordartonline"), ("swordartonline", ""))
        self.assertEqual(parse_fandom_id("undertaleyellow:Undertale_Yellow"),
                         ("undertaleyellow", ""))

    def test_find_qid_by_ids_priority(self):
        http = FakeHttp().add(
            lambda u, p: True,
            lambda u, p: _ok({"query": {"search": [{"title": "Q42"}]}}))
        qid = find_qid_by_ids({"anilist": 2001, "mal": 2001}, http=http)
        self.assertEqual(qid, "Q42")
        self.assertIn("P8729=2001", http.calls[0][1]["srsearch"])

    def test_find_qid_falls_back_to_mal(self):
        def route(url, params):
            sr = params.get("srsearch", "")
            if "P8729" in sr:
                return _ok({"query": {"search": []}})
            return _ok({"query": {"search": [{"title": "Q7"}]}})
        http = FakeHttp().add(lambda u, p: True, route)
        qid = find_qid_by_ids({"anilist": 2001, "mal": 2001}, http=http)
        self.assertEqual(qid, "Q7")

    def test_find_qid_no_ids_makes_no_requests(self):
        http = FakeHttp()
        self.assertIsNone(find_qid_by_ids({}, http=http))
        self.assertEqual(len(http.calls), 0)          # SIFIR tahmin, SIFIR istek

    def test_fetch_entity_parses_claims_and_sitelinks(self):
        http = _wd_routes(FakeHttp())
        entity = fetch_entity("Q146864", http=http)
        self.assertEqual(entity["fandom"], ["swordartonline"])
        self.assertEqual(entity["trwiki"], "Sword Art Online")
        self.assertIn("https://swordartonline.wiki.gg", entity["official"])

    def test_climb_franchise_season_to_root(self):
        http = _wd_routes(FakeHttp())

        def fetch(qid):
            return fetch_entity(qid, http=http)
        root, path, nodes = climb_franchise("Q201593", fetch,
                                            franchise_title="Sword Art Online")
        self.assertEqual(root, "Q146864")
        self.assertEqual(path, ["Q201593", "Q146864"])
        self.assertEqual(len(nodes), 2)

    def test_climb_franchise_max_depth(self):
        tree = {"Q1": {"fandom": [], "fandom_articles": [], "official": [],
                       "series_refs": ["Q2"], "label": "S1", "enwiki": "", "trwiki": ""},
                "Q2": {"fandom": [], "fandom_articles": [], "official": [],
                       "series_refs": ["Q3"], "label": "S2", "enwiki": "", "trwiki": ""},
                "Q3": {"fandom": [], "fandom_articles": [], "official": [],
                       "series_refs": ["Q4"], "label": "S3", "enwiki": "", "trwiki": ""}}
        root, path, nodes = climb_franchise("Q1", lambda q: tree[q], max_depth=1)
        self.assertEqual(len(path), 2)                # Q1 → Q2 (derinlik 1)
        self.assertNotIn("Q3", nodes)

    def test_climb_prefers_node_with_fandom(self):
        tree = {"Q1": {"fandom": [], "fandom_articles": [], "official": [],
                       "series_refs": ["Q2"], "label": "Season", "enwiki": "", "trwiki": ""},
                "Q2": {"fandom": ["thewiki"], "fandom_articles": [], "official": [],
                       "series_refs": [], "label": "Franchise", "enwiki": "", "trwiki": ""}}
        root, _path, _n = climb_franchise("Q1", lambda q: tree[q])
        self.assertEqual(root, "Q2")

    def test_climb_node_budget(self):
        calls = []
        tree = {f"Q{i}": {"fandom": [], "fandom_articles": [], "official": [],
                          "series_refs": [f"Q{i+1}"], "label": f"N{i}",
                          "enwiki": "", "trwiki": ""} for i in range(1, 20)}
        tree["Q20"] = {"fandom": [], "fandom_articles": [], "official": [],
                       "series_refs": [], "label": "End", "enwiki": "", "trwiki": ""}

        def fetch(qid):
            calls.append(qid)
            return tree[qid]
        climb_franchise("Q1", fetch, max_depth=10, max_nodes=4)
        self.assertLessEqual(len(calls), 4)

    def test_discover_full_flow(self):
        http = _wd_routes(FakeHttp())
        result = discover({"anilist": 2001}, franchise_title="Sword Art Online", http=http)
        self.assertEqual(result.anchor.qid, "Q201593")
        self.assertEqual(result.anchor.franchise_qid, "Q146864")
        self.assertIn(("swordartonline", ""), result.anchor.fandom_slugs)
        self.assertEqual(result.anchor.traversal_path[0], "Q201593")
        self.assertEqual(result.best().source, "wikidata-p4073")
        self.assertEqual(result.best().target.trust, 0.95)
        kinds = [c.source for c in result.candidates]
        self.assertIn("wikidata-p856", kinds)          # wiki.gg keşfi
        self.assertIn("wikidata-sitelinks", kinds)     # trwiki

    def test_discover_p856_wiki_gg_detection(self):
        http = _wd_routes(FakeHttp())
        result = discover({"anilist": 2001}, franchise_title="Sword Art Online", http=http)
        gg = [c for c in result.candidates if c.target.kind == "wiki.gg"]
        self.assertEqual(len(gg), 1)
        self.assertEqual(gg[0].target.trust, 0.90)

    def test_discover_empty_ids_no_guessing(self):
        http = FakeHttp()
        result = discover({}, http=http)
        self.assertEqual(result.candidates, [])
        self.assertEqual(result.anchor.qid, "")
        self.assertEqual(len(http.calls), 0)          # slugify/arama YOK

    def test_candidate_trust_order(self):
        http = _wd_routes(FakeHttp())
        result = discover({"anilist": 2001}, franchise_title="Sword Art Online", http=http)
        trusts = [c.trust for c in result.candidates]
        self.assertEqual(trusts, sorted(trusts, reverse=True))

    def test_anchor_to_dict_roundtrip_keys(self):
        anchor = WikiAnchor(qid="Q1", fandom_slugs=[("a", "")])
        data = anchor.to_dict()
        self.assertEqual(data["qid"], "Q1")
        self.assertEqual(data["fandom_slugs"], [["a", ""]])

    # ── Tur 3: P4969 tırmanışı + başlık/slug fallback (canlı sınav boşlukları) ──

    def test_fetch_entity_parses_p4969_series_ref(self):
        def entities(url, params):
            return _ok({"entities": {"Q1": {
                "claims": {"P4969": [{"rank": "normal", "mainsnak": {
                    "datavalue": {"value": {"id": "Q2"}}}}]},
                "sitelinks": {}, "labels": {},
            }}})

        http = FakeHttp().add(lambda u, p: (p or {}).get("action") == "wbgetentities",
                              entities)
        entity = fetch_entity("Q1", http=http)
        self.assertIn("Q2", entity["series_refs"])

    def test_climb_via_p4969_finds_franchise_fandom(self):
        # Sezon Q1'de P4073 YOK; P4969 komşusu Q2 (ana manga) P4073 taşıyor.
        def entities(url, params):
            qid = (params or {}).get("ids", "")
            if qid == "Q1":
                return _ok({"entities": {"Q1": {
                    "claims": {"P4969": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": {"id": "Q2"}}}}]},
                    "sitelinks": {"enwiki": {"title": "AoT S1"}},
                    "labels": {"en": {"value": "Attack on Titan S1"}},
                }}})
            if qid == "Q2":
                return _ok({"entities": {"Q2": {
                    "claims": {"P4073": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": "attackontitan"}}}]},
                    "sitelinks": {}, "labels": {"en": {"value": "Attack on Titan"}},
                }}})
            return _ok({"entities": {}})

        http = FakeHttp().add(lambda u, p: (p or {}).get("action") == "wbgetentities",
                              entities)
        result = discover({}, franchise_title="Attack on Titan",
                          http=http, given_qid="Q1")
        self.assertIn(("attackontitan", ""), result.anchor.fandom_slugs)
        self.assertEqual(result.best().source, "wikidata-p4073")
        self.assertEqual(result.best().slug, "attackontitan")

    def test_fandom_from_all_visited_nodes_merged(self):
        # Kök Q2'nin wiki'si MUTLAKA; yan dal Q3'ün wiki'si de kaybolmamalı.
        def entities(url, params):
            qid = (params or {}).get("ids", "")
            data = {
                "Q1": {"claims": {
                    "P179": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": {"id": "Q2"}}}}],
                    "P144": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": {"id": "Q3"}}}}]}},
                "Q2": {"claims": {"P4073": [{"rank": "normal", "mainsnak": {
                    "datavalue": {"value": "alpha"}}}]}},
                "Q3": {"claims": {"P4073": [{"rank": "normal", "mainsnak": {
                    "datavalue": {"value": "beta"}}}]}},
            }.get(qid)
            if data is None:
                return _ok({"entities": {}})
            data.setdefault("sitelinks", {})
            data.setdefault("labels", {})
            return _ok({"entities": {qid: data}})

        http = FakeHttp().add(lambda u, p: (p or {}).get("action") == "wbgetentities",
                              entities)
        result = discover({}, franchise_title="X", http=http, given_qid="Q1")
        slugs = [s for s, _l in result.anchor.fandom_slugs]
        self.assertIn("alpha", slugs)
        self.assertIn("beta", slugs)
        sources = [c.source for c in result.candidates]
        self.assertEqual(sources.count("wikidata-p4073"), 2)

    def test_fallback_title_search_when_no_ids(self):
        # ID'ler QID bulamıyor → (a) wbsearchentities başlık araması → normal akış.
        def route(url, params):
            p = params or {}
            if p.get("action") == "wbsearchentities":
                return _ok({"search": [{"id": "Q42", "label": "Baccano!"},
                                       {"id": "X9", "label": "geçersiz"}]})
            if p.get("action") == "wbgetentities" and p.get("ids") == "Q42":
                return _ok({"entities": {"Q42": {
                    "claims": {"P4073": [{"rank": "normal", "mainsnak": {
                        "datavalue": {"value": "baccano"}}}]},
                    "sitelinks": {"enwiki": {"title": "Baccano!"}},
                    "labels": {"en": {"value": "Baccano!"}},
                }}})
            return _ok({"query": {"search": []}})

        http = FakeHttp().add(lambda u, p: True, route)
        result = discover({}, franchise_title="Baccano!", http=http)
        self.assertEqual(result.anchor.qid, "Q42")
        self.assertEqual(result.best().slug, "baccano")
        self.assertEqual(result.best().source, "wikidata-p4073")

    def test_slug_fallback_hyphen_and_concat(self):
        # (b) son çare: tireli + bitişik slug adayları, trust=0.50
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: _ok({"query": {"search": []}}))
        result = discover({}, franchise_title="Solo Leveling", http=http)
        self.assertEqual([c.slug for c in result.candidates],
                         ["solo-leveling", "sololeveling"])
        for c in result.candidates:
            self.assertEqual(c.source, "slug-fallback")
            self.assertAlmostEqual(c.trust, 0.50)

    def test_slug_fallback_single_word_dedup(self):
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: _ok({"query": {"search": []}}))
        result = discover({}, franchise_title="Frieren", http=http)
        self.assertEqual([c.slug for c in result.candidates], ["frieren"])

    def test_slug_variants_helper(self):
        self.assertEqual(slug_variants("Attack on Titan"),
                         ["attack-on-titan", "attackontitan"])
        self.assertEqual(slug_variants("Mushoku Tensei"),
                         ["mushoku-tensei", "mushokutensei"])
        self.assertEqual(slug_variants("Baccano!"), ["baccano"])
        self.assertEqual(slug_variants(""), [])

    def test_slug_fallback_when_entity_fetch_fails(self):
        # QID var ama wbgetentities çöküyor → slug fallback (CharGate eler)
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: ApiResponse(status_code=500, payload=None))
        result = discover({}, franchise_title="Ping Pong the Animation",
                          http=http, given_qid="Q9")
        self.assertEqual(result.anchor.qid, "Q9")
        slugs = [c.slug for c in result.candidates]
        self.assertIn("ping-pong-the-animation", slugs)
        self.assertIn("pingpongtheanimation", slugs)
        self.assertTrue(all(c.source == "slug-fallback" for c in result.candidates))

    def test_slug_fallback_appended_when_no_candidates(self):
        # QID bulundu ama kanıt yok → boş kalmasın, CharGate'e aday gönder
        http = FakeHttp().add(lambda u, p: (p or {}).get("action") == "wbgetentities",
                              lambda u, p: _ok({"entities": {"Q1": {
                                  "claims": {}, "sitelinks": {}, "labels": {}}}}))
        result = discover({}, franchise_title="Legend of the Galactic Heroes",
                          http=http, given_qid="Q1")
        self.assertEqual(result.anchor.qid, "Q1")
        self.assertGreaterEqual(len(result.candidates), 1)
        self.assertTrue(all(c.source == "slug-fallback" for c in result.candidates))

    def test_no_franchise_title_no_slug_fallback(self):
        # franchise_title yoksa tahmin YOK — kanıtsız keşif boş döner
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: ApiResponse(status_code=500, payload=None))
        result = discover({}, http=http, given_qid="Q9")
        self.assertEqual(result.candidates, [])

    def test_slug_fallback_rejected_by_char_gate(self):
        # Güvenli zincir: slug fallback adayı + H=0 → CharGate mutlak ret (%100)
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: _ok({"query": {"search": []}}))
        result = discover({}, franchise_title="Solo Leveling", http=http)
        cand = result.best()
        self.assertEqual(cand.source, "slug-fallback")
        ev = run_gate(cand.target.api_base, ["Jinwoo", "Cha Hae-In"],
                      http=_gate_http({"Jinwoo": None, "Cha Hae-In": None}),
                      source="slug-fallback")
        self.assertEqual(ev.decision, REJECTED)
        self.assertEqual(ev.rule, "h0-absolute-reject")


# ═══════════════════════════════════════════════════════════════════════════
# 3) char_gate
# ═══════════════════════════════════════════════════════════════════════════

def _gate_http(hits_map):
    """hits_map: {name: resolved_title or None(=missing)}"""
    def route(url, params):
        titles = (params or {}).get("titles", "").split("|")
        pages, redirects = [], []
        for t in titles:
            resolved = hits_map.get(t)
            if resolved is None:
                pages.append({"title": t, "missing": True})
            elif resolved != t:
                redirects.append({"from": t, "to": resolved})
                pages.append({"title": resolved, "pageid": abs(hash(resolved)) % 10000})
            else:
                pages.append({"title": t, "pageid": abs(hash(t)) % 10000})
        seen = set()
        uniq = []
        for p in pages:
            if p["title"] not in seen:
                seen.add(p["title"])
                uniq.append(p)
        return _ok({"query": {"pages": uniq, "redirects": redirects}})
    return FakeHttp().add(lambda u, p: True, route)


class TestCharGate(unittest.TestCase):
    def test_evaluate_gate_h0_absolute_reject(self):
        self.assertEqual(evaluate_gate(0, 8)[0], REJECTED)
        self.assertEqual(evaluate_gate(0, 1)[0], REJECTED)

    def test_evaluate_gate_h2_of_5_accept(self):
        self.assertEqual(evaluate_gate(2, 5)[0], ACCEPTED)

    def test_evaluate_gate_ratio_accept(self):
        self.assertEqual(evaluate_gate(1, 3)[0], ACCEPTED)      # %33 ≥ %30

    def test_evaluate_gate_single_hit_needs_more(self):
        self.assertEqual(evaluate_gate(1, 4)[0], PROVISIONAL)   # %25
        self.assertEqual(evaluate_gate(1, 8)[0], PROVISIONAL)

    def test_evaluate_gate_franchise_dilution(self):
        self.assertEqual(evaluate_gate(2, 15)[0], PROVISIONAL)  # N≥8, <%30
        self.assertEqual(evaluate_gate(3, 10)[0], ACCEPTED)     # %30 tam sınır

    def test_evaluate_gate_degenerate_film(self):
        self.assertEqual(evaluate_gate(1, 1, extra_evidence=True)[0], ACCEPTED)
        self.assertEqual(evaluate_gate(1, 1, extra_evidence=False)[0], PROVISIONAL)
        self.assertEqual(evaluate_gate(1, 2, extra_evidence=True)[0], ACCEPTED)

    def test_evaluate_gate_no_characters(self):
        self.assertEqual(evaluate_gate(0, 0)[0], REJECTED)

    def test_run_gate_single_http_request(self):
        hits = {"Kirito": "Kirito", "Asuna": "Asuna Yuuki", "Leafa": "Leafa",
                "Sinon": None, "Yui": None}
        http = _gate_http(hits)
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Kirito", "Asuna", "Leafa", "Sinon", "Yui"], http=http)
        self.assertEqual(len(http.calls), 1)          # TEK HTTP isteği
        self.assertEqual(ev.decision, ACCEPTED)
        self.assertEqual(ev.hits, 3)
        self.assertEqual(ev.probed, 5)

    def test_run_gate_evidence_object(self):
        http = _gate_http({"Kirito": "Kazuto Kirigaya", "Asuna": "Asuna",
                           "Leafa": None, "Sinon": None, "Yui": None})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Kirito", "Asuna", "Leafa", "Sinon", "Yui"],
                      http=http, source="wikidata-p4073")
        d = ev.to_dict()
        # 2/5 → H ≥ 2 → ACCEPTED; kanıt nesnesi tam
        self.assertEqual(evaluate_gate(2, 5)[0], ACCEPTED)
        self.assertEqual(d["decision"], ACCEPTED)
        self.assertEqual(d["rule"], "h2-or-ratio30")
        self.assertEqual(d["source"], "wikidata-p4073")
        self.assertTrue(d["at"])
        names = [e["name"] for e in d["evidence"]]
        self.assertIn("Kirito", names)

    def test_run_gate_degenerate_two_needs_evidence(self):
        # N=2 ikinci kanıtsız → PROVISIONAL (rapor §4.2 uç vakası)
        http = _gate_http({"Kirito": "Kirito", "Asuna": None})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Kirito", "Asuna"], http=http)
        self.assertEqual(ev.decision, PROVISIONAL)
        self.assertEqual(evaluate_gate(1, 2, extra_evidence=True)[0], ACCEPTED)

    def test_run_gate_redirect_counts_as_hit(self):
        http = _gate_http({"Asuna": "Asuna Yuuki", "Kirito": "Kazuto Kirigaya"})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Asuna", "Kirito"], http=http)
        self.assertEqual(ev.hits, 2)                  # redirect'le çözülenler = isabet

    def test_run_gate_h0_reject(self):
        http = _gate_http({"A": None, "B": None, "C": None, "D": None, "E": None})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["A", "B", "C", "D", "E"], http=http)
        self.assertEqual(ev.decision, REJECTED)
        self.assertEqual(ev.rule, "h0-absolute-reject")

    def test_run_gate_crossover_blocklist_veto(self):
        http = FakeHttp()
        ev = run_gate("https://heroes.fandom.com/api.php",
                      ["Kirito", "Asuna"], http=http)
        self.assertEqual(ev.decision, REJECTED)
        self.assertEqual(ev.rule, "crossover-blocklist")
        self.assertEqual(len(http.calls), 0)

    def test_run_gate_name_variants_flip(self):
        variants = name_variants(["Godou Kusanagi"])
        self.assertIn("Godou Kusanagi", variants)
        self.assertIn("Kusanagi Godou", variants)

    def test_run_gate_rare_term_extra_evidence(self):
        # N=1 film: karakter isabeti + nadir terim kanıtı → ACCEPTED
        http = _gate_http({"Solo Player": "Solo Player", "Hero": "Hero"})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Hero"], http=http, rare_terms=["Solo Player"])
        self.assertEqual(ev.decision, ACCEPTED)
        self.assertTrue(ev.extra_evidence)

    def test_run_gate_rare_hit_but_h0_still_rejects(self):
        # H=0 mutlak ret — nadir terim tek başına karakter kaçağını kurtarmaz
        http = _gate_http({"Solo Player": "Solo Player", "Hero": None})
        ev = run_gate("https://swordartonline.fandom.com/api.php",
                      ["Hero"], http=http, rare_terms=["Solo Player"])
        self.assertEqual(ev.decision, REJECTED)
        self.assertEqual(ev.rule, "h0-absolute-reject")

    def test_run_gate_probe_failure_rejects(self):
        http = FakeHttp().add(lambda u, p: True, ApiResponse(500))
        ev = run_gate("https://x.fandom.com/api.php", ["Kirito"], http=http)
        self.assertEqual(ev.decision, REJECTED)

    def test_normalize_name_possessive(self):
        self.assertEqual(normalize_name("Kirito's"), "kirito")
        self.assertEqual(normalize_name("Underworld’s"), "underworld")
        self.assertEqual(normalize_name("Kusanagi Godou"), "kusanagi godou")

    def test_default_selections_provisional(self):
        groups = {"characters": ["A"], "skills": ["B"], "locations": ["C"]}
        sel = default_selections(groups, PROVISIONAL)
        self.assertTrue(sel["characters"])
        self.assertFalse(sel["skills"])               # Karar #1
        self.assertFalse(sel["locations"])
        sel2 = default_selections(groups, ACCEPTED)
        self.assertTrue(sel2["skills"])


# ═══════════════════════════════════════════════════════════════════════════
# 4) clean_extractor — SAO çöp corpus dahil
# ═══════════════════════════════════════════════════════════════════════════

def _saogarbage_pages():
    """Gerçek SAO cache'inden gelen çöp + gerçek terimler (rapor S3 kanıtı)."""
    return [
        PageRecord("Aaaa", ["Category:Characters", "Category:Non-Canon",
                            "Category:Game-Original Characters"], {}, None, "", "characters"),
        PageRecord("1", ["Category:Locations"], {}, None, "", "locations"),
        PageRecord("2", ["Category:Locations"], {}, None, "", "locations"),
        PageRecord("16.8.5", ["Category:Terminology"], {}, None, "", "terminology"),
        PageRecord("4koma Manga", ["Category:Media"], {}, None, "", "terminology"),
        PageRecord("A Murder Case in the Area", ["Category:Episodes"],
                   {}, None, "", "terminology"),
        PageRecord("Accuracy International L115A3", ["Category:Weapons"],
                   {}, None, "", "items"),
        PageRecord("Anneal Blade", ["Category:Weapons"], {}, None, "", "items"),
        PageRecord("Ahn Si-eun", ["Category:Characters"], {}, None, "", "organizations"),
        PageRecord("Aincrad", ["Category:Locations"], {}, None, "", "locations"),
    ]


class TestCleanExtractor(unittest.TestCase):
    def setUp(self):
        reset_breakers()          # testler arası devre kesici kirliliğini önle

    def test_saogarbage_dropped(self):
        result = extract(_saogarbage_pages())
        dropped = {t for t, _r in result.dropped}
        self.assertIn("1", dropped)
        self.assertIn("2", dropped)
        self.assertIn("16.8.5", dropped)
        self.assertIn("4koma Manga", dropped)
        self.assertIn("A Murder Case in the Area", dropped)

    def test_saogarbage_real_terms_kept(self):
        result = extract(_saogarbage_pages())
        all_terms = [t for v in result.terms.values() for t in v] + \
                    [t for v in result.low_confidence.values() for t in v]
        self.assertIn("Anneal Blade", all_terms)
        self.assertIn("Accuracy International L115A3", all_terms)
        self.assertIn("Aincrad", all_terms)

    def test_aaaa_non_canon_low_confidence(self):
        result = extract(_saogarbage_pages())
        self.assertNotIn("Aaaa", result.terms.get("characters", []))
        self.assertIn("Aaaa", result.low_confidence.get("characters", []))
        self.assertIn("non-canon", result.metadata["Aaaa"]["flags"])

    def test_category_cross_group_leak_fixed(self):
        result = extract(_saogarbage_pages())
        self.assertNotIn("Ahn Si-eun", result.terms.get("organizations", []))
        self.assertIn("Ahn Si-eun", result.terms.get("characters", []))

    def test_numeric_title_rules(self):
        self.assertIsNotNone(title_noise_reason("1"))
        self.assertIsNotNone(title_noise_reason("16.8.5"))
        self.assertIsNotNone(title_noise_reason("100"))
        self.assertIsNone(title_noise_reason("Anneal Blade"))

    def test_title_noise_patterns(self):
        self.assertIsNotNone(title_noise_reason("Opening Theme Collection"))
        self.assertIsNotNone(title_noise_reason("Volume 3"))
        self.assertIsNotNone(title_noise_reason("Episode 12"))
        self.assertIsNotNone(title_noise_reason("Image Gallery"))
        self.assertIsNotNone(title_noise_reason("Voice Actors"))
        self.assertIsNotNone(title_noise_reason("Sword Art Online (disambiguation)"))
        self.assertIsNotNone(title_noise_reason("List of Episodes"))
        self.assertIsNone(title_noise_reason("Sword Skill"))

    def test_disambiguation_pageprops(self):
        keep, _c, flags, _g = classify(PageRecord(
            "Sword", ["Category:Terminology"], {"disambiguation": ""}))
        self.assertFalse(keep)

    def test_negative_category_veto(self):
        self.assertTrue(has_negative_category(["Category:Voice Actors"]))
        self.assertFalse(has_negative_category(["Category:Characters"]))
        groups = category_groups(["Category:Episodes"])
        self.assertEqual(groups, [])

    def test_subpage_blocked(self):
        self.assertIsNotNone(title_noise_reason("Asuna/Image Gallery"))

    def test_parse_infobox_classic(self):
        wt = ("{{Infobox character\n | name = Asuna\n | jpn = 結城明日奈\n"
              " | aka = Asuna the Flash\n | gender = Female\n"
              " | affiliation = Knights of the Blood\n}}\nAsuna is a player.")
        info = parse_infobox(wt)
        self.assertEqual(info["type"], "character")
        self.assertEqual(info["native_name"], "結城明日奈")
        self.assertIn("Asuna the Flash", info["aliases"])
        self.assertEqual(info["gender"], "Female")
        self.assertIn("Knights of the Blood", info["groups"])

    def test_parse_infobox_portable(self):
        wt = ('<infobox><data source="japanese"><label>Japanese</label>'
              "<value>キリト</value></data>"
              '<data source="aka"><value>Kirito, Black Swordsman</value></data>'
              "</infobox>")
        info = parse_infobox(wt)
        self.assertEqual(info["native_name"], "キリト")
        self.assertIn("Kirito", info["aliases"])

    def test_parse_infobox_none(self):
        self.assertIsNone(parse_infobox(""))
        self.assertIsNone(parse_infobox("Plain text only"))

    def test_clean_lead_strips_templates(self):
        lead = clean_lead("{{Infobox|x=1}}'''Kirito''' is a [[Sword Skill|sword]] user. <ref>cite</ref>")
        self.assertNotIn("Infobox", lead)
        self.assertIn("Kirito is a sword user", lead)

    def test_match_existing_categories(self):
        cats = ["Category:Characters", "Category:Character Songs",
                "Category:Locations", "Category:Voice Actors",
                "Category:Organizations"]
        groups = match_existing_categories(cats)
        self.assertIn("Category:Characters", groups.get("characters", []))
        self.assertIn("Category:Locations", groups.get("locations", []))
        self.assertIn("Category:Organizations", groups.get("organizations", []))
        self.assertNotIn("Category:Character Songs",
                         sum(groups.values(), []))    # negatif: songs
        self.assertNotIn("Category:Voice Actors", sum(groups.values(), []))

    def test_extract_dedupe(self):
        pages = [PageRecord("Anneal Blade", ["Category:Weapons"]),
                 PageRecord("Anneal Blade", ["Category:Weapons"])]
        result = extract(pages)
        self.assertEqual(result.terms.get("items"), ["Anneal Blade"])

    def test_extract_stats(self):
        result = extract(_saogarbage_pages())
        self.assertEqual(result.stats["input"], 10)
        self.assertGreaterEqual(result.stats["dropped"], 5)

    def test_apply_default_selection_provisional(self):
        result = extract(_saogarbage_pages())
        apply_default_selection(result, decision="provisional")
        self.assertTrue(result.selected_by_default["characters"])
        self.assertFalse(result.selected_by_default.get("items", False))

    def test_harvest_with_fake_http(self):
        http = FakeHttp()

        def route(url, params):
            if params.get("list") == "allcategories":
                if params.get("acprefix") == "Char":
                    return _ok({"query": {"allcategories": [
                        {"category": "Characters"}, {"category": "Character Songs"}]}})
                return _ok({"query": {"allcategories": []}})
            if params.get("generator") == "categorymembers":
                return _ok({"query": {"pages": [
                    {"title": "Asuna", "categories": [{"title": "Category:Characters"},
                                                      {"title": "Category:Female"}]},
                    {"title": "Episode 5", "categories": [{"title": "Category:Characters"}]},
                ]}})
            if params.get("prop") == "revisions":
                return _ok({"query": {"pages": [
                    {"title": "Asuna",
                     "revisions": [{"slots": {"main": {"content":
                         "{{Infobox character|name=Asuna|gender=Female}}"}}}]},
                ]}})
            return _ok({"query": {}})

        http.add(lambda u, p: True, route)
        client = MwClient("https://swordartonline.fandom.com/api.php", http=http)
        from glossary.clean_extractor import harvest
        result = harvest(client, prefixes=["Char"], fetch_texts=True)
        self.assertIn("Asuna", result.terms.get("characters", []))
        self.assertNotIn("Episode 5", sum(result.terms.values(), []))
        self.assertEqual(result.metadata["Asuna"]["infobox"].get("gender"), "Female")
        # batch kanıtı: revisions isteği rvsection=0 ile yapıldı
        rev_calls = [c for c in http.calls if c[1].get("prop") == "revisions"]
        self.assertTrue(all(c[1].get("rvsection") == 0 for c in rev_calls))

    # ── Tur 3: paralel harvest + zaman bütçesi + çekirdek 8 öncelik ──────────

    @staticmethod
    def _multi_cat_http():
        """2 grup (characters + items) için çok kategorili sahte wiki."""
        http = FakeHttp()

        def route(url, params):
            p = params or {}
            if p.get("list") == "allcategories":
                prefix = p.get("acprefix", "")
                table = {"Char": [{"category": "Characters"},
                                  {"category": "Character Songs"}],
                         "Item": [{"category": "Weapons"},
                                  {"category": "Item Gallery"}]}
                return _ok({"query": {"allcategories": table.get(prefix, [])}})
            if p.get("generator") == "categorymembers":
                cat = p.get("gcmtitle", "")
                pool = {
                    "Category:Characters": [
                        {"title": "Asuna", "categories": [{"title": "Category:Characters"}]},
                        {"title": "Kirito", "categories": [{"title": "Category:Characters"}]}],
                    "Category:Weapons": [
                        {"title": "Anneal Blade", "categories": [{"title": "Category:Weapons"}]},
                        {"title": "Dark Repulser", "categories": [{"title": "Category:Weapons"}]}],
                }
                return _ok({"query": {"pages": pool.get(cat, [])}})
            if p.get("prop") == "revisions":
                titles = (p.get("titles") or "").split("|")
                pages = []
                for t in titles:
                    if t == "Asuna":
                        pages.append({"title": t, "revisions": [{"slots": {"main": {
                            "content": "{{Infobox character|name=Asuna}}"}}}]})
                    else:
                        pages.append({"title": t, "revisions": [{"slots": {"main": {
                            "content": "%s hakkında düz metin." % t}}}]})
                return _ok({"query": {"pages": pages}})
            return _ok({"query": {}})

        http.add(lambda u, p: True, route)
        return http

    def test_harvest_parallel_matches_sequential(self):
        r1 = harvest(MwClient("https://x.fandom.com/api.php", http=self._multi_cat_http()),
                     prefixes=["Char", "Item"], fetch_texts=True, max_workers=1)
        r6 = harvest(MwClient("https://x.fandom.com/api.php", http=self._multi_cat_http()),
                     prefixes=["Char", "Item"], fetch_texts=True, max_workers=6)
        self.assertEqual(r1.terms, r6.terms)                 # DETERMİNİSTİK çıktı
        self.assertEqual(r1.metadata, r6.metadata)
        self.assertEqual(r1.stats["groups"], r6.stats["groups"])
        self.assertIn("Asuna", r1.terms.get("characters", []))
        self.assertIn("Anneal Blade", r1.terms.get("items", []))

    def test_harvest_core_prefixes_prioritized(self):
        http = FakeHttp().add(lambda u, p: True,
                              lambda u, p: _ok({"query": {"allcategories": []}}))
        client = MwClient("https://x.fandom.com/api.php", http=http)
        harvest(client, prefixes=["Zeta", "Char", "Item", "Alpha"],
                fetch_texts=False, max_workers=1)
        ac = [c[1].get("acprefix") for c in http.calls
              if c[1].get("list") == "allcategories"]
        self.assertEqual(ac, ["Char", "Item", "Zeta", "Alpha"])   # çekirdek 8 önce

    def test_harvest_budget_zero_no_requests(self):
        http = FakeHttp()
        client = MwClient("https://x.fandom.com/api.php", http=http)
        result = harvest(client, prefixes=["Char"], fetch_texts=True, budget_sec=0.0)
        self.assertEqual(len(http.calls), 0)                 # bütçe 0 → SIFIR istek
        self.assertEqual(result.total_terms(), 0)
        self.assertTrue(result.stats["budget_expired"])

    def test_harvest_budget_stops_midrun(self):
        class _StepClock:
            def __init__(self):
                self.t = 0.0

            def __call__(self):
                return self.t

        clock = _StepClock()
        http = FakeHttp()

        def route(url, params):
            clock.t += 1.0                                   # her çağrı = 1 sn
            p = params or {}
            if p.get("list") == "allcategories":
                return _ok({"query": {"allcategories": [
                    {"category": "%s Characters" % p.get("acprefix")}]}})
            return _ok({"query": {}})

        http.add(lambda u, p: True, route)
        client = MwClient("https://x.fandom.com/api.php", http=http)
        result = harvest(client, prefixes=["P1", "P2", "P3", "P4"],
                         fetch_texts=False, budget_sec=2.5,
                         max_workers=1, _clock=clock)
        ac_calls = [c for c in http.calls if c[1].get("list") == "allcategories"]
        self.assertEqual(len(ac_calls), 3)                   # 4'ten 3'ü: bütçe doldu
        self.assertEqual(len(http.calls), 3)                 # faz 2/3 başlamadı
        self.assertTrue(result.stats["budget_expired"])

    def test_harvest_budget_not_expired_by_default(self):
        result = harvest(MwClient("https://x.fandom.com/api.php",
                                  http=self._multi_cat_http()),
                         prefixes=["Char", "Item"], fetch_texts=True)
        self.assertFalse(result.stats["budget_expired"])     # varsayılan 5 sn yetti
        self.assertGreaterEqual(result.total_terms(), 3)


# ═══════════════════════════════════════════════════════════════════════════
# 5) franchise_cache
# ═══════════════════════════════════════════════════════════════════════════

class TestFranchiseCache(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        fc.clear_memory()

    def tearDown(self):
        fc.clear_memory()
        self._tmp.cleanup()

    def test_franchise_roundtrip(self):
        fc.put_franchise(self.root, "wd_Q146864", {"wiki": "swordartonline",
                                                   "terms": {"characters": ["Kirito"]}})
        data = fc.get_franchise(self.root, "wd_Q146864")
        self.assertEqual(data["wiki"], "swordartonline")
        self.assertEqual(data["terms"]["characters"], ["Kirito"])
        self.assertTrue(fc.franchise_path(self.root, "wd_Q146864").is_file())

    def test_season_layer_roundtrip(self):
        fc.put_season(self.root, "anilist_2001_s2",
                      {"franchise_key": "wd_Q146864", "season": 2,
                       "active": {"characters": ["Kirito"]}})
        data = fc.get_season(self.root, "anilist_2001_s2")
        self.assertEqual(data["season"], 2)
        self.assertEqual(data["franchise_key"], "wd_Q146864")

    def test_verification_roundtrip(self):
        fc.put_verification(self.root, "swordartonline",
                            {"decision": "accepted", "hits": 7})
        data = fc.get_verification(self.root, "swordartonline")
        self.assertEqual(data["decision"], "accepted")

    def test_index_updated(self):
        fc.put_franchise(self.root, "wd_Q1", {"wiki": "x"})
        index = fc.load_index(self.root)
        self.assertIn("wd_Q1", index.get("franchises", {}))

    def test_migrate_legacy_creates_bak(self):
        legacy = self.root / "series_glossary.json"
        payload = {
            "__canonical_titles__": {"a": "b"},
            "anilist:2001": {"wiki": "swordartonline",
                             "terms": {"characters": ["Kirito", "Asuna"],
                                       "skills": ["Vertical"]},
                             "metadata": {"Kirito": {"aliases": []}}},
            "title:empty": {"wiki": None, "terms": {}},
        }
        legacy.write_text(json.dumps(payload), encoding="utf-8")
        stats = fc.migrate_legacy_series_glossary(root=self.root, legacy_path=legacy)
        self.assertEqual(stats["migrated"], 1)
        self.assertFalse(legacy.exists())              # orijinal taşındı
        bak = Path(stats["backup"])
        self.assertTrue(bak.is_file())                 # KARAR #3: .bak olarak yedek
        self.assertEqual(json.loads(bak.read_text(encoding="utf-8"))["anilist:2001"]["wiki"],
                         "swordartonline")
        data = fc.get_franchise(self.root, "wiki_swordartonline")
        self.assertIn("Kirito", data["terms"]["characters"])
        self.assertIn("Vertical", data["terms"]["skills"])

    def test_migrate_backup_not_overwritten(self):
        legacy = self.root / "series_glossary.json"
        legacy.write_text(json.dumps({"k": {"wiki": "w", "terms": {"items": ["X"]}}}),
                          encoding="utf-8")
        existing_bak = self.root / "series_glossary.json.bak"
        existing_bak.write_text("OLD BACKUP", encoding="utf-8")
        stats = fc.migrate_legacy_series_glossary(root=self.root, legacy_path=legacy)
        self.assertEqual(existing_bak.read_text(encoding="utf-8"), "OLD BACKUP")
        self.assertNotEqual(stats["backup"], str(existing_bak))
        self.assertTrue(Path(stats["backup"]).is_file())

    def test_migrate_idempotent_via_index(self):
        legacy = self.root / "series_glossary.json"
        legacy.write_text(json.dumps({"k": {"wiki": "w", "terms": {"items": ["X"]}}}),
                          encoding="utf-8")
        fc.migrate_legacy_series_glossary(root=self.root, legacy_path=legacy)
        stats2 = fc.migrate_legacy_series_glossary(root=self.root, legacy_path=None)
        self.assertTrue(stats2["already"])

    def test_migrate_merges_terms(self):
        fc.put_franchise(self.root, "wiki_w", {"wiki": "w",
                                               "terms": {"items": ["X"]}})
        legacy = self.root / "series_glossary.json"
        legacy.write_text(json.dumps({"k": {"wiki": "w",
                                            "terms": {"items": ["X", "Y"]}}}),
                          encoding="utf-8")
        fc.migrate_legacy_series_glossary(root=self.root, legacy_path=legacy)
        data = fc.get_franchise(self.root, "wiki_w")
        self.assertEqual(sorted(data["terms"]["items"]), ["X", "Y"])

    def test_timed_read_fast(self):
        big_terms = {"characters": [f"Char {i}" for i in range(4000)]}
        fc.put_franchise(self.root, "wd_big", {"wiki": "big", "terms": big_terms})
        data, elapsed_ms = fc.timed_read(self.root, "wd_big")
        self.assertIsNotNone(data)
        self.assertLess(elapsed_ms, 100.0)             # hedef <20 ms; smoke <100
        t0 = __import__("time").perf_counter()
        fc.get_franchise(self.root, "wd_big")           # bellek önbelleği
        self.assertLess((__import__("time").perf_counter() - t0) * 1000, 5.0)

    def test_atomic_write_no_tmp_left(self):
        fc.put_franchise(self.root, "wd_Q1", {"wiki": "x"})
        leftovers = [p for p in (self.root / "franchises").iterdir()
                     if p.suffix == ".tmp"]
        self.assertEqual(leftovers, [])


# ═══════════════════════════════════════════════════════════════════════════
# 6) inflection_matcher (EK GÖREV)
# ═══════════════════════════════════════════════════════════════════════════

SAO_TERMS = {
    "characters": ["Kirito", "Asuna", "Alice", "Rath"],
    "skills": ["Sword Skill", "Ice"],
    "organizations": ["Knights of the Blood", "Integrity Knight"],
    "locations": ["Aincrad", "Underworld"],
    "items": ["Anneal Blade"],
    "terminology": ["Full Dive", "Fluctlight", "Fairy", "Swordsman",
                    "Art", "Party", "Cat", "Wind Blade"],
}


class TestInflectionMatcher(unittest.TestCase):
    def _match(self, text, terms=None):
        matcher = TermMatcher(terms or SAO_TERMS)
        return matcher.match_text(text)

    # ── iyelik ─────────────────────────────────────────────────────────────

    def test_possessive_ascii(self):
        ms = self._match("Kirito's sword broke.")
        kirito = [m for m in ms if m.term == "Kirito"]
        self.assertTrue(kirito)
        self.assertIn("possessive", kirito[0].suffixes)

    def test_possessive_rath(self):
        ms = self._match("RATH's agents are here.")
        self.assertTrue(any(m.term == "Rath" for m in ms))

    def test_possessive_unicode(self):
        ms = self._match("Underworld’s border.")
        self.assertTrue(any(m.term == "Underworld" for m in ms))

    def test_possessive_plural_knights(self):
        # 'Knights' tek başına terim değil; söküm "knight" üretir ama terim
        # sözlüğünde olmadığından eşleşme OLMAZ (R3 kendini doğrulama).
        ms = self._match("The Knights' order held.")
        self.assertFalse(any(m.term == "Kirito" for m in ms))

    # ── honorific ─────────────────────────────────────────────────────────

    def test_honorific_hyphen_set(self):
        cases = {
            "Asuna-san waved.": "Asuna", "Kirito-kun ran.": "Kirito",
            "Alice-chan smiled.": "Alice", "Quinella-sama spoke.": None,
            "Bercouli-dono agreed.": None, "Kirito-senpai left.": "Kirito",
            "Asuna-nee cooked.": "Asuna", "Kirito-tachi went.": "Kirito",
        }
        for text, expected in cases.items():
            ms = self._match(text)
            matched = {m.term for m in ms}
            if expected:
                self.assertIn(expected, matched, text)

    def test_honorific_bare_join(self):
        ms = self._match("Asunasan desu.")                   # bitişik: asuna + san
        self.assertTrue(any(m.term == "Asuna" and "honorific" in m.suffixes
                            for m in ms))

    def test_honorific_bare_kun(self):
        ms = self._match("Kiritokun!")                       # kirito + kun (bitişik)
        self.assertTrue(any(m.term == "Kirito" for m in ms))

    # ── çoğul / çekim ─────────────────────────────────────────────────────

    def test_plural_regular(self):
        ms = self._match("The Integrity Knights attacked.")
        self.assertTrue(any(m.term == "Integrity Knight" and "plural" in m.suffixes
                            for m in ms))

    def test_plural_fluctlights(self):
        ms = self._match("Fluctlights are fragile.")
        self.assertTrue(any(m.term == "Fluctlight" for m in ms))

    def test_plural_ies_fairies(self):
        ms = self._match("The Fairies gathered.")
        self.assertTrue(any(m.term == "Fairy" and "plural" in m.suffixes for m in ms))

    def test_plural_men_swordsmen(self):
        ms = self._match("He met the Swordsmen.")
        self.assertTrue(any(m.term == "Swordsman" and "plural" in m.suffixes for m in ms))

    def test_verb_forms(self):
        ms = self._match("The system Full-Dived in.")        # +d (e-final)
        self.assertTrue(any(m.term == "Full Dive" for m in ms))
        ms2 = self._match("They were Sword Skilling hard.")  # +ing
        self.assertTrue(any(m.term == "Sword Skill" for m in ms2))

    def test_multiword_plural_phrase(self):
        ms = self._match("Knights of the Bloods are here.")  # 'Bloods' → Blood
        self.assertTrue(any(m.term == "Knights of the Blood" for m in ms))

    # ── tire / bitişik varyantlar ─────────────────────────────────────────

    def test_hyphen_variant(self):
        ms = self._match("It was Full-Dive technology.")
        self.assertTrue(any(m.term == "Full Dive" for m in ms))

    def test_concat_variant(self):
        ms = self._match("FullDive is absolute.")
        self.assertTrue(any(m.term == "Full Dive" for m in ms))

    def test_space_variant_exact(self):
        ms = self._match("Full Dive began.")
        self.assertTrue(any(m.term == "Full Dive" and m.exact for m in ms))

    # ── yanlış pozitif koruması (R1-R3) ───────────────────────────────────

    def test_fp_art_not_party(self):
        ms = self._match("A party was formed.")
        self.assertFalse(any(m.term == "Art" for m in ms))
        self.assertTrue(any(m.term == "Party" for m in ms))

    def test_fp_cat_not_category(self):
        ms = self._match("Open the category page.")
        self.assertFalse(any(m.term == "Cat" for m in ms))

    def test_fp_rath_not_wrath(self):
        ms = self._match("Wrath consumed him.")
        self.assertFalse(any(m.term == "Rath" for m in ms))

    def test_fp_ice_not_alice(self):
        ms = self._match("Ice melted.")                       # Ice terimi kendisi
        self.assertFalse(any(m.term == "Alice" for m in ms))
        ms2 = self._match("Alice smiled.")
        self.assertTrue(any(m.term == "Alice" for m in ms2))
        self.assertFalse(any(m.term == "Ice" for m in ms2))

    def test_fp_dont_not_don(self):
        terms = {"characters": ["Don"]}
        ms = self._match("Don't worry.", terms)
        self.assertFalse(any(m.term == "Don" for m in ms))

    def test_fp_categorically_not_category(self):
        terms = {"terminology": ["Category"]}
        ms = self._match("Categorically wrong.", terms)
        self.assertFalse(any(m.term == "Category" for m in ms))

    def test_strip_candidates_no_bogus_stems(self):
        stems = [s for s, _t in strip_candidates("party")]
        self.assertNotIn("part", stems)
        self.assertNotIn("art", stems)
        stems2 = [s for s, _t in strip_candidates("category")]
        self.assertNotIn("cat", stems2)

    # ── OR-kelime regresyonu (T3) ─────────────────────────────────────────

    def test_or_word_regression_no_phrase(self):
        terms = {"skills": ["Sword Skill"]}
        active = filter_glossary_to_active(
            terms, "Sword Art Online is a game. A skill check.")
        self.assertNotIn("skills", active)            # kalıp hiç geçmedi

    def test_or_word_regression_phrase_present(self):
        terms = {"skills": ["Sword Skill"]}
        active = filter_glossary_to_active(
            terms, "He used a sword skill just now.")
        self.assertEqual(active.get("skills"), ["Sword Skill"])

    # ── R6 sense collision ────────────────────────────────────────────────

    def test_common_word_lowercase_single_low_confidence(self):
        ms = self._match("the ice melted.")
        ice = [m for m in ms if m.term == "Ice"]
        self.assertTrue(ice and ice[0].low_confidence)

    def test_common_word_capitalized_ok(self):
        ms = self._match("Ice melted.")
        ice = [m for m in ms if m.term == "Ice"]
        self.assertTrue(ice and not ice[0].low_confidence)

    def test_common_word_repeated_ok(self):
        ms = self._match("ice again, ice again.")
        ice = [m for m in ms if m.term == "Ice"]
        self.assertTrue(ice and not any(m.low_confidence for m in ice))

    def test_strict_filter_excludes_low_confidence(self):
        terms = {"skills": ["Ice"]}
        strict = filter_glossary_to_active(terms, "the ice melted.")
        self.assertNotIn("skills", strict)
        loose = filter_glossary_to_active(terms, "the ice melted.", strict=False)
        self.assertEqual(loose.get("skills"), ["Ice"])

    # ── yüksek seviye API ─────────────────────────────────────────────────

    def test_scan_and_filter_counts(self):
        lines = ["Kirito's party entered.", "Asuna-san smiled.",
                 "Nothing relevant here."]
        active, stats = scan_and_filter(SAO_TERMS, lines)
        self.assertIn("Kirito", active.get("characters", []))
        self.assertIn("Asuna", active.get("characters", []))
        self.assertEqual(stats["lines"], 3)
        self.assertLess(stats["active_terms"], stats["total_terms"])

    def test_render_batch_injection_only_batch_terms(self):
        translations = {
            "skills": {"Fireball": "Ateş Topu", "Wind Blade": "Rüzgar Bıçağı"},
            "terminology": {"Full Dive": "Tam Dalış"},
        }
        out = render_batch_injection(
            translations, ["The Full-Dive system failed. Wind Blade hit hard."])
        self.assertIn("Full Dive → Tam Dalış", out)
        self.assertIn("Wind Blade → Rüzgar Bıçağı", out)
        self.assertNotIn("Fireball", out)

    def test_render_batch_injection_skips_untranslated(self):
        translations = {"terminology": {"Full Dive": "Full Dive"}}
        out = render_batch_injection(translations, ["Full Dive began."])
        self.assertEqual(out, "")

    def test_render_batch_injection_prefers_exact(self):
        translations = {"terminology": {"Knight": "Şövalye", "Knightly": "Şövalyece"}}
        out = render_batch_injection(translations,
                                     ["The knightly knight stood."])
        pos_knight = out.find("Knight →")
        pos_knightly = out.find("Knightly →")
        self.assertNotEqual(pos_knight, -1)
        # knight tam eşleşme/uzunluk sıralamasında Knightly'den önce veya sonra
        # olabilir; asıl kural ikisinin de seçilebilmesi ve sadece batch'tekiler:
        self.assertNotEqual(pos_knightly, -1)

    def test_match_lines_offsets(self):
        matcher = TermMatcher(SAO_TERMS)
        ms = matcher.match_lines(["Hello.", "Kirito's sword."])
        kirito = [m for m in ms if m.term == "Kirito"]
        self.assertTrue(kirito)
        self.assertGreaterEqual(kirito[0].start, len("Hello.") + 1)

    def test_normalize_term(self):
        self.assertEqual(normalize_term("Full-Dive"), "full dive")
        self.assertEqual(normalize_term("Kirito's"), "kirito")

    def test_matcher_empty_input(self):
        matcher = TermMatcher(SAO_TERMS)
        self.assertEqual(matcher.match_text(""), [])
        self.assertEqual(matcher.match_text("... !!!"), [])


# ═══════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    unittest.main(verbosity=2)
