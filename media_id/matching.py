"""Conservative validation for externally-resolved media metadata.

Search APIs rank candidates; ranking is not identity. This module deliberately
prefers returning no metadata over injecting context from a different title.
"""
import re
import unicodedata

_STOPWORDS = frozenset({"the", "a", "an", "of", "and", "or", "to", "in", "on", "no", "for"})


def _title_forms(value):
    if not isinstance(value, str) or not value.strip():
        return set(), ""
    value = unicodedata.normalize("NFKD", value).casefold()
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    # Unicode-aware tokenization preserves Japanese, Cyrillic, Arabic, etc.;
    # ASCII-only normalization would reject legitimate manually entered titles.
    words = re.findall(r"[^\W_]+", value, flags=re.UNICODE)
    meaningful = {word for word in words if word not in _STOPWORDS and len(word) > 1}
    return meaningful, " ".join(words)


def title_candidate_matches(query, metadata):
    """Require a strong title/alias match; never accept a search rank alone."""
    q_words, q_phrase = _title_forms(query)
    if not q_phrase:
        return False
    aliases = [metadata.get("title"), metadata.get("title_jp")]
    for field in ("aliases", "synonyms"):
        values = metadata.get(field) or []
        if isinstance(values, str):
            values = [values]
        if isinstance(values, (list, tuple, set)):
            aliases.extend(values)
    aliases = [alias for alias in aliases if isinstance(alias, str) and alias.strip()]
    if not aliases:
        return False

    for alias in aliases:
        c_words, c_phrase = _title_forms(alias)
        if not c_phrase:
            continue
        if q_phrase == c_phrase:
            return True
        if len(q_words) >= 2 and f" {q_phrase} " in f" {c_phrase} ":
            return True
        if len(c_words) >= 2 and f" {c_phrase} " in f" {q_phrase} ":
            return True
        if not q_words or not c_words:
            continue
        overlap = len(q_words & c_words)
        # Single-word searches are too ambiguous unless the full normalized
        # title is identical/contained (handled above). Multiword titles need
        # at least two independent matching words and >= 60% coverage.
        if len(q_words) >= 2 and overlap >= 2 and overlap / len(q_words) >= 0.60:
            return True
    return False


def metadata_matches_request(metadata, query, media_type="unknown", year_hint=None):
    """Validate title plus available type/year evidence before using a result."""
    if not isinstance(metadata, dict) or not title_candidate_matches(query, metadata):
        return False

    source = str(metadata.get("source") or "").casefold()
    kind = str(metadata.get("resolved_media_type") or metadata.get("type") or "").casefold()
    requested = (media_type or "unknown").casefold()
    # Language-model guesses can help form a search query, but are not a verified source.
    if source == "ai":
        return False
    if requested == "anime":
        if not any(tag in source for tag in ("jikan", "mal", "anilist", "kitsu", "anidb", "offline")):
            return False
    elif requested == "series":
        if "tvmaze" not in source and not ("tmdb" in source and kind in {"tv", "series", "tv series", "tvseries"}):
            return False
    elif requested == "movie":
        if not ("tmdb" in source and kind in {"movie", "film"}):
            return False

    if year_hint:
        try:
            actual_year = int(str(metadata.get("year", ""))[:4])
            if abs(actual_year - int(year_hint)) > 1:
                return False
        except (TypeError, ValueError):
            # Missing year is not evidence against a candidate.
            pass
    return True
