"""
pages/datasources.py
====================
Veri kaynakları sayfası.
"""
import os, json, html
from nicegui import ui
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR
)
from nexus_diagnostics import record
from model_catalog import (CatalogError, OPENROUTER_PUBLIC, OPENROUTER_USER,
                           ag_models_url, openrouter_key)

# FIX63: repo kökü — Wikidata cache durum fonksiyonları offline_db_manager'ı
# sys.path üzerinden import ederken kullanır (eski tanımsız _scripts_dir NameError
# → durum alanı hep "name '_scripts_dir' is not defined" gösteriyordu)
import os as _os_scripts
_scripts_dir = _os_scripts.path.dirname(_os_scripts.path.dirname(
    _os_scripts.path.dirname(_os_scripts.path.abspath(__file__))))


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


def build_datasources():
    """Dis veri kaynaklari (Jikan/AniList/TMDB vb.) acma-kapama yonetimi."""
    from ng_config import TRANS_CFG, load_trans_cfg, save_trans_cfg

    cfg = load_trans_cfg()
    ms  = cfg.get("media_sources", {
        "jikan": True, "anilist": True, "kitsu": True,
        "tvmaze": True, "tmdb": True, "ai_fill_gaps": True, "ai_fallback": True
    })

    def _save_cfg():
        cfg["media_sources"] = ms
        save_trans_cfg(cfg)
        ui.notify("Kaydedildi ✔", type="positive", timeout=1500)

    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">🌐 Veri Kaynakları</div>')
                ui.html('<div class="nx-page-sub">Medya meta-veri API\'leri · Açık kaynaklar · Bağlantı ayarları</div>')

        with ui.tabs().classes("nx-settings-tabs") as _tabs:
            ui.tab("media", label="Medya & Wiki", icon="movie")
            ui.tab("subs", label="Altyazı & Sözlük", icon="menu_book")
            ui.tab("net", label="Ağ & Proxy", icon="lan")

        with ui.tab_panels(_tabs, value="media").classes("nx-tab-content"):
            with ui.tab_panel("media"):
                # ── 1. Medya Kaynakları Toggle'ları ──────────────────────────────────
                SOURCES = [
                    ("jikan",         "🎌 Jikan (MyAnimeList)",   "MAL'ın açık API'si — anime bilgisi, bölüm isimleri"),
                    ("anilist",       "📊 AniList",               "Anime/manga veritabanı — popüler, hızlı GraphQL API"),
                    ("kitsu",         "🐱 Kitsu",                 "Anime/manga meta-verisi — başlık, açıklama, tür"),
                    ("tvmaze",        "📺 TVMaze",                "Dizi/TV bölüm bilgisi — özellikle yabancı diziler için"),
                    ("tmdb",          "🎬 TMDB",                  "The Movie Database — film ve dizi meta-verisi (API key ister)"),
                    ("ai_fill_gaps",  "🤖 AI Gap Doldur",         "Eksik meta-veriyi AI ile tamamla (ek token harcar)"),
                    ("ai_fallback",   "🤖 Medya AI Tespiti",      "Dosya adını AI ile sınıflandırır; kaynaklar boşsa AI tekrar dener. Sağlayıcı değiştirmez."),
                ]

                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">📡 Medya Meta-Veri API\'leri</div>')
                    ui.label("Çeviri başlamadan önce medya başlığı, tür, bölüm ismi vb. bilgiler bu kaynaklardan çekilir.").classes("nx-card-desc")
                    ui.label("ℹ OpenRouter sağlayıcı yedeği burada değil: Çeviri → "
                             "“AG hazırlığında OpenRouter yedeği”. Medya AI Tespiti yalnızca medya AI adımını açar/kapatır.").classes("nx-card-desc")
                    with ui.element("div").classes("nx-setting-grid"):
                        for key, label, hint in SOURCES:
                            with ui.element("div").classes("nx-setting-row"):
                                with ui.element("div").classes("nx-setting-copy"):
                                    ui.label(label).classes("nx-setting-label")
                                    ui.label(hint).classes("nx-setting-hint")
                                _sw = ui.switch(value=bool(ms.get(key, True))).props("dense")

                                def _make_toggle(k=key):
                                    def _toggle(e):
                                        ms[k] = bool(e.value)
                                        _save_cfg()
                                    return _toggle
                                _sw.on_value_change(_make_toggle())
                # ── 2. TMDB API Key ───────────────────────────────────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🎬 TMDB API Anahtarı</div>')
                        _badge("Bağlı" if cfg.get("tmdb_api_key") else "Eksik",
                               "is-ok" if cfg.get("tmdb_api_key") else "is-warn")
                    ui.label("themoviedb.org üzerinden ücretsiz alınır — TMDB kaynağı için zorunlu.").classes("nx-card-desc")
                    with ui.row():
                        tmdb_inp = ui.input(
                            value=cfg.get("tmdb_api_key", ""),
                            placeholder="TMDB API key...", password=True
                        )
                        def save_tmdb():
                            cfg["tmdb_api_key"] = tmdb_inp.value.strip()
                            save_trans_cfg(cfg)
                            ui.notify("TMDB key kaydedildi ✔", type="positive")
                        _btn("💾 Kaydet", click=save_tmdb, variant="primary")

                # ── 2b. Franchise Veritabanı API Anahtarları ─────────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🎬 Franchise Veritabanı API Anahtarları</div>')
                    ui.label("Belirli evrenler için özel karakter/büyü/lokasyon veritabanları. "
                             "PotterDB ve SWAPI ücretsiz — auth gerektirmez. "
                             "The One API ve Marvel için ücretsiz kayıt gerekir.").classes("nx-card-desc")

                    with ui.row():
                        ui.html('<div class="nx-card-title">⚗️ PotterDB (Harry Potter)</div>')
                        ui.label("api.potterdb.com — Karakterler + Büyüler + İksirler · Ücretsiz, auth yok").classes("nx-card-desc")
                        _badge("Bağlı", "is-ok")

                    with ui.row():
                        ui.html('<div class="nx-card-title">⭐ SWAPI (Star Wars)</div>')
                        ui.label("swapi.info / swapi.tech — Karakterler + Gezegenler + Gemiler · Ücretsiz, auth yok").classes("nx-card-desc")
                        _badge("Bağlı", "is-ok")

                    # ─ The One API (LotR) ────────────────────────────────────────────
                    with ui.row():
                        ui.html('<div class="nx-card-title">💍 The One API (Lord of the Rings / Hobbit)</div>')
                        _badge("Bağlı" if cfg.get("lotr_api_key") else "Eksik",
                               "is-ok" if cfg.get("lotr_api_key") else "is-warn")
                    ui.label("the-one-api.dev üzerinden ücretsiz kayıt ile alınır. "
                             "Tüm LotR/Hobbit karakterleri + alıntılar · Yoksa sadece TVmaze kullanılır.").classes("nx-card-desc")
                    with ui.row():
                        lotr_inp = ui.input(
                            value=cfg.get("lotr_api_key", ""),
                            placeholder="Bearer token (the-one-api.dev)...",
                            password=True
                        )
                        def save_lotr():
                            v = lotr_inp.value.strip()
                            if v:
                                cfg["lotr_api_key"] = v
                                save_trans_cfg(cfg)
                                try:
                                    import sys as _sys
                                    _sys.path.insert(0, _scripts_dir)
                                    import offline_db_manager as _odb
                                    import os as _os
                                    _key_file = _os.path.join(_odb._DIR, "lotr_api_key.txt")
                                    with open(_key_file, "w", encoding="utf-8") as _f:
                                        _f.write(v)
                                except Exception:
                                    pass
                            ui.notify("LotR token kaydedildi ✔", type="positive")
                        _btn("💾 Kaydet", click=save_lotr, variant="primary")

                    # ─ Marvel API ───────────────────────────────────────────────────
                    with ui.row():
                        ui.html('<div class="nx-card-title">🦸 Marvel API (MCU)</div>')
                        _badge("Bağlı" if cfg.get("marvel_api_key") else "Eksik",
                               "is-ok" if cfg.get("marvel_api_key") else "is-warn")
                    ui.label("developer.marvel.com üzerinden ücretsiz alınır (public key yeterli). "
                             "Tüm Marvel karakterleri + seriler · İsteğe bağlı.").classes("nx-card-desc")
                    with ui.row():
                        marvel_inp = ui.input(
                            value=cfg.get("marvel_api_key", ""),
                            placeholder="Marvel Public API Key (developer.marvel.com)...",
                        )
                        def save_marvel():
                            v = marvel_inp.value.strip()
                            if v:
                                cfg["marvel_api_key"] = v
                                save_trans_cfg(cfg)
                                try:
                                    import sys as _sys
                                    _sys.path.insert(0, _scripts_dir)
                                    import offline_db_manager as _odb
                                    import os as _os
                                    _key_file = _os.path.join(_odb._DIR, "marvel_api_key.txt")
                                    with open(_key_file, "w", encoding="utf-8") as _f:
                                        _f.write(v)
                                except Exception:
                                    pass
                            ui.notify("Marvel API key kaydedildi ✔", type="positive")
                        _btn("💾 Kaydet", click=save_marvel, variant="primary")
                        ui.link("🔗 Kayıt Ol", "https://developer.marvel.com/", new_tab=True)

            with ui.tab_panel("subs"):
                # ── 2c. Wikidata P31 — Ücretsiz, Auth Gerektirmez ────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🌐 Wikidata P31 Tür Tanıma</div>')
                        _badge("Bağlı", "is-ok")
                    ui.label("API anahtarı gerekmez — tamamen ücretsiz ve açık. "
                             "Aynı isimli içerikler arasından doğru olanı tür bilgisiyle (P31) seçer. "
                             'Örnek: "Dark" → Q28443710 television series '
                             "(video game, album, borsa değil). Sonuçlar 60 gün cache'lenir.").classes("nx-card-desc")
                    with ui.row():
                        for label, qid in [
                            ("📺 Dizi",      "Q5398426"),
                            ("🎬 Film",      "Q11424"),
                            ("🈴 Anime",     "Q63952888"),
                            ("🎌 Anime Film", "Q20650540"),
                        ]:
                            ui.html(f'<span class="nx-badge is-info">{label} → {qid}</span>')

                    with ui.expansion("Gelişmiş Ayarlar", icon="settings").classes("nx-advanced-options"):
                        ui.html('<div class="nx-card-title">🗑 Wikidata P31 Cache Yönetimi</div>')
                        ui.label("Not-found cache'leri temizlemek yeni başlıkların tekrar aranmasını sağlar.").classes("nx-card-desc")
                        _wd_cache_status = ui.html('<div class="nx-card-desc">Durum bilinmiyor...</div>')

                        async def refresh_wd_status():
                            import os as _os2
                            try:
                                import sys as _sys2
                                _sys2.path.insert(0, _scripts_dir)
                                import offline_db_manager as _odb2
                                _cd = _odb2._WIKIDATA_TITLE_CACHE_DIR
                                if _os2.path.exists(_cd):
                                    files = _os2.listdir(_cd)
                                    import json as _json2
                                    found = sum(1 for f in files if _json2.load(open(
                                        _os2.path.join(_cd, f), encoding='utf-8')).get('found', False))
                                    not_found = len(files) - found
                                    _wd_cache_status.set_content(
                                        f'<div style="font-size:10px;color:{C["GREEN"]}">'
                                        f'✅ {len(files)} kayıt: {found} bulundu, '
                                        f'{not_found} not-found | '
                                        f'Cache: {html.escape(str(_cd))}</div>'
                                    )
                                else:
                                    _wd_cache_status.set_content(
                                        f'<div style="font-size:10px;color:{C["MUTED"]}">Cache henüz oluşmadı.</div>'
                                    )
                            except Exception as _e:
                                _wd_cache_status.set_content(
                                    f'<div style="font-size:10px;color:{C["YELLOW"]}">⚠ Durum okunamadı (ayrıntılar gizli).</div>'
                                )

                        async def clear_notfound_cache():
                            import os as _os3, json as _json3
                            try:
                                import sys as _sys3
                                _sys3.path.insert(0, _scripts_dir)
                                import offline_db_manager as _odb3
                                _cd = _odb3._WIKIDATA_TITLE_CACHE_DIR
                                cleared = 0
                                if _os3.path.exists(_cd):
                                    for fn in _os3.listdir(_cd):
                                        fp = _os3.path.join(_cd, fn)
                                        try:
                                            d = _json3.load(open(fp, encoding='utf-8'))
                                            if not d.get('found', True):
                                                _os3.remove(fp)
                                                cleared += 1
                                        except Exception:
                                            pass
                                ui.notify(f"✔ {cleared} not-found cache silindi", type="positive")
                                await refresh_wd_status()
                            except Exception as _e:
                                record("worker_error", level="WARNING", stage="ui", exc=_e)
                                ui.notify("Veri kaynağı işlemi başarısız (ayrıntılar gizli).", type="negative")

                        async def clear_all_wd_cache():
                            import os as _os4, shutil as _sh
                            try:
                                import sys as _sys4
                                _sys4.path.insert(0, _scripts_dir)
                                import offline_db_manager as _odb4
                                _cd = _odb4._WIKIDATA_TITLE_CACHE_DIR
                                if _os4.path.exists(_cd):
                                    _sh.rmtree(_cd)
                                ui.notify("✔ Tüm Wikidata P31 cache temizlendi", type="positive")
                                await refresh_wd_status()
                            except Exception as _e:
                                record("worker_error", level="WARNING", stage="ui", exc=_e)
                                ui.notify("Veri kaynağı işlemi başarısız (ayrıntılar gizli).", type="negative")

                    with ui.row():
                        _btn("🔄 Durum", click=refresh_wd_status, variant="secondary")
                        _btn("🧹 Not-Found Temizle", click=clear_notfound_cache, variant="secondary")
                        _btn("🗑 Tümünü Sil", click=clear_all_wd_cache, variant="danger")

                # ── 5. Önbellek Temizle ───────────────────────────────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🗑️ Önbellek &amp; Cache</div>')

                    def clear_episode_cache():
                        try:
                            ep_file = os.path.join(PARENT_DIR, "episode_context.json")
                            if os.path.exists(ep_file):
                                import json as _j
                                with open(ep_file, "w", encoding="utf-8") as f:
                                    _j.dump({}, f)
                                ui.notify("episode_context.json temizlendi", type="warning")
                            else:
                                ui.notify("Cache dosyası bulunamadı", type="info")
                        except Exception as e:
                            record("worker_error", level="WARNING", stage="ui", exc=e)
                            ui.notify("Önbellek temizlenemedi (ayrıntılar gizli).", type="negative")

                    def open_cache_folder():
                        os.startfile(PARENT_DIR)

                    with ui.row():
                        _btn("🧹 Bölüm Cache Temizle", click=clear_episode_cache, variant="danger")
                        _btn("📁 Cache Klasörü Aç",    click=open_cache_folder,   variant="secondary")
            with ui.tab_panel("net"):
                # ── 3. API Sağlayıcı Bağlantıları ────────────────────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🔗 API Sağlayıcı Bağlantıları</div>')

                    # OpenRouter
                    with ui.row():
                        ui.html('<div class="nx-card-title">🌐 OpenRouter API</div>')
                        _badge("Bağlı" if cfg.get("api_url") else "Eksik",
                               "is-ok" if cfg.get("api_url") else "is-warn")

                    # Antigravity
                    with ui.row():
                        ui.html('<div class="nx-card-title">⚡ Antigravity API (Yerel)</div>')
                        _badge("Bağlı" if cfg.get("antigravity_api_key") else "Eksik",
                               "is-ok" if cfg.get("antigravity_api_key") else "is-warn")
                    with ui.row():
                        ag_key_inp = ui.input(
                            value=cfg.get("antigravity_api_key", ""),
                            placeholder="AG API key...",
                            password=True
                        )
                        def save_ag():
                            cfg["antigravity_url"]    = ag_url_inp.value.strip()
                            cfg["antigravity_api_key"] = ag_key_inp.value.strip()
                            save_trans_cfg(cfg)
                            ui.notify("Antigravity ayarları kaydedildi ✔", type="positive")
                        _btn("💾 Kaydet", click=save_ag, variant="primary")

                    with ui.expansion("Gelişmiş Ayarlar", icon="settings").classes("nx-advanced-options"):
                        or_url_inp = ui.input(
                            value=cfg.get("api_url", "https://openrouter.ai/api/v1/chat/completions"),
                            placeholder="OpenRouter API URL..."
                        )
                        def save_or_url():
                            v = or_url_inp.value.strip()
                            if v: cfg["api_url"] = v; save_trans_cfg(cfg)
                            ui.notify("OpenRouter URL kaydedildi ✔", type="positive")
                        _btn("💾 OpenRouter URL Kaydet", click=save_or_url, variant="secondary")
                        ag_url_inp = ui.input(
                            value=cfg.get("antigravity_url", "http://localhost:8045/v1/chat/completions"),
                            placeholder="Antigravity URL..."
                        )
                        _btn("💾 Antigravity Ayarlarını Kaydet", click=save_ag, variant="secondary")

                # ── 4. Bağlantı Testi ─────────────────────────────────────────────────
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html('<div class="nx-card-title">🔌 Bağlantı Testi</div>')

                    test_log = ui.element("div").classes("nx-card")
                    with test_log:
                        ui.html('<div class=\"nx-card-desc\">Test başlatmak için butona basın...</div>')

                    async def run_connection_test():
                        import asyncio, httpx as _hx
                        test_log.clear()
                        try:
                            ag_catalog_url = ag_models_url(cfg.get("antigravity_url", ""))
                        except CatalogError:
                            ag_catalog_url = ""
                        or_key = openrouter_key(API_FILE)
                        or_catalog_url = OPENROUTER_USER if or_key else OPENROUTER_PUBLIC
                        or_headers = {"Authorization": f"Bearer {or_key}"} if or_key else {}

                        # (name, method, url, body, headers, enabled, ok_codes)
                        TESTS = [
                            ("Jikan (MAL)", "GET",
                             "https://api.jikan.moe/v4/anime/1",
                             None, {}, ms.get("jikan", True), {200}),

                            ("AniList", "POST",
                             "https://graphql.anilist.co",
                             '{"query":"{ Media(id:1) { id } }"}',
                             {"Content-Type": "application/json"},
                             ms.get("anilist", True), {200}),

                            ("Kitsu", "GET",
                             "https://kitsu.io/api/edge/anime?page[limit]=1",
                             None, {}, ms.get("kitsu", True), {200}),

                            ("TVMaze", "GET",
                             "https://api.tvmaze.com/shows/1",
                             None, {}, ms.get("tvmaze", True), {200}),

                            ("PotterDB", "GET",
                             "https://api.potterdb.com/v1/characters?page[size]=1",
                             None, {}, True, {200}),

                            ("SWAPI (Star Wars)", "GET",
                             "https://swapi.info/api/people/1/",
                             None, {}, True, {200}),

                            ("TMDB", "GET",
                             f"https://api.themoviedb.org/3/configuration?api_key={cfg.get('tmdb_api_key','')}",
                             None, {}, ms.get("tmdb", True), {200}),

                            ("The One API (LotR)", "GET",
                             "https://the-one-api.dev/v2/character",
                             None, {"Authorization": f"Bearer {cfg.get('lotr_api_key','')}"} if cfg.get("lotr_api_key") else {},
                             bool(cfg.get("lotr_api_key")), {200}),

                            ("Marvel API", "GET",
                             f"https://gateway.marvel.com/v1/public/characters?limit=1&apikey={cfg.get('marvel_api_key','')}",
                             None, {}, bool(cfg.get("marvel_api_key")), {200}),

                            ("Wikidata SPARQL", "GET",
                             "https://query.wikidata.org/sparql?query=SELECT%20%2A%20WHERE%7B%7D%20LIMIT%201&format=json",
                             None, {"Accept": "application/json",
                                    "User-Agent": "AnimeSubtitleTranslator/3.0"},
                             True, {200}),

                            # Hesap anahtarı varsa erişilebilir modelleri test et; aksi
                            # takdirde sadece genel katalog erişimini gösterir.
                            ("OpenRouter (Hesap)" if or_key else "OpenRouter (Genel katalog)", "GET",
                             or_catalog_url,
                             None, or_headers, True, {200}),

                            # Gerçek katalog erişimi için 200 gerekir; 401 key hatasıdır.
                            ("Antigravity", "GET",
                             ag_catalog_url,
                             None, {"Authorization": f"Bearer {cfg['antigravity_api_key']}"}
                             if cfg.get("antigravity_api_key") else {}, True, {200}),
                        ]

                        with test_log:
                            for name, method, url, body, headers, enabled, ok_codes in TESTS:
                                if not enabled:
                                    ui.html(f'<div style="color:{C["MUTED"]}">⏭ {name}: Devre dışı</div>')
                                    continue
                                if not url or url.endswith("?api_key="):
                                    ui.html(f'<div style="color:{C["YELLOW"]}">⚠ {name}: URL / API key eksik</div>')
                                    continue
                                try:
                                    async with _hx.AsyncClient(timeout=6.0) as client:
                                        if method == "POST":
                                            r = await client.post(url, content=body, headers=headers)
                                        else:
                                            r = await client.get(url, headers=headers)
                                    is_ok = r.status_code in ok_codes
                                    ok_c = C["GREEN"] if is_ok else C["YELLOW"]
                                    icon = "✔" if is_ok else "⚠"
                                    note = (" (key geçersiz/eksik)" if name.startswith(("OpenRouter", "Antigravity"))
                                            else " (auth gerekli)") if r.status_code == 401 else ""
                                    ui.html(f'<div style="color:{ok_c}">{icon} {name}: HTTP {r.status_code}{note}</div>')
                                except Exception as e:
                                    record("worker_error", level="WARNING", stage="ui", exc=e)
                                    ui.html(f'<div class=\"nx-badge is-err\">✘ {name}: bağlantı kurulamadı (ayrıntılar gizli)</div>')
                                await asyncio.sleep(0.05)
                            ui.html('<div class=\"nx-card-desc\">─── Test tamamlandı ───</div>')

                    _btn("▶ BAĞLANTI TESTİ BAŞLAT", click=run_connection_test, variant="primary", full=True)


# ════════════════════════════════════════════════════════════════════════════
# 🔔  BİLDİRİM GEÇMİŞİ SAYFASI
# ════════════════════════════════════════════════════════════════════════════
