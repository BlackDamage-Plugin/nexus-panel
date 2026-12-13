"""Curated, data-only subtitle syntax registry and private local observations.

The registry never stores subtitle lines, filenames, series titles, or API data.
Remote manifests can add exact opaque markers only; they cannot ship Python,
regexes, URLs, paths, or executable parsing rules.
"""
from __future__ import annotations

import atexit
import base64
import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from nexus_paths import bundled_root, user_root

SCHEMA_VERSION = 1
REPOSITORY = "BlackDamage-Plugin/nexus-panel"
MANIFEST_RELATIVE = Path("data") / "subtitle_syntax_registry.json"
MAX_MANIFEST_BYTES = 256 * 1024
MAX_LOCAL_MARKERS = 500
MAX_ASS_TAG_CANDIDATES = 1000
MAX_OBSERVATIONS = 128
_ALLOWED_DIALECTS = frozenset({"ass", "ssa", "srt", "vtt"})
# Delimiter+separator/digit constraint avoids treating ordinary ALL-CAPS words
# in brackets as code. Global additions are still literal and exact only.
_ALLOWED_MARKER = re.compile(
    r"(?:"
    r"\[\[(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\]\]|"
    r"%(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}%|"
    r"⟦(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}⟧|"
    r"__(?=[A-Z0-9_]*[_0-9])[A-Z][A-Z0-9_]{1,40}__|"
    r"\{\{(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\}\}|"
    r"<<(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}>>|"
    r"\$\{(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\}|"
    r"@@(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}@@"
    r")"
)
_AUTO_MARKER = re.compile(
    r"\[\[(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\]\]|"
    r"%(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}%|"
    r"⟦(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}⟧|"
    r"__(?=[A-Z0-9_]*[_0-9])[A-Z][A-Z0-9_]{1,40}__|"
    r"\{\{(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\}\}|"
    r"<<(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}>>|"
    r"\$\{(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}\}"
)
_REGISTRY_CANDIDATE = re.compile(r"@@(?=[A-Z0-9_.:-]*[_0-9.:-])[A-Z][A-Z0-9_.:-]{1,47}@@")
_BUILTIN_MARKERS = frozenset({
    "⟦SEP⟧", "[SIGN]", "[SONG]", "[SPOILER]", "[CONTEXT]",
    "__NL__", "__ASSNL__", "__SL__", "__HS__", "__T0__",
})
_SAFE_REASON_CODES = frozenset({
    "file-level metadata, not cue text", "physical newline in cue text",
    "drawing without a valid text span", "unbalanced ASS override block",
    "ASS drawing mode", "timed ASS karaoke", "timed WebVTT cue",
    "unclosed comment", "unclosed or nested markup",
    "unclosed ruby annotation", "unrecognized markup syntax",
    "encoded dialogue character", "unbraced or unknown ASS escape",
    "vector drawing commands", "per-character typesetting", "unknown code-shaped marker",
})

_lock = threading.RLock()
_registry_cache: dict[str, Any] | None = None
_local_marker_cache: tuple[tuple[str, str], ...] | None = None
_effective_marker_cache: dict[str, tuple[str, ...]] = {}
_pending_observations: dict[str, int] = {}
_pending_candidates: dict[str, int] = {}
_pending_ass_tag_candidates: dict[str, int] = {}
_PENDING_FLUSH_LIMIT = 32


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _bundled_manifest_path() -> Path:
    return bundled_root() / MANIFEST_RELATIVE


def _remote_manifest_path() -> Path:
    return user_root() / "data" / "subtitle_syntax_registry.remote.json"


def _local_markers_path() -> Path:
    return user_root() / "subtitle_syntax_local_markers.json"


def _observations_path() -> Path:
    return user_root() / "subtitle_syntax_observations.json"


def _candidates_path() -> Path:
    return user_root() / "subtitle_syntax_candidates.json"


def _ass_tag_candidates_path() -> Path:
    return user_root() / "ass_tag_candidates.json"


def _etag_path() -> Path:
    return user_root() / "subtitle_syntax_registry.etag"


