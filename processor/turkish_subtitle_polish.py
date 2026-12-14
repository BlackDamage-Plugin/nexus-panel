"""Offline Turkish subtitle wrapping, CPS and untranslated/mixed-line detection.

All helpers are standard-library only. ASS override blocks are treated as opaque
spans: they are never rewritten, counted, or forwarded as dialogue text.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from functools import lru_cache
from typing import Any

DEFAULT_MAX_LINE_CHARS = 42
DEFAULT_MAX_LINES = 2

_CONJUNCTIONS = frozenset({"ama", "fakat", "çünkü", "ancak", "ve", "diye", "sonra"})
_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
_LINE_ESCAPE_RE = re.compile(r"\\[Nn]")
_TURKISH_CHARS = re.compile(r"[çğıöşüÇĞİÖŞÜ]")


def _fold(value: Any) -> str:
    return (unicodedata.normalize("NFKC", str(value or "")).casefold()
            .replace("\u0307", "").replace("’", "'").replace("‘", "'"))


def _ass_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    depth = 0
    start = -1
    for index, char in enumerate(text):
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth:
            depth -= 1
            if depth == 0 and start >= 0:
                spans.append((start, index + 1))
                start = -1
    return spans


def strip_ass_tags(text: Any) -> str:
    """Remove balanced ASS blocks without modifying the original text object."""
    if text is None:
        return ""
    value = str(text)
    spans = _ass_spans(value)
    if not spans:
        return value
    pieces = []
    cursor = 0
    for start, end in spans:
        pieces.append(value[cursor:start])
        cursor = end
    pieces.append(value[cursor:])
    return "".join(pieces)


def visible_text(text: Any, *, line_break: str = " ") -> str:
    """Visible ASS text; line controls become a separator by default."""
    value = strip_ass_tags(text)
    value = _LINE_ESCAPE_RE.sub(line_break, value)
    value = value.replace("\\h", " ").replace("\r\n", line_break).replace("\n", line_break).replace("\r", line_break)
    return value


def _split_existing_lines(text: str) -> tuple[list[str], list[str]]:
    spans = _ass_spans(text)
    protected = {index for start, end in spans for index in range(start, end)}
    parts: list[str] = []
    separators: list[str] = []
    start = 0
    index = 0
    while index < len(text):
        if index in protected:
            index += 1
            continue
        separator = ""
        if text.startswith("\\N", index) or text.startswith("\\n", index):
            separator = text[index:index + 2]
        elif text.startswith("\r\n", index):
            separator = "\r\n"
        elif text[index] in "\r\n":
            separator = text[index]
        if separator:
            parts.append(text[start:index])
            separators.append(separator)
            index += len(separator)
            start = index
        else:
            index += 1
    parts.append(text[start:])
    return parts, separators


def _visible_units(text: str) -> tuple[str, list[tuple[int, int, str]]]:
    spans = _ass_spans(text)
    protected = {start: end for start, end in spans}
    chars: list[str] = []
    units: list[tuple[int, int, str]] = []
    index = 0
    while index < len(text):
        if index in protected:
            index = protected[index]
            continue
        if text.startswith("\\h", index):
            chars.append(" ")
            units.append((index, index + 2, "hardspace"))
            index += 2
            continue
        chars.append(text[index])
        units.append((index, index + 1, "space" if text[index].isspace() else "char"))
        index += 1
    return "".join(chars), units


def _word_count(text: str) -> int:
    return len(re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text, re.UNICODE))


def _boundary_kind(visible: str, start: int, end: int) -> int:
    left = visible[:start].rstrip()
    left = left.rstrip("\"'”’»)]}")
    if left and left[-1] in ".,;:!?…—–-":
        return 0
    next_word = re.match(r"[^\W\d_]+", visible[end:].lstrip(), re.UNICODE)
    if next_word and _fold(next_word.group(0)) in _CONJUNCTIONS:
        return 1
    previous_word = re.search(r"[^\W\d_]+$", left, re.UNICODE)
    if previous_word and _fold(previous_word.group(0)) in _CONJUNCTIONS:
        return 2
    return 3


def _best_breaks(visible: str, max_chars: int, max_lines: int,
                 unbreakable: set[int] | None = None) -> list[tuple[int, int]]:
    stripped = visible.strip()
    if len(stripped) <= max_chars or max_lines <= 1:
        return []
    unbreakable = unbreakable or set()
    boundaries = []
    for match in re.finditer(r"\s+", visible):
        if match.start() == 0 or match.end() == len(visible):
            continue
        if any(index in unbreakable for index in range(match.start(), match.end())):
            continue
        if not visible[:match.start()].strip() or not visible[match.end():].strip():
            continue
        boundaries.append((match.start(), match.end(), _boundary_kind(visible, match.start(), match.end())))
    if not boundaries:
        return []
    max_lines = min(max_lines, len(boundaries) + 1)
    total_words = _word_count(stripped)
    desired = min(max_lines, max(2, math.ceil(len(stripped) / max_chars)))
    target = len(stripped) / desired

    @lru_cache(maxsize=None)
    def solve(start: int, first: int, remaining: int):
        segment = visible[start:].strip()
        length = len(segment)
        orphan = 1 if total_words > 1 and _word_count(segment) == 1 else 0
        final = (max(0, length - max_chars), orphan, 1, 0, abs(length - target), ())
        if remaining <= 1:
            return final
        best = final
        for index in range(first, len(boundaries)):
            left_end, right_start, kind = boundaries[index]
            if left_end <= start:
                continue
            left = visible[start:left_end].strip()
            if not left:
                continue
            tail = solve(right_start, index + 1, remaining - 1)
            left_len = len(left)
            left_orphan = 1 if total_words > 1 and _word_count(left) == 1 else 0
            candidate = (max(0, left_len - max_chars) + tail[0], left_orphan + tail[1], 1 + tail[2],
                         kind + tail[3], abs(left_len - target) + tail[4], (index,) + tail[5])
            if candidate < best:
                best = candidate
        return best

    chosen = solve(0, 0, max_lines)[5]
    return [(boundaries[index][0], boundaries[index][1]) for index in chosen]


def _apply_breaks(text: str, breaks: list[tuple[int, int]]) -> str:
    if not breaks:
        return text
    _, units = _visible_units(text)
    inserts: dict[int, str] = {}
    deletes: set[int] = set()
    for start, end in breaks:
        whitespace = units[start:end]
        if not whitespace:
            continue
        # Keep tags exactly; remove only ordinary whitespace at the break.
        for raw_start, raw_end, kind in whitespace:
            if kind == "space":
                deletes.update(range(raw_start, raw_end))
        insertion = whitespace[-1][1]
        inserts[insertion] = r"\N"
    output: list[str] = []
    for index, char in enumerate(text):
        if index in inserts:
            output.append(inserts[index])
        if index not in deletes:
            output.append(char)
    if len(text) in inserts:
        output.append(inserts[len(text)])
    return "".join(output)


def smart_wrap_turkish_ass(text: Any, max_line_chars: int = DEFAULT_MAX_LINE_CHARS,
                           max_lines: int = DEFAULT_MAX_LINES) -> str:
    """Wrap visible Turkish text at natural boundaries without touching ASS tags.

    Existing hard/soft line breaks are preserved. If a word alone exceeds the
    limit, it is never split; if the text cannot fit in ``max_lines``, the best
    possible layout is returned rather than adding an extra line.
    """
    if text is None:
        return ""
    raw = str(text)
    try:
        max_chars = int(max_line_chars)
    except (TypeError, ValueError):
        max_chars = DEFAULT_MAX_LINE_CHARS
    try:
        line_limit = int(max_lines)
    except (TypeError, ValueError):
        line_limit = DEFAULT_MAX_LINES
    if max_chars <= 0 or line_limit <= 1:
        return raw
    parts, separators = _split_existing_lines(raw)
    available = line_limit - len(parts)
    if available <= 0:
        return raw
    wrapped: list[str] = []
    for index, part in enumerate(parts):
        visible, units = _visible_units(part)
        if available <= 0 or len(visible.strip()) <= max_chars:
            wrapped.append(part)
            continue
        unbreakable = {index for index, (_, _, kind) in enumerate(units) if kind == "hardspace"}
        breaks = _best_breaks(visible, max_chars, available + 1, unbreakable)
        if breaks:
            part = _apply_breaks(part, breaks)
            available -= len(breaks)
        wrapped.append(part)
    output: list[str] = []
    for index, part in enumerate(wrapped):
        output.append(part)
        if index < len(separators):
            output.append(separators[index])
    return "".join(output)


class CPSResult(float):
    """Float-compatible CPS value with status and mapping/tuple access."""

    def __new__(cls, value: float, status: str, characters: int, duration_sec: float):
        obj = float.__new__(cls, value)
        obj.status = status
        obj.characters = characters
        obj.duration_sec = duration_sec
        return obj

    @property
    def cps(self) -> float:
        return float(self)

    @property
    def value(self) -> float:
        return float(self)

    @property
    def label(self) -> str:
        return self.status

    @property
    def level(self) -> str:
        return self.status

    @property
    def band(self) -> str:
        return self.status

    @property
    def rate(self) -> float:
        return float(self)

    def as_dict(self) -> dict[str, Any]:
        return {"cps": float(self), "status": self.status, "characters": self.characters, "duration_sec": self.duration_sec}

    def keys(self):
        return self.as_dict().keys()

    def items(self):
        return self.as_dict().items()

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, TypeError):
            return default

    def __contains__(self, key):
        try:
            self[key]
            return True
        except (KeyError, TypeError):
            return key == self.status or key == float(self)

    def __getitem__(self, key):
        if isinstance(key, int):
            return (float(self), self.status)[key]
        if key in {"value", "cps", "rate"}:
            return float(self)
        if key in {"status", "label", "level", "band", "category"}:
            return self.status
        if key in {"characters", "chars", "visible_chars", "visible_characters"}:
            return self.characters
        if key in {"duration", "duration_sec"}:
            return self.duration_sec
        raise KeyError(key)

    def __iter__(self):
        return iter((float(self), self.status))

    def __eq__(self, other):
        if isinstance(other, Mapping):
            return all(self.get(key) == value for key, value in other.items())
        if isinstance(other, tuple):
            return (float(self), self.status) == other
        if isinstance(other, str):
            return self.status == other
        return float.__eq__(self, other)

    __hash__ = float.__hash__

    def __repr__(self):
        return f"CPSResult(cps={float(self)!r}, status={self.status!r})"


def classify_cps(value: float) -> str:
    if value <= 20:
        return "ok"
    if value <= 25:
        return "fast"
    return "too_fast"


def visible_char_count(text: Any) -> int:
    value = visible_text(text, line_break="")
    return len(value.strip())


def compute_cps(text: Any, duration_sec: float) -> CPSResult:
    """Compute visible characters per second; invalid/nonpositive time yields 0.

    The float-compatible result exposes ``status``/``band``: ``ok`` at or below
    20, ``fast`` above 20 through 25, and ``too_fast`` above 25.
    """
    try:
        duration = float(duration_sec)
    except (TypeError, ValueError):
        duration = 0.0
    if not math.isfinite(duration) or duration <= 0:
        duration = 0.0
    characters = visible_char_count(text)
    value = characters / duration if duration else 0.0
    return CPSResult(value, classify_cps(value), characters, duration)


_INTERJECTIONS = frozenset({
    "hey", "ok", "okay", "ah", "oh", "wow", "hmm", "hm", "uh", "um", "aha", "eh", "ha",
    "haha", "huh", "oops", "ouch", "ugh", "shh", "psst", "yo", "yep", "yeah",
})
_HONORIFICS = frozenset({"san", "kun", "chan", "sama", "senpai", "sensei"})
_HONORIFIC_RE = re.compile(
    r"(?<!\w)[^\W\d_]+(?:[ \t]*[-‐‑–][ \t]*|\s+)(?:san|kun|chan|sama|senpai|sensei)(?!\w)", re.I | re.UNICODE
)
_STRONG_ENGLISH = frozenset({
    "i", "you", "your", "yours", "he", "she", "it", "we", "they", "me", "him", "them", "my", "our", "their",
    "the", "and", "or", "but", "because", "if", "when", "while", "that", "this", "these", "those", "to", "of",
    "for", "from", "with", "without", "into", "onto", "by", "over", "under", "out", "up", "down", "about",
    "before", "after", "then", "than", "so", "very", "just", "really", "only", "also", "still", "even",
    "is", "are", "was", "were", "been", "being", "am", "does", "did", "don't", "doesn't", "didn't", "can't",
    "won't", "would", "could", "should", "will", "must", "have", "has", "had", "hello", "hi", "goodbye", "bye",
    "please", "sorry", "thanks", "thank", "help", "stop", "wait", "come", "get", "know", "think", "want", "need",
    "see", "look", "tell", "said", "make", "take", "give", "find", "leave", "stay", "put", "run", "open", "close",
    "start", "finish", "love", "hate", "friend", "friends", "home", "world", "time", "today", "tomorrow", "yesterday",
    "now", "here", "there", "where", "why", "how", "what", "who", "again", "never", "always", "nothing", "everything",
    "someone", "anyone", "everyone", "something", "anything", "right", "wrong", "good", "bad", "happy", "sad", "sure",
    "afraid", "dead", "alive", "protect", "save", "kill", "die", "fight", "attack", "enemy", "danger", "safe", "ready",
    "welcome", "understand", "believe", "remember", "forget", "listen", "watch", "speak", "talk", "answer",
    "go", "away", "hurry", "move", "hold", "let", "let's", "i'm", "i've", "i'll", "i'd", "you're", "you've",
    "you'll", "you'd", "we're", "we've", "we'll", "they're", "they've", "it's", "that's", "there's", "here's",
    "he's", "she's", "isn't", "aren't", "wasn't", "weren't", "haven't", "hasn't", "hadn't", "couldn't", "wouldn't",
    "shouldn't", "english", "morning", "night", "afternoon", "evening", "happened", "happen", "going", "coming",
    "back", "inside", "outside", "behind", "front", "near", "far", "each", "other", "another", "any", "some",
    "more", "less", "much", "many", "few", "all", "none", "one", "two", "three", "first", "last", "new", "old",
    "yes", "no", "may", "might", "shall", "can", "do", "done", "got", "gets", "taking",
})
_TURKISH_WORDS = frozenset({
    "bir", "bu", "şu", "o", "ve", "ile", "için", "değil", "mi", "mı", "mu", "mü", "ama", "fakat", "çünkü",
    "ancak", "diye", "sonra", "ben", "benim", "sen", "siz", "beni", "seni", "sana", "size", "burada", "orada",
    "şimdi", "nasıl", "neden", "ne", "yok", "var", "evet", "hayır", "lütfen", "teşekkür", "merhaba", "geldi",
    "gitti", "yap", "yapma", "yapıyor", "olacak", "olabilir", "biliyorum", "bilmiyorum", "değilim", "değiliz",
    "kadar", "daha", "çok", "az", "yine", "hemen", "artık", "zaten", "sadece", "gerçekten", "tamam", "olur", "olmaz",
    "bunu", "şunu", "onu", "bana", "ona", "onun", "biz", "bizim", "bizi", "bizde", "buraya", "oraya", "şuraya",
    "de", "da", "ki", "ya", "ise", "veya", "hem", "her", "on", "can", "dur", "gel", "git", "bak", "bekle",
    "al", "ver", "ol", "oldu", "geldim", "geldin", "geldiniz", "gittim", "gittin", "gittiniz", "yaptim", "yaptım",
})
_LOANWORDS = frozenset({
    "test", "cool", "game", "level", "boss", "power", "energy", "team", "phone", "video", "online", "offline",
    "email", "internet", "wifi", "server", "client", "system", "mission", "mode", "check", "radio", "film", "show",
    "party", "club", "bar", "bank", "park", "market", "computer", "laptop", "app", "code", "signal", "plan",
    "program", "project", "hero", "super", "magic", "battle", "anime", "manga", "ninja", "samurai", "sensei",
    "android", "robot", "drone", "download", "upload", "stream", "streaming", "live", "bonus", "rank", "score",
    "problem", "normal", "final", "ideal", "metal", "model", "motor", "pilot", "alarm", "format", "modern",
})
_AMBIGUOUS_TURKISH = frozenset({"a", "an", "as", "at", "be", "can", "do", "her", "in", "not", "on", "red", "say", "us"})
_ENGLISH_MORPHOLOGY = re.compile(r"(?:ing|ed|ly|tion|ment|ness|able|ible|ful|less)$", re.I)


class DetectionResult(int):
    """Boolean-compatible detection with optional details and mapping access."""

    def __new__(cls, untranslated: bool, mixed: bool, english_tokens: tuple[str, ...] = (), reason: str = "ok"):
        obj = int.__new__(cls, int(bool(untranslated or mixed)))
        obj.untranslated = bool(untranslated)
        obj.mixed = bool(mixed)
        obj.english_tokens = tuple(english_tokens)
        obj.reason = reason
        return obj

    @property
    def detected(self) -> bool:
        return bool(self)

    @property
    def flagged(self) -> bool:
        return bool(self)

    @property
    def needs_retranslation(self) -> bool:
        return bool(self)

    @property
    def is_untranslated(self) -> bool:
        return self.untranslated

    @property
    def is_mixed(self) -> bool:
        return self.mixed

    @property
    def status(self) -> str:
        return "untranslated" if self.untranslated else ("mixed" if self.mixed else "ok")

    @property
    def leaked_words(self) -> tuple[str, ...]:
        return self.english_tokens

    def as_dict(self) -> dict[str, Any]:
        return {"detected": bool(self), "untranslated": self.untranslated, "mixed": self.mixed,
                "status": self.status, "reason": self.reason, "english_tokens": list(self.english_tokens)}

    def keys(self):
        return self.as_dict().keys()

    def items(self):
        return self.as_dict().items()

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, TypeError):
            return default

    def __contains__(self, key):
        try:
            self[key]
            return True
        except (KeyError, TypeError):
            return key == self.status or key == bool(self)

    def __getitem__(self, key):
        if isinstance(key, int):
            return (self.untranslated, self.mixed)[key]
        aliases = {"is_untranslated": "untranslated", "is_mixed": "mixed", "flagged": "detected",
                   "needs_retranslation": "detected", "leaked_words": "english_tokens"}
        return self.as_dict()[aliases.get(key, key)]

    def __iter__(self):
        return iter((self.untranslated, self.mixed))

    def __eq__(self, other):
        if isinstance(other, Mapping):
            return all(self.get(key) == value for key, value in other.items())
        if isinstance(other, tuple):
            return (self.untranslated, self.mixed) == other or (bool(self), self.status) == other
        if isinstance(other, str):
            return self.status == other
        return int.__eq__(self, other)

    __hash__ = int.__hash__

    def __repr__(self):
        return f"DetectionResult(untranslated={self.untranslated!r}, mixed={self.mixed!r}, status={self.status!r})"


def _terms(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        if any(key in value for key in ("name", "term", "title")):
            values = [value]
        else:
            values = list(value.keys())
    elif isinstance(value, Iterable):
        values = list(value)
    else:
        values = [value]
    out = []
    for item in values:
        if isinstance(item, Mapping):
            item = item.get("name") or item.get("term") or item.get("title")
        elif not isinstance(item, (str, int, float)):
            item = getattr(item, "name", None)
        if item is not None:
            clean = visible_text(item).strip()
            if clean:
                out.append(clean)
    return out


def _term_pattern(term: str) -> re.Pattern[str]:
    parts = [re.escape(part) for part in term.split()]
    body = r"\s+".join(parts)
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.I | re.UNICODE)


def _mask_protected(text: str, terms: list[str]) -> str:
    value = text
    value = _HONORIFIC_RE.sub(" ", value)
    for term in sorted(terms, key=len, reverse=True):
        value = _term_pattern(term).sub(" ", value)
    for honorific in _HONORIFICS:
        value = re.sub(r"(?<!\w)" + re.escape(honorific) + r"(?!\w)", " ", value, flags=re.I | re.UNICODE)
    for interjection in _INTERJECTIONS:
        value = re.sub(r"(?<!\w)" + re.escape(interjection) + r"(?!\w)", " ", value, flags=re.I | re.UNICODE)
    value = re.sub(r"(?<!\w)o\.k\.(?!\w)", " ", value, flags=re.I)
    value = re.sub(r"(?<!\w)(?:yes|no)(?!\w)(?=\s*[!?]|\s*$)", " ", value, flags=re.I)
    return value


def _tokens(text: str) -> list[str]:
    return _WORD_RE.findall(text)


def _looks_turkish(text: str, tokens: list[str]) -> bool:
    if _TURKISH_CHARS.search(text):
        return True
    folded = [_fold(token) for token in tokens]
    if any(token in _TURKISH_WORDS for token in folded):
        return True
    return any(re.search(r"(?:yorum|yorsun|yoruz|yorlar|ecek|acak|miş|mış|muş|müş|dır|dir|dur|dür|lar|ler|mek|mak)$", token)
               for token in folded if len(token) >= 5)


def _proper_token(token: str) -> bool:
    return token[:1].isupper() and not token.isupper()


def _english_evidence(token: str, source_tokens: set[str], *, source_overlap: bool) -> bool:
    folded = _fold(token)
    if not folded or folded in _LOANWORDS or folded in _AMBIGUOUS_TURKISH:
        return False
    if folded in _STRONG_ENGLISH:
        return True
    if folded in _TURKISH_WORDS:
        return False
    if source_overlap and folded in source_tokens and token.isascii() and len(token) >= 3:
        if _proper_token(token):
            return False  # likely a proper name unless explicitly protected
        return True
    if token.isascii() and len(token) >= 6 and _ENGLISH_MORPHOLOGY.search(token):
        if _proper_token(token):
            return False
        return True
    return False


def detect_untranslated_or_mixed(source_en: Any, translated_tr: Any, *, protected_terms: Any = None,
                                 character_names: Any = None) -> DetectionResult:
    """Detect untranslated English or English leakage in Turkish dialogue.

    The result is boolean-compatible (``1``/``0``) and also exposes
    ``untranslated``, ``mixed``, ``status`` and ``english_tokens``.
    """
    source = visible_text(source_en, line_break=" ").strip()
    translated = visible_text(translated_tr, line_break=" ").strip()
    terms = _terms(protected_terms) + _terms(character_names)
    src_masked = _mask_protected(source, terms)
    tr_masked = _mask_protected(translated, terms)
    src_tokens = _tokens(src_masked)
    tr_tokens = _tokens(tr_masked)
    src_folded = {_fold(token) for token in src_tokens}
    source_proper = {_fold(token) for token in src_tokens if _proper_token(token)}
    if not tr_tokens:
        if src_tokens and any(_english_evidence(token, src_folded, source_overlap=False) for token in src_tokens):
            return DetectionResult(True, False, (), "empty_translation")
        return DetectionResult(False, False, (), "ok")
    if not src_tokens and not tr_tokens:
        return DetectionResult(False, False, (), "ok")
    english = []
    for token in tr_tokens:
        if (_fold(token) in source_proper and _fold(token) not in _STRONG_ENGLISH
                and (_proper_token(token) or _fold(token) in _TURKISH_WORDS)):
            continue
        if _english_evidence(token, src_folded, source_overlap=bool(src_tokens)):
            if token not in english:
                english.append(token)
    turkish = _looks_turkish(tr_masked, tr_tokens)
    source_norm = " ".join(_fold(token) for token in src_tokens)
    translated_norm = " ".join(_fold(token) for token in tr_tokens)
    identical = bool(source_norm and translated_norm and source_norm == translated_norm)
    all_proper = all(_proper_token(token) for token in tr_tokens)
    if turkish and english:
        return DetectionResult(False, True, tuple(english), "mixed_english")
    if identical and (english or (not turkish and not all_proper and len(tr_tokens) >= 2
                                  and all(token.isascii() for token in tr_tokens))):
        return DetectionResult(True, False, tuple(english), "unchanged_english")
    if not turkish and english:
        return DetectionResult(True, False, tuple(english), "english_only")
    return DetectionResult(False, False, (), "ok")


analyze_translation = detect_untranslated_or_mixed

__all__ = ["smart_wrap_turkish_ass", "compute_cps", "detect_untranslated_or_mixed", "CPSResult", "DetectionResult",
           "classify_cps", "visible_char_count", "visible_text", "strip_ass_tags", "analyze_translation"]
