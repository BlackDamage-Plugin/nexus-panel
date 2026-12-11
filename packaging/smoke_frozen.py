"""Smoke-test frozen worker dispatch and UI imports without opening a window."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from nexus_reports import report_html_path  # noqa: E402
from nexus_diagnostics import recent_events  # noqa: E402
EXECUTABLE = ROOT / "dist" / "NEXUS" / "NEXUS.exe"


def run_worker(mode: str, *args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(EXECUTABLE), "--nexus-worker", mode, *args],
        cwd=ROOT / "dist" / "NEXUS",
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180 if mode == "qa" else 90,
        check=False,
    )


def main() -> int:
    if not EXECUTABLE.is_file():
        print(f"Frozen executable not found: {EXECUTABLE}")
        return 1

    try:
        with tempfile.TemporaryDirectory(prefix="nexus-frozen-smoke-") as tmp:
            user_dir = Path(tmp) / "user-data"
            env = os.environ.copy()
            env["NEXUS_USER_DIR"] = str(user_dir)
            glossary = run_worker("glossary", "--help", env=env)
            ui = run_worker("smoke-ui", env=env)
            cp1254_env = dict(env, PYTHONIOENCODING="cp1254:strict", PYTHONUTF8="0")
            unicode_log = run_worker("smoke-io", env=cp1254_env)
            if (unicode_log.returncode or "→ Türkçe çıktı" not in unicode_log.stdout
                    or "stderr → güvenli" not in unicode_log.stderr):
                print("Frozen Colorama worker failed to print Unicode with cp1254 inherited streams.")
                print((unicode_log.stdout + unicode_log.stderr)[-4000:])
                return 1
            if not (user_dir / "reports").is_dir() or not (user_dir / "translator_config.json").is_file():
                print("Frozen UI did not initialize writable user data.")
                return 1
            qa_input = Path(tmp) / "Different Show - S01E01.tr.ass"
            shutil.copy2(ROOT / "tests" / "fixtures" / "qa_smoke.ass", qa_input)
            original = qa_input.read_bytes()
            qa = run_worker("qa", str(qa_input), env=env)
            qa_report = report_html_path(str(qa_input))
            if qa.returncode or "QA_OK=" not in qa.stdout + qa.stderr or not qa_report.is_file():
                print("Frozen single-file QA smoke test failed.")
                print((qa.stdout + qa.stderr)[-8000:])
                return 1
            if qa_input.read_bytes() != original:
                print("Frozen QA changed the original subtitle.")
                return 1
            metadata = json.loads(qa_report.with_suffix(".json").read_text(encoding="utf-8"))
            if metadata["qa_stats"]["total_tr"] != 1 or metadata["series_title"] != "Different Show":
                print("Frozen QA reported the wrong input file or series.")
                return 1
            bad_qa = run_worker("qa", str(Path(tmp) / "PRIVATE-SUBTITLE-ALPHA.ass"), env=env)
            events = recent_events(root=user_dir, limit=200)
            if (bad_qa.returncode != 2 or not any(e["event"] == "qa_input_invalid" for e in events)
                    or not any(e["event"] == "session_started" and e["role"] == "qa" for e in events)):
                print("Frozen QA failure did not leave a private, persistent diagnostic event.")
                return 1
            if any("PRIVATE-SUBTITLE-ALPHA" in p.read_text(encoding="utf-8")
                   for p in (user_dir / "diagnostics").glob("nexus-*.jsonl*")):
                print("Frozen diagnostics leaked a subtitle filename.")
                return 1
            if (EXECUTABLE.parent / "diagnostics").exists():
                print("Frozen diagnostics wrote to the read-only application bundle.")
                return 1
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"Frozen worker smoke test could not run: {type(error).__name__}")
        return 1

    glossary_output = f"{glossary.stdout}\n{glossary.stderr}"
    if glossary.returncode != 0 or "usage:" not in glossary_output.lower():
        print("Frozen glossary worker smoke test failed.")
        print(f"Exit code: {glossary.returncode}")
        print(glossary_output[-8000:])
        return 1

    ui_output = f"{ui.stdout}\n{ui.stderr}"
    if (ui.returncode != 0 or "NEXUS UI import smoke passed." not in ui_output
            or "NEXUS MediaID import smoke passed." not in ui_output):
        print("Frozen UI/MediaID import smoke test failed.")
        print(f"Exit code: {ui.returncode}")
        print(ui_output[-8000:])
        return 1

    print("Frozen Unicode worker logging, glossary, one-file ASS QA, and UI import smoke tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
