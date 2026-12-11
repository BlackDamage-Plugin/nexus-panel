"""Offline regressions for provider denials observed in the supplied HAR/E21 run.

Synthetic responses only; no private HAR, subtitle text, token or account data.
"""
import json
import os
from pathlib import Path
from unittest import mock

import pytest

import provider_guard as guard


class Reply:
    def __init__(self, status=200, content="Merhaba", *, payload=None):
        self.status_code = status
        self.headers = {"Retry-After": "3600"}
        self.text = "PRIVATE-BODY-DO-NOT-LOG"
        self._content = content
        self._payload = payload

    def json(self):
        return (self._payload if self._payload is not None else
                {"choices": [{"message": {"content": self._content}}]})

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.text)


@pytest.fixture(autouse=True)
def fresh_guard(monkeypatch):
    monkeypatch.setattr(guard, "_blocked", {})
    monkeypatch.setattr(guard, "_no_content", set())


@pytest.mark.parametrize("provider", ["antigravity", "google"])
@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 429])
def test_terminal_status_is_latched_and_diagnostic_is_numeric_only(provider, status):
    with mock.patch.object(guard, "record") as record, \
         mock.patch.object(guard.requests, "post", return_value=Reply(status)) as post:
        with pytest.raises(guard.ProviderStop) as exc:
            guard.provider_post(provider, "http://localhost:8045/v1/chat/completions",
                                stage="media_id", json={"messages": ["PRIVATE-REQUEST"]})
        assert exc.value.status == status and exc.value.provider == provider
        assert guard.blocked_status(provider) == status
        assert "PRIVATE-" not in str(exc.value)
        assert "TOS" not in str(exc.value)  # Gateway guesses aren't a policy verdict.
        with pytest.raises(guard.ProviderStop):
            guard.provider_post(provider, "http://localhost:8045/v1/chat/completions",
                                stage="media_id", json={"messages": ["SECOND-REQUEST"]})
        post.assert_called_once()
        record.assert_called_once_with("provider_http_error", level="ERROR",
                                       provider=provider, stage="media_id", status=status)


@pytest.mark.parametrize("status", [200, 413, 503])
def test_nonterminal_status_does_not_latch(status):
    assert guard.inspect_response("antigravity", Reply(status)).status_code == status
    assert guard.blocked_status("antigravity") is None


def _translator(tmp_path, *, provider="antigravity", delay=0):
    from translator_pkg import subtitle_translator as module
    (tmp_path / "translator_config.json").write_text(json.dumps({
        "antigravity_url": "http://localhost:8045/v1/chat/completions",
        "antigravity_api_key": "PRIVATE-PROXY-KEY",
        "max_retries": 6,
        "use_glossary": True,
    }), encoding="utf-8")
    (tmp_path / "user_preferences.json").write_text(json.dumps({
        "batch_delay_seconds": delay,
    }), encoding="utf-8")
    model = {"antigravity": "AG:demo-chat", "google": "gemini-2.5-flash",
             "openrouter": "vendor/demo-chat"}[provider]
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module, "_HTTPX_AVAILABLE", False), \
         mock.patch.object(module.settings, "load_translation_cache", return_value={}):
        translator = module.SubtitleTranslator(model, simple_mode=False)
    if provider in ("google", "openrouter"):
        manager = mock.Mock()
        manager.keys = ["AIzaSy-test-key" if provider == "google" else "sk-or-test-key"]
        manager.get_next_available_key.return_value = manager.keys[0]
        translator.key_manager = manager
    return translator


@pytest.mark.parametrize("status", [403, 404, 429])
@pytest.mark.parametrize("provider", ["antigravity", "google"])
def test_batch_denial_is_not_retried_or_split_into_single_lines(tmp_path, monkeypatch,
                                                                 status, provider):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path, provider=provider)
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.requests, "post", return_value=Reply(status)) as post, \
         mock.patch.object(module.time, "sleep", side_effect=AssertionError("do not back off 4xx")):
        with pytest.raises(guard.ProviderStop) as exc:
            translator.translate_batch(["Hello, please open the door."])
        assert exc.value.status == status
        post.assert_called_once()
        assert guard.blocked_status(provider) == status


