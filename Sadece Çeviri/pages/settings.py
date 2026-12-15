"""
pages/settings.py
=================
Ayarlar sayfası.
"""
import os, json
from nicegui import ui
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR
)
from pages.helpers import get_prefs, state, nbtn
from nexus_diagnostics import record

SETTINGS_TOGGLE_KEYS = (
    "natural_dialogue", "only_english", "nsfw_mode", "force_translate",
    "clean_complex_effects", "protect_positioning", "collapse_animation_frames", "romaji_block",
    "use_style_suffix_detection", "use_song_lyrics_pass", "translate_song_lyrics",
    "content_detect", "use_fandom_glossary", "use_episode_context",
    "hentai_glossary", "qa_rescue_pass", "qa_rescue_signs", "rescue_pass",
    "generate_html_report", "validate_cps_cpl", "check_timing_overlaps",
    "write_language_header", "fail_safe_translation", "force_no_style",
    "cps_shorten", "clean_sub", "ui_sound",
)


def build_settings():
    prefs = get_prefs()
    tcfg = load_trans_cfg()

    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">Ayarlar</div>')
                ui.html('<div class="nx-page-sub">Dört sekmede yönetin; değişiklikler anında kaydedilir.</div>')

        with ui.tabs().classes("nx-settings-tabs") as tabs:
            general_tab = ui.tab("Genel & Çeviri", icon="translate")
            ass_tab = ui.tab("ASS, Vektör & Şarkı", icon="movie_edit")
            wiki_tab = ui.tab("Sözlük & Wiki", icon="menu_book")
            perf_tab = ui.tab("Performans & Arayüz", icon="tune")
        with ui.tab_panels(tabs, value=general_tab).classes("nx-tab-content"):
            with ui.tab_panel(general_tab):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Genel & Çeviri</div>')
                    ui.html('<div class="nx-card-desc">Diyalog biçimini ve çeviri kapsamını belirleyin.</div>')
                    with ui.element("div").classes("nx-setting-grid"):
                        for key, label, hint in (
                            ("natural_dialogue", "Doğal diyalog", "Daha akıcı ve Türkçede doğal cümleler üretir."),
                            ("only_english", "Yalnızca İngilizce satırlar", "İngilizce olmayan kaynak satırlarını çeviri dışında bırakır."),
                            ("nsfw_mode", "Yetişkin içerik modu", "Yetişkin içerik ve argo terminolojisini korur."),
                            ("force_translate", "Önbelleği yok say", "Daha önce çevrilmiş satırları yeniden çevirir."),
                        ):
                            _settings_toggle(key, label, hint, prefs.get(key, False), prefs)
                    ui.label("Satır birleştirme yaklaşımı").classes("nx-pref-label")
                    line_merge = ui.select(
                        options=["default", "aggressive", "conservative", "none"],
                        value=prefs.get("line_merge_mode", "default"),
                        label="Satır birleştirme",
                    ).props("outlined dense").classes("nx-pref-input")
                    line_merge.on_value_change(lambda event: _persist_pref("line_merge_mode", event.value))

            with ui.tab_panel(ass_tab):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">ASS, Vektör & Şarkı</div>')
                    ui.html('<div class="nx-card-desc">Biçimlendirme, işaretler, karaoke ve şarkı sözü davranışı.</div>')
                    with ui.element("div").classes("nx-setting-grid"):
                        _settings_toggle(
                            "clean_complex_effects", "Efekt & vektör temizliği",
                            "Karmaşık ASS efekt katmanlarını ve çevrilemeyen vektörleri temizler.",
                            prefs.get("clean_complex_effects", True), prefs,
                        )
                        for key, label, hint in (
                            ("use_song_lyrics_pass", "Şarkı sözü geçişi", "Şarkı satırları için ayrı şiirsel geçiş."),
                            ("translate_song_lyrics", "Şarkı sözlerini çevir", "Şarkı sözlerinin hedef dile çevrilmesine izin verir."),
                            ("protect_positioning", "ASS konumlarını koru", r"\pos / \move yerleşim denetimlerini korur."),
                            ("collapse_animation_frames", "Animasyon karelerini birleştir", "Ardışık eş animasyon karelerini tek aday yapar."),
                            ("romaji_block", "Romaji satırlarını atla", "Romaji/hece satırlarını normal diyalogdan ayırır."),
                            ("use_style_suffix_detection", "Stil suffix algılama", "EN/JP/KARA stil etiketlerini sınıflandırmada kullanır."),
                            ("force_no_style", "Stil ipuçlarını yok say", "Yalnızca satır içeriğini değerlendirir."),
                        ):
                            _settings_toggle(key, label, hint, prefs.get(key, key not in {"force_no_style"}), prefs)

            with ui.tab_panel(wiki_tab):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Sözlük & Wiki</div>')
                    ui.html('<div class="nx-card-desc">Medya türü, wiki terimleri ve bölüm bağlamını yönetin.</div>')
                    content_type = ui.select(
                        options={"auto": "Otomatik", "anime": "Anime", "series": "Dizi", "movie": "Film"},
                        value=prefs.get("content_type", "auto"), label="İçerik türü",
                    ).props("outlined dense").classes("nx-pref-input")
                    content_type.on_value_change(lambda event: _persist_pref("content_type", event.value))
                    with ui.element("div").classes("nx-setting-grid"):
                        for key, label, hint in (
                            ("content_detect", "İçerik türünü algıla", "Dosya ve medya bağlamından tür tespiti yapar."),
                            ("use_fandom_glossary", "Wiki/Fandom sözlüğü", "Wiki kaynaklı terim eşleştirmelerini kullanır."),
                            ("use_episode_context", "Bölüm bağlamı", "Bölümler arasında onaylı terminoloji taşır."),
                            ("hentai_glossary", "Yetişkin içerik sözlüğü", "Yetişkin içerik terim tabanını etkinleştirir."),
                        ):
                            _settings_toggle(key, label, hint, prefs.get(key, False), prefs)

            with ui.tab_panel(perf_tab):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Performans & Arayüz</div>')
                    ui.html('<div class="nx-card-desc">İstek temposu, kalite denetimi ve görünüm.</div>')
                    with ui.element("div").classes("nx-pref-numbers"):
                        _pref_number("Byte batch sınırı", "max_byte_batch", 1500, 500, 6000, 500)
                        _pref_number("Batch arası gecikme (sn)", "batch_delay_seconds", 3, 0, 15, .5, integer=False)
                        _pref_number("Dosyalar arası gecikme (sn)", "delay_sn", 0, 0, 120, 1)
                        _pref_number("Hesap istek limiti / dk", "account_rpm_limit", 20, 1, 200, 1)
                        _pref_number("Maksimum tekrar", "max_retries", 6, 1, 15, 1)
                        _pref_number("Diyalog batch satır sayısı", "batch_size", 10, 1, 100, 1)
                        _pref_number("Maksimum satır uzunluğu", "max_line_length", 65, 40, 150, 5)
                    call_delay = ui.number(value=tcfg.get("delay_between_calls", 0), min=0, max=60, step=.5).props("outlined dense").classes("nx-pref-input")
                    ui.label("API çağrıları arası gecikme (saniye)").classes("nx-pref-hint")
                    def save_call_delay(event):
                        raw = event.value if getattr(event, "value", None) is not None else call_delay.value
                        try:
                            cfg = load_trans_cfg(); cfg["delay_between_calls"] = float(raw or 0); save_trans_cfg(cfg)
                        except (TypeError, ValueError):
                            return
                    call_delay.on("change", save_call_delay)
                    with ui.element("div").classes("nx-setting-grid"):
                        for key, label, hint, default in (
                            ("qa_rescue_pass", "QA kurtarma", "Güvenli eksik çevirileri kurtar.", True),
                            ("qa_rescue_signs", "İşaret satırlarını kurtar", "QA kurtarmasına güvenli işaretleri ekle.", True),
                            ("rescue_pass", "Satır-içi kurtarma", "Uygun başarısız satırlar için tekrar dene.", True),
                            ("generate_html_report", "HTML kalite raporu", "İşlem sonunda rapor oluştur.", True),
                            ("validate_cps_cpl", "CPS/CPL doğrulaması", "Okuma hızı ve satır uzunluğunu doğrula.", True),
                            ("check_timing_overlaps", "Zamanlama çakışmalarını denetle", "Üst üste binen zamanları raporla.", True),
                            ("write_language_header", "ASS dil başlığı yaz", "Çıktıya hedef dil bilgisini ekle.", True),
                            ("fail_safe_translation", "Fail-safe yayın koruması", "Boş çıktı ile mevcut dosyanın üstüne yazmayı engelle.", False),
                            ("cps_shorten", "CPS kısaltma", "Hızlı okunacak satırları kısaltma adayı yap.", False),
                            ("clean_sub", "Altyazı temizliği", "Etkin temizleme adımlarını çalıştır.", True),
                        ):
                            _settings_toggle(key, label, hint, prefs.get(key, default), prefs)
                    _pref_select_font(prefs)
                    ui.switch("Bildirim sesleri", value=prefs.get("ui_sound", True)).on_value_change(
                        lambda event: _save_ui_sound(event.value)
                    )
                    _theme_control(prefs)

        with ui.expansion("Gelişmiş Bağlantı & Sistem Promptu", icon="tune").classes("nx-settings-extra"):
            ui.label("Özel API endpoint").classes("nx-pref-label")
            api_inp = ui.input(
                placeholder="https://openrouter.ai/api/v1 (boş = varsayılan)", value=tcfg.get("api_url", ""),
            ).props("outlined dense").classes("nx-pref-input")
            def save_api_endpoint(event):
                cfg = load_trans_cfg(); cfg["api_url"] = (event.value or api_inp.value or "").strip(); save_trans_cfg(cfg)
                current = get_prefs(); current.pop("api_endpoint", None); save_prefs(current)
            api_inp.on("change", save_api_endpoint)
            api_ok, api_ex = api_counts()
            ui.html(f'<div class="nx-inline-badges"><span class="nx-badge is-ok">{api_ok} etkin anahtar</span><span class="nx-badge is-err">{api_ex} tükenmiş</span></div>')
            new_key = ui.input(placeholder="Yeni API anahtarı ekle").props("outlined dense type=password").classes("nx-pref-input")
            with ui.element("div").classes("nx-pref-actions"):
                def add_key():
                    key = (new_key.value or "").strip()
                    if not key:
                        ui.notify("Anahtar boş.", type="warning"); return
                    with open(API_FILE, "a", encoding="utf-8") as key_file: key_file.write(f"\n{key}")
                    new_key.set_value(""); ui.notify("API anahtarı eklendi.", type="positive")
                def reset_exhausted():
                    try:
                        exhausted = []
                        if os.path.exists(EX_FILE):
                            with open(EX_FILE, "r", encoding="utf-8") as exhausted_file:
                                exhausted = [line.strip() for line in exhausted_file if line.strip()]
                        if exhausted:
                            with open(API_FILE, "a", encoding="utf-8") as key_file:
                                for key in exhausted: key_file.write(f"\n{key}")
                            with open(EX_FILE, "w", encoding="utf-8"): pass
                            ui.notify(f"{len(exhausted)} anahtar geri yüklendi.", type="positive")
                        else: ui.notify("Tükenmiş anahtar yok.", type="info")
                    except Exception as error:
                        record("worker_error", level="WARNING", stage="ui", exc=error)
                        ui.notify("Anahtar işlemi başarısız (ayrıntılar gizli).", type="negative")
                nbtn("Ekle", click=add_key, size="sm")
                nbtn("Tükenmişleri sıfırla", click=reset_exhausted, size="sm", variant="ghost")
            prompt_now = _load_prompt_template()
            prompt_ta = ui.textarea(
                label="Sistem promptu",
                value=(prompt_now.get("system_prompt") or "").strip() or tcfg.get("system_prompt", ""),
            ).props("outlined autogrow").classes("nx-pref-input")
            def save_all():
                current = get_prefs(); save_prefs(current)
                cfg = load_trans_cfg(); cfg.update({
                    "api_url": (api_inp.value or "").strip(),
                    "delay_between_calls": float(call_delay.value or 0),
                    "max_retries": int(current.get("max_retries", 6) or 6),
                    "batch_size": int(current.get("batch_size", 10) or 10),
                    "system_prompt": prompt_ta.value or "",
                }); save_trans_cfg(cfg)
                try:
                    prompt_path = _prompt_template_path()
                    try:
                        with open(prompt_path, "r", encoding="utf-8") as prompt_file: prompt_data = json.load(prompt_file)
                        if not isinstance(prompt_data, dict): prompt_data = {}
                    except Exception: prompt_data = {"_comment": "Otomatik oluşturuldu (settings.py)"}
                    prompt_data["system_prompt"] = prompt_ta.value or ""
                    with open(prompt_path, "w", encoding="utf-8") as prompt_file:
                        json.dump(prompt_data, prompt_file, ensure_ascii=False, indent=2)
                except Exception as error:
                    record("worker_error", level="WARNING", stage="ui", exc=error)
                ui.notify("Ayarlar kaydedildi", type="positive")
            nbtn("Tüm bağlantı ayarlarını kaydet", click=save_all, size="md")


