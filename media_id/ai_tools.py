"""
media_id/ai_tools.py
====================
AI destekli medya tanımlama.
"""
import os, re, sys, json, time, hashlib, threading
import requests
from typing import Optional
from nexus_diagnostics import record, record_provider_exception
from provider_guard import ProviderHalt, provider_halted, provider_post
from media_id.constants import *

_AI_CLASSIFY_CACHE = {}
# Oturum içi başarısızlık kayıtları: Antigravity ReadTimeout/JSONDecodeError
# gibi hatalarda aynı seri için sonraki bölümler tekrar AI'ya çıkmasın;
# regex/Jikan/AniList/disk önbelleği fallback'i devrede kalsın.
_AI_CLASSIFY_FAILED: set = set()            # başarısız sınıflandırma girdileri
_AI_CLASSIFY_FAILED_ANCHORS: set = set()    # başarısız seri çapaları (parent/stem)
_AI_SKIP_LOGGED: set = set()                # bir kez yazılan atlama logları
_IDENTIFY_FAILED_ANCHORS: set = set()       # başarısız dosya-adı analizi çapaları
_ai_session_lock = threading.Lock()
_key_cursor = 0


def _session_anchor(filename: str) -> str:
    """Aynı serinin tüm bölüm dosyaları için ortak oturum çapası.

    ``"Üst Klasör / dosya.ass"`` biçimindeki girdide üst klasör adı,
    düz dosya adlarında ise SxxExx/yıl etiketleri arındırılmış başlık
    (``_clean_title``) kullanılır.
    """
    name = str(filename or '')
    if ' / ' in name:
        parent = name.split(' / ', 1)[0].strip()
    else:
        parent = os.path.basename(os.path.dirname(name)).strip()
    if parent:
        return re.sub(r'[^a-z0-9]+', ' ', parent.lower()).strip()
    stem = os.path.splitext(os.path.basename(name))[0]
    try:
        from media_id.episode import _clean_title
        stem = _clean_title(stem) or stem
    except Exception:
        pass
    return re.sub(r'[^a-z0-9]+', ' ', str(stem).lower()).strip()


def _mark_classify_failed(fn: str, anchor: str = '') -> None:
    with _ai_session_lock:
        _AI_CLASSIFY_FAILED.add(fn)
        if anchor:
            _AI_CLASSIFY_FAILED_ANCHORS.add(anchor)


def _classify_blocked(fn: str, anchor: str) -> bool:
    """Bu oturumda aynı seri/girdi için AI sınıflandırma daha önce başarısız mı?"""
    with _ai_session_lock:
        blocked = fn in _AI_CLASSIFY_FAILED or (bool(anchor) and anchor in _AI_CLASSIFY_FAILED_ANCHORS)
        log_key = anchor or fn
        if blocked and log_key not in _AI_SKIP_LOGGED:
            _AI_SKIP_LOGGED.add(log_key)
            print(f"[MediaID] AI siniflandirma bu oturumda daha once basarisiz "
                  f"(seri: '{log_key}'); tekrar denenmedi, fallback aktif.")
        return blocked


def _reset_ai_session_state() -> None:
    """Oturum içi AI deneme kayıtlarını sıfırla (testler)."""
    with _ai_session_lock:
        _AI_CLASSIFY_CACHE.clear()
        _AI_CLASSIFY_FAILED.clear()
        _AI_CLASSIFY_FAILED_ANCHORS.clear()
        _AI_SKIP_LOGGED.clear()
        _IDENTIFY_FAILED_ANCHORS.clear()


def _ai_get_api_key():
    """api_keys.txt'den tum OpenRouter key'lerini doner. (key_list, endpoint)"""
    root_dir = os.environ.get('NEXUS_USER_DIR') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    keys_path = os.path.join(root_dir, "api_keys.txt")
    if os.path.exists(keys_path):
        try:
            with open(keys_path, "r", encoding="utf-8") as _f:
                _lines = [l.strip() for l in _f if l.strip().startswith('sk-or-')]
            if _lines:
                return _lines, "https://openrouter.ai/api/v1/chat/completions"
        except Exception:
            pass
    return [], None


