"""Process-local stop switch for provider authorization and quota responses.

A 4xx from the selected Antigravity proxy or direct Google API is not a
translation/parse failure. Do not retry it with another prompt, smaller batch,
credential, model, or preparation provider in the same worker. This is NOT a
quota-avoidance mechanism: the user must resolve access or wait for the
provider's permitted retry window and start a new operation.

Only the provider name and numeric HTTP status are retained. Never persist
response bodies, account data, keys, prompts, or provider error descriptions.
"""
from __future__ import annotations

import threading

import requests

from nexus_diagnostics import record

_PROVIDERS = frozenset(("antigravity", "google"))
_RESPONSE_PROVIDERS = _PROVIDERS | {"openrouter"}
_lock = threading.Lock()
_blocked: dict[str, int] = {}
_no_content: set[str] = set()


class ProviderHalt(RuntimeError):
    """Do not continue this worker's translation attempts or publish its file."""


class ProviderStop(ProviderHalt):
    """Safe, actionable terminal 4xx; contains no server-supplied text."""

    def __init__(self, provider: str, status: int):
        self.provider = provider
        self.status = status
        label = "Antigravity" if provider == "antigravity" else "Google AI Studio"
        if status in (401, 403):
            remedy = "Erişim/hesap doğrulamasını sağlayıcı üzerinden düzeltin."
        elif status in (402, 429):
            remedy = "Sağlayıcının kota sınırına ve varsa Retry-After süresine uyun."
        elif status == 404:
            remedy = "Modeli ve API yolunu canlı katalogdan yeniden doğrulayın."
        else:
            remedy = "İstek veya sağlayıcı ayarlarını kontrol edin."
        super().__init__(f"{label} HTTP {status}: istekler durduruldu. {remedy} Otomatik tekrar denenmeyecek.")


class ProviderNoContent(ProviderHalt):
    """A 200 without usable translation text is NOT an access or policy denial."""

    def __init__(self, provider: str):
        self.provider = provider
        label = {"antigravity": "Antigravity", "google": "Google AI Studio",
                 "openrouter": "OpenRouter"}[provider]
        super().__init__(f"{label} HTTP 200: çeviri içeriği yok; kaynak ve varsa önceki çıktı korundu. "
                         "Yanıtı/modeli sağlayıcıda kontrol edin; otomatik tekrar denenmeyecek.")


def blocked_status(provider: str) -> int | None:
    """The first terminal response in this process, if any (no account identifiers)."""
    if provider not in _PROVIDERS:
        return None
    with _lock:
        return _blocked.get(provider)


def provider_halted(provider: str) -> bool:
    """True for a terminal 4xx or a 200 without *translation* content."""
    if provider not in _RESPONSE_PROVIDERS:
        return False
    with _lock:
        return provider in _blocked or provider in _no_content


def require_provider(provider: str) -> None:
    if provider not in _RESPONSE_PROVIDERS:
        return
    with _lock:
        status = _blocked.get(provider)
        missing = provider in _no_content
    if status is not None:
        raise ProviderStop(provider, status)
    if missing:
        raise ProviderNoContent(provider)


def require_translator(translator) -> None:
    """Check before *and* after a translation pipeline that may swallow errors."""
    provider = getattr(translator, "_provider_route", "")
    if provider not in _PROVIDERS and getattr(translator, "_is_antigravity", False):
        provider = "antigravity"  # legacy adapters/test translators
    if provider in _RESPONSE_PROVIDERS:
        require_provider(provider)


def stop_for_no_content(provider: str, *, stage: str = "translation") -> None:
    """Stop on unusable HTTP-200 translation data without treating it as a 4xx.

    Never read, log or use a `thinking`/`reasoning` field as a translation.
    A later manual run is possible; this local switch prevents automatic
    resubmission or publishing an incomplete file in the current process.
    """
    if provider not in _RESPONSE_PROVIDERS:
        raise ValueError("Unsupported translation provider")
    with _lock:
        first = provider not in _no_content
        _no_content.add(provider)
    if first:
        record("provider_no_content", level="ERROR", provider=provider,
               stage=stage, status=200)
    raise ProviderNoContent(provider)


def stop_for_status(provider: str, status: int, *, stage: str = "translation") -> None:
    """Latch terminal 4xx, including validation and rate-limit responses.

    HTTP 413 is handled by the bounded batch-size splitter; it is not an
    account/authorization/quota status. All other 4xx stop this worker.
    5xx and transport failures retain the existing bounded retry paths.
    """
    if provider not in _PROVIDERS:
        raise ValueError("Unsupported guarded provider")
    if isinstance(status, int) and not isinstance(status, bool) and 400 <= status < 500 and status != 413:
        first = False
        with _lock:
            if provider not in _blocked:
                _blocked[provider] = status
                first = True
            status = _blocked[provider]
        if first:
            record("provider_http_error", level="ERROR", provider=provider,
                   stage=stage, status=status)
        raise ProviderStop(provider, status)


def inspect_response(provider: str, response, *, stage: str = "translation"):
    stop_for_status(provider, getattr(response, "status_code", None), stage=stage)
    return response


def provider_post(provider: str, url: str, *, stage: str, **kwargs):
    """Use for optional preparation calls; the translator handles its own HTTP client."""
    require_provider(provider)
    return inspect_response(provider, requests.post(url, **kwargs), stage=stage)
