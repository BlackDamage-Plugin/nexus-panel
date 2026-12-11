"""Live, provider-specific translation model catalogs and selection rules.

A model advertised by a saved config is *not* proof it still exists. Only a
successful provider response may populate a selector; failures leave it empty.
Antigravity IDs are namespaced in preferences (AG:<proxy id>) so they cannot
be mistaken for OpenRouter IDs, even when both providers use the same name.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

OPENROUTER_PUBLIC = "https://openrouter.ai/api/v1/models"
OPENROUTER_USER = "https://openrouter.ai/api/v1/models/user"
AG_PREFIX = "AG:"
PROVIDERS = ("openrouter", "antigravity")
TIMEOUT = (3, 7)


class CatalogError(RuntimeError):
    """The catalog cannot currently establish which models are usable."""

    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message)
        self.status = status  # numeric only; never include a response body


@dataclass(frozen=True)
class ModelCatalog:
    provider: str
    models: tuple[str, ...]
    scope: str  # 'account', 'public', or 'proxy'


def provider_for_model(model: str, config: dict | None = None) -> str:
    """Keep legacy bare AG IDs readable, but prefer unambiguous new IDs."""
    if not isinstance(model, str) or not model:
        return ""
    if model.startswith(AG_PREFIX):
        return "antigravity"
    entries = (config or {}).get("available_models", {})
    entry = entries.get(model, {}) if isinstance(entries, dict) else {}
    provider = entry.get("provider", "") if isinstance(entry, dict) else entry
    if provider == "antigravity":
        return provider
    if "/" in model:
        return "openrouter"  # OR author/model IDs, including google/gemini-*.
    if provider == "google":  # Explicit legacy Google AI Studio bare ID
        return provider
    if provider == "openrouter":
        return provider
    return ""


def canonical_model(model: str, provider: str, config: dict | None = None) -> str:
    """Migrate a legacy bare AG selection without changing its proxy model ID."""
    if not isinstance(model, str) or not model:
        return ""
    if provider == "antigravity":
        if model.startswith(AG_PREFIX):
            return model
        if "/" in model and provider_for_model(model, config) != "antigravity":
            return ""  # Never turn an OpenRouter choice into a proxy choice.
        entries = (config or {}).get("available_models", {})
        entry = entries.get(model, {}) if isinstance(entries, dict) else {}
        name = entry.get("model_name") if isinstance(entry, dict) else None
        return AG_PREFIX + (name if isinstance(name, str) and name else model)
    return model if provider == "openrouter" and "/" in model and not model.startswith(AG_PREFIX) else ""


def preferred_model(provider: str, models: tuple[str, ...] | list[str],
                    prefs: dict, config: dict | None = None) -> str | None:
    """Keep each provider's last choice if it is still in this live catalog."""
    if not models:
        return None
    saved = prefs.get("provider_models", {})
    saved = saved if isinstance(saved, dict) else {}
    candidates = [saved.get(provider, "")]
    current = prefs.get("ai_model", "")
    if (provider_for_model(current, config) == provider
            or (not provider_for_model(current, config) and prefs.get("ai_provider") == provider)):
        candidates.append(current)
    if provider == "antigravity":
        candidates.append((config or {}).get("active_model_id", ""))
    for candidate in candidates:
        model = canonical_model(candidate, provider, config)
        if model in models:
            return model
    return models[0]


