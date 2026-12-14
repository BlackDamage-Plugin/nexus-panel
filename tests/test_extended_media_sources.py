"""
Offline (mocked-HTTP) tests for media_id/extended_sources.py.

Every network call is intercepted via unittest.mock so the suite runs fully
offline. Coverage targets:

  * Data model + normalisation helpers
  * Each source's response parsing (Wikipedia, Wikidata, Bangumi, Shikimori,
    TVMaze, Jikan, AniList, OMDb, Trakt)
  * Parallel search, de-duplication / confidence boosting across sources
  * Reverse episode-title lookup (E21 - Beyond Time) + user-confirmation rule
  * Ambiguous / confident / unknown confidence evaluation
  * Timeout / 429 / broken-JSON resilience
  * enabled_sources filtering + frozen (read-only bundle) compatibility
"""
from __future__ import annotations

import os
import sys
import json
import contextlib
import tempfile
import importlib
import pathlib
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
EXT_PATH = HERE.parent / "media_id" / "extended_sources.py"

# Load the module standalone (do NOT trigger media_id/__init__.py, which pulls
# in the production pipeline). The module only depends on stdlib + requests.
# Register in sys.modules first so @dataclass can resolve the module.
_spec = importlib.util.spec_from_file_location("extended_sources_test_mod", EXT_PATH)
extended_sources = importlib.util.module_from_spec(_spec)
sys.modules["extended_sources_test_mod"] = extended_sources
_spec.loader.exec_module(extended_sources)


class FakeResp:
    """Minimal stand-in for a requests.Response."""

    def __init__(self, status=200, json_data=None, text=""):
        self.status_code = status
        self._json = json_data
        self.text = text

    def json(self):
        if self._json is None:
            raise ValueError("No JSON body")
        return self._json

    @property
    def ok(self):
        return self.status_code == 200


@contextlib.contextmanager
def mock_http(get_side_effect, post_side_effect=None):
    with mock.patch.object(
        extended_sources.requests, "get", side_effect=get_side_effect
    ) as g, mock.patch.object(
        extended_sources.requests,
        "post",
        side_effect=post_side_effect or (lambda *a, **k: FakeResp(404)),
    ) as p:
        yield g, p


SAO_WIKITEXT = """{{Episode list
| EpisodeNumber = 21
| Title = Beyond Time
| ShortSummary = Kirito faces the final boss.
}}
{{Episode list
| EpisodeNumber = 22
| Title = After the End
| ShortSummary = The world is restored.
}}"""


# ──────────────────────────────────────────────────────────────────────────
# Data model + helpers
# ──────────────────────────────────────────────────────────────────────────

class TestDataModelAndHelpers(unittest.TestCase):
    def test_dataclass_defaults(self):
        c = extended_sources.MediaCandidate()
        self.assertEqual(c.title, "")
        self.assertEqual(c.media_type, "unknown")
        self.assertEqual(c.confidence, 0.0)
        self.assertEqual(c.synonyms, [])
        self.assertEqual(c.external_ids, {})
        self.assertIsNone(c.matched_episode)

    def test_identity_key_normalizes(self):
        self.assertEqual(
            extended_sources._identity_key("Sword Art Online II!"),
            extended_sources._identity_key("sword  art  online  ii"),
        )
        self.assertNotEqual(
            extended_sources._identity_key("A"), extended_sources._identity_key("B")
        )

    def test_norm_media_type_known_and_unknown(self):
        self.assertEqual(extended_sources._norm_media_type("anime"), "anime")
        self.assertEqual(extended_sources._norm_media_type("kdrama"), "kdrama")
        self.assertEqual(extended_sources._norm_media_type("TV"), "unknown")
        self.assertEqual(extended_sources._norm_media_type("bogus"), "unknown")

    def test_looks_chinese(self):
        self.assertTrue(extended_sources._looks_chinese("一人之下"))
        self.assertFalse(extended_sources._looks_chinese("Cowboy Bebop"))

    def test_similarity(self):
        self.assertAlmostEqual(
            extended_sources._similarity("Beyond Time", "Beyond Time"), 1.0
        )
        self.assertLess(extended_sources._similarity("Apple", "Banana"), 0.5)

    def test_clamp(self):
        self.assertEqual(extended_sources._clamp(2.0), 1.0)
        self.assertEqual(extended_sources._clamp(-1.0), 0.0)
        self.assertEqual(extended_sources._clamp(0.5), 0.5)


# ──────────────────────────────────────────────────────────────────────────
# Wikipedia parsing
# ──────────────────────────────────────────────────────────────────────────

