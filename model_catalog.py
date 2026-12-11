"""Live, provider-specific translation model catalogs and selection rules.

A model advertised by a saved config is *not* proof it still exists. Only a
successful provider response may populate a selector; failures leave it empty.
Provider IDs are namespaced in preferences so they cannot be mistaken for each
other, even when both providers expose the same upstream model name.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

OPENROUTER_PUBLIC = "https://openrouter.ai/api/v1/models"
OPENROUTER_USER = "https://openrouter.ai/api/v1/models/user"
AG_PREFIX = "AG:"
GAI_PREFIX = "GAI:"      # Google AI Studio (Gemini native)
OAI_PREFIX = "OAI:"      # Generic OpenAI-compatible endpoint
OLLAMA_PREFIX = "OL:"    # Local Ollama

# Order matters for UI display; openrouter+antigravity keep legacy positions.
PROVIDERS = ("openrouter", "antigravity", "google", "openai_compatible", "ollama")

PROVIDER_LABELS = {
    "openrouter": "OpenRouter",
    "antigravity": "Antigravity",
    "google": "Google Gemini",
    "openai_compatible": "OpenAI Uyumlu",
    "ollama": "Ollama (Yerel)",
}

# Presets for the generic OpenAI-compatible provider.
# Each preset: (id, label, base_url, default_model, note)
# base_url is the chat/completions-ready base (we normalize anyway).
OPENAI_COMPAT_PRESETS = [
    {"id": "openai",       "label": "OpenAI",              "base_url": "https://api.openai.com/v1",                         "model": "gpt-4o-mini"},
    {"id": "anthropic",    "label": "Anthropic Claude",    "base_url": "https://api.anthropic.com/v1",                      "model": "claude-sonnet-4-5"},
    {"id": "gemini_compat","label": "Gemini (OpenAI Uyumlu)", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.0-flash"},
    {"id": "deepseek",     "label": "DeepSeek",            "base_url": "https://api.deepseek.com/v1",                       "model": "deepseek-chat"},
    {"id": "groq",         "label": "Groq",                "base_url": "https://api.groq.com/openai/v1",                    "model": "llama-3.3-70b-versatile"},
    {"id": "mistral",      "label": "Mistral",             "base_url": "https://api.mistral.ai/v1",                         "model": "mistral-small-latest"},
    {"id": "xai",          "label": "xAI Grok",            "base_url": "https://api.x.ai/v1",                               "model": "grok-3-mini"},
    {"id": "together",     "label": "Together AI",         "base_url": "https://api.together.xyz/v1",                       "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo"},
    {"id": "fireworks",    "label": "Fireworks",           "base_url": "https://api.fireworks.ai/inference/v1",             "model": "accounts/fireworks/models/llama-v3p3-70b-instruct"},
    {"id": "openrouter_compat","label": "OpenRouter (Uyumlu)", "base_url": "https://openrouter.ai/api/v1",                  "model": "google/gemini-2.0-flash-exp:free"},
    {"id": "perplexity",   "label": "Perplexity",          "base_url": "https://api.perplexity.ai",                         "model": "sonar"},
    {"id": "deepinfra",    "label": "DeepInfra",           "base_url": "https://api.deepinfra.com/v1/openai",               "model": "meta-llama/Llama-3.3-70B-Instruct"},
    {"id": "cerebras",     "label": "Cerebras",            "base_url": "https://api.cerebras.ai/v1",                        "model": "llama-3.3-70b"},
    {"id": "sambanova",    "label": "SambaNova",           "base_url": "https://api.sambanova.ai/v1",                       "model": "Meta-Llama-3.3-70B-Instruct"},
    {"id": "qwen",         "label": "Qwen (DashScope)",    "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    {"id": "zai",          "label": "Z.AI (GLM)",          "base_url": "https://open.bigmodel.cn/api/paas/v4",              "model": "glm-4-flash"},
    {"id": "moonshot",     "label": "Moonshot (Kimi)",     "base_url": "https://api.moonshot.cn/v1",                        "model": "moonshot-v1-8k"},
    {"id": "yi",           "label": "01.AI (Yi)",          "base_url": "https://api.lingyiwanwu.com/v1",                    "model": "yi-lightning"},
    {"id": "siliconflow",  "label": "SiliconFlow",         "base_url": "https://api.siliconflow.cn/v1",                     "model": "deepseek-ai/DeepSeek-V3"},
    {"id": "novita",       "label": "Novita AI",           "base_url": "https://api.novita.ai/v3/openai",                   "model": "meta-llama/llama-3.3-70b-instruct"},
    {"id": "hyperbolic",   "label": "Hyperbolic",          "base_url": "https://api.hyperbolic.xyz/v1",                     "model": "meta-llama/Llama-3.3-70B-Instruct"},
    {"id": "lmstudio",     "label": "LM Studio (Yerel)",   "base_url": "http://localhost:1234/v1",                          "model": "local-model"},
    {"id": "ollama_compat","label": "Ollama (OpenAI Uyumlu)","base_url": "http://localhost:11434/v1",                       "model": "llama3.2"},
    {"id": "vllm",         "label": "vLLM / LocalAI",      "base_url": "http://localhost:8000/v1",                          "model": "local-model"},
    {"id": "pollinations", "label": "Pollinations (Ücretsiz)", "base_url": "https://text.pollinations.ai/openai",           "model": "openai"},
    {"id": "custom",       "label": "Özel (Manuel)",       "base_url": "",                                                  "model": ""},
]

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
    scope: str  # 'account', 'public', 'proxy', 'manual', 'local'


def _preset_by_id(preset_id: str) -> dict | None:
    for preset in OPENAI_COMPAT_PRESETS:
        if preset["id"] == preset_id:
            return preset
    return None


def provider_for_model(model: str, config: dict | None = None) -> str:
    """Keep legacy bare IDs readable, but prefer unambiguous new IDs."""
    if not isinstance(model, str) or not model:
        return ""
    if model.startswith(AG_PREFIX):
        return "antigravity"
    if model.startswith(GAI_PREFIX):
        return "google"
    if model.startswith(OAI_PREFIX):
        return "openai_compatible"
    if model.startswith(OLLAMA_PREFIX):
        return "ollama"
    entries = (config or {}).get("available_models", {})
    entry = entries.get(model, {}) if isinstance(entries, dict) else {}
    provider = entry.get("provider", "") if isinstance(entry, dict) else entry
    if provider == "antigravity":
        return provider
    if "/" in model:
        return "openrouter"  # OR author/model IDs, including google/gemini-*.
    if provider == "google":  # Explicit legacy Google AI Studio bare ID
        return provider
    if provider == "openai_compatible":
        return provider
    if provider == "ollama":
        return provider
    if provider == "openrouter":
        return provider
    # Bare gemini-* names are ambiguous (could be legacy AG proxy IDs).
    # Only explicit GAI: prefix or explicit config mapping identifies Google.
    return ""


def canonical_model(model: str, provider: str, config: dict | None = None) -> str:
    """Migrate a legacy bare selection without changing its real model ID."""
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
    if provider == "google":
        if model.startswith(GAI_PREFIX):
            return model
        if model.startswith("gemini-") or (model and "/" not in model and not model.startswith(AG_PREFIX)):
            # Legacy bare google id
            return GAI_PREFIX + model
        return ""
    if provider == "openai_compatible":
        if model.startswith(OAI_PREFIX):
            return model
        # bare name from manual entry
        return OAI_PREFIX + model if model else ""
    if provider == "ollama":
        if model.startswith(OLLAMA_PREFIX):
            return model
        return OLLAMA_PREFIX + model if model else ""
    return model if provider == "openrouter" and "/" in model and not model.startswith(AG_PREFIX) else ""


def display_model_name(model: str) -> str:
    """Human-facing model name without internal namespace prefix."""
    if not isinstance(model, str):
        return ""
    for prefix in (AG_PREFIX, GAI_PREFIX, OAI_PREFIX, OLLAMA_PREFIX):
        if model.startswith(prefix):
            return model[len(prefix):]
    return model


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
    # For openai_compatible, also consider the manually configured model.
    if provider == "openai_compatible":
        manual = (config or {}).get("custom_model", "")
        if isinstance(manual, str) and manual.strip():
            candidates.append(OAI_PREFIX + manual.strip())
    if provider == "google":
        manual = (config or {}).get("google_model", "")
        if isinstance(manual, str) and manual.strip():
            candidates.append(GAI_PREFIX + manual.strip())
    if provider == "ollama":
        manual = (config or {}).get("ollama_model", "")
        if isinstance(manual, str) and manual.strip():
            candidates.append(OLLAMA_PREFIX + manual.strip())
    for candidate in candidates:
        model = canonical_model(candidate, provider, config)
        if model in models:
            return model
    # Also allow manual typed model for openai_compatible/google/ollama if
    # the catalog is "manual" (contains just that model) or the typed model matches.
    for candidate in candidates:
        model = canonical_model(candidate, provider, config)
        if model and model in set(models):
            return model
    return models[0] if models else None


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
    if provider_for_model(model) != provider:
        raise ValueError("Model/provider mismatch")
    # Extra sanity for prefixed providers
    if provider == "antigravity" and model == AG_PREFIX:
        raise ValueError("Model/provider mismatch")
    if provider == "google" and model == GAI_PREFIX:
        raise ValueError("Model/provider mismatch")
    if provider == "openai_compatible" and model == OAI_PREFIX:
        raise ValueError("Model/provider mismatch")
    if provider == "ollama" and model == OLLAMA_PREFIX:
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
        return model, False, f"ANTIGRAVITY → {display_model_name(model)} (kullanıcı seçimi)"
    if provider == "openrouter":
        return model, bool(prefs.get("simple_mode", True)), f"OPENROUTER → {model} (kullanıcı seçimi)"
    if provider == "google":
        model = canonical_model(model, provider, config)
        return model, bool(prefs.get("simple_mode", True)), f"GOOGLE GEMINI → {display_model_name(model)} (kullanıcı seçimi)"
    if provider == "openai_compatible":
        model = canonical_model(model, provider, config)
        return model, bool(prefs.get("simple_mode", True)), f"OPENAI-UYUMLU → {display_model_name(model)} (kullanıcı seçimi)"
    if provider == "ollama":
        model = canonical_model(model, provider, config)
        return model, bool(prefs.get("simple_mode", True)), f"OLLAMA → {display_model_name(model)} (yerel)"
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
    if provider == "openrouter":
        return ("openrouter",)
    if provider == "google":
        # Google AI Studio can be used for preparation if a key exists.
        # Keep legacy behavior: google selection stays on google route.
        return ("google",)
    if provider == "openai_compatible":
        return ("openai_compatible",)
    if provider == "ollama":
        return ("ollama",)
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
    # For manual/custom providers, allow the explicitly configured model.
    if catalog.scope == "manual":
        if model in catalog.models:
            return
        raise CatalogError(f"{provider} için model belirtilmedi veya geçersiz; ayarlardan model girin")
    if model not in catalog.models:
        raise CatalogError(f"{provider} model kataloğunda '{display_model_name(model)}' artık yok; yeni model seçin")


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
    # For custom/ollama/google, accept manual selection even without account-scoped list.
    return preferred_model(provider, catalog.models, prefs, config)


def openrouter_key(keys_path: str | Path) -> str:
    """Use only an OpenRouter key; never send a Google AI Studio key to OR."""
    try:
        with open(keys_path, encoding="utf-8") as keys:
            return next((key for line in keys
                         if (key := line.strip()).startswith("sk-or-")), "")
    except (OSError, UnicodeError):
        return ""


def google_api_key(keys_path: str | Path, config: dict | None = None) -> str:
    """Read a Google AI Studio key from config or api_keys.txt."""
    cfg = config or {}
    for key_name in ("google_api_key", "gemini_api_key"):
        val = cfg.get(key_name, "")
        if isinstance(val, str) and val.strip().startswith("AIza"):
            return val.strip()
    try:
        with open(keys_path, encoding="utf-8") as keys:
            return next((key for line in keys
                         if (key := line.strip()).startswith("AIza")), "")
    except (OSError, UnicodeError):
        return ""


def openai_compat_config(config: dict | None = None) -> dict:
    """Resolve the active OpenAI-compatible provider configuration."""
    cfg = config or {}
    preset_id = cfg.get("custom_provider_preset", "custom")
    preset = _preset_by_id(preset_id) or _preset_by_id("custom") or {}
    base_url = (cfg.get("custom_api_url") or "").strip() or preset.get("base_url", "")
    api_key = (cfg.get("custom_api_key") or "").strip()
    model = (cfg.get("custom_model") or "").strip() or preset.get("model", "")
    name = (cfg.get("custom_provider_name") or "").strip() or preset.get("label", "OpenAI Uyumlu")
    # Per-preset stored key/model overrides (so switching presets remembers them)
    preset_store = cfg.get("custom_provider_profiles")
    if isinstance(preset_store, dict):
        prof = preset_store.get(preset_id, {})
        if isinstance(prof, dict):
            if not (cfg.get("custom_api_url") or "").strip():
                base_url = (prof.get("base_url") or "").strip() or base_url
            if not (cfg.get("custom_api_key") or "").strip():
                api_key = (prof.get("api_key") or "").strip() or api_key
            if not (cfg.get("custom_model") or "").strip():
                model = (prof.get("model") or "").strip() or model
    return {
        "preset_id": preset_id,
        "name": name,
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
    }


def openai_compat_chat_url(base_url: str) -> str:
    """Normalize an OpenAI-compatible base/models URL to chat/completions."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise CatalogError("OpenAI uyumlu API URL boş")
    try:
        parts = urlsplit(base_url.strip())
        host = parts.hostname
    except (TypeError, ValueError):
        raise CatalogError("OpenAI uyumlu API URL geçersiz") from None
    if (parts.scheme not in ("http", "https") or not host
            or parts.username or parts.password or parts.query or parts.fragment):
        raise CatalogError("OpenAI uyumlu API URL geçersiz")
    path = parts.path.rstrip("/")
    if path.endswith("/v1/models"):
        path = path[:-len("/models")] + "/chat/completions"
    elif path.endswith("/chat/completions"):
        pass
    elif path.endswith("/v1"):
        path += "/chat/completions"
    elif path.endswith("/responses"):
        # Some endpoints expose /responses; we need chat completions for this app.
        path = path[: -len("/responses")] + "/chat/completions"
    else:
        # If user gave just the host or an arbitrary base, append /v1/chat/completions.
        if not path.endswith("/chat/completions"):
            # Avoid double /v1/v1
            if path.endswith("/v1"):
                path += "/chat/completions"
            else:
                path += "/v1/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def openai_compat_models_url(base_url: str) -> str:
    """Resolve the models endpoint for an OpenAI-compatible provider."""
    chat = openai_compat_chat_url(base_url)
    parts = urlsplit(chat)
    path = parts.path
    suffix = "/v1/chat/completions" if path.endswith("/v1/chat/completions") else "/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc,
                       path[:-len(suffix)] + "/v1/models", "", ""))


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
        elif provider == "antigravity":
            raw = raw.removeprefix(AG_PREFIX)
            # Proxies often omit modality metadata; these aren't chat models.
            if (not raw or any(part in raw.lower() for part in
                    ("embedding", "rerank", "imagen", "-image", "-audio",
                     "-video", "-tts", "speech"))):
                continue
            model = AG_PREFIX + raw
        elif provider == "openai_compatible":
            raw = raw.removeprefix(OAI_PREFIX)
            if not raw:
                continue
            # Skip obvious non-chat models
            if any(part in raw.lower() for part in
                   ("embedding", "rerank", "whisper", "tts", "dall-e",
                    "text-embedding", "moderation", "omni-moderation")):
                continue
            model = OAI_PREFIX + raw
        else:
            model = raw
        if model not in seen:
            seen.add(model)
            models.append(model)
    return tuple(sorted(models, key=str.casefold))


