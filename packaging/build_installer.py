"""Compile the real NEXUS setup EXE from the tested PyInstaller onedir bundle."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from release_metadata import ROOT, VERSION, file_version, installer_filename, verify_notes, write_checksum


def find_iscc() -> Path:
    candidates = [shutil.which("ISCC.exe"), os.environ.get("ISCC_PATH")]
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidates.append(str(Path(base) / "Inno Setup 6" / "ISCC.exe"))
    for path in candidates:
        if path and Path(path).is_file():
            return Path(path)
    raise RuntimeError("Inno Setup 6 (ISCC.exe) not found. Install it before building NEXUS Setup.")


def main() -> int:
    verify_notes()
    bundle = ROOT / "dist" / "NEXUS" / "NEXUS.exe"
    if not bundle.is_file():
        raise RuntimeError(f"Build the PyInstaller onedir bundle first: {bundle}")
    if (bundle.parent / "portable.txt").exists():
        raise RuntimeError("A portable.txt marker must not be included in the installer.")
    installer = ROOT / "dist" / installer_filename()
    # An old setup EXE must never make a failed build appear successful.
    installer.unlink(missing_ok=True)
    subprocess.run(
        [
            str(find_iscc()),
            f"/DMyAppVersion={VERSION}",
            f"/DMyFileVersion={file_version()}",
            str(ROOT / "packaging" / "nexus.iss"),
        ],
        cwd=ROOT,
        check=True,
    )
    checksum = write_checksum(installer)
    print(f"Installer ready: {installer.name} (SHA-256: {checksum.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
