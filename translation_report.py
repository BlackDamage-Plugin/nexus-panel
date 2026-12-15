# translation_report.py
# ─────────────────────────────────────────────────────────────────────────────
# Çeviri sürecini izler, istatistikleri toplar ve bölüm başına
# güzel bir HTML rapor dosyası üretir.
#
# Kullanım:
#   from translation_report import TranslationReport
#   report = TranslationReport("Sword Art Online - S01E01.ass")
#   report.add_cache_hit()
#   report.add_retry("some text", "Sim=0.95", succeeded=True)
#   report.add_quality_flag("consecutive_sim", "text", "TR sim=0.88")
#   report.set_idioms({"in deep shit": "çok kötü durumda olmak"})
#   report.set_glossary("Sword Art Online", 530)
#   report.finalize(output_file="...tr.ass", duration_sec=42.3, mode="EN")
#   report.save()   →  "Günlük Kayıtları/...report.html" (varsayılan)
# ─────────────────────────────────────────────────────────────────────────────

import os
import re
import html
import json
import math
from collections.abc import Mapping
from datetime import datetime
from typing import Dict, List, Optional, Tuple


DEFAULT_JOURNAL_SUBFOLDER = "Günlük Kayıtları"
_REDACTED = "[REDACTED]"
_SECRET_TOKEN = re.compile(
    r"sk-[A-Za-z0-9_.~+/=*-]*|AIza[A-Za-z0-9_.~+/=*-]*|"
    r"Bearer(?:[ \t]*(?::|=)[ \t]*|[ \t]+)?(?:[A-Za-z0-9_.~+/=*-]+)?",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT = re.compile(
    r"\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|authorization|"
    r"proxy[_-]?authorization|token|secret|password|credential)\b"
    r"[ \t]*[:=][ \t]*(?:Bearer[ \t]+[A-Za-z0-9_.~+/=*-]+|\"[^\"]*\"|'[^']*'|[^\s,;<>]+)", re.IGNORECASE,
)
_SECRET_FIELD = re.compile(
    r"(?:^|[_-])(?:api[_-]?key|apikey|access[_-]?token|refresh[_-]?token|"
    r"authorization|proxy[_-]?authorization|token|secret|password|credential)(?:$|[_-])",
    re.IGNORECASE,
)


def _text(value, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    try:
        return os.fsdecode(value) if isinstance(value, os.PathLike) else str(value)
    except Exception:
        return default


def _number(value, default=0):
    if isinstance(value, bool):
        return int(value)
    if not isinstance(value, (int, float, str)):
        return default
    try:
        number = float(value) if isinstance(value, str) else value
        return number if math.isfinite(number) else default
    except (TypeError, ValueError, OverflowError):
        return default


def _count(value, default=0) -> int:
    number = _number(value, default)
    try:
        return max(0, int(number))
    except (TypeError, ValueError, OverflowError):
        return default


def _float(value, default=0.0) -> float:
    try:
        return max(0.0, float(_number(value, default)))
    except (TypeError, ValueError, OverflowError):
        return default


def _mapping(value) -> dict:
    if isinstance(value, Mapping):
        try:
            return dict(value)
        except Exception:
            return {}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, Mapping):
                return dict(parsed)
        except (TypeError, ValueError):
            pass
    return {}


def _sequence(value) -> list:
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except (TypeError, ValueError):
            pass
    return []


def redact_secrets(value):
    """Recursively redact credential-like values, including nested report data."""
    def clean(item, seen, depth, field=""):
        if field and _SECRET_FIELD.search(field) and not isinstance(item, (Mapping, list, tuple)):
            return _REDACTED if item is not None else None
        if isinstance(item, str):
            item = _SECRET_ASSIGNMENT.sub(lambda m: m.group(0).split(":", 1)[0].split("=", 1)[0] + "=" + _REDACTED, item)
            return _SECRET_TOKEN.sub(_REDACTED, item)
        if item is None or isinstance(item, (bool, int)):
            return item
        if isinstance(item, float):
            return item if math.isfinite(item) else None
        if isinstance(item, (datetime, os.PathLike)):
            return clean(item.isoformat() if isinstance(item, datetime) else os.fspath(item), seen, depth)
        if depth > 12:
            return "[too deep]"
        if isinstance(item, (Mapping, list, tuple, set, frozenset)):
            ident = id(item)
            if ident in seen:
                return "[circular]"
            seen = seen | {ident}
            if isinstance(item, Mapping):
                out = {}
                for key, val in item.items():
                    key_text = _text(key)
                    safe_key = clean(key_text, seen, depth + 1)
                    out[safe_key] = clean(val, seen, depth + 1, key_text)
                return out
            values = item if not isinstance(item, (set, frozenset)) else sorted(item, key=lambda v: _text(v))
            return [clean(val, seen, depth + 1) for val in values]
        return clean(_text(item), seen, depth + 1)
    return clean(value, set(), 0)


def _escape(value) -> str:
    return html.escape(_text(redact_secrets(value)))


def _output_dir(output_path: str, subfolder: str = DEFAULT_JOURNAL_SUBFOLDER) -> str:
    path = _text(output_path)
    if not path:
        return ""
    parent = os.path.dirname(os.path.abspath(path))
    folder = _text(subfolder)
    if not folder or folder == ".":
        return parent
    folder = folder.replace("\\", "/")
    if os.path.isabs(folder) or os.path.splitdrive(folder)[0] or ".." in folder.split("/"):
        raise ValueError("Report subfolder must stay below the subtitle directory")
    return os.path.join(parent, folder)


def resolve_report_output_dir(output_path: str, subfolder: str = DEFAULT_JOURNAL_SUBFOLDER) -> str:
    """Return (and create) the report directory beside the subtitle, in a child folder."""
    directory = _output_dir(output_path, subfolder)
    if directory:
        directory = os.path.normpath(directory)
        os.makedirs(directory, exist_ok=True)
    return directory


def report_file_paths(output_path: str, use_journal_subfolder: bool = True,
                      subfolder: str = DEFAULT_JOURNAL_SUBFOLDER) -> Tuple[str, str]:
    """Return HTML/JSON companion paths without creating a directory."""
    path = _text(output_path)
    if not path:
        return "", ""
    parent = _output_dir(path, subfolder if use_journal_subfolder else "")
    # Keep the historical naming: .ass is removed, .srt/.vtt are retained.
    name = re.sub(r"\.ass$", "", os.path.basename(path), flags=re.IGNORECASE)
    base = os.path.join(parent, name)
    return base + ".report.html", base + ".report.json"


def _pick(mapping, keys, default=None):
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def _outline(value):
    if isinstance(value, (list, tuple, set, frozenset, Mapping)):
        return redact_secrets(value)
    if isinstance(value, str) and value.strip() and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value.strip()):
        return [_text(redact_secrets(value))]
    return _count(value)


def _sanitizer_fields(value=None) -> dict:
    data = _mapping(value)
    return {
        "merged_groups": _count(_pick(data, ("merged_groups", "groups_merged", "merged_group_count", "merged_groups_count", "merged", "groups"))),
        "removed_layers": _count(_pick(data, ("removed_layers", "layers_removed", "removed_layer_count", "removed_layers_count", "layer_count", "layers"))),
        "removed_vectors": _count(_pick(data, ("removed_vectors", "vectors_removed", "removed_vector_count", "removed_vectors_count", "vector_count", "vectors"))),
        "outline_styles": _outline(_pick(data, ("outline_styles", "outline_style_count", "outline_styles_count", "outline_count", "removed_outline_styles", "outline_styles_removed", "outline_style_names", "outlines"))),
    }


def _song_fields(value=None) -> dict:
    data = _mapping(value)
    timeout = _count(_pick(data, ("timeouts", "timeout", "timeout_count", "timeouts_count", "timeout_errors")))
    errors = _pick(data, ("errors", "error_count", "errors_count", "failed", "failures"), 0)
    if isinstance(errors, (Mapping, list, tuple, set, frozenset)):
        errors = redact_secrets(errors)
    else:
        errors = _count(errors)
    return {
        "groups": _count(_pick(data, ("groups", "song_groups", "group_count", "processed_groups"))),
        "translated_lines": _count(_pick(data, ("translated_lines", "lines_translated", "translated_line_count", "translated_lines_count", "line_count", "translated", "lines", "song_lines_sent", "lines_sent"))),
        "api_calls": _count(_pick(data, ("api_calls", "calls", "api_call_count", "requests"))),
        "timeout": timeout,
        "timeouts": timeout,
        "errors": errors,
        "cache_hits": _count(_pick(data, ("cache_hits", "song_cache_hits"))),
        "dedup_saved": _count(_pick(data, ("dedup_saved", "song_dedup_saved"))),
        "lines_sent": _count(_pick(data, ("lines_sent", "song_lines_sent", "translated_lines", "lines_translated"))),
    }


