"""
glossary/slug.py
================
Fandom slug üretme, wiki doğrulama, AI fallback.
"""
import os
import re
import json
import time
import threading
import requests
import urllib.parse
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Optional, Dict, List, Tuple
from datetime import datetime, timezone
from dataclasses import dataclass, field
from nexus_diagnostics import record, record_provider_exception
from glossary.models import REQUEST_TIMEOUT, HEADERS
from glossary.cache import _is_slug_blacklisted, _add_to_blacklist
# FIX41: _make_slug_candidates adım 5 bu fonksiyonları çağırıyordu ama import yoktu → NameError.
# (titles → characters → models zinciri slug'a geri dönmez.)
from glossary.titles import (
    _jikan_get_all_titles, _tvmaze_get_canonical_title, _tmdb_get_canonical_title,
)

try:
    import offline_db_manager as _offdb
    _OFFLINE_DB_OK = True
except ImportError:
    _OFFLINE_DB_OK = False

def _make_slug_candidates(title: str, media_type: str = 'auto') -> List[str]:
    """
    Medyadan olası Fandom wiki slug'larını üretir.
    Offline DB + medya türüne göre doğru API ile tüm başlık varyantları derlenir.

    media_type:
      'anime'        → Jikan/MAL: EN + romaji + synonyms
      'series'       → TVMaze:    Batı dizisi resmi başlığı
      'movie'        → TMDB:      Film resmi başlığı
      'unknown'/'auto' → Jikan → TVMaze → TMDB sırasıyla dener

    KURAL: Her tür YALNIZCA kendi veritabanını sorgular — veri karışmaz.
    """
    t = title.lower().strip()
    _mt = (media_type or 'auto').lower()
    candidates = []

    def _slug_variants(text: str):
        """Bir başlıktan slug varyantları üret (nospace + hyphen + ilk kelime)."""
        tl = text.lower().strip()
        if not tl:
            return
        nospace = re.sub(r'[^a-z0-9]', '', tl)
        if nospace and len(nospace) >= _MIN_SLUG_LEN:
            candidates.append(nospace)
        hyphen = re.sub(r'[^a-z0-9]+', '-', tl).strip('-')
        if hyphen and hyphen != nospace and len(hyphen) >= _MIN_SLUG_LEN:
            candidates.append(hyphen)
        # İlk anlamlı kelime: "Mikadono-san Shimai..." → "mikadono"
        first_w = re.sub(r'[^a-z0-9]', '', tl.split()[0]) if tl.split() else ''
        if len(first_w) >= _MIN_SLUG_LEN and first_w not in candidates:
            candidates.append(first_w)

    # 1) Ana başlık varyantları
    _slug_variants(t)

    # 2) Özel karakterleri kaldır ama boşlukları koru → ilk kelime(ler)
    words = re.sub(r'[^a-z0-9\s]', '', t).split()
    if words:
        if words[0] not in candidates:
            candidates.append(words[0])
        if len(words) >= 2:
            joined = ''.join(words[:2])
            if joined not in candidates:
                candidates.append(joined)

    # 3) Yaygın ön ek/sonek çıkar (the, a, an, season)
    clean = re.sub(r'\b(the|a|an|season\s*\d+)\b', '', t).strip()
    slug_clean = re.sub(r'[^a-z0-9]', '', clean)
    if slug_clean and slug_clean not in candidates:
        candidates.append(slug_clean)

    # 4) Offline DB'den tüm sinonimler (AniDB + manami — yerel, hızlı)
    if _OFFLINE_DB_OK:
        try:
            syn_titles = _offdb.get_all_titles_for_slug(title)
            for syn in syn_titles:
                _slug_variants(syn)
        except Exception:
            pass

    # 5) Medya türüne göre gerçek-zamanlı API — KURAL: karışma yok!
    #    anime   → Jikan (EN+romaji+synonyms)
    #    series  → TVMaze (resmi Batı dizi başlığı)
    #    movie   → TMDB (film başlığı)
    #    unknown/auto → Jikan önce, yoksa TVMaze, yoksa TMDB
    _api_titles: List[str] = []
    if _mt == 'anime':
        _api_titles = _jikan_get_all_titles(title)
    elif _mt == 'series':
        _api_titles = _tvmaze_get_canonical_title(title)
    elif _mt == 'movie':
        _api_titles = _tmdb_get_canonical_title(title, is_movie=True)
    else:  # unknown / auto
        _api_titles = _jikan_get_all_titles(title)
        if not _api_titles:
            _api_titles = _tvmaze_get_canonical_title(title)
        if not _api_titles:
            _api_titles = _tmdb_get_canonical_title(title, is_movie=False)
        if not _api_titles:
            _api_titles = _tmdb_get_canonical_title(title, is_movie=True)

    for alt in _api_titles:
        # [ALTIN KURAL] MAL external'dan gelen dogrudan Fandom slug'u
        if alt.startswith('__FANDOM_SLUG__:'):
            _direct = alt.split(':', 1)[1].strip()
            if _direct and len(_direct) >= _MIN_SLUG_LEN and _direct not in candidates:
                candidates.insert(0, _direct)  # EN BASA ekle — ilk denenir
            continue
        _slug_variants(alt)

    # Tekrar + boş + ambiguous eleyin
    seen = set()
    result = []
    for s in candidates:
        if s and len(s) >= _MIN_SLUG_LEN and s not in _AMBIGUOUS_SLUGS and s not in seen:
            seen.add(s)
            result.append(s)
    return result


