"""
ng_config.py — Renkler, sabitler, config yükleme/kaydetme
"""
import os, json, sys
from datetime import datetime
from nexus_paths import user_root

# BASE_DIR is the read-only UI/assets folder. PARENT_DIR is the writable user
# folder for preferences, keys and glossary data in frozen builds. Source-tree
# execution keeps the old layout unless NEXUS_USER_DIR is explicitly supplied.
_NEXUS_USER_DIR = os.environ.get('NEXUS_USER_DIR', '')
if getattr(sys, 'frozen', False):
    BASE_DIR = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
    PARENT_DIR = str(user_root())
    if BASE_DIR not in sys.path:
        sys.path.insert(0, BASE_DIR)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    PARENT_DIR = _NEXUS_USER_DIR or os.path.dirname(BASE_DIR)
if getattr(sys, 'frozen', False) or _NEXUS_USER_DIR:
    os.makedirs(PARENT_DIR, exist_ok=True)

SCRIPT_TRANSLATOR  = os.path.join(BASE_DIR, "manual_translator.py")
# Source-mode code remains in the checkout even when NEXUS_USER_DIR redirects
# writable data elsewhere; frozen worker_command dispatches via the EXE.
_SCRIPT_CODE_DIR  = PARENT_DIR if getattr(sys, 'frozen', False) else os.path.dirname(BASE_DIR)
SCRIPT_QA          = os.path.join(_SCRIPT_CODE_DIR, "ass_qa_checker.py")
SCRIPT_GLOSSARY    = os.path.join(_SCRIPT_CODE_DIR, "fandom_glossary.py")

_WORKER_SCRIPTS = {
    "manual": SCRIPT_TRANSLATOR,
    "qa": SCRIPT_QA,
    "glossary": SCRIPT_GLOSSARY,
}


def worker_command(mode: str, args=()) -> list[str]:
    """Build a child-process command that works in Python and frozen builds.

    PyInstaller's ``sys.executable`` is the application EXE, not a Python
    interpreter capable of opening a source ``.py`` file. Frozen workers are
    therefore routed back through ng_app.py's ``--nexus-worker`` dispatcher.
    """
    if mode not in _WORKER_SCRIPTS:
        raise ValueError(f"Unknown NEXUS worker mode: {mode}")
    worker_args = [str(arg) for arg in args]
    if getattr(sys, "frozen", False):
        return [sys.executable, "--nexus-worker", mode, *worker_args]
    return [sys.executable, "-u", _WORKER_SCRIPTS[mode], *worker_args]


def prepare_worker_env(env=None) -> dict:
    """Return a worker environment with PyInstaller's inherited state reset."""
    worker_env = dict(os.environ if env is None else env)
    worker_env.setdefault("PYTHONUNBUFFERED", "1")
    worker_env.setdefault("PYTHONIOENCODING", "utf-8")
    worker_env.setdefault("NO_COLOR", "1")
    if getattr(sys, "frozen", False):
        worker_env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return worker_env


PREFS_FILE         = os.path.join(PARENT_DIR, "user_preferences.json")

# Çeviri öncesi kullanıcı onaylı bağlam override'ı (GUI'de önizlenip seçilir)
CONTEXT_OVERRIDE_FILE = os.path.join(PARENT_DIR, "nexus_context_override.json")
TRANS_CFG          = os.path.join(PARENT_DIR, "translator_config.json")
API_FILE           = os.path.join(PARENT_DIR, "api_keys.txt")
EX_FILE            = os.path.join(PARENT_DIR, "exhausted_api_keys.txt")
GLOSSARY_FILE      = os.path.join(PARENT_DIR, "series_glossary.json")
REPORT_DIR         = os.path.join(PARENT_DIR if getattr(sys, 'frozen', False) else BASE_DIR,
                                  "Çevrilenler")

# Bundled assets are read-only: central reports live in the user's folder.
REPORTS_CENTRAL_DIR = os.path.join(PARENT_DIR if getattr(sys, 'frozen', False) else BASE_DIR,
                                   "reports")
os.makedirs(REPORTS_CENTRAL_DIR, exist_ok=True)


