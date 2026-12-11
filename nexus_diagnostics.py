"""Bounded, privacy-first diagnostic events for the UI and background workers.

Only structured codes, numeric statuses, exception *types*, and app-owned stack
locations reach disk. Never persist raw stdout, exception messages, requests,
paths, filenames, model prompts, API keys, or subtitle content. Each process
writes its own rotating JSONL file: Python's RotatingFileHandler is thread-safe,
but sharing one rotating file between Windows processes would not be safe.
"""
from __future__ import annotations

import asyncio
import atexit
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from typing import Iterable

from nexus_paths import user_root

MAX_FILE_BYTES = 1_048_576
BACKUP_COUNT = 2
MAX_LOG_FILES = 36  # About 36 MiB, plus still-running processes.
MAX_AGE_DAYS = 14
# App-owned frames only. A subtitle path or an exception from a third-party
# module must never become a persisted filename/function/source-code string.
_APP_FRAMES = {
    "nexus_diagnostics.py": "diagnostics",
    "nexus_paths.py": "paths",
    "Sadece Çeviri/ng_app.py": "ng_app",
    "Sadece Çeviri/ng_config.py": "ng_config",
    "Sadece Çeviri/ng_pages_a.py": "ng_pages_a",
    "Sadece Çeviri/ng_pages_b.py": "ng_pages_b",
    "Sadece Çeviri/manual_translator.py": "manual_translator",
    "Sadece Çeviri/pages/translate.py": "translate_page",
    "Sadece Çeviri/pages/theme.py": "theme_page",
    "Sadece Çeviri/pages/settings.py": "settings_page",
    "Sadece Çeviri/pages/reports.py": "reports_page",
    "Sadece Çeviri/pages/glossary_page.py": "glossary_page",
    "Sadece Çeviri/pages/dashboard.py": "dashboard_page",
    "Sadece Çeviri/pages/accounts.py": "accounts_page",
    "Sadece Çeviri/pages/datasources.py": "datasources_page",
    "Sadece Çeviri/pages/notifications.py": "notifications_page",
    "Sadece Çeviri/pages/diagnostics.py": "diagnostics_page",
    "Sadece Çeviri/pages/api_keys.py": "api_keys_page",
    "Sadece Çeviri/pages/helpers.py": "page_helpers",
    "processor/pipeline/main.py": "pipeline",
    "ass_qa_checker.py": "ass_qa_checker",
    "glossary/builder.py": "glossary_builder",
    "glossary/slug.py": "glossary_slug",
    "glossary/resolver.py": "glossary_resolver",
    "glossary/fetcher.py": "glossary_fetcher",
    "media_id/ai_tools.py": "media_ai_tools",
    "media_id/fetcher.py": "media_fetcher",
    "media_id/apis.py": "media_apis",
    "media_id/constants.py": "media_constants",
    "subtitle_tracks.py": "subtitle_tracks",
    "termbase/paths.py": "termbase_paths",
    "termbase/manager.py": "termbase_manager",
    "translator_pkg/subtitle_translator.py": "subtitle_translator",
    "model_catalog.py": "model_catalog",
    "provider_guard.py": "provider_guard",
    "subtitle_processor.py": "subtitle_processor",
}

LEVELS = {"INFO", "WARNING", "ERROR", "CRITICAL"}
ROLES = {"ui", "manual", "qa", "glossary", "worker"}
STAGES = {"startup", "shutdown", "ui", "translation", "media_id", "termbase",
          "glossary", "qa", "reports", "worker", "other"}
PROVIDERS = {"antigravity", "openrouter", "google", "none"}
EVENTS = {
    "session_started", "session_closed", "worker_started", "worker_finished",
    "worker_failed", "worker_stopped", "worker_launch_failed", "worker_reader_failed",
    "worker_error", "worker_traceback", "provider_timeout", "provider_error",
    "provider_http_error", "provider_no_content", "provider_unavailable", "qa_issues",
    "logging_warning", "logging_error", "unhandled_exception",
    "unhandled_thread_exception", "unhandled_async_exception",
    "unraisable_exception", "qa_report_missing", "glossary_unavailable",
    "translation_partial_failure", "translation_no_input", "qa_input_invalid",
    "translation_source_unavailable", "page_build_failed",
    "ui_background_failed", "ui_action_failed",
}
_PAGE_KEYS = {"dashboard", "translate", "glossary", "accounts", "datasources",
              "reports", "apikeys", "theme", "settings", "notifications",
              "diagnostics", "about"}