def _persist_pref(key, value):
    current = get_prefs(); current[key] = value
    if key == "romaji_block": current["skip_romaji_mode"] = bool(value)
    save_prefs(current)


def _pref_number(label, key, default, minimum, maximum, step, *, integer=True):
    prefs = get_prefs()
    with ui.element("div").classes("nx-pref-field"):
        ui.label(label).classes("nx-pref-label")
        number = ui.number(value=prefs.get(key, default), min=minimum, max=maximum, step=step).props("outlined dense").classes("nx-pref-input")
        def save_number(event, k=key, widget=number, as_int=integer):
            raw = event.value if getattr(event, "value", None) is not None else widget.value
            try: val = int(float(raw)) if as_int else float(raw)
            except (TypeError, ValueError): return
            _persist_pref(k, val)
            if k in {"max_retries", "batch_size"}:
                cfg = load_trans_cfg(); cfg[k] = val; save_trans_cfg(cfg)
        number.on("change", save_number)
    return number


def _pref_select_font(prefs):
    ui.label("Yazı boyutu davranışı").classes("nx-pref-label")
    font_mode = ui.select(options=["preserve", "normalize", "custom"], value=prefs.get("font_size_mode", "preserve"), label="ASS yazı boyutu").props("outlined dense").classes("nx-pref-input")
    font_mode.on_value_change(lambda event: _persist_pref("font_size_mode", event.value))
    _pref_number("Özel yazı boyutu", "custom_font_size", 80, 40, 200, 5)