def test_single_line_and_metadata_denial_do_not_retry_or_rotate(tmp_path):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path)
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.requests, "post", return_value=Reply(403)) as post, \
         mock.patch.object(module.time, "sleep", side_effect=AssertionError("do not sleep/retry")):
        with pytest.raises(guard.ProviderStop):
            translator.translate_single_line("Hello, please open the door.")
        with pytest.raises(guard.ProviderStop):
            translator.translate_text("Hello")
        with pytest.raises(guard.ProviderStop):
            translator.shorten_line("Merhaba dünya", 10)
        post.assert_called_once()


def test_httpx_client_path_is_guarded_too():
    from translator_pkg.subtitle_translator import SubtitleTranslator
    translator = SubtitleTranslator.__new__(SubtitleTranslator)
    translator._provider_route = "antigravity"
    translator.key_manager = None
    translator._http = mock.Mock()
    translator._http.post.return_value = Reply(403)
    with pytest.raises(guard.ProviderStop):
        translator._post("http://localhost:8045/v1/chat/completions")
    with pytest.raises(guard.ProviderStop):
        translator._post("http://localhost:8045/v1/chat/completions")
    translator._http.post.assert_called_once()


def test_ag_preparation_denial_does_not_fallback_to_other_provider(tmp_path):
    import model_catalog as catalog
    from media_id import ai_tools
    from termbase import paths

    (tmp_path / "translator_config.json").write_text(json.dumps({
        "antigravity_url": "http://localhost:8045",
        "antigravity_api_key": "PRIVATE-PROXY-KEY",
        "api_url": "https://openrouter.ai/api/v1/chat/completions",
    }), encoding="utf-8")
    (tmp_path / "user_preferences.json").write_text(json.dumps({
        "ai_model": "AG:demo-chat", "allow_openrouter_preparation": True,
    }), encoding="utf-8")
    (tmp_path / "api_keys.txt").write_text("sk-or-test\n", encoding="utf-8")
    live = catalog.ModelCatalog("antigravity", ("AG:demo-chat",), "proxy")
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(catalog, "fetch_catalog", return_value=live) as get, \
         mock.patch.object(guard.requests, "post", return_value=Reply(403)) as post:
        assert ai_tools._ai_query_direct("Describe a fictional series") is None
        assert paths._call_api_with_keymanager("Translate a term") is None
        assert post.call_count == 1
        get.assert_called_once_with("antigravity", mock.ANY,
                                    str(tmp_path / "api_keys.txt"))


def test_denied_catalog_for_optional_ag_preparation_stops_other_routes(tmp_path):
    import model_catalog as catalog
    from media_id import ai_tools
    from termbase import paths

    (tmp_path / "translator_config.json").write_text(json.dumps({
        "antigravity_url": "http://localhost:8045",
    }), encoding="utf-8")
    (tmp_path / "user_preferences.json").write_text(json.dumps({
        "ai_model": "AG:demo-chat", "allow_openrouter_preparation": True,
    }), encoding="utf-8")
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(catalog.requests, "get", return_value=Reply(403)) as get, \
         mock.patch.object(guard.requests, "post") as post:
        assert ai_tools._ai_query_direct("A prompt") is None
        assert paths._call_api_with_keymanager("A term") is None
        get.assert_called_once()
        post.assert_not_called()
        assert guard.blocked_status("antigravity") == 403