_ERROR_EVENTS = {
    "worker_failed", "worker_launch_failed", "worker_reader_failed", "worker_error",
    "worker_traceback", "unhandled_exception", "unhandled_thread_exception",
    "unhandled_async_exception", "unraisable_exception", "logging_error",
    "page_build_failed",
}
_WARNING_EVENTS = {"provider_timeout", "provider_error", "provider_http_error",
                   "provider_no_content", "provider_unavailable", "qa_issues", "qa_report_missing",
                   "glossary_unavailable", "logging_warning", "translation_partial_failure",
                   "translation_no_input", "qa_input_invalid", "translation_source_unavailable",
                   "ui_background_failed", "ui_action_failed"}
# File/worker failures have app-owned, non-content codes. In particular,
# `returncode=1` does not mean a MediaID warning caused the translation failure.
# These are the only reasons allowed into the journal or browser.
_FAILURE_TIPS = {
    "ffprobe_missing": "ffprobe bulunamadı; FFmpeg ve ffprobe'ı PATH'e veya NEXUS araçlar klasörüne kurun.",
    "ffprobe_failed": "Gömülü altyazılar ffprobe ile okunamadı; video dosyasını yerel olarak kontrol edin.",
    "ffprobe_timeout": "ffprobe zaman aşımına uğradı; videoyu ve diski yerel olarak kontrol edin.",
    "ffprobe_invalid": "ffprobe geçerli bir altyazı listesi döndürmedi; kurulumunu kontrol edin.",
    "ffmpeg_missing": "ffmpeg bulunamadı; FFmpeg ve ffprobe'ı PATH'e veya NEXUS araçlar klasörüne kurun.",
    "ffmpeg_failed": "Gömülü metin altyazısı çıkarılamadı; video veya altyazı biçimini kontrol edin.",
    "ffmpeg_timeout": "Altyazı çıkarma zaman aşımına uğradı; videoyu ve diski kontrol edin.",
    "ffmpeg_empty": "Altyazı çıkarma boş dosya üretti; video/altyazı akışını kontrol edin.",
    "output_unwritable": "Çıktı klasörü oluşturulamadı; klasör yazma iznini kontrol edin.",
    "no_subtitle_streams": "Videoda gömülü altyazı akışı bulunamadı; harici metin altyazısı seçin.",
    "bitmap_only": "Yalnızca görüntü tabanlı altyazı var; metin altyazısı gereklidir (OCR yapılmaz).",
    "no_supported_text": "İngilizce/Japonca metin altyazısı bulunamadı; dil etiketini kontrol edin.",
    "untagged_source": "Altyazı dili etiketlenmemiş; doğrulanmış İngilizce metin altyazısı seçin.",
    "no_english_source": "Kullanılabilir İngilizce veya Japonca metin altyazısı bulunamadı.",
    "no_dialogue": "Çıkarılan altyazıda çevrilebilir diyalog bulunamadı.",
    "track_processing_failed": "Altyazı kanalı işlenirken beklenmedik hata; aynı run için Tanılama'daki türe bakın.",
    "unsupported_format": "Altyazı biçimi desteklenmiyor; ASS, SSA, SRT veya VTT seçin.",
    "format_mismatch": "Kayıpsız çıktı için girdi ve çıktı altyazı biçimi aynı olmalı.",
    "font_mode": "Kayıpsız ASS çevirisi için font_size_mode=preserve seçin.",
    "invalid_ass": "ASS/SSA olayları çözümlenemedi; metin sağlayıcıya gönderilmedi.",
    "subtitle_preflight": "Altyazı yapısı güvenlik ön kontrolünü geçemedi; çıktı korunuyor.",
    "document_preflight": "SRT/VTT güvenlik ön kontrolü başarısız; çıktı korunuyor.",
    "mislabeled_format": "Altyazı uzantısı içeriğin biçimiyle eşleşmiyor; düzeltip yeniden deneyin.",
    "no_safe_translation": "Güvenli çeviri doğrulanamadı; eski çıktı korundu.",
    "provider_http": "Sağlayıcı isteği reddetti; aynı run için Tanılama'daki HTTP koduna bakın.",
    "provider_no_content": "Sağlayıcı HTTP 200 döndürdü fakat kullanılabilir çeviri metni yoktu.",
    "provider_halt": "Sağlayıcı isteği durdu; aynı run için Tanılama'daki duruma bakın.",
    "catalog_unavailable": "Model kataloğu veya proxy bağlantısı doğrulanamadı; bağlantıyı kontrol edin.",
    "pipeline_exception": "Çeviri hattında beklenmedik hata; aynı run için Tanılama'daki tipe bakın.",
    "pipeline_failed": "Çeviri başarısız; bu kayıt kesin nedeni ayıramıyor.",
    "no_input": "Seçilen dosya bulunamadı veya desteklenen altyazı içermiyor.",
}
FAILURE_REASONS = frozenset(_FAILURE_TIPS)

