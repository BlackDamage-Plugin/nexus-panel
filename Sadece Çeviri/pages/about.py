"""Concise application overview and support information."""
from __future__ import annotations

import sys
import nicegui
from nicegui import ui
from nexus_version import VERSION


def build_about() -> None:
    with ui.element("main").classes("nx-page nx-about-page"):
        with ui.element("header").classes("nx-page-header"):
            with ui.element("div"):
                ui.html('<div class="nx-page-title">Nexus AI Altyazı Çeviri Paneli</div>')
                ui.html('<div class="nx-page-sub">Sürüm, temel özellikler ve uygulamanın çalışma akışı.</div>')
            ui.html(f'<span class="nx-badge is-info">v{VERSION}</span>')

        with ui.element("section").classes("nx-card nx-about-hero"):
            ui.html('<div class="nx-card-title">Altyazı iş akışınız için sade bir çalışma alanı</div>')
            ui.html(
                '<div class="nx-card-desc">ASS, SSA, SRT ve desteklenen diğer altyazı biçimlerini '
                'çevirin; biçimlendirmeyi koruyun, işi canlı izleyin ve kalite raporlarını inceleyin.</div>'
            )
            with ui.element("div").classes("nx-wrap-row nx-about-badges"):
                for badge in (
                    f"Python {sys.version.split()[0]}",
                    f"NiceGUI {nicegui.__version__}",
                    "ASS / SSA / SRT", "Çoklu AI sağlayıcısı", "Yerel işçi süreci",
                ):
                    ui.html(f'<span class="nx-badge is-info">{badge}</span>')

        with ui.element("div").classes("nx-grid-2"):
            with ui.element("section").classes("nx-card"):
                ui.html('<div class="nx-card-title">Neler yapabilirsiniz?</div>')
                for title, detail in (
                    ("Toplu altyazı çevirisi", "Dosya veya klasör seçin; çeviri işçisi sırayla ilerler."),
                    ("Biçim koruma", "Altyazı zamanlamaları ve desteklenen biçimlendirme işaretleri korunur."),
                    ("Bağlam ve sözlük", "Medya kimliği, wiki kanıtı ve onaylı terimler tutarlı çeviriye yardımcı olur."),
                    ("Kalite kontrol", "CPS/CPL ve zamanlama kontrollerini, ayrıca HTML raporlarını kullanın."),
                ):
                    with ui.element("div").classes("nx-about-feature"):
                        ui.html(f'<div class="nx-card-title">{title}</div>')
                        ui.html(f'<div class="nx-card-desc">{detail}</div>')
            with ui.element("section").classes("nx-card"):
                ui.html('<div class="nx-card-title">İlk çeviriniz</div>')
                for number, detail in (
                    ("1", "Çeviri sayfasında bir altyazı dosyası veya klasör seçin."),
                    ("2", "Kaynak/hedef dili ve AI modelini doğrulayın."),
                    ("3", "Çeviriyi başlatın; ilerlemeyi terminal ve durum göstergesinden izleyin."),
                ):
                    with ui.element("div").classes("nx-about-feature nx-about-numbered"):
                        ui.html(f'<span class="nx-guide-number">{number}</span>')
                        ui.html(f'<div class="nx-card-desc">{detail}</div>')

        with ui.element("section").classes("nx-card"):
            ui.html('<div class="nx-card-title">Gizlilik ve güvenlik</div>')
            ui.html(
                '<div class="nx-card-desc">API anahtarları yerel yapılandırmada kullanılır. '
                'İşçi günlükleri arayüzde gösterilirken bilinen anahtar desenleri maskelenir; '
                'özel dosya yolları tanılama raporlarına eklenmemelidir.</div>'
            )
