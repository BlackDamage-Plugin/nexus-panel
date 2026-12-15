"""
pages/glossary_page.py
======================
Sözlük sayfası.
"""
import os, json, asyncio, subprocess, threading, html, hashlib, unicodedata, re
from datetime import datetime
from nicegui import ui, app
from ng_config import (
    C, SCRIPT_TRANSLATOR, SCRIPT_QA, SCRIPT_GLOSSARY,
    GLOSSARY_FILE, PREFS_FILE, PARENT_DIR, BASE_DIR,
    api_counts, load_glossary, total_terms, load_prefs, save_prefs,
    REPORTS_CENTRAL_DIR, collect_html_reports,
    worker_command, prepare_worker_env,
)
from pages.helpers import get_prefs, get_glossary, state, nbtn
from nexus_diagnostics import WorkerStream, new_run_id, record


def _dom_token(value: str) -> str:
    """An ASCII-only DOM identifier, independent of user/wiki title syntax."""
    return hashlib.sha256(value.encode('utf-8')).hexdigest()[:20]


try:
    from glossary.wiki_evidence_presenter import (
        build_evidence_card, build_glossary_feature_banner, load_evidence_card_from_cache,
    )
except Exception:  # The UI stays usable when optional cache/presenter imports fail.
    build_evidence_card = build_glossary_feature_banner = load_evidence_card_from_cache = None


def _safe_text(value):
    return str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def _search_text(value):
    text = _safe_text(value).casefold().replace("ı", "i")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


_CATEGORY_SEARCH = {
    "characters": ("characters", "karakterler", "karakter", "character"),
    "locations": ("locations", "lokasyonlar", "mekanlar", "mekan", "location"),
    "organizations": ("organizations", "organizasyon", "kurumlar"),
    "skills": ("skills", "yetenekler", "beceriler"),
    "items": ("items", "esyalar", "esya"),
    "terminology": ("terminology", "terimler", "terim"),
}


def _term_category(query):
    query = _search_text(query)
    for category, names in _CATEGORY_SEARCH.items():
        if query in {_search_text(name) for name in names}:
            return category
    return None


def _term_matches(terms, query):
    query = _search_text(query)
    if not query:
        return True
    for category, items in terms.items():
        names = (_safe_text(category), *_CATEGORY_SEARCH.get(category, ()))
        if any(query in _search_text(name) for name in names):
            return True
        if any(query in _search_text(item) for item in items):
            return True
    return False