def _theme_control(prefs):
    import sys as _sys
    app_module = _sys.modules.get("ng_app")
    theme_defs = getattr(app_module, "THEME_DEFS", {}) if app_module else {}
    if not theme_defs:
        theme_defs = {"nexus": {"name": "Nexus"}, "sakura": {"name": "Sakura"}, "cyber": {"name": "Cyber"}, "midnight": {"name": "Midnight"}, "ember": {"name": "Ember"}, "arctic": {"name": "Arctic"}, "neontokyo": {"name": "Neon Tokyo"}, "goldrush": {"name": "Gold Rush"}, "bloodmoon": {"name": "Blood Moon"}}
    theme_select = ui.select(options={key: val["name"] for key, val in theme_defs.items()}, value=prefs.get("ui_theme", "nexus"), label="Renk teması").props("outlined dense").classes("nx-pref-input")
    def save_theme(event):
        theme_id = event.value
        if not theme_id: return
        _persist_pref("ui_theme", theme_id)
        if app_module and hasattr(app_module, "apply_theme_js"):
            app_module._theme["current"] = theme_id
            ui.run_javascript(app_module.apply_theme_js(theme_id))
            if getattr(app_module, "_sidebar", None) is not None: app_module._sidebar.refresh()
    theme_select.on_value_change(save_theme)


