"""Local, read-only view of the privacy-filtered diagnostic journal."""
import os
import html

from nicegui import ui
from ng_config import C
from nexus_diagnostics import (diagnostics_enabled, display_event, logs_dir,
                               recent_events, MAX_AGE_DAYS, MAX_FILE_BYTES,
                               MAX_LOG_FILES, BACKUP_COUNT)


def _btn(label, *, click=None, variant="primary"):
    el = ui.element("button").classes(f"nx-btn nx-btn-{variant}")
    with el:
        ui.html(label)
    if click is not None:
        el.on("click", click)
    return el


def _badge(text, kind="info"):
    return ui.html(f'<span class="nx-badge is-{kind}">{html.escape(str(text))}</span>')


def build_diagnostics():
    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">🩺 Tanılama Günlüğü</div>')
                ui.html('<div class="nx-page-sub">Uygulama, çeviri ve arka plan işçilerinin kalıcı olay kayıtları</div>')

        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Kayıt Durumu ve Gizlilik</div>')
            enabled = diagnostics_enabled()
            with ui.element("div").classes("nx-wrap-row"):
                _badge("Etkin" if enabled else "Devre dışı", "is-ok" if enabled else "is-warn")
            ui.label("Kayıt durumu: etkin" if enabled else
                     "Kayıt durumu: devre dışı (veri klasörü yazılamıyor olabilir)").classes("nx-card-desc")
            ui.label(f"Yerel klasör: {logs_dir()}").classes("nx-card-desc")
            ui.label(
                "Dosyalar işlem başına döner (her biri en çok "
                f"{MAX_FILE_BYTES // 1024} KiB + {BACKUP_COUNT} yedek); "
                f"yaklaşık {MAX_LOG_FILES} dosya / {MAX_AGE_DAYS} gün saklanır. "
                "Çalışan işlemlerin dosyaları silinmez. Kayıtlar yalnızca bu bilgisayardadır; "
                "otomatik gönderilmez. Ham konsol çıktısı, altyazı, dosya yolu, istek ve "
                "anahtarlar bu tanılama dosyalarına yazılmaz."
            ).classes("nx-card-desc")
            ui.label(
                "Çıkış kodu 0 yalnızca işçinin normal kapandığını gösterir; "
                "önceki bir hazırlık uyarısı tek başına sonraki bir çıkış kodu 1'in nedeni değildir. "
                "Ayrıntı için aynı run değerine sahip olayları ve o anki canlı logu birlikte inceleyin."
            ).classes("nx-card-desc")

        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Filtre</div>')
            with ui.element("div").classes("nx-wrap-row"):
                level = ui.select({"WARNING": "Uyarı ve hatalar", "ERROR": "Yalnızca hatalar",
                                   "INFO": "Tüm olaylar"}, value="WARNING", label="Göster")
                _btn("🔄 Yenile", click=lambda: refresh(), variant="secondary")
                if os.name == "nt":
                    def open_folder():
                        try:
                            logs_dir().mkdir(parents=True, exist_ok=True)
                            os.startfile(logs_dir())
                        except OSError:
                            ui.notify("Tanılama klasörü açılamadı.", type="negative")
                    _btn("📂 Klasörü Aç", click=open_folder, variant="secondary")

        with ui.element("section").classes("nx-card") as entries:
            ui.html('<div class="nx-card-title">Son Olaylar</div>')

        def refresh():
            items = recent_events(limit=100, min_level=level.value)
            entries.clear()
            with entries:
                ui.html('<div class="nx-card-title">Son Olaylar</div>')
                if not items:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Bu filtreye uygun kayıt yok.</div>")
                else:
                    for item in reversed(items):
                        ui.label(display_event(item)).style(
                            "font-family:Consolas,monospace;font-size:11px;white-space:pre-wrap;"
                            "word-break:break-word;padding:5px 0")

        level.on("update:model-value", lambda _: refresh())
        refresh()