class TestWikipediaParsing(unittest.TestCase):
    def test_wiki_type_from_categories(self):
        self.assertEqual(
            extended_sources._wiki_type_from_categories(
                ["Category:Anime television series"]
            ),
            "anime",
        )
        self.assertEqual(
            extended_sources._wiki_type_from_categories(
                ["Category:South Korean television dramas"]
            ),
            "kdrama",
        )
        self.assertEqual(
            extended_sources._wiki_type_from_categories(["Category:2019 films"]),
            "movie",
        )
        self.assertEqual(
            extended_sources._wiki_type_from_categories(["Category:Other"]), "unknown"
        )

    def test_series_from_list_title(self):
        self.assertEqual(
            extended_sources._series_from_list_title(
                "List of Sword Art Online episodes"
            ),
            "Sword Art Online",
        )

    def test_parse_wikipedia_episode_list_match(self):
        ep = extended_sources._parse_wikipedia_episode_list(SAO_WIKITEXT, 21, "Beyond Time")
        self.assertIsNotNone(ep)
        self.assertEqual(ep["number"], 21)
        self.assertEqual(ep["title"], "Beyond Time")
        self.assertIn("Kirito", ep["synopsis"])

    def test_parse_wikipedia_episode_list_no_match(self):
        ep = extended_sources._parse_wikipedia_episode_list(SAO_WIKITEXT, 99, "Nope")
        self.assertIsNone(ep)

    def test_src_wikipedia_search_returns_candidate(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("list") == "search":
                return FakeResp(
                    200, {"query": {"search": [{"title": "Cowboy Bebop"}]}}
                )
            if "extracts" in (params.get("prop") or ""):
                return FakeResp(
                    200,
                    {
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "Cowboy Bebop",
                                    "extract": "A space western anime.",
                                    "categories": [
                                        {"title": "Category:Anime television series"}
                                    ],
                                    "pageprops": {"wikibase_item": "Q1"},
                                }
                            }
                        }
                    },
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.search_media_candidates(
                "Cowboy Bebop", enabled_sources={"wikipedia": True}
            )
        self.assertTrue(res)
        top = res[0]
        self.assertEqual(top.title, "Cowboy Bebop")
        self.assertEqual(top.media_type, "anime")
        self.assertIn("Wikipedia", top.source)


# ──────────────────────────────────────────────────────────────────────────
# Wikidata parsing
# ──────────────────────────────────────────────────────────────────────────

class TestWikidataParsing(unittest.TestCase):
    def test_wd_type_from_claims(self):
        claims = {
            "P31": [
                {"mainsnak": {"datavalue": {"value": {"id": "Q24862"}}}}
            ]
        }
        self.assertEqual(extended_sources._wd_type_from_claims(claims), "anime")
        self.assertEqual(extended_sources._wd_type_from_claims({}), "unknown")

    def test_wikidata_fetch_entity_parse(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("action") == "wbsearchentities":
                return FakeResp(200, {"search": [{"id": "Q1", "label": "Cowboy Bebop"}]})
            if params.get("action") == "wbgetentities":
                return FakeResp(
                    200,
                    {
                        "entities": {
                            "Q1": {
                                "labels": {
                                    "en": {"value": "Cowboy Bebop"},
                                    "ja": {"value": "カウボーイビバップ"},
                                },
                                "claims": {
                                    "P31": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {"value": {"id": "Q1107"}}
                                            }
                                        }
                                    ],
                                    "P345": [
                                        {"mainsnak": {"datavalue": {"value": "tt0112281"}}}
                                    ],
                                },
                            }
                        }
                    },
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.search_media_candidates(
                "Cowboy Bebop", enabled_sources={"wikidata": True}
            )
        self.assertTrue(res)
        top = res[0]
        self.assertEqual(top.title, "Cowboy Bebop")
        self.assertEqual(top.native_title, "カウボーイビバップ")
        self.assertEqual(top.external_ids.get("imdb"), "tt0112281")
        self.assertEqual(top.media_type, "anime")

    def test_wikidata_reverse_lookup(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("action") == "wbsearchentities":
                return FakeResp(200, {"search": [{"id": "Q999", "label": "Beyond Time"}]})
            if params.get("action") == "wbgetentities":
                ids = params.get("ids")
                if ids == "Q999":
                    return FakeResp(
                        200,
                        {
                            "entities": {
                                "Q999": {
                                    "labels": {"en": {"value": "Beyond Time"}},
                                    "claims": {
                                        "P361": [
                                            {
                                                "mainsnak": {
                                                    "datavalue": {
                                                        "value": {"id": "Q100"}
                                                    }
                                                }
                                            }
                                        ],
                                        "P1545": [
                                            {
                                                "mainsnak": {
                                                    "datavalue": {"value": "21"}
                                                }
                                            }
                                        ],
                                    },
                                }
                            }
                        },
                    )
                if ids == "Q100":
                    return FakeResp(
                        200,
                        {
                            "entities": {
                                "Q100": {
                                    "labels": {
                                        "en": {"value": "Sword Art Online II"},
                                        "ja": {"value": "ソードアート・オンライン II"},
                                    },
                                    "claims": {
                                        "P31": [
                                            {
                                                "mainsnak": {
                                                    "datavalue": {
                                                        "value": {"id": "Q24862"}
                                                    }
                                                }
                                            }
                                        ],
                                        "P345": [
                                            {
                                                "mainsnak": {
                                                    "datavalue": {"value": "tttt"}
                                                }
                                            }
                                        ],
                                    },
                                }
                            }
                        },
                    )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"wikidata": True}
            )
        self.assertTrue(res)
        top = res[0]
        self.assertEqual(top.title, "Sword Art Online II")
        self.assertIsNotNone(top.matched_episode)
        self.assertEqual(top.matched_episode["number"], 21)
        self.assertEqual(top.matched_episode["title"], "Beyond Time")