def _safe_terms(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for category, items in value.items():
        if not isinstance(category, str) or not category.strip():
            continue
        if isinstance(items, dict):
            items = list(items.keys())
        elif isinstance(items, str):
            items = [items]
        elif not isinstance(items, (list, tuple, set)):
            continue
        clean = []
        for item in items:
            if isinstance(item, str) and item.strip() and item not in clean:
                clean.append(item)
        result[category] = clean
    return result


def _safe_glossary(value):
    if not isinstance(value, dict):
        return {}
    result = {}
    for name, data in value.items():
        if not isinstance(name, str) or not name.strip() or name == "__canonical_titles__" or not isinstance(data, dict):
            continue
        entry = dict(data)
        entry["wiki"] = _safe_text(data.get("wiki"))
        entry["fetched_at"] = _safe_text(data.get("fetched_at"))
        entry["terms"] = _safe_terms(data.get("terms"))
        result[name] = entry
    return result


def _load_glossary():
    try:
        return _safe_glossary(get_glossary())
    except Exception:
        return {}


def _series_evidence(data=None, cache_root=None):
    """Cache first, explicit verification second; malformed JSON never reaches UI as raw data."""
    data = data if isinstance(data, dict) else {}
    wiki = _safe_text(data.get("wiki_slug") or data.get("wiki"))
    if wiki == "—":
        wiki = ""
    franchise = _safe_text(data.get("franchise_key") or data.get("franchise"))
    if not franchise and wiki:
        franchise = f"wiki_{wiki.lower()}"
    verification = data.get("verification") or data.get("wiki_evidence") or data.get("evidence")
    cache = None
    if wiki and load_evidence_card_from_cache:
        try:
            cache = load_evidence_card_from_cache(wiki, franchise, cache_root=cache_root)
        except Exception:
            cache = None
    if isinstance(verification, dict) and build_evidence_card:
        try:
            franchise_data = data.get("franchise_data") if isinstance(data.get("franchise_data"), dict) else data
            explicit = build_evidence_card(verification, franchise_data)
            if explicit is not None:
                return explicit
        except Exception:
            pass
    if cache is not None:
        return cache
    if build_evidence_card:
        try:
            return build_evidence_card({}, {"wiki": wiki, "terms": data.get("terms", {})})
        except Exception:
            pass
    return {"status": "unknown", "status_tr": "Bilinmiyor", "status_en": "Unknown", "wiki_slug": wiki,
            "platform": "unknown", "badge": "H0/N0", "source": "", "rule": "", "warnings": (), "category_counts": {}}


def _evidence_dict(card):
    if isinstance(card, dict):
        return card
    try:
        data = card.to_dict()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _feature_banner(enabled, card=None):
    if build_glossary_feature_banner:
        try:
            banner = build_glossary_feature_banner(bool(enabled), active_card=card)
            if isinstance(banner, dict):
                return banner
        except Exception:
            pass
    return {"visible": not bool(enabled), "severity": "info" if not enabled else "success",
            "message": "Wiki Terim Motoru kapalı — karakter, mekan ve evren terimleri otomatik toplanmıyor." if not enabled else "Wiki Terim Motoru açık.",
            "action": {"label": "Tek tıkla aç", "set_pref": {"use_fandom_glossary": True}} if not enabled else None}


def _evidence_badge(text, kind="info"):
    ui.html(f'<span class="nx-badge is-{kind}">{html.escape(_safe_text(text))}</span>')


def _render_evidence(container, card):
    container.clear()
    value = _evidence_dict(card)
    status = _safe_text(value.get("status")) or "unknown"
    labels = {"accepted": "Doğrulandı", "provisional": "Koşullu", "rejected": "Reddedildi", "unknown": "Bilinmiyor"}
    kinds = {"accepted": "ok", "provisional": "warn", "rejected": "err", "unknown": "info"}
    with container:
        ui.html('<div class="nx-card-title">Neden Bu Wiki Seçildi?</div>')
        with ui.row():
            _evidence_badge(labels.get(status, labels["unknown"]), kinds.get(status, "info"))
            badge = _safe_text(value.get("badge"))
            _evidence_badge(badge or "H0/N0", "info")
            platform = _safe_text(value.get("platform")) or "unknown"
            _evidence_badge(platform, "is-info" if False else "info")
        wiki = _safe_text(value.get("wiki_slug"))
        if wiki:
            ui.html(f'<div class="nx-card-desc">Wiki: {html.escape(str(wiki))}</div>')
        for title, field in (("Keşif kaynağı", "source"), ("Kural", "rule")):
            detail = _safe_text(value.get(field))
            if detail:
                ui.html(f'<div class="nx-card-desc">{html.escape(str(title))}: {html.escape(str(detail[:160]))}</div>')
        if not wiki and status == "unknown":
            ui.html('<div class="nx-card-desc">Bu seri için kanıt verisi henüz yok.</div>')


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


_CAT_META = {
    "characters":    ("Karakterler", "🧑", "is-info"),
    "organizations": ("Organizasyon", "🏢", "is-info"),
    "skills":        ("Yetenekler", "⚡", "is-warn"),
    "locations":     ("Mekânlar / Lokasyonlar", "📍", "is-ok"),
    "items":         ("Eşyalar", "📦", "is-ok"),
    "terminology":   ("Terimler", "📝", "is-info"),
}


def _spl(value):
    try:
        from termbase_manager import _split_title_season
        return _split_title_season(value)
    except Exception:
        return value, None


def _load_tb_lookup(sname, wiki):
    """Termbase EN→TR eşlemesi — bozuk dosyalarda sessizce boş döner."""
    lookup = {}
    try:
        from ng_config import PARENT_DIR as _py_dir
    except Exception:
        _py_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _tb_dir = os.path.join(_py_dir, "termbase")
    try:
        _tb_files = set(os.listdir(_tb_dir)) if os.path.isdir(_tb_dir) else set()
    except Exception:
        _tb_files = set()
    try:
        _clean_sn, _season_n = _spl(sname)
        _cand_safes = []
        if wiki and wiki != "—":
            _cand_safes.append(re.sub(r'[^a-z0-9]', '_', wiki.lower())[:50].rstrip('_'))
        _clean_safe = re.sub(r'[^a-z0-9]', '_', _clean_sn.lower())[:50].rstrip('_')
        if _clean_safe not in _cand_safes:
            _cand_safes.append(_clean_safe)
        _sname_safe_raw = re.sub(r'[^a-z0-9]', '_', sname.lower())[:50].rstrip('_')
        if _sname_safe_raw not in _cand_safes:
            _cand_safes.append(_sname_safe_raw)
        for _safe in _cand_safes:
            _files_to_load = [
                f'{_safe}_base.json', f'{_safe}_chars.json', f'{_safe}.json', f'{_safe}_s1.json',
            ]
            for i in range(1, 6):
                _files_to_load.append(f'{_safe}_s{i}_chars.json')
            if _season_n:
                _files_to_load.append(f'{_safe}_s{_season_n}_chars.json')
            for _fn in _files_to_load:
                if _fn not in _tb_files:
                    continue
                try:
                    with open(os.path.join(_tb_dir, _fn), 'r', encoding='utf-8') as _f:
                        _jd = json.load(_f)
                    _tdata = _jd.get("terms", _jd)
                    if isinstance(_tdata, dict):
                        for _cat_k, _cat_v in _tdata.items():
                            if isinstance(_cat_v, dict):
                                for _en, _tr in _cat_v.items():
                                    if _en and _tr:
                                        lookup[_en.lower()] = _tr
                            elif isinstance(_cat_v, str):
                                lookup[_cat_k.lower()] = _cat_v
                    _chars_data = _jd.get("characters", {})
                    if isinstance(_chars_data, dict):
                        for _en_c, _tr_c in _chars_data.items():
                            if _en_c and _tr_c:
                                lookup[_en_c.lower()] = _tr_c
                except Exception:
                    pass
    except Exception:
        return {}
    return lookup


def _render_terms_table(panel, series_name, data, filter_text=""):
    """İngilizce ↔ Türkçe terim tablosu — escape/DOM-token sözleşmesi korunur."""
    panel.clear()
    data = data if isinstance(data, dict) else {}
    terms = _safe_terms(data.get("terms", {}))
    query = _search_text(filter_text).strip()
    wiki = _safe_text(data.get("wiki")) or "—"
    lookup = _load_tb_lookup(series_name, wiki)
    snfs = _dom_token(series_name)
    with panel:
        shown_any = False
        for cat, items in terms.items():
            label, icon, kind = _CAT_META.get(cat, (cat.capitalize(), "📌", "is-info"))
            rows = [item for item in items if not query or query in _search_text(item)
                    or query in _search_text(label)]
            if query and not rows:
                continue
            shown_any = True
            with ui.element("div").classes("nx-card"):
                with ui.element("div").classes("nx-card-header"):
                    ui.html(f'<div id="nxcat_{snfs}_{_dom_token(cat)}" class="nx-card-title">'
                            f'{icon} {html.escape(label)} ({len(rows)})</div>')
                    _badge(f'{sum(1 for it in rows if lookup.get(it.lower(), "").lower() not in ("", it.lower()))}'
                           f'/{len(rows)} çevrildi', kind)
                ui.html('<div class="nx-grid-2">'
                        '<div class="nx-card-desc">🇬🇧 İNGİLİZCE</div>'
                        '<div class="nx-card-desc">🇹🇷 TÜRKÇE</div></div>')
                with ui.column():
                    for i, item in enumerate(rows):
                        tr = lookup.get(item.lower(), "")
                        translated = tr and tr.lower() != item.lower()
                        tr_display = tr if tr else "—"
                        ui.html(
                            f'<div class="nx-grid-2 nx-term-row"'
                            f' data-term="{html.escape(item.lower() + " " + tr_display.lower(), quote=True)}"'
                            f' id="nxterm_{snfs}_{_dom_token(cat)}_{i}">'
                            f'<div>{html.escape(item, quote=True)}</div>'
                            f'<div>{html.escape(tr_display, quote=True)}</div></div>'
                        )
        if not shown_any:
            with ui.element("div").classes("nx-empty-state"):
                ui.html("<div>Bu seri için terim bulunamadı.</div>")


def build_glossary():
    glossary = _load_glossary()
    selected = {"series": None}
    term_filter = [""]
    feature_state = [False]
    feature_prefs = load_prefs()
    feature_prefs = feature_prefs if isinstance(feature_prefs, dict) else {}
    feature_state[0] = bool(feature_prefs.get("use_fandom_glossary", False))
    _refresh_cb = [None]   # render_rows callback'i — fonksiyon tanımlandıktan sonra doldurulur
    _search_ref = [None]   # search_inp referansı
    # Sıralama tercihini prefs'ten yükle — kapat/aç döngüsünde kaybolmaz
    _saved_sort = feature_prefs.get("glossary_sort_mode", "az")
    _sort_mode  = [_saved_sort]  # az | za | date_desc | date_asc | terms_desc | terms_asc

    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">📚 Sözlük &amp; Wiki</div>')
                ui.html('<div class="nx-page-sub">Fandom Wiki terminoloji sözlükleri — seri kanıtı ve terim tabloları</div>')

        # ── Wiki işlem kartı ──────────────────────────────────────────────────
        with ui.element("div").classes("nx-card"):
            with ui.element("div").classes("nx-card-header"):
                ui.html('<div class="nx-card-title">🌐 Wiki İşlemleri</div>')
            with ui.row():
                wiki_inp = ui.input(placeholder="Wiki slug girin (örn: oshinoko)")

                async def _run_wiki_cmd(wname: str, extra_flags: list):
                    run_id = new_run_id()
                    worker_started = False
                    try:
                        cmd = worker_command("glossary", ["--wiki", wname, *extra_flags])
                        _no_win = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
                        env = prepare_worker_env()
                        env["NEXUS_DIAGNOSTIC_RUN_ID"] = run_id
                        proc = await asyncio.create_subprocess_exec(
                            *cmd, cwd=os.path.dirname(SCRIPT_GLOSSARY),
                            stdout=asyncio.subprocess.PIPE,
                            stderr=asyncio.subprocess.STDOUT,
                            creationflags=_no_win,
                            env=env,
                        )
                        worker_started = True
                        record("worker_started", worker="glossary", stage="glossary", run_id=run_id)
                        _out, _ = await proc.communicate()
                        stream = WorkerStream("glossary", run_id)
                        for line in (_out or b"").decode("utf-8", errors="replace").splitlines():
                            stream.feed(line)
                        stream.finish()
                        record("worker_finished" if proc.returncode == 0 else "worker_failed",
                               worker="glossary", stage="glossary", run_id=run_id,
                               returncode=proc.returncode)
                    except Exception as exc:
                        record("worker_error" if worker_started else "worker_launch_failed",
                               worker="glossary", stage="glossary", run_id=run_id, exc=exc)
                        ui.notify("Sözlük işçisi çalıştırılamadı; Tanılama kaydını inceleyin.", type="negative")
                        return
                    state["glossary"] = None
                    # The glossary worker can print titles, prompts and API
                    # errors. Its stdout feeds only the closed-schema journal.
                    state.setdefault("log_lines", []).append(
                        "[Sözlük] İşçi tamamlandı (ham çıktı ve adlar gizli)" if proc.returncode == 0
                        else "[Sözlük] İşçi başarısız (ham çıktı gizli)")
                    if proc.returncode != 0:
                        ui.notify(f"Sözlük işlemi başarısız (kod {proc.returncode}); Tanılama kaydını inceleyin.",
                                  type="negative", timeout=7000)
                        return
                    ui.notify("Sözlük işlemi tamamlandı (wiki adı gizli).", type="positive", timeout=4000)
                    # Sayfayı başa atmak yerine sadece listeyi yenile
                    state["glossary"] = None
                    nonlocal glossary
                    glossary = _load_glossary()
                    if _refresh_cb[0]:
                        _s = _search_ref[0]
                        _refresh_cb[0](_s.value.strip() if _s else "")

                async def fetch_wiki():
                    wname = wiki_inp.value.strip().lower().replace(" ", "")
                    if not wname:
                        ui.notify("Wiki slug girin!", type="warning"); return
                    g_cur = _load_glossary()
                    already = [sn for sn, sd in g_cur.items()
                               if sd.get("wiki", "").lower().replace(" ", "") == wname]
                    if already:
                        _e = g_cur[already[0]]
                        _tot = sum(len(v) for v in _e.get("terms", {}).values())
                        ui.notify(f"Wiki mevcut ({_tot} terim) — birleştiriliyor (ad gizli)...",
                                  type="info", timeout=4000)
                        await _run_wiki_cmd(wname, ["--merge"])
                    else:
                        ui.notify("Wiki çekiliyor (ad gizli)...", type="info")
                        await _run_wiki_cmd(wname, [])

                async def force_update_wiki():
                    wname = wiki_inp.value.strip().lower().replace(" ", "")
                    if not wname:
                        ui.notify("Wiki slug girin!", type="warning"); return
                    ui.notify("Wiki sıfırdan çekiliyor (ad gizli)...", type="info")
                    await _run_wiki_cmd(wname, ["--force"])

                async def dedupe_glossary():
                    g = _load_glossary()
                    seen_slug = {}  # slug -> (name, term_count)
                    to_delete = []
                    for sname, sdata in g.items():
                        slug = sdata.get("wiki", "").lower().replace(" ", "")
                        if not slug: continue
                        cur_terms = sum(len(v) for v in sdata.get("terms", {}).values())
                        if slug in seen_slug:
                            prev_name, prev_terms = seen_slug[slug]
                            # Daha fazla terim içereni tut; eşitse daha uzun/spesifik ismi tut
                            if cur_terms > prev_terms or (cur_terms == prev_terms and len(sname) > len(prev_name)):
                                to_delete.append(prev_name)
                                seen_slug[slug] = (sname, cur_terms)
                            else:
                                to_delete.append(sname)
                        else:
                            seen_slug[slug] = (sname, cur_terms)
                    if not to_delete:
                        ui.notify("Zaten temiz - tekrar yok", type="positive"); return
                    for d in to_delete:
                        if d in g: del g[d]
                    with open(GLOSSARY_FILE, "w", encoding="utf-8") as _f:
                        json.dump(g, _f, indent=2, ensure_ascii=False)
                    state["glossary"] = None
                    ui.notify(f"Temizlendi: {len(to_delete)} tekrar silindi", type="positive", timeout=5000)
                    # Sayfayı başa atmak yerine listeyi yenile
                    state["glossary"] = None
                    nonlocal glossary
                    glossary = _load_glossary()
                    if _refresh_cb[0]:
                        _s = _search_ref[0]
                        _refresh_cb[0](_s.value.strip() if _s else "")

                _btn("📥 WIKI ÇEK / GÜNCELLE", click=fetch_wiki, variant="primary")
                _btn("🔄 Sıfırdan Çek", click=force_update_wiki, variant="secondary")
                _btn("🧹 Temizle", click=dedupe_glossary, variant="secondary")

        # ── Sekmeler ──────────────────────────────────────────────────────────
        with ui.tabs().classes("nx-settings-tabs") as _tabs:
            _tab_series = ui.tab("series", label="Aktif Seri & Wiki Kanıtı", icon="menu_book")
            _tab_terms = ui.tab("terms", label="Terimler, Karakterler & Mekânlar", icon="translate")

        with ui.tab_panels(_tabs, value="series").classes("nx-tab-content"):
            with ui.tab_panel("series"):
                # Seri seçici
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">Seri Seç</div>')
                        _result_lbl = [None]
                        _result_lbl[0] = ui.html("")
                    with ui.row():
                        search_inp = ui.input(
                            placeholder="Seri adı veya wiki slug ara... (örn: sword art, oshinoko)"
                        ).props('id="nx-series-search" autocomplete="off" clearable')
                        _search_ref[0] = search_inp

                        SORT_OPTIONS = [
                            ("az",         "A → Z",       "🔤"),
                            ("za",         "Z → A",       "🔤"),
                            ("date_desc",  "Yeni Önce",   "📅"),
                            ("date_asc",   "Eski Önce",   "📅"),
                            ("terms_desc", "Çok Terim",   "📊"),
                            ("terms_asc",  "Az Terim",    "📊"),
                        ]

                        def _make_sort_btn(sk, label, icon):
                            def _apply_sort():
                                _sort_mode[0] = sk
                                try:
                                    save_prefs({"glossary_sort_mode": sk})
                                except Exception:
                                    pass
                                _s = _search_ref[0]
                                if _refresh_cb[0]:
                                    _refresh_cb[0](_s.value.strip() if _s else "")
                            return _btn(f"{icon} {label}", click=_apply_sort,
                                        variant="primary" if sk == _sort_mode[0] else "secondary")

                        for _sk, _lbl, _ico in SORT_OPTIONS:
                            _make_sort_btn(_sk, _lbl, _ico)

                rows_container = ui.element("div").classes("nx-card")

                # İstatistik kartları
                _lbl_series = [None]
                _lbl_terms  = [None]
                _lbl_avg    = [None]
                with ui.element("div").classes("nx-grid-3"):
                    with ui.element("div").classes("nx-card"):
                        _lbl_series[0] = ui.html("")
                        ui.label("TOPLAM SERİ").classes("nx-card-desc")
                    with ui.element("div").classes("nx-card"):
                        _lbl_terms[0] = ui.html("")
                        ui.label("TOPLAM TERİM").classes("nx-card-desc")
                    with ui.element("div").classes("nx-card"):
                        _lbl_avg[0] = ui.html("")
                        ui.label("ORT. TERİM/SERİ").classes("nx-card-desc")

                def _refresh_stats():
                    """Glossary verisinden istatistikleri yeniden hesaplar ve kartları günceller."""
                    _cur = _load_glossary()
                    _sc  = len(_cur)
                    _tt  = sum(sum(len(v) for v in d.get('terms',{}).values()) for d in _cur.values())
                    _avg = round(_tt / _sc, 1) if _sc else 0
                    if _lbl_series[0]:
                        _lbl_series[0].set_content(f'<div class="nx-badge is-info">{_sc}</div>')
                    if _lbl_terms[0]:
                        _lbl_terms[0].set_content(f'<div class="nx-badge is-info">{_tt}</div>')
                    if _lbl_avg[0]:
                        _lbl_avg[0].set_content(f'<div class="nx-badge is-ok">{_avg}</div>')
                    # Status bar terim sayacını da güncelle
                    _sb_lbl = state.get("_status_term_lbl")
                    if _sb_lbl:
                        try:
                            _sb_lbl.set_content(f'<span>&#128218; {_tt} terim</span>')
                        except Exception:
                            pass
                    # [FIX] Sol panel nav-pill sayacını güncelle (Glossary 2 → doğru sayı)
                    _sidebar_refresh = state.get("_sidebar_refresh")
                    if _sidebar_refresh:
                        try:
                            _sidebar_refresh()
                        except Exception:
                            pass

                _refresh_stats()  # İlk yüklemede doldur

                # ── Özellik bandı + kanıt paneli ─────────────────────────────
                feature_panel = ui.element("div").classes("nx-card")
                evidence_panel = ui.element("div").classes("nx-card")
                _active_evidence = [None]

                def _render_banner():
                    feature_panel.clear()
                    banner = _feature_banner(feature_state[0], _active_evidence[0])
                    if not banner.get("visible", False):
                        feature_panel.set_visibility(False)
                        return
                    feature_panel.set_visibility(True)
                    with feature_panel:
                        with ui.row():
                            ui.label(_safe_text(banner.get("message"))).classes("nx-card-desc")
                            action = banner.get("action") if isinstance(banner.get("action"), dict) else {}
                            if action:
                                def _enable():
                                    patch = action.get("set_pref") if isinstance(action.get("set_pref"), dict) else {"use_fandom_glossary": True}
                                    try:
                                        save_prefs(patch)
                                    except Exception:
                                        ui.notify("Terim motoru ayarı kaydedilemedi.", type="negative")
                                        return
                                    feature_state[0] = True
                                    _render_banner()
                                    ui.notify("Wiki Terim Motoru açıldı.", type="positive")
                                _btn(_safe_text(action.get("label")) or "Tek tıkla aç", click=_enable, variant="primary")

                def _show_evidence(name=None):
                    if name is not None and name in glossary:
                        selected["series"] = name
                    data = glossary.get(selected["series"], {}) if selected["series"] else {}
                    card = _series_evidence(data)
                    _active_evidence[0] = card
                    _render_evidence(evidence_panel, card)
                    _render_banner()

                _show_evidence()

                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">Seri İşlemleri</div>')
                        with ui.row():
                            async def _merge_selected():
                                data = glossary.get(selected["series"], {}) if selected["series"] else {}
                                w = _safe_text(data.get("wiki"))
                                if not w or w == "—":
                                    ui.notify("Bu serinin wiki slug'u yok!", type="warning"); return
                                ui.notify("Wiki birleştirilerek güncelleniyor (ad gizli)...", type="info")
                                await _run_wiki_cmd(w, ["--merge"])
                            async def _build_tb_selected():
                                s = selected["series"]
                                if not s:
                                    ui.notify("Önce bir seri seçin.", type="warning"); return
                                try:
                                    import sys as _s2, os as _o2, asyncio as _aio
                                    _py_dir2 = _o2.path.dirname(_o2.path.dirname(_o2.path.abspath(__file__)))
                                    _s2.path.insert(0, _py_dir2)
                                    from termbase_manager import pre_translate_terms, _split_title_season
                                    _clean_s, _sn2 = _split_title_season(s)
                                    ui.notify("Termbase oluşturuluyor (başlık gizli)...", type="info", timeout=4000)
                                    loop = _aio.get_running_loop()
                                    await loop.run_in_executor(
                                        None,
                                        lambda: pre_translate_terms(_clean_s, season_num=_sn2, verbose=True, force_refresh=True)
                                    )
                                    ui.notify("Termbase hazır (başlık gizli)!", type="positive")
                                    if _refresh_cb[0]:
                                        _sr = _search_ref[0]
                                        _refresh_cb[0](_sr.value.strip() if _sr else "")
                                except Exception as _e:
                                    record("worker_error", level="WARNING", stage="termbase", exc=_e)
                                    ui.notify("Termbase hatası (ayrıntılar gizli).", type="negative")
                            async def _del_selected():
                                s = selected["series"]
                                if not s:
                                    ui.notify("Önce bir seri seçin.", type="warning"); return
                                import re as _re2, os as _os2, sys as _sys2
                                graw = load_glossary()
                                canonical_titles_map = graw.get("__canonical_titles__", {})
                                def _get_display_name(title_or_key):
                                    if not title_or_key:
                                        return ""
                                    tk = title_or_key.strip().lower()
                                    canon = canonical_titles_map.get(tk, title_or_key)
                                    clean_title, _ = _spl(canon)
                                    return clean_title.strip()

                                to_delete_keys = [
                                    k for k in graw.keys()
                                    if k != "__canonical_titles__"
                                    and (_get_display_name(k).lower() == s.lower() or k.lower() == s.lower())
                                ]
                                if to_delete_keys:
                                    for k in to_delete_keys:
                                        graw.pop(k, None)
                                    with open(GLOSSARY_FILE, "w", encoding="utf-8") as _f:
                                        json.dump(graw, _f, indent=2, ensure_ascii=False)
                                state["glossary"] = None
                                ui.notify("Sözlük kaydı silindi (ad gizli).", type="warning")
                                nonlocal glossary
                                glossary = _load_glossary()
                                if _refresh_cb[0]:
                                    _sr = _search_ref[0]
                                    _refresh_cb[0](_sr.value.strip() if _sr else "")
                            _btn("🔄 Güncelle", click=_merge_selected, variant="secondary")
                            _btn("📝 Termbase Oluştur", click=_build_tb_selected, variant="secondary")
                            _btn("🗑 Sil", click=_del_selected, variant="danger")

            with ui.tab_panel("terms"):
                # Terim arama + kategori filtreleri
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">Terim Ara &amp; Filtrele</div>')
                    with ui.row():
                        term_inp = ui.input(placeholder="Terim ara... (Karakterler, Mekânlar, Yetenekler)").props(
                            'id="nx-term-search" autocomplete="off" clearable')
                        _cat_filter = ["all"]
                        _cat_btns = {}

                        def _make_cat_btn(key, label):
                            def _click():
                                _cat_filter[0] = key
                                for k2, (b2, lbl2) in _cat_btns.items():
                                    b2.set_content(f'<span class="nx-badge {"is-ok" if k2 == key else "is-info"}">{lbl2}</span>')
                                _rerender_terms()
                            return _click

                        for _ck, _cl in (("all", "Tümü"),) + tuple(
                                (k, v[0]) for k, v in _CAT_META.items()):
                            _cbtn = ui.element("button").classes("nx-btn nx-btn-secondary").on(
                                "click", _make_cat_btn(_ck, _cl))
                            with _cbtn:
                                _cinner = ui.html(f'<span class="nx-badge {"is-ok" if _ck == "all" else "is-info"}">{_cl}</span>')
                            _cat_btns[_ck] = (_cinner, _cl)

                terms_panel = ui.element("div")

        def _rerender_terms():
            name = selected["series"]
            if not name:
                terms_panel.clear()
                with terms_panel:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Soldaki listeden bir seri seçin.</div>")
                return
            data = glossary.get(name, {})
            if _cat_filter[0] != "all":
                data = dict(data)
                terms = _safe_terms(data.get("terms", {}))
                data["terms"] = {k: v for k, v in terms.items() if k == _cat_filter[0]}
            _render_terms_table(terms_panel, name, data, term_filter[0])

        def render_rows(filter_text=""):
            filter_text = _safe_text(filter_text)
            _refresh_cb[0] = render_rows  # callback'i kaydet (her yeniden tanımda güncelle)
            _refresh_stats()              # İstatistikleri her yenilemede güncelle
            nonlocal glossary
            # Cache'den al — zaten yüklüyse disk I/O yok
            glossary = _load_glossary()
            rows_container.clear()
            with rows_container:
                # ── Filtre: seri adı VEYA wiki slug ──────────────────────────
                _ft = _search_text(filter_text).strip()
                _term = _search_text(term_filter[0]).strip()
                filtered = {}
                for k, v in glossary.items():
                    if _ft and _ft not in _search_text(k) and _ft not in _search_text(v.get("wiki", "")):
                        continue
                    if _term and not _term_matches(v.get("terms", {}), _term):
                        continue
                    filtered[k] = v
                if selected["series"] not in filtered:
                    selected["series"] = next(iter(filtered), None)
                _show_evidence(selected["series"])
                _rerender_terms()

                # ── Sonuç sayacını güncelle ────────────────────────────────
                if _result_lbl[0]:
                    _total_g = len(glossary)
                    _found_g = len(filtered)
                    if _ft or _term:
                        _result_lbl[0].set_content(
                            f'<span class="nx-badge is-info">{_found_g}/{_total_g} seri</span>'
                        )
                    else:
                        _result_lbl[0].set_content('')

                # ── Sıralama ──────────────────────────────────────────────
                _sm = _sort_mode[0]
                def _sort_key(item):
                    sn, sd = item
                    _cnt = sum(len(v) for v in sd.get("terms", {}).values())
                    _dt  = sd.get("fetched_at", "") or ""
                    if _sm in ("az", "za"):    return sn.lower()
                    elif _sm == "date_desc":   return _dt
                    elif _sm == "date_asc":    return _dt
                    elif _sm == "terms_desc":  return _cnt
                    elif _sm == "terms_asc":   return _cnt
                    return sn.lower()

                _reverse = _sm in ("za", "date_desc", "terms_desc")
                filtered_items = sorted(filtered.items(), key=_sort_key, reverse=_reverse)

                if not filtered_items:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Sonuç bulunamadı</div>")
                    return

                def _render_one_series(sname, data):
                    terms   = _safe_terms(data.get("terms", {}))
                    count   = sum(len(v) for v in terms.values())
                    fetched = _safe_text(data.get("fetched_at", ""))[:10] or "—"
                    wiki    = _safe_text(data.get("wiki")) or "—"
                    safe_name = html.escape(sname, quote=True)

                    def _select(sn=sname, sd=data):
                        selected["series"] = sn
                        _show_evidence(sn)
                        _rerender_terms()

                    with ui.element("div").classes("nx-card"):
                        with ui.element("div").classes("nx-card-header") as header_row:
                            with ui.element("div"):
                                ui.html(f'<div data-nx-series="{safe_name}" class="nx-card-title">{safe_name}</div>')
                                ui.html(f'<div class="nx-card-desc">wiki: {html.escape(str(wiki))} · {html.escape(str(fetched))}</div>')
                            _badge(f"{count} terim", "is-info")
                            async def _merge_this(w=wiki):
                                if not w or w == "—":
                                    ui.notify("Bu serinin wiki slug'u yok!", type="warning"); return
                                ui.notify("Wiki birleştirilerek güncelleniyor (ad gizli)...", type="info")
                                await _run_wiki_cmd(w, ["--merge"])
                            _btn("🔄 Güncelle", click=_merge_this, variant="secondary")
                            async def _build_tb(s=sname, w=wiki):
                                try:
                                    import sys as _s2, os as _o2, asyncio as _aio
                                    _py_dir2 = _o2.path.dirname(_o2.path.dirname(_o2.path.abspath(__file__)))
                                    _s2.path.insert(0, _py_dir2)
                                    from termbase_manager import pre_translate_terms, _split_title_season
                                    _clean_s, _sn2 = _split_title_season(s)
                                    ui.notify("Termbase oluşturuluyor (başlık gizli)...", type="info", timeout=4000)
                                    loop = _aio.get_running_loop()
                                    await loop.run_in_executor(
                                        None,
                                        lambda: pre_translate_terms(_clean_s, season_num=_sn2, verbose=True, force_refresh=True)
                                    )
                                    ui.notify("Termbase hazır (başlık gizli)!", type="positive")
                                    if _refresh_cb[0]:
                                        _sr = _search_ref[0]
                                        _refresh_cb[0](_sr.value.strip() if _sr else "")
                                except Exception as _e:
                                    record("worker_error", level="WARNING", stage="termbase", exc=_e)
                                    ui.notify("Termbase hatası (ayrıntılar gizli).", type="negative")
                            _btn("📝 Termbase", click=_build_tb, variant="secondary")
                            async def _del_this(s=sname):
                                import re as _re2, os as _os2, sys as _sys2
                                graw = load_glossary()
                                canonical_titles_map = graw.get("__canonical_titles__", {})
                                def _get_display_name(title_or_key):
                                    if not title_or_key:
                                        return ""
                                    tk = title_or_key.strip().lower()
                                    canon = canonical_titles_map.get(tk, title_or_key)
                                    try:
                                        clean_title, _ = _spl(canon)
                                    except Exception:
                                        clean_title = canon
                                    return clean_title.strip()

                                to_delete_keys = [
                                    k for k in graw.keys()
                                    if k != "__canonical_titles__"
                                    and (_get_display_name(k).lower() == s.lower() or k.lower() == s.lower())
                                ]
                                if to_delete_keys:
                                    for k in to_delete_keys:
                                        graw.pop(k, None)
                                    with open(GLOSSARY_FILE, "w", encoding="utf-8") as _f:
                                        json.dump(graw, _f, indent=2, ensure_ascii=False)
                                state["glossary"] = None

                                # ── fandom_glossary session cache + disk cache temizle ──
                                try:
                                    _py_dir_fg = _os2.path.dirname(_os2.path.dirname(_os2.path.abspath(__file__)))
                                    if _py_dir_fg not in _sys2.path:
                                        _sys2.path.insert(0, _py_dir_fg)
                                    import fandom_glossary as _fg
                                    _keys_to_del = [k for k in list(_fg._session_cache.keys())
                                                    if s.lower() in k.lower() or (wiki and wiki != "—" and wiki.lower() in k.lower())]
                                    for _k in _keys_to_del:
                                        _fg._session_cache.pop(_k, None)
                                    if wiki and wiki != "—":
                                        _disk = _fg._load_cache()
                                        _disk_changed = False
                                        for _dk in list(_disk.keys()):
                                            if _dk == "__canonical_titles__":
                                                continue
                                            _dv = _disk.get(_dk, {})
                                            if isinstance(_dv, dict) and (_dv.get("wiki", "") or "").lower() == wiki.lower():
                                                del _disk[_dk]
                                                _disk_changed = True
                                        if _disk_changed:
                                            _fg._save_cache(_disk)
                                except Exception:
                                    pass

                                # Collect possible safe filename prefixes to delete
                                _safe_slugs = []
                                if wiki and wiki != "—":
                                    _safe_slugs.append(_re2.sub(r'[^a-z0-9]', '_', wiki.lower())[:50].rstrip('_'))
                                try:
                                    _clean_s, _ = _spl(s)
                                except Exception:
                                    _clean_s = s
                                _safe_slugs.append(_re2.sub(r'[^a-z0-9]', '_', _clean_s.lower())[:50].rstrip('_'))
                                _safe_slugs.append(_re2.sub(r'[^a-z0-9]', '_', s.lower())[:50].rstrip('_'))
                                _safe_slugs = list(set(_safe_slugs))

                                _tb_dir2 = _os2.path.join(PARENT_DIR, "termbase")
                                _deleted_tb = []
                                if _os2.path.isdir(_tb_dir2):
                                    for _fn in _os2.listdir(_tb_dir2):
                                        _matches = any(_fn.startswith(_slug) for _slug in _safe_slugs)
                                        if _matches and (_fn.endswith("_base.json") or "_chars" in _fn or _fn.endswith(".json")):
                                            try:
                                                _os2.remove(_os2.path.join(_tb_dir2, _fn))
                                                _deleted_tb.append(_fn)
                                            except Exception:
                                                pass
                                ui.notify(f"Sözlük kaydı silindi (ad gizli); {len(_deleted_tb)} termbase dosyası temizlendi.",
                                          type="warning")
                                glossary.pop(s, None)
                                if _refresh_cb[0]:
                                    _sr = _search_ref[0]
                                    _refresh_cb[0](_sr.value.strip() if _sr else "")
                            _btn("🗑 Sil", click=_del_this, variant="danger")
                        header_row.on("click", _select)

                BATCH = 8
                def _render_batch(idx=0):
                    chunk = filtered_items[idx:idx + BATCH]
                    with rows_container:
                        for _sn, _sd in chunk:
                            _render_one_series(_sn, _sd)
                    nxt = idx + BATCH
                    if nxt < len(filtered_items):
                        ui.timer(0.0, lambda i=nxt: _render_batch(i), once=True)

                _render_batch(0)

        # İlk yüklemeyi event loop'a defer et — sayfa anında açılır, liste arkadan gelir
        _loading_el = ui.html(
            '<div class="nx-empty-state">'
            '<div>Sözlük yükleniyor...</div></div>'
        )
        def _deferred_render():
            _loading_el.delete()
            render_rows()
        ui.timer(0.0, _deferred_render, once=True)

        def _on_search_input(e):
            val = ""
            if isinstance(e.args, str):
                val = e.args
            elif isinstance(e.args, dict):
                val = e.args.get("value", "") or ""
            elif isinstance(e.args, list) and e.args:
                val = str(e.args[0]) if e.args[0] else ""
            render_rows(val.strip())
        search_inp.on("input", _on_search_input)
        search_inp.on("update:model-value", _on_search_input)

        def _on_term(e):
            value = _safe_text(e.args if isinstance(e.args, str) else term_inp.value).strip()
            if value == term_filter[0]:
                return
            term_filter[0] = value
            if _refresh_cb[0]:
                _refresh_cb[0](_safe_text(search_inp.value).strip())
            if not _term_category(value):
                ui.run_javascript("if(window.nxTermFilter)window.nxTermFilter(" + json.dumps(value, ensure_ascii=True) + ");")
        term_inp.on("update:model-value", _on_term)

        # ── Anlık Güncelleme: Çeviri sırasında yeni veri gelince otomatik yenile ──
        _last_mtime = [0.0]
        _timer_ref   = [None]
        _page_alive  = [True]

        def _watch_glossary_file():
            """2sn'de bir dosya mtime kontrol et — değiştiyse sayfayı yenile."""
            if not _page_alive[0]:
                if _timer_ref[0]:
                    _timer_ref[0].cancel()
                return
            try:
                import os as _os
                _m1 = _os.path.getmtime(GLOSSARY_FILE) if _os.path.exists(GLOSSARY_FILE) else 0.0
                _m2 = 0.0
                _tb_dir = _os.path.join(PARENT_DIR, "termbase")
                _tb_count = 0
                if _os.path.isdir(_tb_dir):
                    _tb_list = _os.listdir(_tb_dir)
                    _tb_count = len(_tb_list)
                    for _fn in _tb_list:
                        if _fn.endswith("_base.json") or _fn.endswith("_chars.json") or _fn.endswith(".json"):
                            _fp = _os.path.join(_tb_dir, _fn)
                            _fm = _os.path.getmtime(_fp)
                            if _fm > _m2:
                                _m2 = _fm
                _cur_state = (max(_m1, _m2), _tb_count)

                if _cur_state != _last_mtime[0]:
                    if _last_mtime[0] != (0.0, 0):
                        state["glossary"] = None   # cache'i invalidate et
                        _s = _search_ref[0]
                        _filter = _s.value.strip() if _s else ""
                        if _refresh_cb[0]:
                            _refresh_cb[0](_filter)
                        _cur = _load_glossary()
                        _new_tt = sum(sum(len(v) for v in d.get("terms",{}).values()) for d in _cur.values())
                        ui.notify(
                            f"📚 Termbase / Glossary güncellendi! {len(_cur)} seri · {_new_tt} terim",
                            type="positive", timeout=4000, position="top-right"
                        )
                    _last_mtime[0] = _cur_state
            except Exception:
                pass

        _timer_ref[0] = ui.timer(2.0, _watch_glossary_file)
        # İlk mtime'ı ayarla (bildirim tetiklenmesin)
        try:
            import os as _os2
            _m1_init = _os2.path.getmtime(GLOSSARY_FILE) if _os2.path.exists(GLOSSARY_FILE) else 0.0
            _tb_dir2 = _os2.path.join(PARENT_DIR, "termbase")
            _m2_init = 0.0
            _tb_cnt_init = 0
            if _os2.path.isdir(_tb_dir2):
                _tb_l2 = _os2.listdir(_tb_dir2)
                _tb_cnt_init = len(_tb_l2)
                for _fn2 in _tb_l2:
                    if _fn2.endswith("_base.json") or _fn2.endswith("_chars.json") or _fn2.endswith(".json"):
                        _fm2 = _os2.path.getmtime(_os2.path.join(_tb_dir2, _fn2))
                        if _fm2 > _m2_init:
                            _m2_init = _fm2
            _last_mtime[0] = (max(_m1_init, _m2_init), _tb_cnt_init)
        except Exception:
            _last_mtime[0] = (0.0, 0)


# ── Yardımcı fonksiyonlar ────────────────────────────────────────────────────
def _select_series(series_name, detail_panel, glossary):
    """Seri seçimi — terim tablosunu paylaşılan çiziciyle basar."""
    if detail_panel is None:
        return
    data = glossary.get(series_name, {}) if isinstance(glossary, dict) else {}
    _render_terms_table(detail_panel, series_name, data)
