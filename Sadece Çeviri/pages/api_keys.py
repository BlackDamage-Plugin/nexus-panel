"""
pages/api_keys.py
=================
API anahtarları yönetimi.
"""
import os, json, html
from nicegui import ui
from ng_config import (
    C, load_prefs, save_prefs, load_trans_cfg, save_trans_cfg,
    api_counts, REPORT_DIR, REPORTS_CENTRAL_DIR, collect_html_reports,
    API_FILE, EX_FILE, PREFS_FILE, TRANS_CFG, PARENT_DIR, BASE_DIR
)
from pages.helpers import get_prefs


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


def _mask_key(k: str) -> str:
    return k[:12] + "••••••••" + k[-4:] if len(k) > 18 else k[:6] + "••••"


def build_api_keys():
    from ng_config import API_FILE, EX_FILE

    def _read_keys(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return [l.strip() for l in f if l.strip()]
        except Exception:
            return []

    def _save_keys(path, keys):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(keys))

    def _provider_of(key: str) -> str:
        if key.startswith("sk-or-"):
            return "openrouter"
        if key.startswith("AIza"):
            return "gemini"
        return "other"

    @ui.refreshable
    def _page_body():
        active_keys  = _read_keys(API_FILE)
        exhaust_keys = _read_keys(EX_FILE)
        total        = len(active_keys) + len(exhaust_keys)
        health_pct   = round(len(active_keys) / total * 100) if total > 0 else 0

        # ── Bilgi notu ─────────────────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            with ui.element("div").classes("nx-card-header"):
                ui.html('<div class="nx-card-title">🔑 Sağlayıcı Anahtarları</div>')
                if active_keys:
                    _badge("Bağlı", "is-ok")
                else:
                    _badge("Eksik", "is-warn")
                health_kind = "is-ok" if health_pct >= 60 else ("is-warn" if health_pct >= 30 else "is-err")
                _badge(f"API Sağlığı %{health_pct}", health_kind)
            ui.label(
                "Bu sayfa OpenRouter (sk-or-...) ve Google Gemini (AIza...) anahtarlarını yönetir (api_keys.txt). "
                "OpenAI Uyumlu / özel endpoint anahtarlarını ve model ayarlarını Çeviri sayfasındaki sağlayıcı panelinden girin. "
                "Antigravity anahtarı da Çeviri sayfasındaki Antigravity panelinden yönetilir."
            ).classes("nx-card-desc")

        # ── Sağlayıcı kartları (Ayarlar standardı, .nx-grid-2) ─────────────────
        def _provider_card(title, sub, keys, provider_id):
            with ui.element("section").classes("nx-card"):
                with ui.element("div").classes("nx-card-header"):
                    ui.html(f'<div class="nx-card-title">{title}</div>')
                    _badge("Bağlı" if keys else "Eksik", "is-ok" if keys else "is-warn")
                ui.label(sub).classes("nx-card-desc")
                if keys:
                    ui.html(f'<div class="nx-provider-input">{html.escape(_mask_key(keys[0]))}</div>')
                else:
                    ui.html('<div class="nx-provider-input">Tanımlı anahtar yok</div>')

                with ui.element("div").classes("nx-field-group"):
                    ui.label("Yeni anahtar").classes("nx-field-caption")
                    new_inp = ui.input(placeholder="Enter provider API key", password=True).classes("nx-fill")

                    def _do_add(inp=new_inp, pid=provider_id):
                        k = inp.value.strip()
                        if not k:
                            ui.notify("Anahtar boş!", type="warning"); return
                        existing = _read_keys(API_FILE)
                        if k in existing:
                            ui.notify("Bu anahtar zaten mevcut!", type="warning"); return
                        existing.append(k)
                        _save_keys(API_FILE, existing)
                        inp.set_value("")
                        ui.notify("✅ Anahtar eklendi", type="positive")
                        _page_body.refresh()

                    _btn("💾 Kaydet", click=_do_add, variant="primary")

                with ui.expansion("Gelişmiş Ayarlar", icon="settings").classes("nx-advanced-options"):
                    def _copy_all(keys=list(keys)):
                        txt = "\n".join(keys)
                        ui.run_javascript(f'navigator.clipboard.writeText({json.dumps(txt, ensure_ascii=True)})')
                        ui.notify(f"📋 {len(keys)} anahtar kopyalandı", type="positive", timeout=2000)
                    with ui.element("div").classes("nx-wrap-row"):
                        _btn("📋 Tümünü Kopyala", click=_copy_all, variant="secondary")
                    if not keys:
                        with ui.element("div").classes("nx-empty-state"):
                            ui.html("<div>Bu sağlayıcı için kayıtlı anahtar yok</div>")
                    else:
                        for idx, k in enumerate(keys):
                            with ui.element("div").classes("nx-setting-row"):
                                with ui.element("div").classes("nx-setting-copy"):
                                    ui.html(f'<div class="nx-setting-label">{html.escape(_mask_key(k))}</div>')
                                    ui.label(f"#{idx+1}").classes("nx-setting-hint")
                                def _del_key(i=idx, all_k=list(keys)):
                                    all_k.pop(i)
                                    kept = [x for x in _read_keys(API_FILE)
                                            if x not in keys or x in all_k]
                                    _save_keys(API_FILE, kept)
                                    ui.notify("🗑️ Anahtar silindi", type="warning", timeout=2000)
                                    _page_body.refresh()
                                _btn("✕", click=_del_key, variant="danger")

        with ui.element("div").classes("nx-grid-2"):
            _or_keys = [k for k in active_keys if _provider_of(k) == "openrouter"]
            _gm_keys = [k for k in active_keys if _provider_of(k) == "gemini"]
            _provider_card("OpenRouter", "sk-or-… ile başlayan anahtarlar — LLM sağlayıcısı.",
                           _or_keys, "openrouter")
            _provider_card("Google Gemini", "AIza… ile başlayan anahtarlar — Google AI modelleri.",
                           _gm_keys, "gemini")

        _other_keys = [k for k in active_keys if _provider_of(k) == "other"]
        if _other_keys:
            with ui.element("section").classes("nx-card"):
                with ui.element("div").classes("nx-card-header"):
                    ui.html(f'<div class="nx-card-title">📦 Diğer Anahtarlar ({len(_other_keys)})</div>')
                    _badge("Bağlı", "is-ok")
                with ui.column():
                    for idx, k in enumerate(_other_keys):
                        with ui.element("div").classes("nx-setting-row"):
                            with ui.element("div").classes("nx-setting-copy"):
                                ui.html(f'<div class="nx-setting-label">{html.escape(_mask_key(k))}</div>')
                                ui.label(f"#{idx+1}").classes("nx-setting-hint")
                            def _del_other(i=idx, all_k=list(_other_keys)):
                                target = all_k[i]
                                removed = [False]
                                kept = []
                                for x in _read_keys(API_FILE):
                                    if not removed[0] and x == target:
                                        removed[0] = True
                                        continue
                                    kept.append(x)
                                _save_keys(API_FILE, kept)
                                ui.notify("🗑️ Anahtar silindi", type="warning", timeout=2000)
                                _page_body.refresh()
                            _btn("✕", click=_del_other, variant="danger")

        # ── Stat kartları ──────────────────────────────────────────────────────
        with ui.element("div").classes("nx-grid-3"):
            for icon, label, value, kind, hint in (
                ("✅", "Aktif Anahtarlar", len(active_keys), "is-ok", "Kullanıma hazır"),
                ("❌", "Tükenmiş", len(exhaust_keys), "is-err", "Kota doldu"),
                ("🔢", "Toplam", total, "is-info", "Kayıtlı anahtar"),
            ):
                with ui.element("div").classes("nx-card"):
                    with ui.element("div").classes("nx-card-header"):
                        ui.html(f'<div class="nx-card-title">{icon} {label}</div>')
                    _badge(str(value), kind)
                    ui.label(hint).classes("nx-card-desc")

        # ── Aktif / tükenmiş listeler ──────────────────────────────────────────
        with ui.element("div").classes("nx-grid-2"):
            with ui.element("section").classes("nx-card"):
                with ui.element("div").classes("nx-card-header"):
                    ui.html(f'<div class="nx-card-title">✅ Aktif Anahtarlar ({len(active_keys)})</div>')
                    def _copy_all_active(keys=list(active_keys)):
                        txt = "\n".join(keys)
                        ui.run_javascript(f'navigator.clipboard.writeText({json.dumps(txt, ensure_ascii=True)})')
                        ui.notify(f"📋 {len(keys)} anahtar kopyalandı", type="positive", timeout=2000)
                    _btn("📋 Tümünü Kopyala", click=_copy_all_active, variant="secondary")

                if not active_keys:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Henüz aktif anahtar yok</div>")
                else:
                    with ui.column():
                        for idx, k in enumerate(active_keys):
                            masked = _mask_key(k)
                            with ui.element("div").classes("nx-setting-row"):
                                with ui.element("div").classes("nx-setting-copy"):
                                    with ui.element("div").classes("nx-inline-row"):
                                        _badge("●", "is-ok")
                                        ui.html(f'<div class="nx-setting-label">{html.escape(masked)}</div>')
                                    ui.label(f"#{idx+1}").classes("nx-setting-hint")
                                def _del_active(i=idx, all_k=list(active_keys)):
                                    all_k.pop(i)
                                    _save_keys(API_FILE, all_k)
                                    ui.notify("🗑️ Anahtar silindi", type="warning", timeout=2000)
                                    _page_body.refresh()
                                _btn("✕", click=_del_active, variant="danger")

            with ui.element("section").classes("nx-card"):
                with ui.element("div").classes("nx-card-header"):
                    ui.html(f'<div class="nx-card-title">❌ Tükenmiş Anahtarlar ({len(exhaust_keys)})</div>')
                if not exhaust_keys:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Tükenmiş anahtar yok 🎉</div>")
                else:
                    with ui.column():
                        for k in exhaust_keys:
                            masked = _mask_key(k)
                            with ui.element("div").classes("nx-setting-row"):
                                with ui.element("div").classes("nx-setting-copy"):
                                    with ui.element("div").classes("nx-inline-row"):
                                        _badge("●", "is-err")
                                        ui.html(f'<div class="nx-setting-label">{html.escape(masked)}</div>')

        # ── Yönetim işlemleri ─────────────────────────────────────────────────
        with ui.element("section").classes("nx-card"):
            with ui.element("div").classes("nx-card-header"):
                ui.html('<div class="nx-card-title">🔧 Yönetim İşlemleri</div>')

            def _reset_ex():
                ex = _read_keys(EX_FILE)
                if not ex:
                    ui.notify("Tükenmiş anahtar yok", type="info"); return
                act = _read_keys(API_FILE)
                act.extend(ex)
                _save_keys(API_FILE, act)
                _save_keys(EX_FILE, [])
                ui.notify(f"♻️ {len(ex)} anahtar geri yüklendi", type="positive")
                _page_body.refresh()

            def _clear_ex():
                ex = _read_keys(EX_FILE)
                if not ex:
                    ui.notify("Tükenmiş anahtar yok", type="info"); return
                _save_keys(EX_FILE, [])
                ui.notify(f"🗑️ {len(ex)} tükenmiş anahtar silindi", type="warning")
                _page_body.refresh()

            def _clear_all_active():
                act = _read_keys(API_FILE)
                if not act:
                    ui.notify("Aktif anahtar yok", type="info"); return
                _save_keys(API_FILE, [])
                ui.notify(f"⚠️ {len(act)} aktif anahtar silindi", type="negative")
                _page_body.refresh()

            def _refresh_page():
                _page_body.refresh()
                ui.notify("🔄 Sayfa yenilendi", type="info", timeout=1500)

            with ui.element("div").classes("nx-wrap-row"):
                _btn("♻️  Tükenmişleri Geri Yükle", click=_reset_ex, variant="secondary")
                _btn("🔄  Sayfayı Yenile", click=_refresh_page, variant="secondary")
                _btn("🗑️  Tükenmişleri Sil", click=_clear_ex, variant="danger")
            ui.label("Tükenmiş tüm anahtarları tekrar aktif listeye taşır / tükenmiş listesini kalıcı olarak temizler.").classes("nx-card-desc")

        # ── Tehlikeli bölge (kapalı gelişmiş alan) ────────────────────────────
        with ui.expansion("⚠️ Tehlikeli Bölge", icon="warning").classes("nx-advanced-options"):
            ui.label("Bu işlem geri alınamaz!").classes("nx-card-desc")
            _btn("💣  Tüm Aktif Anahtarları Sil", click=_clear_all_active, variant="danger", full=True)

        # ── Gelişmiş ayarlar ──────────────────────────────────────────────────
        with ui.expansion("Gelişmiş Ayarlar", icon="settings").classes("nx-advanced-options"):
            # Toplu ekleme
            ui.html('<div class="nx-card-title">📋 Toplu Ekleme (her satıra bir anahtar)</div>')
            bulk_inp = ui.textarea(placeholder="Enter provider API key").classes("nx-fill")

            def _do_bulk_add():
                raw = bulk_inp.value.strip()
                if not raw:
                    ui.notify("Alan boş!", type="warning"); return
                new_keys = [l.strip() for l in raw.splitlines() if l.strip()]
                existing = _read_keys(API_FILE)
                added = 0
                for k in new_keys:
                    if k not in existing:
                        existing.append(k)
                        added += 1
                _save_keys(API_FILE, existing)
                bulk_inp.set_value("")
                ui.notify(f"✅ {added} yeni anahtar eklendi ({len(new_keys)-added} mükerrer atlandı)", type="positive")
                _page_body.refresh()

            _btn("📋 Toplu Ekle", click=_do_bulk_add, variant="secondary", full=True)

            # FIX65: Özel API Anahtar Dosyası (custom_api_keys_path)
            # CLI'da "Özel API Anahtarı Dosyası Seç" vardı ama GUI'de hiç
            # ayarlanamıyordu; FIX66 ile KeyManager artık prefs'tan okuyor.
            _cakp_cur = get_prefs().get("custom_api_keys_path") or ""
            ui.html('<div class="nx-card-title">📁 Özel Anahtar Dosyası</div>')
            ui.label(
                "Boş = varsayılan (api_keys.txt). Özel dosya seçerseniz çeviri "
                "işlemleri ve anahtar ekleme bu dosyayı kullanır."
            ).classes("nx-card-desc")
            with ui.element("div").classes("nx-wrap-row"):
                _cakp_inp = ui.input(
                    value=_cakp_cur,
                    placeholder="örn. C:/Anahtarlar/api_keys.txt",
                ).classes("nx-fill")
                def _save_cakp():
                    v = (_cakp_inp.value or "").strip().strip('"').strip("'").strip()
                    p = get_prefs()
                    if not v:
                        p.pop("custom_api_keys_path", None)
                        save_prefs(p)
                        ui.notify("Varsayılana (api_keys.txt) sıfırlandı ✅", type="positive")
                    elif os.path.isfile(v):
                        p["custom_api_keys_path"] = v
                        save_prefs(p)
                        ui.notify("Özel dosya ayarlandı — çeviri bu dosyadan anahtar okuyacak ✅",
                                  type="positive")
                    else:
                        ui.notify("Dosya bulunamadı — yol geçerli değil ❌", type="negative")
                        return
                    _page_body.refresh()
                def _reset_cakp():
                    _cakp_inp.set_value("")
                    _save_cakp()
                _btn("💾 Kaydet", click=_save_cakp, variant="primary")
                _btn("↩ Varsayılan", click=_reset_cakp, variant="secondary")

            # Dosya yolları bilgisi
            ui.html('<div class="nx-card-title">📁 Dosya Konumları</div>')
            for lbl, path in [("Aktif Anahtarlar", API_FILE), ("Tükenmiş Anahtarlar", EX_FILE)]:
                ui.label(f"{lbl}: {path}").classes("nx-card-desc")

    # ── Sayfa başlığı ──
    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">🔑 API Anahtarları</div>')
                ui.html('<div class="nx-page-sub">OpenRouter API anahtarlarını yönet — ekle, sil, geri yükle</div>')
        _page_body()


# ════════════════════════════════════════════════════════════════════════════
# 👥  ANTİGRAVİTY HESAPLAR SAYFASI
# ════════════════════════════════════════════════════════════════════════════