def _parse_google_models(payload: object) -> tuple[str, ...]:
    # Google AI Studio: {"models":[{"name":"models/gemini-2.0-flash","supportedGenerationMethods":["generateContent"], ...}]}
    if not isinstance(payload, dict):
        raise CatalogError("Google model kataloğu yanıtı geçersiz")
    items = payload.get("models")
    if not isinstance(items, list):
        # Some proxies might return OpenAI-like shape
        if isinstance(payload.get("data"), list):
            return _parse_models(payload, "openai_compatible")
        raise CatalogError("Google model kataloğu yanıtı geçersiz")
    seen = set()
    models = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        name = entry.get("name", "")
        if not isinstance(name, str) or not name:
            continue
        # "models/gemini-1.5-pro" -> "gemini-1.5-pro"
        raw = name.split("/")[-1].strip()
        if not raw:
            continue
        methods = entry.get("supportedGenerationMethods")
        if isinstance(methods, list) and "generateContent" not in methods:
            continue
        # Keep gemini/gemma/text models; skip embedding-only
        low = raw.lower()
        if "embedding" in low or "aqa" in low:
            continue
        model = GAI_PREFIX + raw
        if model not in seen:
            seen.add(model)
            models.append(model)
    return tuple(sorted(models, key=str.casefold))