def _rescue_fields(value=None) -> dict:
    data = _mapping(value)
    reason = _pick(data, ("reason", "reason_text", "message", "detail"), "")
    return {
        "reason": _text(redact_secrets(reason)),
        "rescued": _count(_pick(data, ("rescued", "rescued_lines", "rescued_count", "fixed"))),
        "remaining": _count(_pick(data, ("remaining", "remaining_lines", "remaining_count", "untranslated", "still_en"))),
        "total_checked": _count(_pick(data, ("total_checked", "checked", "total", "checked_count"))),
        "signs_missed": _count(_pick(data, ("signs_missed", "signs", "signs_missed_count"))),
        "reason_code": _text(redact_secrets(_pick(data, ("reason_code", "code"), ""))),
    }


def _records(value, limit, kind="qa") -> list:
    if isinstance(value, Mapping):
        value = [value]
    elif isinstance(value, str):
        parsed = _sequence(value)
        value = parsed if parsed else [value]
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for item in value[:limit]:
        if isinstance(item, str):
            item = {"reason": item} if kind == "retry" else {"flag": item} if kind == "quality" else {"current": item} if kind == "sim" else {"text": item}
        if not isinstance(item, Mapping):
            continue
        row = redact_secrets(dict(item))
        if kind == "retry":
            row = {"reason": _text(row.get("reason")), "original": _text(row.get("original")),
                   "result": _text(row.get("result")), "success": bool(row.get("success"))}
        elif kind == "quality":
            row = {"flag": _text(row.get("flag")), "text": _text(row.get("text")), "detail": _text(row.get("detail"))}
        elif kind == "sim":
            row = {"prev": _text(row.get("prev")), "current": _text(row.get("current")),
                   "tr_sim": _float(row.get("tr_sim")), "src_sim": _float(row.get("src_sim")), "fixed": bool(row.get("fixed"))}
        else:
            for key in ("start", "style", "text", "action", "en", "reason", "stage", "event", "status", "detail", "error", "timestamp", "message"):
                if key in row:
                    row[key] = _text(row[key])
            if "score" in row:
                row["score"] = _float(row["score"])
        out.append(row)
    return out


def _styles(value) -> dict:
    result = {}
    for key, item in _mapping(value).items():
        if isinstance(item, Mapping):
            count = item.get("count", item.get("lines", 0))
            status = item.get("status", "")
        elif isinstance(item, (list, tuple)):
            count = item[0] if item else 0
            status = item[1] if len(item) > 1 else ""
        elif isinstance(item, (int, float, str)):
            count, status = item, ""
        else:
            continue
        key = _text(redact_secrets(key))
        if key:
            result[key] = (_count(count), _text(redact_secrets(status)))
    return result


