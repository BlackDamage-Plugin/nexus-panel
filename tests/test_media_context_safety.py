"""Offline regression coverage for cautious metadata matching and prompt hygiene."""
from unittest.mock import patch

from media_id.matching import metadata_matches_request, title_candidate_matches
from translator_pkg.subtitle_translator import (
    _additional_context_for_batch,
    _media_context_for_batch,
)


def test_title_match_rejects_shared_single_word_and_weak_overlap():
    assert not title_candidate_matches("Blue", {"title": "Blue Exorcist"})
    assert not title_candidate_matches("The Blue Exorcist", {"title": "Blue Period"})
    assert not title_candidate_matches("Blue Exor", {"title": "Blue Exorcist"})
    assert title_candidate_matches("進撃の巨人", {"title": "進撃の巨人"})
    assert title_candidate_matches(
        "Kimetsu no Yaiba", {"title": "Demon Slayer", "aliases": ["Kimetsu no Yaiba"]}
    )


def test_metadata_gate_checks_title_type_year_and_ai_provenance():
    result = {"title": "Demon Slayer", "aliases": ["Kimetsu no Yaiba"],
              "source": "Jikan/MAL", "type": "TV", "year": 2019}
    assert metadata_matches_request(result, "Kimetsu no Yaiba", "anime", 2019)
    assert not metadata_matches_request(result, "Kimetsu no Yaiba", "anime", 2002)
    assert not metadata_matches_request(result, "Kimetsu no Yaiba", "movie", 2019)
    assert not metadata_matches_request(
        {"title": "Kimetsu no Yaiba", "source": "TMDB", "type": "Movie"},
        "Kimetsu no Yaiba", "anime"
    )
    assert not metadata_matches_request(
        {"title": "Kimetsu no Yaiba", "source": "AI", "characters": ["Aqua"]},
        "Kimetsu no Yaiba", "anime"
    )


def test_manual_title_is_preserved_without_unverified_enrichment():
    from media_id import fetcher
    with patch.object(fetcher, "fetch_media_metadata", return_value=None) as lookup:
        result = fetcher.identify_from_manual(
            "  My   Series  ", media_type="series", season="2", episode="7",
            season_title="Second Season",
        )
    lookup.assert_called_once_with("My Series", translator=None, media_type="series", season=2)
    assert result["title"] == "My Series"
    assert result["manual_title"] == "My Series"
    assert result["season"] == 2 and result["episode"] == 7
    assert result["season_title"] == "Second Season"
    assert result["_skip_unverified_enrichment"] is True
    assert result["characters"] == []


def test_manual_anime_season_title_never_replaces_series_identity_query():
    from media_id import fetcher
    catalog_result = {"title": "Demon Slayer", "source": "Jikan/MAL", "type": "TV",
                      "genres": [], "characters": []}
    with patch.object(fetcher, "fetch_media_metadata", return_value=catalog_result) as lookup:
        result = fetcher.identify_from_manual(
            "Demon Slayer", media_type="anime", season=2,
            season_title="Entertainment District Arc"
        )
    lookup.assert_called_once_with("Demon Slayer", translator=None, media_type="anime", season=2)
    assert result["manual_title"] == "Demon Slayer"
    assert result["_skip_unverified_enrichment"] is False


def test_generic_season_label_does_not_replace_series_search_title():
    from media_id import fetcher
    with patch.object(fetcher, "fetch_media_metadata", return_value=None) as lookup:
        fetcher.identify_from_manual(
            "Demon Slayer", media_type="anime", season=2, season_title="Season 2"
        )
    lookup.assert_called_once_with("Demon Slayer", translator=None, media_type="anime", season=2)


def test_media_context_only_includes_batch_relevant_terms_and_no_synopsis():
    context = """=== MEDIA CONTEXT ===
TITLE: Example Series
GENRES: Action, Fantasy
CHARACTERS: Aqua Hoshino, Ruby Hoshino, Kana Arima
SYNOPSIS: This is a long sentence that should never be sent to every batch.
TRANSLATION NOTES:
- Known characters: Aqua Hoshino, Ruby Hoshino
===================================================
SERIES REFERENCE — Example Series
Translate all of the following terms into Turkish.
  Skills/Abilities: Star Eye, Ruby Beam, Aqua Splash
  Locations: Tokyo, Shibuya
==================================================="""
    compact = _media_context_for_batch(context, ["Aqua Hoshino saw Star Eye near Shibuya."])
    assert "Aqua Hoshino" in compact
    assert "Star Eye" in compact
    assert "Shibuya" in compact
    assert "Ruby Hoshino" not in compact
    assert "Ruby Beam" not in compact
    assert "Aqua Splash" not in compact
    assert "SYNOPSIS" not in compact
    assert "long sentence" not in compact
    assert len(compact) < len(context)


def test_no_empty_glossary_instruction_when_no_term_is_in_batch():
    context = "SERIES REFERENCE — Sample\nTranslate all listed terms.\n  Skills: Fireball"
    compact = _media_context_for_batch(context, ["Nothing relevant here."])
    assert "SERIES REFERENCE" not in compact
    assert "Translate all" not in compact


def test_additional_context_filters_idioms_and_legacy_full_termbase():
    context = """IDIOM CONTEXT (these expressions appear in this subtitle file):
- "break the ice" means: start a friendly conversation
- "kick the bucket" means: die
Translate these idioms by their MEANING — do NOT translate word by word.
─── ONAYLANMIŞ TERİMLER ───
Yetenekler: an irrelevant thousand-token list
─────────────────────────────────────────────────────────"""
    compact = _additional_context_for_batch(context, ["Let's break the ice."])
    assert "break the ice" in compact
    assert "kick the bucket" not in compact
    assert "irrelevant thousand-token list" not in compact
    assert "Translate these idioms" in compact


def test_episode_memory_requires_ordered_adjacent_episode_and_verified_key():
    import episode_context
    key = episode_context._make_key("Demon Slayer", season=2)
    entry = {"pairs": [("Goodbye", "Güle güle")], "episode": 4}
    with patch.object(episode_context, "_load", return_value={key: entry}):
        assert episode_context.load_episode_context("Demon Slayer", 2, 5) == entry["pairs"]
        assert episode_context.load_episode_context("Demon Slayer", 2, 8) == []
        assert episode_context.load_episode_context("Demon Slayer", 2, 3) == []
        assert episode_context.load_episode_context("Demon Slayer", 2, None) == []


def test_episode_memory_does_not_save_without_episode_number():
    import episode_context
    with patch.object(episode_context, "_load") as load, patch.object(episode_context, "_save") as save:
        episode_context.save_episode_context("Demon Slayer", [("Hi", "Selam")])
    load.assert_not_called()
    save.assert_not_called()


def test_termbase_batch_block_only_contains_matching_source_terms():
    from termbase.manager import build_termbase_batch_injection
    terms = {
        "skills": {"Star Eye": "Yıldız Gözü", "Ruby Beam": "Yakut Işını"},
        "locations": {"Shibuya": "Şibuya"},
        "characters": {"Aqua Hoshino": "Aqua Hoshino"},
    }
    block = build_termbase_batch_injection(terms, ["Star Eye appears near Shibuya."])
    assert "Star Eye → Yıldız Gözü" in block
    assert "Shibuya → Şibuya" in block
    assert "Ruby Beam" not in block
    assert "Aqua Hoshino" not in block
    assert not build_termbase_batch_injection(terms, ["Nothing relevant."])