# ──────────────────────────────────────────────────────────────────────────
# Bangumi / Shikimori / TVMaze / Jikan / AniList parsing
# ──────────────────────────────────────────────────────────────────────────

class TestOtherSourcesParsing(unittest.TestCase):
    def test_bangumi_to_candidate(self):
        c = extended_sources._bgm_to_candidate(
            {
                "id": 123,
                "name": "COWBOY BEBOP",
                "name_cn": "星际牛仔",
                "summary": "Space western.",
                "air_date": "1998",
                "eps": 26,
                "images": {"large": "http://x/p.jpg"},
                "tags": [{"name": "action"}, {"name": "scifi"}],
            }
        )
        self.assertEqual(c.title, "COWBOY BEBOP")
        self.assertEqual(c.media_type, "donghua")  # Chinese name -> donghua
        self.assertEqual(c.external_ids.get("bgm"), "123")
        self.assertEqual(c.episode_count, 26)

    def test_bangumi_reverse_lookup(self):
        def se(url, **kw):
            if "search/subject" in url:
                return FakeResp(
                    200, {"list": [{"id": 7, "name": "Sword Art Online II"}]}
                )
            if "episodes" in url:
                return FakeResp(
                    200, [{"id": 1, "ep": 21, "name": "Beyond Time"}]
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"bangumi": True}
            )
        self.assertTrue(res)
        self.assertEqual(res[0].matched_episode["title"], "Beyond Time")

    def test_shikimori_to_candidate(self):
        c = extended_sources._shiki_to_candidate(
            {
                "id": 1,
                "name": "Sword Art Online II",
                "english": "Sword Art Online 2",
                "japanese": "ソードアート・オンライン II",
                "episodes": 25,
                "aired_on": "2014-07-05",
                "description": "Kirito returns.",
                "genres": [{"name": "Action"}],
                "image": {"original": "http://x/o.jpg"},
            }
        )
        self.assertEqual(c.media_type, "anime")
        self.assertEqual(c.year, 2014)
        self.assertEqual(c.external_ids.get("shikimori"), "1")
        self.assertIn("Action", c.genres)

    def test_shikimori_reverse_lookup(self):
        def se(url, **kw):
            if "episodes" in url:
                return FakeResp(200, [{"episode": 21, "name": "Beyond Time"}])
            if "/api/animes" in url:
                return FakeResp(200, [{"id": 3, "name": "Sword Art Online II"}])
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"shikimori": True}
            )
        self.assertTrue(res)
        self.assertEqual(res[0].matched_episode["title"], "Beyond Time")

    def test_tvmaze_to_candidate_series_and_kdrama(self):
        series = extended_sources._tvmaze_to_candidate(
            {"id": 1, "name": "Breaking Bad", "premiered": "2008", "genres": ["Drama"]}
        )
        self.assertEqual(series.media_type, "series")
        kdrama = extended_sources._tvmaze_to_candidate(
            {
                "id": 2,
                "name": "Squid Game",
                "premiered": "2021",
                "network": {"country": {"code": "KR"}},
            }
        )
        self.assertEqual(kdrama.media_type, "kdrama")

    def test_tvmaze_reverse_lookup(self):
        def se(url, **kw):
            if "search/shows" in url:
                return FakeResp(
                    200, [{"show": {"id": 9, "name": "Sword Art Online II"}}]
                )
            if "episodes" in url:
                return FakeResp(
                    200, [{"id": 1, "number": 21, "name": "Beyond Time"}]
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"tvmaze": True}
            )
        self.assertTrue(res)
        self.assertEqual(res[0].matched_episode["title"], "Beyond Time")

    def test_jikan_to_candidate(self):
        c = extended_sources._jikan_to_candidate(
            {
                "mal_id": 1,
                "title": "Cowboy Bebop",
                "title_english": "Cowboy Bebop",
                "title_japanese": "カウボーイビバップ",
                "titles": [{"title": "CBB"}],
                "episodes": 26,
                "aired": {"prop": {"from": {"year": 1998}}},
                "genres": [{"name": "Action"}],
            }
        )
        self.assertEqual(c.title, "Cowboy Bebop")
        self.assertEqual(c.external_ids.get("mal"), "1")
        self.assertEqual(c.year, 1998)

    def test_jikan_reverse_lookup(self):
        def se(url, **kw):
            if "/v4/anime?" in url:
                return FakeResp(
                    200,
                    {
                        "data": [
                            {
                                "mal_id": 123,
                                "title": "Sword Art Online II",
                                "episodes": 25,
                                "aired": {"prop": {"from": {"year": 2014}}},
                                "genres": [],
                            }
                        ]
                    },
                )
            if "/v4/anime/123/episodes" in url:
                return FakeResp(
                    200, {"data": [{"episode": 21, "title": "Beyond Time", "mal_id": 9}]}
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"jikan": True}
            )
        self.assertTrue(res)
        self.assertEqual(res[0].matched_episode["title"], "Beyond Time")

    def test_anilist_to_candidate(self):
        c = extended_sources._anilist_to_candidate(
            {
                "id": 1,
                "title": {"romaji": "Cowboy Bebop", "english": "Cowboy Bebop", "native": "カウボーイビバップ"},
                "synonyms": ["CBB"],
                "episodes": 26,
                "startDate": {"year": 1998},
                "genres": ["Action"],
            }
        )
        self.assertEqual(c.title, "Cowboy Bebop")
        self.assertEqual(c.external_ids.get("anilist"), "1")

    def test_anilist_reverse_returns_empty(self):
        # AniList public search has no episode titles -> candidate-aware
        # corroboration happens after another source identifies a series.
        res = extended_sources._anilist_reverse_lookup("Beyond Time", 21, 5.0)
        self.assertEqual(res, [])

    def test_anilist_corroborates_series_and_episode_number(self):
        wiki_match = extended_sources._make_candidate(
            title="Sword Art Online II",
            source="Wikipedia",
            confidence=0.7,
            matched_episode={"number": 21, "title": "Beyond Time", "synopsis": ""},
        )
        anilist_match = extended_sources._make_candidate(
            title="Sword Art Online II", source="AniList", episode_count=24,
            confidence=0.5,
        )
        with mock.patch.object(
            extended_sources, "_src_anilist", return_value=[anilist_match]
        ):
            verified = extended_sources._anilist_verify_episode_candidate(
                wiki_match, {"timeout": 1.0, "reverse": True}
            )
        self.assertIsNotNone(verified)
        self.assertEqual(verified.matched_episode["title"], "Beyond Time")
        self.assertTrue(any("anilist" in r for r in verified.match_reasons))


