"""
glossary/mw_client.py
=====================
Tek MediaWiki adaptörü: Fandom / wiki.gg / Miraheze / Wikipedia (EN+TR).

- Toplu (batched) sorgular: titles=50'lik parçalar (MediaWiki limiti 50/istek)
- 429 → Retry-After başlığına uyarak geri çekilme; 5xx/timeout → üstel backoff
- Host başına devre kesici (3 hata → 60 sn soğuma)
- Sıkı timeout (varsayılan 4 sn) — PyInstaller frozen uyumlu, yalnızca stdlib
  + isteğe bağlı `requests` (lazy import; testler sahte http ile koşar).

Bu modül glossary paketinin diğer dosyalarına bağımlı DEĞİLDİR (izole).
"""
from __future__ import annotations

import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Iterator, Optional

DEFAULT_TIMEOUT = 4.0
TITLES_PER_BATCH = 50      # MediaWiki: 50 (botlar 500) — doğrulanmış limit
EXLIMIT_PER_BATCH = 20     # prop=extracts için maks (yalnızca Wikipedia yolu)
MAX_RETRIES = 2
BREAKER_FAILS = 3
BREAKER_COOLDOWN = 60.0
MAX_CONTINUE_ROUNDS = 20   # sayfalama güvenliği

USER_AGENT = (
    "NEXUS-Panel/0.1 (wiki-term-engine; +https://github.com/BlackDamage-Plugin/nexus-panel)"
)


# ── Hata tipleri ─────────────────────────────────────────────────────────────

class MwError(RuntimeError):
    """MediaWiki istemci hatası tabanı."""


class MwHttpError(MwError):
    """Geri alınamaz HTTP hatası (4xx vb.)."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class MwCircuitOpen(MwError):
    """Host devre kesicisi açık — kısa süre istek atılmaz."""


# ── HTTP yanıt sarmalayıcısı (sahte http için kolay üretim) ──────────────────

@dataclass
class ApiResponse:
    status_code: int
    payload: Any = None          # json() sonucu (varsa)
    headers: dict = field(default_factory=dict)
    text: str = ""
    url: str = ""

    def json(self) -> Any:
        if self.payload is None:
            raise ValueError("no json payload")
        return self.payload


HttpGetter = Callable[..., ApiResponse]


def _default_http(url: str, params: Optional[dict] = None,
                  timeout: float = DEFAULT_TIMEOUT,
                  headers: Optional[dict] = None) -> ApiResponse:
    """requests tabanlı varsayılan getter (lazy import)."""
    import requests  # yerel: yalnızca gerçek ağ isteğinde gerekir
    r = requests.get(url, params=params, timeout=timeout,
                     headers=headers or {"User-Agent": USER_AGENT})
    payload = None
    try:
        payload = r.json()
    except Exception:
        payload = None
    return ApiResponse(status_code=r.status_code, payload=payload,
                       headers=dict(r.headers or {}), text=r.text or "",
                       url=r.url or "")


# ── Host devre kesicisi ──────────────────────────────────────────────────────

_breaker_lock = threading.Lock()
_host_failures: dict[str, dict] = {}


def reset_breakers() -> None:
    with _breaker_lock:
        _host_failures.clear()


def _host_of(api_base: str) -> str:
    try:
        return urllib.parse.urlparse(api_base).netloc.lower()
    except Exception:
        return api_base.lower()


def host_available(host: str) -> bool:
    with _breaker_lock:
        st = _host_failures.get(host)
        if not st or st.get("open_until", 0.0) <= time.monotonic():
            return True
        return False


def record_success(host: str) -> None:
    with _breaker_lock:
        _host_failures.pop(host, None)


def record_failure(host: str) -> None:
    with _breaker_lock:
        st = _host_failures.setdefault(host, {"fails": 0, "open_until": 0.0})
        st["fails"] += 1
        if st["fails"] >= BREAKER_FAILS:
            st["open_until"] = time.monotonic() + BREAKER_COOLDOWN
            st["fails"] = 0


# ── Wiki hedefi ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class WikiTarget:
    api_base: str                # https://slug.fandom.com/api.php
    kind: str = "fandom"         # fandom | wiki.gg | miraheze | wikipedia | other
    lang: str = ""               # "", "tr", "es" ...
    trust: float = 0.5
    label: str = ""
    name: str = ""               # wiki görünen adı (siteinfo'dan, opsiyonel)

    @property
    def host(self) -> str:
        return _host_of(self.api_base)

    @staticmethod
    def from_fandom_slug(slug: str, lang: str = "", trust: float = 0.95,
                         source_label: str = "wikidata-p4073") -> "WikiTarget":
        slug = (slug or "").strip().lower()
        base = f"https://{slug}.fandom.com"
        api = f"{base}/{lang}/api.php" if lang else f"{base}/api.php"
        return WikiTarget(api_base=api, kind="fandom", lang=lang, trust=trust,
                          label=source_label, name=slug)

    @staticmethod
    def from_url(url: str, kind: str = "other", trust: float = 0.9,
                 source_label: str = "wikidata-p856") -> "WikiTarget":
        """Resmi site URL'sinden api.php keşfi (bilinmeyen kurulumlar için)."""
        url = (url or "").strip()
        if not url.startswith("http"):
            url = "https://" + url
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc.lower()
        lang = ""
        path = parsed.path.strip("/")
        # olası dil alt yolu: /tr, /es ...
        if path and len(path) <= 7 and "/" not in path and path.isalpha():
            lang = path
        api = f"https://{host}/{lang}/api.php" if lang else f"https://{host}/api.php"
        return WikiTarget(api_base=api, kind=kind, lang=lang, trust=trust,
                          label=source_label, name=host)