ERROR_TYPES = {
    "Exception", "RuntimeError", "ValueError", "TypeError", "NameError", "KeyError", "IndexError",
    "AttributeError", "AssertionError", "OSError", "PermissionError", "FileNotFoundError",
    "ImportError", "ModuleNotFoundError", "UnicodeError", "UnicodeEncodeError",
    "UnicodeDecodeError", "JSONDecodeError", "TimeoutError", "ReadTimeout",
    "ConnectTimeout", "Timeout", "ConnectionError", "HTTPError", "RequestException",
    "SSLError", "BrokenPipeError", "CancelledError", "KeyboardInterrupt", "SystemExit",
    "HTTPStatusError", "ConnectError", "ProxyError", "RemoteProtocolError",
    "APIError", "APIConnectionError", "RateLimitError", "ValidationError",
    "HTTPException", "ClientConnectorError", "ReadError", "TimeoutExpired",
    "CatalogError", "ASSStructureError", "SubtitleDocumentError", "SubtitleTranslationError",
}
_LOGGER_ROOTS = {"nicegui", "uvicorn", "asyncio", "fastapi", "starlette", "requests",
                 "httpx", "pywebview", "webview", "nexus", "pages", "media_id",
                 "termbase", "glossary", "processor", "other"}
_ANSI = re.compile(r"\x1b\[[0-9;]*[mGKHF]")
_FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+), in [A-Za-z_]\w*')
_EXC_LINE = re.compile(r"^([A-Za-z_][A-Za-z0-9_.]*):(?:\s|$)")
_PID_IN_NAME = re.compile(r"^nexus-[a-z]+-\d{8}T\d{6}Z-(\d+)-[0-9a-f]{8}\.jsonl(?:\.\d+)?$")


class _PrivateRotatingHandler(RotatingFileHandler):
    """Apply private permissions on *every* rollover, not just the first file."""
    def _open(self):
        fd = os.open(self.baseFilename, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            return os.fdopen(fd, self.mode, encoding=self.encoding, errors=self.errors)
        except BaseException:
            os.close(fd)
            raise


def new_run_id() -> str:
    """Correlate a parent operation with its child, without any input paths."""
    return secrets.token_hex(6)


def _safe_run_id(value: object) -> str:
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{12}", value) else "unknown"


def logs_dir(root: Path | None = None) -> Path:
    return Path(root) / "diagnostics" if root is not None else user_root() / "diagnostics"


def diagnostics_enabled() -> bool:
    return _active is not None and _active.pid == os.getpid()


def _safe_error_type(name: object) -> str:
    if not isinstance(name, str):
        return "OtherError"
    return name.rsplit(".", 1)[-1] if name.rsplit(".", 1)[-1] in ERROR_TYPES else "OtherError"


def _app_frame(filename: str, lineno: object) -> dict:
    """Only report a known app module and line, not paths or code from users."""
    # PyInstaller tracebacks retain *build-machine* source paths, not _MEIPASS
    # paths. Match only a fixed list of project source suffixes; never emit the
    # raw path (also handles Windows paths observed from a Unix test host).
    normalized = filename.replace("\\", "/") if isinstance(filename, str) else ""
    module = next((name for suffix, name in _APP_FRAMES.items()
                   if normalized == suffix or normalized.endswith("/" + suffix)), "external")
    try:
        line = max(0, min(int(lineno), 999_999))
    except (TypeError, ValueError, OverflowError):
        line = 0
    return {"module": module, "line": line}


def _frames_from_exception(exc: BaseException) -> list[dict]:
    frames = []
    tb = exc.__traceback__
    while tb is not None:
        frames.append(_app_frame(tb.tb_frame.f_code.co_filename, tb.tb_lineno))
        tb = tb.tb_next
    return frames[-8:]


def _process_alive(pid: int) -> bool:
    if os.name == "nt":
        # os.kill(pid, 0) TERMINATES a Windows process. Use read-only Win32 APIs.
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return kernel32.GetLastError() not in (87, 1168)  # invalid/nonexistent PID
        try:
            status = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(status)):
                return True
            return status.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError):
        return True  # In doubt, keep the other process's file.
    return True


def prune_logs(directory: Path, *, keep: Path | None = None, now: float | None = None) -> None:
    """Best-effort age/count cleanup without removing active processes' logs."""
    now = time.time() if now is None else now
    try:
        files = sorted(((p.stat().st_mtime, p) for p in directory.glob("nexus-*.jsonl*")
                        if p.is_file() and not p.is_symlink()), reverse=True)
    except OSError:
        return
    for index, (mtime, path) in enumerate(files):
        if path == keep or (index < MAX_LOG_FILES and now - mtime <= MAX_AGE_DAYS * 86400):
            continue
        match = _PID_IN_NAME.fullmatch(path.name)
        if match:
            if _process_alive(int(match.group(1))):
                continue
        elif now - mtime < 60:
            continue  # An unrecognized, newly created file might still be open.
        try:
            path.unlink()
        except OSError:
            pass  # Another Windows process may have just opened the file.