# ──────────────────────────────────────────────────────────────────────────
# Optional keyed sources (OMDb / Trakt)
# ──────────────────────────────────────────────────────────────────────────

class TestKeyedSources(unittest.TestCase):
    def test_omdb_skipped_without_key(self):
        res = extended_sources._src_omdb(
            "Inception", {"keys": {}, "timeout": 1.0}
        )
        self.assertEqual(res, [])

    def test_omdb_used_with_key(self):
        def se(url, **kw):
            return FakeResp(
                200,
                {
                    "Response": "True",
                    "Title": "Inception",
                    "Year": "2010",
                    "Type": "movie",
                    "Plot": "A dream heist.",
                    "Genre": "Action, Sci-Fi",
                    "imdbID": "tt1375666",
                },
            )

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            res = extended_sources._src_omdb(
                "Inception", {"keys": {"omdb_key": "K"}, "timeout": 1.0}
            )
        self.assertTrue(res)
        self.assertEqual(res[0].media_type, "movie")
        self.assertEqual(res[0].external_ids.get("imdb"), "tt1375666")

    def test_trakt_skipped_without_key(self):
        res = extended_sources._src_trakt(
            "Breaking Bad", {"keys": {}, "timeout": 1.0}
        )
        self.assertEqual(res, [])


# ──────────────────────────────────────────────────────────────────────────
# Search: parallelism, merging, limits, filtering
# ──────────────────────────────────────────────────────────────────────────

