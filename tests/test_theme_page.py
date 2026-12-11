"""Render the Theme page and exercise its real NiceGUI click handlers offline."""
from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest


def test_theme_page_renders_and_vfx_controls_persist_without_leaking_background_path(
        tmp_path, monkeypatch):
    pytest.importorskip("nicegui")
    monkeypatch.setenv("NEXUS_USER_DIR", str(tmp_path / "user-data"))
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "Sadece Çeviri"))
    from nicegui import ui
    from nicegui.elements.html import Html
    from pages import theme, settings

    attack = '<img src=x onerror=alert(1)>'
    prefs = {"ui_theme": "nexus", "vfx_aurora_arka_plan": False,
             "bg_image_path": "C:\\Users\\Private\\" + attack + ".png",
             "bg_blur": "not-a-number", "bg_dark": "not-a-number"}
    view = ui.element("div")
    timers = []
    theme_defs = {"nexus": {"icon": "⬡", "name": "Nexus", "sub": "Test",
                            "g1": "#7c3aed", "g2": "#00d4ff", "g3": "#1e2035",
                            "badge": "rgba(124,58,237,0.35)", "border": "#7c3aed"}}
    sidebar_refresh = mock.Mock()
    with mock.patch.object(theme.ui, "run_javascript") as javascript, \
         mock.patch.object(theme.ui, "timer",
                           side_effect=lambda delay, callback, **kwargs: timers.append(callback)), \
         mock.patch.object(settings, "load_prefs", side_effect=lambda: dict(prefs)), \
         mock.patch.object(settings, "save_prefs", side_effect=lambda saved: prefs.update(saved)), \
         mock.patch.object(theme, "load_prefs", side_effect=lambda: dict(prefs)), \
         mock.patch("ng_config.load_prefs", side_effect=lambda: dict(prefs)):
        with view:
            theme.build_theme_page(theme_defs, {"current": "nexus"}, {"on": True},
                                   sidebar_refresh, lambda _: "")
        toggles = [e for e in view.descendants()
                   if e.tag == "button" and "toggle-switch" in e._classes]
        assert len(toggles) == 7  # Six VFX switches and the background switch.
        first = toggles[0]
        assert "on" not in first._classes  # Persisted off state, not hard-coded True.
        assert len(timers) >= 6  # Deferred until the NiceGUI client is connected.
        for callback in timers:
            callback()
        assert any("no-aurora" in call.args[0] and "var v=false" in call.args[0]
                   for call in javascript.call_args_list)
        click = next(listener.handler for listener in first._event_listeners.values()
                     if listener.type == "click")
        click()
        assert prefs["vfx_aurora_arka_plan"] is True and "on" in first._classes
        timers[0]()  # A delayed first-render callback must not turn it off.
        assert "no-aurora" in javascript.call_args.args[0]
        assert "var v=true" in javascript.call_args.args[0]
        click()
        assert prefs["vfx_aurora_arka_plan"] is False and "on" not in first._classes
        assert any("var v=true" in call.args[0] for call in javascript.call_args_list)

    html = "".join(e.content for e in view.descendants() if isinstance(e, Html))
    assert attack not in html
    assert "&lt;img" in html
    assert r"C:\Users\Private" not in html


def test_vfx_classes_have_matching_css():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "Sadece Çeviri" / "ng_styles.py").read_text(
        encoding="utf-8")
    page = (Path(__file__).resolve().parents[1] / "Sadece Çeviri" / "pages" / "theme.py").read_text(
        encoding="utf-8")
    for name in ("no-aurora", "no-scanline", "no-glass", "no-card3d", "no-pageanim", "no-neon"):
        assert f"body.{name}" in css and name in page
