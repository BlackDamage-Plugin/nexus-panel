"""NiceGUI controls for the shared subtitle-syntax registry and local findings."""
import asyncio
import html

from nicegui import ui

from subtitle_syntax_registry import (
    add_local_marker,
    check_for_updates,
    clear_candidates,
    clear_observations,
    export_proposal,
    get_registry,
    local_candidates,
    local_markers,
    local_observations,
    registry_status,
    remove_candidate,
    remove_local_marker,
)

_FORMATS = ("ass", "ssa", "srt", "vtt")
_ISSUE_URL = "https://github.com/BlackDamage-Plugin/nexus-panel/issues/new?template=subtitle-syntax.yml"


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


def build_subtitle_syntax():
    with ui.element("main").classes("nx-page nx-settings-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">🛡️ Altyazı Kodları &amp; Öğrenme</div>')
                ui.html('<div class="nx-page-sub">Biçim kodlarını çeviriden ayırır, belirsiz yapıları güvenle korur '
                        've kişisel içerik paylaşmadan ortak kaydın gelişmesine yardımcı olur.</div>')

        with ui.tabs().classes("nx-settings-tabs") as _tabs:
            _tab_rules = ui.tab("rules", label="Kurallar & Durum", icon="gpp_maybe")
            _tab_markers = ui.tab("markers", label="Yerel Belirteçler", icon="bookmark_add")
            _tab_obs = ui.tab("obs", label="Gözlemler & Katkı", icon="insights")

        with ui.tab_panels(_tabs, value="rules").classes("nx-tab-content"):

            # ── SEKME 1: Kurallar & Durum ───────────────────────────────
            with ui.tab_panel("rules"):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Yerel, gizlilik odaklı çalışma</div>')
                    ui.label(
                        "ASS/SSA biçim blokları ve satır kodları; SRT zamanlama yapısı; WebVTT cue, "
                        "etiket ve metadata blokları mevcut güvenli ayrıştırıcıyla korunur. "
                        "Belirsiz/bozuk cue çevrilmeden bırakılır. Yerel gözlemler yalnızca biçim ve "
                        "sabit güvenlik nedeni sayılarını tutar; altyazı metni, dosya adı/yolu, seri adı "
                        "ve API verisi kaydedilmez veya gönderilmez."
                    ).classes("nx-card-desc")

                status_box = ui.element("section").classes("nx-card")
                rules_box = ui.element("section").classes("nx-card")

            # ── SEKME 2: Yerel Belirteçler ──────────────────────────────
            with ui.tab_panel("markers"):
                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Bu bilgisayarda görülen özel kod belirteci</div>')
                    ui.label(
                        "Örn. [[TOKEN_NAME]] biçim ailesi otomatik korunur; @@TOKEN_NAME@@ gibi bilinmeyen özel belirteçler "
                        "buradan ekleyebilirsin. Yalnızca boşluksuz ve kod biçimindeki tam belirteçler kabul edilir. "
                        "Eklediğin belirteç "
                        "hemen bu kurulumda korunur; ortak kayda kendiliğinden gönderilmez. Öneri dosyasına "
                        "eklemek için dışa aktarabilir ve paylaşmadan önce içeriğini inceleyebilirsin. "
                        "Kişisel/özel ad içeren bir belirteci ortak katkıya koyma."
                    ).classes("nx-card-desc")
                    with ui.element("div").classes("nx-wrap-row"):
                        marker_input = ui.input(placeholder="Örn. [[TOKEN_NAME]]")
                        dialect_select = ui.select(list(_FORMATS), value=list(_FORMATS), multiple=True,
                                                   label="Biçimler")

                        def add_marker():
                            value = str(marker_input.value or "").strip()
                            dialects = dialect_select.value or []
                            if not add_local_marker(value, dialects):
                                ui.notify("Belirteç biçimi geçersiz, zaten kayıtlı veya sınır aşıldı.", type="negative")
                                return
                            marker_input.set_value("")
                            ui.notify("Belirteç bu bilgisayarda korumaya alındı.", type="positive")
                            refresh()

                        _btn("➕ Yerel korumaya ekle", click=add_marker, variant="primary")

                markers_box = ui.element("section").classes("nx-card")
                candidates_box = ui.element("section").classes("nx-card")

            # ── SEKME 3: Gözlemler & Katkı ──────────────────────────────
            with ui.tab_panel("obs"):
                observations_box = ui.element("section").classes("nx-card")

                with ui.element("section").classes("nx-card"):
                    ui.html('<div class="nx-card-title">Ortak Katkı</div>')
                    ui.label("Yerel kurulumunuzdan çıkmayan, yalnızca güvenli biçim istatistiklerini içeren "
                             "öneri dosyasıyla ortak kaydın gelişmesine yardımcı olun.").classes("nx-card-desc")
                    with ui.element("div").classes("nx-wrap-row"):
                        async def update_registry():
                            update_btn.props("disable")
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
                                update_btn.props(remove="disable")
                                refresh()

                        def export_review_file():
                            ui.download(export_proposal(), filename="nexus_subtitle_syntax_proposal.json",
                                        media_type="application/json")
                            ui.notify("Gizlilik filtresinden geçmiş katkı dosyası indirildi; otomatik gönderim yapılmadı.", type="positive")

                        update_btn = _btn("🌐 Ortak kaydı denetle", click=update_registry, variant="secondary")
                        _btn("📦 Güvenli öneri dosyasını indir", click=export_review_file, variant="secondary")
                        ui.link("GitHub'da katkı/inceleme aç", _ISSUE_URL, new_tab=True)

        def refresh():
            status_box.clear()
            status = registry_status()
            with status_box:
                ui.html('<div class="nx-card-title">Ortak Kayıt Durumu</div>')
                with ui.element("div").classes("nx-wrap-row"):
                    ui.html(f'<div class="nx-card-title">Ortak kayıt v{html.escape(str(status["version"]))}</div>')
                    for label, value in (("Kurallı biçim ailesi", status["rules"]),
                                         ("Ortak özel belirteç", status["community_markers"]),
                                         ("Bu bilgisayara özel", status["local_markers"]),
                                         ("Yeni belirteç adayı", status["local_candidates"])):
                        ui.html(f'<span class="nx-badge is-info">{html.escape(str(value))} · {html.escape(label)}</span>')
                ui.label(f"Son güncelleme: {status['updated_utc'] or 'paketle gelen kayıt'}").classes("nx-card-desc")

            markers_box.clear()
            with markers_box:
                ui.html('<div class="nx-card-title">Bu kurulumdaki özel belirteçler</div>')
                markers = local_markers()
                if not markers:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Henüz kullanıcı tarafından eklenmiş belirteç yok.</div>")
                for marker in markers:
                    with ui.element("div").classes("nx-setting-row"):
                        with ui.element("div").classes("nx-setting-copy"):
                            ui.label(marker["value"]).classes("nx-setting-label")
                            ui.label(", ".join(marker["dialects"])).classes("nx-setting-hint")
                        with ui.element("div").classes("nx-wrap-row"):
                            _btn("Kaldır", click=lambda value=marker["value"]: remove_marker(value),
                                 variant="danger")

            candidates_box.clear()
            with candidates_box:
                with ui.element("div").classes("nx-wrap-row"):
                    ui.html('<div class="nx-card-title">Otomatik saptanan belirteç adayları</div>')
                    _btn("Adayları temizle", click=clear_local_candidates, variant="secondary")
                candidate_items = local_candidates()
                if not candidate_items:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Henüz yeni, kod biçimli belirteç adayı yok.</div>")
                else:
                    ui.label("Yalnızca yüksek güvenli, boşluksuz token yapıları sayılır; çevresindeki altyazı metni saklanmaz.").classes("nx-card-desc")
                    for item in candidate_items:
                        with ui.element("div").classes("nx-setting-row"):
                            with ui.element("div").classes("nx-setting-copy"):
                                ui.label(item["value"]).classes("nx-setting-label")
                                ui.label(f"{item['dialect'].upper()} · {item['count']} kez · yerel aday").classes("nx-setting-hint")
                            with ui.element("div").classes("nx-wrap-row"):
                                _btn("Etkinleştir",
                                     click=lambda d=item["dialect"], value=item["value"]: promote_candidate(d, value),
                                     variant="primary")
                                _btn("Kaldır",
                                     click=lambda d=item["dialect"], value=item["value"]: remove_candidate_local(d, value),
                                     variant="secondary")

            observations_box.clear()
            with observations_box:
                with ui.element("div").classes("nx-wrap-row"):
                    ui.html('<div class="nx-card-title">Güvenlik nedeniyle çevrilmeden bırakılan örüntü türleri</div>')
                    _btn("🧹 Yerel sayaçları temizle", click=clear_local, variant="secondary")
                items = local_observations()
                if not items:
                    with ui.element("div").classes("nx-empty-state"):
                        ui.html("<div>Henüz yerel gözlem yok. Gözlemler yalnızca bu bilgisayarda tutulur.</div>")
                else:
                    with ui.element("div").classes("nx-setting-grid"):
                        for item in items:
                            with ui.element("div").classes("nx-setting-row"):
                                with ui.element("div").classes("nx-setting-copy"):
                                    ui.label(item["reason"]).classes("nx-setting-label")
                                    ui.label(f"{item['count']} kez").classes("nx-setting-hint")
                                ui.html(f'<span class="nx-badge is-info">{html.escape(item["dialect"].upper())}</span>')

            rules_box.clear()
            with rules_box:
                ui.html('<div class="nx-card-title">Merkezi kayıt: uygulanan güvenli ayrıştırma aileleri</div>')
                with ui.element("div").classes("nx-grid-2"):
                    for rule in get_registry()["rules"]:
                        with ui.element("div").classes("nx-card"):
                            ui.html(f'<div class="nx-badge is-info">{html.escape(rule["id"])} · '
                                    f'{html.escape(", ".join(rule["dialects"]).upper())}</div>')
                            ui.label(rule["description"]).classes("nx-card-desc")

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

        refresh()
