"""Offline regressions for location harvesting, Japanese titles and termbase updates."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from glossary.cache import CATEGORY_GROUPS
from glossary.clean_extractor import (
    DEFAULT_PREFIXES, GROUP_PATTERNS, category_groups, match_existing_categories,
)
from glossary.id_wiki_discovery import discover, slug_variants
from glossary.inflection_matcher import TermMatcher
from glossary.mw_client import ApiResponse
from glossary.prescan_orchestrator import scan_corpus, select_active_terms
from termbase.paths import _base_path, _chars_path, _safe_title_filename, _split_title_season


SERIES_TITLES = (
    "Date A Bullet - Dead or Bullet",
    "城下町のダンデライオン",
    "Koi to Uso",
    "Akame ga Kill!",
    "Call of the Night",
    "Charlotte",
    "DARLING in the FRANXX",
    "Engage Kiss",
    "Haganai I don't have many friends NEXT",
    "Hanasaku Iroha Blossoms for Tomorrow",
    "Lycoris Recoil",
    "Masamune-kun's Revenge",
    "MASHLE MAGIC AND MUSCLES",
    "Sarmal",
)

LOCATION_CATEGORIES = (
    "Locations", "Places", "Settings", "Cities", "Towns", "Districts",
    "Schools", "Buildings", "Realms", "Worlds", "Geography",
)

LOCATION_TERMS = (
    "Ocean Turtle", "Central Cathedral", "Kissuiso", "DA",
    "Hoshinoumi Academy", "Easton Magic Academy", "Plantation 13",
)


class OfflineWiki:
    """A strict in-memory Wikidata HTTP fake; it never opens a socket."""
    def __init__(self, title_to_qid=None, entities=None):
        self.title_to_qid = title_to_qid or {}
        self.entities = entities or {}
        self.calls = []

    def __call__(self, url, params=None, timeout=None, headers=None):
        params = dict(params or {})
        self.calls.append((url, params))
        if params.get("action") == "wbsearchentities":
            qid = self.title_to_qid.get(params.get("search"))
            hits = [{"id": qid}] if qid else []
            return ApiResponse(200, {"search": hits})
        if params.get("action") == "query" and params.get("list") == "search":
            return ApiResponse(200, {"query": {"search": []}})
        if params.get("action") == "wbgetentities":
            qid = params.get("ids", "")
            entity = self.entities.get(qid, {"claims": {}, "labels": {"en": {"value": qid}}})
            return ApiResponse(200, {"entities": {qid: entity}})
        return ApiResponse(404, {})


def _claim(value):
    if isinstance(value, str) and value.startswith("Q"):
        value = {"id": value}
    return [{"rank": "normal", "mainsnak": {"datavalue": {"value": value}}}]


def _entity(label, *, slug="", refs=None):
    claims = {}
    if slug:
        claims["P4073"] = _claim(slug)
    for prop, qid in (refs or {}).items():
        claims[prop] = _claim(qid)
    return {"claims": claims, "labels": {"en": {"value": label}}, "sitelinks": {}}


class LocationCategoryCoverageTests(unittest.TestCase):
    def test_location_group_pattern_is_available(self):
        self.assertIn("locations", GROUP_PATTERNS)

    def test_locations_alias_in_fetch_category_map(self):
        self.assertIn("Locations", CATEGORY_GROUPS["locations"])

    def test_places_alias_in_fetch_category_map(self):
        self.assertIn("Places", CATEGORY_GROUPS["locations"])

    def test_settings_alias_in_fetch_category_map(self):
        self.assertIn("Settings", CATEGORY_GROUPS["locations"])

    def test_cities_alias_in_fetch_category_map(self):
        self.assertIn("Cities", CATEGORY_GROUPS["locations"])

    def test_towns_alias_in_fetch_category_map(self):
        self.assertIn("Towns", CATEGORY_GROUPS["locations"])

    def test_districts_alias_in_fetch_category_map(self):
        self.assertIn("Districts", CATEGORY_GROUPS["locations"])

    def test_schools_alias_in_fetch_category_map(self):
        self.assertIn("Schools", CATEGORY_GROUPS["locations"])
        self.assertNotIn("Schools", CATEGORY_GROUPS["organizations"])

    def test_japanese_school_category_is_a_location(self):
        self.assertEqual(category_groups(["学校"]), ["locations"])

    def test_buildings_alias_in_fetch_category_map(self):
        self.assertIn("Buildings", CATEGORY_GROUPS["locations"])

    def test_realms_alias_in_fetch_category_map(self):
        self.assertIn("Realms", CATEGORY_GROUPS["locations"])

    def test_worlds_alias_in_fetch_category_map(self):
        self.assertIn("Worlds", CATEGORY_GROUPS["locations"])

    def test_geography_alias_in_fetch_category_map(self):
        self.assertIn("Geography", CATEGORY_GROUPS["locations"])

    def test_all_required_categories_are_positive_location_evidence(self):
        for category in LOCATION_CATEGORIES:
            with self.subTest(category=category):
                self.assertIn("locations", category_groups([f"Category:{category}"]))

    def test_all_required_categories_are_discovered_by_fetcher_map(self):
        aliases = {name.casefold() for name in CATEGORY_GROUPS["locations"]}
        for category in LOCATION_CATEGORIES:
            with self.subTest(category=category):
                self.assertIn(category.casefold(), aliases)

    def test_default_prefix_scan_covers_location_category_families(self):
        prefixes = set(DEFAULT_PREFIXES)
        for prefix in ("Loc", "Place", "Set", "Cit", "Tow", "Distr", "School", "Build", "Geog", "Realm", "World"):
            with self.subTest(prefix=prefix):
                self.assertIn(prefix, prefixes)

    def test_match_existing_categories_keeps_location_categories(self):
        matched = match_existing_categories(["Category:Districts", "Category:Geography"])
        self.assertEqual(matched.get("locations"), ["Category:Districts", "Category:Geography"])


class LocationPreScanTests(unittest.TestCase):
    def _match(self, term, text):
        terms = {"locations": [term]}
        return select_active_terms(terms, scan_corpus([text]), strict=True).get("locations", [])

    def test_ocean_turtle_is_not_filtered(self):
        self.assertIn("Ocean Turtle", self._match("Ocean Turtle", "They reached Ocean Turtle."))

    def test_central_cathedral_is_not_filtered(self):
        self.assertIn("Central Cathedral", self._match("Central Cathedral", "Enter the Central Cathedral."))

    def test_kissuiso_is_not_filtered(self):
        self.assertIn("Kissuiso", self._match("Kissuiso", "Kissuiso is open."))

    def test_short_uppercase_location_da_is_not_filtered(self):
        self.assertIn("DA", self._match("DA", "We met at DA today."))

    def test_hoshinoumi_academy_is_not_filtered(self):
        self.assertIn("Hoshinoumi Academy", self._match("Hoshinoumi Academy", "Hoshinoumi Academy called."))

    def test_easton_magic_academy_is_not_filtered(self):
        self.assertIn("Easton Magic Academy", self._match("Easton Magic Academy", "Easton Magic Academy is nearby."))

    def test_plantation_thirteen_is_not_filtered(self):
        self.assertIn("Plantation 13", self._match("Plantation 13", "Plantation 13 is under attack."))

    def test_location_phrase_must_be_present_as_a_phrase(self):
        self.assertEqual(self._match("Central Cathedral", "The central road is near a cathedral."), [])

    def test_mixed_case_location_matches(self):
        self.assertIn("Ocean Turtle", self._match("Ocean Turtle", "OCEAN TURTLE is here."))

    def test_multiword_place_is_injected_to_matching_batch(self):
        from glossary.prescan_orchestrator import select_for_dialogue_batch
        text = select_for_dialogue_batch({"locations": ["Easton Magic Academy"]},
                                         ["We arrived at Easton Magic Academy."])
        self.assertIn("Easton Magic Academy", text)


class JapaneseTitlePathTests(unittest.TestCase):
    def test_japanese_base_filename_is_not_empty_or_shared(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("termbase.paths.TERMBASE_DIR", directory):
            path = _base_path("城下町のダンデライオン", allow_network=False)
            self.assertIn("城下町のダンデライオン", os.path.basename(path))
            self.assertNotEqual(os.path.basename(path), "_base.json")

    def test_japanese_character_filename_is_not_empty_or_shared(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("termbase.paths.TERMBASE_DIR", directory):
            path = _chars_path("城下町のダンデライオン", allow_network=False)
            self.assertIn("城下町のダンデライオン", os.path.basename(path))
            self.assertNotEqual(os.path.basename(path), "_chars.json")

    def test_unicode_filename_normalization_is_stable(self):
        self.assertEqual(_safe_title_filename("城下町のダンデライオン"), "城下町のダンデライオン")

    def test_haganai_next_maps_to_franchise_base(self):
        self.assertEqual(_split_title_season("Haganai I don't have many friends NEXT"), ("Haganai", 2))

    def test_haganai_next_uses_same_base_termbase_file(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("termbase.paths.TERMBASE_DIR", directory):
            next_path = _base_path("Haganai I don't have many friends NEXT", allow_network=False)
            main_path = _base_path("Haganai", allow_network=False)
            self.assertEqual(next_path, main_path)

    def test_haganai_next_uses_same_character_file(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("termbase.paths.TERMBASE_DIR", directory):
            next_path = _chars_path("Haganai I don't have many friends NEXT", allow_network=False)
            main_path = _chars_path("Haganai", allow_network=False)
            self.assertEqual(next_path, main_path)

    def test_season_suffix_still_canonicalizes(self):
        self.assertEqual(_split_title_season("Haganai|s2"), ("Haganai", 2))

    def test_latin_title_slug_variants_remain_compatible(self):
        self.assertEqual(slug_variants("Date A Bullet"), ["date-a-bullet", "dateabullet"])


class OfflineWikiTitleMatrixTests(unittest.TestCase):
    def test_direct_japanese_title_generates_low_trust_slug_candidates(self):
        variants = slug_variants("城下町のダンデライオン")
        self.assertTrue(variants)
        self.assertEqual(variants[0], "城下町のダンデライオン")

    def test_direct_japanese_title_is_sent_to_offline_entity_search(self):
        title = "城下町のダンデライオン"
        http = OfflineWiki({title: "Q100"}, {"Q100": _entity(title, slug="joukamachinodandelion")})
        result = discover({}, franchise_title=title, http=http)
        self.assertEqual(result.anchor.qid, "Q100")
        self.assertEqual(result.best().slug, "joukamachinodandelion")
        self.assertTrue(any(call[1].get("search") == title for call in http.calls))

    def test_japanese_unknown_title_has_safe_fallback_candidates(self):
        title = "城下町のダンデライオン"
        http = OfflineWiki()
        result = discover({}, franchise_title=title, http=http)
        self.assertTrue(result.candidates)
        self.assertTrue(all(candidate.source == "slug-fallback" for candidate in result.candidates))
        self.assertTrue(all(candidate.trust <= 0.5 for candidate in result.candidates))

    def test_date_a_bullet_bridge_finds_main_franchise_wiki(self):
        http = OfflineWiki(
            {"Date A Bullet - Dead or Bullet": "Q10"},
            {"Q10": _entity("Date A Bullet", refs={"P4969": "Q11"}),
             "Q11": _entity("Date A Live", slug="datealive")},
        )
        result = discover({}, franchise_title="Date A Bullet - Dead or Bullet", http=http)
        self.assertEqual(result.anchor.franchise_qid, "Q11")
        self.assertIn("datealive", [candidate.slug for candidate in result.candidates])

    def test_wikidata_derivative_edge_is_followed(self):
        _assert_relation_followed(self, "P4969")

    def test_wikidata_based_on_edge_is_followed(self):
        _assert_relation_followed(self, "P144")

    def test_wikidata_part_of_edge_is_followed(self):
        _assert_relation_followed(self, "P361")

    def test_wikidata_series_edge_is_followed(self):
        _assert_relation_followed(self, "P179")

    def test_haganai_next_discovers_main_haganai_wiki(self):
        title = "Haganai I don't have many friends NEXT"
        http = OfflineWiki(
            {title: "Q40"},
            {"Q40": _entity("Haganai NEXT", refs={"P179": "Q41"}),
             "Q41": _entity("Haganai", slug="haganai")},
        )
        result = discover({}, franchise_title=title, http=http)
        self.assertIn("haganai", [candidate.slug for candidate in result.candidates])
        self.assertIn("Q41", result.anchor.traversal_path)


def _assert_relation_followed(testcase, property_id):
    http = OfflineWiki(
        {"Main franchise": "Q20"},
        {"Q20": _entity("Spin-off / Season 2", refs={property_id: "Q21"}),
         "Q21": _entity("Main franchise", slug="mainfranchisewiki")},
    )
    result = discover({}, franchise_title="Main franchise", http=http)
    testcase.assertIn("mainfranchisewiki", [candidate.slug for candidate in result.candidates])
    testcase.assertIn("Q21", result.anchor.traversal_path)


def _title_matrix_test(title):
    def test(self):
        http = OfflineWiki({title: "Q30"}, {"Q30": _entity(title, slug="offline-matrix-wiki")})
        result = discover({}, franchise_title=title, http=http)
        self.assertEqual(result.anchor.qid, "Q30")
        self.assertEqual(result.best().slug, "offline-matrix-wiki")
        self.assertTrue(http.calls)
    return test


for _index, _title in enumerate(SERIES_TITLES, start=1):
    _name = f"test_discovery_matrix_{_index:02d}"
    setattr(OfflineWikiTitleMatrixTests, _name, _title_matrix_test(_title))


class EpisodicTermbasePersistenceTests(unittest.TestCase):
    def _run_episode(self, manager, title, dialogue, base_path, api_mock):
        cache_module = types.ModuleType("fandom_glossary")
        cache_module._load_cache = lambda: {
            "test saga": {"terms": {"locations": ["Ocean Turtle", "Central Cathedral"]}}
        }
        cache_module._jikan_get_characters = lambda **kwargs: []
        with mock.patch.dict(sys.modules, {"fandom_glossary": cache_module}), \
             mock.patch.object(manager, "consolidate_termbase_files"), \
             mock.patch.object(manager, "_base_path", return_value=base_path), \
             mock.patch.object(manager, "_chars_path", return_value=base_path + ".chars"), \
             mock.patch.object(manager, "_make_keymanager", return_value=object()), \
             mock.patch.object(manager, "_call_api_with_keymanager", api_mock):
            return manager.pre_translate_terms(
                title, media_type="series", dialogue_lines=dialogue, verbose=False,
            )

    def test_episode_one_omits_unseen_future_location(self):
        from termbase import manager
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "test_saga_base.json")
            api = mock.Mock(return_value="")
            result = self._run_episode(manager, "Test Saga", ["An empty corridor."], base, api)
            self.assertNotIn("Ocean Turtle", result.get("locations", {}))
            api.assert_not_called()

    def test_explicit_empty_episode_does_not_translate_entire_glossary(self):
        from termbase import manager
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "test_saga_base.json")
            api = mock.Mock(return_value="")
            result = self._run_episode(manager, "Test Saga", [], base, api)
            api.assert_not_called()
            self.assertEqual(result.get("locations", {}), {})

    def test_episode_eight_translates_only_new_active_location(self):
        from termbase import manager
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "test_saga_base.json")
            api = mock.Mock(return_value="Ocean Turtle = Okyanus Kaplumbağası")
            result = self._run_episode(manager, "Test Saga", ["We reached Ocean Turtle."], base, api)
            self.assertEqual(api.call_count, 1)
            self.assertEqual(result["locations"]["Ocean Turtle"], "Okyanus Kaplumbağası")
            with open(base, encoding="utf-8") as saved_file:
                saved = json.load(saved_file)
            self.assertEqual(saved["terms"]["locations"]["Ocean Turtle"], "Okyanus Kaplumbağası")
            self.assertNotIn("Central Cathedral", saved["terms"]["locations"])

    def test_episode_nine_uses_persistent_cache_without_api_call(self):
        from termbase import manager
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "test_saga_base.json")
            first_api = mock.Mock(return_value="Ocean Turtle = Okyanus Kaplumbağası")
            self._run_episode(manager, "Test Saga", ["We reached Ocean Turtle."], base, first_api)
            second_api = mock.Mock(return_value="")
            result = self._run_episode(manager, "Test Saga", ["Ocean Turtle is safe."], base, second_api)
            second_api.assert_not_called()
            self.assertEqual(result["locations"]["Ocean Turtle"], "Okyanus Kaplumbağası")

    def test_same_episode_repeat_has_zero_new_term_calls(self):
        from termbase import manager
        with tempfile.TemporaryDirectory() as directory:
            base = os.path.join(directory, "test_saga_base.json")
            first_api = mock.Mock(return_value="Ocean Turtle = Okyanus Kaplumbağası")
            self._run_episode(manager, "Test Saga", ["We reached Ocean Turtle."], base, first_api)
            second_api = mock.Mock(return_value="")
            self._run_episode(manager, "Test Saga", ["Ocean Turtle is safe."], base, second_api)
            second_api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