# Yanlış pozitif riski yüksek çok kısa / genel slug'lar
# ("the", "is", "sword", "spice", "plastic", "made" gibi)
_MIN_SLUG_LEN = 5
_AMBIGUOUS_SLUGS = frozenset({
    'the', 'is', 'a', 'an', 'sword', 'spice', 'plastic', 'made',
    'log', 'high', 'love', 'blue', 'black', 'white', 'red', 'new',
    'one', 'two', 'zero', 'infinite', 'absolute', 'strike', 'grand',
    'trinity', 'dark', 'star', 'magic', 'angel', 'demon', 'dragon',
    'fire', 'ice', 'wind', 'earth', 'heaven', 'hell', 'rose', 'blood',
})


_WIKI_API_ENDPOINTS: dict = {}

def _get_fandom_api_url(slug: str) -> Optional[str]:
    if not slug or len(slug) < _MIN_SLUG_LEN or slug in _AMBIGUOUS_SLUGS:
        return None
    slug_lower = slug.lower()
    if slug_lower in _WIKI_API_ENDPOINTS:
        return _WIKI_API_ENDPOINTS[slug_lower]

    if _is_slug_blacklisted(slug):
        return None

    # 1. Kök dizin API kontrolü
    url = f"https://{slug}.fandom.com/api.php"
    try:
        r = requests.get(url + "?action=query&meta=siteinfo&format=json", timeout=REQUEST_TIMEOUT, headers=HEADERS)
        if r.status_code == 200 and "query" in r.json():
            _WIKI_API_ENDPOINTS[slug_lower] = url
            return url
    except Exception:
        pass

    # 2. Dil alt klasörleri kontrolü (İngilizce dışındaki wikiler için örn: es/api.php, tr/api.php, ja/api.php)
    for lang in ['tr', 'es', 'ja', 'fr', 'de', 'pl', 'ru', 'it', 'pt', 'zh']:
        lang_url = f"https://{slug}.fandom.com/{lang}/api.php"
        try:
            r = requests.get(lang_url + "?action=query&meta=siteinfo&format=json", timeout=REQUEST_TIMEOUT, headers=HEADERS)
            if r.status_code == 200 and "query" in r.json():
                _WIKI_API_ENDPOINTS[slug_lower] = lang_url
                return lang_url
        except Exception:
            pass

    return None


def _check_wiki(slug: str) -> bool:
    """Verilen slug'ın gerçek bir Fandom wiki'si olup olmadığını kontrol eder."""
    api_url = _get_fandom_api_url(slug)
    if api_url:
        return True
    _add_to_blacklist(slug)
    return False


