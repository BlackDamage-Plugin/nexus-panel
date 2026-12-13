"""ASS/SSA writer retains unknown source structures byte-for-byte."""

from types import SimpleNamespace

import pytest

from ass_lossless_writer import ASSStructureError, save_ass_keeping_source


@pytest.fixture(autouse=True)
def _isolate_local_ass_tag_telemetry(monkeypatch, tmp_path):
    import subtitle_syntax_registry as registry

    registry.flush_ass_tag_candidates()
    monkeypatch.setenv('NEXUS_USER_DIR', str(tmp_path))
    registry.invalidate_registry_cache()
    yield
    registry.flush_ass_tag_candidates()


def make_event(text, **overrides):
    props = {'text': text, 'start': 1000, 'end': 2000, 'layer': 0,
             'marked': False, 'style': 'Default', 'name': '',
             'marginl': 0, 'marginr': 0, 'marginv': 0, 'effect': '',
             'type': 'Dialogue'}
    props.update(overrides)
    return SimpleNamespace(**props)


ASS_HEADER = '''[Script Info]
; unknown fansub comment: \\pos is documentary text, not a cue
Title: Örnek
ScriptType: v4.00+

[Vendor Extensions]
Opaque-Key: keep-this

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,42

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''


def test_ass_surgical_writer_preserves_noncue_bytes_and_encoding(tmp_path):
    text = r'{\xVendor2027\pos(400,80)}Hello{\i1}world{\i0}\Nagain'
    raw = (ASS_HEADER + f'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,{text}\n'
           'Comment: 0,0:00:02.00,0:00:03.00,Default,,0,0,0,,{no speaker}\n'
           '[After Events]\nAnother unknown block\n').replace('\n', '\r\n')
    data = b'\xef\xbb\xbf' + raw.encode('utf-8')
    source = tmp_path / 'src.ass'
    output = tmp_path / 'out.ass'
    source.write_bytes(data)
    event = make_event(text)
    comment = make_event('{no speaker}', start=2000, end=3000, type='Comment')
    originals = {id(event): event.text, id(comment): comment.text}
    event.text = r'{\xVendor2027\pos(400,80)}Merhaba{\i1}dünya{\i0}\Nyeniden'
    result = save_ass_keeping_source(
        str(source), str(output), [event, comment], originals,
        'utf-8-sig', language='tr')
    expected = data.replace(b'ScriptType: v4.00+\r\n',
                            b'ScriptType: v4.00+\r\nLanguage: tr\r\n').replace(
        text.encode('utf-8'), event.text.encode('utf-8'))
    assert output.read_bytes() == expected
    assert source.read_bytes() == data
    assert result == {'translated_events': 1, 'encoding_upgraded': False}


def test_writer_fails_closed_on_changed_control_or_event_alignment(tmp_path):
    source = tmp_path / 'src.ass'
    target = tmp_path / 'out.ass'
    text = r'{\i1}Hello{\i0} world'
    source.write_text(ASS_HEADER + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,' + text + '\n',
                      encoding='utf-8')
    target.write_bytes(b'PREVIOUS OUTPUT')
    event = make_event(text)
    originals = {id(event): text}
    event.text = r'{\i1}{\i0}Merhaba dünya'
    with pytest.raises(ASSStructureError, match='Unsafe ASS cue'):
        save_ass_keeping_source(str(source), str(target), [event], originals, 'utf-8')
    assert target.read_bytes() == b'PREVIOUS OUTPUT'
    with pytest.raises(ASSStructureError, match='Event count mismatch'):
        save_ass_keeping_source(str(source), str(target), [], originals, 'utf-8')
    assert target.read_bytes() == b'PREVIOUS OUTPUT'


def test_writer_rejects_parser_normalization_before_translation(tmp_path):
    source = tmp_path / 'src.ass'
    output = tmp_path / 'out.ass'
    raw_text = 'It\u00a0is fine.'
    source.write_text(ASS_HEADER + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,'
                      + raw_text + '\n', encoding='utf-8')
    event = make_event('It is fine.')  # a parser normalized the NBSP
    with pytest.raises(ASSStructureError, match='Source cue differs'):
        save_ass_keeping_source(str(source), str(output), [event], {id(event): event.text},
                                'utf-8', dry_run=True)
    assert not output.exists()


def test_writer_updates_only_explicit_time_offset_and_rejects_style_rewrite(tmp_path):
    source = tmp_path / 'src.ass'
    output = tmp_path / 'out.ass'
    source.write_text(ASS_HEADER + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n',
                      encoding='utf-8')
    event = make_event('Hello', start=3500, end=4500)
    save_ass_keeping_source(str(source), str(output), [event], {id(event): 'Hello'},
                            'utf-8', time_offset=2.5)
    assert 'Dialogue: 0,0:00:03.50,0:00:04.50,Default,,0,0,0,,Hello\n' in output.read_text()
    previous = output.read_bytes()
    event.style = 'Signs'
    with pytest.raises(ASSStructureError, match='style/actor/effect'):
        save_ass_keeping_source(str(source), str(output), [event], {id(event): 'Hello'},
                                'utf-8', time_offset=2.5)
    assert output.read_bytes() == previous


def test_writer_rejects_nonterminal_text_field_and_font_size_rewrite(tmp_path):
    source = tmp_path / 'src.ass'
    target = tmp_path / 'out.ass'
    source.write_text('[Script Info]\nScriptType: v4.00+\n[Events]\n'
                      'Format: Text, Start, End, Style\nDialogue: Hi,0:00:01.00,0:00:02.00,Default\n')
    ev = make_event('Hi')
    with pytest.raises(ASSStructureError, match='Unsupported/reordered'):
        save_ass_keeping_source(str(source), str(target), [ev], {id(ev): ev.text}, 'utf-8')
    with pytest.raises(ASSStructureError, match='font_size_mode'):
        save_ass_keeping_source(str(source), str(target), [ev], {id(ev): ev.text},
                                'utf-8', style_mode='normalize')
    assert not target.exists()


def test_preflight_detects_reordered_format_and_parser_mismatch(tmp_path):
    from ass_file_reader import build_structured_events_pysubs2

    source = tmp_path / 'bad.ass'
    output = tmp_path / 'out.ass'
    # The vendored pysubs2 reader ignores the Format: order and assumes its
    # canonical 10 fields. The surgical writer must detect this *before* API.
    source.write_text(ASS_HEADER.replace(
        'Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text',
        'Format: Layer, End, Start, Style, Name, MarginL, MarginR, MarginV, Effect, Text')
        + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n', encoding='utf-8')
    reader = build_structured_events_pysubs2(str(source))[0]
    original = {id(ev): ev.text for ev in reader._subs}
    with pytest.raises(ASSStructureError, match='Unsupported/reordered'):
        save_ass_keeping_source(str(source), str(output), reader._subs, original,
                                reader.encoding, dry_run=True)
    assert not output.exists()

    source.write_text(ASS_HEADER + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello \n',
                      encoding='utf-8')
    reader = build_structured_events_pysubs2(str(source))[0]
    with pytest.raises(ASSStructureError, match='Source cue differs'):
        save_ass_keeping_source(str(source), str(output), reader._subs,
                                {id(ev): ev.text for ev in reader._subs},
                                reader.encoding, dry_run=True)
    assert not output.exists()


def test_preflight_signatures_prevent_swapping_identical_lines(tmp_path):
    from ass_file_reader import build_structured_events_pysubs2

    source = tmp_path / 'same-text.ass'
    target = tmp_path / 'out.ass'
    source.write_text(ASS_HEADER +
                      'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n'
                      'Dialogue: 0,0:00:03.00,0:00:04.00,Default,,0,0,0,,Hello\n')
    reader = build_structured_events_pysubs2(str(source))[0]
    subs = reader._subs
    originals = {id(ev): ev.text for ev in subs}
    snapshot = save_ass_keeping_source(str(source), str(target), subs, originals,
                                       reader.encoding, dry_run=True)
    assert not target.exists()
    subs.events.reverse()
    with pytest.raises(ASSStructureError, match='Source event mapping changed'):
        save_ass_keeping_source(str(source), str(target), subs, originals,
                                reader.encoding,
                                source_signatures=snapshot['source_signatures'])
    assert not target.exists()


def test_ssa_marked_and_utf16_bom_survive_source_patching(tmp_path):
    source = tmp_path / 'src.ssa'
    output = tmp_path / 'out.ssa'
    raw = ('[Script Info]\r\nTitle: Örnek\r\nScriptType: v4.00\r\n'
           '[V4 Styles]\r\n; Private extension\r\n'
           '[Events]\r\nFormat: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\r\n'
           'Dialogue: Marked=1,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\u2028world\r\n')
    original = b'\xfe\xff' + raw.encode('utf-16-be')
    source.write_bytes(original)
    ev = make_event('Hello\u2028world', marked=True)
    snapshot = save_ass_keeping_source(str(source), str(output), [ev], {id(ev): ev.text},
                                       'utf-16', dry_run=True)
    assert not output.exists()
    save_ass_keeping_source(str(source), str(output), [ev], {id(ev): ev.text},
                            'utf-16', source_signatures=snapshot['source_signatures'])
    assert output.read_bytes() == original


def test_utf8_sig_decoder_does_not_add_missing_bom(tmp_path):
    source = tmp_path / 'src.ass'
    output = tmp_path / 'out.ass'
    source.write_text(ASS_HEADER + 'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n',
                      encoding='utf-8')
    ev = make_event('Hello')
    save_ass_keeping_source(str(source), str(output), [ev], {id(ev): ev.text},
                            'utf-8-sig')
    assert output.read_bytes() == source.read_bytes()


def test_turkish_cp1254_reader_and_writer_do_not_mojibake(tmp_path):
    from ass_file_reader import build_structured_events_pysubs2

    source = tmp_path / 'source.ass'
    target = tmp_path / 'output.ass'
    original = (ASS_HEADER +
                'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Işık gitti.\n').encode('cp1254')
    source.write_bytes(original)
    reader = build_structured_events_pysubs2(str(source))[0]
    assert reader.encoding == 'cp1254'
    assert reader._subs[0].text == 'Işık gitti.'
    event = reader._subs[0]
    before = {id(event): event.text}
    snapshot = save_ass_keeping_source(str(source), str(target), reader._subs,
                                       before, reader.encoding, dry_run=True)
    event.text = 'Işık geri geldi.'
    save_ass_keeping_source(str(source), str(target), reader._subs, before,
                            reader.encoding,
                            source_signatures=snapshot['source_signatures'])
    assert target.read_bytes() == original.replace(
        'Işık gitti.'.encode('cp1254'), 'Işık geri geldi.'.encode('cp1254'))


def test_writer_does_not_publish_stale_snapshot_over_external_edit(tmp_path):
    source = tmp_path / 'source.ass'
    target = tmp_path / 'output.ass'
    original = (ASS_HEADER +
                'Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Hello\n').encode('utf-8')
    source.write_bytes(original)
    target.write_bytes(b'PREVIOUS OUTPUT')
    event = make_event('Hello')
    originals = {id(event): event.text}
    snapshot = save_ass_keeping_source(
        str(source), str(target), [event], originals, 'utf-8',
        source_bytes=original, dry_run=True,
    )
    event.text = 'Merhaba'
    source.write_bytes(original.replace(b'Hello', b'Editor changed this'))
    with pytest.raises(ASSStructureError, match='Source changed'):
        save_ass_keeping_source(
            str(source), str(target), [event], originals, 'utf-8',
            source_bytes=original, source_signatures=snapshot['source_signatures'],
        )
    assert b'Editor changed this' in source.read_bytes()
    assert target.read_bytes() == b'PREVIOUS OUTPUT'
