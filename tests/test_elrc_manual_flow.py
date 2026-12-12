"""The user-facing folder translation flow must discover and route Enhanced LRC."""

import sys
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "Sadece Çeviri"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))


def test_manual_translate_folder_discovers_elrc_and_keeps_source_extension(tmp_path):
    import manual_translator as manual
    import media_identifier
    import model_catalog

    source = tmp_path / "Song.elrc"
    source.write_text("[00:12.34]<00:12.34>Hello world\n", encoding="utf-8")
    prefs = {
        "translate": True,
        "clean_sub": False,
        "simple_mode": True,
        "sub_format": "ASS",  # Lossless adapter must retain .elrc regardless.
        "ai_model": "AG:elrc-test-model",
        "ai_provider": "antigravity",
        "per_file_delay": 0,
        "use_fandom_glossary": False,
    }
    result = {"success": True, "translated": 1, "skipped": 0, "details": {}}

    with mock.patch.object(manual, "load_translator_config", return_value={
             "antigravity_url": "http://127.0.0.1:8045"}), \
         mock.patch.object(model_catalog, "verify_choice"), \
         mock.patch.object(manual, "SubtitleTranslator", return_value=mock.MagicMock(config={})), \
         mock.patch.object(manual, "process_and_replace_subtitle", return_value=result) as process, \
         mock.patch.object(media_identifier, "identify_from_file", return_value=None), \
         mock.patch.object(manual, "_play_tone"), \
         mock.patch.object(manual.time, "sleep"), \
         mock.patch("builtins.input", return_value=""), \
         mock.patch.dict("os.environ", {"NEXUS_USER_DIR": str(tmp_path)}):
        exit_code = manual.scan_and_process_directory(
            str(tmp_path), prefs, auto_scan_mode=True)

    assert exit_code == 0
    process.assert_called_once()
    kwargs = process.call_args.kwargs
    assert kwargs["filepath"] == str(source)
    assert Path(kwargs["output_path"]).name == "Song.tr.elrc"
    assert Path(kwargs["output_path"]).suffix == ".elrc"
    assert Path(kwargs["output_path"]).parent.name == "Çevrilenler"
