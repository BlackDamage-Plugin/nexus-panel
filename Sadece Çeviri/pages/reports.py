"""
pages/reports.py
================
Çeviri raporu sayfası.
"""
import os, json, sys, html
from nicegui import ui
from nexus_reports import copy_qa_report
from nexus_diagnostics import (WorkerStream, new_run_id, record,
                               public_worker_status_line, qa_counts_line)
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR,
    worker_command, prepare_worker_env,
)
from pages.helpers import get_prefs, nbtn

import hashlib
import math
import subprocess
from urllib.parse import quote

JOURNAL_FOLDER = "Günlük Kayıtları"
ARTIFACT_SUFFIXES = (
    (".flight_log.json", "flight_json"), (".flight_log.md", "flight_md"),
    (".report.html", "html"), (".report.json", "json"), (".html", "legacy_html"),
)
ARTIFACT_LABELS = {
    "html": "HTML Raporu Aç", "legacy_html": "Eski HTML Raporu Aç",
    "flight_md": "Kara Kutu Günlüğü (.flight_log.md) Görüntüle",
    "flight_json": "Kara Kutu JSON (.flight_log.json)", "json": "Rapor JSON (.report.json)",
}
_ARTIFACT_ORDER = ("html", "legacy_html", "flight_md", "flight_json", "json")
_IGNORED_DIRS = {".git", ".arena", ".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
_MAX_ARTIFACT_BYTES = 2 * 1024 * 1024


def artifact_kind(filename):
    """Return (kind, shared stem) for supported names, including old HTML."""
    name = os.path.basename(os.fspath(filename))
    lower = name.casefold()
    for suffix, kind in ARTIFACT_SUFFIXES:
        if lower.endswith(suffix):
            stem = name[:-len(suffix)]
            return (kind, stem) if stem else (None, "")
    return None, ""


def report_search_roots():
    """Frozen assets stay read-only; source mode retains the legacy search."""
    roots = [REPORTS_CENTRAL_DIR, REPORT_DIR, os.path.join(REPORT_DIR, JOURNAL_FOLDER)]
    if not getattr(sys, "frozen", False):
        roots += [BASE_DIR, os.path.join(BASE_DIR, "Çevrilenler"),
                  os.path.join(BASE_DIR, "Çevrilenler", JOURNAL_FOLDER), os.path.join(BASE_DIR, "Çevrilecekler"), PARENT_DIR,
                  os.path.join(PARENT_DIR, "reports"), os.path.join(PARENT_DIR, "Çevrilenler"),
                  os.path.join(PARENT_DIR, "Çevrilenler", JOURNAL_FOLDER), os.path.join(PARENT_DIR, "Çevrilecekler")]
    unique = []
    seen = set()
    for root in roots:
        if not root:
            continue
        root = os.path.abspath(os.fspath(root))
        key = os.path.normcase(root)
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _inside(path, root):
    try:
        return os.path.normcase(os.path.commonpath((os.path.realpath(path), os.path.realpath(root)))) == os.path.normcase(os.path.realpath(root))
    except (OSError, ValueError, TypeError):
        return False


def scan_report_artifacts(roots=None, parent_dir=None):
    """Group companions by directory + stem; never follow symlinks or duplicates."""
    if roots is None:
        roots = report_search_roots()
    if isinstance(roots, (str, os.PathLike)):
        roots = [roots]
    parent = os.path.abspath(os.fspath(parent_dir or PARENT_DIR))
    groups, seen = {}, set()
    for supplied in roots:
        if not supplied:
            continue
        root = os.path.abspath(os.fspath(supplied))
        if not os.path.isdir(root) or os.path.islink(root):
            continue
        for directory, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in _IGNORED_DIRS and not d.startswith(".")
                             and not os.path.islink(os.path.join(directory, d)))
            for filename in sorted(files):
                kind, stem = artifact_kind(filename)
                if not kind:
                    continue
                path = os.path.join(directory, filename)
                try:
                    if os.path.islink(path) or not _inside(path, root) or not os.path.isfile(path):
                        continue
                    real = os.path.normcase(os.path.realpath(path))
                    if real in seen:
                        continue
                    stat = os.stat(path)
                except (OSError, ValueError):
                    continue
                seen.add(real)
                key = (os.path.normcase(os.path.realpath(directory)), stem.casefold())
                if key not in groups:
                    try:
                        label = os.path.relpath(directory, parent).replace("\\", "/")
                    except ValueError:
                        label = os.path.basename(directory)
                    groups[key] = {"name": stem, "directory": directory, "label": label + "/",
                                    "id": hashlib.sha256((key[0] + "\0" + key[1]).encode("utf-8")).hexdigest()[:16],
                                    "files": {}, "mtime": 0, "size": 0}
                group = groups[key]
                current = group["files"].get(kind)
                if current and current["mtime"] >= stat.st_mtime:
                    continue
                if current:
                    group["size"] -= current["size"]
                group["files"][kind] = {"path": path, "name": filename, "mtime": stat.st_mtime, "size": stat.st_size}
                group["mtime"] = max(group["mtime"], stat.st_mtime)
                group["size"] += stat.st_size
    result = list(groups.values())
    for group in result:
        group["path"] = next((group["files"][k]["path"] for k in _ARTIFACT_ORDER if k in group["files"]), "")
    return sorted(result, key=lambda r: (-r["mtime"], r["name"].casefold(), r["directory"].casefold()))


