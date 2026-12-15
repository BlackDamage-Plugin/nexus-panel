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



def build_reports():
    """HTML raporları, eski yan dosyaları ve beta.35 kara kutu günlükleri."""
    from datetime import datetime as dt

    reports = scan_report_artifacts()

    with ui.element("div").classes("page-header").style(
        "display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap"
    ):
        with ui.element("div"):
            ui.html('<div class="ph-title">📄 Raporlar &amp; QA · Kara Kutu</div>')
            ui.html(f'<div class="ph-sub">HTML raporları, Günlük Kayıtları ve QA kalite kontrolü '
                    f'· <span style="color:{C["CYAN"]};font-size:10px">{html.escape(os.fspath(REPORTS_CENTRAL_DIR))}</span></div>')
        with ui.element("div").style("display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-right:8px"):
            nbtn("📂 Klasör Aç", click=lambda: _open(REPORTS_CENTRAL_DIR), variant="ghost", size="sm")
            nbtn("🔄 Yenile", click=lambda: ui.run_javascript("location.reload()"), variant="ghost", size="sm")

    def _open(path):
        try:
            if not open_local_path(path):
                ui.notify("Klasör veya dosya açılamadı.", type="warning")
        except OSError as exc:
            record("worker_error", level="WARNING", worker="qa", stage="reports", exc=exc)
            ui.notify("Klasör veya dosya açılamadı (ayrıntılar gizli).", type="negative")

    with ui.element("div").style("padding:0 28px 28px;display:flex;flex-direction:column;gap:16px"):
        if not reports:
            with ui.element("div").classes("card").style("text-align:center;padding:28px"):
                ui.html('<div style="font-size:32px;margin-bottom:10px">📭</div>')
                ui.html(f'<div style="font-size:14px;font-weight:700;color:{C["TEXT"]};margin-bottom:6px">Henüz rapor veya kara kutu günlüğü yok</div>')
                ui.html(f'<div style="font-size:12px;color:{C["MUTED"]}">Çeviri sonrası Günlük Kayıtları klasöründe otomatik üretilir; eski yan dosyalar da listelenir.</div>')

        total_size = sum(r["size"] for r in reports)
        size_str = f"{total_size/1024:.0f} KB" if total_size < 1024*1024 else f"{total_size/1024/1024:.1f} MB"
        with ui.element("div").style("display:flex;gap:12px;flex-wrap:wrap"):
            def _stat_chip(icon, val, lbl, col):
                ui.html(f'<div style="display:flex;align-items:center;gap:8px;padding:8px 16px;border-radius:99px;background:{C["CARD"]};border:1px solid {C["BORDER"]}">'
                        f'<span style="font-size:16px">{icon}</span><div><div style="font-size:13px;font-weight:800;color:{col}">{val}</div>'
                        f'<div style="font-size:10px;color:{C["MUTED"]}">{lbl}</div></div></div>')
            _stat_chip("📄", str(len(reports)), "Toplam Kayıt", C["CYAN"])
            _stat_chip("💾", size_str, "Toplam Boyut", C["GREEN"])
            _stat_chip("📁", str(len({r["directory"] for r in reports})), "Dizin", C["PURPLE2"])

        # ── QA Çalıştır Kartı ──────────────────────────────────────────────────
        from ng_config import SCRIPT_QA
        _qa_state = {"running": False, "ok": "—", "warn": "—", "err": "—", "tag": "—"}

        with ui.element("div").classes("card card-cyan").style("padding:16px 20px"):
            ui.html(f'<div class="card-title" style="color:{C["CYAN"]}">✅ QA KALİTE KONTROLÜ</div>')

            # Dosya seç + çalıştır
            with ui.element("div").style("display:flex;gap:10px;align-items:center;margin-bottom:14px;flex-wrap:wrap"):
                qa_path_inp = ui.input(
                    placeholder="ASS / SRT / VTT dosya yolu..."
                ).style(
                    f"flex:1;min-width:200px;background:{C['PANEL']};border:1px solid {C['BORDER']};"
                    f"border-radius:9px;padding:8px 12px;color:{C['TEXT']};font-size:12px;"
                    f"font-family:Consolas,monospace"
                )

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

                nbtn("📁", click=browse_ass, variant="icon", size="sm")

                # Stat etiketleri — canlı güncellenir
                qa_ok_lbl   = ui.html(f'<span class="chip chip-green">✅ —</span>')
                qa_warn_lbl = ui.html(f'<span class="chip chip-yellow">⚠️ —</span>')
                qa_err_lbl  = ui.html(f'<span class="chip chip-red">❌ —</span>')
                qa_tag_lbl  = ui.html(f'<span class="chip" style="background:rgba(139,92,246,0.2);border:1px solid rgba(139,92,246,0.4);color:#a78bfa">🔠 —</span>')

            def _set_qa_counts(counts):
                ok, warn, err, tag = (map(str, counts) if counts is not None
                                      else ("—",) * 4)
                qa_ok_lbl.set_content(f'<span class="chip chip-green">✅ {ok}</span>')
                qa_warn_lbl.set_content(f'<span class="chip chip-yellow">⚠️ {warn}</span>')
                qa_err_lbl.set_content(f'<span class="chip chip-red">❌ {err}</span>')
                qa_tag_lbl.set_content(f'<span class="chip" style="background:rgba(139,92,246,0.2);border:1px solid rgba(139,92,246,0.4);color:#a78bfa">🔠 {tag}</span>')

            # Progress log kutusu
            qa_log = ui.element("div").style(
                f"background:{C['BG']};border:1px solid {C['BORDER']};border-radius:9px;"
                f"padding:10px 14px;font-family:Consolas,monospace;font-size:11px;"
                f"color:{C['SUB']};min-height:48px;max-height:120px;overflow-y:auto;"
                f"white-space:pre-wrap;margin-bottom:12px"
            )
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

            nbtn("▶ QA ÇALIŞTIR", click=run_qa, full=True)

        _selected = {"record": None, "kind": None, "path": None}
        _summaries = {}

        def _summary(record):
            if record["id"] not in _summaries:
                _summaries[record["id"]] = load_report_summary(record)
            return _summaries[record["id"]]

        def _badge(text, color, label=""):
            ui.html(f'<span class="chip" style="color:{color};border:1px solid color-mix(in srgb,{color} 45%,transparent);'
                    f'background:color-mix(in srgb,{color} 13%,transparent);white-space:nowrap">{html.escape(text)}'
                    f'{" · " + html.escape(label) if label else ""}</span>')

        def _badges(record):
            summary = _summary(record)
            if summary["sanitizer"] is not None:
                _badge("Sanitizer-V2", C["CYAN"])
            if summary["song"] is not None:
                _badge("SongEngine", C["PURPLE2"])
            if summary["qa"] is not None:
                _badge("QA-Rescue", C["GREEN"])
            if summary["ai_calls"] is not None or summary["ai_errors"] is not None:
                _badge("AI", C["RED"] if summary["ai_errors"] else C["CYAN"])
            if summary["quality"]:
                q = summary["quality"]
                color = C["GREEN"] if q["grade"] in ("S", "A") else C["YELLOW"] if q["grade"] in ("B", "C") else C["RED"]
                _badge("Kalite " + q["grade"], color, f'{q["score"]:g}/100' if q["score"] is not None else "")

        def _summary_cards(record):
            data = _summary(record)
            cards = []
            if data["sanitizer"] is not None:
                s = data["sanitizer"]
                cards.append(("Sanitizer-V2", C["CYAN"], [f'{s.get("merged_groups", 0)} grup', f'{s.get("removed_layers", 0)} katman', f'{s.get("removed_vectors", 0)} vektör']))
            if data["song"] is not None:
                s = data["song"]
                cards.append(("SongEngine", C["PURPLE2"], [f'{s.get("groups", 0)} grup', f'{s.get("translated_lines", 0)} satır', f'{s.get("timeout", 0)} zaman aşımı']))
            if data["qa"] is not None:
                s = data["qa"]
                cards.append(("QA-Rescue", C["GREEN"] if not s.get("remaining") else C["YELLOW"], [f'{s.get("rescued", 0)} kurtarılan', f'{s.get("remaining", 0)} kalan']))
            if data["ai_calls"] is not None or data["ai_errors"] is not None:
                cards.append(("AI çağrı / hata", C["RED"] if data["ai_errors"] else C["CYAN"], [f'{data["ai_calls"] if data["ai_calls"] is not None else "—"} çağrı', f'{data["ai_errors"] if data["ai_errors"] is not None else "—"} hata']))
            if data["quality"]:
                q = data["quality"]
                color = C["GREEN"] if q["grade"] in ("S", "A") else C["YELLOW"] if q["grade"] in ("B", "C") else C["RED"]
                cards.append(("Çeviri Kalitesi", color, [q["grade"], f'{q["score"]:g}/100' if q["score"] is not None else "puan yok"]))
            if not cards:
                return
            with ui.element("div").style("display:flex;gap:8px;flex-wrap:wrap;padding:10px 12px"):
                for title, color, values in cards:
                    with ui.element("div").style(f"border:1px solid {C['BORDER']};border-radius:9px;padding:8px 10px;background:{C['PANEL']}"):
                        _badge(title, color)
                        ui.label(" · ".join(values)).style(f"font-size:11px;color:{C['SUB']};margin-top:5px")

        def _preferred(record):
            return next((k for k in _ARTIFACT_ORDER if k in record["files"]), None)

        def _render_preview():
            preview.clear()
            rec, kind, path = _selected["record"], _selected["kind"], _selected["path"]
            with preview:
                if not rec or not kind:
                    ui.label("Bir rapor veya kara kutu günlüğü seçin.").style(f"color:{C['MUTED']};padding:18px")
                    return
                _summary_cards(rec)
                if kind in ("html", "legacy_html"):
                    ui.html(f'<iframe id="report-iframe" title="HTML rapor önizleme" src="{html.escape(report_url(path), quote=True)}" '
                            f'style="width:100%;height:calc(100vh - 380px);min-height:360px;border:none;display:block;background:#fff"></iframe>')
                    return
                text, truncated = read_artifact_text(path)
                if not text:
                    ui.label("Dosya okunamadı veya boş.").style(f"color:{C['YELLOW']};padding:18px")
                    return
                if kind in ("json", "flight_json"):
                    data = read_artifact_json(path)
                    if data is None:
                        ui.label("JSON okunamadı; dosya bozuk veya sınırdan büyük olabilir.").style(f"color:{C['YELLOW']};padding:18px")
                        return
                    text = json.dumps(data, ensure_ascii=False, indent=2)
                if truncated:
                    ui.label("Önizleme 2 MiB ile sınırlandı; tamamını yerel uygulamada açabilirsiniz.").style(f"color:{C['YELLOW']};padding:8px 14px")
                ui.label(text).style(f"white-space:pre-wrap;overflow-wrap:anywhere;font-family:Consolas,monospace;font-size:12px;"
                                     f"line-height:1.5;color:{C['TEXT']};padding:12px 16px;max-height:65vh;overflow:auto;display:block")

        def _select(record, kind=None):
            kind = kind or _preferred(record)
            if not kind or kind not in record["files"]:
                return
            _selected.update(record=record, kind=kind, path=record["files"][kind]["path"])
            _render_preview()

        with ui.element("div").style("display:flex;gap:16px;min-height:400px;flex-wrap:wrap"):
            with ui.element("div").classes("card").style("width:360px;max-width:100%;flex:0 1 360px;display:flex;flex-direction:column;padding:0;overflow:hidden"):
                ui.html(f'<div style="padding:12px 16px;background:{C["PANEL"]};border-bottom:1px solid {C["BORDER"]}"><span class="card-title" style="margin:0">RAPORLAR ({len(reports)})</span></div>')
                _BATCH_SIZE = 30
                _rpt_idx, _rpt_timer = [0], [None]
                with ui.element("div").style("flex:1;overflow-y:auto;max-height:70vh") as _list_wrap:
                    def _render_one_row(record):
                        with ui.element("div").classes("rpt-row").props(f'id="rpt-{record["id"]}"').style(
                            f"padding:12px 14px;border-bottom:1px solid {C['BORDER']};"
                            "display:flex;flex-direction:column;gap:7px"
                        ):
                            ui.html(f'<div style="font-size:12px;font-weight:700;color:{C["TEXT"]};overflow-wrap:anywhere">{html.escape(record["name"])}</div>')
                            ts = dt.fromtimestamp(record["mtime"]).strftime("%d.%m.%Y %H:%M")
                            ui.html(f'<div style="font-size:10px;color:{C["MUTED"]};overflow-wrap:anywhere">📁 {html.escape(record["label"])} · 🕐 {ts} · 💾 {record["size"]/1024:.0f} KB</div>')
                            with ui.element("div").style("display:flex;gap:5px;flex-wrap:wrap"):
                                _badges(record)
                            with ui.element("div").style("display:flex;gap:6px;flex-wrap:wrap"):
                                for kind in _ARTIFACT_ORDER:
                                    if kind in record["files"]:
                                        nbtn(ARTIFACT_LABELS[kind], click=lambda r=record, k=kind: _select(r, k),
                                             variant="ghost", size="sm")
                                nbtn("📁 Klasör Aç", click=lambda r=record: _open(r["directory"]), variant="ghost", size="sm")

                    def _render_batch():
                        with _list_wrap:
                            end = min(_rpt_idx[0] + _BATCH_SIZE, len(reports))
                            for record in reports[_rpt_idx[0]:end]:
                                _render_one_row(record)
                            _rpt_idx[0] = end
                        if _rpt_idx[0] >= len(reports) and _rpt_timer[0]:
                            _rpt_timer[0].cancel()
                    _render_batch()
                    if _rpt_idx[0] < len(reports):
                        _rpt_timer[0] = ui.timer(0.05, _render_batch)

            with ui.element("div").classes("card").style("flex:1 1 380px;min-width:0;display:flex;flex-direction:column;padding:0;overflow:hidden"):
                with ui.element("div").style(f"padding:10px 16px;background:{C['PANEL']};border-bottom:1px solid {C['BORDER']};display:flex;align-items:center;gap:10px;flex-wrap:wrap"):
                    ui.html(f'<span class="card-title" style="margin:0;flex:1">Rapor Önizleme</span>')
                    nbtn("🌐 Tarayıcıda Aç", click=lambda: _open(_selected["path"]), size="sm", variant="ghost")
                    nbtn("📁 Klasörü Aç", click=lambda: _open(os.path.dirname(_selected["path"]) if _selected["path"] else ""), size="sm", variant="ghost")

                    def delete_report():
                        path = _selected["path"]
                        if not path or not os.path.isfile(path):
                            return
                        try:
                            os.remove(path)
                            kind = _selected["kind"]
                            rec = _selected["record"]
                            rec["files"].pop(kind, None)
                            if rec["files"]:
                                _select(rec)
                            else:
                                reports.remove(rec)
                                _selected.update(record=None, kind=None, path=None)
                                _render_preview()
                            _list_wrap.clear()
                            _rpt_idx[0] = 0
                            _render_batch()
                            ui.notify("Seçili dosya silindi", type="warning")
                        except OSError as exc:
                            record("worker_error", level="WARNING", worker="qa", stage="reports", exc=exc)
                            ui.notify("Rapor silinemedi (ayrıntılar gizli).", type="negative")
                    nbtn("🗑️ Sil", click=delete_report, size="sm", variant="danger")

                preview = ui.element("div").props('id="report-iframe-wrap"').style(f"flex:1;min-height:0;width:100%;overflow:auto;background:{C['BG']}")

        if reports:
            _select(reports[0])
        else:
            _render_preview()



# ── VERİ KAYNAKLARI sayfası ───────────────────────────────────────────────────
