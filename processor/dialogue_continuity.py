"""Offline sliding dialogue context and Turkish address-register tracking.

This module is intentionally self-contained: it imports only the Python standard
library and does not import the production ``processor`` package or pipeline.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

WINDOW_SIZE = 4
DEFAULT_MAX_CHARS = 450
REGISTER_SEN = "sen"
REGISTER_SIZ = "siz"


_INFORMAL_PRONOUNS = frozenset({
    "sen", "sana", "seni", "sende", "senden", "senin", "seninle", "sence", "seninki",
})
_FORMAL_PRONOUNS = frozenset({
    "siz", "size", "sizi", "sizde", "sizden", "sizin", "sizinle", "sizce", "sizinki",
    "sizler", "sizlere", "sizleri", "sizlerde", "sizlerden", "sizlerin",
})
_FORMAL_QUESTION = frozenset({"mısınız", "misiniz", "musunuz", "müsünüz"})
_INFORMAL_QUESTION = frozenset({"mısın", "misin", "musun", "müsün"})
_FORMAL_IMPERATIVES = frozenset({
    "gelin", "gidin", "yapın", "bakın", "durun", "susun", "oturun", "kalkın", "bekleyin",
    "dinleyin", "anlatın", "söyleyin", "açın", "kapatın", "unutmayın", "kaçın", "koşun",
    "çalışın", "kalın", "geliniz", "gidiniz", "yapınız", "bakınız", "durunuz", "oturunuz", "kalkınız",
    "bekleyiniz", "dinleyiniz", "anlatınız", "söyleyiniz", "açınız", "kapatınız", "unutmayınız", "kalınız",
})
_INFORMAL_IMPERATIVES = frozenset({
    "gel", "git", "yap", "bak", "dur", "sus", "otur", "kalk", "bekle", "dinle", "anlat",
    "söyle", "aç", "kapat", "unutma", "kaç", "koş", "çalış", "kal",
})
_FORMAL_POSSESSIVES = frozenset({
    "eviniz", "arabanız", "adınız", "anneniz", "babanız", "çocuğunuz", "kardeşiniz",
    "arkadaşınız", "telefonunuz", "kitabınız", "işiniz", "fikriniz", "gözünüz", "eliniz",
})
_INFORMAL_POSSESSIVES = frozenset({
    "evin", "araban", "adın", "annen", "baban", "çocuğun", "kardeşin", "arkadaşın",
    "telefonun", "kitabın", "işin", "fikrin", "gözün", "elin",
})
# These are optative/third-person forms, not a second-person address.
_SUFFIX_EXCLUSIONS = frozenset({
    "kalsın", "olsun", "gelsin", "gitsin", "yapsın", "etsin", "bıraksın", "dursun",
    "bilsin", "söylesin", "anlasın", "düşünsün", "kesin", "deniz", "yalnız", "kırmızı",
    "temiz", "sizin", "bizim", "hepiniz", "hepinize", "hepimizin", "hepinizin",
})
_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)
_ASS_ESCAPE_RE = re.compile(r"\\[Nnh]")


def _fold(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return text.replace("\u0307", "")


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
    """Return visible dialogue text, removing balanced ASS blocks and escapes."""
    if text is None:
        return ""
    value = str(text)
    spans = _ass_spans(value)
    if spans:
        pieces = []
        cursor = 0
        for start, end in spans:
            pieces.append(value[cursor:start])
            cursor = end
        pieces.append(value[cursor:])
        value = "".join(pieces)
    value = _ASS_ESCAPE_RE.sub(" ", value)
    value = value.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return " ".join(value.split())


def _meaningful(text: Any) -> bool:
    return bool(re.search(r"[^\W_]", strip_ass_tags(text), re.UNICODE))


def _speaker_name(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        value = value.get("name") or value.get("speaker") or value.get("id")
    elif not isinstance(value, (str, int, float)):
        value = getattr(value, "name", None)
    name = strip_ass_tags(value)
    return name or None


def _speaker_key(name: Any) -> str:
    # Turkish dotted/dotless I and ASCII-only uppercase names are all common in
    # subtitle metadata; normalize them together for speaker matching only.
    return _fold(_speaker_name(name) or "").replace("ı", "i")


def _register(value: Any) -> str | None:
    if value is None:
        return None
    key = _fold(value).strip().replace("-", "_").replace(" ", "_")
    if key in {"sen", "informal", "singular", "friendly", "2sg", "second_singular", "samimi"}:
        return REGISTER_SEN
    if key in {"siz", "formal", "plural", "polite", "respectful", "2pl", "second_plural", "resmi", "nazik"}:
        return REGISTER_SIZ
    return None


def _gender(value: Any) -> str:
    key = _fold(value).strip()
    if key in {"female", "f", "woman", "girl", "kadın", "kadin", "kız", "kiz"}:
        return "female"
    if key in {"male", "m", "man", "boy", "erkek"}:
        return "male"
    if key in {"nonbinary", "non_binary", "non-binary", "nb", "diğer", "diger"}:
        return "nonbinary"
    return "unknown" if not key or key in {"unknown", "unspecified", "none", "?", "bilinmiyor"} else str(value).strip()


def _detect_register(text: Any) -> str | None:
    """Return ``sen``, ``siz``, ``mixed`` or ``None`` (no reliable evidence)."""
    visible = strip_ass_tags(text)
    words = [_fold(word) for word in _WORD_RE.findall(visible)]
    informal = 0
    formal = 0
    for word in words:
        if word in _FORMAL_PRONOUNS:
            formal += 3
            continue
        if word in _INFORMAL_PRONOUNS:
            informal += 3
            continue
        if word in _FORMAL_QUESTION or word in _FORMAL_IMPERATIVES or word in _FORMAL_POSSESSIVES:
            formal += 2
            continue
        if word in _INFORMAL_QUESTION or word in _INFORMAL_IMPERATIVES or word in _INFORMAL_POSSESSIVES:
            informal += 2
            continue
        if word in _SUFFIX_EXCLUSIONS or len(word) < 5:
            continue
        if word.endswith(("sınız", "siniz", "sunuz", "sünüz", "dınız", "diniz", "dunuz", "dünüz",
                          "tınız", "tiniz", "tunuz", "tünüz", "arsınız", "ersiniz")):
            formal += 1
        elif word.endswith(("sın", "sin", "sun", "sün", "dın", "din", "dun", "dün", "tın", "tin", "tun", "tün",
                            "arsın", "ersin")):
            informal += 1
        elif word.endswith(("nız", "niz", "nuz", "nüz")) and len(word) >= 6:
            formal += 1
    if informal and formal:
        return "mixed"
    if formal:
        return REGISTER_SIZ
    if informal:
        return REGISTER_SEN
    return None


def infer_register(tr_text: Any) -> str | None:
    """Stateless convenience API for Turkish second-person register detection."""
    return _detect_register(tr_text)


class DialogueEntry(dict):
    """A dictionary entry with friendly aliases and attribute access."""

    _ALIASES = {"english": "en", "source": "en", "turkish": "tr", "translation": "tr", "name": "speaker"}

    def __getitem__(self, key):
        return super().__getitem__(self._ALIASES.get(key, key))

    def get(self, key, default=None):
        return super().get(self._ALIASES.get(key, key), default)

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


class ContinuityTracker:
    """Keep the last four meaningful dialogue pairs and stable address registers."""

    def __init__(self, window_size: int = WINDOW_SIZE):
        self.window_size = max(0, int(window_size)) if isinstance(window_size, int) else WINDOW_SIZE
        self.history: list[DialogueEntry] = []
        self.window = self.history
        self.context = self.history
        self.profiles: dict[str, dict[str, Any]] = {}
        self.character_profiles = self.profiles
        self.speaker_registers: dict[str, str] = {}
        self.register_conflicts: list[dict[str, Any]] = []
        self.last_register: str | None = None
        self.global_register: str | None = None
        self._observed_registers: set[str] = set()

    @property
    def register(self) -> str | None:
        return self.global_register

    @property
    def register_lock(self) -> str | None:
        return self.global_register

    @property
    def current_register(self) -> str | None:
        return self.last_register

    @property
    def recent_lines(self) -> list[DialogueEntry]:
        return list(self.history)

    def _profile_key(self, name: Any) -> str:
        return _speaker_key(name)

    def set_character_profile(self, name: str, gender: str | None = None,
                              default_register: str | None = None) -> None:
        clean_name = _speaker_name(name)
        if not clean_name:
            return
        key = _speaker_key(clean_name)
        previous = self.profiles.get(key, {})
        profile = {
            "name": clean_name,
            "gender": _gender(gender) if gender is not None else previous.get("gender", "unknown"),
            "default_register": _register(default_register) if default_register is not None else previous.get("default_register"),
        }
        self.profiles[key] = profile
        if profile["default_register"]:
            self.speaker_registers[key] = profile["default_register"]

    def _profile(self, speaker: Any) -> dict[str, Any] | None:
        return self.profiles.get(self._profile_key(speaker))

    def get_register(self, speaker: Any = None) -> str | None:
        if speaker is not None:
            profile = self._profile(speaker)
            if profile and profile.get("default_register"):
                return profile["default_register"]
            return self.speaker_registers.get(self._profile_key(speaker))
        return self.global_register or self.last_register

    register_for = get_register

    def _update_global(self, result: str | None) -> None:
        if result == "mixed":
            self.last_register = result
            self._observed_registers.update({REGISTER_SEN, REGISTER_SIZ})
        elif result in {REGISTER_SEN, REGISTER_SIZ}:
            self.last_register = result
            self._observed_registers.add(result)
        if len(self._observed_registers) == 1:
            self.global_register = next(iter(self._observed_registers))
        elif len(self._observed_registers) > 1:
            self.global_register = "mixed"

    def infer_register(self, tr_text: Any) -> str | None:
        result = _detect_register(tr_text)
        self._update_global(result)
        return result

    def _observe(self, text: str, speaker: str | None) -> str | None:
        result = _detect_register(text)
        self._update_global(result)
        if speaker and result in {REGISTER_SEN, REGISTER_SIZ, "mixed"}:
            key = self._profile_key(speaker)
            profile = self.profiles.get(key, {})
            expected = profile.get("default_register") or self.speaker_registers.get(key)
            if expected and expected != result:
                self.register_conflicts.append({"speaker": speaker, "expected": expected, "found": result, "text": text})
            if not expected and result != "mixed":
                self.speaker_registers[key] = result
        return result

    @staticmethod
    def _lines(value: Any) -> list[Any]:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        if isinstance(value, Iterable):
            return list(value)
        return [value]

    def record_batch(self, en_lines: Iterable[Any] | str | None,
                     tr_lines: Iterable[Any] | str | None,
                     speakers: Iterable[Any] | str | None = None) -> None:
        english = self._lines(en_lines)
        turkish = self._lines(tr_lines)
        if isinstance(speakers, Mapping) and any(key in speakers for key in ("name", "speaker", "id")):
            speaker_values = [speakers] * max(len(english), len(turkish))
        elif isinstance(speakers, Mapping):
            speaker_values = [speakers.get(index, speakers.get(str(index)))
                              for index in range(max(len(english), len(turkish)))]
        elif isinstance(speakers, str):
            speaker_values = [speakers] * max(len(english), len(turkish))
        else:
            speaker_values = self._lines(speakers)
        for index in range(max(len(english), len(turkish))):
            en = strip_ass_tags(english[index]) if index < len(english) else ""
            tr = strip_ass_tags(turkish[index]) if index < len(turkish) else ""
            if not _meaningful(en) and not _meaningful(tr):
                continue
            speaker = _speaker_name(speaker_values[index]) if index < len(speaker_values) else None
            register = self._observe(tr, speaker)
            self.history.append(DialogueEntry(en=en, tr=tr, speaker=speaker, register=register))
        if self.window_size == 0:
            self.history.clear()
        elif len(self.history) > self.window_size:
            del self.history[:-self.window_size]

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        if limit <= 0:
            return ""
        if limit <= 3:
            return text[:limit]
        return text[:limit - 3].rstrip() + "..."

    @staticmethod
    def _unique(values: Iterable[str | None]) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for value in values:
            if not value:
                continue
            key = _speaker_key(value)
            if key and key not in seen:
                seen.add(key)
                out.append(value)
        return out

    def _lock_line(self, speakers: list[str]) -> str:
        pieces: list[str] = []
        for name in speakers:
            profile = self._profile(name) or {}
            register = self.get_register(name)
            label = profile.get("name", name)
            gender = profile.get("gender", "unknown")
            if register:
                value = f"{label}={register}"
            else:
                value = f"{label}=belirsiz"
            if gender != "unknown":
                value += f" (gender={gender})"
            pieces.append(value)
        if not pieces and self.global_register:
            pieces.append(self.global_register)
        if not pieces:
            return ""
        return "Hitap kilidi (sen/siz): " + "; ".join(pieces)

    def build_continuity_block(self, next_speakers: Iterable[Any] | str | None = None,
                               max_chars: int = DEFAULT_MAX_CHARS) -> str:
        try:
            limit = int(max_chars)
        except (TypeError, ValueError):
            limit = DEFAULT_MAX_CHARS
        if limit <= 0:
            return ""
        if isinstance(next_speakers, str):
            requested = [_speaker_name(next_speakers)]
        else:
            requested = [_speaker_name(value) for value in self._lines(next_speakers)]
        requested = self._unique(requested)
        if not requested:
            requested = self._unique([entry.get("speaker") for entry in self.history])
        lock = self._lock_line(requested)
        rows: list[str] = []
        for entry in self.history:
            parts = []
            if entry.get("speaker"):
                parts.append(str(entry["speaker"]))
            if entry.get("en"):
                parts.append("EN: " + strip_ass_tags(entry["en"]))
            if entry.get("tr"):
                parts.append("TR: " + strip_ass_tags(entry["tr"]))
            if parts:
                rows.append(" | ".join(parts))
        if not rows and not lock:
            return ""
        heading = "Diyalog bağlamı:" if rows else ""
        if lock and not rows:
            return self._truncate(lock, limit)
        if not lock:
            available = limit
            if heading and len(heading) + 1 < limit:
                available -= len(heading) + 1
            else:
                heading = ""
        else:
            if len(lock) >= limit:
                return self._truncate(lock, limit)
            available = limit - len(lock) - 1
            if heading and len(heading) + 1 < available:
                available -= len(heading) + 1
            else:
                heading = ""
        if available <= 0:
            return lock
        selected: list[str] = []
        for row in reversed(rows):
            candidate = row
            separator = 1 if selected else 0
            if sum(len(item) for item in selected) + separator + len(candidate) <= available:
                selected.insert(0, candidate)
                continue
            if not selected:
                selected.insert(0, self._truncate(candidate, available))
            break
        lines = ([lock] if lock else []) + ([heading] if heading else []) + selected
        return "\n".join(lines)[:limit]

    def reset(self, *, clear_profiles: bool = True) -> None:
        """Reset an episode; profiles can optionally be retained for a series."""
        self.history.clear()
        self.speaker_registers.clear()
        self.register_conflicts.clear()
        self.last_register = None
        self.global_register = None
        self._observed_registers.clear()
        if clear_profiles:
            self.profiles.clear()
        else:
            for key, profile in self.profiles.items():
                if profile.get("default_register"):
                    self.speaker_registers[key] = profile["default_register"]


__all__ = ["ContinuityTracker", "DialogueEntry", "infer_register", "strip_ass_tags", "WINDOW_SIZE", "DEFAULT_MAX_CHARS"]
