"""Provider catalog, migration, routing, and real NiceGUI selector regressions."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
UI_DIR = ROOT / "Sadece Çeviri"
for import_path in (ROOT, UI_DIR):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import model_catalog as catalog  # noqa: E402


class _Response:
    def __init__(self, payload=None, status=200):
        self.status_code = status
        self.payload = payload

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class CatalogTests(unittest.TestCase):
    def test_translate_page_has_no_raw_proxy_log_fetch_or_saved_key_echo(self):
        # The provider's /api/logs can include account/session identifiers,
        # prompts and responses even when Authorization itself is masked.
        # Reintroducing its old browser viewer (including a DELETE control)
        # would bypass the closed-schema diagnostic journal entirely.
        source = (UI_DIR / 'pages' / 'translate.py').read_text(encoding='utf-8')
        for forbidden in ('/api/logs', 'ag_detail_trigger', '_ag_logs_state',
                          '_fetch_ag_logs', '_clear_ag_logs', '_show_log_detail',
                          '/health', 'value=_ag_key', '[CRITICAL ERROR] {_ex}',
                          '[READER2 ERR] {ex}', 'traceback.format_exc()'):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, source)
        self.assertIn('Tanılama Günlüğü', source)

    def test_openrouter_account_catalog_filters_closed_nonchat_and_duplicates(self):
        payload = {"data": [
            {"id": "google/gemini-current", "architecture": {
                "input_modalities": ["text", "image"], "output_modalities": ["text"]}},
            {"id": "google/gemini-current"},
            {"id": "vendor/image-only", "architecture": {"modality": "text->image"}},
            {"id": "vendor/dead", "available": False},
            {"id": "vendor/disabled", "enabled": False},
            {"id": "vendor/deprecated", "deprecated": True},
            {"id": "vendor/offline", "status": "offline"},
            {"id": "vendor/audio", "architecture": {"input_modalities": ["audio"],
                                                       "output_modalities": ["text"]}},
            {"id": "vendor/working", "architecture": {"input_modalities": ["text"],
                                                         "output_modalities": ["text"]}},
            {"id": "not-an-openrouter-id"}, {"id": "AG:wrong"}, {"bad": "entry"},
        ]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "keys.txt"
            path.write_text("# comment\nAIzaSy-google-demo\nsk-or-demo-key\n")
            with mock.patch.object(catalog.requests, "get", return_value=_Response(payload)) as get:
                result = catalog.fetch_catalog("openrouter", {}, path)
        self.assertEqual(result.models, ("google/gemini-current", "vendor/working"))
        self.assertEqual(result.scope, "account")
        self.assertEqual(get.call_args.args[0], catalog.OPENROUTER_USER)
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer sk-or-demo-key"})
        self.assertIsNone(get.call_args.kwargs["params"])
        self.assertEqual(get.call_args.kwargs["timeout"], catalog.TIMEOUT)

    def test_public_catalog_is_explicitly_unverified_and_cannot_start_translation(self):
        with mock.patch.object(catalog.requests, "get", return_value=_Response({
            "data": [{"id": "vendor/live"}]
        })) as get:
            result = catalog.fetch_catalog("openrouter", {}, "/missing/keys.txt")
            self.assertEqual(result.models, ("vendor/live",))
            self.assertEqual(result.scope, "public")
            self.assertEqual(get.call_args.args[0], catalog.OPENROUTER_PUBLIC)
            self.assertEqual(get.call_args.kwargs["params"]["endpoints"],
                             "/api/v1/chat/completions")
            with self.assertRaisesRegex(catalog.CatalogError, "API key"):
                catalog.verify_choice("vendor/live", "openrouter", {}, "/missing/keys.txt")

    def test_ag_proxy_catalog_is_independent_and_namespaced(self):
        config = {"antigravity_url": "http://192.0.2.4:8045/v1/chat/completions",
                  "antigravity_api_key": "local-demo"}
        payload = {"data": [
            {"id": "gemini-current"}, {"id": "gemini-current"},
            {"id": "example/same-id"}, {"id": "gemini-image"},
            {"id": "imagen-alpha"}, {"id": "text-embedding-latest"},
            {"id": "closed", "status": "retired"},
            {"id": "audio", "output_modalities": ["audio"]},
        ]}
        with mock.patch.object(catalog.requests, "get", return_value=_Response(payload)) as get:
            result = catalog.fetch_catalog("antigravity", config)
        self.assertEqual(result.models, ("AG:example/same-id", "AG:gemini-current"))
        self.assertEqual(result.scope, "proxy")
        self.assertEqual(get.call_args.args[0], "http://192.0.2.4:8045/v1/models")
        self.assertEqual(get.call_args.kwargs["headers"], {"Authorization": "Bearer local-demo"})
        self.assertEqual(catalog.ag_models_url("https://proxy.example/api/v1/chat/completions"),
                         "https://proxy.example/api/v1/models")
        self.assertEqual(catalog.ag_models_url("https://proxy.example/api/v1/models"),
                         "https://proxy.example/api/v1/models")
        self.assertEqual(catalog.ag_chat_url("https://proxy.example/api/v1/models"),
                         "https://proxy.example/api/v1/chat/completions")
        self.assertEqual(catalog.ag_chat_url("http://192.0.2.4:8045"),
                         config["antigravity_url"])
        self.assertEqual(catalog.ag_models_url("http://192.0.2.4:8045"),
                         "http://192.0.2.4:8045/v1/models")
        self.assertEqual(catalog.provider_for_model("AG:example/same-id"), "antigravity")
        self.assertEqual(catalog.provider_for_model("example/same-id"), "openrouter")
        self.assertEqual(catalog.provider_for_model("google/gemini-current", {
            "available_models": {"google/gemini-current": {"provider": "google"}}}),
            "openrouter")
        self.assertEqual(catalog.canonical_model("gemini-current", "antigravity",
                                                 {"available_models": ["bad-schema"]}),
                         "AG:gemini-current")

    def test_bad_schema_auth_and_network_fail_closed_without_echoing_secrets(self):
        for response in (_Response({}, 200), _Response({"data": "wrong"}, 200),
                         _Response({"error": "password"}, 401)):
            with self.subTest(response=response.payload), mock.patch.object(
                    catalog.requests, "get", return_value=response):
                with self.assertRaises(catalog.CatalogError) as ctx:
                    catalog.fetch_catalog("antigravity", {"antigravity_api_key": "secret"})
                self.assertNotIn("secret", str(ctx.exception))
                self.assertNotIn("password", str(ctx.exception))
        with mock.patch.object(catalog.requests, "get", side_effect=__import__('requests').ConnectionError(
                "failed with secret in URL")):
            with self.assertRaises(catalog.CatalogError) as ctx:
                catalog.fetch_catalog("openrouter", {}, "/missing/keys.txt")
            self.assertNotIn("secret", str(ctx.exception))
        for invalid in ("not-an-api-url", "http://proxy.example/v1?token=secret",
                        "https://user:password@proxy.example/v1"):
            with self.subTest(invalid=invalid), self.assertRaises(catalog.CatalogError):
                catalog.ag_models_url(invalid)

    def test_provider_preferences_and_legacy_ag_ids_never_select_the_other_provider(self):
        old = {"available_models": {
            "gemini-current": {"model_name": "gemini-current", "provider": "antigravity"},
            "google/gemini-current": {"provider": "openrouter"}},
            "active_model_id": "AG:gemini-current"}
        prefs = {"ai_model": "gemini-current", "ai_provider": "openrouter"}
        models_ag = ("AG:gemini-current", "AG:claude-current")
        self.assertEqual(catalog.provider_for_model("gemini-current", old), "antigravity")
        self.assertEqual(catalog.preferred_model("antigravity", models_ag, prefs, old),
                         "AG:gemini-current")
        catalog.remember_model(prefs, "antigravity", "AG:gemini-current", old)
        catalog.remember_model(prefs, "openrouter", "google/gemini-current", old)
        self.assertEqual(prefs["provider_models"], {
            "antigravity": "AG:gemini-current", "openrouter": "google/gemini-current"})
        self.assertEqual(catalog.preferred_model("antigravity", models_ag, prefs, old),
                         "AG:gemini-current")
        self.assertEqual(catalog.preferred_model("openrouter", ("vendor/new",), prefs, old),
                         "vendor/new")  # Removed model is never reinserted.
        catalog.remember_model(prefs, "antigravity", None, old)
        self.assertEqual(prefs["ai_model"], "")
        self.assertEqual(prefs["provider_models"]["openrouter"], "google/gemini-current")
        with self.assertRaises(ValueError):
            catalog.remember_model(prefs, "openrouter", "AG:gemini-current")

    def test_worker_choice_and_validation_never_silently_reroute(self):
        config = {"available_models": {"gemini-current": {"provider": "antigravity"}}}
        prefs = {"ai_provider": "openrouter", "simple_mode": True}
        self.assertEqual(catalog.translation_choice("google/gemini-current", prefs, config)[:2],
                         ("google/gemini-current", True))
        self.assertIn("OPENROUTER", catalog.translation_choice("google/gemini-current", prefs, config)[2])
        self.assertEqual(catalog.translation_choice("AG:gemini-current", prefs, config)[:2],
                         ("AG:gemini-current", False))
        self.assertEqual(catalog.translation_choice("gemini-current", prefs, config)[:2],
                         ("AG:gemini-current", False))
        with mock.patch.object(catalog, "fetch_catalog", return_value=catalog.ModelCatalog(
                "antigravity", ("AG:new",), "proxy")):
            with self.assertRaisesRegex(catalog.CatalogError, "artık yok"):
                catalog.verify_choice("AG:gemini-current", "antigravity", config, "/unused")
        with mock.patch.object(catalog, "fetch_catalog", side_effect=catalog.CatalogError("offline")):
            self.assertIsNone(catalog.auxiliary_model("antigravity", prefs, config, "/unused"))

    def test_translator_uses_matching_endpoint_and_key_for_both_providers(self):
        from translator_pkg import subtitle_translator as module

        class FakeKeyManager:
            def __init__(self):
                self.keys = ["AIzaSy-fake-google", "sk-or-fake-openrouter"]

            def load_402_keys(self, model):
                return set()

            def get_valid_key(self):
                return self.keys[0] if self.keys else None

        with tempfile.TemporaryDirectory() as tmp:
            config = {"api_url": "https://openrouter.ai/api/v1/chat/completions",
                      "antigravity_url": "http://192.0.2.5:8045/v1/chat/completions",
                      "antigravity_api_key": "fake-local",
                      "available_models": {
                          "google/gemini-current": {"provider": "google"},
                          "AG:gemini-current": {"provider": "antigravity",
                                                "model_name": "retired-model"}}}
            (Path(tmp) / "translator_config.json").write_text(json.dumps(config))
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(module, "KeyManager", FakeKeyManager), \
                 mock.patch.object(module, "_HTTPX_AVAILABLE", False), \
                 mock.patch.object(module.settings, "load_translation_cache", side_effect=lambda: {}), \
                 mock.patch.object(module.requests, "get", side_effect=AssertionError("no root probe")):
                or_translator = module.SubtitleTranslator("google/gemini-current", simple_mode=False)
                self.assertFalse(or_translator._is_google_api)
                self.assertEqual(or_translator.key_manager.keys, ["sk-or-fake-openrouter"])
                self.assertEqual(or_translator.api_url, config["api_url"])
                with mock.patch.object(module.settings, "save_translation_cache"), \
                     mock.patch.object(or_translator, "_post", return_value=_Response(
                         {"choices": [{"message": {"content": "Merhaba"}}]})) as or_post:
                    self.assertEqual(or_translator.translate_text("Hello"), "Merhaba")
                    self.assertEqual(or_post.call_args.args[0], config["api_url"])
                    self.assertEqual(or_post.call_args.kwargs["json"]["model"], "google/gemini-current")
                    self.assertEqual(or_post.call_args.kwargs["headers"]["Authorization"],
                                     "Bearer sk-or-fake-openrouter")
                or_named_ollama = module.SubtitleTranslator("vendor/ollama-chat", simple_mode=False)
                self.assertEqual(or_named_ollama._provider_route, "openrouter")
                self.assertEqual(or_named_ollama.api_url, config["api_url"])
                local_ollama = module.SubtitleTranslator("llama:latest", simple_mode=False)
                self.assertEqual(local_ollama._provider_route, "ollama")
                self.assertEqual(local_ollama.ollama_url, "http://localhost:11434/api/chat")
                ag_translator = module.SubtitleTranslator("AG:gemini-current", simple_mode=False)
                self.assertTrue(ag_translator._is_antigravity)
                self.assertEqual(ag_translator.model, "gemini-current")
                self.assertEqual(ag_translator.api_url, config["antigravity_url"])
                self.assertIsNone(ag_translator.key_manager)
                with mock.patch.object(module.settings, "save_translation_cache"), \
                     mock.patch.object(ag_translator, "_post", return_value=_Response(
                         {"choices": [{"message": {"content": "Merhaba"}}]})) as post:
                    self.assertEqual(ag_translator.translate_text("Hello"), "Merhaba")
                    self.assertEqual(post.call_args.args[0], config["antigravity_url"])
                    self.assertEqual(post.call_args.kwargs["json"]["model"], "gemini-current")
                (Path(tmp) / "translator_config.json").write_text(json.dumps({
                    **config, "antigravity_url": "http://192.0.2.5:8045"}))
                ag_from_base = module.SubtitleTranslator("AG:gemini-current", simple_mode=False)
                self.assertEqual(ag_from_base.api_url, config["antigravity_url"])
                ag_named_ollama = module.SubtitleTranslator("AG:ollama-chat", simple_mode=False)
                self.assertEqual(ag_named_ollama._provider_route, "antigravity")
                self.assertEqual(ag_named_ollama.api_url, config["antigravity_url"])
                ag_named_ollama.antigravity_key = ""
                with mock.patch.object(module.settings, "save_translation_cache"), \
                     mock.patch.object(ag_named_ollama, "_post", return_value=_Response(
                         {"choices": [{"message": {"content": "Merhaba"}}]})) as keyless_post:
                    self.assertEqual(ag_named_ollama.translate_text("Hello"), "Merhaba")
                    self.assertNotIn("Authorization", keyless_post.call_args.kwargs["headers"])

    def test_preparation_routes_are_explicit_and_fail_closed(self):
        cases = (
            ({"ai_model": "AG:gemini-current"}, ("antigravity",)),
            ({"ai_model": "AG:gemini-current", "allow_openrouter_preparation": False}, ("antigravity",)),
            ({"ai_model": "AG:gemini-current", "allow_openrouter_preparation": "true"}, ("antigravity",)),
            ({"ai_model": "AG:gemini-current", "allow_openrouter_preparation": True},
             ("antigravity", "openrouter")),
            ({"ai_model": "gemini-current", "ai_provider": "antigravity"}, ("antigravity",)),
            ({"ai_model": "vendor/current", "allow_openrouter_preparation": False}, ("openrouter",)),
            ({"ai_model": "gemini-current", "ai_provider": "google"}, ()),
            ({"ai_model": "", "ai_provider": "openrouter"}, ()),
        )
        for prefs, routes in cases:
            with self.subTest(prefs=prefs):
                self.assertEqual(catalog.preparation_routes(prefs), routes)
        config = {"available_models": {"gemini-current": {"provider": "google"}}}
        self.assertEqual(catalog.preparation_routes({"ai_model": "gemini-current"}, config),
                         ("google",))

    def test_preparation_opt_in_is_persisted_in_user_preferences(self):
        import ng_config
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(ng_config, "PREFS_FILE", str(Path(tmp) / "user_preferences.json")):
            prefs = ng_config.load_prefs()
            self.assertIs(prefs["allow_openrouter_preparation"], False)
            prefs["ai_model"] = "AG:gemini-current"
            prefs["allow_openrouter_preparation"] = True
            ng_config.save_prefs(prefs)
            stored = ng_config.load_prefs()
            self.assertIs(stored["allow_openrouter_preparation"], True)
            self.assertEqual(catalog.preparation_routes(stored), ("antigravity", "openrouter"))

    def test_optional_media_and_termbase_ai_keep_models_on_their_provider(self):
        from media_id import ai_tools
        from termbase import paths

        class FakeKeyManager:
            keys = ["sk-or-test"]

            def load_402_keys(self, model):
                return set()

            def get_next_available_key(self, skip_402_set=None):
                return "sk-or-test"

        def live_catalog(provider, config, keys_path):
            return catalog.ModelCatalog(provider,
                ("AG:proxy-live",) if provider == "antigravity" else ("vendor/live",),
                "proxy" if provider == "antigravity" else "account")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "api_keys.txt").write_text("sk-or-test\n")
            cfg = {"antigravity_url": "http://192.0.2.5:8045",
                   "antigravity_api_key": "fake-local",
                   "api_url": "https://openrouter.ai/api/v1/chat/completions"}
            (root / "translator_config.json").write_text(json.dumps(cfg))
            prefs_path = root / "user_preferences.json"
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(catalog, "fetch_catalog", side_effect=live_catalog):
                for pref, endpoint, model, auth in (
                        ("AG:proxy-live", catalog.ag_chat_url(cfg["antigravity_url"]),
                         "proxy-live", "Bearer fake-local"),
                        ("vendor/live", cfg["api_url"], "vendor/live", "Bearer sk-or-test")):
                    with self.subTest(pref=pref):
                        prefs_path.write_text(json.dumps({"ai_model": pref}))
                        response = _Response({"choices": [{"message": {"content": "ok"}}]})
                        with mock.patch.object(ai_tools.requests, "post", return_value=response) as post:
                            self.assertEqual(ai_tools._ai_query_direct("prompt"), "ok")
                            self.assertEqual(post.call_args.args[0], endpoint)
                            self.assertEqual(post.call_args.kwargs["json"]["model"], model)
                            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], auth)
                        with mock.patch("requests.post", return_value=response) as post:
                            self.assertEqual(paths._call_api_with_keymanager(
                                "prompt", km=FakeKeyManager()), "ok")
                            self.assertEqual(post.call_args.args[0], endpoint)
                            self.assertEqual(post.call_args.kwargs["json"]["model"], model)
                            self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], auth)

    def test_ag_preparation_fallback_controls_media_and_termbase_network_calls(self):
        import requests
        from media_id import ai_tools
        from termbase import paths

        ag_url = "http://192.0.2.5:8045/v1/chat/completions"
        or_url = "https://openrouter.ai/api/v1/chat/completions"

        class FakeKeyManager:
            keys = ["sk-or-test"]

            def load_402_keys(self, model):
                return set()

            def get_next_available_key(self, skip_402_set=None):
                return "sk-or-test"

        def live_catalog(provider, config, keys_path):
            return catalog.ModelCatalog(provider,
                ("AG:proxy-live",) if provider == "antigravity" else ("vendor/live",),
                "proxy" if provider == "antigravity" else "account")

        def post(url, **kwargs):
            if url == ag_url:
                raise requests.Timeout("AG timeout")
            return _Response({"choices": [{"message": {"content": "OR worked"}}]})

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "api_keys.txt").write_text("sk-or-test\n")
            (root / "translator_config.json").write_text(json.dumps({
                "antigravity_url": ag_url, "api_url": or_url}))
            prefs_path = root / "user_preferences.json"
            cases = (
                ({"ai_model": "AG:proxy-live"}, [ag_url], None, ["antigravity"]),
                ({"ai_model": "AG:proxy-live", "allow_openrouter_preparation": False},
                 [ag_url], None, ["antigravity"]),
                ({"ai_model": "AG:proxy-live", "allow_openrouter_preparation": True},
                 [ag_url, or_url], "OR worked", ["antigravity", "openrouter"]),
                ({"ai_model": "vendor/live"}, [or_url], "OR worked", ["openrouter"]),
            )
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}):
                for prefs, urls, expected, catalogs in cases:
                    with self.subTest(prefs=prefs):
                        prefs_path.write_text(json.dumps(prefs))
                        for call in (lambda: ai_tools._ai_query_direct("prompt"),
                                     lambda: paths._call_api_with_keymanager(
                                         "prompt", km=FakeKeyManager())):
                            with mock.patch.object(catalog, "fetch_catalog", side_effect=live_catalog) as fetch, \
                                 mock.patch("requests.post", side_effect=post) as request:
                                self.assertEqual(call(), expected)
                                self.assertEqual([c.args[0] for c in request.call_args_list], urls)
                                self.assertEqual([c.args[0] for c in fetch.call_args_list], catalogs)
                                if not prefs.get("allow_openrouter_preparation") and urls == [ag_url]:
                                    self.assertTrue(all("sk-or-test" not in str(c) for c in request.call_args_list))

    def test_worker_key_manager_reads_user_rate_limit_with_the_keys(self):
        from translator_pkg import key_manager
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "api_keys.txt").write_text("sk-or-test\n")
            (root / "user_preferences.json").write_text(json.dumps({
                "account_rpm_limit": 8}))
            with mock.patch.object(key_manager, "SCRIPT_DIR", tmp), \
                 mock.patch.object(key_manager, "KEYS_FILE", str(root / "api_keys.txt")), \
                 mock.patch.object(key_manager, "STATUS_FILE", str(root / "keys_status.json")):
                worker = key_manager.KeyManager()
            self.assertEqual(worker.keys, ["sk-or-test"])
            self.assertEqual(worker.ACCOUNT_RPM_LIMIT, 8)

    def test_glossary_helper_uses_live_openrouter_model_and_user_data(self):
        from glossary import slug
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "api_keys.txt").write_text("AIzaSy-not-openrouter\nsk-or-demo\n")
            (Path(tmp) / "translator_config.json").write_text(json.dumps({
                "api_url": "https://openrouter.ai/api/v1/chat/completions"}))
            prefs_path = Path(tmp) / "user_preferences.json"
            prefs_path.write_text(json.dumps({
                "ai_model": "AG:proxy-only", "allow_openrouter_preparation": True}))
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(slug.requests, "get", return_value=_Response(status=503)), \
                 mock.patch.object(slug, "_check_wiki_and_get_real_slug", return_value="valid-wiki"), \
                 mock.patch.object(catalog, "fetch_catalog", return_value=catalog.ModelCatalog(
                     "openrouter", ("vendor/current",), "account")) as fetch, \
                 mock.patch.object(slug.requests, "post", return_value=_Response({
                     "choices": [{"message": {"content": '{"best_slug":"valid-wiki"}'}}]
                 })) as post:
                keys, _ = slug._get_all_api_keys()
                self.assertEqual(keys, ["sk-or-demo"])
                self.assertEqual(slug._ai_find_wiki_slug("Example"), "valid-wiki")
                fetch.assert_called_once_with("openrouter", mock.ANY,
                                              str(Path(tmp) / "api_keys.txt"))
                self.assertEqual(post.call_args.kwargs["json"]["model"], "vendor/current")
                self.assertEqual(post.call_args.kwargs["headers"]["Authorization"],
                                 "Bearer sk-or-demo")
            # With AG selected and the default (off), not even the Fandom
            # candidate request or the OR key/catalog lookup may happen.
            prefs_path.write_text(json.dumps({"ai_model": "AG:proxy-only"}))
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(slug.requests, "get") as get, \
                 mock.patch.object(slug.requests, "post") as post, \
                 mock.patch.object(slug, "_get_all_api_keys") as keys, \
                 mock.patch.object(catalog, "fetch_catalog") as fetch:
                self.assertIsNone(slug._ai_find_wiki_slug("Example"))
                get.assert_not_called()
                post.assert_not_called()
                keys.assert_not_called()
                fetch.assert_not_called()
            # Selecting OR as the translation model makes it the primary
            # preparation provider; the AG-only fallback switch does not hide it.
            prefs_path.write_text(json.dumps({"ai_model": "vendor/current",
                                              "allow_openrouter_preparation": False}))
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(slug.requests, "get", return_value=_Response(status=503)), \
                 mock.patch.object(slug, "_check_wiki_and_get_real_slug", return_value="valid-wiki"), \
                 mock.patch.object(catalog, "fetch_catalog", return_value=catalog.ModelCatalog(
                     "openrouter", ("vendor/current",), "account")) as fetch, \
                 mock.patch.object(slug.requests, "post", return_value=_Response({
                     "choices": [{"message": {"content": '{"best_slug":"valid-wiki"}'}}]
                 })) as post:
                self.assertEqual(slug._ai_find_wiki_slug("Example"), "valid-wiki")
                fetch.assert_called_once()
                post.assert_called_once()
            with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": tmp}), \
                 mock.patch.object(slug.requests, "get", return_value=_Response(status=503)), \
                 mock.patch.object(catalog, "fetch_catalog", side_effect=catalog.CatalogError("offline")), \
                 mock.patch.object(slug.requests, "post") as post:
                self.assertIsNone(slug._ai_find_wiki_slug("Example"))
                post.assert_not_called()

    def test_fallback_is_chosen_from_a_live_account_catalog_only(self):
        from translator_pkg.subtitle_translator import SubtitleTranslator
        translator = SubtitleTranslator.__new__(SubtitleTranslator)
        translator._fallback_model = None
        translator._fallback_checked = False
        translator._provider_route = "openrouter"
        translator.model = "vendor/main"
        translator.key_manager = mock.Mock(keys=["sk-or-fake"])
        model_list = catalog.ModelCatalog("openrouter", (
            "other/free:free", "vendor/new:free", "vendor/old:free"), "account")
        with mock.patch("translator_pkg.subtitle_translator.fetch_catalog", return_value=model_list) as get:
            self.assertEqual(translator._live_free_fallback(), "vendor/new:free")
            self.assertEqual(translator._live_free_fallback(), "vendor/new:free")
            get.assert_called_once()
        translator._fallback_checked = False
        translator._fallback_model = None
        with mock.patch("translator_pkg.subtitle_translator.fetch_catalog", side_effect=catalog.CatalogError("offline")):
            self.assertIsNone(translator._live_free_fallback())


@unittest.skipUnless(importlib.util.find_spec("nicegui"), "NiceGUI is not installed")
class NiceGUIModelSelectorTests(unittest.TestCase):
    def test_ag_preparation_switch_is_visible_persisted_and_catalog_is_lazy(self):
        from nicegui import ui
        from nicegui.elements.html import Html
        from nicegui.elements.switch import Switch
        from pages import translate
        from pages.helpers import state

        old = state["prefs"], state["glossary"]
        state["prefs"] = {"ai_model": "AG:proxy-live", "ai_provider": "antigravity"}
        state["glossary"] = {}
        container = ui.element("div")

        def live_catalog(provider, config, keys):
            return catalog.ModelCatalog(provider,
                ("AG:proxy-live",) if provider == "antigravity" else ("vendor/live",),
                "proxy" if provider == "antigravity" else "account")

        async def scenario():
            timers = []
            with mock.patch.object(translate.ui, "timer", side_effect=lambda *a, **kw: timers.append(a[1])), \
                 mock.patch.object(translate, "fetch_catalog", side_effect=live_catalog) as fetch, \
                 mock.patch.object(translate, "save_prefs") as save:
                with container:
                    translate.build_translate()
                switch = next(e for e in container.descendants() if isinstance(e, Switch)
                              and "OpenRouter hazırlık yedeğine izin ver" in e.text)
                self.assertFalse(switch.value)
                self.assertTrue(any(isinstance(e, Html) and "AG HAZIRLIĞINDA OPENROUTER YEDEĞİ" in e.content
                                    for e in container.descendants()))
                initial = next(t for t in timers if t.__name__ == "_load_initial_catalogs")
                with container:
                    await initial()
                self.assertEqual([c.args[0] for c in fetch.call_args_list], ["antigravity"])
                self.assertEqual(catalog.preparation_routes(state["prefs"]), ("antigravity",))
                with container:
                    switch.set_value(True)
                self.assertTrue(state["prefs"]["allow_openrouter_preparation"])
                self.assertEqual(catalog.preparation_routes(state["prefs"]),
                                 ("antigravity", "openrouter"))
                save.assert_called()
                with container:
                    switch.set_value(False)
                self.assertEqual(catalog.preparation_routes(state["prefs"]), ("antigravity",))
                # OR tile still allows explicit model selection even with AG
                # preparation fallback off; its catalog is fetched on click.
                or_btn = next(e for e in container.descendants() if isinstance(e, Html)
                              and "Ücretsiz / ücretli keyler" in e.content)
                click = next(l.handler for l in or_btn._event_listeners.values() if l.type == "click")
                with container:
                    await click()
                self.assertEqual(fetch.call_args_list[-1].args[0], "openrouter")
                self.assertEqual(catalog.preparation_routes(state["prefs"]), ("openrouter",))

        try:
            asyncio.run(scenario())
        finally:
            state["prefs"], state["glossary"] = old

    def test_failed_worker_is_not_mislabeled_success_or_stopped_twice(self):
        from nicegui import ui
        from nicegui.elements.html import Html
        from pages import translate
        from pages.helpers import state

        old = dict(state)
        state["prefs"] = {"ai_model": "AG:proxy-live", "ai_provider": "antigravity"}
        state["glossary"] = {}
        state["log_lines"] = []
        state["log_q"] = None
        container = ui.element("div")
        timers = []

        async def scenario():
            with mock.patch.object(translate.ui, "timer", side_effect=lambda *a, **kw: timers.append(a[1])), \
                 mock.patch.object(translate, "save_prefs"):
                with container:
                    translate.build_translate()
                watcher = next(t for t in timers if t.__name__ == "_proc_done_watcher")
                stop = next(e for e in container.descendants() if e.tag == "button" and any(
                    isinstance(c, Html) and "Durdur" in c.content for c in e.default_slot.children))
                stop_click = next(l.handler for l in stop._event_listeners.values() if l.type == "click")
                from nexus_diagnostics import _FAILURE_TIPS
                state.update({"_proc_done": True, "_worker_exit_code": 1,
                              "_worker_failure_hint": f"[NEDEN] {_FAILURE_TIPS['ffprobe_missing']}",
                              "_pending_paths": [], "running": False, "proc": None})
                with mock.patch.object(translate.ui, "notify") as notify, \
                     mock.patch.object(translate.ui, "run_javascript"):
                    with container:
                        watcher()
                        stop_click()
                        stop_click()
                    notify.assert_called_once()
                    self.assertEqual(notify.call_args.kwargs["type"], "negative")
                    self.assertIn("kod 1", notify.call_args.args[0])
                    self.assertIn("ffprobe bulunamadı", notify.call_args.args[0])
                    self.assertFalse(any("Durduruldu" in line for line in state["log_lines"]))
                    # Forged stale UI state must never become a browser message.
                    notify.reset_mock()
                    state.update({"_proc_done": True, "_worker_exit_code": 1,
                                  "_worker_failure_hint": "[NEDEN] PRIVATE-TOKEN-AND-PATH"})
                    with container:
                        watcher()
                    self.assertNotIn("PRIVATE-TOKEN", notify.call_args.args[0])
        try:
            asyncio.run(scenario())
        finally:
            state.clear()
            state.update(old)

    def test_buttons_chips_refresh_and_offline_state_keep_catalogs_separate(self):
        from nicegui import ui
        from nicegui.elements.html import Html
        from nicegui.elements.select import Select
        from pages import translate
        from pages.helpers import state

        model_lists = {"openrouter": ("google/gemini-current", "vendor/new"),
                       "antigravity": ("AG:claude-current", "AG:gemini-current")}
        failed = set()

        def fake_catalog(provider, config, keys_path):
            if provider in failed:
                raise catalog.CatalogError("proxy çevrimdışı")
            return catalog.ModelCatalog(provider, model_lists[provider],
                                        "account" if provider == "openrouter" else "proxy")

        container = ui.element("div")
        old_prefs, old_glossary = state["prefs"], state["glossary"]
        state["prefs"] = {"ai_model": "google/gemini-current", "ai_provider": "openrouter",
                          "translate": True, "account_rpm_limit": 47,
                          "batch_delay_seconds": 7.5}
        state["glossary"] = {}

        async def scenario():
            timers = []
            def capture_timer(interval, callback, **kwargs):
                timers.append(callback)
            with mock.patch.object(translate, "fetch_catalog", side_effect=fake_catalog), \
                 mock.patch.object(translate, "save_prefs"), \
                 mock.patch("ng_config.save_prefs"), \
                 mock.patch.object(translate.ui, "timer", side_effect=capture_timer):
                with container:
                    translate.build_translate()
                initial = next(cb for cb in timers if cb.__name__ == "_load_initial_catalogs")
                with container:
                    await initial()
                elements = list(container.descendants())
                initial_selector = next(e for e in elements if isinstance(e, Select) and
                                        e.options == list(model_lists["openrouter"]))
                self.assertEqual(initial_selector.value, "google/gemini-current")
                ag_btn = next(e for e in elements if isinstance(e, Html) and
                              "Yerel proxy · canlı katalog" in e.content)
                or_btn = next(e for e in elements if isinstance(e, Html) and
                              "Ücretsiz / ücretli keyler" in e.content)

                def callback(element):
                    return next(l.handler for l in element._event_listeners.values()
                                if l.type == "click")

                with container:
                    await callback(ag_btn)()
                selector = next(e for e in container.descendants() if isinstance(e, Select)
                                and e.options == list(model_lists["antigravity"]))
                self.assertEqual(selector.value, "AG:claude-current")
                self.assertTrue(all(m.startswith("AG:") for m in selector.options))
                self.assertEqual(state["prefs"]["ai_provider"], "antigravity")
                self.assertEqual(state["prefs"]["account_rpm_limit"], 47)
                self.assertEqual(state["prefs"]["batch_delay_seconds"], 7.5)
                html_text = ' '.join(e.content for e in container.descendants() if isinstance(e, Html))
                self.assertNotIn('Ban Önleme', html_text)
                self.assertNotIn('burner/test', html_text)
                self.assertNotIn('User-Agent Override', html_text)
                self.assertNotIn('Güvenli AG ayarları', html_text)
                self.assertIn('Sağlayıcı kuralları ve kota', html_text)

                # The live AG chips select the same namespaced models.
                chip = next(e for e in container.descendants() if isinstance(e, Html)
                            and "gemini-current" in e.content and any(
                                l.type == "click" for l in e._event_listeners.values()))
                with container:
                    await callback(chip)(None)
                self.assertEqual(selector.value, "AG:gemini-current")

                with container:
                    await callback(or_btn)()
                self.assertEqual(selector.options, list(model_lists["openrouter"]))
                self.assertEqual(selector.value, "google/gemini-current")
                self.assertEqual(state["prefs"]["provider_models"]["antigravity"],
                                 "AG:gemini-current")
                from types import SimpleNamespace
                selector.set_value("vendor/new")
                change = next(l.handler for l in selector._event_listeners.values()
                              if getattr(l.handler, "__name__", "") == "on_model_change")
                with container:
                    change(SimpleNamespace(args="vendor/new"))
                self.assertEqual(state["prefs"]["provider_models"]["openrouter"], "vendor/new")
                with container:
                    await callback(ag_btn)()
                    await callback(or_btn)()
                self.assertEqual(selector.value, "vendor/new")
                with container:
                    await callback(ag_btn)()
                self.assertEqual(selector.value, "AG:gemini-current")
                selector.set_value("AG:claude-current")  # Built-in maps a stale OR index to AG.
                with container:
                    change(SimpleNamespace(args={"value": 0, "label": "vendor/new"}))
                self.assertEqual(selector.value, "AG:gemini-current")
                self.assertEqual(state["prefs"]["ai_model"], "AG:gemini-current")
                with container:
                    await callback(or_btn)()
                selector.set_value("google/gemini-current")
                with container:
                    change(SimpleNamespace(args="google/gemini-current"))

                # Refresh removes a discontinued model, rather than preserving
                # it from prefs/translator_config.json.
                model_lists["openrouter"] = ("vendor/new",)
                refresh = next(e for e in container.descendants()
                               if e.tag == "button" and any(
                                   isinstance(c, Html) and "Modelleri Yenile" in c.content
                                   for c in e.default_slot.children))
                with container:
                    await callback(refresh)()
                self.assertEqual(selector.options, ["vendor/new"])
                self.assertEqual(state["prefs"]["ai_model"], "vendor/new")

                failed.add("antigravity")
                with container:
                    await callback(ag_btn)()  # Cached AG data may still be fresh.
                    await callback(or_btn)()
                    await callback(ag_btn)()
                    await callback(refresh)()  # Force a failed AG refresh.
                self.assertEqual(selector.options, [])
                self.assertIsNone(selector.value)
                self.assertEqual(state["prefs"]["ai_model"], "")
                self.assertIn("proxy çevrimdışı", next(
                    e.text for e in container.descendants() if hasattr(e, "text") and
                    isinstance(e.text, str) and "proxy çevrimdışı" in e.text))
                # Failure invalidates the cache; a later provider click retries
                # immediately instead of preserving an empty 120-second snapshot.
                failed.remove("antigravity")
                with container:
                    await callback(or_btn)()
                    await callback(ag_btn)()
                self.assertEqual(selector.options, list(model_lists["antigravity"]))
                self.assertEqual(selector.value, "AG:gemini-current")

        try:
            asyncio.run(scenario())
        finally:
            state["prefs"], state["glossary"] = old_prefs, old_glossary

    def test_delayed_ag_chip_cannot_override_a_newer_openrouter_click(self):
        from nicegui import ui
        from nicegui.elements.html import Html
        from nicegui.elements.select import Select
        from pages import translate
        from pages.helpers import state

        container = ui.element("div")
        previous = state["prefs"], state["glossary"]
        state["prefs"] = {"ai_model": "vendor/live", "ai_provider": "openrouter"}
        state["glossary"] = {}

        def catalog_for(provider, config, keys):
            return catalog.ModelCatalog(provider,
                ("AG:proxy-live",) if provider == "antigravity" else ("vendor/live",),
                "proxy" if provider == "antigravity" else "account")

        async def scenario():
            timers = []
            started, release = asyncio.Event(), asyncio.Event()
            delay_ag = False

            async def fake_to_thread(fn, *args):
                if delay_ag and args and args[0] == "antigravity":
                    started.set()
                    await release.wait()
                return fn(*args)

            with mock.patch.object(translate.ui, "timer", side_effect=lambda *a, **kw: timers.append(a[1])), \
                 mock.patch.object(translate, "fetch_catalog", side_effect=catalog_for), \
                 mock.patch.object(translate, "save_prefs"), \
                 mock.patch("ng_config.save_prefs"), \
                 mock.patch.object(translate.asyncio, "to_thread", side_effect=fake_to_thread):
                with container:
                    translate.build_translate()
                    await next(t for t in timers if t.__name__ == "_load_initial_catalogs")()
                elements = list(container.descendants())
                ag_btn = next(e for e in elements if isinstance(e, Html) and
                              "Yerel proxy · canlı katalog" in e.content)
                or_btn = next(e for e in elements if isinstance(e, Html) and
                              "Ücretsiz / ücretli keyler" in e.content)
                refresh = next(e for e in elements if e.tag == "button" and any(
                    isinstance(c, Html) and "Modelleri Yenile" in c.content
                    for c in e.default_slot.children))

                def click(element):
                    return next(l.handler for l in element._event_listeners.values()
                                if l.type == "click")

                with container:
                    await click(ag_btn)()
                chip = next(e for e in container.descendants() if isinstance(e, Html) and
                            "proxy-live" in e.content and any(
                                l.type == "click" for l in e._event_listeners.values()))
                chip_click = click(chip)
                delay_ag = True
                with container:
                    refresh_task = asyncio.create_task(click(refresh)())
                await started.wait()
                self.assertEqual(state["prefs"]["ai_model"], "")
                with container:
                    await click(or_btn)()
                    chip_task = asyncio.create_task(chip_click(None))
                await asyncio.sleep(0)
                with container:
                    await click(or_btn)()
                release.set()
                await asyncio.gather(chip_task, refresh_task)
                selector = next(e for e in container.descendants() if isinstance(e, Select)
                                and e.options == ["vendor/live"])
                self.assertEqual(selector.value, "vendor/live")
                self.assertEqual(state["prefs"]["ai_provider"], "openrouter")
                self.assertEqual(state["prefs"]["ai_model"], "vendor/live")

        try:
            asyncio.run(scenario())
        finally:
            state["prefs"], state["glossary"] = previous

    def test_saved_ag_key_is_not_rendered_and_status_has_no_extra_probe(self):
        from nicegui import ui
        from nicegui.elements.html import Html
        from nicegui.elements.input import Input
        from pages import translate
        from pages.helpers import state

        previous = state["prefs"], state["glossary"]
        state["prefs"] = {"ai_model": "AG:proxy-live", "ai_provider": "antigravity"}
        state["glossary"] = {}
        secret = "PRIVATE-PROXY-KEY-DO-NOT-RENDER"
        config = {"antigravity_url": "http://localhost:8045",
                  "antigravity_api_key": secret}
        container = ui.element("div")
        timers = []
        async def scenario():
            with mock.patch.object(translate.ui, "timer", side_effect=lambda *a, **kw: timers.append(a[1])), \
                 mock.patch.object(translate, "load_trans_cfg", return_value=config), \
                 mock.patch("ng_config.load_trans_cfg", return_value=config), \
                 mock.patch.object(translate, "save_prefs"):
                with container:
                    translate.build_translate()
            text = ' '.join(
                e.content for e in container.descendants() if isinstance(e, Html)
            ) + ' '.join(
                str(e.value or '') for e in container.descendants() if isinstance(e, Input)
            )
            self.assertNotIn(secret, text)
            self.assertNotIn(secret[:8], text)
            self.assertNotIn(secret[-6:], text)
            self.assertNotIn("_check_ag_status", [t.__name__ for t in timers])
        try:
            asyncio.run(scenario())
        finally:
            state["prefs"], state["glossary"] = previous


if __name__ == "__main__":
    unittest.main()
