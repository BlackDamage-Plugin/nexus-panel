"""
pages/translate.py
==================
Çeviri sayfası.
"""
import os, json, asyncio, subprocess, threading
from datetime import datetime
from nicegui import ui
from ng_config import (
    C, SCRIPT_TRANSLATOR, SCRIPT_QA, SCRIPT_GLOSSARY,
    GLOSSARY_FILE, PREFS_FILE, PARENT_DIR, BASE_DIR,
    api_counts, load_glossary, total_terms, load_prefs, save_prefs,
    load_trans_cfg, API_FILE, REPORTS_CENTRAL_DIR, collect_html_reports,
    worker_command, prepare_worker_env,
)
from pages.helpers import get_prefs, get_glossary, state, nbtn
from model_catalog import (CatalogError, fetch_catalog, provider_for_model,
                           preferred_model, remember_model, PROVIDERS,
                           PROVIDER_LABELS, OPENAI_COMPAT_PRESETS,
                           display_model_name, openai_compat_config,
                           google_api_key)
from nexus_diagnostics import (WorkerStream, new_run_id, record,
                               public_worker_status_line, public_page_status_line)

def build_translate():
    prefs  = get_prefs()
    log_box = [None]
    # Navigation can restore old, content-bearing log entries from this UI
    # process. Keep only known safe status shapes before rendering history.
    state["log_lines"] = [safe for line in state.get("log_lines", [])[-800:]
                          if (safe := public_page_status_line(line))]

    # log_q: thread-safe queue, her zaman hazir
    import queue as _q_mod
    if "log_q" not in state or state["log_q"] is None:
        state["log_q"] = _q_mod.Queue()

    # FIX55: _lq daha önce SADECE do_start içinde tanımlıydı — ama _proc_done_watcher
    # da (SIRADAKI akışı + [RAPORLAR] kopyalama mesajları) _lq çağırıyordu → NameError:
    # hem "raporlar kopyalandı" bildirimi kayboluyordu hem timer hata basıyordu.
    def _lq(msg):
        _q = state.get("log_q")
        if _q:
            _q.put(msg)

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
                        if state.get("log_q"): state["log_q"].put("[KLASÖR] Klasör seçildi (yol gizli)")
                        ui.notify("Klasör seçildi (yol gizli)", type="positive")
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
                            state["log_q"].put(f"[DOSYA] {len(p)} dosya seçildi (adlar gizli)")
                        ui.notify(f"{len(p)} dosya seçildi", type="positive")
                nbtn("📁 KLASÖR", click=pick_folder_t)
                nbtn("📄 DOSYA / VIDEO", click=pick_file_t, variant="ghost")

        # ── 2. AYARLAR (2-sütun) ─────────────────────────────────────────────────
        _purple = C["PURPLE"]; _green = C["GREEN"]; _yellow = C["YELLOW"]
        _panel = C["PANEL"]; _muted = C["MUTED"]

        # ── API SAĞLAYICI SEÇİMİ ─────────────────────────────────────────────────
        _purple = C["PURPLE"]; _green = C["GREEN"]; _yellow = C["YELLOW"]
        _panel = C["PANEL"]; _muted = C["MUTED"]
        _ag_magenta = "#d946ef"
        _or_blue    = "#3b82f6"
        _gg_blue    = "#4285f4"
        _oa_green   = "#10b981"
        _ol_orange  = "#f59e0b"

        PROVIDER_UI = [
            {"id": "openrouter",      "icon": "🌐", "label": "OpenRouter",     "color": _or_blue,   "desc": "Ücretsiz / ücretli keyler"},
            {"id": "antigravity",     "icon": "⚡", "label": "Antigravity",    "color": _ag_magenta, "desc": "Yerel proxy · canlı katalog"},
            {"id": "google",          "icon": "🔷", "label": "Google Gemini",  "color": _gg_blue,   "desc": "AI Studio (Gemini API)"},
            {"id": "openai_compatible","icon": "🧩", "label": "OpenAI Uyumlu", "color": _oa_green,  "desc": "Özel endpoint / tüm API'ler"},
            {"id": "ollama",          "icon": "🦙", "label": "Ollama",         "color": _ol_orange, "desc": "Yerel modeller"},
        ]

        # Eski, öneksiz AG seçimlerini de tanı; yeni seçimler prefix ile saklanır.
        _saved_provider = provider_for_model(prefs.get("ai_model", ""), load_trans_cfg())
        _active_prov = [_saved_provider if _saved_provider in PROVIDERS
                        else prefs.get("ai_provider", "openrouter")]
        if _active_prov[0] not in PROVIDERS:
            _active_prov[0] = "openrouter"
        # Kataloglar sadece bu sayfada ve kısa süreli bellekte tutulur.
        _catalogs = {p: () for p in PROVIDERS}
        _catalog_scope = {}
        _catalog_checked_at = {}
        _catalog_loading = {}  # provider -> asyncio.Event
        _catalog_invalid = set()
        _catalog_errors = {}

        def _prov_card_style(pid, active):
            meta = next((x for x in PROVIDER_UI if x["id"] == pid), PROVIDER_UI[0])
            col = meta["color"]
            if pid == active:
                return (f"flex:1;min-width:120px;padding:10px 8px;border-radius:10px;cursor:pointer;"
                        f"background:linear-gradient(135deg,{col}22,{col}44);"
                        f"border:2px solid {col};text-align:center;transition:all 0.2s")
            return (f"flex:1;min-width:120px;padding:10px 8px;border-radius:10px;cursor:pointer;"
                    f"background:rgba(0,0,0,0.25);border:2px solid rgba(255,255,255,0.08);"
                    f"text-align:center;transition:all 0.2s;opacity:0.62")

        _prov_cards = {}   # pid -> ui.html
        _prov_badge = [None]
        _config_panels = {}  # pid -> container

        def _render_provider_cards(active):
            for pid, card in _prov_cards.items():
                meta = next((x for x in PROVIDER_UI if x["id"] == pid), None)
                if not meta:
                    continue
                col = meta["color"] if pid == active else "#6b7280"
                desc_col = "#9ca3af"
                card.set_content(
                    f'<div style="{_prov_card_style(pid, active)}">'
                    f'<div style="font-size:16px;margin-bottom:2px">{meta["icon"]}</div>'
                    f'<div style="font-size:11px;font-weight:800;color:{col};letter-spacing:0.4px">{meta["label"]}</div>'
                    f'<div style="font-size:9px;color:{desc_col};margin-top:1px">{meta["desc"]}</div>'
                    f'</div>'
                )
            if _prov_badge[0] is not None:
                meta = next((x for x in PROVIDER_UI if x["id"] == active), PROVIDER_UI[0])
                _prov_badge[0].set_content(
                    f'<span style="font-size:10px;color:{meta["color"]};font-weight:700">'
                    f'{meta["icon"]} Aktif sağlayıcı: {meta["label"]}</span>'
                )
            # Keep every provider's configuration visible. Selecting a provider
            # changes the active model route only; it must never hide settings
            # for the other services.

        with ui.element("div").classes("card").style("padding:12px 16px;margin-bottom:2px"):
            ui.html('<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;'
                    'color:#e2e8f0;margin-bottom:10px">🔌 ÇEVİRİ SAĞLAYICISI / AI API</div>')
            with ui.element("div").style("display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px"):
                for meta in PROVIDER_UI:
                    _prov_cards[meta["id"]] = ui.html("")

            _prov_badge[0] = ui.html("")
            _render_provider_cards(_active_prov[0])

            _render_ag_chips = lambda: None  # forward ref; real one defined below

            def _show_catalog(provider):
                """Render verified IDs and reachability from ONE catalog GET."""
                if provider == "antigravity":
                    checked = provider in _catalog_scope
                    loading = provider in _catalog_loading
                    color = "#9ca3af" if loading else "#10b981" if checked else "#ef4444"
                    status_text = ("Model kataloğu kontrol ediliyor…" if loading else
                                   "Kataloğa erişildi; sohbet yetkisi doğrulanmadı" if checked else
                                   "Model kataloğu erişilemiyor — proxy/key kontrol edin")
                    try:
                        _ag_status_dot[0].set_content(
                            f'<span style="width:9px;height:9px;border-radius:50%;'
                            f'background:{color};display:inline-block"></span>')
                        _ag_status_lbl[0].set_text(status_text)
                        _ag_status_lbl[0].style(f"font-size:10px;color:{color};font-weight:600")
                    except Exception:
                        pass
                if provider != _active_prov[0]:
                    return
                choices = _catalogs.get(provider, ())
                # Show human-friendly labels but keep actual prefixed IDs as values.
                opts = {m: display_model_name(m) for m in choices}
                model_sel.options = opts
                chosen = preferred_model(provider, choices, prefs, load_trans_cfg())
                model_sel.set_value(chosen)
                if choices:
                    model_sel.props(remove="disable")
                else:
                    model_sel.props("disable")
                model_sel.update()
                if provider in _catalog_loading:
                    model_status.set_text("Model kataloğu yükleniyor…")
                    return
                if provider in _catalog_errors:
                    model_status.set_text(_catalog_errors[provider] + " — Yenile ile tekrar deneyin.")
                elif not choices:
                    if provider == "openai_compatible":
                        model_status.set_text("Model listesi boş. Aşağıdan model adını elle girip 'Modeli Kullan' diyebilirsiniz.")
                    elif provider == "google":
                        model_status.set_text("Model listesi boş. Google API key girin veya model adını elle yazın.")
                    elif provider == "ollama":
                        model_status.set_text("Ollama modeli bulunamadı. Ollama çalışıyor mu? (localhost:11434)")
                    else:
                        model_status.set_text("Bu sağlayıcıda kullanılabilir metin/sohbet modeli yok.")
                elif _catalog_scope.get(provider) == "public":
                    model_status.set_text(f"Genel katalog: {len(choices)} model. Hesap erişimi için API key gerekebilir.")
                elif _catalog_scope.get(provider) == "manual":
                    model_status.set_text(f"Manuel model ayarı aktif ({len(choices)}).")
                else:
                    label = PROVIDER_LABELS.get(provider, provider)
                    model_status.set_text(f"{label}: {len(choices)} güncel metin/sohbet modeli.")
                remember_model(prefs, provider, chosen, load_trans_cfg())
                save_prefs(prefs)
                _render_ag_chips()

            async def _refresh_catalog(provider, *, force=False):
                import time as _time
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
                        and _time.monotonic() - _catalog_checked_at[provider] < 120):
                    _show_catalog(provider)
                    return
                finished = asyncio.Event()
                _catalog_loading[provider] = finished
                if provider == _active_prov[0]:
                    remember_model(prefs, provider, None, load_trans_cfg())
                    save_prefs(prefs)  # Do not leave an unverified model active during refresh.
                _catalogs[provider] = ()
                _catalog_checked_at.pop(provider, None)
                _catalog_scope.pop(provider, None)
                _catalog_errors.pop(provider, None)
                _show_catalog(provider)
                try:
                    catalog = await asyncio.to_thread(fetch_catalog, provider, load_trans_cfg(), API_FILE)
                    if provider not in _catalog_invalid:
                        _catalogs[provider] = catalog.models
                        _catalog_scope[provider] = catalog.scope
                        _catalog_checked_at[provider] = _time.monotonic()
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

            def _apply_provider_mode(provider):
                # Switching providers must not overwrite the user's pacing
                # preferences or imply that an OpenRouter RPM caps the AG proxy.
                prefs["simple_mode"] = provider != "antigravity"
                save_prefs(prefs)

            async def _switch_provider(provider):
                _active_prov[0] = provider
                _render_provider_cards(provider)
                remember_model(prefs, provider, None, load_trans_cfg())
                save_prefs(prefs)
                await _refresh_catalog(provider)
                if _active_prov[0] != provider:
                    return
                if model_sel.value:
                    _apply_provider_mode(provider)
                    label = PROVIDER_LABELS.get(provider, provider)
                    ui.notify(f"{label} aktif", type="positive", timeout=2500)
                else:
                    ui.notify("Model listesi boş/erişilemiyor; ayarları kontrol edip yenileyin.",
                              type="warning", timeout=4000)

            # wire clicks
            for _meta in PROVIDER_UI:
                _pid = _meta["id"]
                async def _mk_click(e=None, p=_pid):
                    await _switch_provider(p)
                _prov_cards[_pid].on("click", _mk_click)

        # ── Sağlayıcıya özel ayar panelleri ─────────────────────────────────────
        # OpenRouter
        with ui.element("div").classes("card").style("padding:12px 16px") as _p_or:
            _config_panels["openrouter"] = _p_or
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_or_blue}">🌐 OpenRouter</div>')
            ui.label("OpenRouter modelleri için api_keys.txt içine sk-or-... anahtarlarınızı ekleyin (API Anahtarları sayfasından)."
                     ).style(f"font-size:11px;color:{_muted};line-height:1.5")

        # Antigravity
        with ui.element("div").classes("card").style(
            f"padding:14px 18px;border:1px solid {_ag_magenta}44;"
            f"background:linear-gradient(135deg,rgba(217,70,239,0.08),rgba(0,0,0,0.3));"
            "position:relative;overflow:hidden") as _p_ag:
            _config_panels["antigravity"] = _p_ag
            _ag_status_dot  = [None]
            _ag_status_lbl  = [None]

            with ui.element("div").style("display:flex;align-items:center;gap:10px;margin-bottom:12px"):
                ui.html(
                    f'<span style="font-size:16px">⚡</span>'
                    f'<span style="font-size:11px;font-weight:800;letter-spacing:1.5px;color:{_ag_magenta}">'
                    f'ANTIGRAVITY TOOLS</span>'
                )
                _ag_status_dot[0] = ui.html(
                    '<span style="width:9px;height:9px;border-radius:50%;'
                    'background:#6b7280;display:inline-block;margin-left:4px"></span>'
                )
                _ag_status_lbl[0] = ui.label("Kontrol ediliyor...").style(
                    "font-size:10px;color:#9ca3af;font-weight:600"
                )

            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px"):
                with ui.element("div"):
                    ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:4px;letter-spacing:1px">🌐 API URL</div>')
                    from ng_config import load_trans_cfg as _ltc_ag, save_trans_cfg as _stc_ag
                    _ag_cur_url = _ltc_ag().get("antigravity_url", "http://localhost:8045/v1/chat/completions")
                    ag_url_inp = ui.input(value=_ag_cur_url).style(
                        f"width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;"
                        f"border:1px solid {_ag_magenta}44;border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace"
                    )
                    async def on_ag_url_change(e=None):
                        v = ag_url_inp.value.strip()
                        if v:
                            _cfg = _ltc_ag(); _cfg["antigravity_url"] = v; _stc_ag(_cfg)
                            await _refresh_catalog("antigravity", force=True)
                    ag_url_inp.on("blur", on_ag_url_change)

                with ui.element("div"):
                    ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:4px;letter-spacing:1px">🔑 API KEY</div>')
                    ag_key_inp = ui.input(
                        value="", password=True,
                        placeholder="Yeni key girin (mevcut değer gösterilmez)"
                    ).style(
                        f"width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;"
                        f"border:1px solid {_ag_magenta}44;border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace"
                    )
                    async def on_ag_key_change(e=None):
                        v = ag_key_inp.value.strip()
                        if v:
                            _cfg = _ltc_ag(); _cfg["antigravity_api_key"] = v; _stc_ag(_cfg)
                            ag_key_inp.set_value("")
                            await _refresh_catalog("antigravity", force=True)
                    ag_key_inp.on("blur", on_ag_key_change)
                    async def clear_ag_key():
                        _cfg = _ltc_ag(); _cfg["antigravity_api_key"] = ""; _stc_ag(_cfg)
                        ag_key_inp.set_value("")
                        await _refresh_catalog("antigravity", force=True)
                    nbtn("Key'i kaldır", click=clear_ag_key, variant="ghost", size="sm")

            ui.html(f'<div style="font-size:9px;font-weight:700;color:{_ag_magenta};margin-bottom:6px;letter-spacing:1px">🤖 AG MODEL HIZLI SEÇ</div>')
            ag_chip_box = ui.element("div").style("display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px")

            async def _select_ag_chip(model_id):
                if _active_prov[0] != "antigravity":
                    await _switch_provider("antigravity")
                if _active_prov[0] != "antigravity":
                    return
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
                models_ag = _catalogs.get("antigravity", ())
                with ag_chip_box:
                    if not models_ag:
                        ui.label("AG proxy modeli yok — proxy'yi açıp listeyi yenileyin.").style(
                            f"font-size:10px;color:{_muted}")
                        return
                    quick = list(models_ag[:12])
                    current = model_sel.value if 'model_sel' in locals() or 'model_sel' in globals() else None
                    try:
                        current = model_sel.value
                    except Exception:
                        current = None
                    if current in models_ag and current not in quick:
                        quick[-1] = current
                    for mid in quick:
                        selected = (_active_prov[0] == "antigravity" and current == mid)
                        style = (f"padding:5px 10px;border-radius:99px;font-size:11px;font-weight:600;"
                                 f"cursor:pointer;border:1px solid {_ag_magenta};"
                                 + (f"background:{_ag_magenta};color:#fff;" if selected
                                    else f"background:rgba(217,70,239,0.15);color:{_ag_magenta};"))
                        chip = ui.html(f'<div style="{style}">{html.escape(display_model_name(mid))}</div>')
                        async def on_chip_click(e, model_id=mid):
                            await _select_ag_chip(model_id)
                        chip.on("click", on_chip_click)
                    if len(models_ag) > len(quick):
                        ui.label(f"+{len(models_ag) - len(quick)} model üstteki listede").style(
                            f"font-size:10px;color:{_muted}")

            # _render_ag_chips() will be called after model_sel is created / by timer.
            ui.html(
                f'<div style="background:rgba(217,70,239,0.08);border:1px solid {_ag_magenta}33;'
                f'border-radius:8px;padding:8px 12px;font-size:10px;color:#d1d5db;line-height:1.7">'
                f'<b style="color:{_ag_magenta}">Sağlayıcı kuralları ve kota:</b> '
                f'Yalnızca kullanmaya yetkili olduğunuz, doğrulanmış hesabı ve modeli kullanın. '
                f'Proxy kataloğunun açılması, sohbet erişiminin onaylandığı anlamına gelmez. '
                f'401/403 erişim, 404 model/yol veya 429 kota yanıtında bu işlem durur. '
                f'Sağlayıcının doğrulama, şartlar ve Retry-After yönergelerini izleyin. '
                f'Yerel batch gecikmesi veya KeyManager RPM ayarı AG/Google kotası garantisi değildir.'
                f'</div>'
            )
            with ui.element("div").style("display:flex;justify-content:flex-end;align-items:center;margin-top:8px"):
                async def _refresh_ag():
                    await _refresh_catalog("antigravity", force=True)
                nbtn("🔄 Kataloğu Yenile", click=_refresh_ag, variant="ghost", size="sm")

        # Google Gemini
        with ui.element("div").classes("card").style("padding:12px 16px") as _p_gg:
            _config_panels["google"] = _p_gg
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_gg_blue}">🔷 Google Gemini (AI Studio)</div>')
            ui.label("Google AI Studio API anahtarınızı (AIza...) girin. Key ayrıca api_keys.txt içine de yazılabilir.").style(
                f"font-size:11px;color:{_muted};line-height:1.5;margin-bottom:8px")
            from ng_config import load_trans_cfg as _ltc_gg, save_trans_cfg as _stc_gg
            _gg_cfg = _ltc_gg()
            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:10px"):
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#93c5fd;margin-bottom:4px;letter-spacing:1px">🔑 GOOGLE API KEY</div>')
                    gg_key_inp = ui.input(value="", password=True,
                                          placeholder="AIza... (mevcut değer gösterilmez)").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(66,133,244,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_gg_key_change(e=None):
                        v = gg_key_inp.value.strip()
                        if v:
                            _cfg = _ltc_gg(); _cfg["google_api_key"] = v; _stc_gg(_cfg)
                            gg_key_inp.set_value("")
                            await _refresh_catalog("google", force=True)
                    gg_key_inp.on("blur", on_gg_key_change)
                    async def clear_gg_key():
                        _cfg = _ltc_gg(); _cfg["google_api_key"] = ""; _stc_gg(_cfg)
                        gg_key_inp.set_value("")
                        await _refresh_catalog("google", force=True)
                    nbtn("Key'i kaldır", click=clear_gg_key, variant="ghost", size="sm")
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#93c5fd;margin-bottom:4px;letter-spacing:1px">🤖 MODEL (manuel / katalog)</div>')
                    gg_model_inp = ui.input(value=_gg_cfg.get("google_model", "gemini-2.0-flash"),
                                            placeholder="örn. gemini-2.0-flash").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(66,133,244,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_gg_model_change(e=None):
                        v = gg_model_inp.value.strip()
                        _cfg = _ltc_gg(); _cfg["google_model"] = v; _stc_gg(_cfg)
                        if v and _active_prov[0] == "google":
                            mid = "GAI:" + v
                            if mid not in _catalogs.get("google", ()):
                                _catalogs["google"] = tuple(list(_catalogs.get("google", ())) + [mid])
                            remember_model(prefs, "google", mid)
                            save_prefs(prefs)
                            _show_catalog("google")
                    gg_model_inp.on("blur", on_gg_model_change)

        # OpenAI Uyumlu (Özel endpoint)
        with ui.element("div").classes("card").style("padding:12px 16px") as _p_oai:
            _config_panels["openai_compatible"] = _p_oai
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_oa_green}">🧩 OpenAI Uyumlu Sağlayıcı (Tüm API\'ler)</div>')
            ui.label("OpenAI, DeepSeek, Groq, Mistral, xAI, Together, Fireworks, Perplexity, Qwen, Kimi, LM Studio vb. "
                     "tüm OpenAI-uyumlu API'ler için kullanın. Preset seçin veya özel URL girin.").style(
                f"font-size:11px;color:{_muted};line-height:1.5;margin-bottom:8px")
            from ng_config import load_trans_cfg as _ltc_oai, save_trans_cfg as _stc_oai
            _oai_cfg = _ltc_oai()
            _preset_opts = {p["id"]: p["label"] for p in OPENAI_COMPAT_PRESETS}
            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:10px"):
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#6ee7b7;margin-bottom:4px;letter-spacing:1px">📦 HAZIR SAĞLAYICI (PRESET)</div>')
                    oai_preset_sel = ui.select(
                        options=_preset_opts,
                        value=_oai_cfg.get("custom_provider_preset", "custom"),
                    ).style("width:100%")
                    def on_oai_preset_change(e=None):
                        pid = oai_preset_sel.value or "custom"
                        preset = next((p for p in OPENAI_COMPAT_PRESETS if p["id"] == pid), None)
                        _cfg = _ltc_oai(); _cfg["custom_provider_preset"] = pid
                        if preset:
                            _cfg["custom_provider_name"] = preset["label"]
                            # Preset seçilince URL/model'i preset değerleriyle doldur (kullanıcı sonra değiştirebilir)
                            if preset["base_url"]:
                                _cfg["custom_api_url"] = preset["base_url"]
                                oai_url_inp.set_value(preset["base_url"])
                            if preset["model"]:
                                _cfg["custom_model"] = preset["model"]
                                oai_model_inp.set_value(preset["model"])
                        _stc_oai(_cfg)
                        asyncio.create_task(_refresh_catalog("openai_compatible", force=True))
                    oai_preset_sel.on("update:model-value", on_oai_preset_change)
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#6ee7b7;margin-bottom:4px;letter-spacing:1px">🌐 BASE URL</div>')
                    oai_url_inp = ui.input(value=_oai_cfg.get("custom_api_url", ""),
                                           placeholder="https://api.openai.com/v1").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(16,185,129,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_oai_url_change(e=None):
                        v = oai_url_inp.value.strip()
                        _cfg = _ltc_oai(); _cfg["custom_api_url"] = v; _stc_oai(_cfg)
                        await _refresh_catalog("openai_compatible", force=True)
                    oai_url_inp.on("blur", on_oai_url_change)
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#6ee7b7;margin-bottom:4px;letter-spacing:1px">🔑 API KEY</div>')
                    oai_key_inp = ui.input(value="", password=True,
                                           placeholder="API key (mevcut değer gösterilmez)").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(16,185,129,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_oai_key_change(e=None):
                        v = oai_key_inp.value.strip()
                        if v:
                            _cfg = _ltc_oai(); _cfg["custom_api_key"] = v; _stc_oai(_cfg)
                            oai_key_inp.set_value("")
                            await _refresh_catalog("openai_compatible", force=True)
                    oai_key_inp.on("blur", on_oai_key_change)
                    async def clear_oai_key():
                        _cfg = _ltc_oai(); _cfg["custom_api_key"] = ""; _stc_oai(_cfg)
                        oai_key_inp.set_value("")
                        await _refresh_catalog("openai_compatible", force=True)
                    nbtn("Key'i kaldır", click=clear_oai_key, variant="ghost", size="sm")
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#6ee7b7;margin-bottom:4px;letter-spacing:1px">🤖 MODEL ADI (manuel)</div>')
                    oai_model_inp = ui.input(value=_oai_cfg.get("custom_model", ""),
                                             placeholder="örn. gpt-4o-mini / deepseek-chat").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(16,185,129,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_oai_model_set(e=None):
                        v = oai_model_inp.value.strip()
                        _cfg = _ltc_oai(); _cfg["custom_model"] = v; _stc_oai(_cfg)
                        if v:
                            mid = "OAI:" + v
                            if mid not in _catalogs.get("openai_compatible", ()):
                                _catalogs["openai_compatible"] = tuple(list(_catalogs.get("openai_compatible", ())) + [mid])
                            remember_model(prefs, "openai_compatible", mid)
                            save_prefs(prefs)
                            _show_catalog("openai_compatible")
                    oai_model_inp.on("blur", on_oai_model_set)
                    nbtn("Modeli Kullan", click=on_oai_model_set, variant="ghost", size="sm")

            ui.html(
                f'<div style="margin-top:8px;font-size:10px;color:{_muted};line-height:1.6">'
                f'<b>Desteklenenler (OpenAI uyumlu):</b> OpenAI, Anthropic, Gemini (OpenAI endpoint), DeepSeek, Groq, Mistral, xAI, '
                f'Together, Fireworks, Perplexity, DeepInfra, Cerebras, SambaNova, Qwen/DashScope, Z.AI, Moonshot/Kimi, '
                f'01.AI, SiliconFlow, Novita, Hyperbolic, LM Studio, vLLM/LocalAI ve <code>/v1/chat/completions</code> uyumlu tüm endpointler.'
                f'</div>'
            )

        # Ollama
        with ui.element("div").classes("card").style("padding:12px 16px") as _p_ol:
            _config_panels["ollama"] = _p_ol
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_ol_orange}">🦙 Ollama (Yerel)</div>')
            ui.label("Yerel Ollama sunucunuzdaki modelleri kullanır. Ollama çalışıyorsa modeller otomatik listelenir.").style(
                f"font-size:11px;color:{_muted};line-height:1.5;margin-bottom:8px")
            from ng_config import load_trans_cfg as _ltc_ol, save_trans_cfg as _stc_ol
            _ol_cfg = _ltc_ol()
            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:10px"):
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#fcd34d;margin-bottom:4px;letter-spacing:1px">🌐 OLLAMA URL</div>')
                    ol_url_inp = ui.input(value=_ol_cfg.get("ollama_url", "http://localhost:11434"),
                                          placeholder="http://localhost:11434").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(245,158,11,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_ol_url_change(e=None):
                        v = ol_url_inp.value.strip()
                        _cfg = _ltc_ol(); _cfg["ollama_url"] = v; _stc_ol(_cfg)
                        await _refresh_catalog("ollama", force=True)
                    ol_url_inp.on("blur", on_ol_url_change)
                with ui.element("div"):
                    ui.html('<div style="font-size:9px;font-weight:700;color:#fcd34d;margin-bottom:4px;letter-spacing:1px">🤖 MODEL (manuel)</div>')
                    ol_model_inp = ui.input(value=_ol_cfg.get("ollama_model", ""),
                                            placeholder="örn. llama3.2, qwen2.5:7b").style(
                        "width:100%;background:rgba(0,0,0,0.4);color:#e2e8f0;border:1px solid rgba(245,158,11,0.35);"
                        "border-radius:8px;padding:6px 10px;font-size:11px;font-family:monospace")
                    async def on_ol_model_set(e=None):
                        v = ol_model_inp.value.strip()
                        _cfg = _ltc_ol(); _cfg["ollama_model"] = v; _stc_ol(_cfg)
                        if v:
                            mid = "OL:" + v
                            if mid not in _catalogs.get("ollama", ()):
                                _catalogs["ollama"] = tuple(list(_catalogs.get("ollama", ())) + [mid])
                            remember_model(prefs, "ollama", mid)
                            save_prefs(prefs)
                            _show_catalog("ollama")
                    ol_model_inp.on("blur", on_ol_model_set)

        # İlk görünürlük
        _render_provider_cards(_active_prov[0])

        # Çeviri modelinden bağımsız, AG hazırlığı için açık bir opt-in.
        with ui.element("div").classes("card").style("padding:12px 16px"):
            ui.html(f'<div style="font-size:11px;font-weight:700;color:{_or_blue}">'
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
                    model_sel = ui.select(options={}, value=None, label="", with_input=True).style("width:100%")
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
                        options = _catalogs.get(provider, ())
                        # with dict options NiceGUI may emit the key as value
                        # A queued event from the previous provider can carry a
                        # stale display label even when its numeric value happens
                        # to be valid in the new provider's catalog. Trust the
                        # label in that case, and restore the provider's saved
                        # choice when it cannot be resolved.
                        label_matches_value = (
                            label is None
                            or label == value
                            or (isinstance(options, dict) and options.get(value) == label)
                        )
                        if value not in options or not label_matches_value:
                            match = next((mid for mid in options
                                          if display_model_name(mid) == label or mid == label), None)
                            if match:
                                model_sel.set_value(match)
                                value = match
                            else:
                                if value is not None or label is not None:
                                    model_sel.set_value(preferred_model(
                                        provider, options, prefs, load_trans_cfg()))
                                return  # Includes programmatic clears and stale client events.
                        if value not in options:
                            if value is not None:
                                model_sel.set_value(preferred_model(
                                    provider, options, prefs, load_trans_cfg()))
                            return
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
                        # 12 destekli dil — lang_registry'den gelir (sözlükler + dedektör hazır)
                        try:
                            from lang_registry import gui_options_en, resolve_code as _rlc
                            _SRC_LANGS = list(gui_options_en(for_target=False).values())
                            _TGT_LANGS = list(gui_options_en(for_target=True).values())
                        except Exception:
                            _SRC_LANGS = ["English","Japanese","Korean","Chinese","Turkish","German","French","Spanish","Portuguese","Italian","Russian","Arabic"]
                            _TGT_LANGS = ["Turkish","English","German","French","Spanish","Portuguese","Italian","Russian","Arabic","Japanese","Korean","Chinese"]
                            def _rlc(v, d="tr"): return d
                        _src_val = prefs.get("source_lang","English")
                        _tgt_val = prefs.get("target_lang","Turkish")
                        if _src_val not in _SRC_LANGS: _src_val = "English"
                        if _tgt_val not in _TGT_LANGS: _tgt_val = "Turkish"
                        src_sel = ui.select(_SRC_LANGS, value=_src_val, label="Kaynak").style("width:100%")
                        ui.html('<div style="text-align:center;color:#555;padding-top:14px;font-size:14px">→</div>')
                        tgt_sel = ui.select(_TGT_LANGS, value=_tgt_val, label="Hedef").style("width:100%")
                    def on_src_change(e):
                        from ng_config import save_prefs as _sp
                        v = e.args if isinstance(e.args, str) else src_sel.value
                        if v: prefs["source_lang"] = v; _sp(prefs)
                    def on_tgt_change(e):
                        from ng_config import save_prefs as _sp
                        v = e.args if isinstance(e.args, str) else tgt_sel.value
                        if not v: return
                        prefs["target_lang"] = v
                        prefs["target_language_code"] = _rlc(v, "tr")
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
                            '<span title="Yalnızca çok parçalı çeviri batch isteklerinden önceki yerel bekleme. '
                            'Tek satır, MediaID, QA ve diğer işlemleri ya da sağlayıcı kotasını sınırlamaz." '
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
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:#ef4444">🔴 YEREL KEYMANAGER HEDEFİ (RPM)</span>')
                        rpm_lbl = ui.label(str(prefs.get("account_rpm_limit", 20))).style("font-size:13px;font-weight:800;color:#ef4444")
                    rpm_sl = ui.slider(min=1, max=200, step=1, value=prefs.get("account_rpm_limit", 20)).style("width:100%")
                    def on_rpm_change(e):
                        from ng_config import save_prefs as _sp
                        v = int(e.args); rpm_lbl.set_text(str(v))
                        prefs["account_rpm_limit"] = v; _sp(prefs)
                    rpm_sl.on("update:model-value", on_rpm_change)
                    ui.html('<span style="font-size:9px;color:#888;margin-top:2px;display:block">Yalnızca NEXUS KeyManager doğrudan API istekleri; AG proxy/hesapları için geçerli değil. Sağlayıcı kotası garantisi vermez.</span>')

        async def _load_initial_catalogs():
            # Merely viewing an AG-only setup must not query OpenRouter.
            if _active_prov[0] == "antigravity":
                await _refresh_catalog("antigravity")
            elif _active_prov[0] == "openrouter":
                await asyncio.gather(_refresh_catalog("openrouter"),
                                     _refresh_catalog("antigravity"))
            else:
                # Load active provider; also warm AG in background (it was common before)
                await _refresh_catalog(_active_prov[0])

        ui.timer(0.1, _load_initial_catalogs, once=True)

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
                    ("smart_merge",              "🔀 Akıllı Birleştir",       True),
                    ("use_song_lyrics_pass",     "🎵 Şarkı Geçişi",            True),
                    ("translate_song_lyrics",    "🎶 Şarkı Çevir",             True),
                    ("use_style_suffix_detection","🏷 Stil Soneki Tespiti",  True),
                    ("translate",                "🔤 Çeviriyi Etkinleştir",     True),
                    ("hentai_glossary",          "🔞 Yetişkin Sözlük",        True),
                    ("force_no_style",           "📹 Sadece İçerik Analizi",    False),
                    ("ignore_song_style_for_romaji", "🎵 Romaji Stil Yoksay", False),
                    # ── QA / Güvenlik seçenekleri (çeviri sonrası + hata yönetimi) ──
                    ("qa_rescue_pass",           "🩺 QA Kurtarma Geçişi",     True),
                    ("qa_rescue_signs",          "✍️ QA İmza Kurtarma",        True),
                    ("fail_safe_translation",    "🛑 Fail-Safe (Batch Durdur)", False),
                    ("hstream_mode",             "📥 HStream Hız Modu",       False),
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
                        mbb_lbl = ui.label(str(prefs.get("max_byte_batch", 1500))).style(
                            f"font-size:12px;font-weight:800;color:{_purple}")
                    mbb_sl = ui.slider(min=500, max=6000, step=500, value=prefs.get("max_byte_batch", 1500)).style("width:200px")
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
                        # FIX2: çift-yaz — pipeline/runtime load_config'tan tcfg okur;
                        # settings alanıyla aynı mağaza (batch_size kalıbı).
                        try:
                            from ng_config import load_trans_cfg as _l6, save_trans_cfg as _s6
                            _tc6 = _l6(); _tc6["max_retries"] = v; _s6(_tc6)
                        except Exception:
                            pass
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

        # ── 3b2. MEDYA BAĞLAMI (Manuel) — başlık/sezon/bölüm sabitleme ─────────
        # Kod tarafında okunan ama GUI'den girilemeyen bağlam anahtarları:
        # series_title, season, episode (+ season_number/episode_number rapor için).
        # "Sabitle" derseniz otomatik tespit (TMDB/bağlam) bu alanlara dokunmaz.
        with ui.element("div").classes("card").style("padding:12px 16px"):
            ui.html(f'<div style="font-size:10px;font-weight:700;letter-spacing:1.2px;color:{C["CYAN"]};margin-bottom:8px">🎬 MEDYA BAĞLAMI (Manuel)</div>')
            with ui.element("div").style("display:grid;grid-template-columns:1.6fr 0.7fr 0.7fr 1.3fr 0.9fr auto;gap:10px;align-items:end"):
                def _ctx_field(label, key, placeholder, width="100%"):
                    with ui.element("div").style("display:flex;flex-direction:column;gap:4px"):
                        ui.html(f'<span style="font-size:10px;font-weight:700;color:{C["MUTED"]}">{label}</span>')
                        _cur = prefs.get(key) or ""
                        inp = ui.input(value=str(_cur) if _cur != "" else "",
                                       placeholder=placeholder).style(f"width:{width}")
                    return inp
                mb_title  = _ctx_field("BAŞLIK (Seri/Anime)", "series_title", "örn. Fullmetal Alchemist")
                mb_season = _ctx_field("SEZON", "season", "1")
                mb_ep     = _ctx_field("BÖLÜM", "episode", "5")
                mb_stl    = _ctx_field("SEZON ADI", "season_title", "örn. Sezon 2 / Final")
                _saved_manual_type = prefs.get("manual_media_type", "unknown")
                if _saved_manual_type not in ("unknown", "anime", "series", "movie"):
                    _saved_manual_type = "unknown"
                mb_type   = ui.select(
                    options={"unknown": "Otomatik", "anime": "Anime", "series": "Dizi", "movie": "Film"},
                    value=_saved_manual_type, label="TÜR",
                ).style("min-width:120px")
                with ui.element("div").style("display:flex;gap:6px;padding-bottom:2px"):
                    def _save_ctx():
                        from ng_config import save_prefs as _spc
                        _t = (mb_title.value or "").strip()[:200]
                        _numbers = []
                        for _inp, _label, _max_value in ((mb_season, "Sezon", 99),
                                                         (mb_ep, "Bölüm", 9999)):
                            _raw = (_inp.value or "").strip()
                            if not _raw:
                                _numbers.append(None)
                                continue
                            try:
                                _num = int(_raw)
                            except (TypeError, ValueError):
                                ui.notify(f"{_label} tam sayı olmalı.", type="negative")
                                return
                            if _num < 1 or _num > _max_value:
                                ui.notify(f"{_label} 1–{_max_value} arasında olmalı.", type="negative")
                                return
                            _numbers.append(_num)
                        for _number, _keys in zip(_numbers, (("season", "season_number"),
                                                              ("episode", "episode_number"))):
                            for _key in _keys:
                                if _number is None:
                                    prefs.pop(_key, None)
                                else:
                                    prefs[_key] = _number
                        # FIX5: sezon adı (rapor/glossary Katman 0 başlığı)
                        _stlv = (mb_stl.value or "").strip()[:120]
                        if _stlv:
                            prefs["season_title"] = _stlv
                        else:
                            prefs.pop("season_title", None)
                        if _t:
                            prefs["series_title"] = _t
                            prefs["media_title"] = _t
                        else:
                            prefs.pop("series_title", None)
                            prefs.pop("media_title", None)
                        # Tür seçimi manuel aramayı daraltır; başlık/numara girilmediyse tek başına sabitlemez.
                        _manual_type = mb_type.value if mb_type.value in ("unknown", "anime", "series", "movie") else "unknown"
                        prefs["manual_media_type"] = _manual_type
                        # Otomatik tespit bu alanlara dokunmasın (elle sabitleme)
                        if _t or (mb_season.value or "").strip() or (mb_ep.value or "").strip() or _stlv:
                            prefs["ctx_manual"] = True
                        _spc(prefs)
                        ui.notify("Medya bağlamı kaydedildi — otomatik tespit bu alanları ezmez ✅", type="positive")
                    def _reset_ctx():
                        from ng_config import save_prefs as _spc
                        for _k in ("series_title", "season", "episode", "season_title",
                                   "season_number", "episode_number", "ctx_manual"):
                            prefs.pop(_k, None)
                        for _k in ("media_title", "media_title_alt", "media_characters",
                                   "media_type", "known_type", "media_year", "media_source",
                                   "_skip_unverified_media_enrichment"):
                            prefs.pop(_k, None)
                        prefs["manual_media_type"] = "unknown"
                        mb_title.set_value(""); mb_season.set_value(""); mb_ep.set_value(""); mb_stl.set_value(""); mb_type.set_value("unknown")
                        _spc(prefs)
                        ui.notify("Otomatik moda dönüldü — tespit yeniden etkin", type="info")
                    nbtn("📌 Sabitle", click=_save_ctx, size="sm")
                    nbtn("🤖 Otomatik", click=_reset_ctx, size="sm", variant="ghost")
            ui.html(f'<div style="font-size:10px;color:{C["MUTED"]};margin-top:6px">Otomatik tespit (TMDB/bağlam) başlığı, sezon/bölümü ve sezon adını doldurur; <b>Sabitle</b> derseniz bu değerler korunur — çeviri raporu, glossary ve bölüm bağlamı bu alanları kullanır.</div>')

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
            f'<span style="font-size:11px;font-weight:600;color:#6b7280;margin-left:4px">🖥 iş durumu — güvenli özet (ham çıktı gizli)</span>'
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
                _m = public_page_status_line(msg)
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

        def _page_log_poll():
            import json as _j
            q = state.get("log_q")
            if not q: return
            batch = []
            try:
                for _ in range(200):
                    raw = q.get_nowait()
                    line = public_page_status_line(raw)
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

                # Never show substring-matched worker output in a notification:
                # glossary titles, response text and account IDs can occur there.

        def _proc_done_watcher():
            if state.get("_proc_done"):
                state["_proc_done"] = False
                rc = state.pop("_worker_exit_code", None)
                if rc != 0:
                    # A failed worker is not a successful translation or a user stop.
                    # Check its numeric status and private journal; avoid asking
                    # users to expose a traceback or provider/account data.
                    state["_pending_paths"] = []
                    prog_lbl.set_text(f"Başarısız — kod {rc if rc is not None else '?'}")
                    start_btn.props(remove="disabled")
                    start_btn.style("opacity:1;cursor:pointer")
                    ui.notify(f"İşlem başarısız (kod {rc if rc is not None else '?'}). "
                              "Aynı koşunun Tanılama Günlüğü olaylarını ve güvenli durum satırlarını inceleyin.",
                              type="negative", timeout=7000)
                    return
                pending = state.get("_pending_paths", [])
                if pending:
                    # Sonraki dosyayı otomatik başlat
                    next_path = pending.pop(0)
                    state["_pending_paths"] = pending
                    _lq("=" * 56)
                    _lq("[SIRADAKI] Sonraki dosya başlatılıyor (ad gizli)...")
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
                                        status = public_worker_status_line(ls, "manual")
                                        if status:
                                            state["log_q"].put(status)
                            if buf:
                                ls = _ansi2.sub(b"", buf).decode("utf-8", errors="replace").strip()
                                if ls:
                                    stream2.feed(ls)
                                    status = public_worker_status_line(ls, "manual")
                                    if status:
                                        state["log_q"].put(status)
                        except Exception as ex:
                            record("worker_reader_failed", worker="manual", stage="translation",
                                   run_id=run_id, exc=ex)
                            state["log_q"].put("[READER2 ERR] İşçi günlüğü okunamadı; ayrıntılar Tanılama Günlüğü'nde.")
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
                            ui.notify(
                                f"📄 {len(_copied)} HTML rapor 'reports/' klasörüne kopyalandı",
                                type="info", timeout=5000
                            )
                    except Exception as _ce:
                        record("worker_error", level="WARNING", worker="manual", stage="reports", exc=_ce)
                        _lq("[UYARI] Rapor kopyalama hatası; ayrıntılar Tanılama Günlüğü'nde.")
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
                if prefs.get("translate", True):
                    _sel = model_sel.value
                    _prov = _active_prov[0]
                    _opts = _catalogs.get(_prov, ())
                    if (_sel not in _opts) or (prefs.get("ai_model") != _sel):
                        ui.notify("Çeviri için önce sağlayıcının güncel model listesini yükleyin / model seçin.",
                                  type="negative", timeout=4000)
                        return
                    if _prov == "openrouter" and _catalog_scope.get("openrouter") == "public":
                        ui.notify("OpenRouter için api_keys.txt dosyasına geçerli API key ekleyin.",
                                  type="negative", timeout=4000)
                        return
                    if _prov == "openai_compatible":
                        from ng_config import load_trans_cfg as _ltc_v
                        _oc = _ltc_v()
                        if not (_oc.get("custom_api_url") or "").strip():
                            ui.notify("OpenAI uyumlu sağlayıcı için Base URL girin.", type="negative", timeout=4000)
                            return
                    if _prov == "google":
                        from ng_config import load_trans_cfg as _ltc_v2
                        _gc = _ltc_v2()
                        # key can be in config or api_keys.txt
                        from model_catalog import google_api_key as _gk2
                        if not _gk2(API_FILE, _gc):
                            ui.notify("Google Gemini için API key (AIza...) girin.", type="negative", timeout=4000)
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
                    _lq(f"[BASLATILIYOR] {len(paths)} dosya işlenecek (adlar gizli)")
                else:
                    _lq("[BASLATILIYOR] Dosya/klasör işlenecek (yol gizli)")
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
                        _lq("[KLASÖR] Alt dosyalar taranacak (yol gizli)")
                    else:
                        _lq("[DOSYA] Dosya seçildi (ad gizli)")
                else:
                    # Çoklu dosya → --files modu: TEK process, TAM bağlam!
                    cmd_args = worker_command("manual", ["--files", *paths])
                    state["_pending_paths"] = []   # queue artık gerekli değil
                    _lq(f"[TOPLU ÇALIŞMA] {len(paths)} dosya — tek işçi (adlar gizli)")
                    _lq("─" * 40)

                # Worker argv can include private input paths; never echo it.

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
                                    status = public_worker_status_line(line_s, "manual")
                                    if status:
                                        state["log_q"].put(status)
                        if buf:
                            line_s = _ansi.sub(b"", buf).decode("utf-8", errors="replace").strip()
                            if line_s:
                                stream.feed(line_s)
                                status = public_worker_status_line(line_s, "manual")
                                if status:
                                    state["log_q"].put(status)
                    except Exception as ex:
                        record("worker_reader_failed", worker="manual", stage="translation",
                               run_id=run_id, exc=ex)
                        state["log_q"].put("[READER ERR] İşçi günlüğü okunamadı; ayrıntılar Tanılama Günlüğü'nde.")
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
                record("worker_error" if worker_started else "worker_launch_failed",
                       worker="manual", stage="translation", run_id=run_id, exc=_ex)
                if worker_started and state.get("proc") is not None:
                    try: state["proc"].terminate()
                    except Exception: pass
                # A subprocess launch exception can contain user paths/URLs;
                # the private journal stores only type and known app frames.
                _lq("[CRITICAL ERROR] İşçi başlatılamadı veya beklenmedik biçimde kapandı; Tanılama Günlüğü'ne bakın.")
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
            prog.set_value(0)
            # Start butonunu geri aç
            start_btn.props(remove="disabled")
            start_btn.style("opacity:1;cursor:pointer")
            ui.run_javascript("if(window.NexusSound) NexusSound.powerDown()")
            ui.notify("Durduruldu", type="info")

        def do_qa():
            import queue as _queue, threading, subprocess
            from nexus_reports import copy_qa_report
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
            for _ql in ["=" * 56, "QA KONTROL: Dosya seçildi (yol gizli)", "=" * 56]:
                log_el.push(_ql)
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
                ui.notify("QA başlatılamadı; Tanılama Günlüğü'nü inceleyin.", type="negative")
                return
            state["proc"] = proc
            state["_diagnostic_run"] = run_id; state["_diagnostic_worker"] = "qa"
            record("worker_started", worker="qa", stage="qa", run_id=run_id)
            stream = WorkerStream("qa", run_id)
            def _reader():
                try:
                    for raw in proc.stdout:
                        stream.feed(raw)
                        status = public_worker_status_line(raw, "qa")
                        if status:
                            _q.put(status)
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
                                _done_msg = ("[OK] QA bitti — rapor kaydedildi (yol gizli)" if copied
                                             else "[UYARI] QA bitti ama rapor kopyalanamadı")
                            else:
                                _done_msg = f"[HATA] QA başarısız — kod {rc}"
                            log_el.push(_done_msg)
                            state["running"] = False; state["proc"] = None
                            state["_worker_exit_code"] = rc
                            state["_proc_done"] = True
                            state["_diagnostic_run"] = None
                            if _timer[0]: _timer[0].cancel()
                            return
                        # The reader already reconstructed this from the exact
                        # QA counter shape; no raw worker text crosses to UI.
                        if item:
                            log_el.push(item)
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

        # Raw proxy logs may include account IDs, prompts and responses. Do not
        # fetch, render, poll or clear them in the browser. Use the local,
        # closed-schema Tanılama Günlüğü page for numeric failure codes.


# ── GLOSSARY sayfası ─────────────────────────────────────────────────────────