def _safe_marker(value: Any) -> bool:
    return isinstance(value, str) and len(value) <= 80 and bool(_ALLOWED_MARKER.fullmatch(value))


@contextmanager
def _process_lock(path: Path):
    """Small cross-process lock for the few shared local JSON files."""
    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            if not stream.read(1):
                stream.seek(0)
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    finally:
        stream.close()


def validate_manifest(data: Any) -> dict:
    """Validate a bounded declarative manifest; reject unknown executable fields."""
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported syntax registry schema")
    version = data.get("registry_version")
    if not isinstance(version, int) or isinstance(version, bool) or not 1 <= version <= 1_000_000:
        raise ValueError("Invalid syntax registry version")
    rules = data.get("rules")
    markers = data.get("markers")
    if not isinstance(rules, list) or len(rules) > 200:
        raise ValueError("Invalid syntax rule list")
    if not isinstance(markers, list) or len(markers) > MAX_LOCAL_MARKERS:
        raise ValueError("Invalid syntax marker list")
    clean_rules = []
    seen_rule_ids = set()
    for rule in rules:
        if not isinstance(rule, dict):
            raise ValueError("Invalid syntax rule")
        rule_id = rule.get("id")
        dialects = rule.get("dialects")
        if (not isinstance(rule_id, str) or not re.fullmatch(r"[a-z0-9_.-]{1,80}", rule_id)
                or rule_id in seen_rule_ids):
            raise ValueError("Invalid or duplicate syntax rule id")
        if not isinstance(dialects, list) or not dialects or any(d not in _ALLOWED_DIALECTS for d in dialects):
            raise ValueError("Invalid syntax rule dialect")
        if not isinstance(rule.get("description"), str) or len(rule["description"]) > 240:
            raise ValueError("Invalid syntax rule description")
        if rule.get("action") not in {"opaque", "skip_cue", "preserve_block"}:
            raise ValueError("Invalid syntax rule action")
        seen_rule_ids.add(rule_id)
        clean_rules.append({"id": rule_id, "dialects": sorted(set(dialects)),
                            "description": rule["description"], "action": rule["action"]})
    clean_markers = []
    seen_marker_ids = set()
    seen_marker_values = set()
    for marker in markers:
        if not isinstance(marker, dict):
            raise ValueError("Invalid syntax marker")
        marker_id, value, dialects = marker.get("id"), marker.get("value"), marker.get("dialects")
        if (not isinstance(marker_id, str) or not re.fullmatch(r"[a-z0-9_.-]{1,80}", marker_id)
                or marker_id in seen_marker_ids):
            raise ValueError("Invalid or duplicate marker id")
        if not _safe_marker(value) or value in seen_marker_values:
            raise ValueError("Unsafe, unsupported or duplicate literal marker")
        if not isinstance(dialects, list) or not dialects or any(d not in _ALLOWED_DIALECTS for d in dialects):
            raise ValueError("Invalid marker dialect")
        seen_marker_ids.add(marker_id)
        seen_marker_values.add(value)
        clean_markers.append({"id": marker_id, "value": value, "dialects": sorted(set(dialects))})
    updated = data.get("updated_utc", "")
    if not isinstance(updated, str) or len(updated) > 40:
        raise ValueError("Invalid registry timestamp")
    return {"schema_version": SCHEMA_VERSION, "registry_version": version,
            "updated_utc": updated, "rules": clean_rules, "markers": clean_markers}


def _read_json(path: Path) -> dict | None:
    try:
        if not path.is_file() or path.stat().st_size > MAX_MANIFEST_BYTES:
            return None
        with path.open("r", encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError, TypeError):
        return None


def _base_manifest() -> dict:
    raw = _read_json(_bundled_manifest_path())
    if raw is None:
        return {"schema_version": SCHEMA_VERSION, "registry_version": 1,
                "updated_utc": "", "rules": [], "markers": []}
    try:
        return validate_manifest(raw)
    except ValueError:
        return {"schema_version": SCHEMA_VERSION, "registry_version": 1,
                "updated_utc": "", "rules": [], "markers": []}


