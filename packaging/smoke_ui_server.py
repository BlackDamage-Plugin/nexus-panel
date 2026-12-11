"""Exercise the installed NEXUS HTTP UI without pretending CI has a desktop.

The real frozen EXE registers its NiceGUI page and starts a loopback server in
this explicit smoke mode. This verifies more than importing UI modules, but it
does NOT prove that pywebview opened a native window or that an API translated.
"""
from __future__ import annotations

from pathlib import Path
import socket
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener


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
        print("Installed NEXUS root page and restricted HTML report route passed (loopback-only, no native window).")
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
