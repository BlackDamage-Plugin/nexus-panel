"""Small report-path helpers shared by the QA worker and the local UI."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
from typing import Iterable


def report_html_path(subtitle_path: str) -> Path:
    """Match TranslationReport's existing ASS and SRT/VTT companion naming."""
    return Path(re.sub(r"\.ass$", "", str(subtitle_path), flags=re.IGNORECASE) + ".report.html")


def copy_qa_report(subtitle_path: str, central_dir: str) -> Path | None:
    """Make a successful, standalone QA report visible in the installed UI."""
    source = report_html_path(subtitle_path)
    if not source.is_file():
        return None
    destination_dir = Path(central_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    target = destination_dir / source.name
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)
        companion = source.with_suffix(".json")
        if companion.is_file():
            shutil.copy2(companion, target.with_suffix(".json"))
    return target


def is_report_path_allowed(path: str, roots: Iterable[str]) -> bool:
    """Allow HTML only inside report roots, never sibling prefixes or symlinks."""
    if not path or not path.lower().endswith(".html"):
        return False
    try:
        real = os.path.normcase(os.path.realpath(path))
        for root in roots:
            base = os.path.normcase(os.path.realpath(root))
            if os.path.commonpath((real, base)) == base:
                return True
    except (OSError, ValueError, TypeError):  # invalid path / different drives
        return False
    return False
