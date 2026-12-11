"""MKV-source failure diagnostics: offline, synthetic data only."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
from unittest import mock

import pytest

import nexus_diagnostics as journal
import subtitle_tracks as tracks


@pytest.mark.parametrize("outcome,reason", [
    (FileNotFoundError("PRIVATE-VIDEO-PATH"), "ffprobe_missing"),
    (subprocess.TimeoutExpired(["PRIVATE-VIDEO-PATH"], 30), "ffprobe_timeout"),
    (OSError("PRIVATE-VIDEO-PATH"), "ffprobe_failed"),
    (subprocess.CompletedProcess([], 1, "", "PRIVATE-VIDEO-PATH"), "ffprobe_failed"),
    (subprocess.CompletedProcess([], 0, "not-json PRIVATE-VIDEO-PATH", ""), "ffprobe_invalid"),
])
def test_probe_distinguishes_tool_failures_without_leaking_stderr(outcome, reason):
    with mock.patch.object(tracks, "_run", side_effect=outcome if isinstance(outcome, Exception)
                           else None, return_value=None if isinstance(outcome, Exception) else outcome):
        with pytest.raises(tracks.TrackSourceError) as failure:
            tracks.probe_tracks("PRIVATE-VIDEO-PATH.mkv", ffprobe="/fake/ffprobe")
    assert failure.value.reason == reason
    assert str(failure.value) == reason
    assert "PRIVATE-VIDEO-PATH" not in str(failure.value)
    assert reason in journal.FAILURE_REASONS


@pytest.mark.parametrize("candidates,reason", [
    ([], "no_subtitle_streams"),
    ([tracks.SubtitleTrack(index=2, language="eng", codec="pgs", is_image=True)], "bitmap_only"),
    ([tracks.SubtitleTrack(index=2, language="deu", codec="ass")], "no_supported_text"),
    ([tracks.SubtitleTrack(index=2, language="und", codec="ass")], "untagged_source"),
])
def test_missing_or_untagged_source_is_not_guessed_or_sent(tmp_path, candidates, reason):
    with mock.patch.object(tracks, "probe_tracks", return_value=candidates), \
         mock.patch.object(tracks, "_run") as ffmpeg:
        with pytest.raises(tracks.TrackSourceError, match=reason):
            tracks.extract_all_tracks("sample.mkv", str(tmp_path), ffmpeg="fake", verbose=False)
    ffmpeg.assert_not_called()


@pytest.mark.parametrize("outcome,reason", [
    (FileNotFoundError("PRIVATE-VIDEO-PATH"), "ffmpeg_missing"),
    (subprocess.TimeoutExpired(["PRIVATE-VIDEO-PATH"], 1200), "ffmpeg_timeout"),
    (subprocess.CompletedProcess([], 1, "", "PRIVATE-VIDEO-PATH"), "ffmpeg_failed"),
])
def test_failed_extraction_discards_nonempty_partial_outputs(tmp_path, outcome, reason):
    source = tracks.SubtitleTrack(index=2, language="eng", codec="ass")

    def ffmpeg(cmd, **_kwargs):
        Path(cmd[-1]).write_text("INCOMPLETE PRIVATE-VIDEO-PATH", encoding="utf-8")
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    with mock.patch.object(tracks, "probe_tracks", return_value=[source]), \
         mock.patch.object(tracks, "_run", side_effect=ffmpeg):
        output = io.StringIO()
        with redirect_stdout(output), pytest.raises(tracks.TrackSourceError) as failure:
            tracks.extract_all_tracks("sample.mkv", str(tmp_path), ffmpeg="fake", verbose=True)
    assert failure.value.reason == reason
    assert "PRIVATE-VIDEO-PATH" not in output.getvalue()
    assert not list(tmp_path.glob("*.ass"))
    assert source.extracted_path is None


def test_unwritable_output_is_a_distinct_source_failure(tmp_path):
    destination = tmp_path / "file-not-a-directory"
    destination.write_text("not a folder", encoding="utf-8")
    with mock.patch.object(tracks, "probe_tracks") as probe:
        with pytest.raises(tracks.TrackSourceError, match="output_unwritable"):
            tracks.extract_all_tracks("sample.mkv", str(destination), verbose=False)
    probe.assert_not_called()


def test_mkv_language_metadata_cannot_escape_output_directory(tmp_path):
    # A title may say English while a malicious language tag contains path
    # separators. Never use that untrusted tag as a filename component.
    source = tracks.SubtitleTrack(index=2, language="../../PRIVATE-SUBTITLE", title="English", codec="ass")
    from tests.test_pipeline_safety import HEADER, dialogue

    def extract(cmd, **_kwargs):
        Path(cmd[-1]).write_text(HEADER + dialogue(1, "The girl will be here."), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with mock.patch.object(tracks, "probe_tracks", return_value=[source]), \
         mock.patch.object(tracks, "_run", side_effect=extract):
        usable = tracks.extract_all_tracks("sample.mkv", str(tmp_path), ffmpeg="fake", verbose=False)
    assert tracks.select_best_english(usable) is source
    assert Path(source.extracted_path).parent == tmp_path
    assert Path(source.extracted_path).name == "sample_track2_und.ass"
    assert not (tmp_path.parent / "PRIVATE-SUBTITLE").exists()


def test_empty_ass_from_successful_ffmpeg_is_not_a_translation_source(tmp_path):
    source = tracks.SubtitleTrack(index=1, language="eng", codec="ass")

    def empty_output(cmd, **_kwargs):
        Path(cmd[-1]).write_text("[Events]\nFormat: Text\n", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with mock.patch.object(tracks, "probe_tracks", return_value=[source]), \
         mock.patch.object(tracks, "_run", side_effect=empty_output):
        with pytest.raises(tracks.TrackSourceError, match="no_dialogue"):
            tracks.extract_all_tracks("sample.mkv", str(tmp_path), ffmpeg="fake", verbose=False)


def test_real_ffmpeg_mkv_extraction_and_offline_ass_translation(tmp_path):
    # Optional local integration check: the test suite does not download or
    # bundle FFmpeg; the packaged Windows EXE still needs the user's tools.
    imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
    from settings import load_prefs
    from tests._run_golden import _isolate_side_effects
    from tests.test_pipeline_safety import HEADER, SpyTranslator, dialogue
    import processor.pipeline.main as pipeline

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    source = tmp_path / "synthetic.ass"
    source.write_text(HEADER + dialogue(1, "The boy and the girl will be here."), encoding="utf-8")
    video = tmp_path / "synthetic.mkv"
    subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=size=16x16:rate=1:duration=4",
                    "-i", str(source), "-map", "0:v", "-map", "1:s",
                    "-metadata:s:s:0", "language=eng", "-c:v", "mpeg4",
                    "-c:s", "ass", str(video)],
                   check=True, capture_output=True, timeout=30)
    with mock.patch.object(tracks, "probe_tracks", return_value=[
            tracks.SubtitleTrack(index=1, language="eng", title="English", codec="ass")]):
        extracted = tracks.extract_all_tracks(str(video), str(tmp_path),
                                              ffmpeg=ffmpeg, verbose=False)
    primary = tracks.select_best_english(extracted)
    assert primary and primary.extracted_path
    _isolate_side_effects(pipeline)
    prefs = load_prefs()
    prefs.update({"translate": True, "use_fandom_glossary": False,
                  "qa_rescue_pass": False, "generate_html_report": False,
                  "validate_cps_cpl": False, "check_timing_overlaps": False,
                  "cps_shorten": False, "force_translate": True,
                  "fail_safe_translation": False, "media_title": "", "series_title": ""})
    out = tmp_path / "translated.ass"
    translator = SpyTranslator()
    with redirect_stdout(io.StringIO()):
        result = pipeline.process_and_replace_subtitle(
            primary.extracted_path, prefs, translator=translator, output_path=str(out))
    assert result["success"] is True and result["translated"] == 1
    assert translator.calls == [["The boy and the girl will be here."]]
    assert out.is_file()


def test_synthetic_mkv_reaches_selected_ag_route_without_live_provider(tmp_path, monkeypatch):
    imageio_ffmpeg = pytest.importorskip("imageio_ffmpeg")
    monkeypatch.setenv("NEXUS_USER_DIR", str(tmp_path))
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "Sadece Çeviri"))
    import manual_translator as manual
    import media_identifier
    import model_catalog
    import provider_guard
    from tests.test_pipeline_safety import HEADER, dialogue
    from tests.test_provider_guard import Reply
    from translator_pkg import subtitle_translator as module

    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    source = tmp_path / "synthetic.ass"
    source.write_text(HEADER + dialogue(1, "The boy and the girl will be here."), encoding="utf-8")
    video = tmp_path / "synthetic.mkv"
    subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=size=16x16:rate=1:duration=4",
                    "-i", str(source), "-map", "0:v", "-map", "1:s",
                    "-metadata:s:s:0", "language=eng", "-c:v", "mpeg4",
                    "-c:s", "ass", str(video)],
                   check=True, capture_output=True, timeout=30)
    config = {"antigravity_url": "http://localhost:8045/v1/chat/completions",
              "max_retries": 1, "batch_delay_seconds": 0}
    (tmp_path / "translator_config.json").write_text(json.dumps(config), encoding="utf-8")
    prefs = manual.load_prefs()
    prefs.update({"ai_model": "AG:synthetic", "ai_provider": "antigravity",
                  "translate": True, "simple_mode": False, "sub_format": "ASS",
                  "per_file_delay": 0, "use_fandom_glossary": False,
                  "use_song_lyrics_pass": False, "rescue_pass": False,
                  "qa_rescue_pass": False, "cps_shorten": False,
                  "generate_html_report": False, "validate_cps_cpl": False,
                  "check_timing_overlaps": False, "fail_safe_translation": False,
                  "use_episode_context": False, "force_translate": True})
    with mock.patch.object(manual, "load_translator_config", return_value=config), \
         mock.patch.object(model_catalog, "verify_choice"), \
         mock.patch.object(media_identifier, "identify_from_file", return_value=None), \
         mock.patch.object(tracks, "probe_tracks", return_value=[
             tracks.SubtitleTrack(index=1, language="eng", title="English", codec="ass")]), \
         mock.patch.object(manual, "_ffmpeg", return_value=ffmpeg), \
         mock.patch.object(manual, "_play_tone"), \
         mock.patch.object(manual.time, "sleep"), \
         mock.patch.object(module, "_HTTPX_AVAILABLE", False), \
         mock.patch.object(module.requests, "post",
                           return_value=Reply(200, content="Çocuk ve kız burada olacak.")) as post, \
         mock.patch("builtins.input", side_effect=EOFError), \
         mock.patch.object(provider_guard, "_blocked", {}), \
         mock.patch.object(provider_guard, "_no_content", set()), \
         redirect_stdout(io.StringIO()):
        code = manual.scan_and_process_directory(str(video), prefs, auto_scan_mode=True)
    assert code == 0
    post.assert_called_once()
    assert (tmp_path / "Çevrilenler" / "synthetic_track1_eng.tr.ass").is_file()
    assert (tmp_path / "synthetic.tr.ass").is_file()


def test_worker_records_only_a_safe_mkv_reason_and_skips_translation(tmp_path, monkeypatch):
    ui_dir = Path(__file__).resolve().parents[1] / "Sadece Çeviri"
    monkeypatch.syspath_prepend(str(ui_dir))
    import manual_translator as manual
    import media_identifier
    import model_catalog

    video = tmp_path / "PRIVATE-VIDEO-PATH.mkv"
    video.write_bytes(b"synthetic container: the probe is mocked")
    prefs = manual.load_prefs()
    prefs.update({"translate": True, "simple_mode": False, "ai_model": "AG:synthetic",
                  "ai_provider": "antigravity", "sub_format": "ASS", "per_file_delay": 0})
    root = tmp_path / "private-diagnostics"
    recorder = journal.DiagnosticRecorder("manual", root=root)
    try:
        with mock.patch.object(journal, "_active", recorder), \
             mock.patch.object(manual, "load_translator_config", return_value={
                 "antigravity_url": "http://localhost:8045/v1/chat/completions"}), \
             mock.patch.object(model_catalog, "verify_choice"), \
             mock.patch.object(manual, "SubtitleTranslator", return_value=mock.MagicMock()), \
             mock.patch.object(media_identifier, "identify_from_file", return_value=None), \
             mock.patch.object(tracks, "extract_all_tracks",
                               side_effect=tracks.TrackSourceError("ffprobe_missing")), \
             mock.patch.object(manual, "process_and_replace_subtitle") as translate, \
             mock.patch.object(manual, "_play_tone"), \
             mock.patch.object(manual.time, "sleep"), \
             mock.patch("builtins.input", side_effect=EOFError), \
             redirect_stdout(io.StringIO()):
            code = manual.scan_and_process_directory(str(video), prefs, auto_scan_mode=True)
        assert code == 1
        translate.assert_not_called()
        entries = journal.recent_events(root=root)
        assert any(e["event"] == "translation_source_unavailable" and
                   e["reason"] == "ffprobe_missing" for e in entries)
        hint = journal.public_failure_hint(recorder.run_id, root=root)
        assert "ffprobe" in hint
        assert journal.public_page_status_line(hint) == hint
        disk = recorder.path.read_text(encoding="utf-8")
        assert "PRIVATE-VIDEO-PATH" not in disk
        assert "AG:synthetic" not in disk
    finally:
        recorder.close()


def test_failure_hint_uses_same_run_and_ignores_media_id_warnings(tmp_path):
    recorder = journal.DiagnosticRecorder("manual", root=tmp_path)
    try:
        recorder.record("worker_error", stage="media_id", exc=RuntimeError("PRIVATE-BODY"))
        assert journal.public_failure_hint(recorder.run_id, root=tmp_path) is None
        recorder.record("worker_error", stage="translation", reason="invalid_ass")
        recorder.record("provider_error", stage="media_id", provider="antigravity",
                        exc=TimeoutError("PRIVATE-BODY"))
        hint = journal.public_failure_hint(recorder.run_id, root=tmp_path)
        assert "ASS/SSA olayları" in hint
        assert journal.public_failure_hint("aaaaaaaaaaaa", root=tmp_path) is None
        assert "PRIVATE-BODY" not in hint
    finally:
        recorder.close()


def test_failure_hint_prioritizes_terminal_provider_status_over_generic_error(tmp_path):
    recorder = journal.DiagnosticRecorder("manual", root=tmp_path)
    try:
        recorder.record("provider_http_error", stage="translation", provider="antigravity", status=403)
        recorder.record("worker_error", stage="translation", reason="provider_halt")
        hint = journal.public_failure_hint(recorder.run_id, root=tmp_path)
        assert "Sağlayıcı isteği reddetti" in hint
        assert "403" not in hint  # journal retains only the numeric status, no body
        # A later, independent file's source failure must not be relabeled as
        # the older provider error (or as an unrelated MediaID warning).
        recorder.record("worker_error", stage="translation", reason="invalid_ass")
        assert "ASS/SSA olayları" in journal.public_failure_hint(recorder.run_id, root=tmp_path)
    finally:
        recorder.close()


def test_recorder_rejects_unrecognized_reason_and_never_persists_it(tmp_path):
    recorder = journal.DiagnosticRecorder("manual", root=tmp_path)
    try:
        secret = "PRIVATE-TOKEN-AND-PATH"
        recorder.record("worker_error", stage="translation", reason=secret)
        event = journal.recent_events(root=tmp_path, min_level="ERROR")[-1]
        assert "reason" not in event
        assert secret not in recorder.path.read_text(encoding="utf-8")
    finally:
        recorder.close()


def test_edited_journal_reason_cannot_become_user_visible_text(tmp_path):
    directory = journal.logs_dir(tmp_path)
    directory.mkdir()
    attack = "PRIVATE-TOKEN-AND-PATH"
    entry = {"at": "2026-01-01T12:00:00+00:00", "level": "ERROR", "role": "manual",
             "event": "worker_error", "stage": "translation", "run": "a1b2c3d4e5f6",
             "reason": {"leak": attack}, "error_type": [attack]}
    (directory / "nexus-manual-test.jsonl").write_text(json.dumps(entry) + "\n", encoding="utf-8")
    assert journal.public_failure_hint(entry["run"], root=tmp_path) is None
    assert attack not in journal.display_event(entry)
    assert journal.public_page_status_line(f"[NEDEN] {attack}") is None