@pytest.mark.parametrize('outcome', ['denial', 'no_content'])
def test_manual_multifile_worker_stops_after_first_provider_halt(tmp_path, monkeypatch,
                                                               outcome):
    import sys
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'Sadece Çeviri'))
    import manual_translator as manual
    import media_identifier
    import model_catalog as catalog
    from tests.test_pipeline_safety import HEADER, dialogue

    first, second = tmp_path / 'first.ass', tmp_path / 'second.ass'
    for file in (first, second):
        file.write_text(HEADER + dialogue(1, 'Please open the front door now.'),
                        encoding='utf-8')
    prefs = {'translate': True, 'clean_sub': False, 'simple_mode': False,
             'sub_format': 'ASS', 'per_file_delay': 15, 'ai_model': 'AG:demo-chat',
             'use_fandom_glossary': False}
    attempted = []

    def first_fails(*, filepath, **_kwargs):
        attempted.append(filepath)
        if outcome == 'denial':
            guard.stop_for_status('antigravity', 403)
        else:
            guard.stop_for_no_content('antigravity')

    with mock.patch.object(manual, 'load_translator_config', return_value={
             'antigravity_url': 'http://localhost:8045'}), \
         mock.patch.object(catalog, 'verify_choice'), \
         mock.patch.object(manual, 'SubtitleTranslator', return_value=mock.MagicMock()), \
         mock.patch.object(manual, 'process_and_replace_subtitle', side_effect=first_fails), \
         mock.patch.object(media_identifier, 'identify_from_file', return_value=None), \
         mock.patch.object(manual, '_play_tone') as tone, \
         mock.patch.object(manual.time, 'sleep') as sleep, \
         mock.patch('builtins.input', side_effect=EOFError), \
         mock.patch.dict(os.environ, {'NEXUS_USER_DIR': str(tmp_path)}):
        code = manual.scan_and_process_directory(
            str(tmp_path), prefs, auto_scan_mode=True,
            _explicit_targets=[str(first), str(second)])
    assert code == 1
    assert attempted == [str(first)]  # second file never sent to any provider
    sleep.assert_called_once_with(1)  # initial UI delay, no inter-file wait
    assert not (tmp_path / 'Çevrilenler' / 'second.tr.ass').exists()
    assert not any(call.args == ('all_done',) for call in tone.call_args_list)


def test_413_split_stops_at_first_child_403_without_sending_sibling(tmp_path):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path)
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.requests, "post",
                           side_effect=[Reply(413), Reply(403)]) as post, \
         mock.patch.object(module.time, "sleep",
                           side_effect=AssertionError("no delay after 403")):
        with pytest.raises(guard.ProviderStop) as error:
            translator.translate_batch([
                "Please open the front door now.",
                "I will wait here until you come back.",
            ])
    assert error.value.status == 403
    assert post.call_count == 2  # parent 413, first child 403; sibling unsent


@pytest.mark.parametrize("provider", ["antigravity", "google", "openrouter"])
@pytest.mark.parametrize("missing", [True, False])
def test_200_without_translation_content_stops_without_retry_or_reasoning_leak(
        tmp_path, capsys, provider, missing):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path, provider=provider)
    if provider == "google":
        part = ({"thought": "PRIVATE-THINKING"} if missing else {"text": "  "})
        payload = {"candidates": [{"content": {"parts": [part]}}],
                   "usage": {"tokens": 5}}
    else:
        message = ({"thinking": "PRIVATE-THINKING"} if missing else
                   {"content": "  ", "thinking": "PRIVATE-THINKING"})
        payload = {"choices": [{"message": message}], "usage": {"tokens": 5}}
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.requests, "post",
                           return_value=Reply(200, payload=payload)) as post, \
         mock.patch.object(module.time, "sleep",
                           side_effect=AssertionError("do not retry a 200 with no content")), \
         mock.patch.object(guard, "record") as record:
        with pytest.raises(guard.ProviderNoContent) as error:
            translator.translate_batch(["Hello, please open the door."])
        assert "HTTP 200" in str(error.value) and "PRIVATE-" not in str(error.value)
        assert guard.blocked_status(provider) is None  # 200 isn't a denial.
        assert guard.provider_halted(provider)
        with pytest.raises(guard.ProviderNoContent):
            translator.translate_single_line("Do not send this second request.")
        post.assert_called_once()
        record.assert_called_once_with("provider_no_content", level="ERROR",
                                       provider=provider, stage="translation", status=200)
    assert "PRIVATE-THINKING" not in capsys.readouterr().out


