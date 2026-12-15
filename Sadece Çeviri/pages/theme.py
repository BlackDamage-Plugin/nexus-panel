"""
pages/theme.py
==============
Tema ve arkaplan ayarları.
"""
import os, json, sys
from nicegui import ui
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR
)
from pages.helpers import get_prefs, nbtn
from nexus_diagnostics import record
from pages.settings import _vfx_toggle


def _resolve_ng_app():
    """Resolve the running ng_app entrypoint without double-importing or failing in frozen EXEs."""
    mod = sys.modules.get("ng_app")
    if mod is not None and hasattr(mod, "THEME_DEFS"):
        return mod
    main_mod = sys.modules.get("__main__")
    if main_mod is not None and hasattr(main_mod, "THEME_DEFS"):
        return main_mod
    import ng_app as mod
    return mod


# ── TEMA & SES sayfası ────────────────────────────────────────────────────────
def build_theme_page():
    _app_mod = _resolve_ng_app()
    THEME_DEFS = _app_mod.THEME_DEFS
    _theme = _app_mod._theme
    _sound = _app_mod._sound
    _sidebar = _app_mod._sidebar
    apply_theme_js = _app_mod.apply_theme_js
    _content = getattr(_app_mod, "_content", None)
    from ng_config import load_prefs, save_prefs

    cur = _theme.get("current", "nexus")
    if cur not in THEME_DEFS:
        cur = "nexus"
        _theme["current"] = cur

    with ui.element("main").classes("nx-page nx-theme-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">Tema &amp; Ses Ayarları</div>')
                ui.html('<div class="nx-page-sub">Renk paleti, görsel efektler ve ses sistemi.</div>')

        # ── Tema kartları ──
        with ui.element("section").classes("nx-card"):
            ui.html(f'<div class="nx-card-title">🎨 RENK PALETİ — {len(THEME_DEFS)} TEMA</div>')
            ui.html('<div class="nx-card-desc">Bir temaya tıklayarak tüm arayüz renklerini anında değiştirin.</div>')
            with ui.element("div").classes("nx-theme-grid"):
                for tid, td in THEME_DEFS.items():
                    is_t = (tid == cur)

                    def set_theme(t=tid):
                        _theme["current"] = t
                        td2 = THEME_DEFS[t]
                        p = load_prefs()
                        p["ui_theme"] = t
                        save_prefs(p)
                        ui.run_javascript(f"""
                            {apply_theme_js(t)}

                            // Checkmark'ları güncelle
                            document.querySelectorAll('.theme-check-overlay').forEach(function(el) {{
                                el.style.display = 'none';
                            }});
                            var chk = document.getElementById('theme-check-{t}');
                            if(chk) chk.style.display = 'flex';

                            // Kart border/shadow
                            document.querySelectorAll('.theme-card-wrapper').forEach(function(el) {{
                                el.style.border = '2px solid rgba(255,255,255,0.08)';
                                el.style.boxShadow = '0 4px 12px rgba(0,0,0,0.2)';
                            }});
                            var ac = document.getElementById('theme-card-{t}');
                            if(ac) {{
                                ac.style.border = '2px solid {td2["border"]}';
                                ac.style.boxShadow = '0 0 20px {td2["badge"]}, 0 4px 20px rgba(0,0,0,0.3)';
                            }}

                            // Sidebar AKTİF TEMA badge
                            var badge = document.getElementById('active-theme-badge');
                            if(badge) {{
                                badge.style.borderColor = '{td2["border"]}';
                                badge.style.boxShadow = '0 0 14px {td2["badge"]}';
                            }}
                            var grad = document.getElementById('active-theme-gradient');
                            if(grad) grad.style.background = 'linear-gradient(135deg,{td2["g1"]},{td2["g2"]})';
                            var bg = document.getElementById('active-theme-bg');
                            if(bg) bg.style.background = '{td2["g3"]}';
                            var icon = document.getElementById('active-theme-icon');
                            if(icon) icon.textContent = '{td2["icon"]}';
                            var nm = document.getElementById('active-theme-name');
                            if(nm) nm.textContent = '{td2["name"]}';
                            // Logo .logo-title-gradient class var(--accent1/2) kullanir

                            if(window.NexusSound) NexusSound.themeChange();
                        """)
                        ui.timer(0.15, _sidebar.refresh, once=True)
                        ui.notify(f"Tema: {THEME_DEFS[t]['name']} ✓", type="positive")

                    # Kart wrapper — ID ile
                    chk_display = "flex" if is_t else "none"
                    border_style = td["border"] if is_t else "rgba(255,255,255,0.08)"
                    shadow_style = f"0 0 20px {td['badge']}, 0 4px 20px rgba(0,0,0,0.3)" if is_t else "0 4px 12px rgba(0,0,0,0.2)"

                    # Renk önizleme kartı — tema renkleri dinamik olduğu için .style() korunur
                    with ui.element("div").style(
                        f"border-radius:14px;overflow:hidden;cursor:pointer;"
                        f"border:2px solid {border_style};"
                        f"box-shadow:{shadow_style};"
                        f"transition:all 0.3s cubic-bezier(.4,0,.2,1)"
                    ).props(f'id="theme-card-{tid}"').classes("nx-theme-card theme-card-wrapper").on("click", set_theme):
                        # Gradient banner + checkmark
                        ui.html(
                            f'<div style="height:64px;background:linear-gradient(135deg,{td["g1"]},{td["g2"]});'
                            f'position:relative;display:flex;align-items:center;justify-content:center">'
                            f'<span style="font-size:28px;filter:drop-shadow(0 2px 8px rgba(0,0,0,0.4))">{td["icon"]}</span>'
                            f'<div id="theme-check-{tid}" class="theme-check-overlay" '
                            f'style="display:{chk_display};position:absolute;top:8px;right:10px;'
                            f'background:rgba(255,255,255,0.25);border-radius:50%;width:22px;height:22px;'
                            f'align-items:center;justify-content:center;font-size:13px;font-weight:700">✓</div>'
                            f'</div>'
                        )
                        # İsim & renk bantları
                        ui.html(
                            f'<div style="padding:12px 14px;background:{td["g3"]}">'
                            f'<div style="font-size:14px;font-weight:{"800" if is_t else "600"};'
                            f'color:{"#e2e8f0" if is_t else "#a9b1d6"}">{td["name"]}</div>'
                            f'<div style="font-size:11px;color:#4a4f7a;margin-top:3px">{td["sub"]}</div>'
                            f'<div style="display:flex;gap:6px;margin-top:8px">'
                            f'<div style="width:20px;height:8px;border-radius:99px;background:{td["g1"]}"></div>'
                            f'<div style="width:20px;height:8px;border-radius:99px;background:{td["g2"]}"></div>'
                            f'<div style="flex:1;height:8px;border-radius:99px;background:{td["g3"]};'
                            f'border:1px solid rgba(255,255,255,0.1)"></div>'
                            f'</div></div>'
                        )

        # ── Görsel Efektler ──
        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">✨ GÖRSEL EFEKTLER</div>')
            with ui.element("div").classes("nx-setting-grid"):
                _vfx_toggle("Aurora Arka Plan",      "Animasyonlu neon arka plan efekti", True, "document.body.classList.toggle('no-aurora', !v)")
                _vfx_toggle("Scan-line Overlay",     "İnce CRT tarama çizgileri",         True, "document.body.classList.toggle('no-scanline', !v)")
                _vfx_toggle("Glassmorphism",         "Kartlarda cam efekti + blur",        True, "document.body.classList.toggle('no-glass', !v)")
                _vfx_toggle("3D Kart Hover",         "Hover'da yukarı kalkma animasyonu", True, "document.body.classList.toggle('no-card3d', !v)")
                _vfx_toggle("Sayfa Geçiş Animasyonu","Fade + scale geçiş efekti",         True, "document.body.classList.toggle('no-pageanim', !v)")
                _vfx_toggle("Neon Glow",             "Aktif elemanlarda parlama efekti",  True, "document.body.classList.toggle('no-neon', !v)")

        # ── Ses Sistemi ──
        with ui.element("section").classes("nx-card is-cyan"):
            ui.html('<div class="nx-card-title">🔊 SES SİSTEMİ</div>')
            snd_on = _sound["on"]

            with ui.element("div").classes(
                f"nx-toggle-row mb {'is-ok' if snd_on else 'is-err'}"
            ).on("click", lambda: (
                _sound.update({"on": not _sound["on"]}),
                ui.run_javascript("if(window.NexusSound) NexusSound.toggle();"),
                save_prefs({"ui_sound": _sound["on"]}),   # prefs.json'a kaydet
                ui.notify("Ses açıldı 🔊" if _sound["on"] else "Ses kapatıldı 🔇", type="positive"),
                _sidebar.refresh(),
                _content.refresh() if _content is not None else None,
            )):
                with ui.element("div").classes("nx-toggle-copy"):
                    ui.html(
                        f'<div class="{"nx-sound-title-on" if snd_on else "nx-sound-title-off"}">'
                        f'{"🔊 Ses Sistemi Açık" if snd_on else "🔇 Ses Sistemi Kapalı"}</div>'
                        f'<div class="nx-toggle-hint">Web Audio API &mdash; harici dosya gerekmez</div>'
                    )
                ui.html(
                    f'<div class="nx-switch-track{" is-on" if snd_on else ""}">'
                    f'<div class="nx-switch-knob"></div></div>'
                )

            _SOUNDS = [
                ("click",          "🖱️ Tık",           "Nav & buton tıklaması"),
                ("pageTransition", "🌊 Sayfa Geçişi",  "Swoosh efekti"),
                ("success",        "✅ Başarı",         "Tamamlandı melodisi"),
                ("error",          "❌ Hata",           "Hata uyarısı"),
                ("powerUp",        "⚡ Güç Açılışı",   "Çeviri başlat"),
                ("powerDown",      "🔻 Güç Kapanışı",  "Durdurma efekti"),
                ("notify",         "🔔 Bildirim",       "Yumuşak zil"),
                ("themeChange",    "🎨 Tema",           "Tema chime"),
                ("save",           "💾 Kaydet",         "Ayar kaydetme"),
                ("fetch",          "📡 Veri Çek",       "API çekme"),
            ]
            def _sound_test_panel():
                ui.html('<div class="nx-section-title">SES EFEKTLERİNİ TEST ET</div>')
                with ui.element("div").classes("nx-sound-grid"):
                    for sid, slabel, sdesc in _SOUNDS:
                        with ui.element("div").classes("nx-sound-item"):
                            with ui.element("div"):
                                ui.html(f'<div class="nx-setting-label">{slabel}</div>')
                                ui.html(f'<div class="nx-setting-hint">{sdesc}</div>')
                            def test_sound(s=sid):
                                ui.run_javascript(f"if(window.NexusSound) NexusSound.{s}();")
                            nbtn("▶", click=test_sound, variant="icon", size="sm")

            _expand = getattr(ui, "expansion", None)
            if callable(_expand):
                with _expand("Ses efektlerini test et", icon="tune").classes("nx-advanced-options"):
                    _sound_test_panel()
            else:
                _sound_test_panel()

        # ── Bilgi ──
        with ui.element("section").classes("nx-card nx-theme-info"):
            ui.html(
                '<div class="nx-info-row">'
                '<div class="nx-info-icon">ℹ️</div>'
                '<div>'
                '<div class="nx-info-title">Web Audio API Ses Sistemi</div>'
                '<div class="nx-info-body">'
                'Tüm sesler <strong>Web Audio API</strong> ile üretilir — harici dosya gerekmez, tamamen offline çalışır.<br>'
                'Tema &amp; arka plan tercihlerin <strong class="is-alt">user_preferences.json</strong> dosyasına kaydedilir.'
                '</div></div></div>'
            )

        # ── Özel Arka Plan ──────────────────────────────────────────────────────
        _build_bg_section()


def _build_bg_section():
    """Tema sayfasındaki özel arka plan resmi bölümü."""
    from ng_config import load_prefs, save_prefs

    prefs = load_prefs()
    bg_path    = prefs.get("bg_image_path", "")
    bg_enabled = prefs.get("bg_enabled",    False)
    bg_blur    = prefs.get("bg_blur",       0)
    bg_dark    = prefs.get("bg_dark",       0.55)

    with ui.element("section").classes("nx-card is-purple"):
        ui.html('<div class="nx-card-title">🖼️ ÖZEL ARKA PLAN RESMİ</div>')
        ui.html('<div class="nx-card-desc">Kendi arka plan resminizi seçin; bulanıklık ve karartmayı ayarlayın.</div>')

        # Önizleme çubuğu
        preview_bar = ui.element("div").classes("nx-bg-preview")
        with preview_bar:
            ui.html(
                f'<div id="bg-preview-bar" class="nx-bg-preview-layer{"" if bg_path else " has-image"}">'
                f'<span class="nx-bg-preview-text">'
                f'{"📷 " + bg_path.split(chr(92))[-1] if bg_path else "Henüz resim seçilmedi"}'
                f'</span></div>'
            )

        # Dosya yolu + butonlar
        with ui.element("div").classes("nx-file-pick-row"):
            path_inp = ui.input(
                placeholder="Resim yolu: C:\\Users\\...\\wallpaper.jpg"
            ).classes("nx-path-input nx-path-input-grow")
            path_inp.value = bg_path

            def browse_file():
                try:
                    import tkinter as tk
                    from tkinter import filedialog
                    root = tk.Tk(); root.withdraw(); root.attributes("-topmost", True)
                    chosen = filedialog.askopenfilename(
                        title="Arka Plan Resmi Seç",
                        filetypes=[
                            ("Resim dosyaları", "*.jpg *.jpeg *.png *.webp *.bmp *.gif"),
                            ("Tüm dosyalar",    "*.*"),
                        ]
                    )
                    root.destroy()
                    if chosen:
                        path_inp.value = chosen
                        ui.notify("Arka plan resmi seçildi (ad gizli).", type="positive")
                except Exception as e:
                    record("worker_error", level="WARNING", stage="ui", exc=e)
                    ui.notify("Arka plan işlemi başarısız (ayrıntılar gizli).", type="negative")

            nbtn("📁 GÖZAT", click=browse_file, size="sm")

        # ── Toggle ──
        with ui.element("div").classes(
            f"nx-toggle-row mb {'is-on' if bg_enabled else ''}"
        ) as toggle_row:
            ui.html(
                '<div class="nx-toggle-copy">'
                '<div class="nx-toggle-title">Arka Planı Etkinleştir</div>'
                '<div class="nx-toggle-hint">Seçili resmi uygula</div></div>'
            )
            enabled_state = [bg_enabled]
            toggle_btn = ui.element("button").classes(f"toggle-switch {'on' if bg_enabled else ''}")

            def toggle_enabled(ts=toggle_btn, row=toggle_row, es=enabled_state):
                es[0] = not es[0]
                if es[0]:
                    ts.classes(add="on")
                    row.classes(add="is-on")
                else:
                    ts.classes(remove="on")
                    row.classes(remove="is-on")
            toggle_btn.on("click", toggle_enabled)

        # ── Blur Slider ──
        ui.html(f'<div class="nx-slider-caption">BLUR MİKTARI <span id="blur-val-label">{int(bg_blur)}px</span></div>')
        blur_slider = ui.slider(min=0, max=30, step=1, value=int(bg_blur)).classes("nx-slider-wide")
        blur_slider.on("update:model-value", lambda e: ui.run_javascript(
            "var v=" + str(e.args) + ";var layer=document.getElementById('bg-image-layer');"
            "if(layer&&layer.style.display!=='none'){layer.style.filter='blur('+v+'px)';layer.style.margin='-'+(v*2)+'px';}"
            "var lbl=document.getElementById('blur-val-label');if(lbl)lbl.textContent=v+'px';"
        ))

        # ── Karartma Slider ──
        dark_pct = int(bg_dark * 100)
        ui.html(f'<div class="nx-slider-caption">KARARTMA <span id="dark-val-label">{dark_pct}%</span></div>')
        dark_slider = ui.slider(min=0, max=90, step=5, value=dark_pct).classes("nx-slider-wide last")
        dark_slider.on("update:model-value", lambda e: ui.run_javascript(
            "var v=" + str(e.args) + ";var overlay=document.getElementById('bg-dark-overlay');"
            "if(overlay)overlay.style.background='rgba(0,0,0,'+(v/100)+')'; "
            "var lbl=document.getElementById('dark-val-label');if(lbl)lbl.textContent=v+'%';"
        ))

        # ── Uygula / Temizle ──
        with ui.element("div").classes("nx-btn-row"):
            def apply_bg():
                path = path_inp.value.strip()
                if not path:
                    ui.notify("Önce bir resim seçin!", type="warning")
                    return
                if not os.path.exists(path):
                    ui.notify("Dosya bulunamadı!", type="negative")
                    return
                try:
                    blur_val = int(blur_slider.value)
                    dark_val = round(dark_slider.value / 100.0, 2)

                    # Prefs'e kaydet
                    p = load_prefs()
                    p["bg_image_path"] = path
                    p["bg_enabled"]    = True
                    p["bg_blur"]       = blur_val
                    p["bg_dark"]       = dark_val
                    save_prefs(p)
                    enabled_state[0] = True

                    # /api/bgimage endpoint'i üzerinden yükle (base64 yok!)
                    ui.run_javascript(
                        f"applyBgSettings('/api/bgimage?t='+Date.now(),"
                        f"{blur_val},{dark_val},true);"
                    )
                    ui.notify("✅ Arka plan uygulandı (ad gizli).", type="positive")
                except Exception as e:
                    record("worker_error", level="WARNING", stage="ui", exc=e)
                    ui.notify("Arka plan işlemi başarısız (ayrıntılar gizli).", type="negative")

            def clear_bg():
                p = load_prefs()
                p["bg_image_path"] = ""
                p["bg_enabled"]    = False
                save_prefs(p)
                enabled_state[0] = False
                path_inp.value   = ""
                ui.run_javascript("applyBgSettings(null, 0, 0, false);")
                ui.notify("Arka plan kaldırıldı", type="info")

            apply_btn = nbtn("✅ UYGULA & KAYDET", click=apply_bg)
            apply_btn.classes("nx-btn-grow")
            nbtn("🗑️ TEMİZLE", click=clear_bg, variant="danger")



# ── SETTINGS sayfası ─────────────────────────────────────────────────────────
