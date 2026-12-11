"""
pages/translate.py
==================
Çeviri sayfası.
"""
import os, json, asyncio, subprocess, threading
from datetime import datetime
from nicegui import ui, app
from ng_config import (
    C, SCRIPT_TRANSLATOR, SCRIPT_QA, SCRIPT_GLOSSARY,
    GLOSSARY_FILE, PREFS_FILE, PARENT_DIR, BASE_DIR,
    api_counts, load_glossary, total_terms, load_prefs, save_prefs,
    load_trans_cfg, API_FILE, REPORTS_CENTRAL_DIR, collect_html_reports,
    worker_command, prepare_worker_env,
)
from pages.helpers import get_prefs, get_glossary, state, nbtn
from model_catalog import (CatalogError, fetch_catalog, provider_for_model,
                           preferred_model, remember_model)
from nexus_diagnostics import WorkerStream, new_run_id, record

def build_translate():
    prefs  = get_prefs()
    log_box = [None]

    # log_q: thread-safe queue, her zaman hazir
    import queue as _q_mod
    if "log_q" not in state or state["log_q"] is None:
        state["log_q"] = _q_mod.Queue()

    # ── Quasar ve özel bileşenler — tema renkleriyle uyumlu CSS ────────────────
    ui.add_head_html("""<style>
    /* ── Dropdown menu ── */
    .q-menu{background:#0d1117!important;border:1px solid color-mix(in srgb,var(--accent1) 55%,transparent)!important;border-radius:12px!important;box-shadow:0 8px 32px rgba(0,0,0,.75)!important;backdrop-filter:blur(20px)!important;max-height:320px!important;overflow-y:auto!important}
    .q-menu::-webkit-scrollbar{width:5px}
    .q-menu::-webkit-scrollbar-track{background:rgba(255,255,255,.04)}
    .q-menu::-webkit-scrollbar-thumb{background:color-mix(in srgb,var(--accent1) 55%,transparent);border-radius:4px}
    .q-menu .q-item{color:#a9b1d6!important;padding:8px 16px!important;font-size:13px!important}
    .q-menu .q-item:hover,.q-menu .q-item--active{background:color-mix(in srgb,var(--accent1) 22%,transparent)!important;color:#e2e8f0!important}
    .q-menu .q-item--active{color:var(--accent1)!important;font-weight:700!important}
    /* ── Form fields ── */
    .q-field__native,.q-field__input{color:#e2e8f0!important}
    .q-field--outlined .q-field__control{border-color:color-mix(in srgb,var(--accent1) 40%,transparent)!important;border-radius:10px!important}
    .q-field--outlined:hover .q-field__control{border-color:color-mix(in srgb,var(--accent1) 70%,transparent)!important}
    .q-field--outlined.q-field--focused .q-field__control{border-color:var(--accent1)!important;box-shadow:0 0 0 2px color-mix(in srgb,var(--accent1) 22%,transparent)!important}
    .q-field__label{color:#6b7280!important;font-size:11px!important}
    .q-select__dropdown-icon{color:var(--accent1)!important}
    /* ── Sliders ── */
    .q-slider__track{background:linear-gradient(90deg,var(--accent1),var(--accent2))!important}
    .q-slider__thumb{color:var(--accent1)!important}
    /* ── Linear progress (Quasar) — tema rengi ── */
    .q-linear-progress__track{background:rgba(255,255,255,0.08)!important}
    .q-linear-progress__model{background:linear-gradient(90deg,var(--accent1),var(--accent2))!important}
    /* ── Toggle switch (app custom) ── */
    .toggle-switch.on{background:linear-gradient(135deg,var(--accent1),var(--accent2))!important;border-color:var(--accent1)!important}
    /* ── Chip active state ── */
    .chip-active{background:color-mix(in srgb,var(--accent1) 22%,transparent)!important;border-color:color-mix(in srgb,var(--accent1) 55%,transparent)!important;color:var(--accent1)!important}
    </style>""")

    with ui.element("div").classes("page-header"):
        ui.html('<div class="ph-title">🔄 Translate — Çeviri Motoru</div>')
        ui.html('<div class="ph-sub">Dosya seç → ayarla → çeviriyi başlat</div>')

    with ui.element("div").style("padding:0 28px 20px;display:flex;flex-direction:column;gap:12px"):

        # ── 1. KAYNAK DOSYA ──────────────────────────────────────────────────────
        _cyan = C["CYAN"]; _cyan2 = C["CYAN2"]; _border = C["BORDER"]
        with ui.element("div").classes("card card-cyan").style("padding:14px 18px"):
            ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.5px;color:{_cyan};margin-bottom:10px">📁 KAYNAK DOSYA / KLASÖR</div>')
            with ui.element("div").style("display:flex;gap:8px;align-items:center"):
                path_inp = ui.input(
                    placeholder="Dosya veya klasör yolu... (veya buraya yazın)",
                    value=state.get("path") or prefs.get("last_path", "")
                ).style(
                    f"flex:1;background:#080912;color:{_cyan2};"
                    f"border:1px solid {_border};border-radius:10px;padding:10px 14px;"
                    "font-family:Consolas,monospace;font-size:12px"
                )
                # path_inp el değiştirilince state'e yaz
                def on_path_typed(e):
                    state["path"] = e.value
                path_inp.on("change", on_path_typed)
                def pick_folder_t():
                    import tkinter as tk; from tkinter import filedialog
                    r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True)
                    p = filedialog.askdirectory(title="Klasör Seç"); r.destroy()
                    if p:
                        state["path"] = p; path_inp.set_value(p)
                        from ng_config import save_prefs as _sp2
                        prefs["last_path"] = p; _sp2(prefs)
                        if state.get("log_q"): state["log_q"].put(f"[KLASÖR] {p}")
                        ui.notify(f"Klasör: ...{p[-35:]}", type="positive")
                def pick_file_t():
                    import tkinter as tk; from tkinter import filedialog
                    r = tk.Tk(); r.withdraw(); r.attributes("-topmost", True)
                    p = filedialog.askopenfilenames(title="Dosya Seç", filetypes=[
                        ("Tüm Desteklenenler","*.ass *.srt *.mkv *.mp4 *.avi *.mov *.wmv *.ts *.m2ts *.flv *.webm *.m4v"),
                        ("Altyazı","*.ass *.srt"),("Video","*.mkv *.mp4 *.avi *.mov"),("Tüm","*.*")
                    ]); r.destroy()
                    if p:
                        joined = p[0] if len(p) == 1 else ";".join(p)
                        state["path"] = joined; path_inp.set_value(joined)
                        from ng_config import save_prefs as _sp2
                        prefs["last_path"] = joined; _sp2(prefs)
                        if state.get("log_q"):
                            state["log_q"].put(f"[DOSYA] {len(p)} dosya seçildi:")
                            for fp in p: state["log_q"].put(f"  → {fp}")
                        ui.notify(f"{len(p)} dosya seçildi", type="positive")
                nbtn("📁 KLASÖR", click=pick_folder_t)
                nbtn("📄 DOSYA / VIDEO", click=pick_file_t, variant="ghost")

        # ── 2. AYARLAR (2-sütun) ─────────────────────────────────────────────────
        _purple = C["PURPLE"]; _green = C["GREEN"]; _yellow = C["YELLOW"]
        _panel = C["PANEL"]; _muted = C["MUTED"]

        # ── API SAĞLAYICI TOGGLE ──────────────────────────────────────────────────
        _ag_magenta_t = "#d946ef"
        _or_blue_t    = "#3b82f6"

        # Eski, öneksiz AG seçimlerini de tanı; yeni seçimler AG: ile saklanır.
        _saved_provider = provider_for_model(prefs.get("ai_model", ""), load_trans_cfg())
        _active_prov = [_saved_provider if _saved_provider in ("openrouter", "antigravity")
                        else prefs.get("ai_provider", "openrouter")]
        if _active_prov[0] not in ("openrouter", "antigravity"):
            _active_prov[0] = "openrouter"
        # Kataloglar sadece bu sayfada ve kısa süreli bellekte tutulur. JSON'daki
        # eski modeller ağ/proxy erişilemezken seçenek olarak gösterilmez.
        _catalogs = {"openrouter": (), "antigravity": ()}
        _catalog_scope = {}
        _catalog_checked_at = {}
        _catalog_loading = {}  # provider -> asyncio.Event (also synchronizes rapid clicks)
        _catalog_invalid = set()  # URL/key changed during an in-flight request
        _catalog_errors = {}

        def _make_prov_style(prov, active):
            if prov == active:
                if prov == "antigravity":
                    return (f"flex:1;padding:10px 0;border-radius:10px;cursor:pointer;"
                            f"background:linear-gradient(135deg,{_ag_magenta_t}22,{_ag_magenta_t}44);"
                            f"border:2px solid {_ag_magenta_t};text-align:center;transition:all 0.25s")
                else:
                    return (f"flex:1;padding:10px 0;border-radius:10px;cursor:pointer;"
                            f"background:linear-gradient(135deg,{_or_blue_t}22,{_or_blue_t}44);"
                            f"border:2px solid {_or_blue_t};text-align:center;transition:all 0.25s")
            return (f"flex:1;padding:10px 0;border-radius:10px;cursor:pointer;"
                    f"background:rgba(0,0,0,0.25);border:2px solid rgba(255,255,255,0.08);"
                    f"text-align:center;transition:all 0.25s;opacity:0.55")

        _prov_or_html  = [None]
        _prov_ag_html  = [None]
        _prov_badge    = [None]

        def _render_prov_html(active):
            _or_s  = _make_prov_style("openrouter",  active)
            _ag_s  = _make_prov_style("antigravity", active)
            _or_col = _or_blue_t if active == "openrouter" else "#6b7280"
            _ag_col = _ag_magenta_t if active == "antigravity" else "#6b7280"
            _prov_or_html[0].set_content(
                f'<div style="{_or_s}">'
                f'<div style="font-size:16px;margin-bottom:2px">🌐</div>'
                f'<div style="font-size:11px;font-weight:800;color:{_or_col};letter-spacing:0.5px">OpenRouter</div>'
                f'<div style="font-size:9px;color:#9ca3af;margin-top:1px">Ücretsiz / ücretli keyler</div>'
                f'</div>'
            )
            _prov_ag_html[0].set_content(
                f'<div style="{_ag_s}">'
                f'<div style="font-size:16px;margin-bottom:2px">⚡</div>'
                f'<div style="font-size:11px;font-weight:800;color:{_ag_col};letter-spacing:0.5px">Antigravity</div>'
                f'<div style="font-size:9px;color:#9ca3af;margin-top:1px">Yerel proxy · canlı katalog</div>'
                f'</div>'
            )
            # Badge
            if active == "antigravity":
                _prov_badge[0].set_content(
                    f'<span style="font-size:10px;color:{_ag_magenta_t};font-weight:700">'
                    f'⚡ Aktif: Antigravity Tools — RPM=8, Delay=2.5sn otomatik</span>'
                )
            else:
                _prov_badge[0].set_content(
                    f'<span style="font-size:10px;color:{_or_blue_t};font-weight:700">'
                    f'🌐 Aktif: OpenRouter — API keyler üzerinden çeviri</span>'
                )

        with ui.element("div").classes("card").style(
            "padding:12px 16px;margin-bottom:2px"
        ):
            ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;'
                    f'color:#e2e8f0;margin-bottom:10px">🔌 AKTİF ÇEVİRİ API\'Sİ</div>')

            with ui.element("div").style("display:flex;gap:10px;margin-bottom:8px"):
                _prov_or_html[0] = ui.html("")
                _prov_ag_html[0] = ui.html("")

            _prov_badge[0] = ui.html("")
            _render_prov_html(_active_prov[0])

            def _show_catalog(provider):
                """Render only this provider's verified IDs; never retain a stale value."""
                if provider != _active_prov[0]:
                    return
                choices = _catalogs[provider]
                model_sel.options = list(choices)
                chosen = preferred_model(provider, choices, prefs, load_trans_cfg())
                model_sel.set_value(chosen)
                model_sel.props(remove="disable") if choices else model_sel.props("disable")
                model_sel.update()
                if provider in _catalog_loading:
                    model_status.set_text("Model kataloğu yükleniyor…")
                    return
                if provider in _catalog_errors:
                    model_status.set_text(_catalog_errors[provider] + " — Yenile ile tekrar deneyin.")
                elif not choices:
                    model_status.set_text("Bu sağlayıcıda kullanılabilir metin/sohbet modeli yok.")
                elif _catalog_scope[provider] == "public":
                    model_status.set_text(f"OpenRouter genel kataloğu: {len(choices)} model. Hesap erişimi için API key ekleyin.")
                else:
                    label = "OpenRouter hesabı" if provider == "openrouter" else "AG proxy"
                    model_status.set_text(f"{label}: {len(choices)} güncel metin/sohbet modeli.")
                remember_model(prefs, provider, chosen, load_trans_cfg())
                save_prefs(prefs)
                _render_ag_chips()

            async def _refresh_catalog(provider, *, force=False):
                import time
                if provider in _catalog_loading:
                    if force:
                        _catalog_invalid.add(provider)
                    await _catalog_loading[provider].wait()
                    if force:
                        await _refresh_catalog(provider, force=True)
                    else:
                        _show_catalog(provider)
                    return
                if (not force and provider in _catalog_checked_at
                        and time.monotonic() - _catalog_checked_at[provider] < 120):
                    _show_catalog(provider)
                    return
                finished = asyncio.Event()
                _catalog_loading[provider] = finished
                if provider == _active_prov[0]:
                    remember_model(prefs, provider, None, load_trans_cfg())
                    save_prefs(prefs)  # Do not leave an unverified model active during refresh.
                _catalogs[provider] = ()  # A failed refresh must not leave stale choices active.
                _catalog_checked_at.pop(provider, None)
                _catalog_scope.pop(provider, None)
                _catalog_errors.pop(provider, None)
                _show_catalog(provider)
                try:
                    catalog = await asyncio.to_thread(fetch_catalog, provider, load_trans_cfg(), API_FILE)
                    if provider not in _catalog_invalid:
                        _catalogs[provider] = catalog.models
                        _catalog_scope[provider] = catalog.scope
                        _catalog_checked_at[provider] = time.monotonic()
                except CatalogError as exc:
                    if provider not in _catalog_invalid:
                        _catalog_errors[provider] = str(exc)
                except Exception:
                    if provider not in _catalog_invalid:
                        _catalog_errors[provider] = "Model kataloğu alınamadı"
                finally:
                    _catalog_loading.pop(provider)
                    _catalog_invalid.discard(provider)
                    finished.set()
                    _show_catalog(provider)
                    if provider == "antigravity" and _active_prov[0] != provider:
                        _render_ag_chips()

            def _apply_provider_limits(provider):
                # Mevcut toggle davranışı: AG proxy için düşük RPM ve advanced mod.
                ag = provider == "antigravity"
                prefs["simple_mode"] = not ag
                prefs["account_rpm_limit"] = 8 if ag else 20
                prefs["batch_delay_seconds"] = 2.5 if ag else 3.0
                save_prefs(prefs)
                rpm_lbl.set_text(str(prefs["account_rpm_limit"]))
                rpm_sl.set_value(prefs["account_rpm_limit"])
                bdel_lbl.set_text(str(prefs["batch_delay_seconds"]))
                bdel_sl.set_value(prefs["batch_delay_seconds"])

            async def _switch_provider(provider):
                _active_prov[0] = provider
                _render_prov_html(provider)
                # Clearing the active model prevents the worker from accidentally
                # using the previous provider while the new catalog is in flight.
                remember_model(prefs, provider, None, load_trans_cfg())
                save_prefs(prefs)
                await _refresh_catalog(provider)
                if _active_prov[0] != provider:
                    return  # A slower request must not override a newer click.
                if model_sel.value:
                    _apply_provider_limits(provider)
                    ui.notify(f"{'⚡ Antigravity' if provider == 'antigravity' else '🌐 OpenRouter'} aktif: {model_sel.value}",
                              type="positive", timeout=3000)
                else:
                    ui.notify("Model listesi boş/erişilemiyor; bağlantıyı kontrol edip yenileyin.",
                              type="warning", timeout=4000)

            async def _switch_to_openrouter():
                await _switch_provider("openrouter")

            async def _switch_to_antigravity():
                await _switch_provider("antigravity")

            _prov_or_html[0].on("click", _switch_to_openrouter)
            _prov_ag_html[0].on("click", _switch_to_antigravity)

        # Çeviri modelinden bağımsız, AG hazırlığı için açık bir opt-in.
        with ui.element("div").classes("card").style("padding:12px 16px"):
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_or_blue_t}">'
                    f'🌐 AG HAZIRLIĞINDA OPENROUTER YEDEĞİ</div>')
            or_prep_switch = ui.switch(
                "OpenRouter hazırlık yedeğine izin ver",
                value=prefs.get("allow_openrouter_preparation") is True,
            )
            def on_or_prep_change(e):
                prefs["allow_openrouter_preparation"] = bool(e.value)
                save_prefs(prefs)
            or_prep_switch.on_value_change(on_or_prep_change)
            ui.label(
                "Kapalı (varsayılan): AG modeli seçiliyken MediaID ve Termbase yalnızca AG'yi "
                "dener; Fandom wiki AI adımı atlanır. Açık: AG başarısız olursa hazırlıkta "
                "OpenRouter denenebilir (key ve canlı model gerekir). Altyazı çevirisi yine "
                "seçili AG modelinde kalır. OpenRouter çeviri modeli seçiliyse bu ayar onu kapatmaz."
            ).style(f"font-size:11px;color:{_muted};line-height:1.5")

        with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:12px"):

            # Sol: Aktif Seri + AI Model + DİL SEÇİMİ
            with ui.element("div").classes("card").style("padding:14px 16px;display:flex;flex-direction:column;gap:14px"):
                with ui.element("div"):
                    ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{_purple};margin-bottom:6px">🎯 AKTİF SERİ</div>')
                    g = load_glossary()
                    series_opts = ["(Seri Seçme)"] + list(g.keys())
                    series_sel = ui.select(options=series_opts, value=series_opts[0], label="").style("width:100%")
                    series_info = ui.label("Seri seçilmedi").style(f"font-size:10px;color:{_muted};margin-top:3px")
                    def on_series_change(e):
                        sel = e.args if isinstance(e.args, str) else series_sel.value
                        if sel and sel != "(Seri Seçme)":
                            data = g.get(sel, {}); terms = data.get("terms", {})
                            count = sum(len(v) for v in terms.values())
                            series_info.set_text(f"✔ {count} terim hazır")
                            series_info.style(f"font-size:10px;color:{_green};margin-top:3px")
                        else:
                            series_info.set_text("Seri seçilmedi")
                            series_info.style(f"font-size:10px;color:{_muted};margin-top:3px")
                    series_sel.on("update:model-value", on_series_change)
                with ui.element("div"):
                    _c2 = C["CYAN"]
                    ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{_c2};margin-bottom:6px">🤖 AI MODELİ</div>')
                    model_sel = ui.select(options=[], value=None, label="", with_input=True).style("width:100%")
                    model_sel.props("disable")  # Live catalog must arrive before selecting.
                    model_status = ui.label("Model kataloğu yükleniyor…").style(
                        f"font-size:10px;color:{_muted};margin-top:4px")
                    def on_model_change(e):
                        # NiceGUI's built-in handler maps the client's option
                        # *index* to the current list. An event queued before a
                        # provider switch can therefore map to a different model.
                        value = model_sel.value
                        event_args = e.args
                        if isinstance(event_args, dict):
                            label = event_args.get("label")
                        elif isinstance(event_args, str):
                            label = event_args
                        else:
                            label = value
                        provider = _active_prov[0]
                        if label != value:
                            model_sel.set_value(preferred_model(
                                provider, _catalogs[provider], prefs, load_trans_cfg()))
                            return
                        if value not in _catalogs[provider]:
                            if value is not None:
                                model_sel.set_value(preferred_model(
                                    provider, _catalogs[provider], prefs, load_trans_cfg()))
                            return  # Includes programmatic clears and stale client events.
                        remember_model(prefs, provider, value)
                        if provider == "antigravity":
                            prefs["simple_mode"] = False
                        save_prefs(prefs)
                        _render_ag_chips()
                    model_sel.on("update:model-value", on_model_change)
                    nbtn("↻ Modelleri Yenile", click=lambda: _refresh_catalog(_active_prov[0], force=True),
                         variant="ghost", size="sm")
                # ── DİL SEÇİMİ (sola taşındı) ───────────────────────────────
                with ui.element("div"):
                    ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{_green};margin-bottom:6px">🌍 DİL SEÇİMİ</div>')
                    with ui.element("div").style("display:grid;grid-template-columns:1fr 20px 1fr;gap:6px;align-items:center"):
                        src_sel = ui.select(["English","Japanese","Korean","Chinese"], value=prefs.get("source_lang","English"), label="Kaynak").style("width:100%")
                        ui.html('<div style="text-align:center;color:#555;padding-top:14px;font-size:14px">→</div>')
                        tgt_sel = ui.select(["Turkish","English","German","French","Spanish"], value=prefs.get("target_lang","Turkish"), label="Hedef").style("width:100%")
                    def on_src_change(e):
                        from ng_config import save_prefs as _sp
                        v = e.args if isinstance(e.args, str) else src_sel.value
                        if v: prefs["source_lang"] = v; _sp(prefs)
                    def on_tgt_change(e):
                        from ng_config import save_prefs as _sp
                        v = e.args if isinstance(e.args, str) else tgt_sel.value
                        if not v: return
                        _lang_iso = {"Turkish":"tr","English":"en","German":"de",
                                     "French":"fr","Spanish":"es","Japanese":"ja",
                                     "Korean":"ko","Chinese":"zh"}
                        prefs["target_lang"] = v
                        prefs["target_language_code"] = _lang_iso.get(v, "tr")
                        _sp(prefs)
                    src_sel.on("update:model-value", on_src_change)
                    tgt_sel.on("update:model-value", on_tgt_change)

            # Sağ: BATCH + GECİKME + BATCH GECİKMESİ + API LİMİT
            with ui.element("div").classes("card").style("padding:14px 16px;display:flex;flex-direction:column;gap:12px"):
                with ui.element("div"):
                    with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;margin-bottom:4px"):
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:{_purple}">⚙️ BATCH</span>')
                        batch_lbl = ui.label(str(prefs.get("batch_size", 10))).style(f"font-size:13px;font-weight:800;color:{_purple}")
                    batch_sl = ui.slider(min=1, max=50, value=prefs.get("batch_size", 10)).style("width:100%")
                    def on_batch_change(e):
                        from ng_config import save_prefs as _sp, save_trans_cfg as _stc, load_trans_cfg as _ltc
                        v = int(e.args); batch_lbl.set_text(str(v))
                        prefs["batch_size"] = v; _sp(prefs)
                        _tc = _ltc(); _tc["batch_size"] = v; _stc(_tc)
                    batch_sl.on("update:model-value", on_batch_change)



                with ui.element("div"):
                    with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;margin-bottom:2px"):
                        ui.html(
                            '<span style="font-size:10px;font-weight:700;color:#f97316">🔄 BATCH GECİKMESİ (sn)</span>'
                            '<span title="Her BATCH tamamlandıktan sonra bir sonraki batch başlamadan önce beklenen süre. '
                            'API rate-limit (429) hatalarını önlemek için kullanılır. '
                            'Önerilen: 3-5 sn (yüksek RPM limitinde 0 yapılabilir)" '
                            'style="font-size:11px;color:#888;cursor:help;margin-left:4px">ⓘ</span>'
                        )
                        bdel_lbl = ui.label(f'{prefs.get("batch_delay_seconds", 3):.1f}').style("font-size:13px;font-weight:800;color:#f97316")
                    bdel_sl = ui.slider(min=0, max=15, step=0.5, value=prefs.get("batch_delay_seconds", 3)).style("width:100%")
                    def on_bdel_change(e):
                        from ng_config import save_prefs as _sp
                        v = float(e.args); bdel_lbl.set_text(f"{v:.1f}")
                        prefs["batch_delay_seconds"] = v; _sp(prefs)
                    bdel_sl.on("update:model-value", on_bdel_change)
                with ui.element("div"):
                    with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;margin-bottom:4px"):
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:#ef4444">🔴 API LİMİT (RPM)</span>')
                        rpm_lbl = ui.label(str(prefs.get("account_rpm_limit", 20))).style("font-size:13px;font-weight:800;color:#ef4444")
                    rpm_sl = ui.slider(min=1, max=200, step=1, value=prefs.get("account_rpm_limit", 20)).style("width:100%")
                    def on_rpm_change(e):
                        from ng_config import save_prefs as _sp
                        v = int(e.args); rpm_lbl.set_text(str(v))
                        prefs["account_rpm_limit"] = v; _sp(prefs)
                    rpm_sl.on("update:model-value", on_rpm_change)
                    ui.html('<span style="font-size:9px;color:#888;margin-top:2px;display:block">OpenRouter global RPM (tüm keyler toplam)</span>')


        # ── ANTİGRAVİTY PANEL ────────────────────────────────────────────────────
        import requests as _req_ag
        _ag_magenta   = "#d946ef"
        _ag_magenta_d = "rgba(217,70,239,0.15)"

        with ui.element("div").classes("card").style(
            f"padding:14px 18px;border:1px solid {_ag_magenta}44;"
            f"background:linear-gradient(135deg,rgba(217,70,239,0.08),rgba(0,0,0,0.3));"
            "position:relative;overflow:hidden"
        ):
            # ── Başlık + Durum ─────────────────────────────────────────────────
            _ag_status_dot  = [None]
            _ag_status_lbl  = [None]
            _ag_acct_lbl    = [None]

            with ui.element("div").style("display:flex;align-items:center;gap:10px;margin-bottom:12px"):
                ui.html(
                    f'<span style="font-size:16px">⚡</span>'
                    f'<span style="font-size:11px;font-weight:800;letter-spacing:1.5px;color:{_ag_magenta}">'
                    f'ANTİGRAVİTY TOOLS</span>'
                )
                # Durum indikatörü (dinamik)
                _ag_status_dot[0] = ui.html(
                    '<span id="ag-dot" style="width:9px;height:9px;border-radius:50%;'
                    'background:#6b7280;display:inline-block;margin-left:4px"></span>'
                )
                _ag_status_lbl[0] = ui.label("Kontrol ediliyor...").style(
                    f"font-size:10px;color:#9ca3af;font-weight:600"
                )
                _ag_acct_lbl[0] = ui.label("").style(
                    f"font-size:10px;color:{_ag_magenta};font-weight:700;margin-left:auto"
                )

            # ── AG Durum Kontrolü ───────────────────────────────────────────
            async def _check_ag_status():
                from model_catalog import ag_models_url

                def probe():
                    cfg = load_trans_cfg()
                    try:
                        url = ag_models_url(cfg.get("antigravity_url", ""))
                        key = cfg.get("antigravity_api_key", "")
                        headers = {"Authorization": f"Bearer {key}"} if key else {}
                        response = _req_ag.get(url, timeout=3, headers=headers)
                        if response.status_code != 200:
                            return False, None
                        # /health is optional; show account count only if supplied.
                        health = url.rsplit("/v1/models", 1)[0] + "/health"
                        try:
                            data = _req_ag.get(health, timeout=2).json()
                            count = data.get("accounts", data.get("count")) if isinstance(data, dict) else None
                            if isinstance(count, (list, dict)):
                                count = len(count)
                            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                                count = None  # Never render proxy account details in the UI.
                        except Exception:
                            count = None
                        return True, count
                    except Exception:
                        return False, None

                online, accounts = await asyncio.to_thread(probe)
                color = "#10b981" if online else "#ef4444"
                _ag_status_dot[0].set_content(
                    f'<span id="ag-dot" style="width:9px;height:9px;border-radius:50%;'
                    f'background:{color};display:inline-block"></span>')
                _ag_status_lbl[0].set_text(
                    "Çalışıyor ✓" if online else "Model kataloğu erişilemiyor — proxy/key kontrol edin")
                _ag_status_lbl[0].style(f"font-size:10px;color:{color};font-weight:600")
                _ag_acct_lbl[0].set_text(f"🔑 {accounts} hesap aktif" if accounts else "")

            ui.timer(0.2, _check_ag_status, once=True)

            # ── API Ayarları (2 sütun) ─────────────────────────────────────
            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px"):
                with ui.element("div"):
                    ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:4px;letter-spacing:1px">🌐 API URL</div>')
                    from ng_config import load_trans_cfg as _ltc_ag, save_trans_cfg as _stc_ag
                    _ag_cur_url = _ltc_ag().get("antigravity_url", "http://localhost:8045/v1/chat/completions")
                    ag_url_inp = ui.input(value=_ag_cur_url).style(
                        f"width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;"
                        f"border:1px solid {_ag_magenta}44;border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace"
                    )
                    async def on_ag_url_change(e):
                        v = ag_url_inp.value.strip()
                        if v:
                            _cfg = _ltc_ag(); _cfg["antigravity_url"] = v; _stc_ag(_cfg)
                            await asyncio.gather(_refresh_catalog("antigravity", force=True),
                                                 _check_ag_status())
                    ag_url_inp.on("blur", on_ag_url_change)

                with ui.element("div"):
                    ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:4px;letter-spacing:1px">🔑 API KEY</div>')
                    _ag_cur_key = _ltc_ag().get("antigravity_api_key", "")
                    _ag_key_display = (_ag_cur_key[:8] + "..." + _ag_cur_key[-6:]) if len(_ag_cur_key) > 16 else _ag_cur_key
                    ag_key_inp = ui.input(value=_ag_key_display, password=False).style(
                        f"width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;"
                        f"border:1px solid {_ag_magenta}44;border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace"
                    )
                    async def on_ag_key_change(e):
                        v = ag_key_inp.value.strip()
                        if "..." not in v:  # Maskelenmiş değer değilse kaydet; boşaltmak da mümkün.
                            _cfg = _ltc_ag(); _cfg["antigravity_api_key"] = v; _stc_ag(_cfg)
                            await asyncio.gather(_refresh_catalog("antigravity", force=True),
                                                 _check_ag_status())
                    ag_key_inp.on("blur", on_ag_key_change)

            # ── AG Model Hızlı Seç (yalnızca canlı proxy kataloğundan) ───
            ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:6px;letter-spacing:1px">🤖 AG MODEL HIZLI SEÇ</div>')
            ag_chip_box = ui.element("div").style(
                "display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px")

            async def _select_ag_chip(model_id):
                if _active_prov[0] != "antigravity":
                    await _switch_provider("antigravity")
                if _active_prov[0] != "antigravity":
                    return  # Another provider was clicked while the proxy was loading.
                if model_id not in _catalogs["antigravity"]:
                    ui.notify("Model artık proxy kataloğunda yok; listeyi yenileyin.", type="warning")
                    return
                model_sel.set_value(model_id)
                remember_model(prefs, "antigravity", model_id)
                prefs["simple_mode"] = False
                save_prefs(prefs)
                _render_ag_chips()

            def _render_ag_chips():
                import html
                ag_chip_box.clear()
                models_ag = _catalogs["antigravity"]
                with ag_chip_box:
                    if not models_ag:
                        ui.label("AG proxy modeli yok — proxy'yi açıp listeyi yenileyin.").style(
                            f"font-size:10px;color:{_muted}")
                        return
                    # Hızlı seçim sınırlı; tüm modeller üstteki aranabilir listede.
                    quick = list(models_ag[:12])
                    current = model_sel.value
                    if current in models_ag and current not in quick:
                        quick[-1] = current
                    for mid in quick:
                        selected = (_active_prov[0] == "antigravity" and current == mid)
                        style = (f"padding:5px 10px;border-radius:99px;font-size:11px;font-weight:600;"
                                 f"cursor:pointer;border:1px solid {_ag_magenta};"
                                 + (f"background:{_ag_magenta};color:#fff;" if selected
                                    else f"background:{_ag_magenta_d};color:{_ag_magenta};"))
                        chip = ui.html(f'<div style="{style}">{html.escape(mid[3:])}</div>')
                        async def on_chip_click(e, model_id=mid):
                            await _select_ag_chip(model_id)
                        chip.on("click", on_chip_click)
                    if len(models_ag) > len(quick):
                        ui.label(f"+{len(models_ag) - len(quick)} model üstteki listede").style(
                            f"font-size:10px;color:{_muted}")

            _render_ag_chips()

            async def _load_initial_catalogs():
                # Merely viewing an AG-only setup must not query OpenRouter.
                # Clicking its provider tile later loads the OR catalog on demand.
                if _active_prov[0] == "antigravity":
                    await _refresh_catalog("antigravity")
                else:
                    await asyncio.gather(_refresh_catalog("openrouter"),
                                         _refresh_catalog("antigravity"))

            ui.timer(0.1, _load_initial_catalogs, once=True)

            # ── Ban Önleme Bilgi Kutusu ────────────────────────────────────
            ui.html(
                f'<div style="background:rgba(217,70,239,0.08);border:1px solid {_ag_magenta}33;'
                f'border-radius:8px;padding:8px 12px;font-size:10px;color:#d1d5db;line-height:1.7">'
                f'<b style="color:{_ag_magenta}">🛡 Ban Önleme:</b> '
                f'Gerçek hesap ve model erişimi yerel proxy tarafından belirlenir. '
                f'Model seçince <b>RPM=8, Delay=2.5sn</b> otomatik uygulanır. '
                f'<b>Ana Gmail hesabını bağlama</b> — sadece burner/test hesaplar kullan! '
                f'<br><span style="color:#f59e0b">⚠ User-Agent Override: Antigravity Manager arayüzünde aktif et.</span>'
                f'</div>'
            )

            # ── Güvenli AG Ayarları Butonu ─────────────────────────────────
            with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;margin-top:8px"):
                def _apply_safe_ag_settings():
                    from ng_config import save_prefs as _sp4, save_trans_cfg as _stc4, load_trans_cfg as _ltc4
                    # Güvenli RPM + Delay
                    prefs["account_rpm_limit"]   = 8
                    prefs["batch_delay_seconds"] = 2.5
                    prefs["simple_mode"]         = False  # AG kendi yönetir
                    _sp4(prefs)
                    _tc4 = _ltc4()
                    _tc4["batch_delay_seconds"] = 2.5
                    _stc4(_tc4)
                    # Slider'ları güncelle
                    rpm_lbl.set_text("8")
                    rpm_sl.set_value(8)
                    bdel_lbl.set_text("2.5")
                    bdel_sl.set_value(2.5)
                    ui.notify("🛡 Güvenli AG ayarları uygulandı: RPM=8, Delay=2.5sn", type="positive", timeout=4000)

                nbtn("🛡 Güvenli Ayarları Uygula", click=_apply_safe_ag_settings,
                     variant="ghost", size="sm")
                async def _refresh_ag():
                    _ag_status_lbl[0].set_text("Kontrol ediliyor...")
                    _ag_status_lbl[0].style("font-size:10px;color:#9ca3af;font-weight:600")
                    await asyncio.gather(_check_ag_status(),
                                         _refresh_catalog("antigravity", force=True))
                nbtn("🔄 Durumu Yenile", click=_refresh_ag, variant="ghost", size="sm")

        _sub = C["SUB"]

        with ui.element("div").classes("card").style("padding:12px 16px"):
            ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{_sub};margin-bottom:8px">⚡ SEÇENEKLER</div>')
            with ui.element("div").style("display:flex;flex-wrap:wrap;gap:8px"):
                _opt_items = [
                    ("use_fandom_glossary",    "📚 Fandom Sözlük",      True),
                    ("generate_html_report",   "📊 HTML Rapor",          True),
                    ("use_episode_context",    "🔗 Bölüm Bağlamı",      True),
                    ("force_translate",        "🔄 Zorla Çevir",          True),
                    ("nsfw_mode",              "🔞 NSFW Modu",            False),
                    ("protect_positioning",    "📌 Konum Koru",           True),
                    ("only_english",           "🇬🇧 Sadece İngilizce",    True),
                    ("romaji_block",           "🈲 Romaji Bloğu",         True),
                    ("natural_dialogue",       "💬 Doğal Diyalog",        True),
                    ("clean_sub",              "🧹 Altyazı Temizle",     True),
                    ("content_detect",         "🔍 İçerik Tespiti",       True),
                    ("simple_mode",            "⚡ Basit Mod",             True),
                    # ── Yeni eklenenler ──
                    ("rescue_pass",              "🚑 Kurtarma Geçişi",        True),
                    ("smart_merge",              "🔀 Akıllı Birleştir",        True),
                    ("use_song_lyrics_pass",     "🎵 Şarkı Geçişi",            True),
                    ("translate_song_lyrics",    "🎶 Şarkı Çevir",             True),
                    ("use_style_suffix_detection","🏷 Stil Soneki Tespiti",  True),
                    ("translate",                "🔤 Çeviriyi Etkinleştir",     True),
                    ("hentai_glossary",          "🔞 Yetişkin Sözlük",        False),
                    ("force_no_style",           "📹 Sadece İçerik Analizi",    False),
                    ("ignore_song_style_for_romaji", "🎵 Romaji Stil Yoksay", False),
                ]
                _act_s = "display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border-radius:99px;cursor:pointer;transition:all 0.2s;font-size:12px;font-weight:600;background:color-mix(in srgb,var(--accent1) 20%,transparent);border:1px solid color-mix(in srgb,var(--accent1) 55%,transparent);color:var(--accent1)"
                _ina_s = f"display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border-radius:99px;cursor:pointer;transition:all 0.2s;font-size:12px;font-weight:600;background:{_panel};border:1px solid {_border};color:{_muted}"
                for opt_key, opt_lbl, opt_def in _opt_items:
                    val = [prefs.get(opt_key, opt_def)]
                    def make_chip(k, v, lbl, a=_act_s, i=_ina_s):
                        da = '<span style="width:7px;height:7px;border-radius:50%;background:var(--accent1);flex-shrink:0"></span>'
                        di = f'<span style="width:7px;height:7px;border-radius:50%;background:{_muted};flex-shrink:0"></span>'
                        chip = ui.html(f'<div style="{a if v[0] else i}">{da if v[0] else di}{lbl}</div>')
                        def toggle(c=chip, k=k, v=v, a=a, i=i, da=da, di=di, l=lbl):
                            from ng_config import save_prefs as _sp2
                            v[0] = not v[0]; prefs[k] = v[0]
                            if k == "romaji_block":
                                prefs["skip_romaji_mode"] = v[0]
                            _sp2(prefs)
                            c.set_content(f'<div style="{a if v[0] else i}">{da if v[0] else di}{l}</div>')
                        chip.on("click", toggle)
                    make_chip(opt_key, val, opt_lbl)
            ui.label('Zamanlı karaoke satırları kayıpsız çeviride korunur; hece birleştirme uygulanmaz.').style(
                f'font-size:10px;color:{_muted};margin-top:6px')

        # ── 3b. GELİŞMİŞ AYARLAR (max_byte_batch, max_retries, line_merge_mode) ──────
        _orange = C.get("ORANGE", "#f97316")
        with ui.element("div").classes("card").style("padding:12px 16px"):
            ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{_orange};margin-bottom:10px">🔧 GELİŞMİŞ AYARLAR</div>')
            with ui.element("div").style("display:flex;flex-wrap:wrap;gap:20px;align-items:flex-start"):

                # max_byte_batch slider
                with ui.element("div").style("display:flex;flex-direction:column;gap:4px;min-width:200px"):
                    with ui.element("div").style("display:flex;justify-content:space-between;margin-bottom:2px"):
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:{_purple}">📦 BYTE BATCH</span>')
                        mbb_lbl = ui.label(str(prefs.get("max_byte_batch", 2000))).style(
                            f"font-size:12px;font-weight:800;color:{_purple}")
                    mbb_sl = ui.slider(min=500, max=6000, step=500, value=prefs.get("max_byte_batch", 2000)).style("width:200px")
                    def on_mbb_change(e):
                        from ng_config import save_prefs as _sp5
                        v = int(e.args); mbb_lbl.set_text(str(v))
                        prefs["max_byte_batch"] = v; _sp5(prefs)
                    mbb_sl.on("update:model-value", on_mbb_change)

                # max_retries slider
                with ui.element("div").style("display:flex;flex-direction:column;gap:4px;min-width:140px"):
                    with ui.element("div").style("display:flex;justify-content:space-between;margin-bottom:2px"):
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:{_yellow}">🔁 MAX RETRY</span>')
                        mrt_lbl = ui.label(str(prefs.get("max_retries", 6))).style(
                            f"font-size:12px;font-weight:800;color:{_yellow}")
                    mrt_sl = ui.slider(min=1, max=15, step=1, value=prefs.get("max_retries", 6)).style("width:140px")
                    def on_mrt_change(e):
                        from ng_config import save_prefs as _sp6
                        v = int(e.args); mrt_lbl.set_text(str(v))
                        prefs["max_retries"] = v; _sp6(prefs)
                    mrt_sl.on("update:model-value", on_mrt_change)

                # line_merge_mode dropdown
                with ui.element("div").style("display:flex;flex-direction:column;gap:4px"):
                    ui.html(f'<span style="font-size:10px;font-weight:700;color:{_green}">🔀 SATIR BİRLEŞTİRME</span>')
                    _lmm_opts = ["default", "aggressive", "conservative", "none"]
                    lmm_sel = ui.select(
                        options=_lmm_opts,
                        value=prefs.get("line_merge_mode", "default"),
                        label=""
                    ).style("min-width:160px")
                    def on_lmm_change(e):
                        from ng_config import save_prefs as _sp7
                        v = e.args if isinstance(e.args, str) else lmm_sel.value
                        if v: prefs["line_merge_mode"] = v; _sp7(prefs)
                    lmm_sel.on("update:model-value", on_lmm_change)

        # ── 3c. ÇIKTI FORMAT + DOSYA ARASI GECİKME ──────────────────────────────
        with ui.element("div").classes("card").style("padding:10px 16px"):
            with ui.element("div").style("display:flex;align-items:center;gap:14px;flex-wrap:wrap"):
                # Sub format buton grubu
                ui.html(f'<span style="font-size:10px;font-weight:700;color:{_muted};letter-spacing:1px">📁 ÇIKTI</span>')
                _fmt_cur = [prefs.get("sub_format", "ASS")]
                _fmt_btns = {}
                for _fmt in ["ASS", "SRT", "VTT", "ALL"]:
                    _is_sel = _fmt_cur[0].upper() == _fmt
                    _fs = (f"padding:4px 12px;border-radius:6px;font-size:11px;font-weight:700;cursor:pointer;"
                           f"background:{'color-mix(in srgb,var(--accent1) 22%,transparent)' if _is_sel else _panel};"
                           f"border:1px solid {'var(--accent1)' if _is_sel else _border};"
                           f"color:{'var(--accent1)' if _is_sel else _muted}")
                    _btn = ui.html(f'<div style="{_fs}">{_fmt}</div>')
                    _fmt_btns[_fmt] = _btn
                def _set_fmt(f, cur=_fmt_cur, btns=_fmt_btns):
                    from ng_config import save_prefs as _sp3
                    cur[0] = f; prefs["sub_format"] = f; _sp3(prefs)
                    for _f2, _b2 in btns.items():
                        _sel2 = _f2 == f
                        _fs2 = (f"padding:4px 12px;border-radius:6px;font-size:11px;font-weight:700;cursor:pointer;"
                                f"background:{'color-mix(in srgb,var(--accent1) 22%,transparent)' if _sel2 else _panel};"
                                f"border:1px solid {'var(--accent1)' if _sel2 else _border};"
                                f"color:{'var(--accent1)' if _sel2 else _muted}")
                        _b2.set_content(f'<div style="{_fs2}">{_f2}</div>')
                for _fmt in ["ASS", "SRT", "VTT", "ALL"]:
                    _fmt_btns[_fmt].on("click", lambda e, f=_fmt: _set_fmt(f))

                # Dosya arası gecikme slider
                ui.html(f'<span style="font-size:10px;font-weight:700;color:{_muted};letter-spacing:1px;margin-left:8px">⏱ DOSYA ARASI</span>')
                _pfd_cur = [prefs.get("per_file_delay", 15)]
                pfd_lbl = ui.label(str(int(_pfd_cur[0])) + " sn").style(f"font-size:11px;font-weight:700;color:{C['GREEN']};min-width:36px")
                pfd_sl = ui.slider(min=0, max=120, step=5, value=_pfd_cur[0]).style("width:120px")
                def on_pfd_change(e, cur=_pfd_cur):
                    from ng_config import save_prefs as _sp4
                    v = int(e.args); cur[0] = v
                    pfd_lbl.set_text(str(v) + " sn")
                    prefs["per_file_delay"] = v; _sp4(prefs)
                pfd_sl.on("update:model-value", on_pfd_change)

        from ng_config import load_trans_cfg as _ltc
        _tcfg = _ltc()
        _pp = (_tcfg.get("system_prompt", "") or "")[:90]
        if _pp:
            _pp_esc = _pp.replace("<","&lt;").replace(">","&gt;")
            ui.html(
                f'<div style="background:#080912;border:1px solid {_border};border-radius:10px;'
                f'padding:8px 14px;display:flex;align-items:center;gap:10px;overflow:hidden">'
                f'<span style="font-size:10px;font-weight:700;color:{_muted};white-space:nowrap">💬 PROMPT</span>'
                f'<span style="font-family:Consolas,monospace;font-size:11px;color:{_cyan2};overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1">{_pp_esc}...</span>'
                f'<span style="font-size:10px;color:{_muted};white-space:nowrap">→ Settings</span></div>'
            )

        # ── 5. PROGRESS ──────────────────────────────────────────────────────────
        prog_wrap = ui.html(
            '<div id="nx-prog-wrap" style="display:none">'
            '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px">'
            f'<span style="font-size:10px;font-weight:700;letter-spacing:1px;color:{_muted}">İLERLEME</span>'
            '<span id="nx-prog-lbl" style="font-size:10px;color:{_muted}"></span>'
            '</div>'
            '<div style="width:100%;height:8px;border-radius:4px;background:rgba(255,255,255,0.07);overflow:hidden">'
            '<div id="nx-prog-bar" style="height:100%;width:0%;border-radius:4px;'
            'background:linear-gradient(90deg,var(--accent1),var(--accent2));'
            'transition:width 0.4s ease;box-shadow:0 0 8px color-mix(in srgb,var(--accent1) 60%,transparent)">'
            '</div></div></div>'
        )
        # Proxy nesnesi — do_start/do_stop/do_qa eski prog API'sini çağırıyor
        class _ProgProxy:
            def set_value(self, v):
                pct = int(v * 100)
                ui.run_javascript(
                    f"var b=document.getElementById('nx-prog-bar');if(b)b.style.width='{pct}%';"
                    f"var w=document.getElementById('nx-prog-wrap');if(w)w.style.display='{'' if v>0 else 'none'}';"
                )
        prog = _ProgProxy()
        class _LblProxy:
            def set_text(self, t):
                ui.run_javascript(
                    f"var l=document.getElementById('nx-prog-lbl');if(l)l.textContent={__import__('json').dumps(t)};"
                )
        prog_lbl = _LblProxy()

        # ── 6. AKSIYON BUTONLARI ─────────────────────────────────────────────────
        with ui.element("div").style("display:grid;grid-template-columns:1fr auto auto auto;gap:8px;align-items:center"):
            start_btn = nbtn("▶  ÇEVİRİYİ BAŞLAT", size="lg", style="width:100%")
            stop_btn  = nbtn("■  Durdur",      variant="ghost",   size="lg")
            qa_btn    = nbtn("✅  QA Kontrol",  variant="success", size="lg")
            reset_btn = nbtn("🔄", variant="danger", size="sm",
                             style="width:40px;height:40px;padding:0;border-radius:50%;flex-shrink:0")

        # ── 7. CANLI LOG ──────────────────────────────────────────────────────────
        import html as _html_mod, json as _json_mod
        _existing = state.get("log_lines", [])
        _init_text = "\n".join(_existing[-500:]) if _existing else "[ Sistem hazir -- dosya secip ceviriyi baslatabilirsiniz ]"
        _init_html = _html_mod.escape(_init_text)

        ui.html(
            f'<div style="border-radius:12px 12px 0 0;background:rgba(8,9,18,0.95);'
            f'border:1px solid {_border};border-bottom:none;'
            f'padding:8px 14px;display:flex;align-items:center;gap:8px">'
            f'<span style="width:10px;height:10px;border-radius:50%;background:#ef4444;flex-shrink:0"></span>'
            f'<span style="width:10px;height:10px;border-radius:50%;background:#f59e0b;flex-shrink:0"></span>'
            f'<span style="width:10px;height:10px;border-radius:50%;background:#10b981;flex-shrink:0"></span>'
            f'<span style="font-size:11px;font-weight:600;color:#6b7280;margin-left:4px">🖥 ceviri motoru — canlı log</span>'
            f'<span style="font-size:10px;color:#374151;margin-left:auto">(metin seç → CTRL+C)</span>'
            f'<button id="nx-autoscroll-btn" '
            f'title="Otomatik kaydırmayı aç/kapat" '
            f'style="background:rgba(16,185,129,0.15);border:1px solid rgba(16,185,129,0.4);'
            f'color:#10b981;border-radius:6px;padding:2px 8px;font-size:11px;'
            f'cursor:pointer;font-family:inherit;transition:all 0.2s">&#9660; Scroll</button>'
            f'</div>'
            f'<div id="nx-log-wrap" style="height:260px;overflow-y:auto;background:#080912;'
            f'border:1px solid {_border};border-top:none;border-radius:0 0 12px 12px;'
            f'padding:12px 16px;cursor:text;user-select:text;-webkit-user-select:text">'
            f'<pre id="nx-log-pre" style="margin:0;white-space:pre-wrap;word-break:break-all;'
            f'font-family:Consolas,monospace;font-size:12px;color:{_cyan2};'
            f'line-height:1.55;user-select:text">{_init_html}</pre>'
            f'</div>'
        )

        class _LogProxy:
            def push(self, msg):
                _m = str(msg).replace("\x0c","").replace("\r","").strip()
                if _m:
                    ll = state.setdefault("log_lines", [])
                    ll.append(_m)
                    if len(ll) > 800: del ll[:len(ll)-800]
                    ui.run_javascript(f"if(window.nxLogPush) window.nxLogPush({_json_mod.dumps(_m)})")
            def clear(self):
                state["log_lines"] = []
                ui.run_javascript("(function(){var p=document.getElementById('nx-log-pre');if(p)p.textContent='';})();")
        log_el = _LogProxy()
        log_box[0] = log_el

        def _define_log_js():
            ui.run_javascript(
                "window.nxAutoScroll = true;"
                "window.nxToggleAutoScroll = function() {"
                "  window.nxAutoScroll = !window.nxAutoScroll;"
                "  var btn = document.getElementById('nx-autoscroll-btn');"
                "  if(btn) {"
                "    if(window.nxAutoScroll) {"
                "      btn.innerHTML = '&#9660; Scroll';"
                "      btn.style.background = 'rgba(16,185,129,0.15)';"
                "      btn.style.borderColor = 'rgba(16,185,129,0.4)';"
                "      btn.style.color = '#10b981';"
                "      var w=document.getElementById('nx-log-wrap');if(w)w.scrollTop=w.scrollHeight;"
                "    } else {"
                "      btn.innerHTML = '&#128205; Dondur';"
                "      btn.style.background = 'rgba(245,158,11,0.15)';"
                "      btn.style.borderColor = 'rgba(245,158,11,0.4)';"
                "      btn.style.color = '#f59e0b';"
                "    }"
                "  }"
                "};"
                # Event listener programatik bagla (Vue onclick'i strip ediyor)
                "var _asBtn=document.getElementById('nx-autoscroll-btn');"
                "if(_asBtn) _asBtn.addEventListener('click', window.nxToggleAutoScroll);"
                "window.nxLogPush=function(t){"
                "var p=document.getElementById('nx-log-pre');"
                "var w=document.getElementById('nx-log-wrap');"
                "if(!p||!w)return;"
                "p.textContent+=(p.textContent?'\\n':'')+t;"
                "var l=p.textContent.split('\\n');"
                "if(l.length>520){p.textContent=l.slice(l.length-500).join('\\n');}"
                "if(window.nxAutoScroll !== false) w.scrollTop=w.scrollHeight;"
                "};"
                "var w=document.getElementById('nx-log-wrap');if(w)w.scrollTop=w.scrollHeight;"
            )
        ui.timer(0.4, _define_log_js, once=True)

        _log_ansi = __import__("re").compile(r"\x1b\[[0-9;]*[mGKHF]")
        def _page_log_poll():
            import json as _j
            q = state.get("log_q")
            if not q: return
            batch = []
            try:
                for _ in range(200):
                    raw = q.get_nowait()
                    if raw is None: continue
                    line = _log_ansi.sub("", str(raw)).strip()
                    line = line.replace("\x0c","").replace("\r","").strip()
                    if line: batch.append(line)
            except Exception: pass
            if batch:
                ll = state.setdefault("log_lines", [])
                ll.extend(batch)
                if len(ll) > 800: del ll[:len(ll)-800]
                ui.run_javascript(f"if(window.nxLogPush) window.nxLogPush({_j.dumps(chr(10).join(batch))})")

                # ── Ses tetikleyici — log pattern → NexusSound ──────────────
                _sound_js = None
                for _ln in batch:
                    _lu = _ln.upper()
                    # Başarı: returncode=0 veya TAMAMLANDI / BASARI / DONE
                    if "[BITTI] RETURNCODE=0" in _lu:
                        _sound_js = "NexusSound.success()"; break
                    # Hata: returncode!=0 veya CRITICAL ERROR / READER ERR
                    elif "[BITTI] RETURNCODE=" in _lu:   # non-zero
                        _sound_js = "NexusSound.error()"; break
                    elif any(k in _lu for k in ("[CRITICAL ERROR]", "[READER ERR]", "[READER2 ERR]")):
                        _sound_js = "NexusSound.error()"; break
                    elif any(k in _lu for k in ("HATA:", "[ HATA ]", "[HATA]")):
                        if not _sound_js: _sound_js = "NexusSound.error()"
                    # Başlatma: translator process başladı
                    elif "[BASLATILIYOR]" in _lu or "OTOMATIK ISLEM BASLIYOR" in _lu:
                        if not _sound_js: _sound_js = "NexusSound.powerUp()"
                    elif "[OK] PID=" in _lu and "BASLATILDI" in _lu:
                        if not _sound_js: _sound_js = "NexusSound.powerUp()"
                    # Durdurma / iptal
                    elif "DURDURULDU" in _lu:
                        if not _sound_js: _sound_js = "NexusSound.powerDown()"
                    # Bildirim: dosya bulundu, sıradaki dosya, wiki vb
                    elif any(k in _lu for k in ("BULUNAN DOSYALAR", "[SIRADAKI]", "[BILGI]",
                                                  "WIKI GUNCELLENDI", "SOZLUK GUNCELLENDI")):
                        if not _sound_js: _sound_js = "NexusSound.notify()"
                    # Log tick: hafif tick (sadece aktif process satırları için %12 ihtimalle)
                    elif state.get("running") and _ln and not _ln.startswith("="):
                        if not _sound_js: _sound_js = "NexusSound.logTick()"

                if _sound_js:
                    ui.run_javascript(f"if(window.NexusSound){{ {_sound_js} }}")

                # ── Glossary log izleyici — bildirim ────────────────────────
                # "[Glossary] 'X' → 420 terim Gemini'ye gönderildi" gibi satırlar
                for _ln in batch:
                    _lu = _ln.upper()
                    if "[GLOSSARY]" in _lu and ("TERİM" in _lu or "TERIM" in _lu or "WIKI" in _lu):
                        # Çok kısa/hatalı satırlar geç
                        if len(_ln.strip()) > 15:
                            ui.notify(
                                f"📚 {_ln.strip()[:100]}",
                                type="positive", timeout=5000, position="top-right"
                            )
                            break  # Bir batch'te max 1 bildirim
                # ────────────────────────────────────────────────────────────

        def _proc_done_watcher():
            if state.get("_proc_done"):
                state["_proc_done"] = False
                rc = state.pop("_worker_exit_code", None)
                if rc != 0:
                    # A failed worker is not a successful translation or a user stop.
                    # Keep its preceding traceback in the log for diagnosis.
                    state["_pending_paths"] = []
                    prog_lbl.set_text(f"Başarısız — kod {rc if rc is not None else '?'}")
                    start_btn.props(remove="disabled")
                    start_btn.style("opacity:1;cursor:pointer")
                    ui.notify(f"İşlem başarısız (kod {rc if rc is not None else '?'}). "
                              "Nedeni için üstteki hata/traceback satırlarını inceleyin.",
                              type="negative", timeout=7000)
                    return
                pending = state.get("_pending_paths", [])
                if pending:
                    # Sonraki dosyayı otomatik başlat
                    next_path = pending.pop(0)
                    state["_pending_paths"] = pending
                    _lq("=" * 56)
                    _lq(f"[SIRADAKI] {os.path.basename(next_path)} başlatılıyor...")
                    _lq("=" * 56)
                    env = prepare_worker_env(os.environ.copy())
                    run_id = new_run_id()
                    env["NEXUS_DIAGNOSTIC_RUN_ID"] = run_id
                    import subprocess as _sp2, threading as _th2
                    _script2 = SCRIPT_TRANSLATOR
                    try:
                        proc2 = _sp2.Popen(
                            worker_command("manual", [next_path]),
                            stdout=_sp2.PIPE, stderr=_sp2.STDOUT, stdin=_sp2.DEVNULL,
                            cwd=os.path.dirname(_script2), env=env,
                            text=False, bufsize=0,
                            creationflags=0x08000000 if os.name == "nt" else 0,
                        )
                    except Exception as exc:
                        record("worker_launch_failed", worker="manual", stage="translation",
                               run_id=run_id, exc=exc)
                        state["_pending_paths"] = []
                        prog_lbl.set_text("Başlatılamadı")
                        start_btn.props(remove="disabled")
                        start_btn.style("opacity:1;cursor:pointer")
                        ui.notify("Sonraki çeviri işçisi başlatılamadı; Tanılama kaydını inceleyin.", type="negative")
                        return
                    record("worker_started", worker="manual", stage="translation", run_id=run_id)
                    state["proc"] = proc2; state["running"] = True
                    state["_diagnostic_run"] = run_id; state["_diagnostic_worker"] = "manual"
                    stream2 = WorkerStream("manual", run_id)
                    def _reader2(proc=proc2):
                        import re as _re2
                        _ansi2 = _re2.compile(rb'\x1b\[[0-9;]*[mGKHF]')
                        try:
                            buf = b""
                            while True:
                                chunk = proc2.stdout.read(256)
                                if not chunk: break
                                buf += chunk
                                while b"\n" in buf:
                                    lb, buf = buf.split(b"\n", 1)
                                    ls = _ansi2.sub(b"", lb).decode("utf-8", errors="replace").strip()
                                    if ls:
                                        stream2.feed(ls)
                                        state["log_q"].put(ls)
                            if buf:
                                ls = _ansi2.sub(b"", buf).decode("utf-8", errors="replace").strip()
                                if ls:
                                    stream2.feed(ls)
                                    state["log_q"].put(ls)
                        except Exception as ex:
                            record("worker_reader_failed", worker="manual", stage="translation",
                                   run_id=run_id, exc=ex)
                            state["log_q"].put(f"[READER2 ERR] {ex}")
                        finally:
                            stream2.finish()
                            try:
                                proc2.wait(timeout=30)
                            except Exception as ex:
                                record("worker_reader_failed", worker="manual", stage="translation",
                                       run_id=run_id, exc=ex)
                            if state.get("proc") is proc2:
                                rc = proc2.returncode
                                record("worker_finished" if rc == 0 else "worker_failed",
                                       worker="manual", stage="translation", run_id=run_id,
                                       returncode=rc)
                                state["log_q"].put(f"[BITTI] returncode={rc}")
                                state["_worker_exit_code"] = rc
                                state["running"] = False; state["proc"] = None; state["_proc_done"] = True
                                state["_diagnostic_run"] = None
                    _th2.Thread(target=_reader2, daemon=True).start()
                else:
                    # Tüm dosyalar bitti
                    prog.set_value(1.0)
                    prog_lbl.set_text("Tamamlandı ✓")
                    # Start butonunu tekrar aktif et
                    start_btn.props(remove="disabled")
                    start_btn.style("opacity:1;cursor:pointer")
                    ui.notify("İşlem tamamlandı!", type="positive")
                    # ── HTML raporları merkezi klasöre kopyala ─────────────
                    try:
                        _src = state.get("path", "").strip()
                        _copied = collect_html_reports(_src)
                        if _copied:
                            _lq(f"[RAPORLAR] {len(_copied)} HTML rapor 'reports/' klasörüne kopyalandı")
                            for _c in _copied:
                                _lq(f"  ✔ {os.path.basename(_c)}")
                            ui.notify(
                                f"📄 {len(_copied)} HTML rapor 'reports/' klasörüne kopyalandı",
                                type="info", timeout=5000
                            )
                    except Exception as _ce:
                        _lq(f"[UYARI] Rapor kopyalama hatası: {_ce}")
        ui.timer(0.5, _proc_done_watcher)
        ui.timer(0.2, _page_log_poll)

        # ── Bildirim Bus Poller — pipeline'dan gelen push_notif'leri göster ──
        def _notif_bus_poll():
            try:
                import sys as _sys, os as _os
                # notif_bus modülünü doğrudan içe aktar (NiceGUI'nın çalıştığı klasörde)
                _nb_path = _os.path.join(_os.path.dirname(__file__), '..', 'notif_bus.py')
                _nb_path = _os.path.normpath(_nb_path)
                if _nb_path not in _sys.path and _os.path.dirname(_nb_path) not in _sys.path:
                    _sys.path.insert(0, _os.path.dirname(_nb_path))
                from notif_bus import flush_notifs
                for _n in flush_notifs():
                    _msg  = _n.get('msg', '')
                    _type = _n.get('type', 'info')
                    _to   = _n.get('timeout', 4000)
                    if _msg:
                        ui.notify(_msg, type=_type, timeout=_to, position='top-right')
            except Exception:
                pass
        ui.timer(1.5, _notif_bus_poll)
        # ──────────────────────────────────────────────────────────────────────

        if state["running"] and state.get("proc") is None:
            state["running"] = False


        def do_start():
            import subprocess, threading

            _q = state.get("log_q")
            def _lq(msg):
                if _q: _q.put(msg)

            run_id = None
            worker_started = False
            try:
                # Stuck state auto-fix
                if state["running"] and state.get("proc") is None:
                    state["running"] = False
                    _lq("[AUTO-RESET] State temizlendi")

                if state["running"]:
                    ui.notify("Baska islem calisiyor!", type="warning"); return

                # Salt temizlik/QA akışını engelleme; çeviri içinse ancak canlı,
                # sağlayıcıya ait bir model seçilmişse worker'ı başlat.
                if prefs.get("translate", True) and (model_sel.value not in _catalogs[_active_prov[0]]
                        or prefs.get("ai_model") != model_sel.value):
                    ui.notify("Çeviri için önce sağlayıcının güncel model listesini yükleyin.",
                              type="negative", timeout=4000)
                    return
                if (prefs.get("translate", True) and _active_prov[0] == "openrouter"
                        and _catalog_scope.get("openrouter") == "public"):
                    ui.notify("OpenRouter için api_keys.txt dosyasına geçerli API key ekleyin.",
                              type="negative", timeout=4000)
                    return

                # Butonu disable et — cift tiklama onlemek icin
                start_btn.props(add="disabled")
                start_btn.style("opacity:0.55;cursor:not-allowed")
                ui.run_javascript("if(window.NexusSound) NexusSound.powerUp()")

                path_raw = state.get("path", "").strip() or path_inp.value.strip()
                if not path_raw:
                    ui.notify("Dosya/klasör seçin!", type="negative")
                    start_btn.props(remove="disabled"); start_btn.style("opacity:1;cursor:pointer")
                    return

                # Çoklu dosya seçimi: ";" ile ayrılmış birden fazla yol
                paths = [p.strip() for p in path_raw.split(";") if p.strip()]
                # Translator sadece 1 arg alıyor — klasörse direkt, dosyaysa ilkini kullan
                # (birden fazla dosya varsa her biri sırayla ayrı process olarak çalıştırılacak)
                path = paths[0]

                state["running"] = True
                state["_proc_done"] = False
                state["_worker_exit_code"] = None
                _lq("=" * 56)
                if len(paths) > 1:
                    _lq(f"[BASLATILIYOR] {len(paths)} dosya sırayla işlenecek")
                    for i, p in enumerate(paths):
                        _lq(f"  [{i+1}] {p}")
                else:
                    _lq(f"[BASLATILIYOR] {path}")
                _lq("=" * 56)

                env = prepare_worker_env(os.environ.copy())
                env["PYTHONUNBUFFERED"]  = "1"
                env["PYTHONIOENCODING"] = "utf-8"
                env["NO_COLOR"]         = "1"
                run_id = new_run_id()
                env["NEXUS_DIAGNOSTIC_RUN_ID"] = run_id

                _script = SCRIPT_TRANSLATOR
                _cwd    = os.path.dirname(_script)

                # ── Komut argümanı oluştur ───────────────────────────────────
                if len(paths) == 1:
                    # Tek yol: klasör veya dosya → direkt geç
                    path_arg  = paths[0]
                    cmd_args  = worker_command("manual", [path_arg])
                    state["_pending_paths"] = []
                    if os.path.isdir(path_arg):
                        _lq(f"[KLASÖR] {path_arg}")
                        _lq("  → Tüm alt dosyalar taranacak, bağlam korunacak")
                    else:
                        _lq(f"[DOSYA] {os.path.basename(path_arg)}")
                else:
                    # Çoklu dosya → --files modu: TEK process, TAM bağlam!
                    cmd_args = worker_command("manual", ["--files", *paths])
                    state["_pending_paths"] = []   # queue artık gerekli değil
                    _lq(f"[TOPLU ÇALIŞMA] {len(paths)} dosya — TEK process, bağlam/context KORUNUYOR")
                    for i, p in enumerate(paths, 1):
                        _lq(f"  [{i:02d}] {os.path.basename(p)}")
                    _lq("─" * 40)

                _lq(f"[DEBUG] CMD: {' '.join(cmd_args[:4])} ...")

                proc = subprocess.Popen(
                    cmd_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    cwd=_cwd,
                    env=env,
                    text=False,
                    bufsize=0,
                    creationflags=0x08000000 if os.name == "nt" else 0,
                )
                worker_started = True
                state["proc"] = proc
                state["_diagnostic_run"] = run_id
                state["_diagnostic_worker"] = "manual"
                record("worker_started", worker="manual", stage="translation", run_id=run_id)
                _lq(f"[OK] PID={proc.pid} baslatildi, output bekleniyor...")
                stream = WorkerStream("manual", run_id)

                def _reader():
                    import re as _re
                    _ansi = _re.compile(rb'\x1b\[[0-9;]*[mGKHF]')
                    try:
                        buf = b""
                        while True:
                            chunk = proc.stdout.read(256)
                            if not chunk:
                                break
                            buf += chunk
                            while b"\n" in buf:
                                line_b, buf = buf.split(b"\n", 1)
                                line_b = _ansi.sub(b"", line_b)
                                line_s = line_b.decode("utf-8", errors="replace").strip()
                                line_s = line_s.replace("\x0c", "").replace("\r", "")
                                if line_s:
                                    stream.feed(line_s)
                                    state["log_q"].put(line_s)
                        if buf:
                            line_s = _ansi.sub(b"", buf).decode("utf-8", errors="replace").strip()
                            if line_s:
                                stream.feed(line_s)
                                state["log_q"].put(line_s)
                    except Exception as ex:
                        record("worker_reader_failed", worker="manual", stage="translation",
                               run_id=run_id, exc=ex)
                        state["log_q"].put(f"[READER ERR] {ex}")
                    finally:
                        stream.finish()
                        try:
                            proc.wait(timeout=30)
                        except Exception as ex:
                            record("worker_reader_failed", worker="manual", stage="translation",
                                   run_id=run_id, exc=ex)
                        # A stopped or superseded process must not finish a newer run.
                        if state.get("proc") is proc:
                            rc = proc.returncode
                            record("worker_finished" if rc == 0 else "worker_failed",
                                   worker="manual", stage="translation", run_id=run_id,
                                   returncode=rc)
                            state["log_q"].put("=" * 56)
                            state["log_q"].put(f"[BITTI] returncode={rc}")
                            # UI updates via flag — NOT direct call from thread
                            state["_worker_exit_code"] = rc
                            state["running"] = False
                            state["proc"]    = None
                            state["_proc_done"] = True
                            state["_diagnostic_run"] = None

                threading.Thread(target=_reader, daemon=True).start()

            except Exception as _ex:
                import traceback
                record("worker_error" if worker_started else "worker_launch_failed",
                       worker="manual", stage="translation", run_id=run_id, exc=_ex)
                if worker_started and state.get("proc") is not None:
                    try: state["proc"].terminate()
                    except Exception: pass
                _lq(f"[CRITICAL ERROR] {_ex}")
                _lq(traceback.format_exc()[:500])
                state["running"] = False
                state["proc"]    = None
                state["_diagnostic_run"] = None
                # Hata durumunda da butonu geri ac
                start_btn.props(remove="disabled")
                start_btn.style("opacity:1;cursor:pointer")

        def do_stop():
            proc = state.get("proc")
            if not state.get("running") and proc is None:
                return  # Repeated clicks/late clicks must not claim a failed run was stopped.
            state["running"]        = False
            state["proc"]           = None
            state["_pending_paths"] = []    # Bekleyen dosyaları iptal et
            state["_proc_done"]     = False
            state["_worker_exit_code"] = None
            if proc:
                record("worker_stopped", worker=state.get("_diagnostic_worker"),
                       run_id=state.get("_diagnostic_run"),
                       stage="qa" if state.get("_diagnostic_worker") == "qa" else "translation")
                try: proc.terminate()
                except Exception: pass
            state["_diagnostic_run"] = None
            _stop_msg = "■ Durduruldu — Tekrar başlatabilirsiniz"
            log_el.push(_stop_msg)
            state.setdefault("log_lines", []).append(_stop_msg)
            prog.set_value(0)
            # Start butonunu geri aç
            start_btn.props(remove="disabled")
            start_btn.style("opacity:1;cursor:pointer")
            ui.run_javascript("if(window.NexusSound) NexusSound.powerDown()")
            ui.notify("Durduruldu", type="info")

        def do_qa():
            import re as _re, queue as _queue, threading, subprocess
            from nexus_reports import copy_qa_report
            _ansi = _re.compile(r'\x1b\[[0-9;]*[mGKHF]')
            # Stuck state auto-fix
            if state["running"] and state.get("proc") is None:
                state["running"] = False
            if state["running"]:
                ui.notify("Baska islem calisiyor!", type="warning"); return
            path = str(path_inp.value or "").strip() or str(state.get("path") or "").strip()
            if not os.path.isfile(path) or os.path.splitext(path)[1].lower() not in ('.ass', '.srt', '.vtt'):
                ui.notify("QA için var olan bir ASS/SRT/VTT dosyası seçin!", type="negative"); return
            state["running"] = True
            state["_proc_done"] = False
            state["_worker_exit_code"] = None
            for _ql in ["=" * 56, f"QA KONTROL: {path}", "=" * 56]:
                log_el.push(_ql)
                state.setdefault("log_lines", []).append(_ql)
            _q  = _queue.Queue()
            env = prepare_worker_env(os.environ.copy())
            env["PYTHONUNBUFFERED"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env["NO_COLOR"]         = "1"
            run_id = new_run_id()
            env["NEXUS_DIAGNOSTIC_RUN_ID"] = run_id
            CW = 0x08000000 if os.name == "nt" else 0
            try:
                proc = subprocess.Popen(
                    worker_command("qa", [path]),
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    cwd=os.path.dirname(SCRIPT_QA),
                    env=env, text=True, encoding="utf-8",
                    errors="replace", bufsize=1,
                    creationflags=CW,
                )
            except Exception as exc:
                record("worker_launch_failed", worker="qa", stage="qa", run_id=run_id, exc=exc)
                state["running"] = False
                ui.notify(f"QA başlatılamadı: {exc}", type="negative")
                return
            state["proc"] = proc
            state["_diagnostic_run"] = run_id; state["_diagnostic_worker"] = "qa"
            record("worker_started", worker="qa", stage="qa", run_id=run_id)
            stream = WorkerStream("qa", run_id)
            def _reader():
                try:
                    for raw in proc.stdout:
                        stream.feed(raw)
                        _q.put(raw.rstrip())
                except Exception as exc:
                    record("worker_reader_failed", worker="qa", stage="qa", run_id=run_id, exc=exc)
                finally:
                    stream.finish()
                    try:
                        proc.wait()
                    except Exception as exc:
                        record("worker_reader_failed", worker="qa", stage="qa", run_id=run_id, exc=exc)
                    _q.put(None)
            threading.Thread(target=_reader, daemon=True).start()
            _timer = [None]
            def _poll():
                try:
                    for _ in range(50):
                        item = _q.get_nowait()
                        if item is None:
                            if state.get("proc") is not proc:
                                if _timer[0]: _timer[0].cancel()
                                return  # The user stopped or replaced this QA run.
                            rc = proc.returncode
                            record("worker_finished" if rc == 0 else "worker_failed",
                                   worker="qa", stage="qa", run_id=run_id, returncode=rc)
                            if rc == 0:
                                try:
                                    copied = copy_qa_report(path, REPORTS_CENTRAL_DIR)
                                except OSError as exc:
                                    record("worker_error", worker="qa", stage="reports", run_id=run_id, exc=exc)
                                    copied = None
                                if not copied:
                                    record("qa_report_missing", worker="qa", stage="reports", run_id=run_id)
                                _done_msg = (f"[OK] QA bitti — rapor: {copied}" if copied
                                             else "[UYARI] QA bitti ama rapor kopyalanamadı")
                            else:
                                _done_msg = f"[HATA] QA başarısız — kod {rc}"
                            log_el.push(_done_msg)
                            state.setdefault("log_lines", []).append(_done_msg)
                            state["running"] = False; state["proc"] = None
                            state["_worker_exit_code"] = rc
                            state["_proc_done"] = True
                            state["_diagnostic_run"] = None
                            if _timer[0]: _timer[0].cancel()
                            return
                        line = _ansi.sub("", item)
                        if line:
                            log_el.push(line)
                            state.setdefault("log_lines", []).append(line)
                except _queue.Empty:
                    pass
                except Exception as exc:
                    record("worker_reader_failed", worker="qa", stage="qa", run_id=run_id, exc=exc)
                    if _timer[0]: _timer[0].cancel()
            _timer[0] = ui.timer(0.1, _poll)

        _reset_pending = [False]
        def do_reset():
            """Reset — cift tiklama onay gerektirir"""
            if not _reset_pending[0]:
                _reset_pending[0] = True
                ui.notify("⚠️ Log ve süreç sıfırlanacak — emin misiniz? Onaylamak için tekrar tıklayın!",
                          type="warning", timeout=3000)
                def _cancel():
                    _reset_pending[0] = False
                ui.timer(3.0, _cancel, once=True)
                return
            _reset_pending[0] = False
            proc = state.get("proc")
            if proc:
                record("worker_stopped", worker=state.get("_diagnostic_worker"),
                       run_id=state.get("_diagnostic_run"),
                       stage="qa" if state.get("_diagnostic_worker") == "qa" else "translation")
                try: proc.terminate()
                except Exception: pass
            state["_diagnostic_run"] = None
            state["running"]    = False
            state["proc"]       = None
            state["_proc_done"] = False
            state["_worker_exit_code"] = None
            state["log_lines"]  = []   # Log gecmisini temizle
            prog.set_value(0)
            prog_lbl.set_text("")
            log_el.clear()
            log_el.push("[ Sifirlandi -- yeni ceviriye hazir ]")
            # Start butonunu da geri ac
            start_btn.props(remove="disabled")
            start_btn.style("opacity:1;cursor:pointer")
            ui.notify("Sifirlandi, tekrar baslatabilirsiniz", type="positive")

        start_btn.on("click", do_start)
        stop_btn.on("click",  do_stop)
        reset_btn.on("click", do_reset)
        qa_btn.on("click",    do_qa)

        # ── ANTİGRAVİTY CANLI API İZLEME ──────────────────────────────────────
        _ag_logs_state = {
            "logs": [], 
            "paused": False, 
            "filter": "", 
            "filter_type": "Tümü", 
            "account_filter": "Tüm Hesaplar",
            "loading": False
        }

        # NiceGUI dialog for details
        with ui.dialog() as _ag_detail_dialog, ui.card().style("width:700px; max-width:90vw; background:#0d1117; color:#c9d1d9; border:1px solid #30363d"):
            _detail_title = ui.html("").style("font-size:16px; font-weight:bold; border-bottom:1px solid #30363d; padding-bottom:8px; width:100%")
            _detail_content = ui.html("").style("width:100%; display:flex; flex-direction:column; gap:12px")
            with ui.row().style("justify-content: flex-end; width:100%"):
                ui.button("Kapat", on_click=_ag_detail_dialog.close).props("flat").style("color:#58a6ff")

        def _show_log_detail(log_id):
            """İlgili log id'sine sahip kaydın detayını modalda açar."""
            _target = None
            for _l in _ag_logs_state["logs"]:
                if _l.get("id") == log_id:
                    _target = _l
                    break
            if not _target:
                return
            
            _st = _target.get("status", 0)
            _ok = 200 <= _st < 400
            _sc = "background:#00b074;color:#fff" if _ok else "background:#ea3838;color:#fff"
            _method = _target.get("method", "POST")
            _mdl = _target.get("model") or "-"
            _map = _target.get("mapped_model") or ""
            _mdl_str = f"{_mdl} =&gt; {_map}" if _map and _map != _mdl else _mdl
            _path = _target.get("url") or "-"
            _acc = _target.get("account_email") or "-"
            _dur = _target.get("duration") or 0
            
            # Detaylı request/response body çekimi için config'den url belirle
            import urllib.request as _ur, json as _jj, os as _os2
            _req_body = "Mevcut değil"
            _res_body = "Mevcut değil"
            try:
                cfg_path = _os2.path.expanduser(r"~\.antigravity_tools\gui_config.json")
                if _os2.path.exists(cfg_path):
                    with open(cfg_path, encoding="utf-8") as _f:
                        _cfg = _jj.load(_f)
                    _key = _cfg.get("proxy", {}).get("api_key", "")
                    _port = _cfg.get("proxy", {}).get("port", 8045)
                    if _key:
                        _det_url = f"http://localhost:{_port}/api/logs" # Bazı durumlarda tüm veri log içinde zaten gelir
                        # Gelen log nesnesinde request_body/response_body var mı kontrol et
                        if "request_body" in _target and _target["request_body"]:
                            _req_body = _target["request_body"]
                        if "response_body" in _target and _target["response_body"]:
                            _res_body = _target["response_body"]
            except Exception:
                pass

            # JSON formatlama
            def _pretty_json(txt):
                if not txt:
                    return "Boş"
                try:
                    return _jj.dumps(_jj.loads(txt), indent=2, ensure_ascii=False)
                except Exception:
                    return str(txt)

            _detail_title.set_content(f"""
                <div style="display:flex; align-items:center; gap:8px">
                    <span style="padding:2px 8px; border-radius:12px; font-size:12px; {_sc}">{_st}</span>
                    <span style="font-weight:bold">{_method}</span>
                    <span style="font-size:13px; color:#8b949e">{_path}</span>
                </div>
            """)
            
            _detail_content.set_content(f"""
                <div style="font-size:12px; line-height:1.6">
                    <div style="margin-bottom:8px"><b>Model:</b> <span style="color:#58a6ff">{_mdl_str}</span></div>
                    <div style="margin-bottom:8px"><b>Hesap:</b> {_acc}</div>
                    <div style="margin-bottom:8px"><b>Süre:</b> {_dur}ms</div>
                    <div style="margin-bottom:12px"><b>Protokol:</b> {_target.get("protocol","").upper()}</div>
                    
                    <div style="margin-top:12px">
                        <b style="color:#8b949e">Request Payload:</b>
                        <pre style="background:#161b22; padding:10px; border-radius:6px; border:1px solid #30363d; overflow:auto; max-height:150px; font-family:Consolas,monospace; font-size:11px">{_pretty_json(_req_body)}</pre>
                    </div>
                    
                    <div style="margin-top:12px">
                        <b style="color:#8b949e">Response Payload:</b>
                        <pre style="background:#161b22; padding:10px; border-radius:6px; border:1px solid #30363d; overflow:auto; max-height:150px; font-family:Consolas,monospace; font-size:11px">{_pretty_json(_res_body)}</pre>
                    </div>
                </div>
            """)
            
            _ag_detail_dialog.open()

        # NiceGUI global ref to dynamically populate detailed rows clicking
        app.native.settings.setdefault("api_log_click", _show_log_detail) if hasattr(app, "native") else None
        
        def _format_tokens(val):
            if val is None:
                return "-"
            if val >= 1000:
                return f"{val/1000:.1f}k"
            return str(val)

        # Sync worker for fetching logs in background thread
        def _fetch_ag_logs_sync_worker():
            import urllib.request as _ur, json as _jj, os as _os2
            try:
                cfg_path = _os2.path.expanduser(r"~\.antigravity_tools\gui_config.json")
                if not _os2.path.exists(cfg_path):
                    return None
                with open(cfg_path, encoding="utf-8") as _f:
                    _cfg = _jj.load(_f)
                _key  = _cfg.get("proxy", {}).get("api_key", "")
                _port = _cfg.get("proxy", {}).get("port", 8045)
                if not _key:
                    return None
                _url = f"http://localhost:{_port}/api/logs?limit=50&offset=0"
                _req = _ur.Request(_url, headers={"Authorization": f"Bearer {_key}"})
                _resp = _ur.urlopen(_req, timeout=2)
                return _jj.loads(_resp.read())
            except Exception:
                return None

        async def _fetch_ag_logs():
            if _ag_logs_state["paused"]:
                return
            if _ag_logs_state.get("loading"):
                return
            _ag_logs_state["loading"] = True
            _render_ag_logs()
            
            import asyncio
            _data = await asyncio.to_thread(_fetch_ag_logs_sync_worker)
            
            _ag_logs_state["loading"] = False
            if isinstance(_data, list):
                _ag_logs_state["logs"] = _data
                # Hesap dropdown listesini güncelle
                _emails = set()
                for _l in _data:
                    _em = _l.get("account_email")
                    if _em:
                        _emails.add(_em)
                _opt = ["Tüm Hesaplar"] + sorted(list(_emails))
                _acc_select.options = _opt
                _acc_select.update()
            
            _render_ag_logs()

        def _trigger_fetch_ag_logs():
            import asyncio
            asyncio.create_task(_fetch_ag_logs())

        def _clear_ag_logs():
            """Antigravity proxy loglarını temizler."""
            import urllib.request as _ur, json as _jj, os as _os2
            try:
                cfg_path = _os2.path.expanduser(r"~\.antigravity_tools\gui_config.json")
                if not _os2.path.exists(cfg_path):
                    return
                with open(cfg_path, encoding="utf-8") as _f:
                    _cfg = _jj.load(_f)
                _key  = _cfg.get("proxy", {}).get("api_key", "")
                _port = _cfg.get("proxy", {}).get("port", 8045)
                if not _key:
                    return
                _req = _ur.Request(
                    f"http://localhost:{_port}/api/logs/clear", 
                    headers={"Authorization": f"Bearer {_key}"},
                    method="POST"
                )
                _ur.urlopen(_req, timeout=2)
                ui.notify("Proxy logları temizlendi", type="positive")
                _ag_logs_state["logs"] = []
                _render_ag_logs()
            except Exception as _e:
                ui.notify(f"Loglar silinemedi: {_e}", type="negative")

        def _render_ag_logs():
            _logs = _ag_logs_state["logs"]
            _rows = []
            
            # Filtreleme
            _txt_filter = _ag_logs_state["filter"].lower().strip()
            _type_filter = _ag_logs_state["filter_type"]
            _acc_filter = _ag_logs_state["account_filter"]
            
            _filtered = []
            for _l in _logs:
                _st = str(_l.get("status", 0))
                _mdl = (_l.get("model") or "").lower()
                _map = (_l.get("mapped_model") or "").lower()
                _path = (_l.get("url") or "").lower()
                _prot = (_l.get("protocol") or "").lower()
                _acc = (_l.get("account_email") or "")
                
                # Arama filtresi
                if _txt_filter and not any(_txt_filter in x for x in (_st, _mdl, _map, _path)):
                    continue
                
                # Hesap filtresi
                if _acc_filter != "Tüm Hesaplar" and _acc != _acc_filter:
                    continue
                
                # Hızlı filtre türleri
                if _type_filter == "Hata" and not (400 <= int(_st) < 600):
                    continue
                elif _type_filter == "Sohbet" and "completions" not in _path:
                    continue
                elif _type_filter == "Gemini" and "gemini" not in _mdl and "gemini" not in _prot:
                    continue
                elif _type_filter == "Claude" and "claude" not in _mdl and "anthropic" not in _prot:
                    continue
                elif _type_filter == "Görseller" and "images" in _path:
                    continue
                
                _filtered.append(_l)

            for _l in _filtered[:20]:
                _id  = _l.get("id", "")
                _st  = _l.get("status", 0)
                _ok  = 200 <= _st < 400
                _sc  = "background:#00b074;color:#fff" if _ok else "background:#ea3838;color:#fff"
                _method = _l.get("method", "POST")
                _mdl = _l.get("model") or "-"
                _map = _l.get("mapped_model") or ""
                _mdl_str = f"{_mdl} =&gt; {_map}" if _map and _map != _mdl else _mdl
                _acc = _l.get("account_email") or "-"
                _acc_display = _acc[:3] + "***" + _acc[_acc.find("@"):] if "@" in _acc else _acc
                _path = _l.get("url") or "-"
                _dur = _l.get("duration") or 0
                
                # Token formatting
                _inp = _l.get("input_tokens")
                _out = _l.get("output_tokens")
                _tok_str = f"Giriş: {_format_tokens(_inp)}<br>Çıkış: {_format_tokens(_out)}" if _inp is not None else "-"
                
                # Protocol Badge
                _prot = (_l.get("protocol") or "").upper()
                _prot_col = {"OPENAI": "background:#198754", "ANTHROPIC": "background:#d97706", "GEMINI": "background:#0d6efd"}.get(_prot, "background:#6c757d")
                _prot_label = "Claude" if _prot == "ANTHROPIC" else ("OpenAI" if _prot == "OPENAI" else ("Gemini" if _prot == "GEMINI" else _prot))
                
                import datetime as _dt
                try:
                    _ts = _dt.datetime.fromtimestamp(_l.get("timestamp", 0) / 1000).strftime("%H:%M:%S")
                except Exception:
                    _ts = "-"
                
                # Satıra tıklanınca pop-up açacak şekilde onClick ekledik
                _rows.append(f"""
                <tr style="border-bottom:1px solid #21262d;transition:background .15s;cursor:pointer"
                    onmouseover="this.style.background='#161b22'"
                    onmouseout="this.style.background='transparent'"
                    onclick="window.agShowDetail('{_id}')">
                  <td style="padding:10px 8px;vertical-align:middle">
                    <span style="display:inline-block;padding:2px 8px;border-radius:12px;font-size:11px;
                                 font-weight:700;{_sc}">{_st}</span>
                  </td>
                  <td style="padding:10px 8px;font-size:11px;color:#8b949e;font-weight:bold;vertical-align:middle">{_method}</td>
                  <td style="padding:10px 8px;font-size:11px;color:#58a6ff;font-family:Consolas,monospace;
                             max-width:240px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle" title="{_mdl_str}">{_mdl_str}</td>
                  <td style="padding:10px 8px;vertical-align:middle">
                    <span style="display:inline-block;padding:2px 8px;border-radius:12px;font-size:10px;
                                 font-weight:700;color:#fff;{_prot_col}">{_prot_label}</span>
                  </td>
                  <td style="padding:10px 8px;font-size:11px;color:#8b949e;max-width:140px;
                             overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle" title="{_acc}">{_acc_display}</td>
                  <td style="padding:10px 8px;font-size:11px;color:#8b949e;font-family:Consolas,monospace;
                             max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;vertical-align:middle" title="{_path}">{_path}</td>
                  <td style="padding:10px 8px;font-size:10px;color:#c9d1d9;line-height:1.3;vertical-align:middle">{_tok_str}</td>
                  <td style="padding:10px 8px;font-size:11px;color:#c9d1d9;text-align:right;vertical-align:middle">{_dur}ms</td>
                  <td style="padding:10px 8px;font-size:11px;color:#8b949e;font-family:Consolas,monospace;text-align:right;vertical-align:middle">{_ts}</td>
                </tr>""")
            
            if _ag_logs_state.get("loading"):
                _html = (
                    '<tr><td colspan="9" style="padding:30px;text-align:center;color:#58a6ff;font-size:12px">'
                    '<div style="display:inline-block; width:12px; height:12px; border:2px solid #58a6ff; '
                    'border-top-color:transparent; border-radius:50%; animation:spin-loader 0.8s linear infinite; '
                    'margin-right:8px; vertical-align:middle"></div>'
                    '<style>@keyframes spin-loader { to { transform: rotate(360deg); } }</style>'
                    'Loglar yükleniyor...</td></tr>'
                )
            else:
                _html = "".join(_rows) if _rows else '<tr><td colspan="9" style="padding:30px;text-align:center;color:#8b949e;font-size:12px">Eşleşen log bulunamadı...</td></tr>'
            _ag_table.set_content(f"""
            <table style="width:100%;border-collapse:collapse;color:#c9d1d9">
              <thead>
                <tr style="border-bottom:1px solid #30363d;text-align:left">
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:65px">Durum</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:60px">Metot</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:240px">Model</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:80px">Protokol</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:140px">Hesap</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:180px">Yol</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;width:100px">Token'lar</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;text-align:right;width:90px">Süre</th>
                  <th style="padding:8px;font-size:11px;font-weight:600;color:#8b949e;text-align:right;width:85px">Zaman</th>
                </tr>
              </thead>
              <tbody>{_html}</tbody>
            </table>""")

        # JS callback bridge to call show detail modal
        ui.add_head_html("""
        <script>
            window.agShowDetail = function(logId) {
                // NiceGUI run_method triggers python logic
                console.log("Log clicked:", logId);
                // Call back to Python custom handler
                var el = document.getElementById("ag_detail_trigger");
                if (el) {
                    el.value = logId;
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                }
            }
        </script>
        """)

        # Hidden input for JS-to-Python bridge
        _dialog_trigger = ui.input().style("display:none; width:0; height:0").classes("ag_detail_trigger")
        _dialog_trigger.props('id="ag_detail_trigger"')
        _dialog_trigger.on("input", lambda e: _show_log_detail(e.value) if e.value else None)

        # Widget container (Tıpkı resimdeki gibi koyu tonlar)
        with ui.element("div").style(
            "margin-top:20px;border-radius:12px;overflow:hidden;"
            "border:1px solid #30363d;background:#0d1117;padding:16px"
        ):
            # Toolbar
            with ui.element("div").style("display:flex;align-items:center;gap:12px;margin-bottom:14px;flex-wrap:wrap"):
                # "Kaydediliyor" Pulse Badge
                ui.html("""
                <div style="display:flex;align-items:center;gap:8px;background:#ea3838;color:#fff;
                             padding:6px 14px;border-radius:6px;font-size:12px;font-weight:bold;letter-spacing:0.5px">
                  <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:#fff;
                               animation:pulse 1.2s infinite"></span>
                  Kaydediliyor
                </div>
                <style>
                  @keyframes pulse {
                    0% { opacity: 0.3; }
                    50% { opacity: 1; }
                    100% { opacity: 0.3; }
                  }
                </style>
                """)
                
                # Search input
                _search_inp = ui.input(
                    placeholder="Model, yol veya duruma göre filtrele...",
                    on_change=lambda e: (exec('_ag_logs_state["filter"] = e.value'), _render_ag_logs())
                ).style(
                    "flex:1;min-width:200px;background:#161b22;color:#c9d1d9;"
                    "border:1px solid #30363d;border-radius:6px;padding:4px 12px;font-size:12px"
                )

                # Account Selector Dropdown (Resimdeki "Tüm Hesaplar" dropdown'ı)
                _acc_select = ui.select(
                    options=["Tüm Hesaplar"], 
                    value="Tüm Hesaplar",
                    on_change=lambda e: (exec('_ag_logs_state["account_filter"] = e.value'), _render_ag_logs())
                ).style(
                    "background:#161b22; color:#c9d1d9; border:1px solid #30363d; border-radius:6px;"
                    "padding:4px 8px; font-size:12px; min-width:140px"
                )
                
                # Pause button
                _pause_lbl = [None]
                def _toggle_ag_pause():
                    _ag_logs_state["paused"] = not _ag_logs_state["paused"]
                    lbl = "▶ Devam" if _ag_logs_state["paused"] else "⏸ Duraklat"
                    if _pause_lbl[0]:
                        _pause_lbl[0].set_content(lbl)
                _pbtn = ui.element("button").style(
                    "padding:6px 14px;border-radius:6px;font-size:12px;font-weight:600;"
                    "background:#21262d;border:1px solid #30363d;color:#c9d1d9;cursor:pointer"
                ).on("click", _toggle_ag_pause)
                with _pbtn:
                    _pause_lbl[0] = ui.html("⏸ Duraklat")

                # Refresh button (circular icon style)
                _ref_btn = ui.element("button").style(
                    "padding:6px 10px;border-radius:6px;font-size:14px;font-weight:600;"
                    "background:#21262d;border:1px solid #30363d;color:#c9d1d9;cursor:pointer"
                ).on("click", _fetch_ag_logs)
                with _ref_btn:
                    ui.html("🔄")

                # Clear button (trash bin icon style)
                _clr_btn = ui.element("button").style(
                    "padding:6px 10px;border-radius:6px;font-size:14px;font-weight:600;"
                    "background:#ea3838;border:1px solid #30363d;color:#fff;cursor:pointer"
                ).on("click", _clear_ag_logs)
                with _clr_btn:
                    ui.html("🗑️")

            # Hızlı Filtre Barı (Tıpkı resimdeki gibi)
            with ui.element("div").style("display:flex;align-items:center;gap:8px;margin-bottom:14px;font-size:11px;color:#8b949e"):
                ui.html('<span style="font-weight:bold;text-transform:uppercase;letter-spacing:0.5px">HIZLI FİLTRELER:</span>')
                _filter_btns = {}
                
                def _set_type_filter(val):
                    _ag_logs_state["filter_type"] = val
                    for k, btn in _filter_btns.items():
                        if k == val:
                            btn.style("background:#005cc5;color:#fff;border-color:#0366d6")
                        else:
                            btn.style("background:#21262d;color:#c9d1d9;border-color:#30363d")
                    _render_ag_logs()

                for f_name in ["Tümü", "Hata", "Sohbet", "Gemini", "Claude", "Görseller"]:
                    _btn = ui.element("button").style(
                        "padding:2px 10px;border-radius:10px;font-size:11px;cursor:pointer;border:1px solid #30363d;"
                        + ("background:#005cc5;color:#fff;border-color:#0366d6" if f_name == "Tümü" else "background:#21262d;color:#c9d1d9")
                    ).on("click", lambda e, name=f_name: _set_type_filter(name))
                    with _btn:
                        ui.html(f_name)
                    _filter_btns[f_name] = _btn

            # Log table container
            _ag_table = ui.html("").style(
                "display:block;max-height:350px;overflow-y:auto;overflow-x:auto;"
                "border-top:1px solid #30363d;padding-top:10px"
            )

        # Başlangıçta veriyi çek, sonra 5 saniyede bir güncelle
        _trigger_fetch_ag_logs()
        ui.timer(5.0, _trigger_fetch_ag_logs)



# ── GLOSSARY sayfası ─────────────────────────────────────────────────────────