def _ai_query_direct(prompt: str, max_tokens: int = 180, temperature: float = 0.0) -> str | None:
    """translator_config.json ve user_preferences.json ayarlarina gore AI'ya dogrudan istek gonderir."""
    # Parent directory check for root configs
    root_dir = os.environ.get('NEXUS_USER_DIR') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _tcfg = {}
    try:
        _cfg_path = os.path.join(root_dir, 'translator_config.json')
        if not os.path.exists(_cfg_path):
            _cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'translator_config.json')
        if os.path.exists(_cfg_path):
            with open(_cfg_path, 'r', encoding='utf-8') as _f:
                loaded = json.load(_f)
                _tcfg = loaded if isinstance(loaded, dict) else {}
    except Exception:
        pass

    from model_catalog import CatalogError, ag_chat_url, auxiliary_model, preparation_routes
    try:
        _ag_url = ag_chat_url(_tcfg.get('antigravity_url',
                                        'http://localhost:8045/v1/chat/completions'))
    except CatalogError:
        _ag_url = ''
    _ag_key = _tcfg.get('antigravity_api_key', '')
    pref = {}
    try:
        _pref_path = os.path.join(root_dir, 'user_preferences.json')
        if os.path.exists(_pref_path):
            with open(_pref_path, 'r', encoding='utf-8') as _f:
                loaded = json.load(_f)
                pref = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        pass
    routes = preparation_routes(pref, _tcfg)
    keys_path = os.path.join(root_dir, 'api_keys.txt')

    def _try_antigravity() -> str | None:
        if provider_halted('antigravity'):
            return None  # Never query a new model catalog after access was denied.
        try:
            ag_id = auxiliary_model('antigravity', pref, _tcfg, keys_path)
        except ProviderHalt as exc:
            print(f"[MediaID] {exc}")
            return None
        if not _ag_url or not ag_id:
            record("provider_unavailable", stage="media_id", provider="antigravity")
            return None
        ag_model_name = ag_id.removeprefix('AG:')
        try:
            print(f"[MediaID] Antigravity ile istek gonderiliyor: {ag_model_name} @ {_ag_url}")
            _headers = {"Content-Type": "application/json"}
            if _ag_key:
                _headers["Authorization"] = f"Bearer {_ag_key}"
            _payload = {
                "model": ag_model_name,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens, "temperature": temperature,
            }
            _resp = provider_post('antigravity', _ag_url, stage='media_id',
                                  headers=_headers, json=_payload, timeout=15)
            if _resp.status_code == 200:
                try:
                    content = _resp.json()["choices"][0]["message"]["content"].strip()
                except (ValueError, KeyError, IndexError, TypeError):
                    # Proxy 200 döndü ama gövde JSON değil (bozuk/HTML yanıt).
                    record("provider_error", stage="media_id", provider="antigravity", status=200)
                    print("[MediaID] Antigravity gecersiz JSON yaniti (proxy) → "
                          "regex/Jikan/AniList fallback'e dusuluyor")
                    return None
                if content:
                    return content
                record("provider_error", stage="media_id", provider="antigravity", status=200)
                return None
            record("provider_http_error", stage="media_id", provider="antigravity",
                   status=_resp.status_code)
            print(f"[MediaID] Antigravity HTTP {_resp.status_code}")
        except ProviderHalt as exc:
            print(f"[MediaID] {exc}")  # Numeric status only; journaled at the gate.
        except Exception as e:
            record_provider_exception(e, stage="media_id", provider="antigravity")
            if isinstance(e, requests.exceptions.Timeout) or 'Timeout' in type(e).__name__:
                print("[MediaID] Antigravity baglanti hatasi (zaman asimi) → "
                      "regex/Jikan/AniList fallback'e dusuluyor")
            elif isinstance(e, ValueError):  # json.JSONDecodeError bir ValueError'dur
                print("[MediaID] Antigravity baglanti hatasi (gecersiz JSON) → "
                      "regex/Jikan/AniList fallback'e dusuluyor")
            else:
                print(f"[MediaID] Antigravity baglanti hatasi ({type(e).__name__}); ayrıntılar gizli")
        return None

    def _try_keymanager() -> str | None:
        global _key_cursor
        model_or = auxiliary_model('openrouter', pref, _tcfg, keys_path)
        keys_list, endpoint = _ai_get_api_key()
        if not keys_list or not endpoint or not model_or:
            record("provider_unavailable", stage="media_id", provider="openrouter")
            print("[MediaID] Canlı OpenRouter modeli veya key bulunamadı.")
            return None
        endpoint = _tcfg.get('api_url') or endpoint

        total = len(keys_list)
        for i in range(total):
            idx = (_key_cursor + i) % total
            api_key = keys_list[idx]
            try:
                print(f"[MediaID] OpenRouter ile istek gonderiliyor (Key index: {idx}; URL gizli)")
                _headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                _payload = {
                    "model": model_or,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": max_tokens, "temperature": temperature,
                }
                _resp = requests.post(endpoint, headers=_headers, json=_payload, timeout=12)
                if _resp.status_code != 200:
                    record("provider_http_error", stage="media_id", provider="openrouter",
                           status=_resp.status_code)
                    if _resp.status_code in (402, 429):
                        _key_cursor = (idx + 1) % total
                    continue
                _key_cursor = idx
                content = _resp.json()["choices"][0]["message"]["content"].strip()
                if content:
                    return content
                record("provider_error", stage="media_id", provider="openrouter", status=200)
            except Exception as exc:
                record_provider_exception(exc, stage="media_id", provider="openrouter")
                continue
        return None

    if not routes:
        print("[MediaID] Secili AI saglayicisi yok; AI siniflandirma atlandi.")
        return None
    for route in routes:
        if route == 'google':
            print("[MediaID] Dogrudan Google API destegi yok; opsiyonel AI atlandi.")
            continue
        print(f"[MediaID] Yonlendirme: {route} deneniyor.")
        text = _try_antigravity() if route == 'antigravity' else _try_keymanager()
        if route == 'antigravity' and provider_halted('antigravity'):
            return None  # Do not route around an explicit proxy denial.
        if text:
            return text
    if routes == ('antigravity',):
        print("[MediaID] Antigravity basarisiz; OpenRouter hazirlik yedegi kapali, regex/API kaynaklari kullanilacak.")
    return None