class DiagnosticRecorder:
    def __init__(self, role: str, *, root: Path | None = None,
                 max_bytes: int = MAX_FILE_BYTES, backup_count: int = BACKUP_COUNT):
        self.role = role if role in ROLES else "worker"
        self.pid = os.getpid()
        self.run_id = _safe_run_id(os.environ.get("NEXUS_DIAGNOSTIC_RUN_ID"))
        if self.run_id == "unknown":
            self.run_id = new_run_id()
        self.directory = logs_dir(root)
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = self.directory / (f"nexus-{self.role}-{stamp}-{self.pid}-"
                                      f"{secrets.token_hex(4)}.jsonl")
        prune_logs(self.directory, keep=self.path)
        self.handler = _PrivateRotatingHandler(self.path, maxBytes=max_bytes,
                                                backupCount=backup_count, encoding="utf-8")
        self._last_prune = time.monotonic()

    def record(self, event: str, *, level: str | None = None, run_id: str | None = None,
               worker: str | None = None, stage: str | None = None,
               provider: str | None = None, returncode: int | None = None,
               status: int | None = None, qa_errors: int | None = None,
               qa_warnings: int | None = None, failed_files: int | None = None,
               exc: BaseException | None = None,
               error_type: str | None = None, frames: Iterable[dict] | None = None,
               logger_name: str | None = None, reason: str | None = None,
               page: str | None = None) -> None:
        """A closed schema: arbitrary messages, paths or keyword fields cannot be stored."""
        if level is None:
            level = ("ERROR" if event in _ERROR_EVENTS else
                     "WARNING" if event in _WARNING_EVENTS else "INFO")
        entry = {
            "at": datetime.now(timezone.utc).isoformat(timespec="microseconds"),
            "level": level if level in LEVELS else "WARNING",
            "role": self.role,
            "pid": self.pid,
            "run": _safe_run_id(run_id) if run_id is not None else self.run_id,
            "event": event if event in EVENTS else "worker_error",
        }
        if worker is not None:
            entry["worker"] = worker if worker in ROLES else "worker"
        if stage is not None:
            entry["stage"] = stage if stage in STAGES else "other"
        if provider is not None:
            entry["provider"] = provider if provider in PROVIDERS else "none"
        if isinstance(returncode, int) and not isinstance(returncode, bool):
            entry["returncode"] = max(-999_999, min(returncode, 999_999))
        if isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599:
            entry["status"] = status
        for name, count in (("qa_errors", qa_errors), ("qa_warnings", qa_warnings),
                            ("failed_files", failed_files)):
            if isinstance(count, int) and not isinstance(count, bool):
                entry[name] = max(0, min(count, 999_999))
        if exc is not None or error_type is not None:
            entry["error_type"] = _safe_error_type(type(exc).__name__ if exc is not None else error_type)
        if logger_name is not None:
            root = logger_name.split(".", 1)[0] if isinstance(logger_name, str) else "other"
            entry["logger"] = root if root in _LOGGER_ROOTS else "other"
        if isinstance(reason, str) and reason in FAILURE_REASONS:
            entry["reason"] = reason
        if isinstance(page, str) and page in _PAGE_KEYS:
            entry["page"] = page
        if exc is not None:
            entry["frames"] = _frames_from_exception(exc)
        elif frames:
            # Worker output is untrusted text; no parsed function, path or
            # source excerpt can reach the file, even in a forged traceback.
            entry["frames"] = [_app_frame(f.get("file", ""), f.get("line", 0))
                               for f in list(frames)[-8:] if isinstance(f, dict)]
        payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        if len(payload) > 4096:
            entry.pop("frames", None)
            payload = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        try:
            record = logging.LogRecord("nexus_diagnostics", logging.INFO, "", 0, payload, (), None)
            self.handler.handle(record)
            if time.monotonic() - self._last_prune > 3600:
                prune_logs(self.directory, keep=self.path)
                self._last_prune = time.monotonic()
        except (OSError, ValueError, RuntimeError):
            pass  # Diagnostics must never break subtitle processing.

    def close(self) -> None:
        self.handler.close()


_active: DiagnosticRecorder | None = None
_install_pid: int | None = None


def record(event: str, **fields) -> None:
    """Emit an event if the app/worker enabled diagnostics at startup."""
    global _active
    if _active is not None:
        if _active.pid != os.getpid():  # a forked native-window process
            configure_diagnostics(_active.role)
        if _active is not None:
            _active.record(event, **fields)


def record_provider_exception(exc: BaseException, *, stage: str, provider: str) -> None:
    """Keep the real failure type and safe code location, never its message."""
    timeout = isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__
    record("provider_timeout" if timeout else "provider_error", level="WARNING",
           stage=stage, provider=provider, exc=exc)


