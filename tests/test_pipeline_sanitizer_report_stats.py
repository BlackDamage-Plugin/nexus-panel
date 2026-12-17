"""Sanitizer-V2: rapor ↔ flight_log istatistik tutarlılığı (offline, tek dosya)."""

import json

from tests._run_golden import _isolate_side_effects
from tests.fake_translator import FakeTranslator


HEADER = """[Script Info]
Title: Sanitizer stats fixture
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,48,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

# İki katmanlı clip grubu (collapse → merged_groups/removed_layers),
# üst üste vektör çizimi (drop → removed_vectors) ve normal bir diyalog.
SOURCE_ROWS = (
    'Dialogue: 0,0:00:01.00,0:00:02.20,Default,,0,0,0,,'
    '{\\an8\\clip(m 0 0 l 100 0 100 100)\\blur2}Time Beyond Time\n'
    'Dialogue: 1,0:00:01.00,0:00:02.20,Default,,0,0,0,,'
    '{\\an8\\clip(m 0 0 l 100 0 100 100)\\blur2}Time Beyond Time\n'
    'Dialogue: 0,0:00:01.50,0:00:02.00,Default,,0,0,0,,'
    '{\\p1}m 0 0 l 200 0 200 100\n'
    'Dialogue: 0,0:00:04.00,0:00:06.00,Default,,0,0,0,,'
    'The boy and the girl will be here.\n'
)


def _run(tmp_path, monkeypatch, capsys):
    import processor.pipeline.main as pipeline
    from settings import load_prefs

    _isolate_side_effects(pipeline)
    source = tmp_path / 'source.ass'
    output = tmp_path / 'output.ass'
    source.write_text(HEADER + SOURCE_ROWS, encoding='utf-8')

    prefs = load_prefs()
    prefs.update({'translate': True, 'use_fandom_glossary': False,
                  'qa_rescue_pass': False, 'generate_html_report': False,
                  'validate_cps_cpl': False, 'check_timing_overlaps': False,
                  'cps_shorten': False, 'force_translate': True,
                  'fail_safe_translation': False,
                  'media_title': '', 'series_title': '',
                  'clean_complex_effects': True})
    result = pipeline.process_and_replace_subtitle(
        str(source), prefs, translator=FakeTranslator(), output_path=str(output))
    assert result['success'] is True, result
    assert output.exists()
    out = capsys.readouterr().out
    return output, out


def _dialogue_texts(path):
    return [
        line.strip().split(',', 9)[9]
        for line in open(path, encoding='utf-8-sig')
        if line.startswith('Dialogue:')
    ]


def test_sanitizer_report_and_flight_stats_match(tmp_path, monkeypatch, capsys):
    """Rapor sanitizer_v2 sayıları flight_log ile birebir aynı olmalı.

    Eski hata: main.py `collapsed_groups/...` anahtarlarıyla çağırıyordu ama
    rapor setter'ı `merged_groups/removed_layers/removed_vectors` bekliyordu —
    değerler **stats'e düşüp raporda 0 kalıyor, flight_log'a yazılıyordu.
    """
    output, out = _run(tmp_path, monkeypatch, capsys)

    # Konsol çıktısı Sanitizer-V2 çalıştığını göstermeli.
    assert '[Sanitizer-V2]' in out

    # Rapor (aynı to_dict şeması report.json'a yazılır).
    from translation_report import get_report
    report = get_report()
    assert report is not None
    stats = report.to_dict()['sanitizer_stats']
    assert stats['merged_groups'] >= 1, stats
    assert stats['removed_layers'] >= 1, stats
    assert stats['removed_vectors'] >= 1, stats

    # Flight log journal klasöründe (çıkış dosyasının yanında) yazılır.
    flight_path = tmp_path / 'Günlük Kayıtları' / 'output.flight_log.json'
    assert flight_path.exists(), 'flight_log.json yazılmadı'
    data = json.loads(flight_path.read_text(encoding='utf-8-sig'))
    stage = next(
        (s for s in data['stages'] if s['stage'] == 'sanitizer_v2'), None)
    assert stage is not None, 'sanitizer_v2 aşaması flight_log yok'
    metrics = stage['records'][-1]['metrics']

    # Rapor ↔ flight eşitliği (temel regression).
    assert stats['merged_groups'] == metrics['collapsed_groups']
    assert stats['removed_layers'] == metrics['dropped_layers']
    assert stats['removed_vectors'] == metrics['dropped_vectors']

    # Vektör-only diyalog çıktı dosyasına sızmamalı.
    texts = _dialogue_texts(output)
    assert texts, 'çıkışta hiç Dialogue satırı yok'
    assert not any('\\p1' in t or 'm 0 0 l 200' in t for t in texts), texts


def test_sanitizer_report_values_are_not_zero_when_flight_has_counts(
        tmp_path, monkeypatch, capsys):
    """Raporda sıfır kalan tek bir sanitizer alanı kalmamalı (eski hata)."""
    _output, _out = _run(tmp_path, monkeypatch, capsys)
    from translation_report import get_report
    stats = get_report().to_dict()['sanitizer_stats']
    for key in ('merged_groups', 'removed_layers', 'removed_vectors'):
        assert int(stats.get(key) or 0) > 0, (key, stats)