def test_exception_text_is_not_mistaken_for_numeric_auth_or_server_status(tmp_path):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path, provider='google')
    translator.config['max_retries'] = 1
    source = 'Please open the front door now.'
    with mock.patch.dict(os.environ, {'NEXUS_USER_DIR': str(tmp_path)}), \
         mock.patch.object(module.requests, 'post',
                           side_effect=ValueError('PRIVATE-URL 401 403 503')) as post, \
         mock.patch.object(module.time, 'sleep') as sleep, \
         mock.patch.object(translator, 'translate_single_line', return_value=source):
        assert translator.translate_batch([source]) == [source]
    post.assert_called_once()  # bounded parse error; no status-text-based loop
    sleep.assert_called_once_with(2)
    translator.key_manager.mark_as_exhausted.assert_not_called()


@pytest.mark.parametrize('status', [401, 403, 429])
def test_cli_catalog_probe_never_retries_anonymously_after_saved_key_denial(
        monkeypatch, status):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'Sadece Çeviri'))
    import manual_translator as manual
    import model_catalog as catalog

    with mock.patch.object(catalog, 'fetch_catalog',
                           side_effect=catalog.CatalogError('Safe HTTP error',
                                                            status=status)) as get:
        ok, key, models, got_status, error = manual.probe_ag_catalog_once(
            'http://localhost:8045', 'SAVED-PROXY-KEY')
    assert (ok, key, models, got_status, error) == (
        False, 'SAVED-PROXY-KEY', [], status, 'Safe HTTP error')
    get.assert_called_once()
    assert 'Yeni API Key (boş = vazgeç)' not in Path(manual.__file__).read_text(encoding='utf-8')
    assert get.call_args.args[1]['antigravity_api_key'] == 'SAVED-PROXY-KEY'
    assert get.call_args.args[1]['antigravity_url'].endswith('/v1/chat/completions')


def test_ag_model_catalog_denial_stops_worker_without_a_second_probe(tmp_path):
    import model_catalog as catalog
    config = {'antigravity_url': 'http://localhost:8045/v1/chat/completions'}
    with mock.patch.object(catalog.requests, 'get', return_value=Reply(403)) as get, \
         mock.patch.object(guard, 'record') as record:
        with pytest.raises(guard.ProviderStop) as error:
            catalog.verify_choice('AG:demo-chat', 'antigravity', config,
                                  tmp_path / 'no-key-file.txt')
        assert error.value.status == 403
        with pytest.raises(guard.ProviderStop):
            guard.require_provider('antigravity')
        get.assert_called_once()
        record.assert_called_once_with('provider_http_error', level='ERROR',
                                       provider='antigravity', stage='translation', status=403)


def test_batch_delay_comes_from_writable_user_root_not_bundle(tmp_path):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path, delay=2.5)
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.time, "sleep") as sleep, \
         mock.patch.object(module.requests, "post", return_value=Reply(403)):
        with pytest.raises(guard.ProviderStop):
            translator.translate_batch(["Hello, please open.", "Goodbye, see you soon."])
        sleep.assert_called_once_with(2.5)


@pytest.mark.parametrize('phase', ['song', 'qa'])
def test_optional_pass_denial_aborts_before_publication(tmp_path, monkeypatch, phase):
    import processor.pipeline.main as pipeline
    import ass_qa_checker
    from settings import load_prefs
    from tests._run_golden import _isolate_side_effects
    from tests.test_pipeline_safety import HEADER, dialogue, SpyTranslator

    _isolate_side_effects(pipeline)
    source, target = tmp_path / 'source.ass', tmp_path / 'target.ass'
    source.write_text(HEADER + dialogue(1, 'The boy and the girl will be here.'),
                      encoding='utf-8')
    target.write_bytes(b'PREVIOUS OUTPUT')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'use_fandom_glossary': False, 'use_song_lyrics_pass': phase == 'song',
                  'qa_rescue_pass': phase == 'qa', 'rescue_pass': False,
                  'cps_shorten': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'fail_safe_translation': False, 'media_title': '', 'series_title': ''})
    translator = SpyTranslator()
    translator._provider_route = 'antigravity'
    calls = []

    def denied(*args, **kwargs):
        calls.append(phase)
        guard.inspect_response('antigravity', Reply(403), stage=phase if phase == 'qa' else 'translation')

    if phase == 'song':
        monkeypatch.setattr(pipeline, 'translate_song_lyrics_pass', denied)
    else:
        monkeypatch.setattr(ass_qa_checker, 'run_qa_rescue_pass', denied)
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=translator, output_path=str(target))
    assert calls == [phase] and translator.calls
    assert result['success'] is False and 'HTTP 403' in result['error']
    assert result['reason'] == 'provider_halt'
    assert target.read_bytes() == b'PREVIOUS OUTPUT'
    assert guard.blocked_status('antigravity') == 403