def _check_wiki_and_get_real_slug(slug: str) -> Optional[str]:
    """
    Slug'ı doğrular ve gerçek/kanonik slug'ı (yönlendirmeleri takip ederek) döndürür.
    Döner: gerçek slug (string) veya None
    """
    if not slug or len(slug) < _MIN_SLUG_LEN or slug in _AMBIGUOUS_SLUGS:
        return None
    if _is_slug_blacklisted(slug):
        return None

    # Doğrudan meta=siteinfo sorgusuyla yönlendirmeyi takip et
    url = f"https://{slug}.fandom.com/api.php?action=query&meta=siteinfo&format=json"
    try:
        r = requests.get(url, timeout=REQUEST_TIMEOUT, headers=HEADERS)
        if r.status_code == 200 and "query" in r.json():
            general = r.json().get("query", {}).get("general", {})
            server_url = general.get("server", "") or r.url
            m = re.search(r'https://([^.]+)\.fandom\.com', server_url)
            if m:
                real_slug = m.group(1).lower()
                if real_slug and len(real_slug) >= _MIN_SLUG_LEN:
                    return real_slug
            return slug.lower()
    except Exception:
        pass

    # Eski wikia.com API — taşınan wikiler için gerçek slug'ı bul
    url_wikia = f"https://{slug}.wikia.com/api.php?action=query&meta=siteinfo&format=json"
    try:
        r2 = requests.get(url_wikia, timeout=REQUEST_TIMEOUT, headers=HEADERS)
        if r2.status_code == 200 and "query" in r2.json():
            base = r2.json().get("query", {}).get("general", {}).get("base", "")
            m = re.search(r'https://([^.]+)\.fandom\.com', base)
            if m:
                real_slug = m.group(1).lower()
                if real_slug and len(real_slug) >= _MIN_SLUG_LEN:
                    return real_slug
    except Exception:
        pass

    _add_to_blacklist(slug)
    return None


# ─── AI Destekli Slug Tespiti ─────────────────────────────────────────────────
# ── media_identifier.py ile AYNI key-rotator altyapısı ──────────────────────
# api_keys.txt'deki OpenRouter keyleri sırayla denenir.
# 402/429 (kota doldu) → sıradaki key'e geç.
# Başka hata → aynı key'de devam (geçici ağ sorunu olabilir).
# Bu, media_identifier._ai_classify_media() ile birebir aynı mantık.

_WIKI_AI_KEY_CURSOR = 0   # Modül geneli cursor (session boyunca ilerler)