def _parse_ollama_models(payload: object) -> tuple[str, ...]:
    # Ollama: {"models":[{"name":"llama3.2:latest", ...}]}
    if not isinstance(payload, dict):
        raise CatalogError("Ollama model listesi geçersiz")
    items = payload.get("models")
    if isinstance(items, list):
        seen = set()
        models = []
        for entry in items:
            if isinstance(entry, dict):
                raw = entry.get("name") or entry.get("model") or entry.get("id")
            elif isinstance(entry, str):
                raw = entry
            else:
                continue
            if not isinstance(raw, str) or not raw.strip():
                continue
            raw = raw.strip()
            low = raw.lower()
            if any(x in low for x in ("embed", "rerank", "whisper")):
                continue
            model = OLLAMA_PREFIX + raw
            if model not in seen:
                seen.add(model)
                models.append(model)
        return tuple(sorted(models, key=str.casefold))
    # Some Ollama OpenAI-compat endpoints return {"data":[...]}
    if isinstance(payload.get("data"), list):
        seen = set()
        models = []
        for entry in payload["data"]:
            if not isinstance(entry, dict):
                continue
            raw = entry.get("id")
            if not isinstance(raw, str) or not raw.strip():
                continue
            model = OLLAMA_PREFIX + raw.strip()
            if model not in seen:
                seen.add(model)
                models.append(model)
        return tuple(sorted(models, key=str.casefold))
    raise CatalogError("Ollama model listesi geçersiz")