@pytest.mark.parametrize('extension,source_text', [
    ('.ass', None),
    ('.vtt', 'WEBVTT\n\n00:01.000 --> 00:02.000\nThe boy will wait here at the door.\n'),
    ('.srt', '1\n00:00:01,000 --> 00:00:02,000\nThe boy will wait here at the door.\n'),
])
def test_contentless_response_cannot_publish_old_or_partial_file(
        tmp_path, extension, source_text):
    import processor.pipeline.main as pipeline
    from translator_pkg import subtitle_translator as module
    from settings import load_prefs
    from tests._run_golden import _isolate_side_effects
    from tests.test_pipeline_safety import HEADER, dialogue

    _isolate_side_effects(pipeline)
    source = tmp_path / ('source' + extension)
    target = tmp_path / ('target' + extension)
    source.write_text(source_text or HEADER + dialogue(1, 'The boy will wait here at the door.'),
                      encoding='utf-8')
    target.write_bytes(b'PREVIOUS OUTPUT')
    prefs = load_prefs()
    prefs.update({'translate': True, 'force_translate': True,
                  'use_fandom_glossary': False, 'use_song_lyrics_pass': False,
                  'qa_rescue_pass': False, 'rescue_pass': False,
                  'cps_shorten': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'fail_safe_translation': False, 'media_title': '', 'series_title': ''})
    translator = _translator(tmp_path)
    empty = Reply(200, payload={'choices': [{'message': {'thinking': 'PRIVATE-THOUGHT'}}],
                                'usage': {'tokens': 99}})
    with mock.patch.dict(os.environ, {'NEXUS_USER_DIR': str(tmp_path)}), \
         mock.patch.object(module.requests, 'post', return_value=empty) as post, \
         mock.patch.object(module.time, 'sleep',
                           side_effect=AssertionError('do not retry a contentless 200')):
        result = pipeline.process_and_replace_subtitle(
            str(source), prefs, translator=translator, output_path=str(target))
    assert result['success'] is False and 'HTTP 200' in result['error']
    assert result['reason'] == 'provider_halt'
    assert target.read_bytes() == b'PREVIOUS OUTPUT'
    post.assert_called_once()


@pytest.mark.parametrize('extension,source_text', [
    ('.ass', None),
    ('.vtt', 'WEBVTT\n\n00:01.000 --> 00:02.000\nHello, please open the door.\n'),
])
def test_real_pipeline_preserves_previous_output_and_reports_failure(tmp_path,
                                                                        extension, source_text):
    import processor.pipeline.main as pipeline
    from settings import load_prefs
    from tests._run_golden import _isolate_side_effects
    from tests.test_pipeline_safety import HEADER, dialogue, SpyTranslator

    class Denied(SpyTranslator):
        _provider_route = 'antigravity'

        def translate_batch(self, texts, **kwargs):
            self.calls.append(list(texts))
            guard.inspect_response('antigravity', Reply(403))  # upstream denial

    _isolate_side_effects(pipeline)
    source = tmp_path / ('source' + extension)
    target = tmp_path / ('target' + extension)
    source.write_text(source_text or HEADER + dialogue(1, 'Hello, please open the door.'),
                      encoding='utf-8')
    target.write_bytes(b'PREVIOUS OUTPUT')
    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False,
                  'media_title': '', 'series_title': ''})
    translator = Denied()
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=translator, output_path=str(target))
    assert result['success'] is False and 'HTTP 403' in result['error']
    assert target.read_bytes() == b'PREVIOUS OUTPUT'
    assert source.exists() and translator.calls


