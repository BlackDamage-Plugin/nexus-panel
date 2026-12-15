"""
pages/notifications.py
======================
Bildirimler sayfası.
"""
import html
from nicegui import ui
from nexus_notifications import export_history
from nexus_diagnostics import record
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR
)


def _btn(label, *, click=None, variant="primary"):
    el = ui.element("button").classes(f"nx-btn nx-btn-{variant}")
    with el:
        ui.html(label)
    if click is not None:
        el.on("click", click)
    return el


def _badge(text, kind="info"):
    return ui.html(f'<span class="nx-badge is-{kind}">{html.escape(str(text))}</span>')


def build_notifications():
    import sys as _sys, os as _os, time as _time, datetime as _dt

    _nb_dir = _os.path.normpath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), ".."))
    if _nb_dir not in _sys.path:
        _sys.path.insert(0, _nb_dir)
    try:
        from notif_bus import get_history, clear_history, get_history_stats
        _hist_path = _os.path.join(PARENT_DIR, "_notif_history.jsonl")
    except ImportError:
        with ui.element("main").classes("nx-page nx-settings-page"):
            with ui.element("div").classes("nx-empty-state"):
                ui.html("<div>Bildirim modülü bulunamadı.</div>")
        return

    TYPE_META = {
        "positive": {"kind": "is-ok",   "icon": "✅", "label": "Başarı"},
        "warning":  {"kind": "is-warn", "icon": "⚠️", "label": "Uyarı"},
        "negative": {"kind": "is-err",  "icon": "❌", "label": "Hata"},
        "info":     {"kind": "is-info", "icon": "ℹ️", "label": "Bilgi"},
    }

    _filter = {"type": "all", "search": ""}
    _live = [True]   # Canlı yenileme anahtarı (yerel davranış)

    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">🔔 Bildirim Geçmişi</div>')
                ui.html('<div class="nx-page-sub">Pipeline olayları — çeviri, DB, API, QA bildirimleri</div>')

        # ── BİLDİRİM TERCİHLERİ (Ayarlar standardında ayar satırları) ─────
        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Bildirim Tercihleri</div>')
            ui.html('<div class="nx-card-desc">Bildirim ekranının davranışını yönetin.</div>')
            with ui.element("div").classes("nx-setting-grid"):
                with ui.element("div").classes("nx-setting-row"):
                    with ui.element("div").classes("nx-setting-copy"):
                        ui.label("Canlı yenileme").classes("nx-setting-label")
                        ui.label("Bildirim listesini ve istatistikleri birkaç saniyede bir otomatik yeniler.").classes("nx-setting-hint")
                    _live_switch = ui.switch(value=True).props("dense")
                    _live_switch.on_value_change(lambda e: _live.__setitem__(0, bool(e.value)))
                with ui.element("div").classes("nx-setting-row"):
                    with ui.element("div").classes("nx-setting-copy"):
                        ui.label("Bildirim sesleri").classes("nx-setting-label")
                        ui.label("Başarı ve hata bildirimlerinde arayüz sesleri çalar.").classes("nx-setting-hint")
                    _sound_switch = ui.switch(value=bool(load_prefs().get("ui_sound", True))).props("dense")

                    def _save_sound(e):
                        _prefs_now = load_prefs()
                        _prefs_now["ui_sound"] = bool(e.value)
                        save_prefs(_prefs_now)
                        try:
                            app_module = _sys.modules.get("ng_app")
                            if app_module is not None:
                                app_module._sound["on"] = bool(e.value)
                            ui.run_javascript("if(window.NexusSound) NexusSound.toggle();")
                            if app_module is not None and getattr(app_module, "_sidebar", None) is not None:
                                app_module._sidebar.refresh()
                        except Exception:
                            pass
                    _sound_switch.on_value_change(_save_sound)

        # ── TEST BİLDİRİMİ ──────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Test Bildirimi</div>')
            ui.html('<div class="nx-card-desc">Bildirim görünümünü ve seslerini denemek için örnek bir bildirim gönderin.</div>')
            with ui.element("div").classes("nx-wrap-row"):
                for _tkey, _tlbl in (("positive", "✅ Başarı"), ("warning", "⚠️ Uyarı"),
                                     ("negative", "❌ Hata"), ("info", "ℹ️ Bilgi")):
                    def _send_test(k=_tkey):
                        ui.notify(f"Test bildirimi — {TYPE_META[k]['label']}", type=k)
                    _btn(_tlbl, click=_send_test, variant="secondary")

        # ── İSTATİSTİK KARTLARI ─────────────────────────────────────────
        def _render_stats():
            s = get_history_stats()
            last = _dt.datetime.fromtimestamp(s["last_ts"]).strftime("%d.%m %H:%M") if s["last_ts"] else "—"
            cards = [
                ("📊", s["total"],    "is-info", "TOPLAM"),
                ("✅", s["positive"], "is-ok",   "BAŞARI"),
                ("⚠️", s["warning"],  "is-warn", "UYARI"),
                ("❌", s["negative"], "is-err",  "HATA"),
                ("ℹ️", s["info"],     "is-info", "BİLGİ"),
                ("🕐", last,          "is-info", "SON"),
            ]
            rows = '<div class="nx-grid-3">'
            for ico, val, kind, lbl in cards:
                rows += (
                    f'<div class="nx-card">'
                    f'<div class="nx-wrap-row">'
                    f'<div class="nx-card-title">{ico}</div>'
                    f'<span class="nx-badge {kind}">{html.escape(str(val))}</span>'
                    f'</div>'
                    f'<div class="nx-card-desc">{lbl}</div>'
                    f'</div>'
                )
            rows += '</div>'
            return rows

        stats_el = ui.html(_render_stats())

        # ── ARAÇ ÇUBUĞU ─────────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Filtreler ve İşlemler</div>')
            with ui.element("div").classes("nx-wrap-row"):
                _filt_items = [
                    ("all",      "🔔 Tümü"),
                    ("positive", "✅ Başarı"),
                    ("warning",  "⚠️ Uyarı"),
                    ("negative", "❌ Hata"),
                    ("info",     "ℹ️ Bilgi"),
                ]
                _filt_btns = {}

                def _make_filt(k):
                    def _click():
                        _filter["type"] = k
                        for fk2, (fb2, lbl2) in _filt_btns.items():
                            fb2.set_content(
                                f'<span class="nx-badge {"is-ok" if fk2 == k else "is-info"}">{lbl2}</span>')
                        if list_wrap[0]:
                            _render_list(list_wrap[0])
                    return _click

                for fkey, flbl in _filt_items:
                    btn_el = ui.element("button").classes("nx-btn nx-btn-secondary").on(
                        "click", _make_filt(fkey))
                    with btn_el:
                        inner = ui.html(f'<span class="nx-badge {"is-ok" if fkey == "all" else "is-info"}">{flbl}</span>')
                    _filt_btns[fkey] = (inner, flbl)

                list_wrap = [None]  # forward ref

                search_inp = ui.input(placeholder="🔍 Bildirim ara...")
                def _on_search(e):
                    _filter["search"] = (e.args if isinstance(e.args, str) else search_inp.value).lower()
                    if list_wrap[0]:
                        _render_list(list_wrap[0])
                search_inp.on("update:model-value", _on_search)

                def _refresh():
                    stats_el.set_content(_render_stats())
                    if list_wrap[0]:
                        _render_list(list_wrap[0])
                    ui.notify("Yenilendi ✓", type="positive", timeout=1500)

                def _export(fmt):
                    hist = get_history(limit=500)
                    if not hist:
                        ui.notify("Geçmiş boş", type="info"); return
                    try:
                        export_history(hist, fmt)
                    except (OSError, ValueError) as exc:
                        record("worker_error", level="WARNING", stage="ui", exc=exc)
                        ui.notify("Dışa aktarma başarısız (ayrıntılar gizli).", type="negative"); return
                    ui.notify("Bildirim geçmişi dışa aktarıldı (yerel yol gizli).", type="positive", timeout=8000)

                def _export_json(): _export("json")
                def _export_txt(): _export("txt")

                _clr_c = [False]
                def _clear_all():
                    if not _clr_c[0]:
                        _clr_c[0] = True
                        ui.notify("⚠️ Tüm geçmiş silinecek — onaylamak için tekrar tıklayın!", type="warning", timeout=3000)
                        def _cancel(): _clr_c[0] = False
                        ui.timer(3.0, _cancel, once=True)
                        return
                    _clr_c[0] = False
                    clear_history()
                    stats_el.set_content(_render_stats())
                    if list_wrap[0]:
                        _render_list(list_wrap[0])
                    ui.notify("🗑️ Bildirim geçmişi temizlendi", type="warning", timeout=3000)

                _btn("🔄 Yenile",      click=_refresh,     variant="secondary")
                _btn("📤 JSON",        click=_export_json, variant="secondary")
                _btn("📄 TXT",         click=_export_txt,  variant="secondary")
                _btn("🗑️ Tümünü Sil", click=_clear_all,   variant="danger")

        # ── BİLDİRİM GEÇMİŞİ ────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Bildirimler</div>')
            _lw = ui.element("div")
            list_wrap[0] = _lw

            def _render_list(container):
                hist = get_history(limit=200)
                ftype = _filter["type"]
                fsrch = _filter["search"]
                if ftype != "all":
                    hist = [n for n in hist if n.get("type") == ftype]
                if fsrch:
                    hist = [n for n in hist if fsrch in n.get("msg", "").lower()]
                with container:
                    container.clear()
                    if not hist:
                        with ui.element("div").classes("nx-empty-state"):
                            ui.html('<div>🔕</div><div>Bildirim yok</div>'
                                    '<div>Çeviri başlatıldığında bildirimler burada görünecek</div>')
                        return
                    for n in hist:
                        ntype = n.get("type", "info")
                        meta  = TYPE_META.get(ntype, TYPE_META["info"])
                        msg   = html.escape(str(n.get("msg", "")))
                        ts    = n.get("ts", 0)
                        ts_str = _dt.datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M:%S") if ts else "—"
                        diff   = _time.time() - ts
                        if   diff < 60:    age = f"{int(diff)}sn önce"
                        elif diff < 3600:  age = f"{int(diff//60)}dk önce"
                        elif diff < 86400: age = f"{int(diff//3600)}sa önce"
                        else:              age = f"{int(diff//86400)}g önce"

                        ui.html(
                            f'<div class="nx-setting-row">'
                            f'<div class="nx-setting-copy">'
                            f'<div class="nx-setting-label">{meta["icon"]} {msg}</div>'
                            f'<div class="nx-setting-hint">{meta["label"]} · {ts_str} · {age}</div>'
                            f'</div>'
                            f'<span class="nx-badge {meta["kind"]}">{html.escape(str(ntype).upper())}</span>'
                            f'</div>'
                        )

            _render_list(_lw)

        # ── OTO-YENİLE (çeviri sırasında canlı) ─────────────────────────
        def _auto():
            if not _live[0]:
                return
            stats_el.set_content(_render_stats())
            if list_wrap[0]:
                _render_list(list_wrap[0])
        ui.timer(4.0, _auto)

        # ── ALT BİLGİ ────────────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            ui.label(f"📁 Geçmiş: {_hist_path} · Son 200 gösteriliyor (max 500 saklanır)").classes("nx-card-desc")


# ── API ANAHTARLARI sayfası ───────────────────────────────────────────────────
