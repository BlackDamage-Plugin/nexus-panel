"""Separate read-only bundled assets from writable, per-user NEXUS data.

In a frozen build, the executable/installation directory is never a data store.
For development without an override, keep the source-tree layout unchanged.
An explicit NEXUS_USER_DIR or a portable.txt beside an uninstalled EXE opts in
 to a different writable root. The installer does not include portable.txt.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys


APP_NAME = "NEXUS"


def bundled_root() -> Path:
    """Location of files shipped with the application (not for writes)."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)).resolve()
    return Path(__file__).resolve().parent


def user_root() -> Path:
    """Stable writable location; stays the same across upgrades/uninstalls."""
    override = os.environ.get("NEXUS_USER_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if (exe_dir / "portable.txt").is_file():
            return exe_dir / "userdata"
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Local") if os.name == "nt" else str(Path.home() / ".local" / "share")
        return (Path(base) / APP_NAME).resolve()
    return bundled_root()


# Explicit safe-to-distribute defaults. Never copy arbitrary files (API keys,
# preferences, reports or caches) from the executable folder into user data.
_SEED_FILES = (
    "translator_config.json",
    "series_glossary.json",
    "offline_db_meta.json",
    "offline_wikidata_chars.json",
    "offline_wikidata_entities.json",
    "data/english_freq.bin",
    "data/subtitle_syntax_registry.json",
    "data/turkish_freq.bin",
    "data/anime_names.txt.gz",
    "glossary/series_glossary.json",
    "glossary/fandom_blacklist.json",
)


def initialize_runtime() -> Path:
    """Set child-process paths and seed packaged defaults without overwriting data."""
    root = user_root()
    if not getattr(sys, "frozen", False):
        return root

    root.mkdir(parents=True, exist_ok=True)
    os.environ["NEXUS_USER_DIR"] = str(root)  # inherited by frozen workers
    bundle = bundled_root()
    for relative in _SEED_FILES:
        source, dest = bundle / relative, root / relative
        if source.is_file() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            # An exclusive create never replaces a user's edits on upgrade.
            try:
                with source.open("rb") as inp, dest.open("xb") as out:
                    shutil.copyfileobj(inp, out)
            except FileExistsError:
                pass
    bundled_termbase = bundle / "termbase"
    if bundled_termbase.is_dir():
        target = root / "termbase"
        target.mkdir(exist_ok=True)
        for source in bundled_termbase.glob("*.json"):
            dest = target / source.name
            try:
                with source.open("rb") as inp, dest.open("xb") as out:
                    shutil.copyfileobj(inp, out)
            except FileExistsError:
                pass
    return root
