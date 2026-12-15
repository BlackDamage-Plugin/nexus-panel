"""Local, read-only view of the privacy-filtered diagnostic journal."""
import os
from nicegui import ui
from ng_config import C
from nexus_diagnostics import (diagnostics_enabled, display_event, logs_dir,
                               recent_events, MAX_AGE_DAYS, MAX_FILE_BYTES,
                               MAX_LOG_FILES, BACKUP_COUNT)
from pages.helpers import nbtn


def build_diagnostics():
    with ui.element("div").classes("page-header"):
        ui.html('<div class="ph-title">🩺 Tanılama Günlüğü</div>')
        ui.html('<div class="ph-sub">Uygulama, çeviri ve arka plan işçilerinin kalıcı olay kayıtları</div>')

    with ui.element("div").style("padding:16px 28px 28px;display:flex;flex-direction:column;gap:14px"):
        with ui.element("div").classes("card card-cyan"):
            ui.label("Kayıt Durumu ve Gizlilik").classes("card-title").style(f"color:{C['CYAN']}")
            enabled = diagnostics_enabled()
            with ui.element("div").style("display:flex;gap:8px;align-items:center;flex-wrap:wrap"):
                ui.label("Etkin" if enabled else "Devre dışı").classes("chip chip-green" if enabled else "chip chip-yellow")
                ui.label("Kayıt durumu: etkin" if enabled else
                         "Kayıt durumu: devre dışı (veri klasörü yazılamıyor olabilir)").style(
                             f"color:{C['GREEN'] if enabled else C['YELLOW']};font-weight:700")
            ui.label(f"Yerel klasör: {logs_dir()}").style(
                f"color:{C['TEXT']};font-family:Consolas,monospace;font-size:12px;word-break:break-all")
            ui.label(
                "Dosyalar işlem başına döner (her biri en çok "
                f"{MAX_FILE_BYTES // 1024} KiB + {BACKUP_COUNT} yedek); "
                f"yaklaşık {MAX_LOG_FILES} dosya / {MAX_AGE_DAYS} gün saklanır. "
                "Çalışan işlemlerin dosyaları silinmez. Kayıtlar yalnızca bu bilgisayardadır; "
                "otomatik gönderilmez. Ham konsol çıktısı, altyazı, dosya yolu, istek ve "
                "anahtarlar bu tanılama dosyalarına yazılmaz."
            ).style(f"font-size:11px;color:{C['MUTED']};line-height:1.5;margin-top:6px")
            ui.label(
                "Çıkış kodu 0 yalnızca işçinin normal kapandığını gösterir; "
                "önceki bir hazırlık uyarısı tek başına sonraki bir çıkış kodu 1'in nedeni değildir. "
                "Ayrıntı için aynı run değerine sahip olayları ve o anki canlı logu birlikte inceleyin."
            ).style(f"font-size:11px;color:{C['MUTED']};line-height:1.5;margin-top:6px")

        with ui.element("div").style("display:flex;gap:10px;align-items:center;flex-wrap:wrap"):
            level = ui.select({"WARNING": "Uyarı ve hatalar", "ERROR": "Yalnızca hatalar",
                               "INFO": "Tüm olaylar"}, value="WARNING", label="Göster").style(
                                   "min-width:200px")
            nbtn("🔄 Yenile", click=lambda: refresh(), variant="ghost", size="sm")
            if os.name == "nt":
                def open_folder():
                    try:
                        logs_dir().mkdir(parents=True, exist_ok=True)
                        os.startfile(logs_dir())
                    except OSError:
                        ui.notify("Tanılama klasörü açılamadı.", type="negative")
                nbtn("📂 Klasörü Aç", click=open_folder, variant="ghost", size="sm")

        with ui.element("div").classes("card").style("max-height:65vh;overflow:auto") as entries:
            ui.label("Son Olaylar").classes("card-title").style(f"color:{C['TEXT']}")

        def refresh():
            items = recent_events(limit=100, min_level=level.value)
            entries.clear()
            with entries:
                ui.label("Son Olaylar").classes("card-title").style(f"color:{C['TEXT']}")
                if not items:
                    ui.label("Bu filtreye uygun kayıt yok.").style(f"color:{C['MUTED']}")
                else:
                    for item in reversed(items):
                        ui.label(display_event(item)).style(
                            f"font-family:Consolas,monospace;font-size:11px;white-space:pre-wrap;"
                            f"word-break:break-word;border-bottom:1px solid {C['BORDER']};padding:5px 0;"
                            f"color:{C['RED'] if item.get('level') in ('ERROR', 'CRITICAL') else C['MUTED']}")

        level.on("update:model-value", lambda _: refresh())
        refresh()