def get_registry() -> dict:
    """Return the bundled manifest or a validated newer cached GitHub manifest."""
    global _registry_cache
    with _lock:
        if _registry_cache is not None:
            return json.loads(json.dumps(_registry_cache))
        base = _base_manifest()
        remote_raw = _read_json(_remote_manifest_path())
        if remote_raw is not None:
            try:
                remote = validate_manifest(remote_raw)
                if remote["registry_version"] > base["registry_version"]:
                    base = remote
            except ValueError:
                pass
        _registry_cache = base
        return json.loads(json.dumps(base))


def invalidate_registry_cache() -> None:
    global _registry_cache, _local_marker_cache, _effective_marker_cache
    with _lock:
        _registry_cache = None
        _local_marker_cache = None
        _effective_marker_cache = {}


def registered_markers(dialect: str) -> tuple[str, ...]:
    """Exact community/local markers only; parsers and regexes are never remote."""
    global _local_marker_cache
    dialect = str(dialect or "ass").lower()
    if dialect != "auto" and dialect not in _ALLOWED_DIALECTS:
        return ()
    with _lock:
        if dialect in _effective_marker_cache:
            return _effective_marker_cache[dialect]
        registry = get_registry()
        if dialect == "auto":
            markers = {m["value"] for m in registry["markers"]}
        else:
            markers = {m["value"] for m in registry["markers"] if dialect in m["dialects"]}
        if _local_marker_cache is None:
            raw = _read_json(_local_markers_path()) or {}
            valid = []
            if isinstance(raw, dict) and raw.get("schema_version") == SCHEMA_VERSION:
                for marker in raw.get("markers", []):
                    if (isinstance(marker, dict) and _safe_marker(marker.get("value"))
                            and isinstance(marker.get("dialects"), list)
                            and all(d in _ALLOWED_DIALECTS for d in marker["dialects"])):
                        valid.append((marker["value"], ",".join(marker["dialects"])))
            _local_marker_cache = tuple(valid[:MAX_LOCAL_MARKERS])
        markers.update(value for value, dialects in _local_marker_cache
                       if dialect == "auto" or dialect in dialects.split(","))
        result = tuple(sorted(markers, key=lambda item: (-len(item), item)))
        _effective_marker_cache[dialect] = result
        return result


def local_markers() -> list[dict]:
    raw = _read_json(_local_markers_path()) or {}
    items = raw.get("markers", []) if isinstance(raw, dict) else []
    if not isinstance(items, list):
        return []
    return [{"value": item["value"],
             "dialects": [d for d in item.get("dialects", []) if d in _ALLOWED_DIALECTS],
             "added_utc": str(item.get("added_utc", ""))[:40]}
            for item in items[:MAX_LOCAL_MARKERS]
            if isinstance(item, dict) and _safe_marker(item.get("value"))
            and isinstance(item.get("dialects"), list)]


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=path.name + ".", suffix=".tmp", delete=False) as stream:
            temp_name = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        if temp_name and os.path.exists(temp_name):
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def add_local_marker(value: str, dialects: list[str]) -> bool:
    """Explicitly trust one code-shaped marker on this installation only."""
    if not _safe_marker(value) or not isinstance(dialects, list) or not dialects:
        return False
    if any(d not in _ALLOWED_DIALECTS for d in dialects):
        return False
    path = _local_markers_path()
    with _lock, _process_lock(path):
        raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "markers": []}
        items = raw.get("markers", []) if isinstance(raw, dict) else []
        if not isinstance(items, list):
            items = []
        if any(item.get("value") == value for item in items if isinstance(item, dict)):
            return False
        if len(items) >= MAX_LOCAL_MARKERS:
            return False
        items.append({"value": value, "dialects": sorted(set(dialects)), "added_utc": _now()})
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "markers": items})
        invalidate_registry_cache()
    return True


