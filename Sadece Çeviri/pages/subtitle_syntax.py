"""NiceGUI controls for the shared subtitle-syntax registry and local findings."""
import asyncio

from nicegui import ui

from ng_config import C
from pages.helpers import nbtn
from subtitle_syntax_registry import (
    add_local_marker,
    check_for_updates,
    clear_ass_tag_candidates,
    clear_candidates,
    clear_observations,
    export_proposal,
    get_registry,
    local_ass_tag_candidates,
    local_candidates,
    local_markers,
    local_observations,
    registry_status,
    remove_candidate,
    remove_local_marker,
)

_FORMATS = ("ass", "ssa", "srt", "vtt")
_ISSUE_URL = "https://github.com/BlackDamage-Plugin/nexus-panel/issues/new?template=subtitle-syntax.yml"


def build_subtitle_syntax():
    with ui.element("div").classes("page-header"):
        ui.html('<div class="ph-title">🛡️ Altyazı Kodları &amp; Öğrenme</div>')
        ui.html('<div class="ph-sub">Biçim kodlarını çeviriden ayırır, belirsiz yapıları güvenle korur ve kişisel içerik paylaşmadan ortak kaydın gelişmesine yardımcı olur.</div>')

    with ui.element("div").style("padding:16px 28px 28px;display:flex;flex-direction:column;gap:14px;max-height:calc(100vh - 150px);overflow-y:auto"):
        status_box = ui.element("div").classes("card card-cyan")
        markers_box = ui.element("div").classes("card")
        candidates_box = ui.element("div").classes("card")
        ass_tags_box = ui.element("div").classes("card")
        observations_box = ui.element("div").classes("card")
        rules_box = ui.element("div").classes("card")

        with ui.element("div").classes("card card-cyan"):
            ui.label("Yerel, gizlilik odaklı çalışma").style("font-weight:800;color:" + C["CYAN"])
            ui.label(
                "ASS/SSA biçim blokları ve satır kodları; SRT zamanlama yapısı; WebVTT cue, "
                "etiket ve metadata blokları mevcut güvenli ayrıştırıcıyla korunur. "
                "Belirsiz/bozuk cue çevrilmeden bırakılır. Yerel gözlemler yalnızca biçim ve "
                "sabit güvenlik nedeni sayılarını ve bilinmeyen ASS tag köklerini sayar; tag argümanı, "
                "altyazı metni, dosya adı/yolu, seri adı ve API verisi kaydedilmez veya gönderilmez."
            ).style(f"color:{C['MUTED']};font-size:12px;line-height:1.6")

        with ui.element("div").style("display:flex;gap:8px;flex-wrap:wrap;align-items:center"):
            async def update_registry():
                update_btn.disable()
                try:
                    result = await asyncio.to_thread(check_for_updates)
                    status = result.get("status")
                    if status == "updated":
                        ui.notify(f"Ortak kayıt güncellendi (v{result['version']}).", type="positive")
                    elif status == "up_to_date":
                        ui.notify(f"Kayıt güncel (v{result['version']}).", type="positive")
                    elif status == "not_modified":
                        ui.notify("GitHub kaydı değişmemiş; yerel sürüm korunuyor.", type="info")
                    elif status == "offline":
                        ui.notify("GitHub'a ulaşılamadı; uygulama yerel kayıtla çalışmaya devam ediyor.", type="warning")
                    else:
                        ui.notify(result.get("message", "Güncelleme doğrulanamadı."), type="warning")
                except Exception:
                    ui.notify("Güncelleme kontrolü tamamlanamadı; yerel kayıt korunuyor.", type="warning")
                finally:
                    update_btn.enable()
                    refresh()

            def export_review_file():
                ui.download(export_proposal(), filename="nexus_subtitle_syntax_proposal.json",
                            media_type="application/json")
                ui.notify("Gizlilik filtresinden geçmiş katkı dosyası indirildi; otomatik gönderim yapılmadı.", type="positive")

            update_btn = nbtn("🌐 Ortak kaydı denetle", click=update_registry, size="sm")
            nbtn("📦 Güvenli öneri dosyasını indir", click=export_review_file, variant="ghost", size="sm")
            ui.link("GitHub'da katkı/inceleme aç", _ISSUE_URL, new_tab=True).style(
                f"font-size:11px;color:{C['CYAN']};margin-left:4px")

        with ui.element("div").classes("card"):
            ui.label("Bu bilgisayarda görülen özel kod belirteci").style("font-weight:800;color:" + C["PURPLE"])
            ui.label(
                "Örn. [[TOKEN_NAME]] biçim ailesi otomatik korunur; @@TOKEN_NAME@@ gibi bilinmeyen özel belirteçler "
            "buradan ekleyebilirsin. Yalnızca boşluksuz ve kod biçimindeki tam belirteçler kabul edilir. "
            "Eklediğin belirteç "
                "hemen bu kurulumda korunur; ortak kayda kendiliğinden gönderilmez. Öneri dosyasına "
                "eklemek için dışa aktarabilir ve paylaşmadan önce içeriğini inceleyebilirsin. "
                "Kişisel/özel ad içeren bir belirteci ortak katkıya koyma."
            ).style(f"color:{C['MUTED']};font-size:11px;line-height:1.5;margin:4px 0 10px")
            with ui.element("div").style("display:flex;gap:8px;align-items:center;flex-wrap:wrap"):
                marker_input = ui.input(placeholder="Örn. [[TOKEN_NAME]]").style("min-width:250px")
                dialect_select = ui.select(list(_FORMATS), value=list(_FORMATS), multiple=True,
                                           label="Biçimler").style("min-width:230px")

                def add_marker():
                    value = str(marker_input.value or "").strip()
                    dialects = dialect_select.value or []
                    if not add_local_marker(value, dialects):
                        ui.notify("Belirteç biçimi geçersiz, zaten kayıtlı veya sınır aşıldı.", type="negative")
                        return
                    marker_input.set_value("")
                    ui.notify("Belirteç bu bilgisayarda korumaya alındı.", type="positive")
                    refresh()

                nbtn("➕ Yerel korumaya ekle", click=add_marker, variant="success", size="sm")

        def refresh():
            status_box.clear()
            status = registry_status()
            with status_box:
                with ui.element("div").style("display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center"):
                    with ui.element("div"):
                        ui.label(f"Ortak kayıt v{status['version']}").style(f"font-size:20px;font-weight:900;color:{C['CYAN']}")
                        ui.label(f"Son güncelleme: {status['updated_utc'] or 'paketle gelen kayıt'}").style(f"font-size:11px;color:{C['MUTED']}")
                    for label, value in (("Kurallı biçim ailesi", status["rules"]),
                                         ("Ortak özel belirteç", status["community_markers"]),
                                         ("Bu bilgisayara özel", status["local_markers"]),
                                         ("Yeni belirteç adayı", status["local_candidates"]),
                                         ("Bilinmeyen ASS tag kökü", status["unknown_ass_tag_roots"])):
                        with ui.element("div").style(f"padding:10px 14px;border:1px solid {C['BORDER']};border-radius:10px;min-width:140px"):
                            ui.label(str(value)).style(f"font-size:20px;font-weight:900;color:{C['TEXT']}")
                            ui.label(label).style(f"font-size:10px;color:{C['MUTED']}")

            markers_box.clear()
            with markers_box:
                ui.label("Bu kurulumdaki özel belirteçler").style(f"font-weight:800;color:{C['TEXT']};margin-bottom:8px")
                markers = local_markers()
                if not markers:
                    ui.label("Henüz kullanıcı tarafından eklenmiş belirteç yok.").style(f"color:{C['MUTED']};font-size:11px")
                for marker in markers:
                    with ui.element("div").style(f"display:flex;gap:10px;align-items:center;justify-content:space-between;border-top:1px solid {C['BORDER']};padding:8px 0"):
                        ui.label(marker["value"]).style("font-family:Consolas,monospace;font-size:12px")
                        ui.label(", ".join(marker["dialects"])).style(f"font-size:10px;color:{C['MUTED']}")
                        nbtn("Kaldır", click=lambda value=marker["value"]: remove_marker(value),
                             variant="danger", size="sm")

            candidates_box.clear()
            with candidates_box:
                with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"):
                    ui.label("Otomatik saptanan belirteç adayları").style(f"font-weight:800;color:{C['TEXT']}")
                    nbtn("Adayları temizle", click=clear_local_candidates, variant="ghost", size="sm")
                candidate_items = local_candidates()
                if not candidate_items:
                    ui.label("Henüz yeni, kod biçimli belirteç adayı yok.").style(f"font-size:11px;color:{C['MUTED']};margin-top:8px")
                else:
                    ui.label("Yalnızca yüksek güvenli, boşluksuz token yapıları sayılır; çevresindeki altyazı metni saklanmaz.").style(f"font-size:10px;color:{C['MUTED']};margin-top:5px")
                    for item in candidate_items:
                        with ui.element("div").style(f"display:flex;gap:10px;align-items:center;justify-content:space-between;border-top:1px solid {C['BORDER']};padding:8px 0;flex-wrap:wrap"):
                            ui.label(item["value"]).style("font-family:Consolas,monospace;font-size:12px")
                            ui.label(f"{item['dialect'].upper()} · {item['count']} kez · yerel aday").style(f"font-size:10px;color:{C['MUTED']}")
                            with ui.element("div").style("display:flex;gap:5px"):
                                nbtn("Bu bilgisayarda etkinleştir", click=lambda d=item["dialect"], value=item["value"]: promote_candidate(d, value),
                                     variant="success", size="sm")
                                nbtn("Kaldır", click=lambda d=item["dialect"], value=item["value"]: remove_candidate_local(d, value),
                                     variant="ghost", size="sm")

            ass_tags_box.clear()
            with ass_tags_box:
                with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"):
                    ui.label("Gözlenen bilinmeyen ASS tag kökleri").style(f"font-weight:800;color:{C['TEXT']}")
                    nbtn("ASS tag sayaçlarını temizle", click=clear_ass_tags, variant="ghost", size="sm")
                tag_items = local_ass_tag_candidates()
                if not tag_items:
                    ui.label("Henüz bilinmeyen ASS tag kökü gözlenmedi.").style(f"font-size:11px;color:{C['MUTED']};margin-top:8px")
                else:
                    ui.label("Yalnızca tag kökü ve görülme sayısı yerelde tutulur; argüman, altyazı metni ve dosya bilgisi tutulmaz. Adaylar otomatik etkinleştirilmez.").style(f"font-size:10px;color:{C['MUTED']};margin-top:5px")
                    for item in tag_items:
                        with ui.element("div").style(f"display:flex;gap:10px;align-items:center;justify-content:space-between;border-top:1px solid {C['BORDER']};padding:8px 0;flex-wrap:wrap"):
                            ui.label(chr(92) + item["value"]).style("font-family:Consolas,monospace;font-size:12px")
                            ui.label(f"{item['count']} kez · inceleme adayı").style(f"font-size:10px;color:{C['MUTED']}")

            observations_box.clear()
            with observations_box:
                with ui.element("div").style("display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"):
                    ui.label("Güvenlik nedeniyle çevrilmeden bırakılan örüntü türleri").style(f"font-weight:800;color:{C['TEXT']}")
                    nbtn("🧹 Yerel sayaçları temizle", click=clear_local, variant="ghost", size="sm")
                items = local_observations()
                if not items:
                    ui.label("Henüz yerel gözlem yok. Gözlemler yalnızca bu bilgisayarda tutulur.").style(f"font-size:11px;color:{C['MUTED']};margin-top:8px")
                else:
                    with ui.element("div").style("display:flex;flex-direction:column;margin-top:8px"):
                        for item in items:
                            with ui.element("div").style(f"display:flex;gap:12px;align-items:center;justify-content:space-between;border-top:1px solid {C['BORDER']};padding:7px 0;flex-wrap:wrap"):
                                ui.label(item["dialect"].upper()).style(f"font-size:10px;font-weight:800;color:{C['CYAN']};min-width:45px")
                                ui.label(item["reason"]).style("font-family:Consolas,monospace;font-size:11px;flex:1")
                                ui.label(f"{item['count']} kez").style(f"font-size:11px;color:{C['MUTED']}")

            rules_box.clear()
            with rules_box:
                ui.label("Merkezi kayıt: uygulanan güvenli ayrıştırma aileleri").style(f"font-weight:800;color:{C['TEXT']};margin-bottom:8px")
                for rule in get_registry()["rules"]:
                    with ui.element("div").style(f"border-top:1px solid {C['BORDER']};padding:8px 0"):
                        ui.label(f"{rule['id']}  ·  {', '.join(rule['dialects']).upper()}").style(f"font-family:Consolas,monospace;font-size:11px;font-weight:700;color:{C['CYAN']}")
                        ui.label(rule["description"]).style(f"font-size:11px;color:{C['MUTED']};line-height:1.5")

        def remove_marker(value: str):
            if remove_local_marker(value):
                ui.notify("Yerel belirteç kaldırıldı.", type="info")
            refresh()

        def clear_local():
            clear_observations()
            ui.notify("Bu bilgisayardaki sayaçlar temizlendi.", type="info")
            refresh()

        def promote_candidate(dialect: str, value: str):
            if add_local_marker(value, [dialect]):
                remove_candidate(dialect, value)
                ui.notify("Belirteç bu biçimde yerel olarak etkinleştirildi; bu değişiklik yalnızca bu bilgisayarı etkiler.", type="positive")
            else:
                ui.notify("Aday etkinleştirilemedi; biçimi veya yerel kayıt sınırını kontrol et.", type="warning")
            refresh()

        def remove_candidate_local(dialect: str, value: str):
            if remove_candidate(dialect, value):
                ui.notify("Yerel aday kaldırıldı.", type="info")
            refresh()

        def clear_local_candidates():
            clear_candidates()
            ui.notify("Yerel belirteç adayları temizlendi.", type="info")
            refresh()

        def clear_ass_tags():
            clear_ass_tag_candidates()
            ui.notify("Bilinmeyen ASS tag kökü sayaçları temizlendi.", type="info")
            refresh()

        refresh()
