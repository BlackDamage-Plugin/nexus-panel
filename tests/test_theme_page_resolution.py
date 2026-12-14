"""Regression tests for the Theme & Sound page in frozen and dev launches."""
from __future__ import annotations

import ast
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "Sadece Çeviri"
NG_APP_PATH = UI_DIR / "ng_app.py"
THEME_PAGE_PATH = UI_DIR / "pages" / "theme.py"


class _DummyElement:
    def __init__(self, tag: str = "div", content: str = "", value=None):
        self.tag = tag
        self.content = content
        self.value = value
        self.events: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def classes(self, *args, **kwargs):
        return self

    def style(self, *args, **kwargs):
        return self

    def props(self, *args, **kwargs):
        return self

    def on(self, event: str, handler=None):
        self.events.append(event)
        return self


class _DummyUI:
    def __init__(self):
        self.html_chunks: list[str] = []
        self.js_calls: list[str] = []

    def element(self, tag: str = "div"):
        return _DummyElement(tag=tag)

    def html(self, content: str):
        self.html_chunks.append(content)
        return _DummyElement(tag="html", content=content)

    def input(self, *args, **kwargs):
        return _DummyElement(tag="input", value="")

    def slider(self, *args, **kwargs):
        return _DummyElement(tag="slider", value=kwargs.get("value", 0))

    def button(self, *args, **kwargs):
        return _DummyElement(tag="button")

    def run_javascript(self, code: str):
        self.js_calls.append(code)

    def notify(self, *args, **kwargs):
        return None

    def timer(self, *args, **kwargs):
        return None


class ThemePageResolutionTests(unittest.TestCase):
    def test_ng_app_registers_itself_in_sys_modules_for_frozen_builds(self):
        source = NG_APP_PATH.read_text(encoding="utf-8")
        self.assertIn('sys.modules.setdefault("ng_app", sys.modules[__name__])', source)

    def test_theme_page_has_no_direct_from_ng_app_import(self):
        tree = ast.parse(THEME_PAGE_PATH.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "ng_app":
                self.fail(
                    "pages/theme.py must resolve ng_app via _resolve_ng_app() "
                    "instead of 'from ng_app import ...' so frozen EXEs do not render a blank page."
                )

    def test_build_theme_page_renders_when_ng_app_only_exists_as_main(self):
        dummy_ui = _DummyUI()
        fake_nicegui = types.ModuleType("nicegui")
        fake_nicegui.ui = dummy_ui

        fake_ng_config = types.ModuleType("ng_config")
        fake_ng_config.C = {
            "CYAN": "#00d4ff",
            "MUTED": "#6b7280",
            "PANEL": "#111827",
            "BORDER": "#1f2937",
            "TEXT": "#e2e8f0",
            "SUB": "#94a3b8",
            "PURPLE2": "#a78bfa",
        }
        fake_ng_config.load_prefs = lambda: {
            "ui_theme": "deleted_legacy_theme",
            "ui_sound": True,
            "bg_image_path": "",
            "bg_enabled": False,
            "bg_blur": 0,
            "bg_dark": 0.55,
        }
        fake_ng_config.save_prefs = lambda _p: None
        fake_ng_config.load_trans_cfg = lambda: {}
        fake_ng_config.save_trans_cfg = lambda _c: None
        fake_ng_config.api_counts = lambda: (0, 0)
        fake_ng_config.REPORT_DIR = ""
        fake_ng_config.REPORTS_CENTRAL_DIR = ""
        fake_ng_config.collect_html_reports = lambda: []
        fake_ng_config.API_FILE = ""
        fake_ng_config.EX_FILE = ""
        fake_ng_config.PREFS_FILE = ""
        fake_ng_config.TRANS_CFG = ""
        fake_ng_config.PARENT_DIR = ""
        fake_ng_config.BASE_DIR = ""

        fake_pages_pkg = types.ModuleType("pages")
        fake_pages_helpers = types.ModuleType("pages.helpers")
        fake_pages_helpers.get_prefs = fake_ng_config.load_prefs
        fake_pages_helpers.nbtn = lambda *args, **kwargs: _DummyElement(tag="button")
        fake_pages_settings = types.ModuleType("pages.settings")
        fake_pages_settings._vfx_toggle = lambda *args, **kwargs: [True]

        fake_main = types.ModuleType("__main__")
        fake_main.THEME_DEFS = {
            "nexus": {
                "icon": "⬡",
                "name": "Nexus",
                "sub": "Cyberpunk · Mor & Cyan",
                "g1": "#7c3aed",
                "g2": "#00d4ff",
                "g3": "#1e2035",
                "badge": "rgba(124,58,237,0.35)",
                "border": "#7c3aed",
            },
            "sakura": {
                "icon": "✿",
                "name": "Sakura",
                "sub": "Anime · Pembe & Rose",
                "g1": "#c026d3",
                "g2": "#f472b6",
                "g3": "#1e1228",
                "badge": "rgba(192,38,211,0.35)",
                "border": "#c026d3",
            },
        }
        fake_main._theme = {"current": "deleted_legacy_theme"}
        fake_main._sound = {"on": True}
        fake_main._sidebar = types.SimpleNamespace(refresh=lambda: None)
        fake_main._content = types.SimpleNamespace(refresh=lambda: None)
        fake_main.apply_theme_js = lambda tid: f"document.documentElement.setAttribute('data-theme', '{tid}');"

        saved_modules = {}
        injected = {
            "nicegui": fake_nicegui,
            "ng_config": fake_ng_config,
            "pages": fake_pages_pkg,
            "pages.helpers": fake_pages_helpers,
            "pages.settings": fake_pages_settings,
            "__main__": fake_main,
        }
        try:
            for name in (*injected.keys(), "ng_app", "_test_theme_page_mod"):
                if name in sys.modules:
                    saved_modules[name] = sys.modules[name]
            sys.modules.pop("ng_app", None)
            sys.modules.update(injected)

            spec = importlib.util.spec_from_file_location("_test_theme_page_mod", THEME_PAGE_PATH)
            mod = importlib.util.module_from_spec(spec)
            assert spec is not None and spec.loader is not None
            spec.loader.exec_module(mod)

            mod.build_theme_page()

            joined = "\n".join(dummy_ui.html_chunks)
            self.assertIn("Tema &amp; Ses Ayarları", joined)
            self.assertIn("RENK PALETİ — 2 TEMA", joined)
            self.assertIn("SES SİSTEMİ", joined)
            self.assertIn("ÖZEL ARKA PLAN RESMİ", joined)
            self.assertEqual(fake_main._theme["current"], "nexus")
        finally:
            for name in (*injected.keys(), "ng_app", "_test_theme_page_mod"):
                if name in saved_modules:
                    sys.modules[name] = saved_modules[name]
                else:
                    sys.modules.pop(name, None)


if __name__ == "__main__":
    unittest.main()