def collect_html_reports(source_path: str) -> list[str]:
    """
    source_path (dosya ya da klasör) yakınındaki Çevrilenler/ içindeki
    tüm .report.html dosyalarını REPORTS_CENTRAL_DIR'e kopyalar.
    Kopyalanan dosyaların yollarını döndürür.
    """
    import shutil, glob as _glob
    if not source_path or not os.path.exists(source_path):
        return []

    # Kaynak dizinini belirle
    src_dir = source_path if os.path.isdir(source_path) else os.path.dirname(source_path)

    # Taranacak yerler: kaynak dizin + Çevrilenler/ alt klasörü
    search_roots = [
        src_dir,
        os.path.join(src_dir, "Çevrilenler"),
        os.path.join(src_dir, "Çevrilecekler"),
    ]

    copied = []
    for root in search_roots:
        if not os.path.isdir(root):
            continue
        # Özyinelemeli tara
        for dirpath, _, files in os.walk(root):
            for fname in files:
                # Never copy unrelated HTML (e.g. a user's local web page)
                # into the app's served report directory.
                if not fname.lower().endswith(".report.html"):
                    continue
                src_file = os.path.join(dirpath, fname)
                dst_file = os.path.join(REPORTS_CENTRAL_DIR, fname)
                # Eğer aynı dosya zaten varsa üzerine yaz (daha yeniyse)
                try:
                    if (not os.path.exists(dst_file) or
                            os.path.getmtime(src_file) > os.path.getmtime(dst_file)):
                        shutil.copy2(src_file, dst_file)
                        copied.append(dst_file)
                except Exception:
                    pass
    return copied

# ─── Cyberpunk renk paleti (glassmorphic) ────────────────────────────────────
C = {
    "BG":        "#0D0E15",
    "BG2":       "#161825",
    "SIDEBAR":   "rgba(0,0,0,0.35)",
    "PANEL":     "rgba(0,0,0,0.40)",
    "CARD":      "rgba(0,0,0,0.30)",
    "BORDER":    "rgba(255,255,255,0.10)",
    "PURPLE":    "#7c3aed",
    "PURPLE2":   "#9d5ff5",
    "CYAN":      "#00d4ff",
    "CYAN2":     "#64ffda",
    "GREEN":     "#10b981",
    "RED":       "#ef4444",
    "YELLOW":    "#f59e0b",
    "PINK":      "#ec4899",
    "TEXT":      "#e2e8f0",
    "SUB":       "#dde3f5",
    "MUTED":     "#bec8e8",
    "GLASS":     "rgba(255,255,255,0.06)",
}