def remove_local_marker(value: str) -> bool:
    path = _local_markers_path()
    with _lock, _process_lock(path):
        raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "markers": []}
        items = raw.get("markers", []) if isinstance(raw, dict) else []
        kept = [item for item in items if not (isinstance(item, dict) and item.get("value") == value)]
        if len(kept) == len(items):
            return False
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "markers": kept})
        invalidate_registry_cache()
    return True


def record_observation(dialect: str, reason: str) -> None:
    """Aggregate only allowlisted parser outcomes; never persist cue/source text."""
    dialect = str(dialect or "auto").lower()
    if dialect == "auto" or dialect not in _ALLOWED_DIALECTS:
        dialect = "ass"
    reason = reason if reason in _SAFE_REASON_CODES else "other_safety_guard"
    key = f"{dialect}:{reason}"
    with _lock:
        _pending_observations[key] = _pending_observations.get(key, 0) + 1
        if sum(_pending_observations.values()) >= _PENDING_FLUSH_LIMIT:
            _flush_observations_locked()


def flush_observations() -> None:
    with _lock:
        _flush_observations_locked()


def _flush_observations_locked() -> None:
    if not _pending_observations:
        return
    path = _observations_path()
    pending = dict(_pending_observations)
    try:
        with _process_lock(path):
            raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "events": {}}
            events = raw.get("events", {}) if isinstance(raw, dict) else {}
            if not isinstance(events, dict):
                events = {}
            now = _now()
            for key, added in pending.items():
                item = events.get(key, {})
                if not isinstance(item, dict):
                    item = {}
                try:
                    old_count = max(0, int(item.get("count", 0) or 0))
                except (TypeError, ValueError):
                    old_count = 0
                item["count"] = min(2_000_000_000, old_count + added)
                item.setdefault("first_seen_utc", now)
                item["last_seen_utc"] = now
                events[key] = item
            if len(events) > MAX_OBSERVATIONS:
                events = dict(sorted(events.items(), key=lambda pair: int(pair[1].get("count", 0)), reverse=True)[:MAX_OBSERVATIONS])
            _atomic_json(path, {"schema_version": SCHEMA_VERSION, "events": events})
            for key, value in pending.items():
                remaining = _pending_observations.get(key, 0) - value
                if remaining > 0:
                    _pending_observations[key] = remaining
                else:
                    _pending_observations.pop(key, None)
    except OSError:
        return


def local_observations() -> list[dict]:
    flush_observations()
    raw = _read_json(_observations_path()) or {}
    events = raw.get("events", {}) if isinstance(raw, dict) else {}
    if not isinstance(events, dict):
        return []
    items = []
    for key, value in events.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        dialect, _, code = key.partition(":")
        if dialect not in _ALLOWED_DIALECTS or code not in _SAFE_REASON_CODES | {"other_safety_guard"}:
            continue
        try:
            count = max(0, int(value.get("count", 0) or 0))
        except (TypeError, ValueError):
            count = 0
        items.append({"dialect": dialect, "reason": code, "count": count,
                      "first_seen_utc": str(value.get("first_seen_utc", ""))[:40],
                      "last_seen_utc": str(value.get("last_seen_utc", ""))[:40]})
    return sorted(items, key=lambda item: (-item["count"], item["dialect"], item["reason"]))


def clear_observations() -> None:
    path = _observations_path()
    with _lock, _process_lock(path):
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "events": {}})
        _pending_observations.clear()


def automatic_marker_at(source: str, index: int) -> str | None:
    match = _AUTO_MARKER.match(source, index)
    return match.group(0) if match else None


def has_unregistered_marker_candidate(source: str, registered: tuple[str, ...]) -> bool:
    allowed = set(registered)
    return any(match.group(0) not in allowed for match in _REGISTRY_CANDIDATE.finditer(source))