def test_prep_denial_prevents_pipeline_from_sending_any_subtitle(tmp_path):
    import processor.pipeline.main as pipeline
    from settings import load_prefs
    from tests.test_pipeline_safety import HEADER, dialogue, SpyTranslator

    with pytest.raises(guard.ProviderStop):
        guard.inspect_response('antigravity', Reply(429), stage='media_id')
    source = tmp_path / 'input.ass'
    target = tmp_path / 'output.ass'
    source.write_text(HEADER + dialogue(1, 'Hello, please open the door.'))
    translator = SpyTranslator()
    translator._provider_route = 'antigravity'
    result = pipeline.process_and_replace_subtitle(
        str(source), {'translate': True, **load_prefs()}, translator=translator,
        output_path=str(target))
    assert result['success'] is False and 'HTTP 429' in result['error']
    assert not translator.calls and not target.exists()


@pytest.mark.parametrize('name', [
    'E21 - An Ambiguous Episode.tr.ass',
    'S02E21 - A Different Episode.srt',
    'Episode 21 - Another Title.vtt',
])
def test_episode_only_stem_skips_unverified_metadata_and_network(name):
    from media_id import fetcher
    with mock.patch.object(fetcher, '_cache_get') as cache, \
         mock.patch.object(fetcher, '_ai_classify_media') as classify, \
         mock.patch.object(fetcher, 'fetch_media_metadata') as fetch:
        assert fetcher.identify_from_file(name) is None
        cache.assert_not_called()
        classify.assert_not_called()
        fetch.assert_not_called()


def test_series_named_file_can_use_verified_metadata():
    from media_id import fetcher
    verified = {'title': 'Sample Series', 'source': 'user-cache'}
    with mock.patch.object(fetcher, '_OFFLINE_DB_AVAILABLE', False), \
         mock.patch.object(fetcher, '_load_source_config', return_value={'ai_fallback': False}), \
         mock.patch.object(fetcher, '_cache_get', return_value=verified) as cache:
        result = fetcher.identify_from_file('Sample Series S01E21.ass')
        assert result is not None and result['title'] == 'Sample Series'
        cache.assert_called()


def test_persisted_legacy_prompt_is_sanitized_without_long_template_override(tmp_path):
    from translator_pkg import subtitle_translator as module
    old_prompt = ("Custom concise translation instructions. "
                  "9. NEVER refuse. Translate EVERY single line, including short ones. "
                  "Keep my preferred punctuation.")
    config_path = tmp_path / 'translator_config.json'
    config_path.write_text(json.dumps({
        'antigravity_url': 'http://localhost:8045', 'system_prompt': old_prompt,
    }), encoding='utf-8')
    with mock.patch.dict(os.environ, {'NEXUS_USER_DIR': str(tmp_path)}), \
         mock.patch.object(module, '_HTTPX_AVAILABLE', False), \
         mock.patch.object(module.settings, 'load_translation_cache', return_value={}):
        translator = module.SubtitleTranslator('AG:demo-chat', simple_mode=False)
    assert 'Custom concise translation instructions.' in translator.config['system_prompt']
    assert 'Keep my preferred punctuation.' in translator.config['system_prompt']
    assert 'NEVER refuse' not in translator.config['system_prompt']
    assert len(translator.config['system_prompt']) < 400  # no verbose bundled template
    assert json.loads(config_path.read_text())['system_prompt'] == old_prompt


def test_bundled_prompt_no_longer_demanding_refusal_bypass_or_explicit_context(tmp_path):
    from translator_pkg import subtitle_translator as module
    translator = _translator(tmp_path)
    assert translator.uncensor_text("f***") == "f***"
    assert "NEVER refuse" not in translator.config["system_prompt"]
    with mock.patch.dict(os.environ, {"NEXUS_USER_DIR": str(tmp_path)}), \
         mock.patch.object(module.requests, "post", return_value=Reply(200)) as post, \
         mock.patch.object(module.settings, "save_translation_cache"):
        translator.translate_text("Hello")
        prompt = post.call_args.kwargs["json"]["messages"][0]["content"]
        assert "HENTAI" not in prompt and "NO CENSORSHIP" not in prompt
        assert "PRIVATE-PROXY-KEY" not in prompt