# ─── Config yükleme / kaydetme ───────────────────────────────────────────────
def load_prefs() -> dict:
    defaults = {
        "ai_model":              "",  # Pick a model from a live provider catalog.
        "ai_provider":           "openrouter",
        "allow_openrouter_preparation": False,  # AG -> OR optional AI preparation requires opt-in.
        "source_lang":           "English",
        "target_lang":           "Turkish",
        "target_language_code":  "tr",   # ISO 639-1 — dedektör/verifier/dil header
        "batch_size":            10,
        # Varsayılan 1500: translator config'teki etkili değerle aynı
        # (slider'ın gösterdiği = kodun kullandığı)
        "max_byte_batch":        1500,
        "only_english":          True,
        # NSFW terminoloji sözlüğü — translator config'use_glossary ile senkron
        "hentai_glossary":       True,
        # ── Denetim: kanonik defaults (GUI + kod aynı default'u görsün) ──
        "qa_rescue_pass":        True,    # QA kurtarma geçişi
        "qa_rescue_signs":       True,    # QA imza kurtarma
        "fail_safe_translation": False,   # Hiç çeviri yoksa batch'i durdur
        "hstream_mode":          False,   # Prompt şişmesi önleme modu
        "rescue_pass":           True,    # Satır-içi kurtarma geçişi
        "translate_song_lyrics": True,    # Şarkı sözü çevirisi
        "ignore_song_style_for_romaji": False,
        "line_merge_mode":       "default",
        "max_retries":           6,
        "account_rpm_limit":     20,
        "batch_delay_seconds":   3,
        "content_type":          "auto",
        "write_language_header": True,
        "check_timing_overlaps": True,
        "validate_cps_cpl":      True,
        "collapse_animation_frames": True,
        "use_fandom_glossary":   True,
        "generate_html_report":  True,
        "use_episode_context":   True,
        "nsfw_mode":             False,
        "protect_positioning":   True,
        "clean_complex_effects": True,   # Karmaşık ASS efekt katmanlarını + vektörleri temizle
        "romaji_block":          True,
        "skip_romaji_mode":      True,   # romaji_block ile senkron — translator bu anahtarı kullanır
        "use_style_suffix_detection": True,
        "use_song_lyrics_pass":  True,
        "use_karaoke_collapse":  False,  # Timed cues remain intact in lossless mode.
        "force_no_style":        False,
        "content_detect":        True,
        "cps_shorten":           False,
        "max_line_length":       65,   # auto_split_line eşiği ile aynı (eski etkili değer)
        "force_translate":       True,
        "natural_dialogue":      True,
        # ── Çeviri motor kontrol ───────────────────────────────────────────────
        "translate":             True,   # False = çeviri kapalı (sadece temizleme)
        "clean_sub":             True,   # Alt yazı temizleme
        "smart_merge":           True,   # Akıllı satır birleştirme
        "simple_mode":           True,   # True=her dosya bağımsız, False=gelişmiş key rotation
        "sub_format":            "ASS",  # Çıktı formatı: ASS, SRT, VTT, ALL
        "per_file_delay":        15,     # Dosyalar arası bekleme süresi (sn)
        # ── UI tercihler ─────────────────────────────────────────────────────
        "ui_theme":               "nexus",
        "ui_sound":               True,
        "delay":                  0,
        "delay_sn":               0,
        # ── Otomatik tespit edilen meta (translator doldurur, UI default None) ─
        "media_title":            None,
        "manual_media_type":       "unknown",
        "episode":                None,
        "season":                 None,
    }
    if os.path.exists(PREFS_FILE):
        try:
            with open(PREFS_FILE, "r", encoding="utf-8") as f:
                defaults.update(json.load(f))
        except Exception:
            pass
    return defaults

def save_prefs(p: dict):
    existing = {}
    if os.path.exists(PREFS_FILE):
        try:
            with open(PREFS_FILE, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass
    existing.update(p)
    with open(PREFS_FILE, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=4, ensure_ascii=False)

def load_trans_cfg() -> dict:
    defaults = {
        "batch_size": 10, "timeout": 600,
        "delay_between_calls": 0, "max_retries": 6,
        "system_prompt": "", "ignore_cache": False,
        "api_url": "https://openrouter.ai/api/v1/chat/completions",
    }
    if os.path.exists(TRANS_CFG):
        try:
            with open(TRANS_CFG, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            # Boş string değerler default'u ezmemeli (özellikle api_url)
            for k, v in loaded.items():
                if isinstance(v, str) and v.strip() == "" and k in defaults and isinstance(defaults[k], str) and defaults[k]:
                    continue  # boş string geldi, default'u koru
                defaults[k] = v
        except Exception:
            pass
    return defaults


def save_trans_cfg(cfg: dict):
    existing = {}
    if os.path.exists(TRANS_CFG):
        try:
            with open(TRANS_CFG, "r", encoding="utf-8") as f:
                existing = json.load(f)
        except Exception:
            pass
    existing.update(cfg)
    with open(TRANS_CFG, "w", encoding="utf-8") as f:
        json.dump(existing, f, indent=4, ensure_ascii=False)

def load_glossary() -> dict:
    if os.path.exists(GLOSSARY_FILE):
        try:
            with open(GLOSSARY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

def api_counts() -> tuple[int, int]:
    def _c(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return sum(1 for l in f if l.strip())
        except Exception:
            return 0
    return _c(API_FILE), _c(EX_FILE)

def total_terms(glossary: dict) -> int:
    total = 0
    for data in glossary.values():
        for lst in data.get("terms", {}).values():
            total += len(lst)
    return total

def get_models(provider: str) -> list[str]:
    """Live models for one provider only (errors must not expose stale IDs)."""
    from model_catalog import fetch_catalog
    return list(fetch_catalog(provider, load_trans_cfg(), API_FILE).models)
