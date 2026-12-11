"""Shared build-input definitions for local validation and PyInstaller."""
from pathlib import Path

# These files are required by the first portable build. They are intentionally
# uploaded from the maintainer's local project copy rather than fetched through
# the Drive connector because several are large data assets.
REQUIRED_RUNTIME_FILES = (
    "Sadece Çeviri/ng_app.py",
    "data/subtitle_syntax_registry.json",
    "assets/nexus_icon.ico",
    "assets/nexus_icon.png",
    "phrases.json",
    "romaji_kanwa_set.pkl",
    "tr_wordset_clean.pkl",
    "glossary/series_glossary.json",
    "data/romaji_corpus.txt.gz",
    "data/english_words.txt.gz",
    "fonts/arial.ttf",
    "data/turkish_freq.bin",
    "tr_words_wiktionary.txt",
    "data/english_freq.bin",
)


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def missing_runtime_files(root: Path | None = None) -> list[str]:
    base = root or project_root()
    return [name for name in REQUIRED_RUNTIME_FILES if not (base / name).is_file()]