def record_candidate_markers(dialect: str, source: str) -> None:
    """Collect only high-confidence token-shaped strings, never surrounding text."""
    dialect = str(dialect or "auto").lower()
    if dialect not in _ALLOWED_DIALECTS:
        dialect = "ass"
    registered = set(registered_markers(dialect))
    text = str(source or "")
    # The parser already handles standard placeholder families. Only the
    # separate @...@ family is quarantined for explicit review/registry.
    candidates = {m.group(0) for m in _REGISTRY_CANDIDATE.finditer(text)
                  if m.group(0) not in _BUILTIN_MARKERS and m.group(0) not in registered
                  and sum(ch.isalpha() for ch in m.group(0)) >= 3}
    if not candidates:
        return
    with _lock:
        for value in candidates:
            key = f"{dialect}:{value}"
            _pending_candidates[key] = _pending_candidates.get(key, 0) + 1
        if sum(_pending_candidates.values()) >= _PENDING_FLUSH_LIMIT:
            _flush_candidates_locked()


def flush_candidates() -> None:
    with _lock:
        _flush_candidates_locked()


def _flush_candidates_locked() -> None:
    if not _pending_candidates:
        return
    path = _candidates_path()
    pending = dict(_pending_candidates)
    try:
        with _process_lock(path):
            raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "candidates": {}}
            items = raw.get("candidates", {}) if isinstance(raw, dict) else {}
            if not isinstance(items, dict):
                items = {}
            now = _now()
            for key, added in pending.items():
                record = items.get(key, {})
                if not isinstance(record, dict):
                    record = {}
                try:
                    count = max(0, int(record.get("count", 0) or 0))
                except (TypeError, ValueError):
                    count = 0
                record["count"] = min(2_000_000_000, count + added)
                record.setdefault("first_seen_utc", now)
                record["last_seen_utc"] = now
                items[key] = record
            if len(items) > MAX_LOCAL_MARKERS:
                items = dict(sorted(items.items(), key=lambda pair: int(pair[1].get("count", 0)), reverse=True)[:MAX_LOCAL_MARKERS])
            _atomic_json(path, {"schema_version": SCHEMA_VERSION, "candidates": items})
            for key, value in pending.items():
                remaining = _pending_candidates.get(key, 0) - value
                if remaining > 0:
                    _pending_candidates[key] = remaining
                else:
                    _pending_candidates.pop(key, None)
    except OSError:
        return


def local_candidates() -> list[dict]:
    flush_candidates()
    raw = _read_json(_candidates_path()) or {}
    items = raw.get("candidates", {}) if isinstance(raw, dict) else {}
    if not isinstance(items, dict):
        return []
    candidates = []
    for key, value in items.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        dialect, _, marker = key.partition(":")
        if dialect not in _ALLOWED_DIALECTS or not _safe_marker(marker) or marker in _BUILTIN_MARKERS:
            continue
        try:
            count = max(0, int(value.get("count", 0) or 0))
        except (TypeError, ValueError):
            count = 0
        candidates.append({"dialect": dialect, "value": marker, "count": count,
                           "first_seen_utc": str(value.get("first_seen_utc", ""))[:40],
                           "last_seen_utc": str(value.get("last_seen_utc", ""))[:40]})
    return sorted(candidates, key=lambda item: (-item["count"], item["dialect"], item["value"]))


def remove_candidate(dialect: str, value: str) -> bool:
    flush_candidates()
    path = _candidates_path()
    key = f"{dialect}:{value}"
    with _lock, _process_lock(path):
        raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "candidates": {}}
        items = raw.get("candidates", {}) if isinstance(raw, dict) else {}
        if not isinstance(items, dict) or key not in items:
            return False
        items.pop(key, None)
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "candidates": items})
    return True


def clear_candidates() -> None:
    flush_candidates()
    path = _candidates_path()
    with _lock, _process_lock(path):
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "candidates": {}})
        _pending_candidates.clear()


_ASS_TAG_CANDIDATE = re.compile(r"(?:[A-Za-z][A-Za-z0-9_]*|[0-9]+[A-Za-z][A-Za-z0-9_]*|[0-9]+)\Z", re.ASCII)


