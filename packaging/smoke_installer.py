"""Windows CI: silently install, smoke-test, upgrade and uninstall NEXUS."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from release_metadata import ROOT, installer_filename, verify_installer  # adds ROOT to sys.path
from nexus_reports import report_html_path
from nexus_diagnostics import recent_events
from smoke_ui_server import run_ui_server_smoke


def run(command: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None,
        timeout: int = 240) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True,
                            text=True, encoding="utf-8", errors="replace",
                            timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"Installer smoke command failed ({result.returncode}): "
                           f"{Path(command[0]).name}\n{(result.stdout + result.stderr)[-4000:]}")
    return result


def main() -> int:
    if os.name != "nt":
        raise RuntimeError("Installation smoke requires a Windows runner.")
    installer = verify_installer(ROOT / "dist" / installer_filename())
    with tempfile.TemporaryDirectory(prefix="nexus installer smoke ") as temp:
        work = Path(temp)
        install_dir = work / "Installed NEXUS"
        data_base = work / "Local AppData"
        data_dir = data_base / "NEXUS"
        executable = install_dir / "NEXUS.exe"
        uninstaller = install_dir / "unins000.exe"
        env = os.environ.copy()
        env.pop("NEXUS_USER_DIR", None)  # test the *default* AppData behavior
        env["LOCALAPPDATA"] = str(data_base)
        env["APPDATA"] = str(work / "Roaming AppData")
        install_args = [str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                        f"/DIR={install_dir}"]

        try:
            run(install_args, env=env, cwd=work, timeout=600)
            if not executable.is_file() or not uninstaller.is_file():
                raise RuntimeError("Installed NEXUS.exe or uninstaller is missing.")
            if (install_dir / "portable.txt").exists():
                raise RuntimeError("Installer unexpectedly enabled portable mode.")

            result = run([str(executable), "--nexus-worker", "smoke-ui"],
                         env=env, cwd=work, timeout=120)
            if "NEXUS UI import smoke passed." not in result.stdout + result.stderr:
                raise RuntimeError("Installed UI import smoke did not pass.")
            if not (data_dir / "reports").is_dir() or not (data_dir / "translator_config.json").is_file():
                raise RuntimeError("Installed app did not initialize user data in LocalAppData.")
            if (install_dir / "reports").exists() or (install_dir / "user_preferences.json").exists():
                raise RuntimeError("Installed app wrote user data to the application folder.")

            # Reproduce a Turkish Windows cp1254 pipe with Colorama's writer.
            cp1254_env = dict(env, PYTHONIOENCODING="cp1254:strict", PYTHONUTF8="0")
            unicode_log = run([str(executable), "--nexus-worker", "smoke-io"],
                              env=cp1254_env, cwd=work, timeout=90)
            if "→ Türkçe çıktı" not in unicode_log.stdout or "stderr → güvenli" not in unicode_log.stderr:
                raise RuntimeError("Installed Colorama worker lost Unicode text in its log pipes.")

            qa_input = work / "Different Show - S01E01.tr.ass"
            shutil.copy2(ROOT / "tests" / "fixtures" / "qa_smoke.ass", qa_input)
            original_subtitle = qa_input.read_bytes()
            qa_result = run([str(executable), "--nexus-worker", "qa", str(qa_input)],
                            env=env, cwd=work, timeout=180)
            qa_report = report_html_path(str(qa_input))
            if ("QA_OK=" not in qa_result.stdout + qa_result.stderr
                    or not qa_report.is_file() or qa_input.read_bytes() != original_subtitle):
                raise RuntimeError("Installed one-file ASS QA worker failed or changed the subtitle.")
            qa_metadata = json.loads(qa_report.with_suffix(".json").read_text(encoding="utf-8"))
            if qa_metadata["series_title"] != "Different Show" or qa_metadata["qa_stats"]["total_tr"] != 1:
                raise RuntimeError("Installed QA reported the wrong subtitle or series.")
            events = recent_events(root=data_dir)
            if not any(e["event"] == "session_started" and e["role"] == "qa" for e in events):
                raise RuntimeError("Installed QA did not persist a journal under LocalAppData.")
            if (install_dir / "diagnostics").exists():
                raise RuntimeError("Installed app wrote private diagnostics to its installation folder.")
            if any("Different Show" in p.read_text(encoding="utf-8")
                   for p in (data_dir / "diagnostics").glob("nexus-*.jsonl*")):
                raise RuntimeError("Installed QA diagnostics leaked a subtitle name.")
            run_ui_server_smoke(executable, work, data_dir, env)

            # Re-running setup simulates an upgrade: the stable data root and
            # existing settings must survive regardless of the EXE replacement.
            preferences = data_dir / "user_preferences.json"
            preferences.write_text('{"ui_theme": "cyber"}', encoding="utf-8")
            run(install_args, env=env, cwd=work, timeout=600)
            if preferences.read_text(encoding="utf-8") != '{"ui_theme": "cyber"}':
                raise RuntimeError("Upgrade replaced user preferences.")
            print("Installed UI, upgrade and LocalAppData persistence smoke tests passed.")
        finally:
            if uninstaller.is_file():
                run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                    env=env, cwd=work, timeout=600)
                if executable.exists() or not data_dir.exists():
                    raise RuntimeError("Uninstall did not remove the app or preserve user data.")
    print("Silent uninstall smoke passed (user data preserved).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