class TestSearchBehaviour(unittest.TestCase):
    def test_search_merges_duplicate_sources_and_boosts(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("list") == "search":
                return FakeResp(
                    200, {"query": {"search": [{"title": "Cowboy Bebop"}]}}
                )
            if "extracts" in (params.get("prop") or ""):
                return FakeResp(
                    200,
                    {
                        "query": {
                            "pages": {
                                "1": {
                                    "title": "Cowboy Bebop",
                                    "extract": "x",
                                    "categories": [
                                        {"title": "Category:Anime television series"}
                                    ],
                                    "pageprops": {},
                                }
                            }
                        }
                    },
                )
            if params.get("action") == "wbsearchentities":
                return FakeResp(200, {"search": [{"id": "Q1", "label": "Cowboy Bebop"}]})
            if params.get("action") == "wbgetentities":
                return FakeResp(
                    200,
                    {
                        "entities": {
                            "Q1": {
                                "labels": {"en": {"value": "Cowboy Bebop"}},
                                "claims": {
                                    "P31": [
                                        {
                                            "mainsnak": {
                                                "datavalue": {"value": {"id": "Q1107"}}
                                            }
                                        }
                                    ]
                                },
                            }
                        }
                    },
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.search_media_candidates(
                "Cowboy Bebop", enabled_sources={"wikipedia": True, "wikidata": True}
            )
        # Same series from two sources -> de-duplicated to ONE candidate.
        self.assertEqual(len(res), 1)
        top = res[0]
        self.assertEqual(top.title, "Cowboy Bebop")
        self.assertIn("Wikipedia", top.source)
        self.assertIn("Wikidata", top.source)
        # Confidence must be boosted above a single-source base (0.5 + title 0.12).
        self.assertGreater(top.confidence, 0.62)

    def test_search_parallel_and_sorted(self):
        def se(url, **kw):
            if "search/shows" in url:
                return FakeResp(
                    200,
                    [
                        {"show": {"id": 1, "name": "Alpha", "premiered": "2000"}},
                        {"show": {"id": 2, "name": "Beta", "premiered": "2001"}},
                    ],
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.search_media_candidates(
                "Alpha", enabled_sources={"tvmaze": True}
            )
        self.assertEqual(len(res), 2)
        confs = [c.confidence for c in res]
        self.assertEqual(confs, sorted(confs, reverse=True))

    def test_search_limit(self):
        def se(url, **kw):
            if "search/shows" in url:
                return FakeResp(
                    200,
                    [
                        {"show": {"id": i, "name": "Show%d" % i, "premiered": "2000"}}
                        for i in range(5)
                    ],
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.search_media_candidates(
                "Show", limit=1, enabled_sources={"tvmaze": True}
            )
        self.assertEqual(len(res), 1)

    def test_search_year_hint_scoring(self):
        c = extended_sources._make_candidate(
            title="X", year=2001, media_type="series", confidence=0.5
        )
        with_year = extended_sources._apply_scoring(
            c, "X", {"media_type": "unknown", "year_hint": 2001, "timeout": 5}
        )
        c2 = extended_sources._make_candidate(
            title="X", year=2001, media_type="series", confidence=0.5
        )
        without_year = extended_sources._apply_scoring(
            c2, "X", {"media_type": "unknown", "year_hint": None, "timeout": 5}
        )
        self.assertGreater(with_year.confidence, without_year.confidence)
        self.assertIn("year match", with_year.match_reasons)

    def test_search_media_type_scoring(self):
        c = extended_sources._make_candidate(
            title="X", media_type="anime", confidence=0.5
        )
        scored = extended_sources._apply_scoring(
            c, "X", {"media_type": "anime", "year_hint": None, "timeout": 5}
        )
        self.assertIn("media type match", scored.match_reasons)

    def test_enabled_sources_disables_others(self):
        others = [
            (n, fn) for (n, fn) in extended_sources._SOURCE_REGISTRY if n != "wikipedia"
        ]
        patchers = []
        mocks = []
        for _n, fn in others:
            p = mock.patch.object(extended_sources, fn.__name__, return_value=[])
            m = p.start()
            patchers.append(p)
            mocks.append((_n, m))
        try:
            def se(url, **kw):
                params = kw.get("params") or {}
                if params.get("list") == "search":
                    return FakeResp(200, {"query": {"search": [{"title": "Cowboy Bebop"}]}})
                if "extracts" in (params.get("prop") or ""):
                    return FakeResp(
                        200,
                        {
                            "query": {
                                "pages": {
                                    "1": {
                                        "title": "Cowboy Bebop",
                                        "extract": "x",
                                        "categories": [
                                            {"title": "Category:Anime television series"}
                                        ],
                                        "pageprops": {},
                                    }
                                }
                            }
                        },
                    )
                return FakeResp(404)

            enabled = {
                "wikipedia": True,
                "wikidata": False,
                "bangumi": False,
                "shikimori": False,
                "tvmaze": False,
                "jikan": False,
                "anilist": False,
                "omdb": False,
                "trakt": False,
            }
            with mock.patch.object(extended_sources.requests, "get", side_effect=se):
                res = extended_sources.search_media_candidates(
                    "Cowboy Bebop", enabled_sources=enabled
                )
            self.assertTrue(any(c.source == "Wikipedia" for c in res))
            for _n, m in mocks:
                m.assert_not_called()
        finally:
            for p in patchers:
                p.stop()

    def test_active_sources_config(self):
        active = extended_sources._active_sources(
            {"wikipedia": True, "omdb": True, "bangumi": False}
        )
        names = [n for n, _ in active]
        self.assertEqual(names, ["wikipedia", "omdb"])
        self.assertEqual(extended_sources._active_sources({}), [])
        self.assertIn("anilist", [n for n, _ in extended_sources._active_sources(None)])

    def test_explicit_wikipedia_only_never_posts_to_anilist(self):
        with mock.patch.object(extended_sources.requests, "get", return_value=FakeResp(404)):
            with mock.patch.object(extended_sources.requests, "post") as post:
                extended_sources.search_media_candidates(
                    "Anything", enabled_sources={"wikipedia": True}, timeout=0.2
                )
        post.assert_not_called()


# ──────────────────────────────────────────────────────────────────────────
# Reverse episode-title lookup + user-confirmation rule
# ──────────────────────────────────────────────────────────────────────────

class TestReverseAndConfidence(unittest.TestCase):
    def test_wikipedia_reverse_uses_two_queries_and_filters_podcasts(self):
        queries = []

        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("list") == "search":
                queries.append(params.get("srsearch"))
                return FakeResp(200, {"query": {"search": [
                    {"title": "List of Radiolab episodes"},
                    {"title": "List of Sword Art Online II episodes"},
                ]}})
            if "revisions" in (params.get("prop") or ""):
                title = params.get("titles", "")
                category = (
                    "Category:Podcasts" if "Radiolab" in title
                    else "Category:Anime television series"
                )
                return FakeResp(200, {"query": {"pages": {"1": {
                    "title": title,
                    "revisions": [{"slots": {"main": {"*": SAO_WIKITEXT}}}],
                    "categories": [{"title": category}],
                }}}})
            return FakeResp(404)

        with mock_http(se):
            result = extended_sources._wiki_reverse_lookup("Beyond Time", 21, 1.0)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].title, "Sword Art Online II")
        self.assertTrue(any('"Beyond Time" "List of" episodes' == q for q in queries))
        self.assertTrue(any('"Beyond Time" episode 21' == q for q in queries))

    def test_find_series_by_episode_title_beyond_time(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("list") == "search":
                return FakeResp(
                    200,
                    {
                        "query": {
                            "search": [
                                {"title": "List of Sword Art Online episodes"}
                            ]
                        }
                    },
                )
            if "revisions" in (params.get("prop") or ""):
                return FakeResp(
                    200,
                    {
                        "query": {
                            "pages": {
                                "5": {
                                    "revisions": [
                                        {"slots": {"main": {"*": SAO_WIKITEXT}}}
                                    ]
                                }
                            }
                        }
                    },
                )
            return FakeResp(404)

        with mock_http(se):
            res = extended_sources.find_series_by_episode_title(
                21, "Beyond Time", enabled_sources={"wikipedia": True}
            )
        self.assertTrue(res)
        top = res[0]
        self.assertEqual(top.title, "Sword Art Online")
        self.assertIsNotNone(top.matched_episode)
        self.assertEqual(top.matched_episode["number"], 21)
        self.assertEqual(top.matched_episode["title"], "Beyond Time")

    def test_reverse_needs_user_confirmation_no_series_name(self):
        cand = extended_sources.MediaCandidate(
            title="Sword Art Online",
            media_type="anime",
            confidence=0.70,
            matched_episode={"number": 21, "title": "Beyond Time", "synopsis": ""},
        )
        evaluation = extended_sources.evaluate_identification_confidence(
            [cand], {"has_series_name": False}
        )
        self.assertTrue(evaluation["needs_user_confirmation"])
        self.assertEqual(evaluation["status"], "ambiguous")
        self.assertTrue(evaluation["suggested_questions"])

    def test_ambiguous_two_close_candidates(self):
        a = extended_sources.MediaCandidate(title="A", confidence=0.80)
        b = extended_sources.MediaCandidate(title="B", confidence=0.78)
        evaluation = extended_sources.evaluate_identification_confidence(
            [a, b], {"has_series_name": True}
        )
        self.assertEqual(evaluation["status"], "ambiguous")
        self.assertTrue(evaluation["needs_user_confirmation"])
        self.assertIn("çok yakın", evaluation["reason"])

    def test_confident_single_candidate(self):
        a = extended_sources.MediaCandidate(title="A", confidence=0.92)
        evaluation = extended_sources.evaluate_identification_confidence(
            [a], {"has_series_name": True}
        )
        self.assertEqual(evaluation["status"], "confident")
        self.assertFalse(evaluation["needs_user_confirmation"])
        self.assertAlmostEqual(evaluation["top_confidence"], 0.92)

    def test_evaluate_empty_is_unknown(self):
        evaluation = extended_sources.evaluate_identification_confidence([], {})
        self.assertEqual(evaluation["status"], "unknown")
        self.assertFalse(evaluation["needs_user_confirmation"])


# ──────────────────────────────────────────────────────────────────────────
# Resilience: timeout / 429 / broken JSON
# ──────────────────────────────────────────────────────────────────────────

class TestResilience(unittest.TestCase):
    def setUp(self):
        # AniList uses POST; keep every resilience test fully offline even if
        # source filtering or implementation details change.
        self.post_patcher = mock.patch.object(
            extended_sources.requests, "post", return_value=FakeResp(404)
        )
        self.post_mock = self.post_patcher.start()

    def tearDown(self):
        self.post_patcher.stop()

    def test_http_request_receives_bounded_timeout(self):
        with mock.patch.object(
            extended_sources.requests, "get", return_value=FakeResp(404)
        ) as get:
            extended_sources._request_json("https://example.invalid", timeout=0.17)
        self.assertAlmostEqual(get.call_args.kwargs["timeout"], 0.17, places=2)

    def test_parallel_wait_has_total_timeout(self):
        import time

        def slow_source(query, opts):
            time.sleep(0.25)
            return []

        started = time.monotonic()
        result = extended_sources._run_parallel(
            [("slow", slow_source)], "x", {"timeout": 0.04}
        )
        elapsed = time.monotonic() - started
        self.assertEqual(result, [])
        self.assertLess(elapsed, 0.16)

    def test_timeout_graceful(self):
        def se(url, **kw):
            raise extended_sources.requests.exceptions.Timeout("timed out")

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            res = extended_sources.search_media_candidates(
                "Anything", enabled_sources={"wikipedia": True}
            )
        self.assertEqual(res, [])

    def test_429_graceful(self):
        def se(url, **kw):
            return FakeResp(429)

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            res = extended_sources.search_media_candidates(
                "Anything", enabled_sources={"wikipedia": True}
            )
        self.assertEqual(res, [])

    def test_broken_json_graceful(self):
        def se(url, **kw):
            return FakeResp(200, json_data=None)  # .json() raises ValueError

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            res = extended_sources.search_media_candidates(
                "Anything", enabled_sources={"wikipedia": True}
            )
        self.assertEqual(res, [])

    def test_all_sources_fail_returns_empty(self):
        def se(url, **kw):
            return FakeResp(404)

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            res = extended_sources.search_media_candidates(
                "Anything",
                enabled_sources={
                    "wikipedia": True,
                    "wikidata": True,
                    "tvmaze": True,
                },
            )
        self.assertEqual(res, [])


# ──────────────────────────────────────────────────────────────────────────
# Filename parsing + end-to-end integration
# ──────────────────────────────────────────────────────────────────────────

class TestFilenameParsing(unittest.TestCase):
    def test_episode_only(self):
        info = extended_sources.parse_media_filename("E21 - Beyond Time.mkv")
        self.assertEqual(info["episode"], 21)
        self.assertEqual(info["episode_title"], "Beyond Time")
        self.assertFalse(info["has_series_name"])
        self.assertEqual(info["query"], "")

    def test_episode_with_series(self):
        info = extended_sources.parse_media_filename(
            "Sword Art Online II - E21 - Beyond Time.mkv"
        )
        self.assertEqual(info["episode"], 21)
        self.assertEqual(info["episode_title"], "Beyond Time")
        self.assertEqual(info["query"], "Sword Art Online II")
        self.assertTrue(info["has_series_name"])

    def test_season_episode(self):
        info = extended_sources.parse_media_filename("Breaking.Bad.S04E11.mkv")
        self.assertEqual(info["season"], 4)
        self.assertEqual(info["episode"], 11)
        self.assertEqual(info["query"], "Breaking Bad")

    def test_year_hint(self):
        info = extended_sources.parse_media_filename("Suzume.2022.mkv")
        self.assertEqual(info["year_hint"], 2022)
        self.assertEqual(info["query"], "Suzume")

    def test_legacy_adapter_uses_hybrid_bracket_and_technical_rules(self):
        info = extended_sources.parse_media_filename("[KTKJ][Akikan][01][CH][2473CA0E].ass")
        self.assertEqual(info["query"], "Akikan")
        self.assertEqual(info["title"], "Akikan")
        self.assertEqual(info["episode"], 1)
        self.assertTrue(info["has_series_name"])
        self.assertFalse(info["needs_user_confirmation"])
        for raw in ("[X264]", "HEVC", "1080p", "BDRip", "track3_eng", "dubbed", "69.ger.ass"):
            with self.subTest(raw=raw):
                info = extended_sources.parse_media_filename(raw)
                self.assertEqual(info["query"], "")
                self.assertFalse(info["has_series_name"])
                self.assertTrue(info["needs_user_confirmation"])
                self.assertTrue(extended_sources.evaluate_identification_confidence([], info)["needs_user_confirmation"])
        with mock.patch.object(extended_sources, "search_media_candidates") as search:
            out = extended_sources.identify_media_from_filename("track3_eng")
        search.assert_not_called()
        self.assertTrue(out["evaluation"]["needs_user_confirmation"])

    def test_identify_from_filename_e21(self):
        def se(url, **kw):
            params = kw.get("params") or {}
            if params.get("list") == "search":
                return FakeResp(
                    200,
                    {
                        "query": {
                            "search": [
                                {"title": "List of Sword Art Online episodes"}
                            ]
                        }
                    },
                )
            if "revisions" in (params.get("prop") or ""):
                return FakeResp(
                    200,
                    {
                        "query": {
                            "pages": {
                                "5": {
                                    "revisions": [
                                        {"slots": {"main": {"*": SAO_WIKITEXT}}}
                                    ]
                                }
                            }
                        }
                    },
                )
            return FakeResp(404)

        with mock.patch.object(extended_sources.requests, "get", side_effect=se):
            out = extended_sources.identify_media_from_filename(
                "E21 - Beyond Time.mkv", enabled_sources={"wikipedia": True}
            )
        self.assertFalse(out["parsed"]["has_series_name"])
        self.assertTrue(out["evaluation"]["needs_user_confirmation"])
        self.assertTrue(out["candidates"])


# ──────────────────────────────────────────────────────────────────────────
# De-duplication primitives + frozen/read-only compatibility
# ──────────────────────────────────────────────────────────────────────────

class TestMergeAndFrozen(unittest.TestCase):
    def test_match_episode_list(self):
        items = [
            {"ep": 20, "name": "Before"},
            {"ep": 21, "name": "Beyond Time"},
        ]
        m = extended_sources._match_episode_list(
            items, 21, "Beyond Time", numkey="ep", titlekey="name"
        )
        self.assertEqual(m["number"], 21)
        self.assertEqual(m["title"], "Beyond Time")

    def test_candidates_linked_by_title(self):
        a = extended_sources._make_candidate(title="Cowboy Bebop")
        b = extended_sources._make_candidate(title="Cowboy Bebop")
        self.assertTrue(extended_sources._candidates_linked(a, b))

    def test_candidates_linked_by_external_id(self):
        a = extended_sources._make_candidate(title="X", external_ids={"mal": "1"})
        b = extended_sources._make_candidate(title="Y", external_ids={"mal": "1"})
        self.assertTrue(extended_sources._candidates_linked(a, b))

    def test_merge_candidates_dedup_boost(self):
        a = extended_sources._make_candidate(
            title="Sword Art Online",
            source="Wikipedia",
            confidence=0.6,
            matched_episode={"number": 21, "title": "Beyond Time", "synopsis": "x"},
        )
        b = extended_sources._make_candidate(
            title="Sword Art Online",
            source="TVMaze",
            confidence=0.55,
            matched_episode={"number": 21, "title": "Beyond Time", "synopsis": "x"},
        )
        merged = extended_sources._merge_candidates([a, b])
        self.assertEqual(len(merged), 1)
        self.assertIn("Wikipedia", merged[0].source)
        self.assertIn("TVMaze", merged[0].source)
        self.assertGreater(merged[0].confidence, 0.6)
        self.assertIsNotNone(merged[0].matched_episode)

    def test_cache_uses_user_root_not_bundle(self):
        extended_sources._DISK_CACHE_ENABLED = True
        tmp = tempfile.mkdtemp()
        try:
            with mock.patch(
                "nexus_paths.user_root", return_value=pathlib.Path(tmp)
            ):
                extended_sources._cache_set("k", [{"title": "x"}])
                d = extended_sources._ensure_cache_dir()
                self.assertIsNotNone(d)
                self.assertTrue(str(d).startswith(tmp))
                self.assertEqual(
                    extended_sources._cache_get("k"), [{"title": "x"}]
                )
        finally:
            extended_sources._DISK_CACHE_ENABLED = False

    def test_module_imports_cleanly_when_frozen(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(
                os.environ, {"NEXUS_USER_DIR": tmp}, clear=False
            ), mock.patch.object(sys, "frozen", True, create=True):
                spec = importlib.util.spec_from_file_location(
                    "extended_sources_frozen", EXT_PATH
                )
                mod = importlib.util.module_from_spec(spec)
                sys.modules["extended_sources_frozen"] = mod
                spec.loader.exec_module(mod)
                self.assertTrue(hasattr(mod, "search_media_candidates"))
                self.assertTrue(hasattr(mod, "MediaCandidate"))
                self.assertTrue(hasattr(mod, "find_series_by_episode_title"))


if __name__ == "__main__":
    unittest.main()