class _SafeLoggingHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)

    def emit(self, item: logging.LogRecord) -> None:
        if item.name == "nexus_diagnostics":
            return
        exc = item.exc_info[1] if item.exc_info and isinstance(item.exc_info[1], BaseException) else None
        record("logging_error" if item.levelno >= logging.ERROR else "logging_warning",
               level="ERROR" if item.levelno >= logging.ERROR else "WARNING",
               logger_name=item.name, exc=exc)
        # Adding a root handler disables Python's normal lastResort stderr
        # output. Keep that existing *live* behavior when we are the only
        # handler; only the sanitized event reaches the persistent JSONL file.
        root = logging.getLogger()
        if (len(root.handlers) == 1 and root.handlers[0] is self and
                sys.stderr is not None and logging.lastResort is not None and
                item.levelno >= logging.lastResort.level):
            try:
                logging.lastResort.handle(item)
            except Exception:
                pass  # a closed/missing windowed worker pipe is never fatal


def configure_diagnostics(role: str = "ui", *, root: Path | None = None) -> bool:
    """Install idempotent error hooks. Files are private, per-process, best effort."""
    global _active, _install_pid
    if _active is not None and _active.pid == os.getpid():
        return True
    if _active is not None:  # fork: inherited file descriptor belongs to the parent
        _active.close()
        _active = None
        _install_pid = os.getpid()  # inherited hooks/atexit handler already exist
    try:
        _active = DiagnosticRecorder(role, root=root)
        _active.record("session_started", stage="startup")
    except OSError:
        _active = None
        return False
    if _install_pid == os.getpid():
        return True
    _install_pid = os.getpid()

    previous_sys_hook = sys.excepthook
    def system_hook(exc_type, exc, tb):
        if isinstance(exc, BaseException):
            record("unhandled_exception", level="CRITICAL", exc=exc)
        previous_sys_hook(exc_type, exc, tb)
    sys.excepthook = system_hook

    previous_thread_hook = threading.excepthook
    def thread_hook(args):
        if isinstance(args.exc_value, BaseException):
            record("unhandled_thread_exception", level="ERROR", exc=args.exc_value)
        previous_thread_hook(args)
    threading.excepthook = thread_hook

    previous_unraisable_hook = sys.unraisablehook
    def unraisable_hook(args):
        if isinstance(args.exc_value, BaseException):
            record("unraisable_exception", level="ERROR", exc=args.exc_value)
        previous_unraisable_hook(args)
    sys.unraisablehook = unraisable_hook

    logging.getLogger().addHandler(_SafeLoggingHandler())
    logging.captureWarnings(True)
    def on_exit():
        record("session_closed", stage="shutdown")  # Not proof of a successful worker run.
        if _active is not None:
            _active.close()
    atexit.register(on_exit)
    return True


def install_asyncio_handler() -> None:
    """Call from NiceGUI's startup event, after the server loop exists."""
    loop = asyncio.get_running_loop()
    previous = loop.get_exception_handler()
    def on_async_error(current_loop, context):
        exc = context.get("exception")
        record("unhandled_async_exception", level="ERROR",
               exc=exc if isinstance(exc, BaseException) else None, stage="ui")
        if previous:
            previous(current_loop, context)
        else:
            current_loop.default_exception_handler(context)
    loop.set_exception_handler(on_async_error)


_QA_STATUS = re.compile(
    r"QA_OK=(\d{1,6}) QA_WARN=(\d{1,6}) QA_ERR=(\d{1,6}) QA_TAG=(\d{1,6})"
)


def qa_counts_line(raw: str) -> tuple[int, int, int, int] | None:
    """Only the worker's exact, bounded counter line is eligible for display.

    Never search arbitrary stdout for a substring: a traceback, subtitle or
    filename can contain a lookalike. These counts are informative, not proof
    that the worker succeeded; the subprocess return code remains authoritative.
    """
    if not isinstance(raw, str):
        return None
    match = _QA_STATUS.fullmatch(raw.strip())
    return tuple(map(int, match.groups())) if match else None


def public_worker_status_line(raw: str, worker: str) -> str | None:
    """Rebuild a few status markers; never pass a raw worker line to a browser.

    Worker stdout/stderr can include account/session data, prompts, paths and
    subtitle text, even when an exception or a logger claims it is harmless.
    All other lines are deliberately dropped. Only numbers from a bounded,
    anchored QA status can reach the page log (never a matched substring).
    """
    if worker == "qa":
        counts = qa_counts_line(raw)
        if counts is not None:
            ok, warn, err, tag = counts
            return f"[QA] OK={ok} WARN={warn} ERR={err} TAG={tag}"
    elif worker == "manual":
        marker = raw.strip() if isinstance(raw, str) else ""
        if marker == "[SOUND:file_done]":
            return "[İşçi] Dosya işlemi tamamlandı"
        if marker == "[SOUND:error]":
            return "[İşçi] Dosya işlemi başarısız; hata yerel çıktıda"
    return None