def record_ass_tag_candidates(block: str) -> None:
    """Count unknown ASS tag roots from a balanced override block only.

    Counts store a normalized root name, never tag arguments, subtitle text,
    paths, or filenames. Unknown roots remain quarantined: this telemetry does
    not alter protection or translation behavior.
    """
    if not isinstance(block, str) or len(block) < 3 or len(block) > 200_000:
        return
    if not (block.startswith('{') and block.endswith('}')):
        return
    try:
        from ass_tags_database import ASS_TAG_DATABASE
        known = tuple(sorted(ASS_TAG_DATABASE, key=len, reverse=True))
    except Exception:
        known = ()
    candidates: list[str] = []
    index = 1
    stop = len(block) - 1
    while index < stop:
        if block[index] != "\\":
            index += 1
            continue
        known_tag = next((tag for tag in known if block.startswith(tag, index)), None)
        if known_tag is not None:
            index += len(known_tag)
            continue
        match = re.match(r"\\([A-Za-z0-9_]+)", block[index:stop], re.ASCII)
        if match is None:
            index += 1
            continue
        root = match.group(1)
        if root[0].isalpha():
            # ASS vendor parameters are commonly numeric suffixes (e.g. xblur2).
            root = re.sub(r"[0-9]+\Z", "", root) or root
        if len(root) <= 64 and _ASS_TAG_CANDIDATE.fullmatch(root):
            candidates.append(root)
        index += len(match.group(0))
    if not candidates:
        return
    with _lock:
        for root in candidates:
            key = f"ass:{root}"
            _pending_ass_tag_candidates[key] = _pending_ass_tag_candidates.get(key, 0) + 1
        if sum(_pending_ass_tag_candidates.values()) >= _PENDING_FLUSH_LIMIT:
            _flush_ass_tag_candidates_locked()


def flush_ass_tag_candidates() -> None:
    with _lock:
        _flush_ass_tag_candidates_locked()


def _flush_ass_tag_candidates_locked() -> None:
    if not _pending_ass_tag_candidates:
        return
    path = _ass_tag_candidates_path()
    pending = dict(_pending_ass_tag_candidates)
    try:
        with _process_lock(path):
            raw = _read_json(path) or {"schema_version": SCHEMA_VERSION, "candidates": {}}
            items = raw.get("candidates", {}) if isinstance(raw, dict) else {}
            if not isinstance(items, dict):
                items = {}
            now = _now()
            for key, added in pending.items():
                dialect, sep, root = key.partition(":")
                if dialect != "ass" or not sep or not _ASS_TAG_CANDIDATE.fullmatch(root):
                    continue
                record = items.get(key, {})
                if not isinstance(record, dict):
                    record = {}
                try:
                    count = max(0, int(record.get("count", 0) or 0))
                except (TypeError, ValueError):
                    count = 0
                record["count"] = min(2_000_000_000, count + added)
                record.setdefault("first_seen_utc", now)
                record["last_seen_utc"] = now
                items[key] = record
            if len(items) > MAX_ASS_TAG_CANDIDATES:
                items = dict(sorted(items.items(),
                                    key=lambda pair: int(pair[1].get("count", 0)),
                                    reverse=True)[:MAX_ASS_TAG_CANDIDATES])
            _atomic_json(path, {"schema_version": SCHEMA_VERSION, "candidates": items})
            for key, value in pending.items():
                remaining = _pending_ass_tag_candidates.get(key, 0) - value
                if remaining > 0:
                    _pending_ass_tag_candidates[key] = remaining
                else:
                    _pending_ass_tag_candidates.pop(key, None)
    except OSError:
        return


def local_ass_tag_candidates() -> list[dict]:
    """Return local unknown ASS tag roots, with aggregate counts only."""
    flush_ass_tag_candidates()
    raw = _read_json(_ass_tag_candidates_path()) or {}
    items = raw.get("candidates", {}) if isinstance(raw, dict) else {}
    if not isinstance(items, dict):
        return []
    results = []
    for key, value in items.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        dialect, sep, root = key.partition(":")
        if dialect != "ass" or not sep or not _ASS_TAG_CANDIDATE.fullmatch(root):
            continue
        try:
            count = max(0, int(value.get("count", 0) or 0))
        except (TypeError, ValueError):
            count = 0
        results.append({"dialect": dialect, "value": root, "count": count,
                        "first_seen_utc": str(value.get("first_seen_utc", ""))[:40],
                        "last_seen_utc": str(value.get("last_seen_utc", ""))[:40]})
    return sorted(results, key=lambda item: (-item["count"], item["value"]))


