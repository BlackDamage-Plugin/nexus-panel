import json

import ass_skip_learner as learner_module


def _fresh_learner(monkeypatch, path):
    monkeypatch.setattr(learner_module, "DB_PATH", str(path))
    monkeypatch.setattr(learner_module.AssSkipLearner, "_instance", None)
    monkeypatch.setattr(learner_module, "_learner", None)
    monkeypatch.setattr(learner_module, "LEGACY_LEARNING_ENABLED", False)
    return learner_module.get_learner()


def test_legacy_profile_is_not_loaded_or_used_and_bytes_are_preserved(tmp_path, monkeypatch):
    profile = tmp_path / "_learned_skip_patterns.json"
    original = {
        "version": 1,
        "patterns": [{
            "id": "lp_001", "type": "tag_combo", "tags": ["blur", "pos"],
            "max_text_len": 20, "action": "skip", "example": "private cue text",
        }],
        "text_patterns": [{
            "id": "tp_001", "type": "text_regex", "pattern": ".*",
            "action": "skip",
        }],
    }
    original_bytes = json.dumps(original, ensure_ascii=False).encode("utf-8")
    profile.write_bytes(original_bytes)
    learner = _fresh_learner(monkeypatch, profile)

    # Even a universal legacy regex cannot make ordinary dialogue disappear.
    assert learner.check(r"{\\blur2\\pos(1,2)}Hello, world!", "Hello, world!") == (None, "")
    assert learner.stats()["legacy_learning_enabled"] is False
    assert learner.stats()["legacy_profile_quarantined"] is True
    assert learner.list_patterns() == []
    assert profile.read_bytes() == original_bytes


def test_legacy_learning_and_force_save_cannot_overwrite_profile(tmp_path, monkeypatch):
    profile = tmp_path / "_learned_skip_patterns.json"
    original_bytes = b'{"version":1,"patterns":[{"example":"preserve me"}]}'
    profile.write_bytes(original_bytes)
    learner = _fresh_learner(monkeypatch, profile)

    assert learner.learn(r"{\\blur2}AB", "AB", action="skip") is None
    assert learner.learn_text_pattern(".*", action="skip") is None
    learner_module.auto_learn_from_classifier_result(
        r"{\\pos(9999,9999)}A", "A", "skip", "offscreen_pos(9999,9999)"
    )
    learner.save(force=True)
    learner_module.pipeline_end_save()

    assert profile.read_bytes() == original_bytes


def test_disabled_learner_does_not_create_profile(tmp_path, monkeypatch):
    profile = tmp_path / "_learned_skip_patterns.json"
    learner = _fresh_learner(monkeypatch, profile)

    learner_module.auto_learn_from_classifier_result("cue", "cue", "skip", "test")
    assert learner.learn("cue", "cue", action="skip") is None
    learner_module.pipeline_end_save()

    assert not profile.exists()
    assert learner.check("dialogue", "dialogue") == (None, "")