def classify_host(host_or_url: str) -> str:
    host = _host_of(host_or_url) if "://" in host_or_url else host_or_url.lower()
    if host.endswith(".fandom.com") or host == "fandom.com":
        return "fandom"
    if host.endswith(".wiki.gg") or host.endswith(".wiki.gg".replace(".wiki.gg", ".wiki.gg")):
        return "wiki.gg"
    if host.endswith(".miraheze.org"):
        return "miraheze"
    if host.endswith(".wikipedia.org"):
        return "wikipedia"
    return "other"


def discover_api(url_or_host: str, http: Optional[HttpGetter] = None,
                 timeout: float = DEFAULT_TIMEOUT) -> Optional[WikiTarget]:
    """siteinfo probu ile api.php'yi doğrula ve WikiTarget döndür."""
    http = http or _default_http
    base = url_or_host.strip()
    if not base.startswith("http"):
        base = "https://" + base
    if not base.rstrip("/").endswith("api.php"):
        base = base.rstrip("/") + "/api.php"
    host = _host_of(base)
    if not host_available(host):
        return None
    try:
        resp = http(base, params={"action": "query", "meta": "siteinfo",
                                  "siprop": "general", "format": "json",
                                  "formatversion": 2},
                    timeout=timeout)
    except Exception:
        record_failure(host)
        return None
    if resp.status_code != 200 or not isinstance(resp.payload, dict):
        record_failure(host)
        return None
    try:
        general = resp.payload["query"]["general"]
    except (KeyError, TypeError):
        record_failure(host)
        return None
    record_success(host)
    return WikiTarget(api_base=base, kind=classify_host(base),
                      trust=0.9 if classify_host(base) != "other" else 0.6,
                      label="probe",
                      name=str(general.get("sitename") or ""))


# ── İstemci ─────────────────────────────────────────────────────────────────

