"""Real NiceGUI handshake and click regression for script/__main__ entry point.

An offline theme builder test and a root HTTP GET both passed in beta.9 while
an installed EXE still showed a blank page. This test sends the same socket
navigation a connected client sends; the installed Windows smoke uses it too.
"""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packaging"))
from smoke_ui_server import run_ui_server_smoke


class ConnectedThemeTests(unittest.TestCase):
    def test_main_script_renders_theme_after_connected_sidebar_click(self):
        with tempfile.TemporaryDirectory(prefix="nexus connected ui ") as tmp:
            work = Path(tmp)
            data = work / "user-data"
            env = dict(os.environ, NEXUS_USER_DIR=str(data), NO_COLOR="1")
            run_ui_server_smoke([sys.executable, str(ROOT / "Sadece Çeviri" / "ng_app.py")],
                                work, data, env)

    def test_broken_page_has_visible_local_fallback_and_safe_diagnostic(self):
        code = '''
import json, runpy
from unittest.mock import patch
from nicegui import ui
from nicegui.elements.html import Html
from nicegui.elements.label import Label
import nexus_diagnostics as journal
with patch.object(ui, 'run'):
    panel = runpy.run_path('Sadece Çeviri/ng_app.py', run_name='__main__')
journal.configure_diagnostics('ui')
attack = '<img src=x onerror=alert(1)> PRIVATE-API-TOKEN'
def broken():
    raise RuntimeError(attack)
panel['PAGE_BUILDERS']['theme'] = broken
panel['_page']['key'] = 'theme'
view = ui.element('div')
with view:
    panel['_content']()
labels = [e.text for e in view.descendants() if isinstance(e, Label)]
html = ''.join(e.content for e in view.descendants() if isinstance(e, Html))
assert any('RuntimeError:' in value and attack in value for value in labels)
assert attack not in html
entries = journal.recent_events(min_level='ERROR')
assert any(e['event'] == 'page_build_failed' and e['page'] == 'theme' and
           e['error_type'] == 'RuntimeError' for e in entries)
assert not any(attack in p.read_text(encoding='utf-8')
               for p in journal.logs_dir().glob('nexus-*.jsonl*'))
'''
        with tempfile.TemporaryDirectory(prefix="nexus page fallback ") as tmp:
            result = subprocess.run([sys.executable, "-c", code], cwd=ROOT,
                                    env=dict(os.environ, NEXUS_USER_DIR=tmp),
                                    capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