class TranslationReport:
    """Tek bir bölüm/dosya için çeviri istatistiklerini toplar."""

    def __init__(self, source_file: str = "", use_journal_subfolder: bool = True,
                 subfolder: str = DEFAULT_JOURNAL_SUBFOLDER):
        self.source_file   = source_file
        self.use_journal_subfolder = bool(use_journal_subfolder)
        self.journal_subfolder = subfolder
        self.started_at    = datetime.now()

        # ── Temel sayaçlar ──────────────────────────────────────────────────
        self.total_events      = 0    # ASS dosyasındaki toplam dialogue satırı
        self.skipped_empty     = 0    # boş / sadece tag → atlandı
        self.cache_hits        = 0    # cache'den geldi, API çağrılmadı
        self.translated_lines  = 0    # API'ya gönderilen satır sayısı
        self.batch_count       = 0    # kaç batch yapıldı
        self.total_retries     = 0    # kaç kez retry tetiklendi
        self.successful_retries = 0  # retry başarıyla sonuçlandı
        self.failed_retries    = 0    # retry de başarısız kaldı

        # ── Kalite olayları ─────────────────────────────────────────────────
        # Her kayıt: {"reason": str, "original": str, "result": str, "success": bool}
        self.retries: List[dict]       = []
        # Her kayıt: {"flag": str, "text": str, "detail": str}
        self.quality_flags: List[dict] = []
        # ardışık benzerlik uyarıları
        self.consecutive_sim_events: List[dict] = []

        # ── Bağlam ──────────────────────────────────────────────────────────
        self.idioms_found: Dict[str, str] = {}   # {idiom: meaning}
        self.glossary_title: str = ""
        self.glossary_terms: int = 0
        self.glossary_terms_data: Dict[str, list] = {}  # {category: [term, ...]}
        self.mode: str = "EN"           # EN / JP / Dual
        self.series_title: str = ""

        # ── Mekanik istatistikler ────────────────────────────────────────────
        self.dedup_saved: int = 0        # DEDUP: kaç tekrar atlandı
        self.skipped_lines: int = 0      # Şarkı/Romaji/Credits: çevrilmeden geçti
        self.sign_lines: int = 0         # Signs stili: ekran yazısı satır sayısı
        self.ep_context_rows: int = 0    # Önceki bölümden yüklenen bağlam satırı
        self.ai_model: str = ""          # Kullanılan AI modeli
        self.style_breakdown: Dict[str, Tuple[int,str]] = {}  # {stil: (count, durum)}

        # ── Sonuç ───────────────────────────────────────────────────────────
        self.duration_sec: float = 0.0
        self.output_file: str = ""
        self.finalized: bool = False

        # ── Yeni kalite sayaçlari (Faz C) ───────────────────────────────────
        self.cps_violations: int = 0     # CPS > 27 olan satir sayisi
        self.color_lost_count: int = 0   # Renk tag'i kaybedilen satir sayisi
        self.timing_overlaps: int = 0    # Timing cakismasi sayisi

        # ── Post-Çeviri QA (karşılaştırma sonuçları) ─────────────────────────
        self.qa_untranslated: List[dict] = []   # [{start, style, text, score}]
        self.qa_signs_missed: List[dict] = []   # [{start, style, text, action}]
        self.qa_verify_fail:  List[dict] = []   # [{start, style, text, en, reason}]
        self.qa_stats: dict = {}                 # {ok, proper, skip, total_tr, total_en}

        # ── SongPass istatistikleri ───────────────────────────────────
        self.song_groups: int = 0        # Kac sarki grubu işlendi (OP/ED/INS)
        self.song_cache_hits: int = 0    # Song cache'den gelen grup sayisi
        self.song_dedup_saved: int = 0   # SongPass içi dedup ile atlanan satir
        self.song_lines_sent: int = 0    # SongPass API'ya giden satir
        self.sanitizer_stats = _sanitizer_fields()
        self.song_engine_stats = _song_fields()
        self.qa_rescue_stats = _rescue_fields()
        self.stage_events: List[dict] = []
        self.ai_errors: List[dict] = []

    # ── Veri toplama yöntemleri ─────────────────────────────────────────────

    @property
    def sanitizer(self):
        return self.sanitizer_stats

    @property
    def sanitizer_v2(self):
        return self.sanitizer_stats

    @property
    def song_engine(self):
        return self.song_engine_stats

    @property
    def qa_rescue(self):
        return self.qa_rescue_stats

    def _normalize(self) -> None:
        """Tolerate old/partial report objects and malformed caller data."""
        for field in ("source_file", "output_file", "mode", "series_title", "ai_model", "glossary_title"):
            setattr(self, field, _text(getattr(self, field, "")))
        for field in ("total_events", "skipped_empty", "cache_hits", "translated_lines", "batch_count",
                      "total_retries", "successful_retries", "failed_retries", "dedup_saved",
                      "skipped_lines", "sign_lines", "ep_context_rows", "glossary_terms", "cps_violations",
                      "color_lost_count", "timing_overlaps", "song_groups", "song_cache_hits",
                      "song_dedup_saved", "song_lines_sent"):
            setattr(self, field, _count(getattr(self, field, 0)))
        self.duration_sec = _float(getattr(self, "duration_sec", 0))
        self.retries = _records(getattr(self, "retries", []), 1000, "retry")
        self.quality_flags = _records(getattr(self, "quality_flags", []), 1000, "quality")
        self.consecutive_sim_events = _records(getattr(self, "consecutive_sim_events", []), 1000, "sim")
        self.qa_untranslated = _records(getattr(self, "qa_untranslated", []), 200)
        self.qa_signs_missed = _records(getattr(self, "qa_signs_missed", []), 100)
        self.qa_verify_fail = _records(getattr(self, "qa_verify_fail", []), 100)
        self.qa_stats = redact_secrets(_mapping(getattr(self, "qa_stats", {})))
        for key in ("ok", "proper", "skip", "total_tr", "total_en", "untranslated", "signs", "vfail",
                    "rescued", "remaining", "total_checked", "signs_missed"):
            if key in self.qa_stats:
                self.qa_stats[key] = _count(self.qa_stats[key])
        self.style_breakdown = _styles(getattr(self, "style_breakdown", {}))
        self.idioms_found = { _text(redact_secrets(k)): _text(redact_secrets(v))
                              for k, v in _mapping(getattr(self, "idioms_found", {})).items() }
        self.glossary_terms_data = redact_secrets(_mapping(getattr(self, "glossary_terms_data", {})))
        self.sanitizer_stats = _sanitizer_fields(getattr(self, "sanitizer_stats", {}))
        self.song_engine_stats = _song_fields(getattr(self, "song_engine_stats", {}))
        for attr, key in (("song_groups", "groups"), ("song_cache_hits", "cache_hits"),
                          ("song_dedup_saved", "dedup_saved"), ("song_lines_sent", "lines_sent")):
            if not self.song_engine_stats[key] and getattr(self, attr):
                self.song_engine_stats[key] = getattr(self, attr)
            else:
                setattr(self, attr, self.song_engine_stats[key])
        if not self.song_engine_stats["translated_lines"] and self.song_lines_sent:
            self.song_engine_stats["translated_lines"] = self.song_lines_sent
        self.qa_rescue_stats = _rescue_fields(getattr(self, "qa_rescue_stats", {}))
        nested = _mapping(self.qa_stats.get("qa_rescue"))
        if nested:
            self.qa_rescue_stats = _rescue_fields({**self.qa_rescue_stats, **nested})
        for key in ("reason", "rescued", "remaining", "total_checked", "signs_missed", "reason_code"):
            if key in self.qa_stats and not self.qa_rescue_stats[key]:
                self.qa_rescue_stats[key] = self.qa_stats[key]
        self.stage_events = _records(getattr(self, "stage_events", []), 1000, "event")
        self.ai_errors = _records(getattr(self, "ai_errors", []), 1000, "event")

    def set_totals(self, total_events: int) -> None:
        self.total_events = _count(total_events)

    def add_cache_hit(self, count: int = 1) -> None:
        self.cache_hits = _count(self.cache_hits) + _count(count)

    def add_skipped(self, count: int = 1) -> None:
        self.skipped_empty = _count(self.skipped_empty) + _count(count)

    def add_translated(self, count: int = 1) -> None:
        self.translated_lines = _count(self.translated_lines) + _count(count)

    def add_batch(self, count: int = 1) -> None:
        self.batch_count = _count(self.batch_count) + _count(count)

    def add_retry(
        self,
        original_text: str,
        reason: str,
        succeeded: bool,
        result_text: str = "",
    ) -> None:
        self.total_retries = _count(self.total_retries) + 1
        if succeeded:
            self.successful_retries = _count(self.successful_retries) + 1
        else:
            self.failed_retries = _count(self.failed_retries) + 1
        if not isinstance(self.retries, list):
            self.retries = []
        self.retries.append({
            "reason":   _text(redact_secrets(reason)),
            "original": _text(redact_secrets(original_text))[:120],
            "result":   _text(redact_secrets(result_text))[:120],
            "success":  bool(succeeded),
        })

    def add_quality_flag(self, flag: str, text: str, detail: str = "") -> None:
        """
        flag: "jp_chars" | "censored" | "too_short" | "consecutive_sim" | "empty"
        """
        if not isinstance(self.quality_flags, list):
            self.quality_flags = []
        self.quality_flags.append({
            "flag":   _text(redact_secrets(flag)),
            "text":   _text(redact_secrets(text))[:120],
            "detail": _text(redact_secrets(detail))[:120],
        })

    def add_consecutive_sim(
        self,
        prev_tr: str,
        curr_tr: str,
        sim_score: float,
        src_sim: float,
        fixed: bool,
    ) -> None:
        if not isinstance(self.consecutive_sim_events, list):
            self.consecutive_sim_events = []
        self.consecutive_sim_events.append({
            "prev":     _text(redact_secrets(prev_tr))[:100],
            "current":  _text(redact_secrets(curr_tr))[:100],
            "tr_sim":   round(_float(sim_score), 3),
            "src_sim":  round(_float(src_sim), 3),
            "fixed":    bool(fixed),
        })

    def set_idioms(self, idioms: Dict[str, str]) -> None:
        self.idioms_found = redact_secrets(dict(list(_mapping(idioms).items())[:50]))  # maks 50

    def set_glossary(self, title: str, term_count: int, terms_data: dict = None) -> None:
        self.glossary_title = _text(redact_secrets(title))
        self.glossary_terms = _count(term_count)
        if terms_data:
            self.glossary_terms_data = redact_secrets(_mapping(terms_data))

    # ── Mekanik istatistik yöntemleri ──────────────────────────────────────

    def set_dedup_saved(self, count: int) -> None:
        """DEDUP aşamasında atlanan tekrar satır sayısı."""
        self.dedup_saved = _count(count)

    def set_skipped_lines(self, count: int) -> None:
        """Şarkı/Romaji/Credits nedeniyle çevrilmeden geçen satır sayısı."""
        self.skipped_lines = _count(count)

    def set_sign_count(self, count: int) -> None:
        """Signs stili (ekran yazısı) satır sayısı."""
        self.sign_lines = _count(count)

    def set_ep_context(self, rows: int) -> None:
        """Önceki bölümden yüklenen bağlam satırı sayısı."""
        self.ep_context_rows = _count(rows)

    def set_ai_model(self, model: str) -> None:
        """Kullanılan AI model adını kaydeder."""
        self.ai_model = _text(redact_secrets(model))

    def set_style_breakdown(self, breakdown: Dict[str, Tuple[int, str]]) -> None:
        """Stil bazında satır dağılımı: {stil_adı: (satır_sayısı, durum)}
        durum: 'translated' | 'sign' | 'skipped' | 'song'
        """
        self.style_breakdown = _styles(breakdown)

    def add_cps_violation(self, count: int = 1) -> None:
        """CPS > 27 olan her satır için bir kez çağır."""
        self.cps_violations = _count(self.cps_violations) + _count(count)

    def add_color_lost(self, count: int = 1) -> None:
        """Kaynak renk tag'inin çeviride kaybolduğu satır sayısı."""
        self.color_lost_count = _count(self.color_lost_count) + _count(count)

    def add_timing_overlap(self, count: int = 1) -> None:
        """Timing cakismasi (overlap) sayisi."""
        self.timing_overlaps = _count(self.timing_overlaps) + _count(count)

    # ── SongPass istatistik yöntemleri ──────────────────────────────

    def add_song_group(self, cache_hit: bool = False) -> None:
        """Bir sarki grubu (OP/ED/INS) işlendi."""
        self._normalize()
        self.song_groups += 1
        self.song_engine_stats["groups"] = self.song_groups
        if cache_hit:
            self.song_cache_hits += 1
            self.song_engine_stats["cache_hits"] = self.song_cache_hits

    def add_song_dedup(self, count: int = 1) -> None:
        """SongPass içi dedup ile atlanan satir sayısı."""
        self._normalize()
        self.song_dedup_saved += _count(count)
        self.song_engine_stats["dedup_saved"] = self.song_dedup_saved

    def add_song_lines_sent(self, count: int = 1) -> None:
        """SongPass'te API'ya gönderilen satir sayısı."""
        self._normalize()
        self.song_lines_sent += _count(count)
        self.song_engine_stats["lines_sent"] = self.song_lines_sent
        self.song_engine_stats["translated_lines"] = self.song_lines_sent

    def set_sanitizer_stats(self, merged_groups=None, removed_layers=None, removed_vectors=None,
                            outline_styles=None, **stats) -> None:
        """Sanitizer-V2 özetini kaydeder; eski çağrıları etkilemez."""
        if isinstance(merged_groups, Mapping) or (isinstance(merged_groups, str) and merged_groups.strip().startswith("{")):
            stats = {**_mapping(merged_groups), **stats}
            merged_groups = None
        if isinstance(stats.get("stats"), (Mapping, str)):
            stats = {**_mapping(stats.pop("stats")), **stats}
        data = _mapping(getattr(self, "sanitizer_stats", {}))
        values = {"merged_groups": merged_groups, "removed_layers": removed_layers,
                  "removed_vectors": removed_vectors, "outline_styles": outline_styles}
        data.update({k: v for k, v in values.items() if v is not None})
        data.update(stats)
        for canonical, aliases in {
            "merged_groups": ("groups_merged", "merged_group_count", "merged_groups_count", "merged", "groups"),
            "removed_layers": ("layers_removed", "removed_layer_count", "removed_layers_count", "layer_count", "layers"),
            "removed_vectors": ("vectors_removed", "removed_vector_count", "removed_vectors_count", "vector_count", "vectors"),
            "outline_styles": ("outline_style_count", "outline_styles_count", "outline_count", "removed_outline_styles", "outline_styles_removed", "outline_style_names", "outlines"),
        }.items():
            if any(key in stats for key in aliases):
                data[canonical] = _pick(stats, aliases)
        self.sanitizer_stats = _sanitizer_fields(data)

    def set_song_engine_stats(self, groups=None, translated_lines=None, api_calls=None,
                              timeout=None, errors=None, **stats) -> None:
        """SongEngine özetini kaydeder; SongPass sayaçlarıyla uyumludur."""
        if isinstance(groups, Mapping) or (isinstance(groups, str) and groups.strip().startswith("{")):
            stats = {**_mapping(groups), **stats}
            groups = None
        if isinstance(stats.get("stats"), (Mapping, str)):
            stats = {**_mapping(stats.pop("stats")), **stats}
        data = _mapping(getattr(self, "song_engine_stats", {}))
        values = {"groups": groups, "translated_lines": translated_lines, "api_calls": api_calls,
                  "timeout": timeout, "errors": errors}
        data.update({k: v for k, v in values.items() if v is not None})
        data.update(stats)
        for canonical, aliases in {
            "groups": ("song_groups", "group_count", "processed_groups"),
            "translated_lines": ("lines_translated", "translated_line_count", "translated_lines_count", "line_count", "translated", "lines"),
            "api_calls": ("calls", "api_call_count", "requests"),
            "timeout": ("timeouts", "timeout_count", "timeouts_count", "timeout_errors"),
            "errors": ("error_count", "errors_count", "failed", "failures"),
            "cache_hits": ("song_cache_hits",), "dedup_saved": ("song_dedup_saved",),
            "lines_sent": ("song_lines_sent",),
        }.items():
            if any(key in stats for key in aliases):
                data[canonical] = _pick(stats, aliases)
        if "timeouts" in stats:
            data["timeout"] = stats["timeouts"]
        elif "timeout" in values and timeout is not None:
            data["timeouts"] = timeout
        if "lines_sent" in stats and "translated_lines" not in stats and translated_lines is None:
            data["translated_lines"] = stats["lines_sent"]
        if (translated_lines is not None or any(k in stats for k in ("translated_lines", "lines_translated", "translated_line_count", "translated_lines_count", "line_count", "translated", "lines"))) and "lines_sent" not in stats:
            data["lines_sent"] = data["translated_lines"]
        self.song_engine_stats = _song_fields(data)
        self.song_groups = self.song_engine_stats["groups"]
        self.song_cache_hits = self.song_engine_stats["cache_hits"]
        self.song_dedup_saved = self.song_engine_stats["dedup_saved"]
        self.song_lines_sent = self.song_engine_stats["lines_sent"]

    def set_qa_rescue_stats(self, reason=None, rescued=None, remaining=None, **stats) -> None:
        """QA-Rescue sebebini ve kurtarılan/kalan satır sayılarını kaydeder."""
        if isinstance(reason, Mapping):
            stats = {**_mapping(reason), **stats}
            reason = None
        elif isinstance(reason, str) and reason.strip().startswith("{"):
            stats = {**_mapping(reason), **stats}
            reason = None
        if isinstance(reason, (int, float)) and isinstance(rescued, (int, float)):
            reason, rescued, remaining = (remaining if isinstance(remaining, str) else None), reason, rescued
        data = _mapping(getattr(self, "qa_rescue_stats", {}))
        values = {"reason": reason, "rescued": rescued, "remaining": remaining}
        data.update({k: v for k, v in values.items() if v is not None})
        data.update(stats)
        for canonical, aliases in {"reason": ("reason_text", "message", "detail"),
                                   "rescued": ("rescued_lines", "rescued_count", "fixed"),
                                   "remaining": ("remaining_lines", "remaining_count", "untranslated", "still_en"),
                                   "total_checked": ("checked", "total", "checked_count"), "signs_missed": ("signs", "signs_missed_count"),
                                   "reason_code": ("code",)}.items():
            if any(key in stats for key in aliases):
                data[canonical] = _pick(stats, aliases)
        self.qa_rescue_stats = _rescue_fields(data)

    def add_stage_event(self, stage="", event="", detail="", status="", **fields) -> None:
        """İşlem aşaması olayını, isteğe bağlı süre ve durumla kaydeder."""
        if isinstance(stage, Mapping):
            fields = {**stage, **fields}
            stage = ""
        if isinstance(event, Mapping):
            fields = {**event, **fields}
            event = ""
        if isinstance(detail, Mapping):
            fields = {**detail, **fields}
            detail = ""
        stage = _pick(fields, ("stage", "name"), stage)
        event = _pick(fields, ("event", "message", "action"), event)
        detail = _pick(fields, ("detail", "details", "description"), detail)
        status = _pick(fields, ("status", "state"), status or event)
        row = {"stage": stage, "event": event, "status": status, "detail": detail,
               "message": _pick(fields, ("message",), event),
               "timestamp": _pick(fields, ("timestamp", "time"), datetime.now().isoformat(timespec="seconds"))}
        for key, value in fields.items():
            if key not in ("stage", "name", "event", "message", "action", "detail", "details", "description", "status", "state", "timestamp", "time"):
                row[key] = value
        if not isinstance(self.stage_events, list):
            self.stage_events = []
        self.stage_events.append(redact_secrets(row))

    def add_ai_error(self, stage="", error="", detail="", **fields) -> None:
        """AI hata metnini yalnızca gizlenmiş biçimde kaydeder."""
        if isinstance(stage, Mapping):
            fields = {**stage, **fields}
            stage = ""
        elif isinstance(stage, BaseException) and not error:
            error, stage = stage, ""
        elif isinstance(stage, str) and not error and not fields and not detail:
            error = stage
        if isinstance(error, Mapping):
            fields = {**error, **fields}
            error = ""
        if isinstance(detail, Mapping):
            fields = {**detail, **fields}
            detail = ""
        stage = _pick(fields, ("stage", "name", "engine"), stage)
        error = _pick(fields, ("error", "exception", "message"), error)
        detail = _pick(fields, ("detail", "details", "description"), detail)
        row = {"stage": stage, "error": _text(error), "detail": detail,
               "message": _pick(fields, ("message",), _text(error)),
               "timestamp": _pick(fields, ("timestamp", "time"), datetime.now().isoformat(timespec="seconds"))}
        if isinstance(error, BaseException):
            row["type"] = type(error).__name__
            row["error_type"] = type(error).__name__
        for key, value in fields.items():
            if key not in ("stage", "name", "engine", "error", "exception", "message", "detail", "details", "description", "timestamp", "time"):
                row[key] = value
        if not isinstance(self.ai_errors, list):
            self.ai_errors = []
        self.ai_errors.append(redact_secrets(row))

    # ── Post-Çeviri QA metodları ───────────────────────────────────────────

    def set_qa_untranslated(self, items: list) -> None:
        """Hâlâ İngilizce kalmış satırlar [{start,style,text,score}]"""
        self.qa_untranslated = _records(items, 200)

    def set_qa_signs_missed(self, items: list) -> None:
        """Comment yapılmış ama çevrilmemiş sign satırları [{start,style,text,action}]"""
        self.qa_signs_missed = _records(items, 100)

    def set_qa_verify_fail(self, items: list) -> None:
        """translation_verifier reddeden satırlar [{start,style,text,en,reason,score}]"""
        self.qa_verify_fail = _records(items, 100)

    def set_qa_stats(self, stats: dict) -> None:
        """Genel QA istatistikleri {ok,proper,skip,total_tr,total_en,untranslated,...}"""
        data = _mapping(stats)
        self.qa_stats = redact_secrets(data)
        nested = _mapping(data.get("qa_rescue"))
        rescue = {key: data[key] for key in ("reason", "rescued", "remaining", "total_checked", "signs_missed", "reason_code") if key in data}
        if nested or rescue:
            self.set_qa_rescue_stats({**rescue, **nested})

    def finalize(
        self,
        output_file: str = "",
        duration_sec: float = 0.0,
        mode: str = "EN",
        series_title: str = "",
        use_journal_subfolder: Optional[bool] = None,
        output_path: Optional[str] = None,
        subfolder: Optional[str] = None,
    ) -> None:
        self.output_file  = _text(output_path if output_path is not None else output_file)
        self.duration_sec = _float(duration_sec)
        self.mode         = _text(mode)
        self.series_title = _text(series_title)
        if use_journal_subfolder is not None:
            self.use_journal_subfolder = bool(use_journal_subfolder)
        if subfolder is not None:
            self.journal_subfolder = subfolder
        self.finalized    = True

    def report_paths(self, use_journal_subfolder: Optional[bool] = None,
                     subfolder: Optional[str] = None) -> Tuple[str, str]:
        return report_file_paths(self.output_file,
                                 self.use_journal_subfolder if use_journal_subfolder is None else use_journal_subfolder,
                                 self.journal_subfolder if subfolder is None else subfolder)

    # ── HTML üretimi ────────────────────────────────────────────────────────

    def _build_engine_sections(self) -> str:
        self._normalize()
        sanitizer = self.sanitizer_stats
        song = self.song_engine_stats

        def value(item):
            if isinstance(item, Mapping):
                return f"{len(item)} ({', '.join(_text(k) for k in item)})" if item else "0"
            if isinstance(item, (list, tuple)):
                return f"{len(item)} ({', '.join(_text(v) for v in item)})" if item else "0"
            return _text(item)

        def cards(items):
            return ''.join(f'<div class="card"><div class="card-val">{_escape(value(val))}</div>'
                           f'<div class="card-label">{_escape(label)}</div></div>' for label, val in items)

        def event_rows(events, error=False):
            if not events:
                return '<tr><td colspan="4" style="opacity:.5">Veri yok</td></tr>'
            rows = []
            for event in events[:100]:
                event = _mapping(event)
                fields = (event.get("stage", ""), event.get("error", "") if error else
                          (event.get("event", "") or event.get("status", "") or event.get("message", "")),
                          event.get("detail", ""), event.get("timestamp", ""))
                rows.append('<tr>' + ''.join(f'<td>{_escape(field)}</td>' for field in fields) + '</tr>')
            return ''.join(rows)

        return f"""
  <h2>🧹 Sanitizer-V2 — Temizlik Özeti</h2>
  <div class="cards">{cards((('Birleştirilen Gruplar', sanitizer['merged_groups']),
                               ('Kaldırılan Katmanlar', sanitizer['removed_layers']),
                               ('Kaldırılan Vektörler', sanitizer['removed_vectors']),
                               ('Outline Stilleri / Dış Çizgi Stilleri', sanitizer['outline_styles'])))}</div>
  <h2>🎵 SongEngine — Şarkı Motoru Özeti</h2>
  <div class="cards">{cards((('Şarkı Grupları', song['groups']), ('Çevrilen Satırlar', song['translated_lines']),
                               ('API Çağrıları', song['api_calls']), ('Zaman Aşımı / Timeout', song['timeout']),
                               ('Hatalar', song['errors'])))}</div>
  <h2>📋 Aşama Olayları</h2>
  <div class="table-wrap"><table><tr><th>Aşama</th><th>Olay / Durum</th><th>Detay</th><th>Zaman</th></tr>
    {event_rows(self.stage_events)}</table></div>
  <h2>🤖 AI Hataları</h2>
  <div class="table-wrap"><table><tr><th>Aşama</th><th>Hata</th><th>Detay</th><th>Zaman</th></tr>
    {event_rows(self.ai_errors, True)}</table></div>
  """

    def _build_qa_rescue_section(self) -> str:
        stats = _rescue_fields(self.qa_rescue_stats)
        reason = stats["reason"] or "Veri yok / çalıştırılmadı"
        return f"""
  <h2>🩺 QA-Rescue — Kurtarma Özeti</h2>
  <div class="cards">
    <div class="card"><div class="card-val" style="font-size:1rem">{_escape(reason)}</div><div class="card-label">Sebep</div></div>
    <div class="card"><div class="card-val">{stats['rescued']}</div><div class="card-label">Kurtarılan</div></div>
    <div class="card"><div class="card-val">{stats['remaining']}</div><div class="card-label">Kalan</div></div>
    <div class="card"><div class="card-val">{stats['total_checked']}</div><div class="card-label">Kontrol Edilen</div></div>
    <div class="card"><div class="card-val">{stats['signs_missed']}</div><div class="card-label">Kaçırılan Sign</div></div>
  </div>"""

    def _build_qa_section(self) -> str:
        """Post-çeviri QA bölümünü HTML olarak üretir."""
        self._normalize()
        rescue = self._build_qa_rescue_section()
        if not self.qa_stats and not self.qa_untranslated and not self.qa_signs_missed and not self.qa_verify_fail:
            return rescue

        s = self.qa_stats
        total_tr = _count(s.get('total_tr', 0))
        total_en = _count(s.get('total_en', 0))
        ok       = _count(s.get('ok', 0))
        proper   = _count(s.get('proper', 0))
        skip     = _count(s.get('skip', 0))
        untr     = len(self.qa_untranslated)
        signs    = len(self.qa_signs_missed)
        vfail    = len(self.qa_verify_fail)

        # Başarı yüzdesi (skip harici, proper dahil)
        real_total = ok + proper + untr
        pct = f"{ok/(real_total)*100:.1f}%" if real_total else "—"

        # Genel skoru belirle
        qa_score_color = ("#4ade80" if untr == 0 and signs == 0 and vfail == 0
                          else "#facc15" if untr < 20 and signs < 5
                          else "#f87171")

        def _esc(t): return _escape(t)

        def rows_untr():
            if not self.qa_untranslated:
                return '<tr><td colspan="4" style="opacity:.5;text-align:center">Çevrilmemiş satır bulunamadı ✅</td></tr>'
            out = []
            for i, it in enumerate(self.qa_untranslated[:100], 1):
                score = _float(it.get('score', 0))
                sc_col = "#f87171" if score < 0.1 else "#facc15"
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td style="color:#64748b;font-size:.75rem">{_esc(it.get("start",""))}</td>'
                    f'<td style="color:#94a3b8;font-size:.75rem">{_esc(it.get("style",""))}</td>'
                    f'<td style="color:#e2e8f0">{_esc(it.get("text","")[:100])}'
                    f'<br><small style="color:{sc_col}">tr_skor={score:.2f}</small></td>'
                    f'</tr>'
                )
            if len(self.qa_untranslated) > 100:
                out.append(f'<tr><td colspan="4" style="opacity:.5;text-align:center">... ve {len(self.qa_untranslated)-100} adet daha</td></tr>')
            return ''.join(out)

        def rows_signs():
            if not self.qa_signs_missed:
                return '<tr><td colspan="3" style="opacity:.5;text-align:center">Kaçırılan sign yok ✅</td></tr>'
            out = []
            for i, it in enumerate(self.qa_signs_missed[:50], 1):
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td style="color:#64748b;font-size:.75rem">{_esc(it.get("start",""))}</td>'
                    f'<td style="color:#e2e8f0">{_esc(it.get("text","")[:100])}'
                    f'<br><small style="color:#60a5fa">{_esc(it.get("action",""))}</small></td>'
                    f'</tr>'
                )
            if len(self.qa_signs_missed) > 50:
                out.append(f'<tr><td colspan="3" style="opacity:.5;text-align:center">... ve {len(self.qa_signs_missed)-50} adet daha</td></tr>')
            return ''.join(out)

        def rows_vfail():
            if not self.qa_verify_fail:
                return '<tr><td colspan="5" style="opacity:.5;text-align:center">Doğrulama sorunu yok ✅</td></tr>'
            out = []
            for i, it in enumerate(self.qa_verify_fail[:50], 1):
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td style="color:#64748b;font-size:.75rem">{_esc(it.get("start",""))}</td>'
                    f'<td style="color:#e2e8f0">{_esc(it.get("text","")[:80])}</td>'
                    f'<td style="color:#94a3b8;font-size:.75rem">{_esc(it.get("en","")[:80])}</td>'
                    f'<td style="color:#f87171;font-size:.75rem">{_esc(it.get("reason",""))}'
                    f'<br><small style="color:#64748b">skor={_float(it.get("score",0)):.2f}</small></td>'
                    f'</tr>'
                )
            if len(self.qa_verify_fail) > 50:
                out.append(f'<tr><td colspan="5" style="opacity:.5;text-align:center">... ve {len(self.qa_verify_fail)-50} adet daha</td></tr>')
            return ''.join(out)

        untr_badge = (f'<span style="background:#f8717122;color:#f87171;border:1px solid #f8717155;padding:2px 8px;border-radius:12px;font-size:.75rem;font-weight:600">{untr} sorun</span>'
                      if untr > 0 else '<span style="background:#4ade8022;color:#4ade80;border:1px solid #4ade8055;padding:2px 8px;border-radius:12px;font-size:.75rem;font-weight:600">Temiz ✅</span>')
        signs_badge = (f'<span style="background:#f5900a22;color:#f59e0b;border:1px solid #f59e0b55;padding:2px 8px;border-radius:12px;font-size:.75rem;font-weight:600">{signs} kaçırılan sign</span>'
                       if signs > 0 else '<span style="background:#4ade8022;color:#4ade80;border:1px solid #4ade8055;padding:2px 8px;border-radius:12px;font-size:.75rem;font-weight:600">Temiz ✅</span>')

        return rescue + f"""
  <h2 style="margin-top:2.5rem">🔎 Post-Çeviri Kalite Doğrulama
    <span class="tag" style="color:{qa_score_color}">QA Analizi</span>
  </h2>

  <!-- QA İstatistik Kartları -->
  <div class="cards" style="grid-template-columns:repeat(auto-fill,minmax(130px,1fr));margin-bottom:1.5rem">
    <div class="card">
      <div class="card-val" style="color:#e2e8f0">{total_tr}</div>
      <div class="card-label">TR Toplam Event</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#e2e8f0">{total_en}</div>
      <div class="card-label">EN Toplam Event</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#4ade80">{ok}</div>
      <div class="card-label">✅ Çevrilmiş <span class="tag">{pct}</span></div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#818cf8">{proper}</div>
      <div class="card-label">🌐 Özel İsim (Doğru)</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#94a3b8">{skip}</div>
      <div class="card-label">⏭️ Skip (drawing/kara)</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:{'#f87171' if untr > 0 else '#4ade80'}">{untr}</div>
      <div class="card-label">❌ Çevrilmemiş</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:{'#f59e0b' if signs > 0 else '#4ade80'}">{signs}</div>
      <div class="card-label">💬 Kaçırılan Sign</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:{'#f97316' if vfail > 0 else '#4ade80'}">{vfail}</div>
      <div class="card-label">🔍 Kalite Sorunu</div>
    </div>
  </div>

  <!-- Çevrilmemiş Satırlar -->
  <div style="display:flex;align-items:center;gap:.75rem;margin-bottom:.75rem">
    <b style="color:#f87171">❌ Çevrilmemiş Satırlar</b> {untr_badge}
  </div>
  <div class="table-wrap" style="margin-bottom:1.5rem">
    <table>
      <tr><th>#</th><th>Zaman</th><th>Stil</th><th>Ham Metin</th></tr>
      {rows_untr()}
    </table>
  </div>

  <!-- Kaçırılan Sign'lar -->
  <div style="display:flex;align-items:center;gap:.75rem;margin-bottom:.75rem">
    <b style="color:#f59e0b">💬 Kaçırılan Sign / Ekran Yazısı</b> {signs_badge}
    <small style="color:#64748b">— Comment yapılmış ama çevrilmemiş</small>
  </div>
  <div class="table-wrap" style="margin-bottom:1.5rem">
    <table>
      <tr><th>#</th><th>Zaman</th><th>Metin / Aksiyon</th></tr>
      {rows_signs()}
    </table>
  </div>

  <!-- Doğrulama Başarısızları -->
  <h2 style="margin-top:1.5rem">🔍 Çeviri Kalite Sorunları
    <span class="tag">{vfail} adet</span>
  </h2>
  <div class="table-wrap" style="margin-bottom:1.5rem">
    <table>
      <tr><th>#</th><th>Zaman</th><th>TR Çeviri</th><th>EN Kaynak</th><th>Sebep</th></tr>
      {rows_vfail()}
    </table>
  </div>"""

    def _score(self) -> int:
        self._normalize()
        sim_issues = len(self.consecutive_sim_events)
        sim_fixed = sum(1 for event in self.consecutive_sim_events if event.get("fixed"))
        penalty = (self.failed_retries * 8 + (sim_issues - sim_fixed) * 5
                   + len(self.quality_flags) * 3 + min(self.cps_violations * 4, 20)
                   + min(self.color_lost_count * 3, 12) + min(self.timing_overlaps * 5, 15))
        return max(0, min(100, 100 - penalty))

    def to_dict(self) -> dict:
        """Machine-readable snapshot, shared with the QA companion updater."""
        self._normalize()
        sim_issues = len(self.consecutive_sim_events)
        sim_fixed = sum(1 for event in self.consecutive_sim_events if event.get("fixed"))
        data = {
            "source_file": os.path.basename(self.source_file or ""),
            "output_file": os.path.basename(self.output_file or ""),
            "series_title": self.series_title, "mode": self.mode, "ai_model": self.ai_model,
            "generated_at": datetime.now().isoformat(), "duration_sec": round(self.duration_sec, 2),
            "total_events": self.total_events, "skipped_empty": self.skipped_empty,
            "cache_hits": self.cache_hits, "translated_lines": self.translated_lines,
            "batch_count": self.batch_count, "dedup_saved": self.dedup_saved,
            "skipped_lines": self.skipped_lines, "sign_lines": self.sign_lines,
            "ep_context_rows": self.ep_context_rows,
            "total_retries": self.total_retries, "successful_retries": self.successful_retries,
            "failed_retries": self.failed_retries, "retries": self.retries,
            "quality_flags": len(self.quality_flags), "quality_flag_details": self.quality_flags,
            "cps_violations": self.cps_violations, "color_lost": self.color_lost_count,
            "timing_overlaps": self.timing_overlaps, "sim_events": sim_issues,
            "sim_fixed": sim_fixed, "consecutive_sim_events": self.consecutive_sim_events,
            "score": self._score(), "qa_stats": self.qa_stats,
            "qa_untranslated": self.qa_untranslated, "qa_signs_missed": self.qa_signs_missed,
            "qa_verify_fail": self.qa_verify_fail, "qa_rescue": self.qa_rescue_stats,
            "qa_rescue_stats": self.qa_rescue_stats,
            "style_breakdown": {k: {"count": v[0], "status": v[1]} for k, v in self.style_breakdown.items()},
            "idioms_found": self.idioms_found, "glossary_title": self.glossary_title,
            "glossary_terms": self.glossary_terms, "glossary_terms_data": self.glossary_terms_data,
            "song_groups": self.song_groups, "song_cache_hits": self.song_cache_hits,
            "song_dedup_saved": self.song_dedup_saved, "song_lines_sent": self.song_lines_sent,
            "sanitizer_stats": self.sanitizer_stats, "sanitizer": self.sanitizer_stats,
            "sanitizer_v2": self.sanitizer_stats, "sanitizer_v2_stats": self.sanitizer_stats,
            "song_engine_stats": self.song_engine_stats,
            "song_engine": self.song_engine_stats, "stage_events": self.stage_events, "ai_errors": self.ai_errors,
        }
        return redact_secrets(data)

    def save(self, use_journal_subfolder: Optional[bool] = None,
             subfolder: Optional[str] = None) -> Optional[str]:
        """HTML + JSON raporlarını günlük klasörüne (varsayılan) UTF-8 yazar."""
        self._normalize()
        if not self.output_file:
            return None
        if use_journal_subfolder is None:
            use_journal_subfolder = self.use_journal_subfolder
        folder = self.journal_subfolder if subfolder is None else subfolder
        report_path, json_report_path = self.report_paths(use_journal_subfolder, folder)
        try:
            if use_journal_subfolder:
                resolve_report_output_dir(self.output_file, folder)
            else:
                os.makedirs(os.path.dirname(report_path), exist_ok=True)
        except Exception as exc:
            print(f"[Report] Rapor klasörü oluşturulamadı: {type(exc).__name__}")
            return None
        try:
            data = self.to_dict()
            html_content = self._build_html()
        except Exception as exc:
            print(f"[Report] Rapor verisi hazırlanamadı: {type(exc).__name__}")
            return None
        html_ok = True
        try:
            with open(report_path, "w", encoding="utf-8") as handle:
                handle.write(html_content)
        except Exception as exc:
            html_ok = False
            print(f"[Report] HTML kaydedilemedi: {type(exc).__name__}")
        try:
            with open(json_report_path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2, allow_nan=False)
        except Exception as exc:
            print(f"[Report] JSON kaydedilemedi: {type(exc).__name__}")
        return report_path if html_ok else None

    def _pct(self, part: int, total: int) -> str:
        part, total = _count(part), _count(total)
        if not total:
            return "0%"
        return f"{part / total * 100:.1f}%"

    def _build_html(self) -> str:
        self._normalize()
        # ── Hesaplamalar────────────────────────────────────────────────────
        api_lines      = self.translated_lines
        cache_pct      = self._pct(self.cache_hits, self.total_events)
        retry_rate     = self._pct(self.total_retries, api_lines) if api_lines else "0%"
        quality_issues = len(self.quality_flags)
        sim_issues     = len(self.consecutive_sim_events)
        sim_fixed      = sum(1 for e in self.consecutive_sim_events if e.get("fixed"))
        duration_str   = (f"{int(self.duration_sec // 60)}d {int(self.duration_sec % 60)}s"
                          if self.duration_sec >= 60
                          else f"{self.duration_sec:.1f}s")

        # HTML ve JSON aynı skor hesabını kullanır.
        score = self._score()
        score_color = ("#4ade80" if score >= 85 else
                       "#facc15" if score >= 65 else "#f87171")

        # ── Hız istatistiği ──────────────────────────────────────────
        lines_per_min = (
            round(self.translated_lines / (self.duration_sec / 60), 1)
            if self.duration_sec > 0 else 0
        )
        speed_str = f"{lines_per_min} satır/dk" if lines_per_min else "—"

        # ── API Tasarıuf Hesabı ───────────────────────────────────
        # Dedup + Cache + SongCache + SongDedup = toplam atlanan
        total_saved  = self.dedup_saved + self.cache_hits + self.song_cache_hits + self.song_dedup_saved
        total_possible = self.total_events or 1
        api_savings_pct = f"{total_saved / total_possible * 100:.1f}%"

        fname = os.path.basename(self.output_file)
        src_fname = os.path.basename(self.source_file) if self.source_file else "—"
        generated_at = datetime.now().strftime("%d.%m.%Y %H:%M")

        # ── Flag badge renkler ──────────────────────────────────────────────
        FLAG_LABELS = {
            "jp_chars":        ("🈲 Japonca",      "#f97316"),
            "censored":        ("🤐 Sansür",        "#a78bfa"),
            "too_short":       ("✂️ Kısa",           "#60a5fa"),
            "consecutive_sim": ("🔁 Tekrar",        "#facc15"),
            "empty":           ("⭕ Boş",            "#f87171"),
            # [Aşama 1]
            "cps_critical":    ("⚡ Çok Hızlı CPS", "#ef4444"),
            "cpl_long":        ("📏 Uzun Satır",     "#f59e0b"),
            # [Aşama 2]
            "color_lost":      ("🎨 Renk Kaybı",    "#c084fc"),
            # [Aşama 3]
            "timing_overlap":  ("⏱️ Timing Çakışma", "#f43f5e"),
        }

        def flag_badge(flag: str) -> str:
            label, color = FLAG_LABELS.get(flag, (flag, "#94a3b8"))
            return (f'<span style="background:{color}22;color:{color};'
                    f'border:1px solid {color}55;padding:2px 8px;border-radius:12px;'
                    f'font-size:0.75rem;font-weight:600">{_escape(label)}</span>')

        def rows_retries() -> str:
            if not self.retries:
                return '<tr><td colspan="4" style="opacity:.5;text-align:center">Retry olayı yok</td></tr>'
            out = []
            for i, r in enumerate(self.retries[:100], 1):
                status = ('✅ Düzeltildi' if r.get("success") else '❌ Başarısız')
                sc = "#4ade80" if r.get("success") else "#f87171"
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td style="color:#60a5fa">{_escape(r.get("reason", ""))}</td>'
                    f'<td style="color:#e2e8f0">{_escape(r.get("original", ""))}</td>'
                    f'<td style="color:{sc}">{status}</td>'
                    f'</tr>'
                )
            return "".join(out)

        def rows_quality() -> str:
            if not self.quality_flags:
                return '<tr><td colspan="3" style="opacity:.5;text-align:center">Kalite bayrağı yok</td></tr>'
            out = []
            for i, q in enumerate(self.quality_flags[:100], 1):
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td>{flag_badge(q.get("flag", ""))}</td>'
                    f'<td style="color:#e2e8f0">{_escape(q.get("text", ""))}'
                    f'<br><small style="color:#64748b">{_escape(q.get("detail", ""))}</small></td>'
                    f'</tr>'
                )
            return "".join(out)

        def rows_sim() -> str:
            if not self.consecutive_sim_events:
                return '<tr><td colspan="4" style="opacity:.5;text-align:center">Ardışık benzerlik olayı yok</td></tr>'
            out = []
            for i, e in enumerate(self.consecutive_sim_events[:100], 1):
                fixed_str = '✅ Düzeltildi' if e.get("fixed") else '⚠️ Korundu'
                fc = "#4ade80" if e.get("fixed") else "#facc15"
                out.append(
                    f'<tr>'
                    f'<td style="color:#94a3b8">{i}</td>'
                    f'<td style="color:#e2e8f0">{_escape(e.get("prev", ""))}</td>'
                    f'<td style="color:#e2e8f0">{_escape(e.get("current", ""))}</td>'
                    f'<td><span style="color:{fc}">{fixed_str}</span>'
                    f'<br><small style="color:#64748b">TR={_float(e.get("tr_sim")):.0%} SRC={_float(e.get("src_sim")):.0%}</small></td>'
                    f'</tr>'
                )
            return "".join(out)

        def idiom_pills() -> str:
            if not self.idioms_found:
                return '<span style="opacity:.5">Bu dosyada deyim/atasözü tespit edilmedi.</span>'
            pills = []
            for idiom, meaning in list(self.idioms_found.items())[:50]:
                # Tanımı max 80 karaktere kırp, temiz son nokta
                short_meaning = meaning[:80].rsplit(' ', 1)[0] if len(meaning) > 80 else meaning
                short_meaning = short_meaning.rstrip('.,;')
                pills.append(
                    f'<span class="pill">'
                    f'<b style="color:#818cf8">{_escape(idiom)}</b>'
                    f' → {_escape(short_meaning)}'
                    f'</span>'
                )
            return ' '.join(pills)

        _GLOSS_CATS = [
            ('characters',    '👥 Karakterler',      '#34d399'),
            ('organizations', '🏢 Gruplar/Kurumlar', '#f59e0b'),
            ('skills',        '⚔️ Beceriler',         '#60a5fa'),
            ('locations',     '📍 Konumlar',          '#f59e0b'),
            ('items',         '🗡️ Eşyalar/Silahlar',  '#f87171'),
            ('terminology',   '📖 Özel Terimler',     '#a78bfa'),
        ]

        def gloss_section() -> str:
            if not self.glossary_terms:
                return '<span style="opacity:.5">Glossary kullanılmadı.</span>'
            if not self.glossary_terms_data:
                # Sadece sayı var, detay yok
                return (f'<div style="font-size:1.4rem;font-weight:700;color:#34d399">'
                        f'{self.glossary_terms}</div>'
                        f'<div style="color:#64748b;font-size:.8rem">prompt\'a enjekte edilen terim</div>')
            out = []
            for key, label, color in _GLOSS_CATS:
                terms = self.glossary_terms_data.get(key, [])
                if isinstance(terms, Mapping):
                    terms = list(terms)
                elif not isinstance(terms, (list, tuple)):
                    terms = [terms] if terms else []
                if not terms:
                    continue
                pills = ' '.join(
                    f'<span class="pill" style="border-color:{color}44">'
                    f'<b style="color:{color}">{_escape(str(t))}</b></span>'
                    for t in terms[:40]
                )
                out.append(
                    f'<div style="margin-bottom:.75rem">'
                    f'<span style="font-size:.75rem;color:{color};font-weight:600;">'
                    f'{label} <span style="color:#475569">({len(terms)})</span></span>'
                    f'<div style="margin-top:.35rem;line-height:2">{pills}</div>'
                    f'</div>'
                )
            if not out:
                return '<span style="opacity:.5">Terim detayı bulunamadı.</span>'
            return ''.join(out)

        def style_rows() -> str:
            if not self.style_breakdown:
                return '<tr><td colspan="3" style="opacity:.5;text-align:center">Stil bilgisi yok</td></tr>'
            _STATUS_MAP = {
                'translated': ('✅ Çevrildi',    '#4ade80'),
                'sign':       ('🎬 Signs',       '#60a5fa'),
                'skipped':    ('⏭️ Atlandı',    '#94a3b8'),
                'song':       ('🎵 Şarkı/Kara', '#f59e0b'),
            }
            rows = []
            for style, (count, status) in sorted(self.style_breakdown.items(), key=lambda x: -x[1][0]):
                label, color = _STATUS_MAP.get(status, (status, '#94a3b8'))
                rows.append(
                    f'<tr>'
                    f'<td style="color:#e2e8f0;font-family:monospace">{_escape(style)}</td>'
                    f'<td style="color:#94a3b8;text-align:right">{count}</td>'
                    f'<td><span style="color:{color}">{_escape(label)}</span></td>'
                    f'</tr>'
                )
            return ''.join(rows)

        # ── HTML ───────────────────────────────────────────────────────────
        return redact_secrets(f"""<!DOCTYPE html>
<html lang="tr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Çeviri Raporu — {_escape(fname)}</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:'Inter',sans-serif;background:#0f172a;color:#e2e8f0;min-height:100vh;padding:2rem}}
  .container{{max-width:1100px;margin:0 auto}}
  h1{{font-size:1.6rem;font-weight:700;color:#f8fafc;margin-bottom:.25rem}}
  h2{{font-size:1.05rem;font-weight:600;color:#94a3b8;text-transform:uppercase;
      letter-spacing:.08em;margin:2rem 0 1rem}}
  .subtitle{{color:#64748b;font-size:.85rem;margin-bottom:2rem}}
  /* Cards */
  .cards{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:1rem;margin-bottom:2rem}}
  .card{{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:1rem 1.25rem}}
  .card-val{{font-size:2rem;font-weight:700;line-height:1}}
  .card-label{{font-size:.72rem;color:#64748b;text-transform:uppercase;letter-spacing:.06em;margin-top:.35rem}}
  /* Score ring */
  .score-ring{{width:80px;height:80px;border-radius:50%;border:6px solid {score_color};
               display:flex;align-items:center;justify-content:center;
               font-size:1.5rem;font-weight:700;color:{score_color};margin-bottom:.5rem}}
  .score-card{{display:flex;flex-direction:column;align-items:center;padding:1.25rem}}
  /* Tables */
  .table-wrap{{overflow-x:auto;border-radius:10px;border:1px solid #1e293b}}
  table{{width:100%;border-collapse:collapse;font-size:.82rem}}
  th{{background:#1e293b;color:#64748b;text-transform:uppercase;font-size:.7rem;
      letter-spacing:.07em;padding:.6rem 1rem;text-align:left;border-bottom:1px solid #334155}}
  td{{padding:.55rem 1rem;border-bottom:1px solid #1a2744;vertical-align:top;line-height:1.45}}
  tr:last-child td{{border-bottom:none}}
  tr:hover td{{background:#0f1f3d}}
  /* Pills */
  .pill{{display:inline-block;background:#1e293b;border:1px solid #334155;
         border-radius:20px;padding:.2rem .75rem;margin:.2rem;font-size:.78rem;line-height:1.5}}
  /* Section */
  .section{{background:#0d1b2e;border:1px solid #1e3a5f;border-radius:14px;padding:1.5rem;margin-bottom:1.5rem}}
  .tag{{display:inline-block;padding:.15rem .6rem;border-radius:6px;font-size:.72rem;
        font-weight:600;background:#1e293b;color:#94a3b8;margin-left:.5rem}}
  .mode-badge{{background:#312e81;color:#a5b4fc;padding:.2rem .8rem;border-radius:8px;font-size:.8rem;font-weight:600}}
  hr{{border:none;border-top:1px solid #1e293b;margin:1.5rem 0}}
  a{{color:#60a5fa;text-decoration:none}}
  small{{font-size:.75rem}}
</style>
</head>
<body>
<div class="container">

  <!-- BAŞLIK -->
  <div style="display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:1rem">
    <div>
      <h1>📊 Çeviri Kalite Raporu</h1>
      <div class="subtitle">
        <b style="color:#e2e8f0">{_escape(fname)}</b><br>
        Kaynak: {_escape(src_fname)} &nbsp;·&nbsp;
        <span class="mode-badge">{_escape(self.mode)} Modu</span>
        {"&nbsp;·&nbsp;<span style='color:#818cf8'>" + _escape(self.series_title) + "</span>" if self.series_title else ""}
        <br style="margin:.25rem">
        Oluşturuldu: {generated_at} &nbsp;·&nbsp; Süre: {duration_str}
      </div>
    </div>
    <div class="card score-card">
      <div class="score-ring">{score}</div>
      <div class="card-label">Kalite Skoru</div>
    </div>
  </div>

  <!-- ÖZET KARTLAR -->
  <h2>Genel İstatistikler</h2>
  <div class="cards">
    <div class="card">
      <div class="card-val" style="color:#f8fafc">{self.total_events}</div>
      <div class="card-label">Toplam Satır</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#4ade80">{self.cache_hits}</div>
      <div class="card-label">Cache Hit <span class="tag">{cache_pct}</span></div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#60a5fa">{self.translated_lines}</div>
      <div class="card-label">API'ya Gönderildi</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#94a3b8">{self.batch_count}</div>
      <div class="card-label">Batch Sayısı</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#facc15">{self.total_retries}</div>
      <div class="card-label">Retry <span class="tag">{retry_rate}</span></div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#4ade80">{self.successful_retries}</div>
      <div class="card-label">Retry ✅</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#f87171">{self.failed_retries}</div>
      <div class="card-label">Retry ❌</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#f97316">{quality_issues}</div>
      <div class="card-label">Kalite Bayrağı</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#facc15">{sim_issues}</div>
      <div class="card-label">Tekrar Uyarısı</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#34d399">{api_savings_pct}</div>
      <div class="card-label">💡 API Tasarrufu</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#a78bfa;font-size:1.1rem">{speed_str}</div>
      <div class="card-label">⚡ Çeviri Hızı</div>
    </div>
  </div>

  <!-- BAĞLAM BİLGİSİ -->
  <div style="display:grid;grid-template-columns:1fr 1fr;gap:1rem;margin-bottom:1.5rem">
    <div class="section">
      <b style="color:#818cf8">📚 Deyim/Atasözü Taraması</b>
      <span class="tag">{len(self.idioms_found)} tespit</span>
      <hr>
      <div style="max-height:220px;overflow-y:auto;line-height:1.9">
        {idiom_pills()}
      </div>
    </div>
    <div class="section">
      <b style="color:#34d399">🎌 Fandom Sözlüğü</b>
      {"<span class='tag'>" + _escape(self.glossary_title) + "</span>" if self.glossary_title else ""}
      {"<span class='tag' style='color:#34d399'>" + str(self.glossary_terms) + " terim</span>" if self.glossary_terms else ""}
      <hr>
      <div style="max-height:220px;overflow-y:auto">
        {gloss_section()}
      </div>
    </div>
  </div>

  <!-- İŞLEM MEKANİKLERİ -->
  <h2>İşlem Mekanikleri</h2>
  <div class="cards" style="grid-template-columns:repeat(auto-fill,minmax(140px,1fr))">
    <div class="card">
      <div class="card-val" style="color:#34d399">{self.dedup_saved}</div>
      <div class="card-label">🔁 DEDUP Tasarrufu</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#f59e0b">{self.skipped_lines}</div>
      <div class="card-label">⏭️ Atlanan (Müzik/Credits)</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#60a5fa">{self.sign_lines}</div>
      <div class="card-label">🎬 Signs (Ekran Yazısı)</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#a78bfa">{self.ep_context_rows if self.ep_context_rows else '—'}</div>
      <div class="card-label">📦 Bölüm Bağlamı</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#e2e8f0;font-size:0.82rem;word-break:break-all;line-height:1.3">{_escape(self.ai_model or '—')}</div>
      <div class="card-label">🤖 AI Modeli</div>
    </div>
  </div>

  <!-- Sanitizer-V2 ve SongEngine -->
  {self._build_engine_sections()}

  <!-- SongPass İstatistikleri (varsa) -->
  {f'''
  <h2>🎵 SongPass İstatistikleri</h2>
  <div class="cards" style="grid-template-columns:repeat(auto-fill,minmax(140px,1fr))">
    <div class="card">
      <div class="card-val" style="color:#f59e0b">{self.song_groups}</div>
      <div class="card-label">🎶 Şarkı Grubu</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#4ade80">{self.song_cache_hits}</div>
      <div class="card-label">✅ Song Cache Hit</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#34d399">{self.song_dedup_saved}</div>
      <div class="card-label">🔁 Song Dedup Tasarrufu</div>
    </div>
    <div class="card">
      <div class="card-val" style="color:#60a5fa">{self.song_lines_sent}</div>
      <div class="card-label">📤 API'ya Gönderilen</div>
    </div>
  </div>''' if self.song_groups > 0 else ''}

  <!-- STİL DAĞILIMI -->
  {"<h2>Stil Dağılımı <span class='tag'>" + str(len(self.style_breakdown)) + " stil</span></h2><div class='table-wrap'><table><tr><th>Stil Adı</th><th style='text-align:right'>Satır</th><th>Durum</th></tr>" + style_rows() + "</table></div>" if self.style_breakdown else ""}

  <!-- RETRYler -->
  <details>
    <summary><h2>Retry Olayları <span class="tag">{len(self.retries)}</span></h2></summary>
    <div class="table-wrap" style="margin-top:.75rem">
      <table>
        <tr><th>#</th><th>Sebep</th><th>Orijinal Metin</th><th>Sonuç</th></tr>
        {rows_retries()}
      </table>
    </div>
  </details>

  <!-- KALİTE BAYRAKLARI -->
  <details>
    <summary><h2 style="margin-top:0">Kalite Bayrakları <span class="tag">{len(self.quality_flags)}</span></h2></summary>
    <div class="table-wrap" style="margin-top:.75rem">
      <table>
        <tr><th>#</th><th>Tür</th><th>Metin / Detay</th></tr>
        {rows_quality()}
      </table>
    </div>
  </details>

  <!-- ARDIŞIK BENZERLİK -->
  <details>
    <summary><h2 style="margin-top:0">Ardışık Benzerlik Uyarıları <span class="tag">{sim_issues}</span>
      <span class="tag" style="color:#4ade80">{sim_fixed} düzeltildi</span></h2></summary>
    <div class="table-wrap" style="margin-top:.75rem">
      <table>
        <tr><th>#</th><th>Önceki Çeviri</th><th>Şimdiki Çeviri</th><th>Durum</th></tr>
        {rows_sim()}
      </table>
    </div>
  </details>

  <!-- POST-ÇEVİRİ KALİTE DOĞRULAMA (QA) -->
  {self._build_qa_section()}
  <!-- /QA -->

  <div style="margin-top:3rem;color:#1e293b;font-size:.75rem;text-align:center">
    Otomatik Altyazı Çeviri Motoru · {generated_at}
  </div>
</div>
</body>
</html>""")


# ─────────────────────────────────────────────────────────────────────────────
# Aktif raporu modül seviyesinde tut (subtitle_processor.py kolayca erişsin)
# ─────────────────────────────────────────────────────────────────────────────
_current_report: Optional[TranslationReport] = None


def start_report(source_file: str = "", use_journal_subfolder: bool = True,
                 subfolder: str = DEFAULT_JOURNAL_SUBFOLDER) -> TranslationReport:
    """Yeni bir rapor başlatır ve global olarak kaydeder."""
    global _current_report
    _current_report = TranslationReport(source_file, use_journal_subfolder, subfolder)
    return _current_report


def get_report() -> Optional[TranslationReport]:
    """Aktif raporu döndürür (yoksa None)."""
    return _current_report


def clear_report() -> None:
    global _current_report
    _current_report = None
