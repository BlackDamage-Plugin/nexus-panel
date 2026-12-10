# -*- mode: python ; coding: utf-8 -*-
# build_manual.spec — Manuel Cevirici EXE (onefile)
# Duzeltildi: customtkinter tam bundle, PIL, darkdetect, pathex

import sys
from PyInstaller.utils.hooks import collect_data_files, collect_submodules, collect_all

# ── customtkinter (data + binary + hidden import) ─────────────────────────────
ctk_datas, ctk_binaries, ctk_imports = collect_all('customtkinter')

# ── darkdetect (customtkinter bağımlılığı) ────────────────────────────────────
try:
    dd_datas, dd_binaries, dd_imports = collect_all('darkdetect')
except Exception:
    dd_datas, dd_binaries, dd_imports = [], [], []

# ── PIL/Pillow ────────────────────────────────────────────────────────────────
try:
    pil_datas, pil_binaries, pil_imports = collect_all('PIL')
except Exception:
    pil_datas, pil_binaries, pil_imports = [], [], []

# ── englishidioms (phrases.json — deyim veritabanı, ~26 MB) ────────────────────
try:
    ei_datas, ei_binaries, ei_imports = collect_all('englishidioms')
except Exception:
    ei_datas, ei_binaries, ei_imports = [], [], []

import os
SPEC_DIR  = os.path.dirname(os.path.abspath(SPEC))   # Sadece Çeviri\
PARENT    = os.path.dirname(SPEC_DIR)                 # Python kodları\

a = Analysis(
    [os.path.join(SPEC_DIR, 'manual_gui.py')],
    pathex=[SPEC_DIR, PARENT],
    binaries=ctk_binaries + dd_binaries + pil_binaries,
    datas=(
        ctk_datas + dd_datas + pil_datas + ei_datas +
        # Proje içi .py dosyalarını EXE'ye göm
        [(os.path.join(PARENT, f), '.') for f in [
            'subtitle_processor.py', 'translator.py', 'media_identifier.py',
            'translation_report.py', 'episode_context.py', 'fandom_glossary.py',
            'idiom_scanner.py', 'romaji_filter.py', 'subtitle_tracks.py',
            'subtitle_position_helpers.py', 'utils.py', 'settings.py',
        ] if os.path.isfile(os.path.join(PARENT, f))]
    ),
    hiddenimports=(
        ctk_imports + dd_imports + pil_imports +
        [
            'customtkinter',
            'darkdetect',
            'tkinter',
            'tkinter.filedialog',
            'tkinter.messagebox',
            'tkinter.ttk',
            'PIL', 'PIL.Image', 'PIL.ImageTk',
            'pkg_resources.py2_compat',
            'packaging',
            'packaging.version',
            'packaging.specifiers',
            'packaging.requirements',
            # Medya tanimlama motoru
            'media_identifier',
            'subtitle_tracks',
            'requests',
            'requests.adapters',
            'requests.utils',
            'colorama',
            'colorama.ansi',
            'colorama.ansitowin32',
            # Yeni moduller
            'translation_report',
            'episode_context',
            'fandom_glossary',
            'subtitle_processor',
            'translator',
            'idiom_scanner',
            'englishidioms',
            'flashtext',
            # Proje icindeki yardimci moduller (eksik kalinca hata veriyordu)
            'romaji_filter',
            'subtitle_position_helpers',
            'utils',
            'settings',
            # 3rd party: ilerleme cubugu
            'tqdm',
            'tqdm.auto',
            'tqdm.utils',
            # requests alt modulleri (SSL/proxy sorunlari icin)
            'requests',
            'requests.adapters',
            'requests.auth',
            'requests.cookies',
            'requests.exceptions',
            'requests.models',
            'requests.sessions',
            'requests.utils',
            'urllib3',
            'urllib3.util',
            'urllib3.util.retry',
            'urllib3.util.ssl_',
            'certifi',
            # JSON / encoding
            'charset_normalizer',
            'idna',
        ]
    ),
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
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='Manuel Ceviri',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # GUI modu — konsol penceresi acilmaz
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