def read_artifact_text(path, max_bytes=_MAX_ARTIFACT_BYTES):
    """Read a bounded local artifact as text, without interpreting Markdown/HTML."""
    if not path or not os.path.isfile(path) or os.path.islink(path):
        return "", False
    try:
        with open(path, "rb") as handle:
            raw = handle.read(max_bytes + 1)
        truncated = len(raw) > max_bytes
        return raw[:max_bytes].decode("utf-8-sig", errors="replace").replace("\r\n", "\n"), truncated
    except (OSError, ValueError):
        return "", False


def read_artifact_json(path):
    text, truncated = read_artifact_text(path)
    if not text or truncated:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except (ValueError, RecursionError):
        return None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _pick(data, *keys):
    for key in keys:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _count(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, dict):
        for key in ("count", "total", "value"):
            if key in value:
                found = _count(value[key])
                if found is not None:
                    return found
        return len(value)
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, (int, float, str)):
        try:
            number = float(value)
            if math.isfinite(number) and number >= 0:
                return int(number)
        except (ValueError, OverflowError):
            pass
    return None


def _score(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
        if math.isfinite(number) and 0 <= number <= 100:
            return round(number, 1)
    except (ValueError, OverflowError):
        pass
    return None


def _grade(score):
    try:
        from processor.translation_quality_report import GRADE_THRESHOLDS
    except (ImportError, AttributeError):
        GRADE_THRESHOLDS = (("S", 95), ("A", 85), ("B", 70), ("C", 50), ("D", 0))
    return next((grade for grade, limit in GRADE_THRESHOLDS if score >= limit), "D")


def _quality(data, explicit=False):
    for key in ("translation_quality", "quality_report", "quality", "translation_quality_report"):
        if isinstance(data.get(key), dict):
            quality = _quality(data[key], explicit=True)
            if quality:
                return quality
    grade = _pick(data, "quality_grade", "grade")
    score = _score(_pick(data, "quality_score", "score"))
    if isinstance(grade, str):
        grade = grade.strip().upper()
        if grade not in ("S", "A", "B", "C", "D"):
            grade = None
    else:
        grade = None
    if score is not None and (grade or explicit or any(k in data for k in ("quality_score", "quality_grade"))):
        return {"grade": grade or _grade(score), "score": score}
    if grade and score is None:
        return {"grade": grade, "score": None}
    if score is not None and ("breakdown" in data or "stats" in data):
        return {"grade": _grade(score), "score": score}
    return None


def _field(data, aliases):
    for key in aliases:
        if key in data and data[key] is not None:
            return data[key]
    return None


def _metric(data, aliases):
    return _count(_field(data, aliases))


def summarize_report_data(data):
    """Extract bounded, known counters; never propagate raw report messages to badges."""
    data = _dict(data)
    sources = [data]
    for key in ("summary", "stats", "metrics", "data", "report", "engines"):
        if isinstance(data.get(key), dict):
            sources.append(data[key])
    def section(names):
        for source in sources:
            for name in names:
                if isinstance(source.get(name), dict):
                    return source[name]
            stages = source.get("stages")
            if isinstance(stages, dict):
                for name in names:
                    if isinstance(stages.get(name), dict):
                        return stages[name]
                    for key, value in stages.items():
                        if isinstance(key, str) and key.casefold().replace("-", "_") == name.casefold().replace("-", "_") and isinstance(value, dict):
                            return value
        return {}
    def metric(names):
        for source in sources:
            value = _metric(source, names)
            if value is not None:
                return value
        return None
    sanitizer = section(("sanitizer_stats", "sanitizer_v2_stats", "sanitizer_v2", "sanitizer", "Sanitizer-V2"))
    song = section(("song_engine_stats", "song_engine", "song", "SongEngine"))
    qa = section(("qa_rescue", "qa_rescue_stats", "qa_rescue_stats_v2", "QA-Rescue"))
    if not qa:
        nested = section(("qa_stats", "qa"))
        qa = _dict(nested.get("qa_rescue")) or nested
    ai = section(("ai", "ai_stats", "ai_summary"))
    def known(section_data, fields):
        out = {}
        for target, aliases in fields.items():
            value = _metric(section_data, aliases)
            if value is not None:
                out[target] = value
        return out
    san = known(sanitizer, {
        "merged_groups": ("merged_groups", "groups_merged", "merged_group_count", "merged_groups_count", "merged", "groups"),
        "removed_layers": ("removed_layers", "layers_removed", "removed_layer_count", "removed_layers_count", "layers"),
        "removed_vectors": ("removed_vectors", "vectors_removed", "removed_vector_count", "removed_vectors_count", "vectors"),
        "outline_styles": ("outline_styles", "outline_style_count", "outline_styles_count", "outline_count", "outlines"),
    })
    song_data = known(song, {
        "groups": ("groups", "song_groups", "group_count", "processed_groups"),
        "translated_lines": ("translated_lines", "lines_translated", "translated_line_count", "lines_sent", "song_lines_sent", "lines"),
        "api_calls": ("api_calls", "calls", "api_call_count", "requests"),
        "timeout": ("timeouts", "timeout", "timeout_count", "timeouts_count", "timeout_errors"),
        "errors": ("errors", "error_count", "errors_count", "failed", "failures"),
    })
    qa_data = known(qa, {
        "rescued": ("rescued", "rescued_lines", "rescued_count", "fixed"),
        "remaining": ("remaining", "remaining_lines", "remaining_count", "untranslated", "still_en"),
        "total_checked": ("total_checked", "checked", "total", "checked_count"),
        "signs_missed": ("signs_missed", "signs", "signs_missed_count"),
    })
    calls = _metric(ai, ("calls", "api_calls", "call_count", "requests", "request_count", "total_calls"))
    if calls is None:
        calls = metric(("ai_calls", "ai_call_count", "ai_requests", "total_ai_calls", "api_calls", "calls", "requests"))
    if calls is None:
        calls = song_data.get("api_calls")
    errors = _metric(ai, ("errors", "error_count", "failures", "failed"))
    if errors is None:
        errors = metric(("ai_errors", "ai_error_count", "error_count"))
    if errors is None:
        errors = song_data.get("errors")
    quality = None
    for source in sources:
        quality = _quality(source)
        if quality:
            break
    return {"sanitizer": san or None, "song": song_data or None, "qa": qa_data or None,
            "ai_calls": calls, "ai_errors": errors, "quality": quality}


def load_report_summary(record):
    """Prefer report JSON, fall back to flight JSON; avoid double counting companions."""
    merged = {"sanitizer": None, "song": None, "qa": None, "ai_calls": None, "ai_errors": None, "quality": None}
    for kind in ("json", "flight_json"):
        entry = record.get("files", {}).get(kind, {})
        data = read_artifact_json(entry.get("path"))
        if data is None:
            continue
        current = summarize_report_data(data)
        for key, value in current.items():
            if value is None:
                continue
            if isinstance(value, dict):
                merged[key] = {**value, **(merged[key] or {})}
            elif merged[key] is None or (key in ("ai_calls", "ai_errors") and value > merged[key]):
                merged[key] = value
    return merged


def report_url(path):
    return "/api/serve_report?path=" + quote(os.fspath(path), safe="")


def open_local_path(path):
    """Open a scanned path using the local desktop when available."""
    if not path or not os.path.exists(path):
        return False
    if hasattr(os, "startfile"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif sys.platform.startswith("linux"):
        subprocess.Popen(["xdg-open", path])
    else:
        return False
    return True



def _btn(label, *, click=None, variant="primary", full=False):
    el = ui.element("button").classes(
        f"nx-btn nx-btn-{variant}" + (" nx-btn-full" if full else ""))
    with el:
        ui.html(label)
    if click is not None:
        el.on("click", click)
    return el


def _badge(text, kind="info"):
    return ui.html(f'<span class="nx-badge is-{kind}">{html.escape(str(text))}</span>')


def build_reports():
    """HTML raporları, eski yan dosyaları ve beta.35 kara kutu günlükleri."""
    from datetime import datetime as dt

    records = scan_report_artifacts()

    def _open(path):
        try:
            if not open_local_path(path):
                ui.notify("Klasör veya dosya açılamadı.", type="warning")
        except OSError as exc:
            record("worker_error", level="WARNING", worker="qa", stage="reports", exc=exc)
            ui.notify("Klasör veya dosya açılamadı (ayrıntılar gizli).", type="negative")

    _summaries = {}

    def _summary(rec):
        if rec["id"] not in _summaries:
            _summaries[rec["id"]] = load_report_summary(rec)
        return _summaries[rec["id"]]

    def _is_problem(rec):
        d = _summary(rec)
        if d.get("ai_errors"):
            return True
        song = d.get("song") or {}
        if song.get("errors") or song.get("timeout"):
            return True
        qa = d.get("qa") or {}
        if qa.get("remaining"):
            return True
        q = d.get("quality") or {}
        return q.get("grade") in ("C", "D")

    def _has_flight(rec):
        return any(k in rec["files"] for k in ("flight_md", "flight_json"))

    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">📄 Raporlar &amp; Kara Kutu Günlükleri</div>')
                ui.html(f'<div class="nx-page-sub">HTML raporları, Günlük Kayıtları ve QA kalite kontrolü · '
                        f'{html.escape(os.fspath(REPORTS_CENTRAL_DIR))}</div>')

        # ── Özet kartları ─────────────────────────────────────────────────────
        scores = [v["quality"]["score"] for v in (_summary(r) for r in records)
                  if v.get("quality") and v["quality"].get("score") is not None]
        avg_score = f"{sum(scores) / len(scores):.1f} / 100" if scores else "—"
        journal_count = sum(1 for r in records if JOURNAL_FOLDER in r.get("label", ""))
        with ui.element("div").classes("nx-grid-3"):
            for title, value, kind in (
                ("Toplam Rapor", str(len(records)), "is-info"),
                ("Ortalama Kalite Puanı", avg_score, "is-ok" if scores else "is-info"),
                ("Günlük Kaydı Sayısı", str(journal_count), "is-info"),
            ):
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html(f'<div class="nx-card-title">{title}</div>')
                    _badge(value, kind)

        # ── QA Çalıştır Kartı ──────────────────────────────────────────────────
        from ng_config import SCRIPT_QA
        _qa_state = {"running": False, "ok": "—", "warn": "—", "err": "—", "tag": "—"}

        with ui.element("div").classes("nx-card"):
            with ui.element("div").classes("nx-card-header"):
                ui.html('<div class="nx-card-title">✅ QA Kalite Kontrolü</div>')

            with ui.element("div").classes("nx-wrap-row"):
                qa_path_inp = ui.input(placeholder="ASS / SRT / VTT dosya yolu...")

                def browse_ass():
                    try:
                        import tkinter as tk
                        from tkinter import filedialog
                        root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
                        chosen = filedialog.askopenfilename(
                            title="ASS / SRT / VTT dosyası seç",
                            filetypes=[("Altyazı", "*.ass *.srt *.vtt"), ("Tümü", "*.*")]
                        )
                        root.destroy()
                        if chosen:
                            qa_path_inp.value = chosen
                    except Exception as e:
                        record("worker_error", level="WARNING", worker="qa", stage="ui", exc=e)
                        ui.notify("Dosya seçimi başarısız; ayrıntılar gizli.", type="negative")

                _btn("📁", click=browse_ass, variant="secondary")

                # Stat etiketleri — canlı güncellenir
                qa_ok_lbl   = ui.html('<span class="nx-badge is-ok">✅ —</span>')
                qa_warn_lbl = ui.html('<span class="nx-badge is-warn">⚠️ —</span>')
                qa_err_lbl  = ui.html('<span class="nx-badge is-err">❌ —</span>')
                qa_tag_lbl  = ui.html('<span class="nx-badge is-info">🔠 —</span>')

            def _set_qa_counts(counts):
                ok, warn, err, tag = (map(str, counts) if counts is not None
                                      else ("—",) * 4)
                qa_ok_lbl.set_content(f'<span class="nx-badge is-ok">✅ {ok}</span>')
                qa_warn_lbl.set_content(f'<span class="nx-badge is-warn">⚠️ {warn}</span>')
                qa_err_lbl.set_content(f'<span class="nx-badge is-err">❌ {err}</span>')
                qa_tag_lbl.set_content(f'<span class="nx-badge is-info">🔠 {tag}</span>')

            # Progress log kutusu
            qa_log = ui.element("div").classes("nx-card")
            with qa_log:
                ui.html(f'<span style="color:{C["MUTED"]}">QA çalıştırmak için dosya seçin ve butona basın...</span>')

            async def run_qa():
                import asyncio
                fpath = qa_path_inp.value.strip()
                if not fpath:
                    ui.notify("Önce bir ASS/SRT/VTT dosyası seçin!", type="warning"); return
                if not os.path.isfile(fpath) or os.path.splitext(fpath)[1].lower() not in ('.ass', '.srt', '.vtt'):
                    ui.notify("Var olan bir ASS/SRT/VTT dosyası seçin!", type="negative"); return
                if _qa_state["running"]:
                    ui.notify("QA zaten çalışıyor...", type="info"); return

                _qa_state["running"] = True
                _set_qa_counts(None)  # Never carry a prior success into a new/failed run.
                qa_log.clear()
                with qa_log:
                    ui.html(f'<span style="color:{C["CYAN"]}">QA başlatılıyor (dosya adı gizli)...</span>')

                run_id = new_run_id()
                worker_started = False
                try:
                    _no_win = 0x08000000 if os.name == "nt" else 0
                    env = prepare_worker_env()
                    env["NEXUS_DIAGNOSTIC_RUN_ID"] = run_id
                    proc = await asyncio.create_subprocess_exec(
                        *worker_command("qa", [fpath]),
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.STDOUT,
                        creationflags=_no_win,
                        cwd=PARENT_DIR,
                        env=env,
                    )
                    worker_started = True
                    record("worker_started", worker="qa", stage="qa", run_id=run_id)
                    stdout, _ = await proc.communicate()
                    output = stdout.decode("utf-8", errors="replace") if stdout else ""
                    stream = WorkerStream("qa", run_id)
                    safe_lines = []
                    counts = None
                    for line in output.splitlines():
                        stream.feed(line)
                        safe = public_worker_status_line(line, "qa")
                        if safe:
                            safe_lines.append(safe)
                            counts = qa_counts_line(line)
                    stream.finish()
                    record("worker_finished" if proc.returncode == 0 else "worker_failed",
                           worker="qa", stage="qa", run_id=run_id, returncode=proc.returncode)
                    if proc.returncode != 0:
                        counts = None
                        safe_lines = []  # Never show success counters from a failed worker.

                    # The worker's stdout can include subtitle text, paths and
                    # account metadata. Show only rebuilt counters, not output.
                    qa_log.clear()
                    with qa_log:
                        summary = "\n".join(safe_lines[-3:]) if safe_lines else (
                            "QA işçisi tamamlandı; ham çıktı gizli." if proc.returncode == 0 else
                            "QA işçisi başarısız; ham çıktı gizli. Tanılama Günlüğü'nü inceleyin.")
                        ui.html(html.escape(summary).replace("\n", "<br>"))
                    _set_qa_counts(counts)

                    if proc.returncode == 0:
                        copied = copy_qa_report(fpath, REPORTS_CENTRAL_DIR)
                        if not copied:
                            record("qa_report_missing", worker="qa", stage="reports", run_id=run_id)
                        ui.notify("QA tamamlandı ✅ Raporu görmek için Yenile'ye basın." if copied
                                  else "QA tamamlandı; rapor bulunamadı.",
                                  type="positive" if copied else "warning", timeout=7000)
                    else:
                        ui.notify("QA başarısız; Tanılama Günlüğü'ndeki aynı koşu olaylarını inceleyin.",
                                  type="negative")

                except Exception as e:
                    record("worker_error" if worker_started else "worker_launch_failed",
                           worker="qa", stage="qa", run_id=run_id, exc=e)
                    _set_qa_counts(None)
                    qa_log.clear()
                    with qa_log:
                        ui.html(f'<span style="color:{C["RED"]}">QA çalıştırılamadı; ayrıntılar gizli.</span>')
                    ui.notify("QA hatası; Tanılama Günlüğü'nü inceleyin.", type="negative")
                finally:
                    _qa_state["running"] = False

            _btn("▶ QA ÇALIŞTIR", click=run_qa, variant="primary", full=True)

        # ── Önizleme dialogları ───────────────────────────────────────────────
        _selected = {"record": None, "kind": None, "path": None}

        def _delete_selected():
            path = _selected["path"]
            if not path or not os.path.isfile(path):
                return
            try:
                os.remove(path)
                kind = _selected["kind"]
                rec = _selected["record"]
                rec["files"].pop(kind, None)
                if not rec["files"] and rec in records:
                    records.remove(rec)
                _selected.update(record=None, kind=None, path=None)
                _render_list()
                _html_dialog.close()
                _log_dialog.close()
                ui.notify("Seçili dosya silindi", type="warning")
            except OSError as exc:
                record("worker_error", level="WARNING", worker="qa", stage="reports", exc=exc)
                ui.notify("Rapor silinemedi (ayrıntılar gizli).", type="negative")

        with ui.dialog() as _html_dialog, ui.card().classes("nx-card"):
            ui.html('<div class="nx-card-title">HTML Raporu</div>')
            _html_wrap = ui.html("")
            with ui.element("div").classes("nx-wrap-row"):
                _btn("🌐 Tarayıcıda Aç", click=lambda: _open(_selected["path"]), variant="secondary")
                _btn("📁 Klasörü Aç",
                     click=lambda: _open(os.path.dirname(_selected["path"]) if _selected["path"] else ""),
                     variant="secondary")
                _btn("🗑️ Sil", click=_delete_selected, variant="danger")
                _btn("Kapat", click=_html_dialog.close, variant="secondary")

        with ui.dialog() as _log_dialog, ui.card().classes("nx-card"):
            ui.html('<div class="nx-card-title">Kara Kutu Günlüğü</div>')
            with ui.tabs() as _log_tabs:
                _tab_md = ui.tab("md", label="Kara Kutu (.md)")
                _tab_json = ui.tab("json", label="Rapor JSON")
            with ui.tab_panels(_log_tabs, value="md").classes("nx-card"):
                with ui.tab_panel("md"):
                    _md_view = ui.label("")
                with ui.tab_panel("json"):
                    _json_view = ui.label("")
            with ui.element("div").classes("nx-wrap-row"):
                _btn("🌐 Tarayıcıda Aç", click=lambda: _open(_selected["path"]), variant="secondary")
                _btn("📁 Klasörü Aç",
                     click=lambda: _open(os.path.dirname(_selected["path"]) if _selected["path"] else ""),
                     variant="secondary")
                _btn("🗑️ Sil", click=_delete_selected, variant="danger")
                _btn("Kapat", click=_log_dialog.close, variant="secondary")

        def _open_html(rec):
            _selected.update(record=rec, kind=None, path=None)
            kind = "html" if "html" in rec["files"] else ("legacy_html" if "legacy_html" in rec["files"] else None)
            if not kind:
                _html_wrap.set_content('<div class="nx-card-desc">Bu kayıt için HTML raporu yok.</div>')
            else:
                path = rec["files"][kind]["path"]
                _selected.update(kind=kind, path=path)
                _html_wrap.set_content(
                    f'<iframe id="report-iframe" title="HTML rapor önizleme" src="{html.escape(report_url(path), quote=True)}" '
                    f'style="width:100%;height:min(70vh,640px);border:none;display:block;background:#fff"></iframe>')
            _html_dialog.open()

        def _open_log(rec):
            _selected.update(record=rec, kind=None, path=None)
            md_entry = rec["files"].get("flight_md") or rec["files"].get("flight_json")
            json_entry = rec["files"].get("flight_json") or rec["files"].get("json")
            if md_entry:
                _selected["kind"] = "flight_md" if "flight_md" in rec["files"] else "flight_json"
                _selected["path"] = md_entry["path"]
            text, truncated = read_artifact_text(md_entry["path"]) if md_entry else ("", False)
            if md_entry and _selected["kind"] == "flight_json":
                data = read_artifact_json(md_entry["path"])
                text = json.dumps(data, ensure_ascii=False, indent=2) if data else "JSON okunamadı."
            _md_view.set_text(text or "Kara kutu günlüğü bulunamadı." +
                              (" (Önizleme 2 MiB ile sınırlandı.)" if truncated else ""))
            if json_entry:
                data = read_artifact_json(json_entry["path"])
                _json_view.set_text(json.dumps(data, ensure_ascii=False, indent=2)
                                    if data is not None else "JSON okunamadı veya sınırdan büyük.")
            else:
                _json_view.set_text("Rapor JSON dosyası yok.")
            _log_dialog.open()

        # ── Arama + filtre çipleri ────────────────────────────────────────────
        _filter_state = {"q": "", "mode": "all"}

        def _matches(rec):
            q = _filter_state["q"]
            if q and q not in rec["name"].casefold() and q not in rec.get("label", "").casefold():
                return False
            mode = _filter_state["mode"]
            if mode == "problem" and not _is_problem(rec):
                return False
            if mode == "flight" and not _has_flight(rec):
                return False
            return True

        with ui.element("section").classes("nx-card"):
            with ui.element("div").classes("nx-wrap-row"):
                search_inp = ui.input(placeholder="Raporlarda ara...")

                def _on_search(e):
                    _filter_state["q"] = (e.args if isinstance(e.args, str) else search_inp.value).strip().casefold()
                    _render_list()
                search_inp.on("update:model-value", _on_search)

                _chip_defs = (("all", "Tümü"), ("problem", "Sorunlu"), ("flight", "Kara Kutu Var"))
                _chip_btns = {}

                def _make_chip(k):
                    def _click():
                        _filter_state["mode"] = k
                        for k2, (b2, lbl2) in _chip_btns.items():
                            b2.set_content(f'<span class="nx-badge {"is-ok" if k2 == k else "is-info"}">{lbl2}</span>')
                        _render_list()
                    return _click

                for k, lbl in _chip_defs:
                    chip = ui.element("button").classes("nx-btn nx-btn-secondary").on("click", _make_chip(k))
                    with chip:
                        inner = ui.html(f'<span class="nx-badge {"is-ok" if k == "all" else "is-info"}">{lbl}</span>')
                    _chip_btns[k] = (inner, lbl)

                _btn("📂 Klasör Aç", click=lambda: _open(REPORTS_CENTRAL_DIR), variant="secondary")
                _btn("🔄 Yenile", click=lambda: ui.run_javascript("location.reload()"), variant="secondary")

        # ── Kayıt listesi ─────────────────────────────────────────────────────
        def _badges(rec):
            d = _summary(rec)
            q = d.get("quality")
            if q:
                kind = "is-ok" if q.get("grade") in ("S", "A") else "is-warn" if q.get("grade") in ("B", "C") else "is-err"
                score = f' · {q["score"]:g}/100' if q.get("score") is not None else ""
                _badge(f'Kalite {q.get("grade", "—")}{score}', kind)
            if d.get("sanitizer") is not None:
                _badge("Sanitizer-V2", "is-info")
            if d.get("song") is not None:
                _badge("SongEngine", "is-info")
            if d.get("qa") is not None:
                _badge("QA-Rescue", "is-ok" if not (d["qa"] or {}).get("remaining") else "is-warn")
            if d.get("ai_calls") is not None or d.get("ai_errors") is not None:
                _badge(f'AI {d.get("ai_calls") if d.get("ai_calls") is not None else "—"} çağrı / '
                       f'{d.get("ai_errors") if d.get("ai_errors") is not None else "—"} hata',
                       "is-err" if d.get("ai_errors") else "is-info")

        _list_wrap = ui.element("div").classes("nx-card")

        def _render_list():
            _list_wrap.clear()
            with _list_wrap:
                ui.html('<div class="nx-card-header"><div class="nx-card-title">'
                        f'Kayıtlar ({len(records)})</div></div>')
                shown = [r for r in records if _matches(r)]
                if not shown:
                    with ui.element("div").classes("nx-empty-state"):
                        if not records:
                            ui.html("<div>Henüz çeviri raporu yok — Yeni Çeviri Başlat</div>")
                            _btn("Yeni Çeviri Başlat", click=lambda: ui.navigate.to("/"), variant="primary")
                        else:
                            ui.html("<div>Bu filtreye uygun kayıt yok.</div>")
                    return
                for rec in shown:
                    with ui.element("section").classes("nx-card"):
                        with ui.element("div").classes("nx-wrap-row"):
                            ui.html(f'<div class="nx-card-title">{html.escape(rec["name"])}</div>')
                            _badges(rec)
                        ts = dt.fromtimestamp(rec["mtime"]).strftime("%d.%m.%Y %H:%M")
                        ui.label(f'📁 {rec["label"]} · 🕐 {ts} · 💾 {rec["size"]/1024:.0f} KB').classes("nx-card-desc")
                        with ui.element("div").classes("nx-wrap-row"):
                            _btn("HTML Rapor", click=lambda r=rec: _open_html(r), variant="primary")
                            _btn("Kara Kutu Günlüğü", click=lambda r=rec: _open_log(r), variant="secondary")
                            _btn("Klasörü Aç", click=lambda r=rec: _open(r["directory"]), variant="secondary")

        _render_list()
