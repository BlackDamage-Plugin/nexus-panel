"""termbase_manager.py — SHIM"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from termbase import *  # noqa
from termbase.paths import _split_title_season, _base_path, _chars_path, _path, _fresh, _load_keys, _make_keymanager
