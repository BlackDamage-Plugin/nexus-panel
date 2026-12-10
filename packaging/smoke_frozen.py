"""Smoke-test frozen worker dispatch and UI imports without opening a window."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXECUTABLE = ROOT / "dist" / "NEXUS" / "NEXUS.exe"


def run_worker(mode: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(EXECUTABLE), "--nexus-worker", mode, *args],
        cwd=ROOT / "dist" / "NEXUS",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )


def main() -> int:
    if not EXECUTABLE.is_file():
        print(f"Frozen executable not found: {EXECUTABLE}")
        return 1

    try:
        glossary = run_worker("glossary", "--help")
        ui = run_worker("smoke-ui")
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
    if ui.returncode != 0 or "NEXUS UI import smoke passed." not in ui_output:
        print("Frozen UI import smoke test failed.")
        print(f"Exit code: {ui.returncode}")
        print(ui_output[-8000:])
        return 1

    print("Frozen glossary worker and UI import smoke tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