def clear_ass_tag_candidates() -> None:
    path = _ass_tag_candidates_path()
    with _lock, _process_lock(path):
        _atomic_json(path, {"schema_version": SCHEMA_VERSION, "candidates": {}})
        _pending_ass_tag_candidates.clear()


def export_proposal() -> bytes:
    """Export a review file; never includes subtitle lines, titles, paths or accounts."""
    registry = get_registry()
    local = local_markers()
    payload = {
        "proposal_schema_version": 1,
        "base_registry_version": registry["registry_version"],
        "generated_utc": _now(),
        "privacy_note": "Contains only exact code-shaped marker strings, normalized unknown ASS tag roots, and aggregate parser reason counts; no tag arguments, subtitle lines, titles, paths or accounts. Review marker names before sharing.",
        "local_markers_for_review": [{"value": item["value"], "dialects": item["dialects"]} for item in local],
        "unregistered_token_candidates": local_candidates(),
        "unknown_ass_tag_roots_for_review": local_ass_tag_candidates(),
        "aggregate_observations": local_observations(),
    }
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


def registry_status() -> dict:
    registry = get_registry()
    return {"version": registry["registry_version"], "rules": len(registry["rules"]),
            "community_markers": len(registry["markers"]),
            "local_markers": len(local_markers()), "local_candidates": len(local_candidates()),
            "unknown_ass_tag_roots": len(local_ass_tag_candidates()),
            "updated_utc": registry.get("updated_utc", "")}


def check_for_updates(timeout: float = 8.0) -> dict:
    """Fetch the public manifest via GitHub Contents API; never uploads user data."""
    api_url = f"https://api.github.com/repos/{REPOSITORY}/contents/{MANIFEST_RELATIVE.as_posix()}?ref=main"
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "NEXUS-Subtitle-Syntax-Registry"}
    try:
        etag = _etag_path().read_text(encoding="ascii").strip()
        if etag and len(etag) < 200 and _remote_manifest_path().is_file():
            headers["If-None-Match"] = etag
    except (OSError, UnicodeError):
        pass
    try:
        response = requests.get(api_url, headers=headers, timeout=max(1.0, min(float(timeout), 20.0)))
        if response.status_code == 304:
            return {"status": "not_modified", "version": registry_status()["version"]}
        response.raise_for_status()
        if len(response.content) > MAX_MANIFEST_BYTES * 2:
            return {"status": "rejected", "message": "Yanıt boyutu sınırı aşıldı."}
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("encoding") != "base64":
            return {"status": "rejected", "message": "GitHub manifest biçimi geçersiz."}
        encoded = "".join(str(payload.get("content", "")).split())
        content = base64.b64decode(encoded, validate=True)
        if len(content) > MAX_MANIFEST_BYTES:
            return {"status": "rejected", "message": "Manifest boyutu sınırı aşıldı."}
        candidate = validate_manifest(json.loads(content.decode("utf-8")))
        installed = registry_status()["version"]
        if candidate["registry_version"] <= installed:
            return {"status": "up_to_date", "version": installed}
        _atomic_json(_remote_manifest_path(), candidate)
        response_etag = response.headers.get("ETag", "")
        if response_etag and len(response_etag) < 200:
            _etag_path().parent.mkdir(parents=True, exist_ok=True)
            _etag_path().write_text(response_etag, encoding="ascii")
        invalidate_registry_cache()
        return {"status": "updated", "version": candidate["registry_version"]}
    except requests.RequestException as exc:
        return {"status": "offline", "message": type(exc).__name__}
    except (ValueError, TypeError, KeyError, UnicodeError, base64.binascii.Error):
        return {"status": "rejected", "message": "Manifest doğrulanamadı; mevcut kayıt korundu."}


atexit.register(flush_observations)
atexit.register(flush_candidates)
atexit.register(flush_ass_tag_candidates)