def remember_model(prefs: dict, provider: str, model: str | None,
                   config: dict | None = None) -> None:
    """Persist the active provider/model while retaining the other choice."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    if model is None:
        # Stash a pre-upgrade selection before clearing the active slot. It is
        # only restored later if the provider still advertises that model.
        old = prefs.get("ai_model", "")
        old_provider = provider_for_model(old, config)
        if old and old_provider in PROVIDERS:
            choices = prefs.get("provider_models")
            choices = dict(choices) if isinstance(choices, dict) else {}
            choices.setdefault(old_provider, canonical_model(old, old_provider, config))
            prefs["provider_models"] = choices
        prefs["ai_provider"] = provider
        prefs["ai_model"] = ""  # No verified model: never run a stale selection.
        return
    prefs["ai_provider"] = provider
    if provider_for_model(model) != provider or (provider == "antigravity" and model == AG_PREFIX):
        raise ValueError("Model/provider mismatch")
    choices = prefs.get("provider_models")
    choices = dict(choices) if isinstance(choices, dict) else {}
    choices[provider] = model
    prefs["provider_models"] = choices
    prefs["ai_model"] = model


def translation_choice(model: str, prefs: dict, config: dict) -> tuple[str, bool, str]:
    """Resolve a saved choice without silently switching translation providers.

    Legacy non-provider (e.g. Ollama) selections remain untouched; the NiceGUI
    picker itself offers only the two live catalogs.
    """
    provider = provider_for_model(model, config)
    if not provider and prefs.get("ai_provider") == "antigravity" and model and "/" not in model:
        provider = "antigravity"  # pre-upgrade bare proxy IDs
    if provider == "antigravity":
        model = canonical_model(model, provider, config)
        return model, False, f"ANTIGRAVITY → {model} (kullanıcı seçimi)"
    if provider == "openrouter":
        return model, bool(prefs.get("simple_mode", True)), f"OPENROUTER → {model} (kullanıcı seçimi)"
    return model, bool(prefs.get("simple_mode", True)), f"ÖZEL MODEL → {model}"


def preparation_routes(prefs: dict, config: dict | None = None) -> tuple[str, ...]:
    """Allowed providers for optional MediaID/termbase/glossary AI requests.

    The translation model remains on its selected provider. An AG selection
    never reaches OpenRouter during preparation unless the user explicitly
    opts in; this also covers legacy bare AG model IDs. OpenRouter selections
    use OpenRouter as their primary, independently of the AG fallback switch.
    Unrecognized/empty selections do not silently choose a paid provider.
    """
    model = prefs.get("ai_model", "")
    provider = provider_for_model(model, config)
    if not provider and model and prefs.get("ai_provider") == "antigravity" and "/" not in model:
        provider = "antigravity"  # Pre-upgrade, bare proxy model ID.
    if provider == "antigravity":
        return (("antigravity", "openrouter")
                if prefs.get("allow_openrouter_preparation") is True
                else ("antigravity",))
    if provider in ("openrouter", "google"):
        return (provider,)
    return ()


def verify_choice(model: str, provider: str, config: dict,
                  keys_path: str | Path) -> None:
    """Fail before publishing if a selected provider no longer advertises it."""
    try:
        catalog = fetch_catalog(provider, config, keys_path)
    except CatalogError as exc:
        if provider == 'antigravity' and exc.status is not None:
            # A worker's /v1/models 403/429 is an actual proxy refusal, not
            # a reason to retry with a different account or silently reroute.
            from provider_guard import stop_for_status
            stop_for_status(provider, exc.status, stage='translation')
        raise
    if provider == "openrouter" and catalog.scope == "public":
        raise CatalogError("OpenRouter çevirisi için api_keys.txt dosyasına API key ekleyin")
    if model not in catalog.models:
        raise CatalogError(f"{provider} model kataloğunda '{model}' artık yok; yeni model seçin")


def auxiliary_model(provider: str, prefs: dict, config: dict,
                    keys_path: str | Path) -> str | None:
    """Select a live model for termbase/media helpers (or skip optional AI)."""
    if provider == "antigravity":
        from provider_guard import require_provider
        require_provider(provider)
    try:
        catalog = fetch_catalog(provider, config, keys_path)
    except CatalogError as exc:
        if provider == "antigravity" and exc.status is not None:
            from provider_guard import stop_for_status
            stop_for_status(provider, exc.status, stage="other")
        return None
    if provider == "openrouter" and catalog.scope != "account":
        return None
    return preferred_model(provider, catalog.models, prefs, config)


def openrouter_key(keys_path: str | Path) -> str:
    """Use only an OpenRouter key; never send a Google AI Studio key to OR."""
    try:
        with open(keys_path, encoding="utf-8") as keys:
            return next((key for line in keys
                         if (key := line.strip()).startswith("sk-or-")), "")
    except (OSError, UnicodeError):
        return ""


def ag_chat_url(configured_url: str) -> str:
    """Normalize an AG proxy base/models URL to its chat/completions route.

    Accepting a base URL for discovery but POSTing to that base would show
    usable choices that could never translate; both routes share this parser.
    """
    try:
        parts = urlsplit(configured_url)
        host = parts.hostname
    except (TypeError, ValueError):
        raise CatalogError("Antigravity API URL geçersiz") from None
    if (parts.scheme not in ("http", "https") or not host
            or parts.username or parts.password or parts.query or parts.fragment):
        raise CatalogError("Antigravity API URL geçersiz")
    path = parts.path.rstrip("/")
    if path.endswith("/v1/models"):
        path = path[:-len("/models")] + "/chat/completions"
    elif path.endswith("/chat/completions"):
        pass
    elif path.endswith("/v1"):
        path += "/chat/completions"
    else:
        path += "/v1/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def ag_models_url(configured_url: str) -> str:
    """Resolve the same proxy's models endpoint, preserving host/port/prefix."""
    parts = urlsplit(ag_chat_url(configured_url))
    path = parts.path
    suffix = "/v1/chat/completions" if path.endswith("/v1/chat/completions") else "/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc,
                       path[:-len(suffix)] + "/v1/models", "", ""))


