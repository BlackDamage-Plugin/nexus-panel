"""Exercise the installed NEXUS HTTP UI without pretending CI has a desktop.

The real frozen EXE registers its NiceGUI page and starts a loopback server in
this explicit smoke mode. This verifies more than importing UI modules, but it
does NOT prove that pywebview opened a native window or that an API translated.
"""
from __future__ import annotations

import html
import json
from pathlib import Path
import re
import socket
import subprocess
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4


def check_connected_theme_navigation(base: str, page: str, data: Path) -> None:
    """Use NiceGUI's real socket protocol: a static GET cannot catch late imports.

    Run against the source __main__ entry point and the *installed* EXE. No
    provider, desktop window or browser automation is involved; the UI client
    is connected and sends actual sidebar/card click events.
    """
    import requests
    import socketio  # supplied by NiceGUI in both test and Windows build envs

    match = re.search(r'parseElements\(String.raw`(.*?)`\)', page, re.DOTALL)
    client_id = re.search(r"'client_id': '([0-9a-f-]+)'", page)
    if match is None or client_id is None:
        raise RuntimeError("NiceGUI root page did not contain a client snapshot.")
    elements = json.loads(html.unescape(match.group(1)))
    client_id = client_id.group(1)

    def listener(snapshot: dict, element_id: str) -> tuple[int, str]:
        for key, element in snapshot.items():
            if element is not None and element.get("props", {}).get("id") == element_id:
                return int(key), next(item["listener_id"] for item in element["events"]
                                      if item["type"] == "click")
        raise RuntimeError(f"Expected interactive UI element {element_id} is missing.")

    nav_id, nav_listener = listener(elements, "nav-btn-theme")
    updates: dict = {}
    update_lock = threading.Lock()
    theme_ready = threading.Event()
    session = requests.Session()
    session.trust_env = False  # loopback traffic must not use a CI proxy
    sock = socketio.Client(reconnection=False, http_session=session)

    @sock.on("update")
    def on_update(message):
        with update_lock:
            updates.update(message)
            snapshot = list(updates.values())
        if any("RENK PALETİ" in str(element) for element in snapshot if element):
            theme_ready.set()

    def click(element_id: int, listener_id: str):
        sock.emit("event", {"client_id": client_id, "id": element_id,
                            "listener_id": listener_id, "args": []})

    try:
        sock.connect(base + "/?client_id=" + client_id,
                     socketio_path="_nicegui_ws/socket.io", transports=["polling"],
                     wait_timeout=20)
        accepted = sock.call("handshake", {"client_id": client_id,
                             "tab_id": str(uuid4()), "document_id": str(uuid4()),
                             "next_message_id": 0}, timeout=20)
        if accepted is not True:
            raise RuntimeError("NiceGUI client handshake failed.")
        click(nav_id, nav_listener)
        if not theme_ready.wait(30):
            raise RuntimeError("Connected sidebar navigation did not render Theme cards.")
        with update_lock:
            snapshot = dict(updates)
        if not any("GÖRSEL EFEKTLER" in str(element) for element in snapshot.values() if element):
            raise RuntimeError("Connected Theme page did not render VFX controls.")
        prefs = data / "user_preferences.json"

        def await_pref(key: str, expected: object) -> bool:
            for _ in range(200):
                try:
                    if prefs.is_file():
                        value = json.loads(prefs.read_text(encoding="utf-8")).get(key)
                        if type(value) is type(expected) and value == expected:
                            return True
                except (OSError, ValueError):
                    pass  # a small settings write may still be in progress
                time.sleep(0.05)
            return False

        vfx_id, vfx_listener = listener(snapshot, "vfx-toggle-vfx_aurora_arka_plan")
        click(vfx_id, vfx_listener)
        if not await_pref("vfx_aurora_arka_plan", False):
            raise RuntimeError("A connected Theme VFX click did not persist the disabled state.")
        card_id, card_listener = listener(snapshot, "theme-card-cyber")
        click(card_id, card_listener)
        if not await_pref("ui_theme", "cyber"):
            raise RuntimeError("A connected Theme card click did not save the selected theme.")
    finally:
        if sock.connected:
            sock.disconnect()


