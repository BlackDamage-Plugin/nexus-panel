"""Compact landing page: orient new users and send them straight to translation."""
from __future__ import annotations

import html
import os
from nicegui import ui
from ng_config import load_prefs, load_trans_cfg, total_terms, REPORTS_CENTRAL_DIR
from pages.helpers import state, get_glossary, refresh_status
from model_catalog import provider_for_model, PROVIDER_LABELS, display_model_name


def _reports_count() -> int:
    try:
        return sum(name.lower().endswith(".report.html") for name in os.listdir(REPORTS_CENTRAL_DIR))
    except OSError:
        return 0


def _summary_card(title: str, value: str, description: str, icon: str, tone: str = "is-info") -> None:
    with ui.element("section").classes("nx-card nx-summary-card"):
        ui.html(f'<div class="nx-summary-icon">{icon}</div>')
        ui.html(f'<div class="nx-card-desc">{title}</div>')
        ui.html(f'<div class="nx-summary-value">{html.escape(value)}</div>')
        ui.html(f'<span class="nx-badge {tone}">{html.escape(description)}</span>')


def build_dashboard() -> None:
    refresh_status()
    prefs = load_prefs()
    trans_cfg = load_trans_cfg()
    glossary = get_glossary() or {}
    model = str(prefs.get("ai_model") or trans_cfg.get("model") or "Henüz seçilmedi")
    provider = provider_for_model(model, trans_cfg) or prefs.get("ai_provider", "openrouter")
    provider_label = PROVIDER_LABELS.get(provider, str(provider).replace("_", " ").title())
    model_label = display_model_name(model) if model != "Henüz seçilmedi" else model
    active = bool(state.get("running"))
    report_count = _reports_count()
    terms = total_terms(glossary)

    with ui.element("main").classes("nx-page nx-dashboard"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">Hoş geldiniz</div>')
                ui.html('<div class="nx-page-sub">Altyazı çevirisini tek bir yerden başlatın ve takip edin.</div>')
            ui.button(
                "Yeni Çeviri Başlat", icon="play_arrow",
                on_click=lambda: ui.run_javascript(
                    "var b=document.getElementById('nav-btn-translate');if(b)b.click();"
                ),
            ).props("no-caps").classes("nx-btn-primary nx-dashboard-cta")

        with ui.element("div").classes("nx-grid-3"):
            _summary_card(
                "Aktif AI sağlayıcı / model",
                f"{provider_label} · {model_label}",
                "Çeviri yapılandırması", "smart_toy", "is-info",
            )
            _summary_card(
                "Son çeviri / rapor sayısı",
                str(report_count),
                f"{'Çalışıyor' if active else 'Hazır'} · HTML rapor", "description",
                "is-warn" if active else "is-ok",
            )
            _summary_card(
                "Sözlük & hazırlık durumu",
                f"{len(glossary)} seri · {terms} terim",
                "Sözlük hazır" if glossary else "Sözlük eklenebilir",
                "menu_book", "is-ok" if glossary else "is-info",
            )

        with ui.element("section").classes("nx-card nx-guide-card"):
            ui.html('<div class="nx-card-title">3 Adımda Çeviri</div>')
            ui.html('<div class="nx-card-desc">Başlamak için bu kısa akışı izleyin.</div>')
            with ui.element("div").classes("nx-guide-steps"):
                for number, title, detail in (
                    ("1", "Dosya veya klasör seç", "Altyazı dosyanızı seçin veya klasör ekleyin."),
                    ("2", "Dil & model onayla", "Kaynak/hedef dili ve kullanacağınız modeli kontrol edin."),
                    ("3", "Başlat ve izle", "Çeviriyi başlatın; sağ panelde ilerlemeyi takip edin."),
                ):
                    with ui.element("div").classes("nx-guide-step"):
                        ui.html(f'<span class="nx-guide-number">{number}</span>')
                        with ui.element("div"):
                            ui.html(f'<div class="nx-card-title">{title}</div>')
                            ui.html(f'<div class="nx-card-desc">{detail}</div>')

        with ui.element("section").classes("nx-card nx-dashboard-glossary"):
            ui.html('<div class="nx-card-title">Sözlük kayıtları</div>')
            ui.html('<div class="nx-card-desc">Yüklü seriler ve hazır terimler.</div>')
            if not glossary:
                ui.html('<div class="nx-empty-state">Henüz sözlük kaydı yok.</div>')
            else:
                with ui.element("div").classes("nx-glossary-list"):
                    for series_name, data in glossary.items():
                        term_groups = (data or {}).get("terms", {}) if isinstance(data, dict) else {}
                        with ui.element("div").classes("nx-glossary-entry"):
                            ui.html(f'<span class="nx-card-title">{html.escape(str(series_name))}</span>')
                            for group_name in list(term_groups)[:8]:
                                ui.html(f'<span class="nx-badge is-info">{html.escape(str(group_name))}</span>')