# Second boundary before either state['log_lines'] or browser JavaScript. This
# also drops stale/pre-upgrade lines when the page is revisited. Numeric values
# are reconstructed from bounded, anchored shapes; never echo the input line.
_PAGE_STATUSES = frozenset({
    "=" * 56, "─" * 40,
    "[KLASÖR] Klasör seçildi (yol gizli)",
    "[KLASÖR] Alt dosyalar taranacak (yol gizli)",
    "[DOSYA] Dosya seçildi (ad gizli)",
    "[BASLATILIYOR] Dosya/klasör işlenecek (yol gizli)",
    "[SIRADAKI] Sonraki dosya başlatılıyor (ad gizli)...",
    "[AUTO-RESET] State temizlendi",
    "[READER ERR] İşçi günlüğü okunamadı; ayrıntılar Tanılama Günlüğü'nde.",
    "[READER2 ERR] İşçi günlüğü okunamadı; ayrıntılar Tanılama Günlüğü'nde.",
    "[UYARI] Rapor kopyalama hatası; ayrıntılar Tanılama Günlüğü'nde.",
    "[CRITICAL ERROR] İşçi başlatılamadı veya beklenmedik biçimde kapandı; Tanılama Günlüğü'ne bakın.",
    "[İşçi] Dosya işlemi tamamlandı",
    "[İşçi] Dosya işlemi başarısız; ayrıntılar gizli",  # legacy in-memory status
    "[İşçi] Dosya işlemi başarısız; hata yerel çıktıda",
    "QA KONTROL: Dosya seçildi (yol gizli)",
    "[OK] QA bitti — rapor kaydedildi (yol gizli)",
    "[UYARI] QA bitti ama rapor kopyalanamadı",
    "■ Durduruldu — Tekrar başlatabilirsiniz",
    "[ Sifirlandi -- yeni ceviriye hazir ]",
    "[Sözlük] İşçi tamamlandı (ham çıktı ve adlar gizli)",  # legacy in-memory status
    "[Sözlük] İşçi başarısız (ham çıktı gizli)",
    "[Sözlük] İşçi tamamlandı (ayrıntı Sözlük sayfasında)",
    "[Sözlük] İşçi başarısız (ayrıntı Sözlük sayfasında)",
} | {f"[NEDEN] {tip}" for tip in _FAILURE_TIPS.values()})
_PAGE_COUNTERS = (
    (re.compile(r"\[DOSYA\] (\d{1,6}) dosya seçildi \(adlar gizli\)"),
     "[DOSYA] {} dosya seçildi (adlar gizli)"),
    (re.compile(r"\[BASLATILIYOR\] (\d{1,6}) dosya işlenecek \(adlar gizli\)"),
     "[BASLATILIYOR] {} dosya işlenecek (adlar gizli)"),
    (re.compile(r"\[TOPLU ÇALIŞMA\] (\d{1,6}) dosya — tek işçi \(adlar gizli\)"),
     "[TOPLU ÇALIŞMA] {} dosya — tek işçi (adlar gizli)"),
    (re.compile(r"\[RAPORLAR\] (\d{1,6}) HTML rapor 'reports/' klasörüne kopyalandı"),
     "[RAPORLAR] {} HTML rapor 'reports/' klasörüne kopyalandı"),
    (re.compile(r"\[OK\] PID=(\d{1,10}) baslatildi, output bekleniyor\.\.\."),
     "[OK] PID={} baslatildi, output bekleniyor..."),
    (re.compile(r"\[BITTI\] returncode=(-?\d{1,11})"),
     "[BITTI] returncode={}"),
    (re.compile(r"\[HATA\] QA başarısız — kod (-?\d{1,11})"),
     "[HATA] QA başarısız — kod {}"),
)
_PAGE_QA = re.compile(r"\[QA\] OK=(\d{1,6}) WARN=(\d{1,6}) ERR=(\d{1,6}) TAG=(\d{1,6})")
_PAGE_HTTP_HINT = re.compile(r"\[NEDEN\] Sağlayıcı isteği reddetti \(HTTP (\d{3})\)\.")


def _provider_http_tip(status: int) -> str:
    """Fixed, actionable text from a *numeric* terminal HTTP code only."""
    if status in (401, 403):
        remedy = "Hesap/erişimi sağlayıcıda doğrulayın."
    elif status in (402, 429):
        remedy = "Kota ve varsa Retry-After süresini kontrol edin."
    elif status == 404:
        remedy = "Modeli ve API yolunu canlı katalogda doğrulayın."
    else:
        remedy = "İstek ve sağlayıcı ayarlarını kontrol edin."
    return (f"Sağlayıcı isteği reddetti (HTTP {status}). {remedy} "
            "Ayrıntı için aynı run'ın yerel işçi çıktısına bakın.")


