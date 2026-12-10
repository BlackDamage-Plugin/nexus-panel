"""Write notification-history exports to the same writable NEXUS user-data root.

The installed application's bundled Python files are read-only; deriving export
paths from a page module's ``__file__`` would write into the installation.
"""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path

from nexus_paths import user_root


def export_history(entries: list[dict], format: str, directory: Path | None = None) -> Path:
    """Export newest-first history as JSON or chronological plain text."""
    if format not in ("json", "txt"):
        raise ValueError(f"Unsupported notification export format: {format}")
    destination = directory if directory is not None else user_root()
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    output = destination / f"_notif_export.{format}"
    with output.open("w", encoding="utf-8") as stream:
        if format == "json":
            json.dump(entries, stream, ensure_ascii=False, indent=2)
        else:
            for entry in reversed(entries):
                timestamp = datetime.fromtimestamp(entry.get("ts", 0)).strftime("%d.%m.%Y %H:%M:%S")
                stream.write(f"[{timestamp}] [{entry.get('type', 'info').upper():8s}] "
                             f"{entry.get('msg', '')}\n")
    return output
