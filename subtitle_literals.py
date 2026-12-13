"""Narrow recognizers for source-authored literal wrappers around text.

These forms are not markup. Keep recognition deliberately strict so malformed
or ambiguous angle-bracket syntax continues to fail closed.
"""

import re


# Recognize time-arrow shapes broadly, including malformed punctuation/widths.
_TIMING_ARROW_LIKE = re.compile(
    r'(?<!\d)\d{1,3}(?::\d{1,3}){1,3}[,.:]\d{1,3}\s*-->'
)
_URL_LITERAL = re.compile(
    r"(?i)\b(?:https?://|www\.)[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?"
    r"(?::\d{1,5})?(?:/[^\s<>\"']*)?"
)

# Editorial/book references can be wrapped in angle brackets in subtitle text.
# Requiring an apostrophe in the title distinguishes this narrow citation form
# from ordinary HTML-like tags; the numeric chapter/verse remains local code.
_EDITORIAL_REFERENCE = re.compile(
    r"<(?P<title>[^<>]*[’'][^<>]*?) "
    r"(?P<reference>\d{1,3}:\d{1,3}(?:-\d{1,3})?)>"
)
_URL_TRAILING_PUNCTUATION = '.,;:!?)]}'


def has_timing_arrow_like(text: str) -> bool:
    """Detect even malformed time-arrow syntax so it cannot become dialogue."""
    return _TIMING_ARROW_LIKE.search(text) is not None


def match_url_literal(text: str, start: int = 0, end: int | None = None):
    """Return ``(url, end_offset)`` for an inline URL at *start*."""
    match = _URL_LITERAL.match(text, start, len(text) if end is None else end)
    if match is None:
        return None
    value = match.group()
    value = value.rstrip(_URL_TRAILING_PUNCTUATION)
    if not value:
        return None
    return value, start + len(value)


def match_editorial_reference(text: str, start: int = 0, end: int | None = None):
    """Return a strict editorial reference match at *start*, if present."""
    match = _EDITORIAL_REFERENCE.match(text, start, len(text) if end is None else end)
    if match is None or not match.group('title'):
        return None
    # Avoid treating punctuation-only / whitespace-only titles as translatable.
    if not any(char.isalpha() for char in match.group('title')):
        return None
    return match