def _ai_classify_media(filename: str):
    """
    Dosya adi AI'ya gonderilir: title + alt_title + search_hint + media_type + season doner.
    3 katmanli arama icin gerekli.

    Oturum içi dayanıklılık: aynı seri çapası (üst klasör / temizlenmiş
    başlık) için bir kez başarısız olan AI sınıflandırma, aynı çalıştırmada
    sonraki bölümlerde tekrar denenmez — doğrudan regex fallback'e düşülür.
    """
    fn = os.path.splitext(os.path.basename(filename))[0]
    anchor = _session_anchor(filename)
    with _ai_session_lock:
        if fn in _AI_CLASSIFY_CACHE:
            return _AI_CLASSIFY_CACHE[fn]
    if _classify_blocked(fn, anchor):
        return None

    prompt = (
        "Analyze this video/subtitle filename and identify the media.\n"
        f"Filename: {fn}\n\n"
        "Return ONLY a JSON object (no markdown, no extra text):\n"
        '{\n'
        '  "title": "Title as recognized / Romaji if anime (e.g. Oshi no Ko)",\n'
        '  "alt_title": "Official English title if meaningfully different, else null",\n'
        '  "search_hint": "Best search query for MAL/AniList/TMDB",\n'
        '  "media_type": "anime OR series OR movie",\n'
        '  "season": 3,\n'
        '  "season_title": "Official title for THIS season only (e.g. Sword Art Online: Alicization for S3) or null",\n'
        '  "part": null\n'
        '}\n\n'
        "Rules:\n"
        "- title: Recognized title (Romaji for anime is fine).\n"
        "- alt_title: English ONLY if meaningfully different. null otherwise.\n"
        "  Example: 'Kimetsu no Yaiba' -> alt_title: 'Demon Slayer'\n"
        "  Example: 'Oshi no Ko' -> alt_title: null\n"
        "- search_hint: Form most likely to match on MAL/AniList/TMDB.\n"
        "  Abbreviated: 'TenSura' -> search_hint: 'Tensei shitara Slime Datta Ken'\n"
        "- media_type: anime=Japanese animation (including anime movies/films), series=live-action TV, movie=live-action film\n"
        "- season: integer or null (S03 -> 3)\n"
        "- season_title: Official title for this specific season if it differs from base title.\n"
        "  Examples: SAO S3 -> 'Sword Art Online: Alicization' | AoT S4 -> 'Attack on Titan: The Final Season'\n"
        "  If title doesn't change between seasons, set null.\n"
        "- part: integer or null (Movie 2 -> 2)\n"
        "- If unsure, write UNKNOWN\n"
        "JSON:"
    )

    _text = _ai_query_direct(prompt, max_tokens=180, temperature=0)
    if not _text:
        # Timeout / JSONDecodeError / rota yok → bu seri oturumda tekrar denenmesin.
        _mark_classify_failed(fn, anchor)
        return None

    # 4. Yanıtı Parse Et
    try:
        if "```" in _text:
            _text = _text.split("\n", 1)[-1].rsplit("```", 1)[0]
        _text = _text.strip()

        _r = json.loads(_text)
        _title = (_r.get("title") or "").strip().strip('"').strip("'")
        _alt   = (_r.get("alt_title") or "").strip().strip('"').strip("'") or None
        _hint  = (_r.get("search_hint") or "").strip().strip('"').strip("'") or None
        _mtype = (_r.get("media_type") or "").strip().lower()
        _season       = _r.get("season")
        _season_title = (_r.get("season_title") or "").strip().strip(chr(34)).strip(chr(39)) or None
        _part         = _r.get("part")

        if not _title or "UNKNOWN" in _title.upper():
            _mark_classify_failed(fn, anchor)  # AI tanıyamadı → oturumda tekrar deneme
            return None
        if _mtype not in ("anime", "series", "movie"):
            _mtype = "unknown"
        try: _season = int(_season) if _season is not None else None
        except (ValueError, TypeError): _season = None
        try: _part = int(_part) if _part is not None else None
        except (ValueError, TypeError): _part = None

        if _alt and _alt.lower() == _title.lower(): _alt = None
        if _hint and _hint.lower() == _title.lower(): _hint = None

        _out = {
            "title": _title, "alt_title": _alt, "search_hint": _hint,
            "media_type": _mtype, "season": _season,
            "season_title": _season_title, "part": _part
        }
        _AI_CLASSIFY_CACHE[fn] = _out
        return _out
    except Exception as e:
        print(f"[MediaID] Yanit ayristirma hatasi ({type(e).__name__}); içerik gizli")
    _mark_classify_failed(fn, anchor)
    return None


