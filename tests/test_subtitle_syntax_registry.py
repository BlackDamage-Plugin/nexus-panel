"""The shared syntax manifest is bounded, privacy-filtered and offline-safe."""
import base64
import json

import pytest

import subtitle_syntax_registry as registry
from subtitle_safety import protect_inline


def _isolated_user_root(monkeypatch, tmp_path):
    registry.flush_candidates()
    registry.flush_observations()
    registry.flush_ass_tag_candidates()
    monkeypatch.setenv("NEXUS_USER_DIR", str(tmp_path))
    registry.invalidate_registry_cache()
    return tmp_path


def test_bundled_manifest_is_valid_and_only_declares_supported_dialects():
    manifest = registry.validate_manifest(json.loads(registry._bundled_manifest_path().read_text(encoding="utf-8")))
    assert manifest["registry_version"] >= 1
    assert manifest["rules"]
    assert {dialect for rule in manifest["rules"] for dialect in rule["dialects"]} == {
        "ass", "ssa", "srt", "vtt"
    }


def test_remote_manifest_rejects_regex_and_unbounded_or_plain_text_markers():
    valid = registry.get_registry()
    valid["markers"] = [{"id": "custom.token", "value": "[[TOKEN_NAME]]",
                         "dialects": ["srt"], "regex": ".*"}]
    # Extra remote properties are discarded; only the exact validated marker remains.
    cleaned = registry.validate_manifest(valid)
    assert cleaned["markers"] == [{"id": "custom.token", "value": "[[TOKEN_NAME]]",
                                    "dialects": ["srt"]}]
    for unsafe in ("hello world", "[[private title]]", "[[TOKEN.*]]", "<b>", "%TOKEN%\n"):
        invalid = dict(valid)
        invalid["markers"] = [{"id": "custom.token", "value": unsafe, "dialects": ["srt"]}]
        with pytest.raises(ValueError):
            registry.validate_manifest(invalid)