def fetch_catalog(provider: str, config: dict, keys_path: str | Path = "api_keys.txt") -> ModelCatalog:
    """Fetch fresh chat-capable models; never fall back to saved/static lists.

    /models/user reflects account access. Without an OpenRouter key, use the
    public catalog and tell the caller this is NOT account-specific access.
    Network and schema failures raise a safe error without echoing credentials.
    """
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")

    if provider == "openrouter":
        key = openrouter_key(keys_path)
        url = OPENROUTER_USER if key else OPENROUTER_PUBLIC
        scope = "account" if key else "public"
        params = None if key else {
            "input_modalities": "text", "output_modalities": "text",
            "endpoints": "/api/v1/chat/completions",
        }
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            response = requests.get(url, headers=headers, params=params, timeout=TIMEOUT)
            if response.status_code != 200:
                raise CatalogError(f"{provider} model kataloğu: HTTP {response.status_code}",
                                   status=response.status_code)
            models = _parse_models(response.json(), provider)
        except (requests.RequestException, ValueError) as exc:
            raise CatalogError(f"{provider} model kataloğuna erişilemiyor") from exc
        return ModelCatalog(provider, models, scope)

    if provider == "antigravity":
        key = config.get("antigravity_api_key", "")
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
            raise CatalogError(f"{provider} model kataloğuna erişilemiyor") from exc
        return ModelCatalog(provider, models, scope)

    if provider == "google":
        key = google_api_key(keys_path, config)
        if not key:
            # No key: allow manual model entry only.
            manual = (config.get("google_model") or config.get("custom_google_model") or "").strip()
            if manual:
                return ModelCatalog(provider, (GAI_PREFIX + manual,), "manual")
            raise CatalogError("Google Gemini için API key gerekli (AIza...)")
        url = "https://generativelanguage.googleapis.com/v1beta/models"
        try:
            response = requests.get(url, params={"key": key, "pageSize": 200}, timeout=TIMEOUT)
            if response.status_code != 200:
                # Fall back to manual model if user set one
                manual = (config.get("google_model") or "").strip()
                if manual:
                    return ModelCatalog(provider, (GAI_PREFIX + manual,), "manual")
                raise CatalogError(f"Google model kataloğu: HTTP {response.status_code}",
                                   status=response.status_code)
            models = _parse_google_models(response.json())
        except CatalogError:
            raise
        except (requests.RequestException, ValueError) as exc:
            manual = (config.get("google_model") or "").strip()
            if manual:
                return ModelCatalog(provider, (GAI_PREFIX + manual,), "manual")
            raise CatalogError("Google model kataloğuna erişilemiyor") from exc
        if not models:
            manual = (config.get("google_model") or "").strip()
            if manual:
                models = (GAI_PREFIX + manual,)
        return ModelCatalog(provider, models, "account")

    if provider == "openai_compatible":
        resolved = openai_compat_config(config)
        base_url = resolved["base_url"]
        key = resolved["api_key"]
        manual = resolved["model"]
        if not base_url:
            # No base URL configured yet: if manual model exists show it, else empty.
            if manual:
                return ModelCatalog(provider, (OAI_PREFIX + manual,), "manual")
            raise CatalogError("OpenAI uyumlu sağlayıcı için Base URL girin")
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            url = openai_compat_models_url(base_url)
            response = requests.get(url, headers=headers, timeout=TIMEOUT)
            if response.status_code == 200:
                models = _parse_models(response.json(), provider)
                if models:
                    return ModelCatalog(provider, models, "account" if key else "public")
            # /models failed or empty - fall back to manual model
            if manual:
                return ModelCatalog(provider, (OAI_PREFIX + manual,), "manual")
            if response.status_code != 200:
                raise CatalogError(f"OpenAI uyumlu model kataloğu: HTTP {response.status_code}",
                                   status=response.status_code)
            raise CatalogError("OpenAI uyumlu endpoint model listesi boş; model adını elle girin")
        except CatalogError:
            raise
        except (requests.RequestException, ValueError) as exc:
            if manual:
                return ModelCatalog(provider, (OAI_PREFIX + manual,), "manual")
            raise CatalogError("OpenAI uyumlu model kataloğuna erişilemiyor") from exc

    if provider == "ollama":
        base = (config.get("ollama_url") or "http://localhost:11434").strip().rstrip("/")
        # Accept either /api/chat or base
        if base.endswith("/api/chat"):
            base = base[: -len("/api/chat")]
        if base.endswith("/v1"):
            # Try OpenAI-compat models endpoint
            url = base + "/models"
        else:
            url = base + "/api/tags"
        try:
            response = requests.get(url, timeout=TIMEOUT)
            if response.status_code != 200:
                # try openai compat
                response2 = requests.get(base + "/v1/models", timeout=TIMEOUT)
                if response2.status_code == 200:
                    models = _parse_ollama_models(response2.json())
                    return ModelCatalog(provider, models, "local")
                manual = (config.get("ollama_model") or "").strip()
                if manual:
                    return ModelCatalog(provider, (OLLAMA_PREFIX + manual,), "manual")
                raise CatalogError(f"Ollama model listesi: HTTP {response.status_code}",
                                   status=response.status_code)
            models = _parse_ollama_models(response.json())
        except CatalogError:
            raise
        except (requests.RequestException, ValueError) as exc:
            manual = (config.get("ollama_model") or "").strip()
            if manual:
                return ModelCatalog(provider, (OLLAMA_PREFIX + manual,), "manual")
            raise CatalogError("Ollama'ya erişilemiyor (localhost:11434 açık mı?)") from exc
        if not models:
            manual = (config.get("ollama_model") or "").strip()
            if manual:
                models = (OLLAMA_PREFIX + manual,)
        return ModelCatalog(provider, models, "local")

    raise ValueError("Unknown provider")