def _ai_identify_title(raw_filename: str, translator=None) -> str | None:
    """Yapay zekaya dosya adindan medya basligini tespit ettirir."""
    _anchor = _session_anchor(raw_filename)
    if _anchor:
        with _ai_session_lock:
            if _anchor in _IDENTIFY_FAILED_ANCHORS:
                if _anchor not in _AI_SKIP_LOGGED:
                    _AI_SKIP_LOGGED.add(_anchor)
                    print(f"[MediaID] AI dosya adi analizi bu oturumda daha once basarisiz "
                          f"(seri: '{_anchor}'); tekrar denenmedi.")
                return None
    _identify_result = None
    try:
        prompt = (
            f"What anime, movie or TV series is this subtitle/video filename from?\n"
            f"Filename: {raw_filename}\n\n"
            "Rules:\n"
            "- Return ONLY the exact title (nothing else)\n"
            "- If anime: return the official English title\n"
            "- If you cannot determine it, return: UNKNOWN\n"
            "Title:"
        )
        if translator is not None:
            result = translator.translate_single_line(prompt)
        else:
            result = _ai_query_direct(prompt, max_tokens=100)

        if result and "UNKNOWN" not in result.upper() and len(result.strip()) < 100:
            _identify_result = result.strip().strip('"').strip("'")
    except Exception:
        pass
    if _identify_result is None and _anchor:
        # Timeout/JSON/UNKNOWN → aynı seri oturumda tekrar AI'ya çıkmasın.
        with _ai_session_lock:
            _IDENTIFY_FAILED_ANCHORS.add(_anchor)
    return _identify_result


def _ai_fill_gaps(metadata: dict, translator=None) -> dict:
    """API'dan gelen metadata'da eksik alanlari yapay zeka ile doldur."""
    title = metadata.get("title", "")
    missing = []
    if not metadata.get("genres"):
        missing.append("genres (comma-separated list)")
    if not metadata.get("characters"):
        missing.append("main characters (comma-separated list of 5-8 names)")
    if not metadata.get("synopsis"):
        missing.append("a 2-sentence synopsis")

    if not missing:
        return metadata

    try:
        prompt = f'For the anime/series: "{title}"\nProvide ONLY the following:\n'
        for i, m in enumerate(missing, 1):
            prompt += f"{i}. {m}\n"
        prompt += "\nRespond in this exact format:\n"
        for i, m in enumerate(missing, 1):
            prompt += f"{i}. [answer]\n"

        if translator is not None:
            result = translator.translate_single_line(prompt)
        else:
            result = _ai_query_direct(prompt, max_tokens=300)

        if not result:
            return metadata

        rlines = [l.strip() for l in result.strip().split("\n") if l.strip()]
        for i, field_desc in enumerate(missing):
            if i < len(rlines):
                val = re.sub(r'^\d+\.\s*', '', rlines[i]).strip()
                if "genres" in field_desc:
                    metadata["genres"] = [g.strip() for g in val.split(",") if g.strip()]
                elif "characters" in field_desc:
                    metadata["characters"] = [c.strip() for c in val.split(",") if c.strip()]
                elif "synopsis" in field_desc:
                    metadata["synopsis"] = val
    except Exception as e:
        print(f"{Fore.YELLOW}[MediaID] AI fill hatasi ({type(e).__name__}); içerik gizli{Style.RESET_ALL}")

    return metadata


def _try_source(name: str, fn, *args) -> tuple:
    """Tek kaynak denemesi. (metadata, source_name) doner."""
    print(f"{Fore.CYAN}   [MediaID] {name} sorgulanıyor...{Style.RESET_ALL}", end=' ', flush=True)
    try:
        result = fn(*args)
        if result:
            print(f"{Fore.GREEN}Bulundu!{Style.RESET_ALL}")
            return result, name
        else:
            print(f"{Fore.YELLOW}Bulunamadi.{Style.RESET_ALL}")
    except Exception as e:
        print(f"{Fore.RED}Hata: {e}{Style.RESET_ALL}")
    time.sleep(REQUEST_DELAY)
    return None, None