class MwClient:
    """Tek bir MediaWiki kurumu için istemci (retry + devre kesici + batching)."""

    def __init__(self, target: Any, http: Optional[HttpGetter] = None,
                 timeout: float = DEFAULT_TIMEOUT, max_retries: int = MAX_RETRIES):
        if isinstance(target, WikiTarget):
            self.target = target
        else:
            self.target = WikiTarget(api_base=str(target), kind=classify_host(str(target)))
        self.api_base = self.target.api_base
        self.host = self.target.host
        self.timeout = timeout
        self.max_retries = max_retries
        self._http = http or _default_http
        self._sleep = time.sleep   # testlerde ezilir

    # ── çekirdek ────────────────────────────────────────────────────────────

    def raw_query(self, **params: Any) -> dict:
        """Tek sorgu; 429/5xx/timeout için geri çekilme, 4xx için hata."""
        params.setdefault("format", "json")
        params.setdefault("formatversion", 2)
        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            if not host_available(self.host):
                raise MwCircuitOpen(f"devre kesici açık: {self.host}")
            try:
                resp = self._http(self.api_base, params=params, timeout=self.timeout)
            except Exception as exc:                      # timeout / bağlantı
                last_err = exc
                record_failure(self.host)
                if attempt < self.max_retries:
                    self._sleep(0.25 * (2 ** attempt))
                continue
            if resp.status_code == 200 and isinstance(resp.payload, dict):
                record_success(self.host)
                return resp.payload
            if resp.status_code == 429:
                wait = 0.5
                try:
                    wait = min(float(resp.headers.get("Retry-After", 0.5)), 5.0)
                except Exception:
                    pass
                if attempt < self.max_retries:
                    self._sleep(max(wait, 0.1))
                    continue
                last_err = MwHttpError("429 Too Many Requests", 429)
                break
            if 500 <= resp.status_code < 600:
                record_failure(self.host)
                last_err = MwHttpError(f"HTTP {resp.status_code}", resp.status_code)
                if attempt < self.max_retries:
                    self._sleep(0.25 * (2 ** attempt))
                    continue
                break
            # 4xx (403 vb.) — geri alınamaz
            record_failure(self.host)
            raise MwHttpError(f"HTTP {resp.status_code}", resp.status_code)
        if isinstance(last_err, MwError):
            raise last_err
        raise MwError(f"istek başarısız: {last_err}")

    def iter_query(self, **params: Any) -> Iterator[dict]:
        """continue/batchcomplete sayfalama akışı (API:Continue deseni)."""
        pending = dict(params)
        for _ in range(MAX_CONTINUE_ROUNDS):
            data = self.raw_query(**pending)
            yield data
            cont = data.get("continue")
            if not cont:
                return
            pending.update(cont)
        return

    # ── batching yardımcıları ───────────────────────────────────────────────

    @staticmethod
    def chunked(items: Iterable[Any], size: int = TITLES_PER_BATCH) -> Iterator[list]:
        buf: list = []
        for it in items:
            buf.append(it)
            if len(buf) >= size:
                yield buf
                buf = []
        if buf:
            yield buf

    def query_titles(self, titles: Iterable[str], **extra: Any) -> dict:
        """
        titles=50'lik batch'lerle action=query; sayfa listeleri birleştirilmiş
        tek {"query": {"pages": [...]}} döner (formatversion=2 uyumlu).
        """
        merged_pages: list = []
        normalized: list = []
        redirects: list = []
        for batch in self.chunked(list(titles), TITLES_PER_BATCH):
            params = {"action": "query", "titles": "|".join(batch)}
            params.update(extra)
            data = self.raw_query(**params)
            q = data.get("query") or {}
            merged_pages.extend(q.get("pages") or [])
            normalized.extend(q.get("normalized") or [])
            redirects.extend(q.get("redirects") or [])
        return {"batchcomplete": True,
                "query": {"pages": merged_pages,
                          "normalized": normalized,
                          "redirects": redirects}}

    # ── sık kullanılan sorgular ─────────────────────────────────────────────

    def siteinfo(self) -> Optional[dict]:
        try:
            data = self.raw_query(action="query", meta="siteinfo",
                                  siprop="general|statistics|interwikimap")
            return data.get("query")
        except MwError:
            return None

    def all_categories(self, prefix: str, limit: int = 500) -> list:
        """Kategori adı keşfi (var olan kategoriler — boş sorgu israfını önler)."""
        names: list = []
        for data in self.iter_query(action="query", list="allcategories",
                                    acprefix=prefix, aclimit=limit):
            for cat in (data.get("query") or {}).get("allcategories") or []:
                name = cat.get("category") if isinstance(cat, dict) else cat
                if name:
                    names.append(str(name))
        return names

    def category_pages(self, category: str, with_props: bool = True) -> list:
        """
        generator=categorymembers + prop=categories|pageprops|redirects TEK sorguda:
        üyelerin sayfa kayıtları (title, categories, pageprops) + çözümleme haritaları.
        """
        params: dict = {
            "action": "query",
            "generator": "categorymembers",
            "gcmtitle": category if category.lower().startswith("category:")
                        else f"Category:{category}",
            "gcmtype": "page",
            "gcmnamespace": 0,
            "gcmlimit": 500,
        }
        if with_props:
            params["prop"] = "categories|pageprops|redirects"
            params["cllimit"] = "max"
            params["clshow"] = "!hidden"
        pages: list = []
        for data in self.iter_query(**params):
            q = data.get("query") or {}
            pages.extend(q.get("pages") or [])
        return pages

    def page_texts(self, titles: Iterable[str], section: Optional[int] = 0) -> dict:
        """
        rvsection=0 wikitext (lead + infobox) 50'lik batch'lerle.
        Dönen: {title: wikitext}
        """
        out: dict = {}
        params: dict = {"action": "query", "prop": "revisions",
                        "rvprop": "content", "rvslots": "main"}
        if section is not None:
            params["rvsection"] = section
        for batch in self.chunked(list(titles), TITLES_PER_BATCH):
            data = self.query_titles(batch, **params)
            for page in (data.get("query") or {}).get("pages") or []:
                if page.get("missing"):
                    continue
                revs = page.get("revisions") or []
                if not revs:
                    continue
                slot = (revs[0].get("slots") or {}).get("main") or {}
                content = slot.get("content") or revs[0].get("*") or ""
                if content:
                    out[page.get("title", "")] = content
        return out

    def probe_existing(self, titles: Iterable[str]) -> dict:
        """
        Karakter/terim probu: her başlık için (hit, resolved_title, pageid).
        redirects=1 ile takma adlar otomatik çözülür. TEK geçiş (batch'li).
        """
        titles = list(titles)
        data = self.query_titles(titles, redirects="1")
        q = data.get("query") or {}
        pages = q.get("pages") or []
        existing = {}
        for p in pages:
            if not p.get("missing") and not p.get("invalid"):
                existing[p.get("title", "")] = p
        # istenen → son başlık zinciri (normalized + redirects)
        chain: dict = {}
        for n in q.get("normalized") or []:
            chain[n.get("from", "")] = n.get("to", "")
        for r in q.get("redirects") or []:
            chain[r.get("from", "")] = r.get("to", "")

        def _resolve(name: str) -> str:
            seen = set()
            cur = name
            while cur in chain and cur not in seen:
                seen.add(cur)
                cur = chain[cur]
            return cur

        result: dict = {}
        for name in titles:
            final = _resolve(name)
            page = existing.get(final)
            if page is not None:
                result[name] = {"hit": True,
                                "resolved": final,
                                "pageid": page.get("pageid")}
            else:
                result[name] = {"hit": False, "resolved": final, "pageid": None}
        return result
