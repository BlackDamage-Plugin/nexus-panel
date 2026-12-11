"""Verify the supplied NEXUS icon survives PyInstaller's Windows PE build.

This does not open a pywebview window or inspect a real user's taskbar. It
checks the actual EXE's icon resources rather than merely reading the spec.
"""
from __future__ import annotations

import os
from pathlib import Path
import struct
import subprocess

from release_metadata import ROOT

ICON_ICO = ROOT / "assets" / "nexus_icon.ico"
ICON_PNG = ROOT / "assets" / "nexus_icon.png"
ICON_SIZES = (16, 32, 48, 64, 128, 256)


def verify_source_icons() -> None:
    """Reject missing, truncated or mismatched user-supplied PNG/ICO files."""
    data = ICON_ICO.read_bytes()
    png = ICON_PNG.read_bytes()
    if len(data) < 6 or struct.unpack_from("<HHH", data) != (0, 1, len(ICON_SIZES)):
        raise ValueError("NEXUS ICO directory is missing or incomplete.")
    sizes = []
    for index in range(len(ICON_SIZES)):
        width, height, _, _, _, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", data, 6 + index * 16,
        )
        if offset + size > len(data) or offset < 6 + len(ICON_SIZES) * 16:
            raise ValueError("NEXUS ICO contains an out-of-bounds image.")
        size_px = width or 256
        if size_px != (height or 256) or bits != 32:
            raise ValueError("NEXUS ICO is not a square 32-bit icon.")
        image = data[offset:offset + size]
        if image[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("NEXUS ICO image is not PNG-compressed.")
        sizes.append(size_px)
        if size_px == 256 and image != png:
            raise ValueError("NEXUS PNG and the ICO's 256px image do not match.")
    if tuple(sizes) != ICON_SIZES or png[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("NEXUS PNG/ICO image sizes are missing or unexpected.")


def verify_windows_icon_decoder() -> None:
    """Make sure WinForms can load the ICO used for the native window."""
    if os.name != "nt":
        return
    script = (
        "Add-Type -AssemblyName System.Drawing; "
        "$icon = [System.Drawing.Icon]::new($env:NEXUS_ICON_PATH); "
        "try { if ($icon.Width -lt 16) { throw 'Invalid NEXUS WinForms icon' } } "
        "finally { $icon.Dispose() }"
    )
    result = subprocess.run(
        ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
        env=dict(os.environ, NEXUS_ICON_PATH=str(ICON_ICO)),
        capture_output=True, text=True, timeout=30, check=False,
    )
    if result.returncode:
        raise RuntimeError(f"WinForms could not load the supplied NEXUS icon: {result.stderr[-500:]}")


def verify_executable_icon(executable: Path) -> None:
    """Match the built EXE's 256px RT_ICON resource to the supplied PNG."""
    verify_source_icons()
    verify_windows_icon_decoder()
    import pefile  # PyInstaller's Windows build dependency

    pe = pefile.PE(str(executable))
    try:
        entries = pe.DIRECTORY_ENTRY_RESOURCE.entries
        for kind in entries:
            if kind.id != 3:  # Win32 RT_ICON
                continue
            for icon in kind.directory.entries:
                for language in icon.directory.entries:
                    resource = language.data.struct
                    image = pe.get_data(resource.OffsetToData, resource.Size)
                    if image == ICON_PNG.read_bytes():
                        return
    except AttributeError as exc:
        raise RuntimeError("NEXUS.exe has no readable Win32 icon resource.") from exc
    finally:
        pe.close()
    raise RuntimeError("NEXUS.exe does not embed the supplied 256px NEXUS icon.")


if __name__ == "__main__":
    verify_executable_icon(ROOT / "dist" / "NEXUS" / "NEXUS.exe")
    print("Frozen NEXUS.exe embeds the supplied 256px Windows icon.")