def free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def run_ui_server_smoke(executable: Path | list[str], work: Path, data: Path, env: dict[str, str]) -> None:
    """Fail the Windows build on a broken root page or report route."""
    port = free_loopback_port()
    base = f"http://127.0.0.1:{port}"
    opener = build_opener(ProxyHandler({}))  # never route local HTTP through a proxy
    reports = data / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    good = reports / "qa smoke.report.html"
    good.write_text("<h1>NEXUS QA smoke report</h1>", encoding="utf-8")
    private = work / "private.report.html"
    private.write_text("not a NEXUS report", encoding="utf-8")
    user_data_html = data / "private.report.html"
    user_data_html.write_text("not a report despite being under NEXUS data", encoding="utf-8")
    sibling = data.with_name(data.name + "-evil")
    sibling.mkdir()
    sibling_html = sibling / "sibling.report.html"
    sibling_html.write_text("not a NEXUS report", encoding="utf-8")
    (reports / "no-html.txt").write_text("blocked", encoding="utf-8")

    launcher = [str(executable)] if isinstance(executable, Path) else executable
    proc = subprocess.Popen(
        [*launcher, "--nexus-worker", "smoke-server", str(port)],
        cwd=work, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace",
    )
    failure = None
    try:
        deadline = time.monotonic() + 90
        while True:
            if proc.poll() is not None:
                raise RuntimeError(f"NEXUS UI exited before listening (code {proc.returncode}).")
            try:
                with opener.open(base + "/", timeout=3) as response:
                    page = response.read().decode("utf-8", errors="replace")
                    if response.status != 200 or "NEXUS" not in page:
                        raise RuntimeError("The installed NEXUS root page did not render.")
                break
            except (URLError, TimeoutError):
                if time.monotonic() >= deadline:
                    raise RuntimeError("NEXUS UI did not start on loopback within 90 seconds.") from None
                time.sleep(0.25)

        check_connected_theme_navigation(base, page, data)
        # NiceGUI and pywebview render this page's favicon separately from the
        # Windows PE icon. Reject the old emoji/default browser icon as well.
        brand_root = executable.parent if isinstance(executable, Path) else Path(__file__).resolve().parents[1]
        with opener.open(base + "/favicon.ico", timeout=8) as response:
            if response.status != 200 or response.read() != (brand_root / "assets" / "nexus_icon.png").read_bytes():
                raise RuntimeError("Installed UI did not serve the supplied NEXUS favicon.")

        def expect(path: Path | None, status: int, *, contains: bytes = b"") -> None:
            url = base + "/api/serve_report"
            if path is not None:
                url += "?" + urlencode({"path": str(path)})
            try:
                with opener.open(url, timeout=8) as response:
                    actual = response.status
                    body = response.read()
            except HTTPError as error:
                actual = error.code
                body = error.read()
            if actual != status or (contains and contains not in body):
                raise RuntimeError(f"Report endpoint returned {actual}, expected {status}, for {path.name if path else 'empty path'}.")

        expect(good, 200, contains=b"NEXUS QA smoke report")
        expect(private, 403)
        # Source/dev mode retains legacy repo-wide report browsing; installed
        # mode must NOT expose unrelated HTML elsewhere in writable user data.
        expect(user_data_html, 403 if isinstance(executable, Path) else 200)
        expect(sibling_html, 403)
        expect(reports / "no-html.txt", 403)
        expect(reports / "missing.report.html", 404)
        expect(None, 400)
        # There is deliberately no HTTP endpoint for raw diagnostic JSONL files.
        for route in ("/api/diagnostics", "/diagnostics/nexus-ui-private.jsonl"):
            try:
                with opener.open(base + route, timeout=8) as response:
                    status = response.status
            except HTTPError as error:
                status = error.code
            if status != 404:
                raise RuntimeError(f"Private diagnostics were reachable over HTTP ({status}).")
        print("NEXUS connected Theme navigation and restricted HTML report route passed (loopback-only, no native window).")
    except Exception as exc:
        failure = exc
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            output, _ = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            output, _ = proc.communicate(timeout=10)
    if failure:
        raise RuntimeError(f"Installed UI server smoke failed: {failure}\n{output[-5000:]}") from failure
