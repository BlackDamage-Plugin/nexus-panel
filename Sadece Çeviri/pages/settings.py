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
    "protect_positioning", "collapse_animation_frames", "romaji_block",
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

    with ui.element("div").classes("page-header"):
        ui.html('<div class="ph-title">⚙️ Ayarlar</div>')
        ui.html('<div class="ph-sub">Dört bölümde düzenli çeviri, ASS, sözlük ve sistem tercihleri</div>')

    def persist_pref(key, value):
        current = get_prefs()
        current[key] = value
        if key == "romaji_block":
            current["skip_romaji_mode"] = bool(value)
        save_prefs(current)

    def pref_number(label, key, default, *, minimum=None, maximum=None, step=None, integer=True, hint=""):
        with ui.element("div").classes("nx-pref-field"):
            ui.label(label).classes("nx-pref-label")
            number = ui.number(
                value=prefs.get(key, default), min=minimum, max=maximum, step=step,
            ).props("outlined dense").classes("nx-pref-input")
            if hint:
                ui.label(hint).classes("nx-pref-hint")
            def save_number(event, _key=key, _widget=number, _integer=integer):
                raw = getattr(event, "value", None)
                if raw is None:
                    raw = _widget.value
                if raw is None:
                    return
                try:
                    value = int(float(raw)) if _integer else float(raw)
                except (TypeError, ValueError):
                    return
                persist_pref(_key, value)
                if _key == "max_retries":
                    cfg = load_trans_cfg()
                    cfg["max_retries"] = value
                    save_trans_cfg(cfg)
                elif _key == "batch_size":
                    cfg = load_trans_cfg()
                    cfg["batch_size"] = value
                    save_trans_cfg(cfg)
            number.on("change", save_number)
        return number

    def section_title(number, title, subtitle):
        with ui.element("div").classes("nx-step-heading"):
            ui.html(f'<span class="nx-step-number">{number}</span>')
            with ui.element("div"):
                ui.html(f'<div class="nx-step-title">{title}</div>')
                ui.html(f'<div class="nx-step-subtitle">{subtitle}</div>')

    with ui.element("div").classes("nx-settings-grid"):
        # 1 — Çeviri ve dil kuralları
        with ui.element("section").classes("card nx-pref-card"):
            section_title("1", "Çeviri &amp; Dil Kuralları", "Diyalog tonu, dil filtresi ve satır davranışı")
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
            ).props("outlined dense").classes("nx-pref-input")
            line_merge.on_value_change(lambda event: persist_pref("line_merge_mode", event.value))

        # 2 — ASS, vektör ve şarkı motorları
        with ui.element("section").classes("card nx-pref-card"):
            section_title("2", "ASS/Vektör &amp; Şarkı Motorları", "Biçimlendirme, işaretler ve şarkı sözleri")
            # Bu UI sürümünde clean_complex_effects için ng_config varsayılanı veya
            # çalışan bir prefs tüketicisi yok; sahte bir prefs anahtarı yazmıyoruz.
            ui.html('<div class="nx-settings-note"><b>Efekt &amp; vektör temizliği</b><br>Güvenli ASS sanitizasyonu varsayılan işleyiştedir; bu sürümde ayrı aç/kapat tercihi tanımlı değil.</div>')
            for key, label, hint in (
                ("use_song_lyrics_pass", "Şarkı sözü geçişi", "Şarkı satırları için ayrı şiirsel çeviri geçişini kullanır."),
                ("translate_song_lyrics", "Şarkı sözlerini çevir", "Şarkı sözü satırlarının hedef dile çevrilmesine izin verir."),
                ("protect_positioning", "ASS konumlarını koru", "\\pos/\\move gibi ASS yerleşim denetimlerini korur."),
                ("collapse_animation_frames", "Animasyon karelerini birleştir", "Ardışık eş animasyon karelerini tek çeviri adayı yapar."),
                ("romaji_block", "Romaji satırlarını atla", "Romaji/hece satırlarının normal diyalog gibi çevrilmesini önler."),
                ("use_style_suffix_detection", "Stil suffix algılama", "EN/JP/KARA stil etiketlerini içerik sınıflandırmasında kullanır."),
            ):
                _settings_toggle(key, label, hint, prefs.get(key, True), prefs)
            _settings_toggle("force_no_style", "Stil ipuçlarını yok say", "Stil yerine yalnızca satır içeriğini değerlendirir.", prefs.get("force_no_style", False), prefs)

        # 3 — Terim tabanı, wiki ve bölüm bağlamı
        with ui.element("section").classes("card nx-pref-card"):
            section_title("3", "Sözlük, Wiki &amp; Bölüm Bağlamı", "Medya türü ve tutarlı adlandırma")
            content_type = ui.select(
                options={"auto": "Otomatik", "anime": "Anime", "series": "Dizi", "movie": "Film"},
                value=prefs.get("content_type", "auto"), label="İçerik türü",
            ).props("outlined dense").classes("nx-pref-input")
            content_type.on_value_change(lambda event: persist_pref("content_type", event.value))
            for key, label, hint in (
                ("content_detect", "İçerik türünü algıla", "Dosya ve medya bağlamından tür tespiti yapar."),
                ("use_fandom_glossary", "Wiki/Fandom sözlüğü", "Wiki kaynaklı karakter ve terim eşleştirmelerini kullanır."),
                ("use_episode_context", "Bölüm bağlamı", "Bölümler arasında onaylı terminoloji bağlamını taşır."),
                ("hentai_glossary", "Yetişkin içerik sözlüğü", "Yetişkin içerik terim tabanını etkinleştirir."),
            ):
                _settings_toggle(key, label, hint, prefs.get(key, False), prefs)

        # 4 — Hız, batch, arayüz ve kalite
        with ui.element("section").classes("card nx-pref-card nx-pref-card-wide"):
            section_title("4", "Hız, Batch, Arayüz &amp; Kalite/Rapor", "İstek temposu, güvenlik, çıktı ve görünüm")
            with ui.element("div").classes("nx-pref-numbers"):
                pref_number("Byte batch sınırı", "max_byte_batch", 1500, minimum=500, maximum=6000, step=500,
                            hint="Daha büyük değer daha dolu AI paketleri oluşturur.")
                pref_number("Batch arası gecikme (sn)", "batch_delay_seconds", 3, minimum=0, maximum=15, step=0.5, integer=False)
                pref_number("Dosyalar arası gecikme (sn)", "delay_sn", 0, minimum=0, maximum=120, step=1)
                pref_number("Hesap istek limiti / dk", "account_rpm_limit", 20, minimum=1, maximum=200, step=1)
                pref_number("Maksimum tekrar", "max_retries", 6, minimum=1, maximum=15, step=1)
                pref_number("Diyalog batch satır sayısı", "batch_size", 10, minimum=1, maximum=100, step=1)
                pref_number("Maksimum satır uzunluğu", "max_line_length", 65, minimum=40, maximum=150, step=5)
                pref_number("Özel yazı boyutu", "custom_font_size", 80, minimum=40, maximum=200, step=5)
            delay_between_calls = ui.number(value=tcfg.get("delay_between_calls", 0), min=0, max=60, step=0.5).props("outlined dense").classes("nx-pref-input")
            ui.label("API çağrıları arası gecikme (saniye)").classes("nx-pref-hint")
            def save_api_delay(event):
                raw = event.value if getattr(event, "value", None) is not None else delay_between_calls.value
                try:
                    cfg = load_trans_cfg()
                    cfg["delay_between_calls"] = float(raw or 0)
                    save_trans_cfg(cfg)
                except (TypeError, ValueError):
                    return
            delay_between_calls.on("change", save_api_delay)
            ui.label("Yazı boyutu davranışı").classes("nx-pref-label")
            font_mode = ui.select(
                options=["preserve", "normalize", "custom"],
                value=prefs.get("font_size_mode", "preserve"),
            ).props("outlined dense").classes("nx-pref-input")
            font_mode.on_value_change(lambda event: persist_pref("font_size_mode", event.value))
            for key, label, hint, default in (
                ("qa_rescue_pass", "QA kurtarma", "Son QA taramasında güvenli, eksik çevirileri kurtarır.", True),
                ("qa_rescue_signs", "İşaret satırlarını kurtar", "QA kurtarmasının güvenli işaret satırlarında çalışmasına izin verir.", True),
                ("rescue_pass", "Satır-içi kurtarma", "Başarısız kalan uygun satırlar için kurtarma geçişi yapar.", True),
                ("generate_html_report", "HTML kalite raporu", "Çeviri tamamlanınca kalite raporu üretir.", True),
                ("validate_cps_cpl", "CPS/CPL doğrulaması", "Okuma hızı ve satır uzunluğunu doğrular.", True),
                ("check_timing_overlaps", "Zamanlama çakışmalarını denetle", "Üst üste binen altyazı zamanlarını raporlar.", True),
                ("write_language_header", "ASS dil başlığı yaz", "Çıktı dosyasına hedef dil bilgisini ekler.", True),
                ("fail_safe_translation", "Fail-safe yayın koruması", "Hiç satır çevrilemezse mevcut çıktının üzerine yazmayı engeller.", False),
                ("cps_shorten", "CPS kısaltma", "Aşırı hızlı okunacak satırları kısaltma adayı yapar.", False),
                ("clean_sub", "Altyazı temizliği", "Çeviri öncesi etkinleştirilmiş altyazı temizleme adımlarını çalıştırır.", True),
            ):
                _settings_toggle(key, label, hint, prefs.get(key, default), prefs)

            ui.label("Arayüz tercihleri").classes("nx-pref-label")
            ui_sound = ui.switch("Bildirim sesleri", value=prefs.get("ui_sound", True))
            ui_sound.on_value_change(lambda event: _save_ui_sound(event.value))
            try:
                import sys as _sys
                _app_mod = _sys.modules.get("ng_app")
                _theme_defs = getattr(_app_mod, "THEME_DEFS", {})
            except Exception:
                _app_mod, _theme_defs = None, {}
            if not _theme_defs:
                _theme_defs = {"nexus": {"name": "Nexus"}, "sakura": {"name": "Sakura"},
                               "cyber": {"name": "Cyber"}, "midnight": {"name": "Midnight"},
                               "ember": {"name": "Ember"}, "arctic": {"name": "Arctic"},
                               "neontokyo": {"name": "Neon Tokyo"}, "goldrush": {"name": "Gold Rush"},
                               "bloodmoon": {"name": "Blood Moon"}}
            theme_select = ui.select(
                options={key: value["name"] for key, value in _theme_defs.items()},
                value=prefs.get("ui_theme", "nexus"), label="Renk teması",
            ).props("outlined dense").classes("nx-pref-input")
            def save_theme(event):
                theme_id = event.value
                if not theme_id:
                    return
                persist_pref("ui_theme", theme_id)
                if _app_mod and hasattr(_app_mod, "apply_theme_js"):
                    _app_mod._theme["current"] = theme_id
                    ui.run_javascript(_app_mod.apply_theme_js(theme_id))
                    if getattr(_app_mod, "_sidebar", None) is not None:
                        _app_mod._sidebar.refresh()
            theme_select.on_value_change(save_theme)

            # Mevcut API endpoint, API anahtarı ve prompt işlevleri korunur.
            with ui.expansion("API bağlantısı ve sistem promptu", icon="tune").classes("nx-settings-extra"):
                ui.label("Özel API endpoint").classes("nx-pref-label")
                api_inp = ui.input(
                    placeholder="https://openrouter.ai/api/v1 (boş = varsayılan)",
                    value=tcfg.get("api_url", ""),
                ).props("outlined dense").classes("nx-pref-input")
                def save_api_endpoint(event):
                    cfg = load_trans_cfg()
                    cfg["api_url"] = (event.value or api_inp.value or "").strip()
                    save_trans_cfg(cfg)
                    current = get_prefs()
                    current.pop("api_endpoint", None)
                    save_prefs(current)
                api_inp.on("change", save_api_endpoint)
                api_ok, api_ex = api_counts()
                ui.html(f'<div class="nx-inline-badges"><span class="chip chip-green">✅ {api_ok} Aktif</span><span class="chip chip-red">❌ {api_ex} Tükenmiş</span></div>')
                new_key = ui.input(placeholder="Yeni API anahtarı ekle").props("outlined dense type=password").classes("nx-pref-input")
                with ui.element("div").classes("nx-pref-actions"):
                    def add_key():
                        key = (new_key.value or "").strip()
                        if not key:
                            ui.notify("Anahtar boş.", type="warning")
                            return
                        with open(API_FILE, "a", encoding="utf-8") as key_file:
                            key_file.write(f"\n{key}")
                        new_key.set_value("")
                        ui.notify("API anahtarı eklendi.", type="positive")
                    def reset_exhausted():
                        try:
                            exhausted = []
                            if os.path.exists(EX_FILE):
                                with open(EX_FILE, "r", encoding="utf-8") as exhausted_file:
                                    exhausted = [line.strip() for line in exhausted_file if line.strip()]
                            if exhausted:
                                with open(API_FILE, "a", encoding="utf-8") as key_file:
                                    for key in exhausted:
                                        key_file.write(f"\n{key}")
                                with open(EX_FILE, "w", encoding="utf-8"):
                                    pass
                                ui.notify(f"{len(exhausted)} anahtar geri yüklendi.", type="positive")
                            else:
                                ui.notify("Tükenmiş anahtar yok.", type="info")
                        except Exception as error:
                            record("worker_error", level="WARNING", stage="ui", exc=error)
                            ui.notify("Anahtar işlemi başarısız (ayrıntılar gizli).", type="negative")
                    nbtn("➕ Ekle", click=add_key, size="sm")
                    nbtn("🔄 Tükenmişleri sıfırla", click=reset_exhausted, size="sm", variant="ghost")
                ui.label("Sistem promptu").classes("nx-pref-label")
                prompt_now = _load_prompt_template()
                prompt_ta = ui.textarea(
                    value=(prompt_now.get("system_prompt") or "").strip() or tcfg.get("system_prompt", "")
                ).props("outlined autogrow").classes("nx-pref-input")

            def save_all():
                current = get_prefs()
                current["font_size_mode"] = font_mode.value or "preserve"
                current["custom_font_size"] = int(current.get("custom_font_size", 80) or 80)
                save_prefs(current)
                cfg = load_trans_cfg()
                cfg["api_url"] = (api_inp.value or "").strip()
                cfg["delay_between_calls"] = float(delay_between_calls.value or 0)
                cfg["max_retries"] = int(current.get("max_retries", 6) or 6)
                cfg["batch_size"] = int(current.get("batch_size", 10) or 10)
                cfg["system_prompt"] = prompt_ta.value or ""
                save_trans_cfg(cfg)
                try:
                    with open(_prompt_template_path(), "r", encoding="utf-8") as prompt_file:
                        prompt_data = json.load(prompt_file)
                    if not isinstance(prompt_data, dict):
                        prompt_data = {}
                except Exception:
                    prompt_data = {"_comment": "Otomatik oluşturuldu (settings.py)"}
                prompt_data["system_prompt"] = prompt_ta.value or ""
                try:
                    with open(_prompt_template_path(), "w", encoding="utf-8") as prompt_file:
                        json.dump(prompt_data, prompt_file, ensure_ascii=False, indent=2)
                except Exception as error:
                    record("worker_error", level="WARNING", stage="ui", exc=error)
                ui.notify("Ayarlar kaydedildi ✅", type="positive")
                try:
                    ui.run_javascript("if(window.NexusSound) NexusSound.save();")
                except Exception:
                    pass
            nbtn("💾 Tüm Ayarları Kaydet", click=save_all, size="lg", full=True)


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
    """Settings sayfası toggle satırı — prefs'e anında kaydeder."""
    is_on = [bool(initial)]

    _act_s = "display:inline-flex;align-items:center;gap:6px;padding:5px 14px;border-radius:99px;cursor:pointer;transition:all 0.2s;font-size:11px;font-weight:600;background:color-mix(in srgb,var(--accent1) 20%,transparent);border:1px solid color-mix(in srgb,var(--accent1) 55%,transparent);color:var(--accent1)"
    _ina_s = f"display:inline-flex;align-items:center;gap:6px;padding:5px 14px;border-radius:99px;cursor:pointer;transition:all 0.2s;font-size:11px;font-weight:600;background:{C['PANEL']};border:1px solid {C['BORDER']};color:{C['MUTED']}"
    _dot_a = '<span style="width:6px;height:6px;border-radius:50%;background:var(--accent1);flex-shrink:0"></span>'
    _dot_i = f'<span style="width:6px;height:6px;border-radius:50%;background:{C["MUTED"]};flex-shrink:0"></span>'

    with ui.element("div").style(
        f"border-radius:10px;padding:10px 14px;margin-bottom:8px;"
        f"background:{C['PANEL']};border:1px solid {C['BORDER']};"
        "display:flex;align-items:center;justify-content:space-between;gap:10px"
    ):
        with ui.element("div").style("flex:1"):
            ui.html(f'<div style="font-size:12px;font-weight:600;color:{C["TEXT"]}">{label}</div>')
            if hint:
                ui.html(f'<div style="font-size:10px;color:{C["MUTED"]};margin-top:2px">{hint}</div>')

        chip = ui.html(
            f'<div style="{_act_s if is_on[0] else _ina_s}">'
            f'{_dot_a if is_on[0] else _dot_i}'
            f'{"Açık" if is_on[0] else "Kapalı"}</div>'
        )

        def _toggle(c=chip, k=key, v=is_on, a=_act_s, i=_ina_s, da=_dot_a, di=_dot_i):
            from ng_config import save_prefs as _s; from pages.helpers import get_prefs as _l
            v[0] = not v[0]
            p = _l(); p[k] = v[0]
            # FIX6: pipeline romaji_block AND skip_romaji_mode ister — ikisini birlikte yaz
            if k == "romaji_block":
                p["skip_romaji_mode"] = v[0]
            _s(p)
            c.set_content(
                f'<div style="{a if v[0] else i}">'
                f'{da if v[0] else di}'
                f'{"Açık" if v[0] else "Kapalı"}</div>'
            )
        chip.on("click", _toggle)
    return chip


def _num_field(label: str, value):
    """Settings sayfası sayı alanı."""
    with ui.element("div").style("display:flex;flex-direction:column;gap:4px"):
        ui.html(f'<div style="font-size:10px;font-weight:700;color:{C["MUTED"]}">{label}</div>')
        inp = ui.number(value=value).style(
            f"width:100%;background:{C['PANEL']};color:{C['TEXT']};"
            f"border:1px solid {C['BORDER']};border-radius:9px;padding:8px 12px"
        )
    return inp


