"""Offline contract and resilience tests for the isolated lore-source module."""
from __future__ import annotations

import json
import time
import unittest
from unittest.mock import Mock, patch

from glossary.extended_lore_sources import (
    SelectableContextBundle,
    SelectableContextItem,
    _anilist_collect,
    _category_for_page,
    _jikan_collect,
    _mediawiki_source,
    _merge_items,
    _page_is_noise,
    _stable_id,
    _wikipedia_collect,
    _wiki_endpoints,
    build_selectable_context_bundle,
    clean_wiki_text,
)


def response(data=None, status=200, json_error=None):
    result = Mock()
    result.status_code = status
    if json_error:
        result.json.side_effect = json_error
    else:
        result.json.return_value = data
    return result


def wikipedia_response(*, title="Example", extract="A short synopsis.", lang="tr", tr_title="Örnek"):
    return {"query": {"pages": {"1": {
        "pageid": 1, "title": title, "extract": extract,
        "categories": [{"title": "Category:Anime characters"}],
        "langlinks": [{"lang": lang, "title": tr_title, "*": tr_title}],
    }}}}


class ExtendedLoreSourcesTests(unittest.TestCase):
    # Text cleanup and candidate filtering
    def test_clean_html_tags(self):
        self.assertEqual(clean_wiki_text("<b>Ren</b> &amp; <i>Yui</i>"), "Ren & Yui")

    def test_clean_wiki_links_uses_display_text(self):
        self.assertEqual(clean_wiki_text("[[Secret Name|Shown Name]]"), "Shown Name")

    def test_clean_nested_templates(self):
        self.assertEqual(clean_wiki_text("Before {{outer|{{inner|x}}}} After"), "Before After")

    def test_clean_references_and_citation_markers(self):
        self.assertEqual(clean_wiki_text("Text<ref>Book</ref>[2] end"), "Text end")

    def test_clean_external_link_label(self):
        self.assertEqual(clean_wiki_text("[https://example.test Official site]"), "Official site")

    def test_clean_truncates_to_requested_limit(self):
        self.assertEqual(len(clean_wiki_text("a" * 80, limit=17)), 17)

    def test_noise_filter_rejects_category_prefix(self):
        self.assertTrue(_page_is_noise("Category:Characters"))

    def test_noise_filter_rejects_list_gallery_merchandise(self):
        for title in ("List of characters", "Gallery", "Merchandise", "File:Poster.jpg"):
            with self.subTest(title=title):
                self.assertTrue(_page_is_noise(title))

    def test_noise_filter_keeps_real_character_page(self):
        self.assertFalse(_page_is_noise("Mikasa Ackerman"))

    # Source identification and format-specific categorization
    def test_wikigg_slug_detection_from_title(self):
        endpoints = _wiki_endpoints("wiki_gg", "Frieren: Beyond Journey's End", None)
        self.assertEqual(endpoints[0], "https://frieren-beyond-journey-s-end.wiki.gg/api.php")

    def test_sequel_suffix_peeling_probes_original_and_base_slug_forms(self):
        endpoints = _wiki_endpoints("fandom", "Sword Art Online II", None)
        self.assertEqual(endpoints[:4], [
            "https://sword-art-online-ii.fandom.com/api.php",
            "https://swordartonlineii.fandom.com/api.php",
            "https://sword-art-online.fandom.com/api.php",
            "https://swordartonline.fandom.com/api.php",
        ])

    def test_season_part_final_and_colon_subtitles_are_peeled(self):
        for title, expected in (("Series Season 2", "series"), ("Series S2", "series"),
                                ("Series Part 2", "series"), ("Series Final Season", "series"),
                                ("Series: Alicization", "series")):
            with self.subTest(title=title):
                endpoints = _wiki_endpoints("wiki_gg", title, None)
                self.assertIn(f"https://{expected}.wiki.gg/api.php", endpoints)

    def test_wikipedia_noise_filters_year_lists_games_and_platform_lists(self):
        from glossary.extended_lore_sources import _wikipedia_noise_title
        for title in ("2014'te video oyunları", "PlayStation 2 oyunları listesi (A-K)",
                      "Listesi of anime episodes"):
            with self.subTest(title=title):
                self.assertTrue(_wikipedia_noise_title(title))

    def test_wikipedia_noise_filters_voice_actor_biography_categories(self):
        from glossary.extended_lore_sources import _wikipedia_noise_categories
        self.assertTrue(_wikipedia_noise_categories(["Japanese voice actors", "People born in 1990"]))
        self.assertFalse(_wikipedia_noise_categories(["Anime characters", "Japanese animated series"]))

    def test_wikigg_accepts_external_slug_url(self):
        endpoints = _wiki_endpoints("wiki_gg", "Unrelated", {"wiki_gg": "https://frieren.wiki.gg/wiki/Main_Page"})
        self.assertEqual(endpoints[0], "https://frieren.wiki.gg/api.php")

    def test_miraheze_slug_detection_and_deduplication(self):
        endpoints = _wiki_endpoints("miraheze", "My Series", {"miraheze_slug": "my-series"})
        self.assertEqual(endpoints[0], "https://my-series.miraheze.org/w/api.php")
        self.assertEqual(len(endpoints), 2)

    def test_fandom_slug_detection_from_external_host(self):
        endpoints = _wiki_endpoints("fandom", "X", {"fandom": "https://series.fandom.com/wiki/X"})
        self.assertEqual(endpoints[0], "https://series.fandom.com/api.php")

    def test_external_url_is_limited_to_known_wiki_host(self):
        endpoints = _wiki_endpoints("wiki_gg", "Series", {"wiki_gg": "https://attacker.invalid/"})
        self.assertNotIn("https://attacker.invalid/api.php", endpoints)

    def test_page_category_character(self):
        self.assertEqual(_category_for_page("Rin", ["Category:Characters"], "A student."), "character")

    def test_page_category_location(self):
        self.assertEqual(_category_for_page("Academy", ["Category:Locations"], ""), "location")

    def test_page_category_faction(self):
        self.assertEqual(_category_for_page("Black Bulls", ["Category:Organizations"], ""), "faction")

    def test_page_category_technique(self):
        self.assertEqual(_category_for_page("Spirit Gun", ["Category:Techniques"], ""), "term")

    def test_page_category_requested_episode(self):
        self.assertEqual(_category_for_page("Episode 7", [], "A story", 7), "episode_note")

    # MediaWiki, Wikipedia, AniList, and Jikan adapters
    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikigg_mediawiki_search_and_extract(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Mira"}, {"title": "Category:Characters"}]}}),
            response({"query": {"pages": {"1": {"title": "Mira", "extract": "A pilot.",
                                                   "categories": [{"title": "Characters"}]}}}}),
        ]
        items, synopsis = _mediawiki_source("wiki_gg", "Series", {"wiki_gg_slug": "series"}, None, 1.0)
        self.assertEqual(synopsis, "")
        self.assertEqual([i.source_name for i in items], ["Mira"])
        self.assertEqual(items[0].category, "character")
        self.assertEqual(items[0].source, "wiki.gg")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_mediawiki_parse_extracts_character_section_entries(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Series"}]}}),
            response({"query": {"pages": {"1": {"title": "Series", "extract": "Series overview.",
                                                   "categories": []}}}}),
            response({"parse": {"text": {"*": "<h2><span>Characters</span></h2><ul><li>Mina — pilot</li></ul>"}}}),
        ]
        items, _ = _mediawiki_source("wiki_gg", "Series", {"wiki_gg_slug": "series"}, None, .5)
        mina = next(item for item in items if item.source_name == "Mina")
        self.assertEqual(mina.category, "character")
        self.assertEqual(mina.description, "pilot")
        self.assertEqual(get.call_args_list[-1].kwargs["params"]["action"], "parse")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_miraheze_retries_slug_candidate_after_404(self, get):
        get.side_effect = [response(status=404),
                           response({"query": {"search": []}}),
                           response(status=404)]
        items, synopsis = _mediawiki_source("miraheze", "A-B", None, None, 1.0)
        self.assertEqual(items, [])
        self.assertEqual(synopsis, "")
        self.assertGreaterEqual(get.call_count, 2)

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_en_extract_has_tr_interwiki_title(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Example"}]}}),
            response(wikipedia_response(title="Example", tr_title="Örnek")),
        ]
        items, synopsis = _wikipedia_collect("en", "Example", None, None, 1.0)
        self.assertEqual(items[0].suggested_tr, "Örnek")
        self.assertEqual(items[0].source, "wikipedia_en")
        self.assertEqual(synopsis, "A short synopsis.")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_collector_drops_year_lists_and_voice_actor_bios(self, get):
        get.side_effect = [
            response({"query": {"search": [
                {"title": "2014'te video oyunları"},
                {"title": "PlayStation 2 oyunları listesi (A-K)"},
                {"title": "Haruka Tomatsu"},
            ]}}),
            response({"query": {"pages": {"4": {"title": "Haruka Tomatsu",
                "extract": "Japanese voice actress.",
                "categories": [{"title": "Japanese voice actresses"},
                              {"title": "People born in 1990"}], "langlinks": []}}}}),
        ]
        items, _ = _wikipedia_collect("en", "Sword Art Online II", None, None, .5)
        self.assertEqual(items, [])
        # The two list results never make it into the page-detail query.
        queried_titles = get.call_args_list[1].kwargs["params"]["titles"]
        self.assertEqual(queried_titles, "Haruka Tomatsu")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_tr_article_returns_tr_name_and_summary(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Example"}]}}),
            response({"query": {"pages": {"1": {"title": "Example", "extract": "English lead.",
                "categories": [{"title": "Anime characters"}],
                "langlinks": [{"lang": "tr", "title": "Örnek", "*": "Örnek"}]}}}}),
            response({"query": {"pages": {"2": {"title": "Örnek", "extract": "Türkçe özet.",
                "categories": [{"title": "Anime characters"}]}}}}),
        ]
        items, synopsis = _wikipedia_collect("tr", "Example", 1, 2, 1.0)
        self.assertEqual(items[0].source_name, "Example")
        self.assertEqual(items[0].suggested_tr, "Örnek")
        self.assertEqual(items[0].description, "Türkçe özet.")
        self.assertEqual([call.args[0] for call in get.call_args_list[:3]], [
            "https://en.wikipedia.org/w/api.php", "https://en.wikipedia.org/w/api.php",
            "https://tr.wikipedia.org/w/api.php"])
        self.assertEqual(get.call_args_list[0].kwargs["params"]["list"], "search")
        self.assertNotIn("list", get.call_args_list[2].kwargs["params"])
        self.assertEqual(synopsis, "")

    @patch("glossary.extended_lore_sources.requests.post")
    def test_anilist_parses_name_native_gender_role_description_and_voice(self, post):
        post.return_value = response({"data": {"Media": {"characters": {"edges": [{
            "role": "MAIN", "voiceActors": [{"name": {"full": "Voice Actor"}}],
            "node": {"name": {"full": "Astra", "native": "アストラ"},
                "gender": "Female", "description": "Pilot {{spoiler|leader}}."}
        }]}}}})
        items, _ = _anilist_collect("Star Story", 1.0)
        self.assertEqual(len(items), 1)
        self.assertIn("page: 1, perPage: 25", post.call_args.kwargs["json"]["query"])
        self.assertIn("voiceActors(language: JAPANESE)", post.call_args.kwargs["json"]["query"])
        self.assertEqual(post.call_args.kwargs["headers"]["Content-Type"], "application/json")
        self.assertEqual(post.call_args.kwargs["headers"]["Accept"], "application/json")
        self.assertEqual(items[0].source_name, "Astra")
        self.assertEqual(items[0].native_name, "アストラ")
        self.assertEqual(items[0].gender, "female")
        self.assertEqual(items[0].role, "main")
        self.assertIn("Voice Actor", items[0].description)
        self.assertNotIn("{{", items[0].description)

    @patch("glossary.extended_lore_sources.requests.post")
    def test_anilist_external_id_uses_id_lookup_in_graphql(self, post):
        post.return_value = response({"data": {"Media": None}})
        _anilist_collect("Star Story", 1.0, {"anilist_id": 1234})
        variables = post.call_args.kwargs["json"]["variables"]
        self.assertEqual(variables, {"id": 1234, "search": None})

    @patch("glossary.extended_lore_sources.requests.post")
    def test_anilist_empty_data_is_safe(self, post):
        post.return_value = response({"data": {"Media": None}})
        self.assertEqual(_anilist_collect("Unknown", 1.0), ([], ""))

    @patch("glossary.extended_lore_sources.requests.get")
    def test_jikan_search_characters_and_episode_synopsis(self, get):
        get.side_effect = [
            response({"data": [{"mal_id": 77}]}),
            response({"data": [{"role": "Main", "character": {"name": "Mina", "name_kanji": "美奈",
                    "about": "Pilot.", "gender": "Female"}, "voice_actors": []}]}),
            response({"data": {"synopsis": "Mina discovers the bridge."}}),
        ]
        items, synopsis = _jikan_collect("Sky Tale", None, 3, 1.0)
        self.assertEqual(items[0].source_name, "Mina")
        self.assertEqual(items[0].native_name, "美奈")
        self.assertEqual(items[0].gender, "female")
        self.assertEqual(items[0].role, "main")
        self.assertEqual(synopsis, "Mina discovers the bridge.")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_jikan_external_id_skips_search(self, get):
        get.side_effect = [
            response({"data": []}),
            response({"data": {"synopsis": "Episode summary."}}),
        ]
        items, synopsis = _jikan_collect("Sky Tale", {"mal_id": 8}, 2, 1.0)
        self.assertEqual(get.call_args_list[0].args[0], "https://api.jikan.moe/v4/anime/8/characters")
        self.assertEqual(synopsis, "Episode summary.")

    def test_gender_role_normalization(self):
        self.assertEqual(SelectableContextItem("x", "character", "X", gender="Female").gender, "female")
        self.assertEqual(SelectableContextItem("y", "character", "Y", role="MAIN").role, "main")
        self.assertEqual(SelectableContextItem("z", "character", "Z", gender="unspecified").gender, "unknown")

    def test_deterministic_item_id(self):
        self.assertEqual(_stable_id("character", "Mina"), _stable_id("character", "Mina"))
        self.assertNotEqual(_stable_id("character", "Mina"), _stable_id("term", "Mina"))

    def test_non_latin_names_have_distinct_deterministic_ids(self):
        self.assertNotEqual(_stable_id("character", "アストラ"), _stable_id("character", "ミナ"))
        self.assertEqual(_stable_id("character", "アストラ"), _stable_id("character", "アストラ"))

    # Merge behavior, selectable output, and serialization
    def test_non_latin_name_mentioned_in_synopsis_is_default_selected(self):
        from glossary.extended_lore_sources import _episode_relevance
        item = SelectableContextItem("jp", "character", "Kirito", native_name="キリト", role="supporting")
        _episode_relevance([item], "キリトは仲間を助ける。", 21)
        self.assertTrue(item.selected_by_default)

    def test_merge_same_character_from_anilist_and_wikipedia_tr(self):
        records = [
            SelectableContextItem("a", "character", "Mina", native_name="美奈", gender="female",
                                  role="main", source="anilist", confidence=.94),
            SelectableContextItem("b", "character", "Mina", suggested_tr="Mina Türkçe",
                                  description="Pilot character", source="wikipedia_en", confidence=.81),
            SelectableContextItem("c", "character", "Mina Türkçe", source="wikipedia_tr", confidence=.75),
        ]
        merged = _merge_items(records)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].gender, "female")
        self.assertEqual(merged[0].role, "main")
        self.assertEqual(merged[0].suggested_tr, "Mina Türkçe")

    def test_bundle_json_round_trip(self):
        original = SelectableContextBundle("Series", 1, 2, "anime", ["anilist"], "Synopsis", [
            SelectableContextItem("c1", "character", "Mina", gender="female", role="main",
                                  selected_by_default=True, confidence=.9)], ["a warning"])
        restored = SelectableContextBundle.from_dict(json.loads(json.dumps(original.to_dict(), ensure_ascii=False)))
        self.assertEqual(restored.to_dict(), original.to_dict())

    def test_render_uses_selected_ids_when_explicit(self):
        items = [SelectableContextItem("a", "character", "A", selected_by_default=True),
                 SelectableContextItem("b", "term", "B", selected_by_default=False)]
        bundle = SelectableContextBundle("Series", items=items)
        rendered = bundle.render_prompt_context({"b"})
        self.assertIn("B", rendered)
        self.assertNotIn("A", rendered)

    def test_render_defaults_to_selected_by_default(self):
        items = [SelectableContextItem("a", "character", "A", selected_by_default=True),
                 SelectableContextItem("b", "term", "B", selected_by_default=False)]
        rendered = SelectableContextBundle("Series", items=items).render_prompt_context()
        self.assertIn("A", rendered)
        self.assertNotIn("B", rendered)

    def test_render_prompt_has_hard_character_budget(self):
        bundle = SelectableContextBundle("Series", episode_synopsis="S" * 400,
            items=[SelectableContextItem(str(i), "character", f"Name {i}", description="D" * 150,
                                         selected_by_default=True) for i in range(20)])
        self.assertLessEqual(len(bundle.render_prompt_context(max_chars=180)), 180)

    def test_render_zero_budget_is_empty(self):
        self.assertEqual(SelectableContextBundle("Series").render_prompt_context(max_chars=0), "")

    def test_explicit_selection_can_exclude_episode_synopsis(self):
        note = SelectableContextItem("episode", "episode_note", "Episode 2",
                                     description="Do not include.", selected_by_default=True)
        bundle = SelectableContextBundle("Series", episode_synopsis="Do not include.", items=[note])
        rendered = bundle.render_prompt_context(set())
        self.assertNotIn("Do not include", rendered)

    @patch("glossary.extended_lore_sources.requests.get")
    @patch("glossary.extended_lore_sources.requests.post")
    def test_build_merges_anilist_and_wikipedia_and_prioritizes_episode_names(self, post, get):
        post.return_value = response({"data": {"Media": {"characters": {"edges": [
            {"role": "MAIN", "node": {"name": {"full": "Mina", "native": "美奈"},
             "gender": "Female", "description": "Pilot", "voiceActors": []}},
            {"role": "SUPPORTING", "node": {"name": {"full": "Ryo", "native": "リョウ"},
             "gender": "Male", "description": "Engineer", "voiceActors": []}},
        ]}}}})

        def get_for_url(url, **kwargs):
            if url == "https://en.wikipedia.org/w/api.php":
                if kwargs["params"].get("list") == "search":
                    return response({"query": {"search": [{"title": "Series"}]}})
                return response({"query": {"pages": {"1": {"title": "Series",
                    "extract": "Episode 4 follows Ryo and Mina.", "categories": [],
                    "langlinks": [{"lang": "tr", "*": "Dizi"}]}}}})
            raise AssertionError(url)
        get.side_effect = get_for_url
        bundle = build_selectable_context_bundle("Series", episode=4,
            enabled_sources={"anilist": True, "wikipedia_en": True}, timeout=.2)
        names = {i.source_name: i for i in bundle.items}
        self.assertIn("Mina", names)
        self.assertEqual(names["Mina"].gender, "female")
        self.assertEqual(names["Mina"].native_name, "美奈")
        self.assertIn("Ryo", names)
        self.assertTrue(names["Ryo"].selected_by_default)
        self.assertIn("anilist", bundle.sources_used)
        self.assertIn("wikipedia_en", bundle.sources_used)

    @patch("glossary.extended_lore_sources.requests.get")
    def test_build_disabled_sources_makes_no_requests(self, get):
        bundle = build_selectable_context_bundle("Series", enabled_sources={})
        get.assert_not_called()
        self.assertEqual(bundle.items, [])

    @patch("glossary.extended_lore_sources._wikipedia_collect")
    def test_requested_timeout_is_clamped_to_five_point_five_seconds(self, collect):
        collect.return_value = ([], "")
        build_selectable_context_bundle("Series", enabled_sources={"wikipedia_en": True}, timeout=20)
        self.assertEqual(collect.call_args.args[-1], 5.5)

    @patch("glossary.extended_lore_sources._wikipedia_collect")
    def test_slow_source_does_not_block_bundle_past_aggregate_timeout(self, collect):
        def slow_source(*args):
            time.sleep(.7)
            return [], ""
        collect.side_effect = slow_source
        start = time.monotonic()
        bundle = build_selectable_context_bundle("Series", enabled_sources={"wikipedia_en": True},
                                                  timeout=.1)
        elapsed = time.monotonic() - start
        self.assertLess(elapsed, .6)
        self.assertTrue(any("timeout" in note for note in bundle.warnings))

    @patch("glossary.extended_lore_sources.requests.get")
    def test_timeout_becomes_warning_and_does_not_raise(self, get):
        import requests
        get.side_effect = requests.Timeout("offline")
        bundle = build_selectable_context_bundle("Series", enabled_sources={"wikipedia_en": True}, timeout=.01)
        self.assertTrue(any("timeout" in warning for warning in bundle.warnings))

    @patch("glossary.extended_lore_sources.requests.get")
    def test_http_429_becomes_warning(self, get):
        get.return_value = response(status=429)
        bundle = build_selectable_context_bundle("Series", enabled_sources={"wikipedia_en": True})
        self.assertTrue(any("429" in warning for warning in bundle.warnings))

    @patch("glossary.extended_lore_sources.requests.get")
    def test_malformed_json_becomes_warning(self, get):
        get.return_value = response(json_error=ValueError("bad json"))
        bundle = build_selectable_context_bundle("Series", enabled_sources={"wikipedia_tr": True})
        self.assertTrue(bundle.warnings)
        self.assertTrue(all("skipped" in warning for warning in bundle.warnings))

    @patch("glossary.extended_lore_sources.requests.get")
    @patch("glossary.extended_lore_sources.requests.post")
    def test_source_failure_does_not_drop_successful_sources(self, post, get):
        post.return_value = response({"data": {"Media": {"characters": {"edges": [
            {"role": "MAIN", "node": {"name": {"full": "Nora", "native": "ノラ"},
             "gender": "Female", "description": "Hero", "voiceActors": []}}
        ]}}}})
        get.side_effect = RuntimeError("unexpected network error")
        bundle = build_selectable_context_bundle("Series", enabled_sources={
            "anilist": True, "wikipedia_en": True})
        self.assertEqual([i.source_name for i in bundle.items], ["Nora"])
        self.assertTrue(bundle.warnings)

    @patch("glossary.extended_lore_sources.requests.get")
    def test_non_200_403_becomes_short_source_warning(self, get):
        get.return_value = response(status=403)
        bundle = build_selectable_context_bundle("Series", enabled_sources={"wikipedia_en": True})
        self.assertTrue(any("forbidden (403)" in x for x in bundle.warnings))

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_parse_extracts_character_section_items(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Series"}]}}),
            response({"query": {"pages": {"1": {"title": "Series", "extract": "Overview.",
                "categories": [], "langlinks": []}}}}),
            response({"parse": {"text": "<h2><span>Characters</span></h2><ul><li>Mina — pilot</li></ul>"}}),
        ]
        items, _ = _wikipedia_collect("en", "Series", None, None, .5)
        mina = next(item for item in items if item.source_name == "Mina")
        self.assertEqual(mina.category, "character")
        self.assertEqual(mina.description, "pilot")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_episode_title_provides_matching_episode_synopsis(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Episode 2"}]}}),
            response({"query": {"pages": {"2": {"title": "Episode 2",
                "extract": "Episode 2: The team reaches the city.",
                "categories": [{"title": "Episodes"}], "langlinks": []}}}}),
        ]
        items, synopsis = _wikipedia_collect("en", "Series", 1, 2, .5)
        self.assertEqual(synopsis, "Episode 2: The team reaches the city.")
        self.assertEqual(items[0].category, "episode_note")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_does_not_mistake_other_episode_for_requested_one(self, get):
        get.side_effect = [
            response({"query": {"search": [{"title": "Episode 3"}]}}),
            response({"query": {"pages": {"3": {"title": "Episode 3",
                "extract": "The team reaches the city.", "categories": [], "langlinks": []}}}}),
        ]
        items, synopsis = _wikipedia_collect("en", "Series", 1, 2, .5)
        self.assertEqual(synopsis, "")
        self.assertNotEqual(items[0].category, "episode_note")

    @patch("glossary.extended_lore_sources.requests.get")
    def test_wikipedia_no_results_is_empty_and_safe(self, get):
        get.return_value = response({"query": {"search": []}})
        items, synopsis = _wikipedia_collect("en", "No Match", None, None, .5)
        self.assertEqual(items, [])
        self.assertEqual(synopsis, "")

    def test_empty_title_returns_warning_without_network(self):
        with patch("glossary.extended_lore_sources.requests.get") as get:
            bundle = build_selectable_context_bundle("   ")
            get.assert_not_called()
        self.assertTrue(bundle.warnings)


if __name__ == "__main__":
    unittest.main()
