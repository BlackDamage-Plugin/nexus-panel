"""Write notification-history exports to the same writable NEXUS user-data root.

The installed application's bundled Python files are read-only; deriving export
paths from a page module's ``__file__`` would write into the installation.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path

from nexus_paths import user_root
from notif_bus import safe_notification_entry


def export_history(entries: list[dict], format: str, directory: Path | None = None) -> Path:
    """Export newest-first history as JSON or chronological plain text."""
    if format not in ("json", "txt"):
        raise ValueError("Unsupported notification export format")
    destination = directory if directory is not None else user_root()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / f"_notif_export.{format}"
    # Even callers that supply an old/raw in-memory history cannot export its
    # message: derive every displayed field from the closed notification code.
    safe_entries = [safe_notification_entry(item) for item in entries]
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        if os.name != 'nt':
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            fd = -1  # fdopen owns the descriptor from here onward.
            if format == "json":
                json.dump(safe_entries, stream, ensure_ascii=False, indent=2)
            else:
                for entry in reversed(safe_entries):
                    timestamp = datetime.fromtimestamp(entry['ts']).strftime("%d.%m.%Y %H:%M:%S")
                    stream.write(f"[{timestamp}] [{entry['type'].upper():8s}] {entry['msg']}\n")
    finally:
        if fd != -1:
            os.close(fd)
    return output