def public_page_status_line(raw: str) -> str | None:
    """Show only reconstructed, application-owned statuses in the shared log."""
    if not isinstance(raw, str):
        return None
    if raw in _PAGE_STATUSES:
        return raw  # Exact fixed literal, never an exception or worker message.
    http = _PAGE_HTTP_HINT.match(raw)
    if http:
        status = int(http.group(1))
        expected = f"[NEDEN] {_provider_http_tip(status)}"
        if 400 <= status < 500 and raw == expected:
            return expected  # Only the number is variable; no response body.
    qa = _PAGE_QA.fullmatch(raw)
    if qa:
        ok, warn, err, tag = map(int, qa.groups())
        return f"[QA] OK={ok} WARN={warn} ERR={err} TAG={tag}"
    for pattern, template in _PAGE_COUNTERS:
        match = pattern.fullmatch(raw)
        if match:
            return template.format(int(match.group(1)))
    return None


class WorkerStream:
    """Turn potentially sensitive subprocess output into safe diagnostic codes.

    Only `public_worker_status_line` may forward reconstructed status text to
    the UI. No raw line or exception message is copied to persistent files.
    """
    def __init__(self, worker: str, run_id: str, recorder: DiagnosticRecorder | None = None):
        self.worker = worker if worker in ROLES else "worker"
        self.run_id = _safe_run_id(run_id)
        self.recorder = recorder
        self._frames: list[dict] | None = None
        self._trace_lines = 0

    def _emit(self, event: str, *, level: str = "WARNING", **fields) -> None:
        target = self.recorder.record if self.recorder is not None else record
        target(event, level=level, worker=self.worker, run_id=self.run_id, **fields)

    def feed(self, raw: str) -> None:
        line = _ANSI.sub("", str(raw)).strip()[:8192]
        if not line:
            return
        if line == "Traceback (most recent call last):":
            if self._frames is not None:
                self.finish()  # chained error; keep the first failure too
            self._frames = []
            self._trace_lines = 0
            return
        if self._frames is not None:
            self._trace_lines += 1
            frame = _FRAME.match(line)
            if frame:
                self._frames.append({"file": frame.group(1), "line": int(frame.group(2))})
            exception = _EXC_LINE.match(line)
            if exception:
                self._emit("worker_traceback", level="ERROR", error_type=exception.group(1),
                           frames=self._frames)
                self._frames = None
            elif self._trace_lines >= 80:
                self.finish()
            if self._frames is not None or exception:
                return
        # Only these status *shapes* may be persisted. Provider requests are
        # captured in the worker itself,
        # where their real exception types and HTTP status codes are available.
        lower = line.lower()
        if lower.startswith(("[critical error]", "[reader err]", "[reader2 err]",
                              "[hata]", "dosya hatası:", "hata:")):
            candidate = _EXC_LINE.match(line.split(":", 1)[-1].strip())
            self._emit("worker_error", level="ERROR",
                       error_type=candidate.group(1) if candidate else None)

    def finish(self) -> None:
        if self._frames is not None:
            self._emit("worker_traceback", level="ERROR", frames=self._frames)
            self._frames = None


def recent_events(*, limit: int = 60, root: Path | None = None,
                  min_level: str = "INFO") -> list[dict]:
    """Bounded tail for an optional local UI viewer, never a public HTTP route."""
    directory = logs_dir(root)
    if not directory.is_dir():
        return []
    priority = {"INFO": 0, "WARNING": 1, "ERROR": 2, "CRITICAL": 3}
    threshold = priority.get(min_level, 0)
    events = []
    try:
        paths = sorted((p for p in directory.glob("nexus-*.jsonl*")
                        if p.is_file() and not p.is_symlink()),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:MAX_LOG_FILES]
        for path in paths:
            with path.open("rb") as stream:
                stream.seek(0, os.SEEK_END)
                start = max(0, stream.tell() - 65_536)
                stream.seek(start)
                if start:
                    stream.readline()  # discard incomplete first JSONL record
                for line in stream:
                    if len(line) > 4096:
                        continue
                    try:
                        item = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if (isinstance(item, dict) and isinstance(item.get("at"), str)
                            and isinstance(item.get("level"), str)
                            and priority.get(item["level"], -1) >= threshold):
                        events.append(item)
    except OSError:
        pass
    return sorted(events, key=lambda item: item["at"])[-max(1, min(limit, 200)):]