def _text_chat_model(entry: dict) -> bool:
    """Reject explicitly disabled or non-text models; ignore absent metadata."""
    if any(entry.get(flag) is False for flag in
           ("available", "is_available", "enabled", "is_enabled", "is_active")):
        return False
    if entry.get("deprecated") is True or entry.get("is_deprecated") is True:
        return False
    if str(entry.get("status", "")).lower() in {
        "disabled", "offline", "unavailable", "deprecated", "retired", "closed",
    }:
        return False
    arch = entry.get("architecture")
    arch = arch if isinstance(arch, dict) else {}
    for key, mode in (("input_modalities", "text"), ("output_modalities", "text")):
        value = entry.get(key, arch.get(key))
        if isinstance(value, (list, tuple)) and mode not in value:
            return False
    modality = arch.get("modality")
    if isinstance(modality, str) and "->" in modality:
        input_type, output_type = modality.split("->", 1)
        if "text" not in input_type or "text" not in output_type:
            return False
    return True


def _parse_models(payload: object, provider: str) -> tuple[str, ...]:
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise CatalogError("Model kataloğu yanıtı geçersiz")
    seen = set()
    models = []
    for entry in payload["data"]:
        if not isinstance(entry, dict) or not _text_chat_model(entry):
            continue
        raw = entry.get("id")
        if not isinstance(raw, str) or not raw.strip():
            continue
        raw = raw.strip()
        if provider == "openrouter":
            if "/" not in raw or raw.startswith(AG_PREFIX):
                continue
            model = raw
        else:
            raw = raw.removeprefix(AG_PREFIX)
            # Proxies often omit modality metadata; these aren't chat models.
            if (not raw or any(part in raw.lower() for part in
                    ("embedding", "rerank", "imagen", "-image", "-audio",
                     "-video", "-tts", "speech"))):
                continue
            model = AG_PREFIX + raw
        if model not in seen:
            seen.add(model)
            models.append(model)
    return tuple(sorted(models, key=str.casefold))


def fetch_catalog(provider: str, config: dict, keys_path: str | Path = "api_keys.txt") -> ModelCatalog:
    """Fetch fresh chat-capable models; never fall back to saved/static lists.

    /models/user reflects account access. Without an OpenRouter key, use the
    public catalog and tell the caller this is NOT account-specific access.
    Network and schema failures raise a safe error without echoing credentials.
    """
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    key = openrouter_key(keys_path) if provider == "openrouter" else config.get("antigravity_api_key", "")
    if provider == "openrouter":
        url = OPENROUTER_USER if key else OPENROUTER_PUBLIC
        scope = "account" if key else "public"
        # /models/user is already account filtered; the public endpoint also
        # supports server-side chat/text filters.
        params = None if key else {
            "input_modalities": "text", "output_modalities": "text",
            "endpoints": "/api/v1/chat/completions",
        }
    else:
        url = ag_models_url(config.get("antigravity_url", "http://localhost:8045/v1/chat/completions"))
        scope, params = "proxy", None
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        response = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
        if response.status_code != 200:
            raise CatalogError(f"{provider} model kataloğu: HTTP {response.status_code}",
                               status=response.status_code)
        models = _parse_models(response.json(), provider)
    except (requests.RequestException, ValueError) as exc:
        # Exception text/response bodies could contain URLs, tokens or headers.
        raise CatalogError(f"{provider} model kataloğuna erişilemiyor") from exc
    return ModelCatalog(provider, models, scope)
