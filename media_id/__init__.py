"""Media ID package with lazy legacy imports and standalone hybrid contracts."""
from importlib import import_module

# The hybrid modules are standard-library only. Importing a parser submodule must
# not eagerly load the legacy HTTP/translation pipeline or its optional packages.
from .torrent_parser import (KNOWN_ALIAS_TITLES, ParsedMediaQuery, ParseTrace, folder_title,
                             parse_filename, parse_media_basename, parse_media_filename,
                             parse_media_query, parse_media_query_with_trace, parse_torrent_filename)
from .ai_normalizer import (AIRequest, NormalizationError, NormalizationResult, ProviderError,
                            build_prompt, normalize_filename, normalize_media_filename, normalize_media_query, normalization_scope,
                            parse_ai_response, resolve_provider, should_normalize, validate_ai_response, verify_ai_proposal)
from .verified_identity import (CatalogCharacter, CatalogGateway, CatalogRecord, CatalogVerification,
                                HybridMediaResolver, MediaSelectionCache, ResolutionDecision, VerifiedMediaIdentity,
                                build_verified_identity, collect_main_characters, decide_confirmation,
                                evaluate_identification_confidence, merge_catalog_records, needs_user_confirmation,
                                normalize_catalog_record, resolve_batch, resolve_media_identity, scope_key,
                                should_pause_and_ask, verify_catalog_candidate)

_LEGACY = {
    "parse_episode_info": "episode", "detect_media_type": "episode", "_clean_title": "episode",
    "extract_title_from_content": "episode", "_query_jikan": "apis", "_query_anilist": "apis",
    "_query_kitsu": "apis", "_query_tvmaze": "apis", "_query_tmdb": "apis",
    "_ai_get_api_key": "ai_tools", "_ai_query_direct": "ai_tools", "_ai_classify_media": "ai_tools",
    "_ai_identify_title": "ai_tools", "_ai_fill_gaps": "ai_tools", "fetch_media_metadata": "fetcher",
    "identify_from_file": "fetcher", "identify_from_manual": "fetcher", "_build_search_titles": "fetcher",
    "_log_metadata_summary": "fetcher", "score_subtitle_quality": "quality", "build_translation_context": "quality",
}
_CONSTANTS = ("CACHE_FILE", "CONFIG_FILE", "CACHE_TTL_DAYS", "REQUEST_TIMEOUT", "REQUEST_DELAY", "DEFAULT_SOURCE_CONFIG")
_MODULES = {"constants", "episode", "apis", "ai_tools", "fetcher", "quality", "matching", "extended_sources"}


def __getattr__(name):
    if name in _MODULES:
        return import_module(f"{__name__}.{name}")
    if name in _LEGACY:
        value = getattr(import_module(f"{__name__}.{_LEGACY[name]}"), name)
        globals()[name] = value
        return value
    if name in _CONSTANTS:
        value = getattr(import_module(f"{__name__}.constants"), name)
        globals()[name] = value
        return value
    raise AttributeError(name)


__all__ = [
    "KNOWN_ALIAS_TITLES", "ParsedMediaQuery", "ParseTrace", "folder_title", "parse_filename", "parse_media_basename",
    "parse_media_filename", "parse_media_query", "parse_media_query_with_trace", "parse_torrent_filename",
    "AIRequest", "NormalizationError", "NormalizationResult", "ProviderError", "build_prompt", "normalize_filename", "normalize_media_filename",
    "normalize_media_query", "normalization_scope", "parse_ai_response", "validate_ai_response", "resolve_provider", "should_normalize", "verify_ai_proposal",
    "CatalogCharacter", "CatalogGateway", "CatalogRecord", "CatalogVerification", "HybridMediaResolver", "MediaSelectionCache",
    "ResolutionDecision", "VerifiedMediaIdentity", "build_verified_identity", "collect_main_characters", "decide_confirmation",
    "evaluate_identification_confidence", "merge_catalog_records", "needs_user_confirmation", "normalize_catalog_record",
    "resolve_batch", "resolve_media_identity", "scope_key", "should_pause_and_ask", "verify_catalog_candidate",
    *_LEGACY, *_CONSTANTS,
]