def _wiki_ai_data_dir() -> str:
    """Use the same key/preferences folder as the UI and translation worker."""
    return (os.environ.get('NEXUS_USER_DIR') or
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _get_all_api_keys():
    """Return only OpenRouter keys; never send another provider's key to OR."""
    key_file = os.path.join(_wiki_ai_data_dir(), 'api_keys.txt')
    try:
        with open(key_file, encoding='utf-8') as f:
            keys = [line.strip() for line in f if line.strip().startswith('sk-or-')]
        if keys:
            return keys, "https://openrouter.ai/api/v1/chat/completions"
    except (OSError, UnicodeError):
        pass
    return [], None


def _verify_wiki_relevance(slug: str, anime_title: str, verbose: bool = True) -> bool:
    """
    Checks if a Fandom subdomain (slug) is actually relevant to the anime_title.
    Queries the wiki's siteinfo, Main Page (with redirect resolution),
    and falls back to search API if direct keywords match is ambiguous.
    """
    if not slug:
        return False

    title = anime_title.lower().strip()
    syns = []
    if _OFFLINE_DB_OK:
        try:
            syns = [s.lower().strip() for s in _offdb.get_all_titles_for_slug(anime_title) if s]
        except Exception:
            pass
    all_titles = list(set([title] + syns))

    url = _get_fandom_api_url(slug)
    if not url:
        return False
    
    try:
        # Fetch siteinfo
        r_si = requests.get(
            url,
            params={
                "action": "query",
                "meta": "siteinfo",
                "siprop": "general",
                "format": "json"
            },
            headers=HEADERS,
            timeout=8
        )
        if r_si.status_code != 200:
            return False
        si_data = r_si.json()
        if "query" not in si_data:
            return False
            
        general = si_data.get("query", {}).get("general", {})
        sitename = general.get("sitename", "").lower()
        base_url = general.get("base", "").lower()

        # Fetch Main Page (with redirects=1)
        r_mp = requests.get(
            url,
            params={
                "action": "query",
                "prop": "revisions",
                "titles": "Main Page",
                "redirects": 1,
                "rvprop": "content",
                "rvslots": "main",
                "format": "json"
            },
            headers=HEADERS,
            timeout=8
        )
        main_page_content = ""
        if r_mp.status_code == 200:
            pages = r_mp.json().get("query", {}).get("pages", {})
            for page_val in pages.values():
                main_page_content = (
                    page_val.get("revisions", [{}])[0]
                    .get("slots", {}).get("main", {})
                    .get("*", "") or ""
                ).lower()

        # Extract keywords
        stopwords = {
            'the', 'is', 'a', 'an', 'of', 'in', 'to', 'with', 'and', 'or', 'for',
            'by', 'at', 'on', 'no', 'na', 'wa', 'ga', 'wo', 'ni', 'de',
            'wiki', 'wikia', 'fandom', 'com', 'series', 'season', 'manga', 'anime'
        }
        
        keywords = set()
        for t in all_titles:
            clean_t = re.sub(r'[^a-z0-9 ]', ' ', t)
            for w in clean_t.split():
                if w not in stopwords and len(w) >= 3:
                    keywords.add(w)

        if not keywords:
            return False

        wiki_text = f"{sitename} {base_url} {main_page_content}"

        # 0. Slug to Title comparison (ignoring punctuation/spaces)
        clean_slug = re.sub(r'[^a-z0-9]', '', slug.lower())
        for t in all_titles:
            clean_t = re.sub(r'[^a-z0-9]', '', t.lower())
            if clean_slug and clean_t and clean_slug == clean_t:
                if verbose:
                    print(f"[Glossary] Relevance match found via exact/sub slug match: '{slug}' <-> '{t}'")
                return True

        # A. Check exact phrase match (ignoring punctuation)
        for t in all_titles:
            clean_phrase = re.sub(r'[^a-z0-9 ]', ' ', t.lower()).strip()
            clean_phrase = ' '.join(clean_phrase.split())
            if len(clean_phrase.split()) >= 2 and clean_phrase in wiki_text:
                if verbose:
                    print(f"[Glossary] Relevance match found via exact phrase: '{t}'")
                return True

        # B. Check keyword overlap
        matching_keywords = {w for w in keywords if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", wiki_text)}

        # A single shared word (e.g. "Blue", "Magic") is not enough to attach
        # a wiki. Exact title/slug checks above are acceptable; fuzzy evidence
        # must contain at least two independent title terms and most of them.
        if len(matching_keywords) >= 2 and len(matching_keywords) / max(1, len(keywords)) >= 0.60:
            if verbose:
                print("[Glossary] Wiki relevance confirmed by multiple distinctive title terms.")
            return True

        # Search results are evidence only if a returned article title itself
        # strongly matches; a non-zero/large totalhits count is not proof.
        try:
            r_search = requests.get(
                url,
                params={"action": "query", "list": "search", "srsearch": anime_title,
                        "srlimit": 10, "format": "json"},
                headers=HEADERS,
                timeout=8
            )
            if r_search.status_code == 200:
                results = r_search.json().get("query", {}).get("search", [])
                for result in results:
                    result_words = set(re.sub(r"[^a-z0-9 ]", " ", result.get("title", "").lower()).split()) - stopwords
                    for title in all_titles:
                        title_words = set(re.sub(r"[^a-z0-9 ]", " ", title.lower()).split()) - stopwords
                        overlap = len(result_words & title_words)
                        if len(title_words) >= 2 and overlap >= 2 and overlap / len(title_words) >= 0.60:
                            return True
        except Exception:
            pass

        if verbose:
            print("[Glossary] Relevance check failed (slug/keywords hidden)")
        return False

    except Exception as e:
        record("worker_error", level="WARNING", stage="glossary", exc=e)
        if verbose:
            print(f"[Glossary] Relevance check error ({type(e).__name__}); details hidden")
        return False


def _ai_find_wiki_slug(anime_title: str, verbose: bool = True) -> Optional[str]:
    """
    1. Fandom Unified Search API ile canlı wiki adaylarını ve site isimlerini toplayıp,
    2. Hesaba açık canlı OpenRouter modeliyle en doğru Wiki subdomain'ini seçtirir.
    3. Seçilen subdomain HTTP ile doğrulanır ve döndürülür.
    """
    global _WIKI_AI_KEY_CURSOR

    from model_catalog import auxiliary_model, preparation_routes
    from provider_guard import provider_halted
    data_dir = _wiki_ai_data_dir()

    def load_dict(filename):
        try:
            with open(os.path.join(data_dir, filename), encoding='utf-8') as f:
                value = json.load(f)
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}

    config = load_dict('translator_config.json')
    prefs = load_dict('user_preferences.json')
    # This AI helper only speaks OpenRouter. Keep deterministic wiki discovery,
    # but never route around a provider's explicit denial, even with opt-in.
    routes = preparation_routes(prefs, config)
    if routes and routes[0] == 'antigravity' and provider_halted('antigravity'):
        return None
    if 'openrouter' not in routes:
        if verbose:
            print('[Glossary] OpenRouter hazirlik yedegi kapali; AI wiki slug adimi atlandi.')
        return None

    # 1. Canlı Aday Toplama (Fandom Search API + Slugify)
    search_cands = []
    seen_slugs = set()
    
    # A) Direct slugify probe
    t_clean = anime_title.lower().strip()
    s_raw = re.sub(r'[^a-z0-9]', '', t_clean)
    if len(s_raw) >= 3:
        search_cands.append({"slug": s_raw, "name": anime_title, "source": "slugify"})
        seen_slugs.add(s_raw)
    s_dash = re.sub(r'[^a-z0-9]+', '-', t_clean).strip('-')
    if len(s_dash) >= 3 and s_dash not in seen_slugs:
        search_cands.append({"slug": s_dash, "name": anime_title, "source": "slugify"})
        seen_slugs.add(s_dash)
        
    # B) Fandom Unified Search Query
    try:
        q_url = f"https://services.fandom.com/unified-search/community-search?query={urllib.parse.quote(anime_title)}&limit=10"
        r_f = requests.get(q_url, headers=HEADERS, timeout=8)
        if r_f.status_code == 200:
            for item in r_f.json().get("results", []):
                u = item.get("url", "")
                m = re.search(r"https?://([a-z0-9-]+)\.fandom\.com", u)
                if m:
                    slug = m.group(1).lower()
                    if slug not in seen_slugs:
                        seen_slugs.add(slug)
                        search_cands.append({
                            "slug": slug,
                            "name": item.get("name", ""),
                            "hub": item.get("hub", ""),
                            "pages": item.get("pageCount", 0)
                        })
    except Exception as exc:
        record("worker_error", level="WARNING", stage="glossary", exc=exc)

    keys_list, endpoint = _get_all_api_keys()
    if not keys_list or not endpoint:
        record("provider_unavailable", stage="glossary", provider="openrouter")
        return None

    model = auxiliary_model('openrouter', prefs, config,
                            os.path.join(data_dir, 'api_keys.txt'))
    if not model:
        record("provider_unavailable", stage="glossary", provider="openrouter")
        return None  # No account-accessible model: leave this optional AI step off.
    endpoint = config.get('api_url') or endpoint

    # 2. AI Prompt Oluşturma
    cands_formatted = json.dumps(search_cands, ensure_ascii=False, indent=2)
    prompt = (
        f"We are trying to identify the exact official Fandom Wiki subdomain for the media: '{anime_title}'.\n\n"
        f"Below is a list of candidate wikis discovered live from Fandom:\n{cands_formatted}\n\n"
        "Your task:\n"
        "1. Analyze the media title and the candidate wikis (slug, name, hub).\n"
        "2. Select the single best matching Fandom wiki subdomain (slug).\n"
        "3. If none of the candidates match, suggest the most accurate known Fandom subdomain from your knowledge base.\n\n"
        "Return ONLY a JSON object with this format:\n"
        "{\n"
        '  "reasoning": "Why this wiki matches the media",\n'
        '  "best_slug": "selected_subdomain_here"\n'
        "}\n\n"
        "JSON:"
    )

    total = len(keys_list)
    for i in range(total):
        idx = (_WIKI_AI_KEY_CURSOR + i) % total
        api_key = keys_list[idx]
        try:
            resp = requests.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": prompt}],
                    "max_tokens": 150,
                    "temperature": 0.0,
                },
                timeout=15,
            )

            if resp.status_code != 200:
                record("provider_http_error", stage="glossary", provider="openrouter",
                       status=resp.status_code)
                if resp.status_code in (402, 429):
                    _WIKI_AI_KEY_CURSOR = (idx + 1) % total
                continue

            _WIKI_AI_KEY_CURSOR = idx
            raw = resp.json().get("choices", [{}])[0].get("message", {}).get("content", "").strip()
            if "```" in raw:
                raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            if raw.startswith("json"):
                raw = raw[4:].strip()

            best_slug = None
            try:
                data = json.loads(raw)
                best_slug = data.get("best_slug")
            except Exception as exc:
                record("provider_error", stage="glossary", provider="openrouter", exc=exc)
                m_slug = re.search(r'"best_slug"\s*:\s*"([a-z0-9\-]+)"', raw.lower())
                if m_slug:
                    best_slug = m_slug.group(1)

            if best_slug:
                best_slug = best_slug.strip().lower()
                real_slug = _check_wiki_and_get_real_slug(best_slug)
                if real_slug:
                    if verbose:
                        print(f"[Glossary] AI en uygun Wiki'yi seçti ve doğruladı: {real_slug}.fandom.com")
                    return real_slug
                elif verbose:
                    print(f"[Glossary] AI slug '{best_slug}' önerdi ancak Fandom üzerinde mevcut değil.")

        except Exception as exc:
            record_provider_exception(exc, stage="glossary", provider="openrouter")
            continue

    return None



# ─────────────────────────────────────────────────────────────────────────────