def test_local_marker_is_used_by_protector_and_is_reversible(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    source = "Hello @@TOKEN_NAME@@ world"
    unknown = protect_inline(source, dialect="srt")
    assert unknown.reason == "unknown code-shaped marker"
    assert unknown.rebuild([]) == source
    assert registry.add_local_marker("@@TOKEN_NAME@@", ["srt"])
    protected = protect_inline(source, dialect="srt")
    assert protected.chunks == ("Hello", "world")
    assert protected.rebuild(["Merhaba", "dünya"]) == "Merhaba @@TOKEN_NAME@@ dünya"
    assert "@@TOKEN_NAME@@" not in registry.registered_markers("ass")
    assert "@@TOKEN_NAME@@" in registry.registered_markers("srt")
    assert registry.remove_local_marker("@@TOKEN_NAME@@")


def test_unknown_code_marker_is_quarantined_and_locally_discovered(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    source = "Keep this @@CLIENT_TOKEN@@ in place"
    protected = protect_inline(source, dialect="vtt")
    assert protected.reason == "unknown code-shaped marker"
    assert protected.rebuild([]) == source
    candidates = registry.local_candidates()
    assert [(item["dialect"], item["value"]) for item in candidates] == [("vtt", "@@CLIENT_TOKEN@@")]
    stored = registry._candidates_path().read_text(encoding="utf-8")
    assert "Keep this" not in stored and "in place" not in stored
    assert "CLIENT_TOKEN" in stored


def test_unknown_ass_tag_roots_are_counted_without_arguments_or_dialogue(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    source = r'{\xblur2\yblur1\jitter(4)\1img(source)}Hello\Nworld'

    protected = protect_inline(source, dialect='ass')

    assert protected.chunks == ('Hello', 'world')
    assert protected.rebuild(['Merhaba', 'dünya']) == (
        r'{\xblur2\yblur1\jitter(4)\1img(source)}Merhaba\Ndünya')
    found = registry.local_ass_tag_candidates()
    assert {item['value'] for item in found} == {'xblur', 'yblur', 'jitter', '1img'}
    assert all(item['count'] == 1 for item in found)
    stored = registry._ass_tag_candidates_path().read_text(encoding='utf-8')
    assert 'Hello' not in stored and 'world' not in stored
    assert 'source' not in stored and 'xblur2' not in stored and 'jitter(4)' not in stored
    exported = json.loads(registry.export_proposal().decode('utf-8'))
    assert {item['value'] for item in exported['unknown_ass_tag_roots_for_review']} == {
        'xblur', 'yblur', 'jitter', '1img'}
    assert 'source' not in json.dumps(exported)

    # Known tags and the standard two-character escape do not enter quarantine.
    registry.clear_ass_tag_candidates()
    protect_inline(r'{\an8\fnArial}Label\Ntail', dialect='ass')
    protect_inline(r'word\Nto next', dialect='ass')
    assert registry.local_ass_tag_candidates() == []


def test_observations_and_export_never_store_subtitle_lines_or_paths(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    private_line = "DO_NOT_STORE this subtitle from Secret.Series.S01E01.srt"
    registry.record_observation("srt", "unrecognized markup syntax")
    registry.record_observation("srt", private_line)
    registry.flush_observations()
    stored = registry._observations_path().read_text(encoding="utf-8")
    exported = registry.export_proposal().decode("utf-8")
    assert private_line not in stored and private_line not in exported
    assert "Secret.Series" not in stored and "Secret.Series" not in exported
    entries = registry.local_observations()
    assert {item["reason"] for item in entries} >= {
        "unrecognized markup syntax", "other_safety_guard"
    }
    assert "subtitle" not in stored.lower()


def test_github_update_is_validated_cached_and_never_uploads_local_findings(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    candidate = registry.get_registry()
    candidate["registry_version"] += 1
    candidate["updated_utc"] = "2026-12-12T00:00:00+00:00"
    candidate["markers"] = [{"id": "shared.token_name", "value": "@@TOKEN_NAME@@",
                              "dialects": ["srt", "vtt"]}]
    body = json.dumps(candidate).encode("utf-8")

    class Response:
        status_code = 200
        content = json.dumps({"encoding": "base64", "content": base64.b64encode(body).decode()}).encode()
        headers = {"ETag": '"manifest-v2"'}

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return json.loads(Response.content.decode("utf-8"))

    requested = {}
    def fake_get(url, **kwargs):
        requested["url"] = url
        requested["kwargs"] = kwargs
        return Response()

    monkeypatch.setattr(registry.requests, "get", fake_get)
    registry.invalidate_registry_cache()
    result = registry.check_for_updates()
    assert result == {"status": "updated", "version": candidate["registry_version"]}
    assert "api.github.com/repos/BlackDamage-Plugin/nexus-panel/contents/data/subtitle_syntax_registry.json" in requested["url"]
    assert "data" not in requested["kwargs"]
    assert "@@TOKEN_NAME@@" in registry.registered_markers("srt")
    srt = protect_inline("Keep @@TOKEN_NAME@@ safe", dialect="srt")
    assert srt.chunks == ("Keep", "safe")
    assert srt.rebuild(["Koru", "aynen tut"]) == "Koru @@TOKEN_NAME@@ aynen tut"
    assert protect_inline("Keep @@TOKEN_NAME@@ safe", dialect="ass").reason == "unknown code-shaped marker"


def test_invalid_remote_update_keeps_last_known_good_manifest(monkeypatch, tmp_path):
    _isolated_user_root(monkeypatch, tmp_path)
    existing = registry.get_registry()
    candidate = dict(existing)
    candidate["registry_version"] = existing["registry_version"] + 1
    candidate["markers"] = [{"id": "bad.regex", "value": "[[TOKEN.*]]", "dialects": ["srt"]}]
    content = base64.b64encode(json.dumps(candidate).encode()).decode()

    class Response:
        status_code = 200
        content = b"{}"
        headers = {}

        @staticmethod
        def raise_for_status():
            return None

        @staticmethod
        def json():
            return {"encoding": "base64", "content": content}

    monkeypatch.setattr(registry.requests, "get", lambda *_args, **_kwargs: Response())
    result = registry.check_for_updates()
    assert result["status"] == "rejected"
    assert registry.registry_status()["version"] == existing["registry_version"]
