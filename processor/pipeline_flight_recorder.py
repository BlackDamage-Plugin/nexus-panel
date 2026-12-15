"""Offline, standard-library-only pipeline flight recorder.

The recorder is deliberately isolated from production pipeline imports. Callers
can add timestamped stage, model-call, row, warning and error events, then emit
an atomically written JSON/Markdown journal without exposing common API tokens.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


STAGE_ORDER = (
    "media_id",
    "tracks_and_signs",
    "sanitizer_v2",
    "outline_fix",
    "prescan_termbase",
    "dedup_frame_collapse",
    "main_translation",
    "song_engine",
    "rescue",
    "qa_rescue",
    "safety_check",
    "validator_timing",
    "save_output",
)

_REDACTED = "***REDACTED***"
_SECRET_PATTERNS = (
    # Header labels are retained, but their full values (including Bearer) are not.
    (re.compile(r"(?i)\b(x-api-key|api-key|authorization)\b(\s*[:=]\s*)(?:bearer\s+)?[^\s,;]+"), r"\1\2" + _REDACTED),
    (re.compile(r"(?i)\bbearer\s+[^\s,;]+"), "Bearer " + _REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9._-]{2,}"), _REDACTED),
    (re.compile(r"\bAIza[A-Za-z0-9._-]{2,}"), _REDACTED),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{2,}"), _REDACTED),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_.-]{2,}"), _REDACTED),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{2,}"), _REDACTED),
)


def redact_secrets(text: str) -> str:
    """Mask common API-key and authorization-token forms in arbitrary text."""
    try:
        value = text if isinstance(text, str) else ("" if text is None else str(text))
        for pattern, replacement in _SECRET_PATTERNS:
            value = pattern.sub(replacement, value)
        return value
    except Exception:
        return ""


def _safe_text(value: Any, limit: int = 12000) -> str:
    try:
        rendered = "" if value is None else str(value)
        return redact_secrets(rendered[:limit])
    except Exception:
        return ""


def _safe_number(value: Any, *, integer: bool = False, default: float = 0) -> int | float:
    try:
        if value is None or isinstance(value, bool):
            return int(default) if integer else float(default)
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            number = float(default)
        return int(number) if integer else number
    except Exception:
        return int(default) if integer else float(default)


def _clean_value(value: Any, depth: int = 0) -> Any:
    """Return JSON-safe, bounded, recursively redacted data."""
    if depth > 8:
        return "[nested value omitted]"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return _safe_number(value)
    if isinstance(value, str):
        return _safe_text(value)
    if isinstance(value, dict):
        cleaned = {}
        try:
            for index, (key, item) in enumerate(value.items()):
                if index >= 200:
                    cleaned["[truncated]"] = True
                    break
                cleaned[_safe_text(key, 256)] = _clean_value(item, depth + 1)
        except Exception:
            return "[unreadable mapping]"
        return cleaned
    if isinstance(value, (list, tuple, set, frozenset)):
        try:
            return [_clean_value(item, depth + 1) for item in list(value)[:500]]
        except Exception:
            return "[unreadable sequence]"
    return _safe_text(value)


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _slug(value: Any, default: str = "unknown") -> str:
    result = _safe_text(value, 160).strip()
    return result or default


def _safe_filename_stem(value: Any) -> str:
    rendered = redact_secrets(_safe_text(value, 240)).replace(_REDACTED, "redacted")
    invalid = '<>:"/\\\\|?*'
    rendered = "".join("_" if char in invalid or ord(char) < 32 else char for char in rendered).strip(" .")
    return rendered[:180] or "translation"


class PipelineFlightRecorder:
    """Thread-safe timestamped journal for one subtitle-processing run."""

    def __init__(self, source_file: str, output_file: str = "", model: str = "", provider: str = ""):
        self._lock = threading.Lock()
        self._started_monotonic = time.monotonic()
        self._started_at = _timestamp()
        self.source_file = _safe_text(source_file)
        self.output_file = _safe_text(output_file)
        self.model = _safe_text(model, 512)
        self.provider = _safe_text(provider, 512)
        self._timeline: list[dict[str, Any]] = []
        self._stages: dict[str, dict[str, Any]] = {}
        self._ai_calls: list[dict[str, Any]] = []
        self._line_events: list[dict[str, Any]] = []
        self._line_event_limit = 500
        self._line_totals: dict[str, dict[str, Any]] = {}
        self._warnings: list[dict[str, Any]] = []
        self._errors: list[dict[str, Any]] = []
        self._success: bool | None = None
        self._final_stats: dict[str, Any] = {}
        self._finalized_at: str | None = None

    def _event_base(self, kind: str, stage: str = "") -> dict[str, Any]:
        return {
            "kind": kind,
            "timestamp": _timestamp(),
            "elapsed_ms": round(max(0.0, time.monotonic() - self._started_monotonic) * 1000.0, 3),
            "stage": _slug(stage) if stage else "",
        }

    def record_stage(
        self,
        stage: str,
        status: str,
        summary: str,
        *,
        metrics: dict | None = None,
        duration_ms: float | None = None,
    ) -> None:
        try:
            stage_name = _slug(stage)
            status_text = _slug(status)
            duration = None if duration_ms is None else _safe_number(duration_ms)
            safe_metrics = _clean_value(metrics or {})
            with self._lock:
                entry = self._stages.setdefault(stage_name, {
                    "stage": stage_name, "count": 0, "status_counts": {},
                    "line_event_count": 0, "reason_counts": {}, "outcome_counts": {},
                    "duration_ms_total": 0.0, "records": [],
                })
                entry["count"] += 1
                entry["status_counts"][status_text] = entry["status_counts"].get(status_text, 0) + 1
                if duration is not None:
                    entry["duration_ms_total"] = round(entry["duration_ms_total"] + duration, 3)
                event = self._event_base("stage", stage_name)
                event.update({
                    "status": status_text, "summary": _safe_text(summary),
                    "metrics": safe_metrics,
                    "duration_ms": duration,
                })
                entry["records"].append(event.copy())
                self._timeline.append(event)
        except Exception:
            # A diagnostic side channel must never interfere with translation.
            return

    def record_ai_call(
        self,
        phase: str,
        batch_index: int,
        line_count: int,
        duration_ms: float,
        status: str,
        *,
        model: str = "",
        error: str = "",
        retry_attempt: int = 0,
        prompt_tokens: int = 0,
    ) -> None:
        try:
            phase_text = _slug(phase)
            status_text = _slug(status)
            error_text = _safe_text(error)
            call = self._event_base("ai_call", phase_text)
            call.update({
                "phase": phase_text,
                "batch_index": _safe_number(batch_index, integer=True),
                "line_count": _safe_number(line_count, integer=True),
                "duration_ms": _safe_number(duration_ms),
                "status": status_text,
                "model": _safe_text(model or self.model, 512),
                "error": error_text,
                "retry_attempt": max(0, _safe_number(retry_attempt, integer=True)),
                "prompt_tokens": max(0, _safe_number(prompt_tokens, integer=True)),
            })
            with self._lock:
                self._ai_calls.append(call)
                self._timeline.append(call.copy())
                if error_text:
                    self._errors.append({
                        "timestamp": call["timestamp"], "stage": phase_text,
                        "message": error_text,
                    })
        except Exception:
            return

    def record_line_event(
        self,
        stage: str,
        line_index: int,
        style: str,
        reason: str,
        outcome: str,
        *,
        before_snippet: str = "",
        after_snippet: str = "",
    ) -> None:
        try:
            stage_name = _slug(stage)
            reason_text = _slug(reason)
            outcome_text = _slug(outcome)
            event = self._event_base("line_event", stage_name)
            event.update({
                "line_index": _safe_number(line_index, integer=True),
                "style": _safe_text(style, 512),
                "reason": reason_text,
                "outcome": outcome_text,
                "before_snippet": _safe_text(before_snippet, 400),
                "after_snippet": _safe_text(after_snippet, 400),
            })
            with self._lock:
                counts = self._line_totals.setdefault(stage_name, {
                    "count": 0, "reason_counts": {}, "outcome_counts": {},
                })
                counts["count"] += 1
                counts["reason_counts"][reason_text] = counts["reason_counts"].get(reason_text, 0) + 1
                counts["outcome_counts"][outcome_text] = counts["outcome_counts"].get(outcome_text, 0) + 1
                if stage_name not in self._stages:
                    self._stages[stage_name] = {
                        "stage": stage_name, "count": 0, "status_counts": {},
                        "line_event_count": 0, "reason_counts": {}, "outcome_counts": {},
                        "duration_ms_total": 0.0, "records": [],
                    }
                stage = self._stages[stage_name]
                stage["line_event_count"] += 1
                stage["reason_counts"][reason_text] = stage["reason_counts"].get(reason_text, 0) + 1
                stage["outcome_counts"][outcome_text] = stage["outcome_counts"].get(outcome_text, 0) + 1
                if len(self._line_events) < self._line_event_limit:
                    self._line_events.append(event)
                    self._timeline.append(event.copy())
        except Exception:
            return

    def record_warning(self, stage: str, message: str) -> None:
        try:
            warning = self._event_base("warning", _slug(stage))
            warning["message"] = _safe_text(message)
            with self._lock:
                self._warnings.append(warning)
                self._timeline.append(warning.copy())
        except Exception:
            return

    def record_error(self, stage: str, exc_or_msg: str) -> None:
        try:
            error = self._event_base("error", _slug(stage))
            error["message"] = _safe_text(exc_or_msg)
            with self._lock:
                self._errors.append(error)
                self._timeline.append(error.copy())
        except Exception:
            return

    def _ordered_stages(self) -> list[dict[str, Any]]:
        rank = {name: index for index, name in enumerate(STAGE_ORDER)}
        names = sorted(self._stages, key=lambda name: (rank.get(name, len(rank)), name.casefold()))
        result = []
        for name in names:
            source = self._stages[name]
            result.append({
                "stage": source["stage"],
                "count": source["count"],
                "status_counts": dict(source["status_counts"]),
                "line_event_count": source["line_event_count"],
                "reason_counts": dict(source["reason_counts"]),
                "outcome_counts": dict(source["outcome_counts"]),
                "duration_ms_total": round(source["duration_ms_total"], 3),
                "records": [record.copy() for record in source["records"]],
            })
        return result

    def _ai_stats(self) -> dict[str, Any]:
        calls = self._ai_calls
        durations = [_safe_number(call.get("duration_ms")) for call in calls]
        success_count = 0
        retries = 0
        retry_calls = 0
        timeouts = 0
        quota_402 = 0
        rate_429 = 0
        for call in calls:
            status = str(call.get("status", "")).casefold()
            combined = " ".join((status, str(call.get("error", "")))).casefold()
            success_status = bool(re.search(r"(?<!\d)2\d\d(?!\d)", status)) or status.strip() in {
                "ok", "success", "successful", "succeeded", "completed", "done",
            }
            if success_status:
                success_count += 1
            attempt = _safe_number(call.get("retry_attempt"), integer=True)
            retries += max(0, attempt)
            retry_calls += attempt > 0
            timeouts += bool(re.search(r"readtimeout|timeout|timed out|time out", combined))
            quota_402 += bool(re.search(r"(?<!\d)402(?!\d)", combined))
            rate_429 += bool(re.search(r"(?<!\d)429(?!\d)", combined))
        return {
            "total_calls": len(calls),
            "successful_calls": success_count,
            "failed_calls": len(calls) - success_count,
            "retry_calls": retry_calls,
            "retry_attempts": retries,
            "timeouts": timeouts,
            "http_402": quota_402,
            "http_429": rate_429,
            "average_duration_ms": round(sum(durations) / len(durations), 3) if durations else 0.0,
            "total_duration_ms": round(sum(durations), 3),
            "prompt_tokens": sum(max(0, _safe_number(call.get("prompt_tokens"), integer=True)) for call in calls),
            "total_lines": sum(max(0, _safe_number(call.get("line_count"), integer=True)) for call in calls),
        }

    def _to_dict_unlocked(self) -> dict[str, Any]:
        reason_counts: dict[str, int] = {}
        for stage_counts in self._line_totals.values():
            for reason, count in stage_counts["reason_counts"].items():
                reason_counts[reason] = reason_counts.get(reason, 0) + count
        result = {
            "schema_version": 1,
            "source_file": self.source_file,
            "output_file": self.output_file,
            "model": self.model,
            "provider": self.provider,
            "started_at": self._started_at,
            "finalized_at": self._finalized_at,
            "success": self._success,
            "duration_ms": round(max(0.0, time.monotonic() - self._started_monotonic) * 1000.0, 3),
            "stage_order": list(STAGE_ORDER),
            "stages": self._ordered_stages(),
            "timeline": sorted(
                (event.copy() for event in self._timeline),
                key=lambda event: event.get("elapsed_ms", 0.0),
            ),
            "ai_calls": [call.copy() for call in self._ai_calls],
            "ai_call_stats": self._ai_stats(),
            "line_events": [event.copy() for event in self._line_events],
            "line_event_counts": {stage: _clean_value(counts) for stage, counts in self._line_totals.items()},
            "line_reason_distribution": reason_counts,
            "warnings": [warning.copy() for warning in self._warnings],
            "errors": [error.copy() for error in self._errors],
            "final_stats": _clean_value(self._final_stats),
        }
        return _clean_value(result)

    def to_dict(self) -> dict[str, Any]:
        try:
            with self._lock:
                return self._to_dict_unlocked()
        except Exception:
            return {"schema_version": 1, "source_file": _safe_text(self.source_file), "timeline": []}

    def finalize(self, success: bool, *, final_stats: dict | None = None) -> dict:
        try:
            with self._lock:
                if self._success is None:
                    self._success = bool(success)
                    self._finalized_at = _timestamp()
                self._final_stats = _clean_value(final_stats or {})
                return self._to_dict_unlocked()
        except Exception:
            return self.to_dict()

    @staticmethod
    def _md_cell(value: Any) -> str:
        return _safe_text(value, 400).replace("|", "\\|").replace("\r", " ").replace("\n", " ")

    def to_markdown(self) -> str:
        try:
            data = self.to_dict()
            status_text = "Başarılı" if data.get("success") is True else "Başarısız" if data.get("success") is False else "Devam ediyor"
            lines = [
                "# NEXUS Uçtan Uca Çeviri Günlüğü",
                "",
                f"- **Kaynak dosya:** {self._md_cell(data.get('source_file', ''))}",
                f"- **Çıktı dosyası:** {self._md_cell(data.get('output_file', '')) or '—'}",
                f"- **Sağlayıcı / model:** {self._md_cell(data.get('provider', '')) or '—'} / {self._md_cell(data.get('model', '')) or '—'}",
                f"- **Sonuç:** {status_text}",
                f"- **Toplam süre:** {self._md_cell(data.get('duration_ms', 0))} ms",
                "",
                "## Özet Tablo",
                "",
                "| Aşama | Kayıt | Satır olayı | Süre (ms) |",
                "|---|---:|---:|---:|",
            ]
            for stage in data.get("stages", []):
                lines.append(
                    f"| {self._md_cell(stage.get('stage'))} | {stage.get('count', 0)} | "
                    f"{stage.get('line_event_count', 0)} | {stage.get('duration_ms_total', 0)} |"
                )
            lines.extend(["", "## Aşama Aşama Zaman Çizelgesi", ""])
            for event in data.get("timeline", []):
                kind = self._md_cell(event.get("kind", "olay"))
                stage_name = self._md_cell(event.get("stage", ""))
                detail = self._md_cell(event.get("summary", event.get("message", event.get("status", ""))))
                if event.get("kind") == "ai_call":
                    detail = self._md_cell(
                        f"batch {event.get('batch_index')} · {event.get('line_count')} satır · "
                        f"durum {event.get('status')} · retry {event.get('retry_attempt')} · "
                        f"prompt tokenı {event.get('prompt_tokens')} · model {event.get('model')} · "
                        f"{event.get('error')}"
                    )
                elif event.get("kind") == "line_event":
                    detail = self._md_cell(
                        f"satır {event.get('line_index')} · {event.get('reason')} · "
                        f"sonuç {event.get('outcome')}"
                    )
                elapsed = self._md_cell(event.get("elapsed_ms", ""))
                duration = event.get("duration_ms")
                duration_suffix = f" · {duration} ms" if duration is not None else ""
                lines.append(f"- `{event.get('timestamp', '')}` · **{stage_name}** · {kind} · +{elapsed} ms{duration_suffix} — {detail}")
            ai = data.get("ai_call_stats", {})
            lines.extend([
                "", "## AI Çağrıları ve Hata / Retry Analizi", "",
                f"- Çağrı: {ai.get('total_calls', 0)}; başarılı: {ai.get('successful_calls', 0)}; başarısız: {ai.get('failed_calls', 0)}",
                f"- Retry: {ai.get('retry_calls', 0)} çağrı / {ai.get('retry_attempts', 0)} ek deneme; timeout: {ai.get('timeouts', 0)}",
                f"- HTTP 402: {ai.get('http_402', 0)}; HTTP 429: {ai.get('http_429', 0)}",
                f"- Ortalama gecikme: {ai.get('average_duration_ms', 0)} ms; prompt tokenı: {ai.get('prompt_tokens', 0)}",
                "",
                "## Kurtarılan / Atlanan / Geri Alınan Satırların Nedenleri", "",
            ])
            reasons = data.get("line_reason_distribution", {})
            if reasons:
                lines.extend(["| Neden | Satır olayı |", "|---|---:|"])
                for reason, count in sorted(reasons.items(), key=lambda item: (-item[1], item[0].casefold())):
                    lines.append(f"| {self._md_cell(reason)} | {count} |")
            else:
                lines.append("Satır-bazlı olay kaydı yok.")
            lines.extend(["", "## Satır Olayları", ""])
            for event in data.get("line_events", []):
                before = self._md_cell(event.get("before_snippet", ""))
                after = self._md_cell(event.get("after_snippet", ""))
                lines.append(
                    f"- `{event.get('stage')}` satır {event.get('line_index')}, "
                    f"stil **{self._md_cell(event.get('style'))}**, neden `{self._md_cell(event.get('reason'))}`, "
                    f"sonuç **{self._md_cell(event.get('outcome'))}**; önce: “{before}”; sonra: “{after}”"
                )
            lines.extend(["", "## Uyarılar ve Hatalar", ""])
            for warning in data.get("warnings", []):
                lines.append(f"- ⚠️ `{warning.get('stage')}` — {self._md_cell(warning.get('message'))}")
            for error in data.get("errors", []):
                lines.append(f"- ❌ `{error.get('stage')}` — {self._md_cell(error.get('message'))}")
            if not data.get("warnings") and not data.get("errors"):
                lines.append("Uyarı veya hata kaydı yok.")
            lines.append("")
            return redact_secrets("\n".join(lines))
        except Exception:
            return "# NEXUS Uçtan Uca Çeviri Günlüğü\n\nGünlük raporu oluşturulurken güvenli biçimde hata oluştu.\n"

    @staticmethod
    def resolve_journal_dir(output_path: str, folder_name: str = "Günlük Kayıtları") -> Path:
        """Create and return a safe journal directory adjacent to the output."""
        try:
            raw_path = Path(str(output_path or ".")).expanduser()
            if raw_path.exists() and raw_path.is_dir():
                base = raw_path
            elif raw_path.suffix:
                base = raw_path.parent
            else:
                base = raw_path
            folder = str(folder_name or "Günlük Kayıtları").replace("\\", "/")
            folder = Path(folder).name.strip().strip(".") or "Günlük Kayıtları"
            target = (base / folder).resolve()
            resolved_base = base.resolve()
            if target.parent != resolved_base:
                target = resolved_base / "Günlük Kayıtları"
            target.mkdir(parents=True, exist_ok=True)
            return target
        except Exception:
            # A resolved fallback remains a Path and allows callers to decide
            # whether journaling is available without affecting translation.
            return Path.cwd() / "Günlük Kayıtları"

    def save_bundle(self, output_path: str, *, folder_name: str = "Günlük Kayıtları") -> dict[str, str]:
        """Atomically write UTF-8 JSON and Turkish Markdown files; never raise."""
        try:
            journal_dir = self.resolve_journal_dir(output_path, folder_name)
            raw_name = Path(str(output_path or "translation")).stem or "translation"
            stem = _safe_filename_stem(Path(raw_name).name)
            json_path = journal_dir / f"{stem}.flight_log.json"
            md_path = journal_dir / f"{stem}.flight_log.md"
            payloads = (
                (json_path, json.dumps(self.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"),
                (md_path, self.to_markdown()),
            )
            for target, content in payloads:
                temp_name = None
                try:
                    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(journal_dir))
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                        stream.write(content)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.replace(temp_name, target)
                    temp_name = None
                except Exception:
                    if temp_name:
                        try:
                            os.unlink(temp_name)
                        except Exception:
                            pass
                    raise
            return {"json": str(json_path), "markdown": str(md_path)}
        except Exception as exc:
            try:
                self.record_warning("save_output", f"Günlük dosyaları yazılamadı: {exc}")
            except Exception:
                pass
            # Keep a deterministic, non-throwing result shape even on bad paths.
            return {"json": "", "markdown": ""}


__all__ = [
    "STAGE_ORDER", "PipelineFlightRecorder", "redact_secrets",
]