def public_failure_hint(run_id: str | None, *, root: Path | None = None) -> str | None:
    """Fixed, private-journal-derived hint for one failed worker run.

    A MediaID warning alone never explains a worker failure. No exception
    message, path, subtitle text, model ID or worker stdout is rendered here.
    An older worker that did not record a reason may yield no hint at all.
    """
    run_id = _safe_run_id(run_id)
    if run_id == "unknown":
        return None
    items = [item for item in recent_events(root=root, min_level="WARNING", limit=200)
             if item.get("run") == run_id and item.get("role") in ("manual", "ui")]
    last_reason = None
    last_provider = None
    for index, item in enumerate(items):
        if (item.get("stage") == "translation" and
                item.get("event") in ("worker_error", "translation_source_unavailable") and
                isinstance(item.get("reason"), str) and
                item["reason"] in FAILURE_REASONS):
            last_reason = (index, item["reason"])
        # Only terminal provider events can stop this worker. An ordinary
        # MediaID timeout/warning is never evidence of a translation failure.
        if (item.get("stage") in ("translation", "other") and
                isinstance(item.get("provider"), str) and
                item["provider"] in PROVIDERS - {"none"}):
            if (item.get("event") == "provider_http_error" and
                    isinstance(item.get("status"), int) and
                    not isinstance(item["status"], bool) and 400 <= item["status"] < 500):
                last_provider = (index, _provider_http_tip(item["status"]))
            elif item.get("event") == "provider_no_content":
                last_provider = (index, _FAILURE_TIPS["provider_no_content"])
    # In a batch, the last cause wins. A fixed generic provider-halt marker
    # immediately after a real HTTP/no-content event does not hide that event.
    if last_reason and (not last_provider or last_reason[0] > last_provider[0]):
        if last_reason[1] not in ("pipeline_failed", "provider_halt") or not last_provider:
            return f"[NEDEN] {_FAILURE_TIPS[last_reason[1]]}"
    if last_provider:
        return f"[NEDEN] {last_provider[1]}"
    if last_reason:
        return f"[NEDEN] {_FAILURE_TIPS[last_reason[1]]}"
    if any(item.get("event") == "worker_error" and
           item.get("stage") == "startup" and
           item.get("error_type") == "CatalogError" for item in items):
        return f"[NEDEN] {_FAILURE_TIPS['catalog_unavailable']}"
    if any(item.get("event") == "worker_error" and
           item.get("stage") == "translation" and
           item.get("error_type") == "SubtitleTranslationError" for item in items):
        return f"[NEDEN] {_FAILURE_TIPS['no_safe_translation']}"
    if any(item.get("event") == "worker_error" and
           item.get("stage") == "translation" and
           isinstance(item.get("error_type"), str) and
           item["error_type"] in ERROR_TYPES for item in items):
        return f"[NEDEN] {_FAILURE_TIPS['pipeline_exception']}"
    if any(item.get("event") == "translation_no_input" and
           item.get("stage") == "translation" for item in items):
        return f"[NEDEN] {_FAILURE_TIPS['no_input']}"
    return None


def display_event(item: dict) -> str:
    """Show only known fields even if a local JSONL file has been edited."""
    try:
        at = datetime.fromisoformat(item.get("at", "")).astimezone().strftime("%d.%m %H:%M:%S")
    except (TypeError, ValueError):
        at = "--"

    def allowed(key: str, choices: set[str], default: str = "") -> str:
        value = item.get(key)
        return value if isinstance(value, str) and value in choices else default

    parts = [at, allowed("level", LEVELS, "INFO"), allowed("role", ROLES, "worker"),
             allowed("event", EVENTS, "worker_error")]
    for key, choices in (("worker", ROLES), ("stage", STAGES),
                         ("provider", PROVIDERS), ("logger", _LOGGER_ROOTS)):
        value = allowed(key, choices)
        if value:
            parts.append(f"{key}={value}")
    error_type = allowed("error_type", ERROR_TYPES)
    if error_type:
        parts.append(f"type={error_type}")
    reason = allowed("reason", FAILURE_REASONS)
    if reason:
        parts.append(f"reason={reason}")
    page = allowed("page", _PAGE_KEYS)
    if page:
        parts.append(f"page={page}")
    run_id = _safe_run_id(item.get("run"))
    if run_id != "unknown":
        parts.append(f"run={run_id}")
    for key in ("returncode", "status", "qa_errors", "qa_warnings", "failed_files"):
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and -999_999 <= value <= 999_999:
            parts.append(f"{key}={value}")
    frames = item.get("frames", [])
    if isinstance(frames, list):
        for frame in reversed(frames[-8:]):
            if not isinstance(frame, dict) or frame.get("module") not in _APP_FRAMES.values():
                continue
            line = frame.get("line")
            if isinstance(line, int) and not isinstance(line, bool) and 0 <= line <= 999_999:
                parts.append(f"at={frame['module']}:{line}")
                break
    return "  ".join(parts)
