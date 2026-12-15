# -*- mode: python ; coding: utf-8 -*-
"""NEXUS onedir build used by both the portable ZIP and Inno Setup."""
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

SPEC_DIR = Path(SPEC).resolve().parent
ROOT = SPEC_DIR.parent
UI_DIR = ROOT / "Sadece Çeviri"
ENTRY_POINT = UI_DIR / "ng_app.py"

# The source tree vendors these libraries under _vendor/. Adding that folder to
# PyInstaller's analysis path lets the app keep its existing top-level imports
# after ass_vendor_setup.py prepends _vendor to sys.path at runtime.
VENDOR_DIR = ROOT / "_vendor"
for analysis_path in (ROOT, UI_DIR, VENDOR_DIR):
    if str(analysis_path) not in sys.path:
        sys.path.insert(0, str(analysis_path))

# Share the exact preflight list with packaging/validate_build_inputs.py.
sys.path.insert(0, str(SPEC_DIR))
from build_config import missing_runtime_files

missing = missing_runtime_files(ROOT)
if missing:
    raise SystemExit(
        "Cannot build NEXUS: required runtime assets are missing:\n  - "
        + "\n  - ".join(missing)
    )
if not ENTRY_POINT.is_file():
    raise SystemExit(f"NEXUS entry point not found: {ENTRY_POINT}")


def add_local_data(path, datas, seen, destination=None):
    """Add a project file at a repo-relative location, or an explicit target."""
    path = Path(path)
    if not path.is_file():
        return
    source = path.resolve()
    if destination is None:
        destination = path.relative_to(ROOT).parent.as_posix()
    entry = (str(source), "." if destination == "." else destination)
    if entry not in seen:
        datas.append(entry)
        seen.add(entry)


datas = []
seen_data = set()

# These package resources are part of runtime behavior (NiceGUI frontend,
# language models, and the optional Japanese morphology dictionary). The
# Windows build installs all these packages from requirements_full.txt; fail
# the build rather than silently producing a partial bundle if one is absent.
for package in (
    "nicegui",
    "lingua",
    "fugashi",
    "jaconv",
    "pykakasi",
    "wordfreq",
    "unidic_lite",
):
    for source, destination in collect_data_files(package):
        entry = (source, destination)
        if entry not in seen_data:
            datas.append(entry)
            seen_data.add(entry)

# Project data/config files used at runtime. Credentials, caches, reports, and
# user preferences are deliberately not copied into the executable.
for relative in (
    "phrases.json",
    "romaji_kanwa_set.pkl",
    "tr_wordset_clean.pkl",
    "tr_words_wiktionary.txt",
    "translator_config.json",
    "prompt_template.json",
    "series_glossary.json",
    "offline_db_meta.json",
    "offline_wikidata_chars.json",
    "offline_wikidata_entities.json",
    "fandom_blacklist.json",
):
    add_local_data(ROOT / relative, datas, seen_data)

# ng_app.py serves this script from _DIR/ng_sounds.js in both development and
# frozen modes, so flatten the UI-local source file to the bundle root.
add_local_data(ROOT / "Sadece Çeviri/ng_sounds.js", datas, seen_data, destination=".")

for pattern in (
    "data/*",
    "assets/**/*",
    "fonts/*",
    "glossary/*.json",
    "termbase/*.json",
):
    for path in ROOT.glob(pattern):
        add_local_data(path, datas, seen_data)

hiddenimports = [
    # Worker entry points are reached through runpy/importlib, not static imports.
    "manual_translator",
    "subtitle_syntax_registry",
    "subtitle_protection_router",
    "ass_protection_engine",
    "universal_subtitle_protection",
    "unknown_syntax_telemetry",
    "ass_inline_span_translator",
    "ass_gradient_interpolator",
    "ass_karaoke_retimer",
    "ass_qa_checker",
    "media_selection_store",
    "media_id.torrent_parser",
    "media_id.ai_normalizer",
    "media_id.verified_identity",
    "media_id.extended_sources",
    "glossary.builder",
    "glossary.mw_client",
    "glossary.id_wiki_discovery",
    "glossary.char_gate",
    "glossary.clean_extractor",
    "glossary.franchise_cache",
    "glossary.inflection_matcher",
    "glossary.prescan_orchestrator",
    "glossary.extended_lore_sources",
    "glossary.wiki_evidence_presenter",
    "processor.dialogue_continuity",
    "processor.turkish_subtitle_polish",
    "processor.translation_quality_report",
    "processor.ass_effect_sanitizer",
    "processor.song_classifier",
    "processor.song_translation_engine",
    "processor.pipeline_flight_recorder",
    "translator_pkg.response_parser",
    # UI page modules are assembled by compatibility shims.
    "pages",
    "pages.about",
    "pages.accounts",
    "pages.api_keys",
    "pages.dashboard",
    "pages.datasources",
    "pages.diagnostics",
    "pages.glossary_page",
    "pages.helpers",
    "pages.notifications",
    "pages.reports",
    "pages.settings",
    "pages.subtitle_syntax",
    "pages.theme",
    "pages.translate",
    # Packages loaded lazily or through the embedded-vendor path.
    "pysubs2",
    "pyonfx",
    "ass_tag_parser",
    "fugashi",
    "unidic_lite",
]

for package in (
    "nicegui",
    "lingua",
    "webview",
    "pysubs2",
    "pyonfx",
    "ass_tag_parser",
    "fugashi",
    "pykakasi",
    "wordfreq",
):
    hiddenimports.extend(collect_submodules(package))

hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    [str(ENTRY_POINT)],
    pathex=[str(ROOT), str(UI_DIR), str(VENDOR_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NEXUS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    # The Windows PE resource supplies the default icon for NEXUS.exe and for
    # pywebview's window/taskbar when it extracts the icon from sys.executable.
    icon=str(ROOT / "assets" / "nexus_icon.ico"),
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # Preserve existing asset paths in the bundle. All mutable data is routed
    # through nexus_paths to a writable directory outside the installation.
    contents_directory=".",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="NEXUS",
)