def _save_ui_sound(value):
    prefs = get_prefs()
    prefs["ui_sound"] = bool(value)
    save_prefs(prefs)
    try:
        import sys as _sys
        app_module = _sys.modules.get("ng_app")
        if app_module is not None:
            app_module._sound["on"] = bool(value)
        ui.run_javascript("if(window.NexusSound) NexusSound.toggle();")
        if app_module is not None and getattr(app_module, "_sidebar", None) is not None:
            app_module._sidebar.refresh()
    except Exception:
        pass


# ── Prompt template (FIX3: canlı kaynak) ──────────────────────────────────────
# subtitle_translator.load_config, prompt_template.json system_prompt'u
# tcfg'nin ÜZERİNE yazar → settings bu dosyayı okumalı/yazmalıdır.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _prompt_template_path():
    """subtitle_translator.load_config ile AYNI öncelik sırası."""
    p1 = os.path.join(_REPO_ROOT, "translator_pkg", "prompt_template.json")
    return p1 if os.path.exists(p1) else os.path.join(_REPO_ROOT, "prompt_template.json")


def _load_prompt_template():
    try:
        with open(_prompt_template_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


# ── Yardımcı fonksiyonlar ─────────────────────────────────────────────────────
def _qa_stat(icon, label, value, color):
    with ui.element("div").style(
        f"background:{C['CARD']};border:1px solid {C['BORDER']};border-radius:12px;"
        "padding:16px;text-align:center"
    ):
        ui.html(f'<div style="font-size:24px">{icon}</div>')
        ui.html(f'<div style="font-size:20px;font-weight:800;color:{color};margin-top:4px">{value}</div>')
        ui.html(f'<div style="font-size:11px;color:{C["SUB"]};margin-top:2px">{label}</div>')



def _vfx_toggle(label, hint, initial, js_code):
    """Görsel efekt toggle — prefs'e kaydeder, JS ile CSS sınıfını uygular (FIX62)."""
    import re as _re_vfx
    _key = "vfx_" + _re_vfx.sub(r'[^a-z0-9]+', '_', label.lower()).strip('_')
    is_on = [bool(get_prefs().get(_key, initial))]
    with ui.element("div").style(
        f"border-radius:10px;padding:10px 14px;"
        f"background:{C['PANEL']};border:1px solid {C['BORDER']};"
        f"display:flex;align-items:center;gap:10px;cursor:pointer"
    ):
        with ui.element("div").style("flex:1"):
            ui.html(f'<div style="font-size:12px;font-weight:600;color:{C["TEXT"]}">{label}</div>')
            ui.html(f'<div style="font-size:10px;color:{C["MUTED"]};margin-top:2px">{hint}</div>')
        btn = ui.element("button").classes(f"toggle-switch {'on' if is_on[0] else ''}")

    def _vfx_apply(on, js=js_code):
        if js:
            try:
                ui.run_javascript(f"var v={'true' if on else 'false'};{js}")
            except Exception:
                pass

    def _vfx_click(_c=btn, _v=is_on, _k=_key):
        _v[0] = not _v[0]
        _c.classes(replace=f"toggle-switch {'on' if _v[0] else ''}")
        try:
            _p = get_prefs(); _p[_k] = _v[0]; save_prefs(_p)
        except Exception:
            pass
        _vfx_apply(_v[0])

    btn.on("click", _vfx_click)
    # İlk açılışta prefs'teki durumu uygula (kapalıysa body sınıfı ekle)
    if not is_on[0]:
        _vfx_apply(False)
    return is_on


def _settings_toggle(key: str, label: str, hint: str, initial: bool, prefs: dict):
    """Accessible preference switch; persist immediately and mirror legacy keys."""
    with ui.element("div").classes("nx-setting-row"):
        with ui.element("div").classes("nx-setting-copy"):
            ui.label(label).classes("nx-setting-label")
            if hint:
                ui.label(hint).classes("nx-setting-hint")
        toggle = ui.switch(value=bool(initial)).props("dense")
        toggle.on_value_change(lambda event, pref_key=key: _persist_pref(pref_key, bool(event.value)))
    return toggle


def _num_field(label: str, value):
    """Settings sayfası sayı alanı."""
    with ui.element("div").style("display:flex;flex-direction:column;gap:4px"):
        ui.html(f'<div style="font-size:10px;font-weight:700;color:{C["MUTED"]}">{label}</div>')
        inp = ui.number(value=value).style(
            f"width:100%;background:{C['PANEL']};color:{C['TEXT']};"
            f"border:1px solid {C['BORDER']};border-radius:9px;padding:8px 12px"
        )
    return inp


