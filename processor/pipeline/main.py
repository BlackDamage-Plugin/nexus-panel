"""
processor/pipeline/main.py
==========================
Ana çeviri pipeline'ı: process_and_replace_subtitle()
Dosya okuma → event filtreleme → batch çeviri → QA → yazma

Bağımlı modüller (processor/ içinden import edilir):
  - dedup, batch, style_detect, song_detect
  - song_translate, karaoke, tag_tools, text_helpers
"""
from subtitle_safety import (protect_inline as _protect_inline,
                             translate_cues as _translate_safe_cues,
                             same_control_spans as _same_control_spans,
                             control_spans as _control_spans,
                             visible_text as _visible_text)
from subtitle_document import (SubtitleDocumentError,
                               DOCUMENT_ADAPTERS as _DOCUMENT_ADAPTERS)
from ass_lossless_writer import save_ass_keeping_source as _save_ass_keeping_source
from provider_guard import ProviderHalt, require_translator
from nexus_diagnostics import record
import re

_SONG_LIST_PREFIX_RE = re.compile(r'^\s*\d+[\.)]\s+')


def _strip_unrequested_song_list_prefix(source_text, translated_text):
    """Remove a provider-added list marker when the source had none."""
    if _SONG_LIST_PREFIX_RE.match(_visible_text(str(source_text or ''))):
        return translated_text
    return _SONG_LIST_PREFIX_RE.sub('', translated_text, count=1)


def _ass_color_to_text(color):
    return '&H%02X%02X%02X%02X' % (color.a, color.b, color.g, color.r)


def _patch_ass_style_outline_bytes(source_bytes, encoding, styles):
    """Patch only Outline/Shadow/color fields in original ASS style rows."""
    text = source_bytes.decode(encoding)
    lines = text.splitlines(keepends=True)
    in_styles = False
    format_fields = None
    style_values = {name.casefold(): value for name, value in styles.items()}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            in_styles = stripped.casefold() in {'[v4+ styles]', '[v4 styles]'}
            format_fields = None
            continue
        if not in_styles:
            continue
        if stripped.casefold().startswith('format:'):
            format_fields = [field.strip().casefold() for field in stripped.split(':', 1)[1].split(',')]
            continue
        if not format_fields or not stripped.casefold().startswith('style:'):
            continue
        prefix, payload = line.split(':', 1)
        ending = '\r\n' if payload.endswith('\r\n') else '\n' if payload.endswith('\n') else ''
        fields = payload.rstrip('\r\n').split(',', len(format_fields) - 1)
        if not fields:
            continue
        value = style_values.get(fields[0].strip().casefold())
        if value is None or len(fields) != len(format_fields):
            continue
        for field_name, field_value in (
            ('outline', str(value['outline'])), ('shadow', str(value['shadow'])),
            ('outlinecolour', _ass_color_to_text(value['outlinecolor'])),
            ('backcolour', _ass_color_to_text(value['backcolor'])),
        ):
            if field_name in format_fields:
                fields[format_fields.index(field_name)] = field_value
        lines[index] = prefix + ':' + ','.join(fields) + ending
    return ''.join(lines).encode(encoding)

# ── Processor alt modüllerini içe al ──────────────────────────────────────
try:
    from processor.imports import *          # tüm try/except importlar
except ImportError:
    pass  # doğrudan çalıştırıldığında sys.path sorunu olabilir

try:
    from processor.tag_tools import (
        extract_tags, restore_tags,
        extract_tags_with_placeholders,
        restore_tags_from_placeholders,
        protect_ass_newlines, restore_ass_newlines,
    )
except ImportError:
    pass

try:
    from processor.batch import (
        collapse_animation_frames,
        broadcast_collapsed_frames,
        create_byte_based_batches,
        _string_similarity,
    )
except ImportError:
    pass

try:
    from processor.style_detect import (
        is_sign_style_name, get_style_suffix_behavior,
        is_song_style_name, SONG_KEYWORDS,
        STYLE_SUFFIX_SKIP, STYLE_SUFFIX_FORCE_TRANSLATE,
        JP_CHARS, DRAWING_PATTERN, BRACKET_PATTERN,
        _COPYRIGHT_SKIP_RE, DELETE_KEYWORDS,
    )
except ImportError:
    pass

try:
    from processor.song_detect import (
        is_likely_song_by_content,
        is_likely_karaoke_syllable_by_content,
        _is_english_song_event, _get_song_type,
        _get_song_cache_path, _load_song_cache,
        _save_song_cache, _make_song_cache_key,
        _EDIT_NOTE_RE_FX,
    )
except ImportError:
    pass

try:
    from processor.song_translate import translate_song_lyrics_pass
except ImportError:
    pass

try:
    from processor.karaoke import (
        _preprocess_collapse_karaoke,
        _collapse_and_translate_karaoke,
    )
except ImportError:
    pass

try:
    from processor.text_helpers import (
        has_censored_content, has_karaoke_tags,
        _is_english_content, is_romaji_text,
        clean_brackets, is_credit_line,
        parse_ass_time, format_ass_time,
        convert_srt_vtt_to_ass,
    )
except ImportError:
    pass

try:
    from processor.dedup import (
        _get_dedup_key,
        _check_termbase_compliance,
        _build_tb_lookup_from_prefs,
        _DEDUP_TAG_RE, _TB_SKIP_CATS,
    )
except ImportError:
    pass

def process_and_replace_subtitle(filepath, prefs, translator=None, output_path=None, time_offset=0.0):
    print(f"{Fore.CYAN}[*] Altyazı işleniyor...{Style.RESET_ALL}")
    output_path = output_path or filepath
    _flight = None
    _flight_seen_stages = set()
    _flight_batch_indexes = {}
    _flight_phase = ['main_translation']
    _flight_retry_attempt = [0]
    try:
        from processor.pipeline_flight_recorder import PipelineFlightRecorder as _PipelineFlightRecorder
        _flight_prefs = prefs if isinstance(prefs, dict) else {}
        _flight = _PipelineFlightRecorder(
            filepath, output_path,
            model=str(_flight_prefs.get('ai_model', '') or (getattr(translator, 'model', '') if translator else '') or ''),
            provider=str(_flight_prefs.get('ai_provider', _flight_prefs.get('provider', '')) or ''),
        )
    except Exception:
        _flight = None

    def _flight_stage(stage, status, summary, *, metrics=None, duration_ms=None):
        if _flight is None:
            return
        try:
            _flight.record_stage(stage, status, summary, metrics=metrics, duration_ms=duration_ms)
            _flight_seen_stages.add(stage)
        except Exception:
            pass

    def _flight_line(stage, line_index, style, reason, outcome, *, before='', after=''):
        if _flight is None:
            return
        try:
            _flight.record_line_event(
                stage, line_index, style, reason, outcome,
                before_snippet=before, after_snippet=after,
            )
        except Exception:
            pass

    def _flight_call(phase, lines, invoke, retry_attempt=0):
        if _flight is None:
            return invoke()
        try:
            line_count = len(lines)
        except Exception:
            line_count = 1
        batch_index = _flight_batch_indexes.get(phase, 0)
        _flight_batch_indexes[phase] = batch_index + 1
        started = __import__('time').perf_counter()
        status, error = 'ok', ''
        try:
            result = invoke()
            try:
                raw_status = getattr(translator, 'last_status_code', None) or getattr(translator, 'status_code', None)
                if raw_status and str(raw_status).isdigit() and int(raw_status) >= 400:
                    status = f'HTTP {int(raw_status)}'
                elif raw_status and str(raw_status).upper() in {'READTIMEOUT', 'TIMEOUT'}:
                    status = str(raw_status)
            except Exception:
                pass
            return result
        except Exception as exc:
            response = getattr(exc, 'response', None)
            code = getattr(response, 'status_code', None) if response is not None else None
            status = f'HTTP {code}' if code else type(exc).__name__
            error = f'{type(exc).__name__}: {exc}'
            raise
        finally:
            try:
                _flight.record_ai_call(
                    phase, batch_index, line_count,
                    (__import__('time').perf_counter() - started) * 1000.0,
                    status, model=getattr(translator, 'model_name', '') or getattr(translator, 'model', '') or '',
                    error=error, retry_attempt=max(retry_attempt, _flight_retry_attempt[0]),
                    prompt_tokens=getattr(translator, 'last_prompt_tokens', 0) or 0,
                )
            except Exception:
                pass

    def _flight_translate_batch(lines, retry_attempt=0, phase='main_translation'):
        return _flight_call(phase, lines, lambda: translator.translate_batch(lines), retry_attempt)

    def _flight_translate_single_line(text, *, retries=3):
        return _flight_call('rescue', [text], lambda: translator.translate_single_line(text, retries=retries))

    def _flight_complete_stages():
        if _flight is None:
            return
        try:
            from processor.pipeline_flight_recorder import STAGE_ORDER as _FLIGHT_STAGE_ORDER
            for _stage_name in _FLIGHT_STAGE_ORDER:
                if _stage_name not in _flight_seen_stages:
                    _flight_stage(_stage_name, 'skipped', 'Bu işlem yolunda aşama çalıştırılmadı.')
        except Exception:
            pass

    def _flight_finish(success, final_stats=None):
        if _flight is None:
            return
        try:
            _flight_complete_stages()
            _flight.finalize(success, final_stats=final_stats or {})
            _flight.save_bundle(output_path or filepath)
        except Exception:
            pass
    def _flight_return(result):
        try:
            if not result.get('success') and result.get('error') and _flight is not None:
                _flight.record_error('pipeline', result.get('error'))
            _flight_finish(bool(result.get('success')), {
                key: value for key, value in result.items() if key != 'error'
            })
        except Exception:
            pass
        return result

    _flight_stage(
        'media_id',
        'ok' if (isinstance(prefs, dict) and (prefs.get('media_title') or prefs.get('series_title'))) else 'skipped',
        'Medya kimliği mevcut.' if (isinstance(prefs, dict) and (prefs.get('media_title') or prefs.get('series_title'))) else 'Medya kimliği sağlanmadı.',
    )
    # [ANTI-SPAM] Her yeni dosya için kredi ve skip log state'ini sıfırla
    process_and_replace_subtitle._credit_seen = set()
    process_and_replace_subtitle._credit_counts = {}
    process_and_replace_subtitle._skip_seen = set()
    process_and_replace_subtitle._banner_seen = set()  # [Fix Asama 3] Her dosyada sifirla
    # Satır bölme eşiği — GUI/Settings "Max Satır Uzunluğu" ile senkron
    # (eski davranış: sabit 65; varsayılan da 65 — GUI'de görünen = kodun kullandığı)
    try:
        _split_max_len = int(prefs.get('max_line_length', 65) or 65)
    except Exception:
        _split_max_len = 65
    # ── Kalite Raporu Başlat ────────────────────────────────────────
    from translation_report import start_report, get_report
    _report = start_report(filepath)
    _report_start_time = __import__("time").time()
    
    if not output_path:
        output_path = filepath
    
    try:
        _input_ext = os.path.splitext(filepath)[1].lower()
        supported_exts = {'.ass', '.ssa', * _DOCUMENT_ADAPTERS}
        if _input_ext not in supported_exts:
            print("[NEXUS] Desteklenmeyen biçim reddedildi; provider çağrısı yapılmayacak.")
            return _flight_return({'success': False, 'error':
                    f'Unsupported subtitle format {_input_ext or "(no extension)"}; '
                    'input was not sent to the translation API'})
        print(f"[NEXUS] Girdi kabul edildi; biçim rotası={_input_ext}. Kaynak metin loga yazılmaz.")
        if prefs.get('translate', True):
            require_translator(translator)
        # Keep each text subtitle in its source format. Legacy ASS conversion
        # dropped cue metadata/markup, and TTML/SAMI/LRC have distinct structure.
        # Cross-format output needs an explicit lossy conversion workflow.
        if _input_ext in ('.srt', '.vtt', '.sbv', '.sub', '.smi', '.sami',
                          '.lrc', '.elrc', '.ttml', '.dfxp', '.xml'):
            if time_offset:
                return _flight_return({'success': False, 'error':
                        'Lossless text subtitle adapters do not shift timecodes; input untouched'})
            if not prefs.get('translate', True):
                return _flight_return({'success': False, 'error': 'Document adapter requires translation mode'})
            if translator is None:
                translator = SubtitleTranslator(
                    model_name=prefs.get('ai_model', ''),
                    nsfw_enabled=prefs.get('nsfw_mode', False),
                    simple_mode=prefs.get('simple_mode', True),
                )
            _document_adapter = _DOCUMENT_ADAPTERS[_input_ext]
            print("[NEXUS] Belge adaptörü parse/protect aşamasında; zaman ve kontrol span'ları provider dışı kalır.")
            _doc_stats = _document_adapter(
                filepath, output_path, translator,
                require_translation=bool(prefs.get('fail_safe_translation', False)),
            )
            print(f"[NEXUS] Belge rotası tamamlandı: cues={_doc_stats.get('cues', 0)} "
                  f"translated={_doc_stats['translated']} skipped={_doc_stats['skipped']}.")
            _flight_stage('save_output', 'ok', 'Belge adaptörü çıktıyı kaydetti.', metrics={'translated': _doc_stats['translated']})
            return _flight_return({'success': True, 'translated': _doc_stats['translated'],
                    'skipped': _doc_stats['skipped'], 'details': dict(_doc_stats['reasons'])})

        if (os.path.splitext(filepath)[1].lower() in ('.ass', '.ssa') and
                os.path.splitext(output_path)[1].lower() != os.path.splitext(filepath)[1].lower()):
            return _flight_return({'success': False, 'error': 'Lossless translation requires the same ASS/SSA output format'})
        if prefs.get('font_size_mode', 'preserve') != 'preserve':
            return _flight_return({'success': False, 'error':
                    'Lossless subtitle translation requires font_size_mode=preserve; '
                    'changing all style definitions needs an explicit lossy export'})

        # ============================================
        # [pysubs2] FORMAT DETECTION & ASS PARSE
        # ============================================
        # SRT/VTT için ham içerik okuma (format tespiti gerekli)
        content = ""
        encoding_used = "unknown"
        try:
            with open(filepath, 'r', encoding='utf_8_sig') as f:
                content = f.read()
            encoding_used = "utf_8_sig"
        except:
            try:
                with open(filepath, 'r', encoding='utf-16') as f:
                    content = f.read()
                encoding_used = "utf-16"
            except:
                with open(filepath, 'r', encoding='latin-1') as f:
                    content = f.read()
                encoding_used = "latin-1"

        lines = content.splitlines()
        if not any(line.strip().lower() == '[events]' for line in lines):
            return _flight_return({'success': False, 'error': 'No ASS/SSA [Events] section; input untouched'})

        # SRT/VTT Format Kontrolü ve ASS'e Dönüştürme
        is_srt_format = False
        is_vtt_format = False
        if len(lines) > 3:
            for i in range(min(10, len(lines))):
                line_chk = lines[i].strip()
                if '-->' in line_chk and ',' in line_chk:
                    is_srt_format = True; break
                if line_chk.upper().startswith('WEBVTT') or ('-->' in line_chk and '.' in line_chk and ',' not in line_chk):
                    is_vtt_format = True; break

        if is_srt_format or is_vtt_format:
            # Never silently strip inline styling/NOTE/REGION by converting a
            # mislabelled SRT/VTT to ASS. Rename to its actual extension first.
            return _flight_return({'success': False, 'error':
                    'Input contains SRT/WebVTT but has a different extension; correct it first'})

        # ============================================
        # [pysubs2] DOSYA PARSE — split(',', 9) KALDIRILDI
        # ============================================
        font_size_mode   = prefs.get('font_size_mode', 'preserve')
        custom_font_size = prefs.get('custom_font_size', 80)

        try:
            from ass_file_reader import build_structured_events_pysubs2
            (
                _ass_reader,
                _raw_lines,
                header,
                styles,
                events,
                _pysubs2_parts_list,
                idx_style,
                idx_name,
                idx_text,
                format_line_string,
                encoding_used,
            ) = build_structured_events_pysubs2(
                filepath, font_size_mode, custom_font_size,
                repair_mojibake=False,
            )
            _using_pysubs2 = True

            # Do not collapse karaoke here. That operation removes timing
            # tags, changes styles/types and merges event spans BEFORE source
            # identity is known. Timed syllables are retained verbatim in the
            # lossless translation path, not treated as ordinary dialogue.

            try:
                from ass_file_reader import validate_script_info as _vsinfo
                _si_result = _vsinfo(_ass_reader)
                if _si_result['errors']:
                    print(f"{Fore.RED}   [ScriptInfo] {len(_si_result['errors'])} header hatası "
                          f"(değerler gizli){Style.RESET_ALL}")
                if _si_result['warnings']:
                    print(f"{Fore.YELLOW}   [ScriptInfo] {len(_si_result['warnings'])} header uyarısı "
                          f"(değerler gizli){Style.RESET_ALL}")
                # WrapStyle=2 → auto_split bu dosyada devre dışı bırakılmalı
                _wrap = _si_result['info_snapshot'].get('WrapStyle', '')
                if str(_wrap).strip() == '2':
                    prefs = dict(prefs)           # Mevcut prefs'i bozmadan kopy
                    prefs['_no_auto_split'] = True # pipeline içi sinyal
                    print(f"{Fore.CYAN}   [ScriptInfo] WrapStyle=2: auto_split bypass aktif{Style.RESET_ALL}")
                # PlayRes bilgisini signed events için sakla
                _play_x = int(_si_result['info_snapshot'].get('PlayResX') or 1280)
                _play_y = int(_si_result['info_snapshot'].get('PlayResY') or 720)
            except Exception as _sie:
                _play_x, _play_y = 1280, 720   # Varsayilan
            # ────────────────────────────────────────────────────────────────

        except Exception as _pe:
            # Comma splitting cannot prove field/style/timing preservation.
            # Fail closed without copying input-derived details into stdout.
            record("worker_error", stage="translation", exc=_pe)
            return _flight_return({'success': False, 'error': 'ASS/SSA parse failed; input untouched'})

        # ── [AŞAMA 2: ASS EFFECT SANITIZER V2 — ÇEVİRİDEN HEMEN ÖNCE] ──────
        # Karmaşık \iclip/\clip katmanlarını, kare-kare animasyonları ve
        # çevrilemeyen TÜM \p1..\p99 / \pbo vektör çizimlerini çeviriden
        # önce tek temiz satıra indirger (normal diyaloglara dokunmaz).
        _sanitized_ass_bytes = None
        if prefs.get('clean_complex_effects', False):
            try:
                from processor.ass_effect_sanitizer import (
                    AssEventInput as _SanEventInput,
                    sanitize_ass_events as _sanitize_ass_events,
                )
                import copy as _san_copy
                _VEC_SWEEP_RE = re.compile(r'\\(?:p[1-9]\d*|pbo)', re.IGNORECASE)
                _all_sub_events = list(_ass_reader._subs)
                _dlg_indices = [
                    i for i, ev in enumerate(_all_sub_events)
                    if getattr(ev, 'type', 'Dialogue') == 'Dialogue'
                ]
                if _dlg_indices:
                    _san_inputs = [
                        _SanEventInput(
                            index=pos,
                            layer=int(getattr(_all_sub_events[i], 'layer', 0) or 0),
                            start_ms=int(getattr(_all_sub_events[i], 'start', 0) or 0),
                            end_ms=int(getattr(_all_sub_events[i], 'end', 0) or 0),
                            style=str(getattr(_all_sub_events[i], 'style', 'Default') or 'Default'),
                            text=str(getattr(_all_sub_events[i], 'text', '') or ''),
                            actor=str(getattr(_all_sub_events[i], 'name', '') or ''),
                            effect=str(getattr(_all_sub_events[i], 'effect', '') or ''),
                        )
                        for pos, i in enumerate(_dlg_indices)
                    ]
                    _romaji_block_active = bool(
                        prefs.get('romaji_block', True)
                        and prefs.get('skip_romaji_mode', True)
                        and not prefs.get('ignore_song_style_for_romaji', False)
                    )
                    _san_res = _sanitize_ass_events(
                        _san_inputs,
                        enabled=True,
                        drop_overlapping_vectors=True,
                        drop_standalone_vectors=True,
                        drop_romaji_styles=_romaji_block_active,
                        preserve_romaji_karaoke=(not _romaji_block_active),
                    )
                    _new_events = [
                        ev for ev in _all_sub_events
                        if getattr(ev, 'type', 'Dialogue') != 'Dialogue'
                        and not _VEC_SWEEP_RE.search(getattr(ev, 'text', '') or '')
                    ]
                    _swept_extra_vec = 0
                    for _sev in _san_res.events:
                        if _sev.action.startswith('DROPPED_'):
                            continue
                        if _VEC_SWEEP_RE.search(_sev.text or ''):
                            _swept_extra_vec += 1
                            continue
                        _rep_pos = _sev.source_indices[0] if _sev.source_indices else 0
                        _rep_ev = _san_copy.copy(_all_sub_events[_dlg_indices[_rep_pos]])
                        _rep_ev.start = int(_sev.start_ms)
                        _rep_ev.end = int(_sev.end_ms)
                        _rep_ev.style = _sev.style
                        _rep_ev.text = _sev.text
                        _new_events.append(_rep_ev)
                    _new_events.sort(key=lambda e: (int(getattr(e, 'start', 0)), int(getattr(e, 'end', 0))))
                    _before_cnt = len(_all_sub_events)
                    _ass_reader._subs.events = _new_events
                    from ass_file_reader import pysubs2_event_to_parts as _ev_to_parts
                    _pysubs2_parts_list = []
                    for _ev_n in _ass_reader._subs:
                        _p_n = _ev_to_parts(_ev_n)
                        _pysubs2_parts_list.append({
                            'parts': _p_n,
                            'line': _ev_n.type + ": " + ",".join(_p_n),
                            'is_comment_event': (_ev_n.type == 'Comment'),
                            '_ev': _ev_n,
                        })
                    _ext_fmt = 'ssa' if os.path.splitext(filepath)[1].lower() == '.ssa' else 'ass'
                    _sanitized_ass_bytes = _ass_reader._subs.to_string(_ext_fmt).encode('utf-8-sig')
                    encoding_used = 'utf-8-sig'
                    _total_vec_dropped = _san_res.dropped_vectors + _swept_extra_vec
                    if _san_res.dropped_layers or _total_vec_dropped or _san_res.collapsed_groups:
                        print(
                            f"{Fore.CYAN}   [Sanitizer-V2] {_before_cnt} -> {len(_new_events)} temiz satır "
                            f"({_san_res.collapsed_groups} grup birleşti, {_san_res.dropped_layers} katman + "
                            f"{_total_vec_dropped} vektör silindi){Style.RESET_ALL}"
                        )
                    if _flight is not None:
                        _flight_seen_stages.add('sanitizer_v2')
                        _flight.record_stage('sanitizer_v2', 'ok', f"{_before_cnt} -> {len(_new_events)} temiz satır", metrics={
                            'before_events': _before_cnt,
                            'after_events': len(_new_events),
                            'collapsed_groups': _san_res.collapsed_groups,
                            'dropped_layers': _san_res.dropped_layers,
                            'dropped_vectors': _total_vec_dropped,
                        })
                    _rpt_san = get_report()
                    if _rpt_san and hasattr(_rpt_san, 'set_sanitizer_stats'):
                        # Anahtar adları rapor şemasıyla (merged_groups /
                        # removed_layers / removed_vectors) birebir aynı
                        # olmalı — eski adlar **stats'e düşüp raporda sıfır
                        # kalıyor, flight_log'a yazılıyordu (tutarsızlık).
                        _rpt_san.set_sanitizer_stats(
                            merged_groups=_san_res.collapsed_groups,
                            removed_layers=_san_res.dropped_layers,
                            removed_vectors=_total_vec_dropped,
                        )
            except Exception as _san_err:
                print(f"{Fore.YELLOW}   [Sanitizer-V2] Atlandı ({type(_san_err).__name__}){Style.RESET_ALL}")
        # ────────────────────────────────────────────────────────────────────

        # Check the parser against ALL source rows, their order and fixed-format
        # fields before creating a provider or sending any subtitle text. The
        # reader must not silently normalize/repair a cue that we then edit.
        _original_cues = {id(ev): ev.text for ev in _ass_reader._subs}
        with open(filepath, 'rb') as _source_stream:
            _disk_source_bytes = _source_stream.read()
        _ass_source_bytes = _sanitized_ass_bytes if _sanitized_ass_bytes is not None else _disk_source_bytes
        try:
            _preflight = _save_ass_keeping_source(
                filepath, output_path, _ass_reader._subs, _original_cues,
                encoding_used, time_offset=time_offset,
                language=(prefs.get('target_language_code', 'tr')
                          if prefs.get('translate') and prefs.get('write_language_header', True)
                          else None),
                style_mode=font_size_mode, source_bytes=_ass_source_bytes,
                dry_run=True,
            )
            _source_signatures = _preflight['source_signatures']
            print("[NEXUS] ASS/SSA kaynak-event preflight geçti; format alanları ve zamanlar sabit.")
            _outline_applied = False
            _outline_applied_names = []
            _outline_values = None
            if prefs.get('clean_complex_effects', False):
                try:
                    from processor.ass_effect_sanitizer import (
                        AssEventInput as _SanitizerInput,
                        sanitize_ass_events as _sanitize_v2,
                        find_styles_needing_outline as _find_outline_styles,
                    )
                    _style_map = _ass_reader._subs.styles
                    _outline_by_name = {name: style.outline for name, style in _style_map.items()}
                    _outline_events = _san_res.events if '_san_res' in locals() and _san_res is not None else _sanitize_v2([
                        _SanitizerInput(
                            index=_idx, layer=int(getattr(_ev, 'layer', 0) or 0),
                            start_ms=int(_ev.start), end_ms=int(_ev.end),
                            style=str(_ev.style or ''), text=str(_ev.text or ''),
                            actor=str(getattr(_ev, 'name', '') or ''),
                            effect=str(getattr(_ev, 'effect', '') or ''),
                        )
                        for _idx, _ev in enumerate(_ass_reader._subs)
                        if getattr(_ev, 'type', 'Dialogue') == 'Dialogue'
                    ]).events
                    _targets = _find_outline_styles(_outline_events, _outline_by_name)
                    if _targets:
                        _main_style_name = next(
                            (candidate for candidate in ('Default', 'Main')
                             if candidate.casefold() in {name.casefold() for name in _style_map}),
                            None,
                        )
                        if _main_style_name is None:
                            _dialogue_counts = {}
                            for _ev in _ass_reader._subs:
                                _style_name = str(getattr(_ev, 'style', '') or '')
                                _style = _style_map.get(_style_name)
                                if (getattr(_ev, 'type', 'Dialogue') == 'Dialogue' and
                                        _style is not None and float(_style.outline) >= 1.5 and
                                        _visible_text(str(_ev.text or '')).strip()):
                                    _dialogue_counts[_style_name] = _dialogue_counts.get(_style_name, 0) + 1
                            if _dialogue_counts:
                                _main_style_name = max(_dialogue_counts, key=_dialogue_counts.get)
                        _main_style = next((style for name, style in _style_map.items()
                                            if _main_style_name and name.casefold() == _main_style_name.casefold()), None)
                        if _main_style is None:
                            _reference_style = next(iter(_style_map.values()), None)
                            if _reference_style is not None:
                                _fallback_black = type(_reference_style.outlinecolor)(0, 0, 0, 0)
                                _outline_values = {
                                    'outline': 3.0, 'shadow': 1.5,
                                    'outlinecolor': _fallback_black,
                                    'backcolor': _fallback_black,
                                }
                            else:
                                _outline_values = None
                        else:
                            _outline_values = {
                                'outline': _main_style.outline, 'shadow': _main_style.shadow,
                                'outlinecolor': _main_style.outlinecolor,
                                'backcolor': _main_style.backcolor,
                            }
                        if _outline_values is not None:
                            _patched_styles = {}
                            _target_lookup = {name.casefold() for name in _targets}
                            for _name, _style in _style_map.items():
                                if _name.casefold() not in _target_lookup:
                                    continue
                                for _field, _value in _outline_values.items():
                                    setattr(_style, _field, _value)
                                _patched_styles[_name] = _outline_values
                            _ass_source_bytes = _patch_ass_style_outline_bytes(
                                _ass_source_bytes, encoding_used, _patched_styles
                            )
                            _outline_applied = bool(_patched_styles)
                            _outline_applied_names = list(_patched_styles)
                            _outline_log = _outline_values['outline']
                            _applied_names = ', '.join(_patched_styles)
                            print(f"[Sanitizer-V2] Okunabilirlik çerçevesi uygulandı: "
                                  f"{_applied_names} (Outline={_outline_log}, "
                                  f"Shadow={_outline_values['shadow']})")
                            # report.json: outline_styles alanı flight_log'daki
                            # outline_fix metrikleriyle tutarlı yazılsın.
                            if _outline_applied:
                                try:
                                    _rpt_outline = get_report()
                                    if _rpt_outline and hasattr(_rpt_outline, 'set_sanitizer_stats'):
                                        _rpt_outline.set_sanitizer_stats(
                                            outline_styles=_outline_applied_names)
                                except Exception:
                                    pass
                except Exception as _outline_error:
                    _flight.record_warning('outline_fix', f'{type(_outline_error).__name__}: {_outline_error}') if _flight else None
                    print(f"[Sanitizer-V2] Outline aktarımı atlandı ({type(_outline_error).__name__}).")
            if 'sanitizer_v2' not in _flight_seen_stages:
                _flight_stage('sanitizer_v2', 'skipped', 'Sanitizer-V2 devre dışı veya çalıştırılamadı.')
            _flight_stage(
                'outline_fix', 'ok' if _outline_applied else 'skipped',
                ('Outline değerleri uygulandı: ' + ', '.join(_outline_applied_names))
                if _outline_applied else 'Düzeltilmesi gereken stil bulunmadı.',
                metrics={
                    'styles': _outline_applied_names,
                    'outline': _outline_values.get('outline') if _outline_values else None,
                    'shadow': _outline_values.get('shadow') if _outline_values else None,
                },
            )
        except Exception as _preflight_error:
            record("worker_error", stage="translation", exc=_preflight_error)
            return _flight_return({'success': False,
                    'error': 'ASS/SSA structure preflight failed; no subtitle text sent'})

        # A lossy split-on-comma fallback is deliberately not used.
        # Translator initialization
        translation_cache = load_translation_cache()
        if prefs['translate']:
            if translator is None:
                model_name  = prefs.get('ai_model', '')
                nsfw_on     = prefs.get('nsfw_mode', False)
                simple_mode = prefs.get('simple_mode', True)
                translator  = SubtitleTranslator(model_name=model_name, nsfw_enabled=nsfw_on, simple_mode=simple_mode)
            force_translate = prefs.get('force_translate', False)
            translator.config['ignore_cache'] = force_translate
            # ── [ÇOK DİLLİ] GUI/tercih dilleri → AI prompt senkronu ────────
            # Seçilen kaynak/hedef dil, prompt'taki {0}/{1} yer tutucularını
            # besler — böylece "German" seçince prompt gerçekten Almanca hedefler.
            # + GUI'deki diğer tercihler de translator.config'e akar (aksi halde
            #   chip'ler/alanlar yalnızca prefs'e yazar, kod okumazdı).
            try:
                from lang_registry import resolve_lang as _rl_lang
                _sl = _rl_lang(prefs.get('source_lang'))
                _tl = _rl_lang(prefs.get('target_lang'))
                if _sl:
                    translator.config['source_lang'] = _sl.en_ad
                if _tl:
                    translator.config['target_lang'] = _tl.en_ad
                # Doğal diyalog chip'i → prompt kuralı
                translator.config['natural_dialogue'] = bool(prefs.get('natural_dialogue', True))
                # "Sadece İngilizce" chip'i → "TRANSLATE ONLY ENGLISH" kuralı
                translator.config['english_only'] = bool(prefs.get('only_english', True))
                # "Yetişkin Sözlük" chip'i → NSFW terminoloji kuralları
                translator.config['use_glossary'] = bool(prefs.get('hentai_glossary', True))
                # Batch byte slider'ı → gerçek batch boyutu
                translator.config['max_bytes_per_batch'] = int(prefs.get('max_byte_batch', 1500))
                # FIX64: delay_sn (CLI "Gecikme (0-10 sn)" ayarı) ölüydü —
                # istekler arası bekleme olarak uygula (0 = dokunma)
                try:
                    _dsn = int(prefs.get('delay_sn', 0) or 0)
                    if _dsn > 0:
                        translator.config['delay_between_calls'] = float(_dsn)
                except (TypeError, ValueError):
                    pass
                # API Endpoint: tek mağaza tcfg["api_url"] — settings + datasources alanları
                # onu yazar, load_config apply eder. (Eski api_endpoint sync kaldırıldı:
                # datasources'un yazdığı api_url'i eziyordu.)
            except Exception:
                pass
            if force_translate:
                print(f"{Fore.YELLOW}   [ZORLA ÇEVİR] Cache devre dışı - Her satır yeniden çevrilecek{Style.RESET_ALL}")
                try:
                    from notif_bus import push_notif as _pn
                    _pn('force_translation', 'warning')
                except Exception: pass

            # ── HStream İndirici Modu ─────────────────────────────────────────
            # prefs['hstream_mode'] = True ise translator'da prompt şişmesi önleme:
            # additional_context (deyim taraması), use_glossary (200+ sözlük) ve
            # sliding_window (önceki video bağlamı) devre dışı bırakılır.
            if prefs.get('hstream_mode', False):
                try:
                    translator.set_hstream_mode(True)
                    print(f"{Fore.CYAN}   [HStream] Prompt optimizasyonu aktif — gereksiz bağlam verileri devre dışı{Style.RESET_ALL}")
                except Exception as _hm_err:
                    record("worker_error", level="WARNING", stage="translation", exc=_hm_err)
                    print(f"{Fore.YELLOW}   [HStream] set_hstream_mode hatası ({type(_hm_err).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
            # ─────────────────────────────────────────────────────────────────

        structured_events = []
        total_dialogues   = 0

        # Source rows and parsed events have already been aligned by preflight.
        _event_source = _pysubs2_parts_list

        _mojibake_review_ids = getattr(
            _ass_reader, 'mojibake_candidate_event_ids', set())
        for _ev_item in _event_source:
            parts    = _ev_item['parts']
            line     = _ev_item['line']
            _event_obj = _ev_item.get('_ev')
            if _event_obj is not None and id(_event_obj) in _mojibake_review_ids:
                # Keep the exact source text in the document. An automatic
                # mojibake repair can change user content, so only this cue is
                # skipped for human review; other lossless cues may proceed.
                structured_events.append({
                    'line': line, 'parts': parts,
                    'text': parts[9] if len(parts) > 9 else '',
                    'type': 'dialogue', 'skip_translation': True,
                    'reason': 'mojibake_review_required',
                    '_pysubs2_ev': _event_obj,
                })
                continue
            # Comment satirlari — akilli filtre:
            # lead-in / lead-out / efekt Comment'leri gec, ama
            # actor='' ve Ingilizce metin iceren "referans" Comment'leri cevir
            if _ev_item.get('is_comment_event', False):
                _c_ev  = _ev_item.get('_ev')
                _actor = (_c_ev.name if _c_ev else '').strip() if _c_ev else parts[idx_name].strip()
                _eff   = (_c_ev.effect if _c_ev else '').strip() if _c_ev else parts[8].strip() if len(parts) > 8 else ''
                _ctxt  = re.sub(r'\{[^}]*\}', '', parts[9]).replace('\\N',' ').strip() if len(parts) > 9 else ''

                # Kesinlikle atla: actor varsa (lead-in/lead-out/Effector), efekt varsa, koordinat datasi varsa
                _skip_comment = (
                    bool(_actor) or
                    bool(_eff) or
                    bool(re.match(r'^[ml]\s+[-\d]', _ctxt)) or  # vektor/koordinat
                    len(_ctxt) < 3 or
                    not re.search(r'[a-zA-Z]{3,}', _ctxt)       # harf icermiyor → sembol/bos
                )
                if _skip_comment:
                    continue
                # Buraya geldiyse: actor='', efekt yok, Ingilizce metin var → cevrilmeli
                # Dialogue gibi isleme devam et
            if len(parts) < 10: continue

            style_name = parts[idx_style].strip()
            actor_name = parts[idx_name].strip() if idx_name >= 0 else ""
            raw_text   = parts[9].strip()

            # ── [ERKEN ÇIKIŞ — BLOK 0] High Layer + CJK dominant ───────────────
            # A) Layer >= 100 → drawing/mask katmanı (ass_content_classifier A12)
            #    Normal diyalog: 0-5, Typeset: 10-50, Drawing mask: 100+
            try:
                _layer_num = int(parts[0].strip()) if parts[0].strip().isdigit() else 0
            except (ValueError, IndexError):
                _layer_num = 0
            if _layer_num >= 100:
                _raw_no_tag = re.sub(r'\{[^}]*\}', '', raw_text).strip()
                if len(_raw_no_tag) == 0 or len(_raw_no_tag) <= 3:
                    structured_events.append({
                        "line": line, "parts": parts, "text": raw_text,
                        "type": "dialogue", "skip_translation": True,
                        "reason": f"high_layer_drawing_{_layer_num}",
                        "_pysubs2_ev": _ev_item.get('_ev'),
                    })
                    continue
            # ─────────────────────────────────────────────────────────────────────

            # ── [ERKEN ÇIKIŞ — BLOK 1] \\p1/\\p2+ Çizim Modu = çeviriye GİRMEZ ──
            # {\p1}m 0 0 l 100 100 b ... → pure vector drawing, metin yok
            # {\p0} ile kapatılmış olsa bile çizim verisi çevrilmez.
            if re.search(r'\\p[1-9]\b', raw_text):
                structured_events.append({
                    "line": line, "parts": parts, "text": raw_text,
                    "type": "dialogue", "skip_translation": True,
                    "reason": "drawing_mode_p1",
                    "_pysubs2_ev": _ev_item.get('_ev'),
                })
                continue

            # ── [ERKEN ÇIKIŞ — BLOK 2] \\clip/\\iclip(m...) + typeset junk ───
            # OP/ED logo satırları: her harf/segment ayrı event, vektör kırpma
            # uygulanır. İki senaryo:
            #   A) {bigTag\clip(m)}l{colorTag}   → ec='l'       → len<=2
            #   B) {bigTag\clip(m)}l{c}l{c}l...  → ec='llll...' → tek unique char
            # Gerçek tabela: "Blade Throw", "Track" → unique_chars > 1 → GEÇİLİR.
            # \iclip(m ...) = ters vektör kırpma, aynı mantık.
            if re.search(r'\\i?clip\(m\s', raw_text):
                _ec = re.sub(r'\{[^}]*\}', '', raw_text)   # kapalı tag'ler
                _ec = re.sub(r'\{[^}]*$',  '', _ec)         # kapanmamış tag
                _ec = _ec.strip()
                _ec_unique = len(set(_ec.lower().replace(' ', '')))
                _is_typeset_junk = (
                    len(_ec) == 0 or          # tamamen boş
                    len(_ec) <= 2 or          # tek harf (A: 'l', 'E', 'I')
                    _ec_unique <= 1           # tek harf tekrarı (B: 'lllll...')
                )
                if _is_typeset_junk:
                    structured_events.append({
                        "line": line, "parts": parts, "text": raw_text,
                        "type": "dialogue", "skip_translation": True,
                        "reason": "vector_clip_typeset_junk",
                        "_pysubs2_ev": _ev_item.get('_ev'),
                    })
                    continue
            # ─────────────────────────────────────────────────────────────────────

            # [KALDIRILDI] Eski BLOK 3 (_atr_is_clip_junk) ve BLOK 4 (invisible_alpha_mask):
            # \1a&HFF&\3a&HFF&\4a&HCA& gibi gölge/blur/fade-in katmanları ekranda GÖRÜNÜR;
            # bunlar DEDUP sayesinde 0 ekstra tokenla ana cümlenin Türkçesini alır.
            # Eskiden bunları atlamak Türkçenin arkasında İngilizce gölge bırakıyordu!
            # ─────────────────────────────────────────────────────────────────────

            # --- CLEANING LOGIC ---

            # ... (rest of filtering logic)
            # Actually tags are {}, we want to strip () and [].
            # Be careful: \pos(x,y) uses parens! We must NOT strip position parens.
            # Our clean_brackets func works on text, but regex might catch \pos(..).
            # Solution: Extract tags FIRST, then clean text, then process.
            
            # [FIX] Placeholder sistemi: tag'ler orijinal konumlarında korunur
            placeholder_text, tag_map = extract_tags_with_placeholders(raw_text)
            # Geriye dönük uyumluluk için tags_list de doldur (junk detection için)
            _, tags_list = extract_tags(raw_text)
            clean_text_no_tags = re.sub(r'__T\d+__', '', placeholder_text).strip()
            
            # [FIX] Filter out non-command tags (e.g. {Comment} or {Kanji})
            # ASS tags MUST contain '\' to be functional commands (e.g. {\pos...}).
            # If it doesn't have '\', it's a comment or garbage -> discard it.
            # [NEW] Font size handling for inline tags based on user preferences
            # Three modes: preserve (keep original), normalize (min 80), custom (set specific size)
            font_size_mode = prefs.get('font_size_mode', 'preserve')
            custom_font_size = prefs.get('custom_font_size', 80)
            
            normalized_tags = []
            for tag in tags_list:
                if "\\" in tag:
                    # Handle \fs## (font size) tags based on mode
                    if font_size_mode == 'preserve':
                        # Keep original font sizes - no modification
                        pass
                    elif font_size_mode == 'normalize':
                        # Normalize \\fs## (font size) tags - increase if too small
                        def normalize_font_size(match):
                            size = int(match.group(1))
                            # If font is too small (< 80), set to standard size for TV viewing
                            if size < 80:
                                return r'\fs80'
                            return match.group(0)
                        tag = re.sub(r'\\fs(\d+)', normalize_font_size, tag)
                    elif font_size_mode == 'custom':
                        # Replace all font size tags with custom size
                        tag = re.sub(r'\\fs\d+', f'\\\\fs{custom_font_size}', tag)
                    
                    # Remove empty tags like {} or { }
                    tag_content = tag.strip()
                    if tag_content and tag_content not in ['{', '}', '{}', '{ }']:
                        normalized_tags.append(tag)
            tags_list = normalized_tags
            
            # Placeholder text: tag konumları korunmuş, sadece metin AI'ya gidecek
            # clean_text_no_tags: junk/digit/credit kontrolü için tag'siz saf metin
            # placeholder_text:   çeviri için kullanılacak (tag konumları __Tx__ olarak)
            cleaned_content = placeholder_text  # AI'ya placeholder'lı metin gidecek
            
            if prefs['clean_sub']:
                is_protected = prefs.get('protect_positioning', False)
                
                if not is_protected:
                    # Normal Cleaning
                    cleaned_content = clean_brackets(cleaned_content)
                    
                    # Check DELETE keywords (Styles/Actors)
                    style_lower = style_name.lower()
                    if any(x in style_lower for x in DELETE_KEYWORDS):
                        print(f"Deleting Line (Keyword): '{cleaned_content}' | Style: {style_name}")
                        continue # Skip this line completely (Sign/Logo etc)
                else:
                    # Protected Mode - Minimal Cleaning
                    # Only clean distinct junk like Japanese if needed, but for now KEEP brackets
                    # cleaned_content = clean_brackets(cleaned_content) # DISABLED
                    pass
                
                # [FIX] KREDİ/LİNK TEMİZLEME HER ZAMAN ÇALIŞMALI
                # protect_positioning=True olsa bile fansub kredileri, site linkleri SİLİNMELİ.
                # Kredi kontrolü için tag'siz temiz metin + orijinal ASS satırı birlikte gönderilir.
                if is_credit_line(clean_text_no_tags, raw_ass_line=raw_text):
                    # [ANTI-SPAM] Aynı içerik için sadece 1 kez log yaz
                    _fn = process_and_replace_subtitle
                    _credit_seen  = getattr(_fn, '_credit_seen',  set())
                    _credit_counts = getattr(_fn, '_credit_counts', {})
                    _key = clean_text_no_tags[:60]
                    _credit_counts[_key] = _credit_counts.get(_key, 0) + 1
                    if _key not in _credit_seen:
                        _credit_seen.add(_key)
                        print("Deleting Line (Credit); içerik gizli")
                    _fn._credit_seen   = _credit_seen
                    _fn._credit_counts = _credit_counts
                    continue
                
                if not clean_text_no_tags.strip() and not tags_list:
                    continue  # Empty line


            # Check Heuristic Protection (Songs/Romaji)
            
            # ── BİRİNCİL MOTOR ÖN-KONTROLÜ (Yeni 299K Koruma Motoru + 3 Özel ASS Motoru) ──
            # Eski 1. Kapıdaki tüm kaba efekt/tag-oranı/pos-kelime/sayı-yoğunluğu/♪ blokları
            # TAMAMEN KALDIRILDI. Saf vektör çizim (\p1..9 / m l b) kararı doğrudan yeni
            # motorun (_protect_inline) kendisinden alınır; burada yalnızca:
            #   1. Banner/Scroll credits (Actor/Effect)
            #   2. Telif bildirimi (_COPYRIGHT_SKIP_RE)
            #   3. Yeni motorun saf çizim dediği satırlar
            #   4. Boş / 1-2 karakter anlamsız semboller ve JP/Romaji şarkı stilleri
            # ayıklanır. Geri kalan TÜM satırlar doğrudan yeni motora geçer!
            is_junk = False
            current_vectors = []
            effect_field = parts[8].strip() if len(parts) > 8 else ""

            _ACTOR_BANNER_RE = re.compile(
                r'^(?:banner|scroll|credits?|staff|cast|credit_|rolling)',
                re.IGNORECASE
            )
            if actor_name and _ACTOR_BANNER_RE.match(actor_name.strip()):
                structured_events.append({
                    "line": line, "parts": parts,
                    "text": raw_text, "original_text": raw_text,
                    "type": "dialogue", "style": style_name,
                    "skip_translation": True, "reason": "actor_banner_scroll",
                    "actor": actor_name, "effect": effect_field,
                    "_pysubs2_ev": _ev_item.get('_ev'),
                })
                continue

            is_banner_scroll = _has_scroll_effect(effect_field)
            if is_banner_scroll:
                _fn = process_and_replace_subtitle
                _bs_seen = getattr(_fn, '_banner_seen', set())
                _bs_key  = f"BANNER:{style_name}"
                if _bs_key not in _bs_seen:
                    _bs_seen.add(_bs_key)
                    print("[Skip] Banner/Scroll efekti: credits satiri atlanıyor")
                _fn._banner_seen = _bs_seen
                structured_events.append({
                    "line": line, "parts": parts,
                    "text": raw_text, "original_text": raw_text,
                    "type": "dialogue", "style": style_name,
                    "skip_translation": True, "reason": "banner/scroll_effect",
                    "actor": effect_field,
                    "effect": effect_field,
                    "_pysubs2_ev": _ev_item.get('_ev'),
                })
                continue

            _raw_no_tags_strip = re.sub(r'{[^}]*}', '', raw_text).strip()
            if _COPYRIGHT_SKIP_RE.search(_raw_no_tags_strip):
                is_junk = True
                _fn2 = process_and_replace_subtitle
                _cpr_seen = getattr(_fn2, '_cpr_seen', set())
                _cpr_key = f"CPR:{_raw_no_tags_strip[:30]}"
                if _cpr_key not in _cpr_seen:
                    _cpr_seen.add(_cpr_key)
                    print("[Skip] Copyright/telif satiri atlandi")
                _fn2._cpr_seen = _cpr_seen

            # Yeni 299K motoru ile saf çizim (\p1..9 veya saf vektör koordinatı) kontrolü
            if not is_junk:
                _eng_probe = _protect_inline(raw_text, dialect='ass')
                if _eng_probe.reason in ('ASS drawing mode', 'drawing without a valid text span'):
                    is_junk = True
                    _fn = process_and_replace_subtitle
                    _fx_seen = getattr(_fn, '_skip_seen', set())
                    if "FX_DRAW" not in _fx_seen:
                        _fx_seen.add("FX_DRAW")
                        print("[Skip] Yeni motor: saf vektor cizim (\\p1..9) atlandi -- tekrarlar bastirildi")
                    _fn._skip_seen = _fx_seen

            if is_junk:
                structured_events.append({
                    "line": line,
                    "parts": parts,
                    "text": raw_text,
                    "tags": tags_list if tags_list else [],
                    "vectors": current_vectors,
                    "start": parts[1], "end": parts[2], "style": style_name,
                    "original_text": raw_text,
                    "type": "dialogue",
                    "skip_translation": True,
                    "skip_reason": "drawing/copyright",
                    "_pysubs2_ev": _ev_item.get('_ev'),
                })
                continue

            is_song_style = is_song_style_name(style_name)
            has_karaoke = has_karaoke_tags(raw_text)

            clean_word = re.sub(r'[^\w]', '', clean_text_no_tags).lower()
            is_very_short = 0 < len(clean_text_no_tags.strip()) <= 2 and clean_word not in SHORT_ENGLISH_WHITELIST

            should_skip_translation = False
            skip_reason = ""

            # Yalnızca Romaji/JP karaoke veya 1-2 karakter anlamsız sembolleri atla;
            # İngilizce ♪ satırları, kısa Signs tabelaları, \pos/\clip/\iclip/\t() hepsi yeni motora gider!
            matches_skip_criteria = (
                (is_song_style and has_karaoke and not _is_english_content(clean_text_no_tags)) or
                is_very_short
            )
            
            # [STİL SONEK SİSTEMİ] ROM/JPN/KOR/CHN/CREDIT → atla | ENG/ALT → zorla çevir
            if not matches_skip_criteria:
                _style_beh = get_style_suffix_behavior(style_name)
                if _style_beh == 'skip':
                    # [KRİTİK FIX] Style suffix skip: içerik İNGiLiZCE ise gene de çevir
                    if _is_english_content(clean_text_no_tags):
                        pass  # İngilizce içerik, stil sonekine rağmen çevir
                    else:
                        matches_skip_criteria = True
                        # [ANTI-SPAM] Style suffix skip - ayni stil sadece 1 kez
                        _fn = process_and_replace_subtitle
                        _seen = getattr(_fn, '_skip_seen', set())
                        _sk = f"STYLE:{style_name}"
                        if _sk not in _seen:
                            _seen.add(_sk)
                            print(f"[Skip] Stil atlaniyor: '{style_name}' (ROM/JPN/KARA/vs)")
                        _fn._skip_seen = _seen
                elif _style_beh == 'translate' and is_song_style_name(style_name):
                    # ENG/EN şarkı stili → Phase 2 SongPass'e bırak, main pass geçme
                    # (ED1-EN, OP1-ENG, pre-collapse'dan gelen ED1-EN gibi stilleri kapsar)
                    # AMA: pos/blur/fad/t/clip gibi karmaşık tag'li satırlar SongPass'te
                    # güvenli şekilde korunamaz (tag strip/bozulma riski) ve SongPass
                    # güvenlik filtresi tarafından reddedilir → ölü uç.
                    # Bu satırlar normal çeviri yolunda tag-placeholder ile güvenle çevrilir.
                    _songpass_complex = bool(re.search(
                        r'\\(pos|move|org|clip|iclip|p[1-9]|t\s*\(|blur|bord|fad|fade|x?shad|be|fsc[xy]|fr[xyz]?|distort|k[fo]?\d+|K\d+)',
                        raw_text, re.IGNORECASE))
                    if not _songpass_complex:
                        matches_skip_criteria = True
                        skip_reason = "song_en_phase2"
                    # complex-tagged English song line → normal çeviri akışına devam
                elif _style_beh is None and is_song_style_name(style_name):
                    # [BUG-B FIX] Sonek YOK (ör. "OP", "ED", "Opening") ama şarkı stili.
                    # İngilizce içerik varsa → SongPass'e yönlendir (romaji değil).
                    # Sonek yoksa _style_beh is None → buraya düşüyordu, SongPass atlanıyordu.
                    if _is_english_content(clean_text_no_tags) and not has_karaoke:
                        _songpass_complex = bool(re.search(
                            r'\\(pos|move|org|clip|iclip|p[1-9]|t\s*\(|blur|bord|fad|fade|x?shad|be|fsc[xy]|fr[xyz]?|distort|k[fo]?\d+|K\d+)',
                            raw_text, re.IGNORECASE))
                        if not _songpass_complex:
                            matches_skip_criteria = True
                            skip_reason = "song_en_phase2"
                        # complex-tagged (pos/blur/fad animated) English song line:
                        # normal çeviri akışına bırak (tag-placeholder korunur).
                # Diğer 'translate' durumları: matches_skip_criteria False → normal çeviri

            # [ROMAJİ İÇERİK TESPİTİ]
            # Prefs'ten gelen bayraklar:
            #   skip_romaji_mode : False → romaji filtreyi tamamen kapat
            #   content_detect   : False → _cd_* (content_detector) kullanma
            #   force_no_style   : True  → stil adına bakma, hep icerik analizi yap
            _romaji_skip_enabled = prefs.get('romaji_block', True) if prefs else True
            _skip_romaji_mode    = prefs.get('skip_romaji_mode', True) if prefs else True
            _content_detect_on   = prefs.get('content_detect', True) if prefs else True
            _force_no_style      = prefs.get('force_no_style', False) if prefs else False

            # skip_romaji_mode kapalıysa romaji filtresi hiç çalışmaz
            _romaji_skip_enabled = _romaji_skip_enabled and _skip_romaji_mode

            if _romaji_skip_enabled and not matches_skip_criteria and clean_text_no_tags.strip():
                _is_song_st   = is_song_style_name(style_name)
                _style_beh2   = get_style_suffix_behavior(style_name)
                # [BUG-A FIX] OP/ED/Song stili + İngilizce içerik → romaji filtresine SOKMA.
                # Bu satırlar SongPass'e gitmeli ya da normal çeviriye gitmeli.
                # Romaji filtresi sadece JP/Romaji içerik için çalışır.
                _song_style_en_content = (
                    _is_song_st and
                    _style_beh2 != 'skip' and
                    _is_english_content(clean_text_no_tags)
                )
                _is_skip_style = (
                    (_is_song_st and not _song_style_en_content) or
                    (_style_beh2 == 'skip') or
                    _force_no_style
                )

                if _is_skip_style:
                    _text_for_romaji = re.sub(r'__T\d+__', '', clean_text_no_tags).strip()

                    # content_detector aktifse önce onu dene (daha güvenilir)
                    if _content_detect_on and _CONTENT_DETECTOR_OK:
                        _cd_action, _cd_conf, _ = _cd_classify_event(
                            _text_for_romaji, style_name
                        )
                        if _cd_action in ('skip_romaji', 'skip_karaoke_jp', 'skip_effect', 'skip_japanese'):
                            matches_skip_criteria = True
                    elif is_romaji_text(_text_for_romaji):
                        matches_skip_criteria = True

                    if matches_skip_criteria:
                        # [ANTI-SPAM] Romaji skip - aynı stil sadece 1 kez logla
                        _fn = process_and_replace_subtitle
                        _seen = getattr(_fn, '_skip_seen', set())
                        _rk = f"ROMAJI:{style_name}"
                        if _rk not in _seen:
                            _seen.add(_rk)
                            print("[Skip] Romaji/şarkı satırı atlanıyor (içerik gizli)")
                        _fn._skip_seen = _seen
                # Diyalog stili ve force_no_style=False → romaji kontrolü YOK → her zaman çeviri


            if matches_skip_criteria:
                should_skip_translation = True
                if not skip_reason:
                    skip_reason = "song/karaoke/short"

            if should_skip_translation:
                 # Skip Translation, Keep Line
                 # song_en_phase2: SongPass'e bırakılacak (type=song_reserved olmalı)
                 _ev_type = 'song_reserved' if skip_reason == 'song_en_phase2' else 'dialogue'
                 structured_events.append({
                    "line": line, # Use Original line
                    "parts": parts,
                    "text": raw_text,
                    "type": _ev_type,
                    "skip_translation": True,
                    "reason": skip_reason,
                    "_pysubs2_ev": _ev_item.get('_ev'),  # [FIX] Song Pass icin
                 })
                 continue

            # Add to list for translation
            # Important: We pass the CLEANED content (brackets removed) for translation.
            # But we must remember the TAGS to restore them later.
            
            structured_events.append({
                "line": line,
                "parts": parts,
                "text": cleaned_content, # Placeholder'lı metin (AI'ya gidecek)
                "tags": tags_list,       # Eski sisteme dönük uyum için
                "tag_map": tag_map,      # [NEW] Placeholder → orijinal tag haritası
                "vectors": current_vectors, # Preserved Vector Commands
                "original_text": raw_text, # Backup
                "type": "dialogue",
                "style": style_name,
                "is_sign": is_sign_style_name(style_name),  # [NEW] Signs tespiti
                "skip_translation": False,
                # [FIX KRİTİK] pysubs2 SSAEvent referansı — parts[9] ile ev.text
                # birbirinden bağımsız olduğu için (string copy) çeviriyi doğrudan
                # ev.text'e yazmak zorunlu. Aksi halde pysubs2.save() orijinali yazar!
                "_pysubs2_ev": _ev_item.get('_ev'),
                # [Asama 1 — YENİ]
                # [SP2 FIX] pysubs2 aktif modda Name/Actor alanı _pysubs2_ev.name'de,
                # fallback modda ise parts[4]'te (ASS Format: Layer,Start,End,Style,Name,...)
                "actor": ((_ev_item.get('_ev').name.strip()
                           if _ev_item.get('_ev') and hasattr(_ev_item.get('_ev'), 'name') else None)
                          or (parts[4].strip() if len(parts) > 4 else "")),   # Karakter adı
                "effect": parts[8] if len(parts) > 8 else "",  # Banner/Scroll efekti
                "duration_ms": (_ass_time_to_ms(parts[2]) - _ass_time_to_ms(parts[1]))
                               if len(parts) > 2 and _VALIDATOR_AVAILABLE else 0,
            })
            total_dialogues += 1

            # ── [SONG PRE-RESERVE] Şarkı satırlarını SongPass'e ayır ──────────
            # song_classifier + song_translation_engine (ana çeviriden sonra
            # lirik prompt + medya/wiki bağlamı + kod-kayıpsız geri yayım ile çevirir).
            _last_ev = structured_events[-1]
            if (not _last_ev.get('skip_translation')
                    and prefs.get('use_song_lyrics_pass', True)):
                _raw_for_song = _last_ev.get('original_text', _last_ev.get('text', ''))
                _is_song_hit = False
                _song_sec = 'OP'
                try:
                    from processor.song_classifier import (
                        SongCueInput as _SCueIn,
                        classify_song_cue as _classify_scue,
                        is_translatable_song_line as _is_tr_song,
                    )
                    _sc_ev = _last_ev.get('_pysubs2_ev')
                    _sc_in = _SCueIn(
                        index=len(structured_events) - 1,
                        start_ms=int(getattr(_sc_ev, 'start', 0) or 0),
                        end_ms=int(getattr(_sc_ev, 'end', 0) or 0),
                        style=str(_last_ev.get('style', '') or ''),
                        text=str(_raw_for_song or ''),
                        effect=str(_last_ev.get('effect', '') or ''),
                        actor=str(_last_ev.get('actor', '') or ''),
                    )
                    _is_s, _sec_s, _ = _classify_scue(_sc_in)
                    if _is_s and _is_tr_song(_raw_for_song, _last_ev.get('style', '')):
                        _is_song_hit = True
                        _song_sec = _sec_s or 'OP'
                except Exception:
                    if _is_english_song_event(_last_ev):
                        _is_song_hit = True
                        _song_sec = 'OP'
                if _is_song_hit:
                    _last_ev['skip_translation'] = True
                    _last_ev['type']   = 'song_reserved'
                    _last_ev['reason'] = 'song_en_phase2'
                    _last_ev['song_section'] = _song_sec
                    total_dialogues -= 1
            # ─────────────────────────────────────────────────────────────────

            
        print(f"{Fore.CYAN}   [*] Toplam Satır: {len(structured_events)}, Çevrilecek: {total_dialogues}{Style.RESET_ALL}")
        try:
            from notif_bus import push_notif as _pn
            _pn('analysis_done', 'info')
        except Exception: pass

        # Signs satırlarını raporla
        _sign_count = sum(1 for e in structured_events if e.get('is_sign') and not e.get('skip_translation'))
        if _sign_count:
            print(f"{Fore.CYAN}   [Signs] {_sign_count} ekran yazısı (Signs stili) tespit edildi → kısa/literal mod.{Style.RESET_ALL}")
            try:
                from notif_bus import push_notif as _pn
                _pn('signs_found', 'info')
            except Exception: pass

        total_dialogues = len(structured_events)

        # ══════════════════════════════════════════════════════════════
        # TIMESTAMP COLLISION FIX — Çok Katmanlı Signs Tespiti
        # Bazı fansub dosyaları aynı timestamp'e 2 katman koyar:
        #   • Katman 1: blur/glow efekti — Türkçe (çevrilmiş) ✓
        #   • Katman 2: ana metin (net renk) — İngilizce skip_translation=True ✗
        # Bu pass: aynı start+end+style grubunda biri çevriye gidiyorken
        # diğeri İngilizce skip olarak kalmışsa → geri çeviri kuyruğuna al.
        # ══════════════════════════════════════════════════════════════
        _ts_groups = {}
        for _ev in structured_events:
            _p = _ev.get('parts', [])
            _ts_key = (
                _p[0] if len(_p) > 0 else '',   # layer (farkli layer = farkli katman)
                _p[1] if len(_p) > 1 else '',   # start
                _p[2] if len(_p) > 2 else '',   # end
                _ev.get('style', ''),
            )
            _ts_groups.setdefault(_ts_key, []).append(_ev)

        _collision_rescued = 0
        for _ts_key, _group in _ts_groups.items():
            if len(_group) < 2:
                continue
            # Grupta aktif (çevriye giden) event var mı?
            _has_active = any(not ev.get('skip_translation') for ev in _group)
            if not _has_active:
                continue
            # Skip olan ama İngilizce içerikli event'leri kurtar
            for _ev in _group:
                if not _ev.get('skip_translation'):
                    continue
                _ev_raw = re.sub(r'\{[^}]*\}', '', _ev.get('text', ''))
                _ev_raw = _ev_raw.replace('\\N', ' ').replace('\\n', ' ').strip()
                # [ALF-FIX] Draw/karaoke/skip-style kontrolu — bu tur satirlari HICBIR ZAMAN kurtarma!
                # ass_tag_parser ile \p1 vektor satirlari, karaoke, JP/ROM stiller korunur.
                _alf_rescue_safe = _alf_ts_safe(_ev) if _ALF_OK else (
                    not bool(re.search(r'\\p[1-9]', _ev.get('text', '')))
                )
                # [FIX] \clip(m)/\iclip(m) karaoke typeset junk'larini kurtarma!
                # Bu satirlar zaten erken exit'te dogru skip edilmisti;
                # TimestampFix onlari yanlis sekilde ceviriye almamali.
                _ev_txt = _ev.get('text', '')
                if _alf_rescue_safe and re.search(r'\\i?clip\(m\s', _ev_txt):
                    _ec_ts = re.sub(r'\{[^}]*\}', '', _ev_txt)
                    _ec_ts = re.sub(r'\{[^}]*$', '', _ec_ts).strip()
                    _ec_uniq = len(set(_ec_ts.lower().replace(' ', '')))
                    if len(_ec_ts) == 0 or len(_ec_ts) <= 2 or _ec_uniq <= 1:
                        _alf_rescue_safe = False  # clip junk → kurtarma!
                if _alf_rescue_safe and _is_english_content(_ev_raw) and len(_ev_raw) >= 5:
                    _ev['skip_translation'] = False
                    _ev.pop('reason', None)
                    _collision_rescued += 1
                    print(f"{Fore.CYAN}   [TimestampFix] Kurtarilan katman (içerik gizli){Style.RESET_ALL}")

        if _collision_rescued > 0:
            print(f"{Fore.GREEN}   [TimestampFix] {_collision_rescued} cift-katman EN satiri cevriye alindi.{Style.RESET_ALL}")
            try:
                from notif_bus import push_notif as _pn
                _pn('timestamp_fix', 'positive')
            except Exception: pass
        # ══════════════════════════════════════════════════════════════

        
        # 4. ÇEVİRİ İŞLEMİ (Eğer Aktifse)
        stats_skipped = 0
        stats_translated = 0
        _flight_stage(
            'tracks_and_signs', 'ok', 'Track, sign ve çeviri adayları sınıflandırıldı.',
            metrics={
                'structured_events': len(structured_events),
                'dialogue_candidates': sum(not item.get('skip_translation') for item in structured_events),
                'skipped_events': sum(bool(item.get('skip_translation')) for item in structured_events),
            },
        )

        if prefs['translate'] and translator:
            # Sadece çevrilecek olanları filtrele
            to_process_events = [e for e in structured_events if not e.get("skip_translation")]
            stats_skipped = len(structured_events) - len(to_process_events)
            
            print(f"{Fore.YELLOW}   -> Çeviri Başlıyor ({len(to_process_events)}/{total_dialogues} satır){Style.RESET_ALL}")
            _report.set_totals(total_dialogues)
            _report.set_skipped_lines(stats_skipped)

            # ── [FuzzyCache] Çeviri başlamadan önce key index oluştur ───────────────────
            # diskcache.keys() her satırda çağrılmaz — başlangıçta bir kez çekilir.
            _rfuzz_key_index = []
            if _RAPIDFUZZ_OK and _rfuzz_process:
                try:
                    # Diskcache buyuk olabilir (50k+) — daha genis pencere tara
                    _rfuzz_key_index = list(translation_cache.keys())[:30000]
                    if _rfuzz_key_index:
                        print(f"{Fore.CYAN}   [FuzzyCache] {len(_rfuzz_key_index)} key index yuklendi — fuzzy TM aktif{Style.RESET_ALL}")
                        try:
                            from notif_bus import push_notif as _pn
                            _pn('fuzzy_cache', 'info')
                        except Exception: pass
                except Exception:
                    _rfuzz_key_index = []
            # ─────────────────────────────────────────────────────────────────────────────
            # AI model bilgisini raporda kaydet
            _report.set_ai_model(getattr(translator, 'model', '') or translator.config.get('model', ''))
            # Signs satır sayısını kaydet
            _report.set_sign_count(sum(1 for e in to_process_events if e.get('is_sign')))
            # Stil dağılımını hesapla ve kaydet
            _style_bd = {}
            for _ev in structured_events:
                _sn = _ev.get('style', 'Default')
                if _ev.get('skip_translation'):
                    _st = 'song' if (_ev.get('type') == 'song' or is_song_style_name(_sn)) else 'skipped'
                elif _ev.get('is_sign'):
                    _st = 'sign'
                else:
                    _st = 'translated'
                _cnt, _ = _style_bd.get(_sn, (0, _st))
                _style_bd[_sn] = (_cnt + 1, _st)
            if _style_bd:
                _report.set_style_breakdown(_style_bd)
            if stats_skipped > 0:
                print(f"{Fore.CYAN}   [Skip] {stats_skipped} satır çevriden hariç.{Style.RESET_ALL}")

            # ── DEYIM TARAMASI (Idiom Scanner) ──────────────────────────────────
            # SADECE İngilizce kaynak için! JP primary modda Japonca satırlar var,
            # İngilizce deyim taraması anlamsız ve yanlış sonuç verir.
            _is_jp_primary = getattr(translator, '_jp_primary', False)
            if not _is_jp_primary:
                try:
                    from idiom_scanner import scan_for_idioms, build_idiom_context
                    _all_texts = [_visible_text(e.get('original_text', e.get('text', '')))
                                  for e in to_process_events]
                    _idioms_found = scan_for_idioms(_all_texts, max_idioms=20)
                    if _idioms_found:
                        _idiom_ctx = build_idiom_context(_idioms_found)
                        translator.set_additional_context(_idiom_ctx)
                        print(f"{Fore.GREEN}   [Idiom] {len(_idioms_found)} deyim tespit edildi → prompt'a eklendi.{Style.RESET_ALL}")
                        _report.set_idioms(_idioms_found)
                    else:
                        print(f"{Fore.CYAN}   [Idiom] Bu dosyada bilinen deyim bulunamadı.{Style.RESET_ALL}")
                except Exception as _ie:
                    print(f"{Fore.YELLOW}   [Idiom] Tarama atlandı: {_ie}{Style.RESET_ALL}")
            else:
                # JP primary modda deyim bağlamını sıfırla (önceki dosyadan kalmasın)
                translator.set_additional_context(None)
                print(f"{Fore.CYAN}   [Idiom] JP kaynak tespit edildi → deyim taraması atlandı.{Style.RESET_ALL}")
            # ────────────────────────────────────────────────────────────────────

            # ── TERMBASE + FANDOM GLOSSARY ───────────────────────────────────────
            # YENİ MİMARİ:
            #   1. Termbase: non-karakter terimler ÖNCEDen Gemini'ye çevirtilir
            #      → EN→TR tablosu termbase/ dizinine kaydedilir (TTL: 30 gün)
            #   2. Altyazi cevirisi: sadece Turkce versiyonlar + karakterler gider
            #      → Gemini onaylı Türkçe terimleri görür, tutarlı kullanır
            # Hazırlık AI istekleri seçili sağlayıcıya gider. AG -> OpenRouter
            # yedeği yalnızca kullanıcının açık izniyle; altyazı çevirisi seçili
            # modelde kalır (MediaID/Termbase/Glossary için preparation_routes).
            if (prefs.get('use_fandom_glossary', True)
                    and not prefs.get('_skip_unverified_media_enrichment')):
                try:
                    _gloss_title  = prefs.get('media_title', '') or prefs.get('series_title', '')
                    _season_num   = prefs.get('season')
                    _season_title = prefs.get('season_title') or prefs.get('media_title_season')
                    _media_type   = prefs.get('media_type', 'anime')
                    _known_type   = prefs.get('known_type', '')

                    if _gloss_title:
                        # Cache glossary/termbase/PATF per confirmed media identity,
                        # not per worker run: one batch can contain several shows.
                        _glossary_context_key = tuple(str(value if value is not None else '').casefold() for value in (
                            _gloss_title, _media_type, _season_num, _season_title,
                            prefs.get('manual_title'), prefs.get('media_year'),
                            prefs.get('media_source'),
                            bool(prefs.get('_skip_unverified_media_enrichment')),
                        ))
                        _glossary_changed = prefs.get('_glossary_context_key') != _glossary_context_key
                        if _glossary_changed:
                            for _stale_key in ('_filtered_terms_cached', '_active_terms',
                                               '_fandom_terms_set', '_termbase_ctx_cached',
                                               '_tb_data', '_tb_lookup_flat'):
                                prefs.pop(_stale_key, None)

                        # ─────────────────────────────────────────────────────────
                        # Initialize once for each actual media identity. Reuse
                        # validated cached data only while that identity is unchanged.
                        # ─────────────────────────────────────────────────────────
                        if _glossary_changed or not prefs.get('_glossary_initialized'):

                            # ── ADIM 1: Rapor & PreScan için tam terim listesi (Wiki v3 / Fandom) ──
                            from fandom_glossary import get_prompt_terms as _gpt
                            _meta_chars = prefs.get('media_characters', [])
                            _filtered_terms = _gpt(
                                _gloss_title,
                                media_type=_media_type,   # 'series' → Jikan atlanır
                                known_type=_known_type,   # 'series' → Jikan atlanır
                                season_num=_season_num,
                                season_title=_season_title,
                                metadata_chars=_meta_chars,  # TVMaze/TMDB fallback
                            )
                            # ── Alternatif başlıkla yeniden dene (İngilizce başarısız olursa) ──
                            # Örn: "Rascal Does Not Dream..." başarısız → "Seishun Buta Yarou..." ile tekrar
                            if not _filtered_terms and prefs.get('media_title_alt'):
                                _alt_title = prefs['media_title_alt']
                                print(f"{Fore.YELLOW}   [Glossary] '{_gloss_title}' bulunamadı → alternatif başlık deneniyor: '{_alt_title}'{Style.RESET_ALL}")
                                _filtered_terms = _gpt(
                                    _alt_title,
                                    media_type=_media_type,
                                    known_type=_known_type,
                                    season_num=_season_num,
                                    season_title=_season_title,
                                    metadata_chars=_meta_chars,
                                )

                            # ── ADIM 2: PreScan-Önce (Morfolojik O(n) Tarama — Doğrudan çıkarılan altyazı satırları!) ──
                            _prescan_active = None
                            _prescan_lines = []
                            try:
                                _prescan_lines = [
                                    _visible_text(e.get('original_text', e.get('text', '')))
                                    for e in to_process_events
                                ]
                                _prescan_lines = [ln for ln in _prescan_lines if ln and ln.strip()]
                                if _filtered_terms and _prescan_lines:
                                    from glossary.prescan_orchestrator import (
                                        scan_corpus as _ps_scan_corpus,
                                        select_active_terms as _ps_select,
                                    )
                                    _ps_corpus = _ps_scan_corpus(_prescan_lines)
                                    _prescan_active = _ps_select(_filtered_terms, _ps_corpus, strict=True)
                                    _ps_tot = sum(len(v) for v in (_prescan_active or {}).values())
                                    _raw_tot = sum(len(v) for v in _filtered_terms.values())
                                    print(f"{Fore.GREEN}   [PreScan-v3] Morfolojik tarama ({len(_prescan_lines)} satır): {_raw_tot} terim → {_ps_tot} aktif terim seçildi{Style.RESET_ALL}")
                            except Exception as _ps_err:
                                record("worker_error", level="WARNING", stage="prescan_v3", exc=_ps_err)

                            # ── ADIM 3: Termbase yükle / oluştur (yalnızca bu bölümde geçen aktif terimler, BATCH=15) ──
                            from termbase_manager import pre_translate_terms as _pre_tr
                            _tb_terms = _pre_tr(
                                _gloss_title,
                                media_type=_media_type or _known_type or 'anime',
                                season_num=_season_num,
                                season_title=_season_title,
                                verbose=True,
                                active_terms=_prescan_active,
                                dialogue_lines=_prescan_lines,
                            )
                            if _filtered_terms:
                                _term_count = sum(len(v) for v in _filtered_terms.values())
                                _report.set_glossary(_gloss_title, _term_count, terms_data=_filtered_terms)
                                print(f"{Fore.GREEN}   [Glossary] '{_gloss_title}' → {_term_count} terim (rapor){Style.RESET_ALL}")
                                try:
                                    from notif_bus import push_notif as _pn
                                    _pn('glossary_loaded', 'positive', 4000)
                                except Exception: pass

                                # Retry word set (mevcut mantık korunuyor)
                                _terms_word_set = set()
                                for _cat_terms in _filtered_terms.values():
                                    for _term in _cat_terms:
                                        for _w in re.findall(r'[a-zA-ZÀ-ɏ]+', _term.lower()):
                                            _terms_word_set.add(_w)
                                if _terms_word_set:
                                    prefs['_fandom_terms_set'] = _terms_word_set
                                    print(f"{Fore.GREEN}   [Glossary] Retry koruması: {len(_terms_word_set)} kelime{Style.RESET_ALL}")

                                # prefs'e sakla — sonraki dosyalar için
                                prefs['_filtered_terms_cached'] = _filtered_terms

                            # Full-series term lists are never attached to every
                            # batch. The verified EN→TR map is filtered against
                            # each actual batch immediately before the provider call.
                            prefs['_termbase_ctx_cached'] = ''
                            _tb_term_count = sum(len(v) for v in _tb_terms.values()) if _tb_terms else 0
                            print(f"{Fore.CYAN}   [Termbase] {_tb_term_count} doğrulanmış eşleme hazır; batch başına ilgili olanlar eklenecek.{Style.RESET_ALL}")

                            # ── [YENİ] Termbase compliance için _tb_data kaydet ───
                            # _check_termbase_compliance ve _build_tb_lookup_from_prefs
                            # bu veriyi kullanır. characters kategorisi muaf tutulur.
                            if _tb_terms and isinstance(_tb_terms, dict):
                                prefs['_tb_data'] = _tb_terms
                                prefs.pop('_tb_lookup_flat', None)  # cache'i temizle (yeni seri)
                                _nc = sum(
                                    len(v) for cat, v in _tb_terms.items()
                                    if cat not in _TB_SKIP_CATS and isinstance(v, dict)
                                )
                                print(f"{Fore.CYAN}   [TB-Check] {_nc} terim compliance"
                                      f" kontrolüne hazır (chars muaf){Style.RESET_ALL}")



                            # ── ADIM 4: PATF — Aktif Terim Filtresi ───────────────
                            # PreScan-v3 (ADIM 2) bellek içi altyazı satırlarını zaten
                            # morfolojik olarak taradıysa doğrudan onu kullan (gereksiz disk/ağ tekrarı YOK).
                            if _prescan_active is not None:
                                prefs['_active_terms'] = _prescan_active
                                _n_active = sum(len(v) for v in _prescan_active.values())
                                print(f"{Fore.GREEN}   [PATF] PreScan-v3 sonucu uygulandı: {_n_active} aktif terim → batch inject filtrelenecek{Style.RESET_ALL}")
                            else:
                                try:
                                    from glossary_prescanner import build_active_termbase as _patf_build
                                    _all_files = prefs.get('_all_target_files', [])
                                    if not _all_files:
                                        import glob as _glob
                                        _cur_dir = os.path.dirname(
                                            prefs.get('_current_filepath', '') or filepath
                                        )
                                        _all_files = _glob.glob(os.path.join(_cur_dir, '*.ass'))
                                        _all_files += _glob.glob(os.path.join(_cur_dir, '*.srt'))

                                    _patf_active = _patf_build(
                                        title=_gloss_title,
                                        file_paths=_all_files,
                                        season_num=_season_num,
                                        season_title=_season_title,
                                        media_type=_media_type or 'anime',
                                        known_type=_known_type or None,
                                        verbose=True,
                                    )
                                    if _patf_active:
                                        prefs['_active_terms'] = _patf_active
                                        _n_active = sum(len(v) for v in _patf_active.values())
                                        print(f"{Fore.GREEN}   [PATF] {_n_active} aktif terim → "
                                              f"batch inject filtrelenecek{Style.RESET_ALL}")
                                except Exception as _patf_err:
                                    record("worker_error", level="WARNING", stage="termbase", exc=_patf_err)
                                    print(f"{Fore.YELLOW}   [PATF] Hata (fallback mevcut mantık, "
                                          f"{type(_patf_err).__name__}); ayrıntılar gizli{Style.RESET_ALL}")

                            # Guard'ı kapat → sonraki dosyalarda bu blok çalışmaz
                            prefs['_glossary_initialized'] = True
                            prefs['_glossary_context_key'] = _glossary_context_key
                            print(f"{Fore.GREEN}   [Glossary] Bu medya kimliği için başlatma tamamlandı — "
                                  f"sonraki dosyalarda tekrar çalışmaz.{Style.RESET_ALL}")

                        else:
                            # ── Sonraki dosyalar: zaten başlatıldı ────────────────
                            # SIMPLE MODE FIX: Her dosyada yeni translator oluşturulur
                            # → cached context'i yeni translator'a yeniden uygula.
                            _cached_ctx = prefs.get('_termbase_ctx_cached', '')
                            if _cached_ctx and not translator._additional_context:
                                translator.set_additional_context(_cached_ctx)
                                print(f"{Fore.LIGHTBLACK_EX}   [Termbase] ⚡ Context restore edildi "
                                      f"(simple mode — yeni translator).{Style.RESET_ALL}")
                            _n_active = sum(len(v) for v in prefs.get('_active_terms', {}).values())
                            print(f"{Fore.LIGHTBLACK_EX}   [Glossary] ⚡ Zaten yüklendi "
                                  f"({_n_active} aktif terim) — atlandı.{Style.RESET_ALL}")

                except ProviderHalt:
                    raise
                except Exception as _tb_exc:
                    require_translator(translator)  # No optional fallback after 4xx.
                    print(f"{Fore.YELLOW}   [Termbase] Hata (fallback Fandom, {type(_tb_exc).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
                    # Fallback: eski Fandom-only yöntemi (sadece bir kez)
                    if not prefs.get('_glossary_initialized'):
                        try:
                            from fandom_glossary import get_prompt_terms as _gpt
                            _gloss_title2 = prefs.get('media_title', '') or prefs.get('series_title', '')
                            if _gloss_title2:
                                _ft = _gpt(_gloss_title2,
                                           media_type=prefs.get('media_type', 'auto'),
                                           known_type=prefs.get('known_type', ''),
                                           season_num=prefs.get('season'),
                                           season_title=prefs.get('season_title'))
                                if _ft:
                                    _report.set_glossary(_gloss_title2,
                                                         sum(len(v) for v in _ft.values()),
                                                         terms_data=_ft)
                                    prefs['_filtered_terms_cached'] = _ft
                        except Exception:
                            pass
                        prefs['_glossary_initialized'] = True
            # ────────────────────────────────────────────────────────────────────





            _flight_active_terms = prefs.get('_active_terms') or {}
            _flight_tb_terms = prefs.get('_tb_data') or {}
            _flight_active_term_count = sum(
                len(value) for value in _flight_active_terms.values()
                if isinstance(value, (list, tuple, set, dict))
            ) if isinstance(_flight_active_terms, dict) else 0
            _flight_tb_term_count = sum(
                len(value) for value in _flight_tb_terms.values()
                if isinstance(value, dict)
            ) if isinstance(_flight_tb_terms, dict) else 0
            _flight_stage(
                'prescan_termbase',
                'ok' if (_flight_active_term_count or _flight_tb_term_count) else 'skipped',
                'PreScan ve Termbase terimleri hazırlandı.',
                metrics={
                    'prescan_active_terms': _flight_active_term_count,
                    'termbase_translated_terms': _flight_tb_term_count,
                },
            )

            # Optional Termbase/Fandom calls can swallow a proxy denial while
            # keeping the local data. Stop *before* any episode work or subtitle
            # requests; the final publication guard remains the last defense.
            require_translator(translator)

            # ── BÖLÜMLER ARASI BAĞLAM (Cross-Episode Context) ────────────────────
            # Önceki bölümün son çevrilen satırlarını sliding window'a yükle.
            # AI ilk batch'te "önceki bölüm böyle bitmişti" görerek devam eder.
            if prefs.get('use_episode_context', True):
                try:
                    from episode_context import load_episode_context
                    _ep_series = prefs.get("media_title", "") or prefs.get("series_title", "")
                    _ep_season  = prefs.get("season")
                    _ep_current = prefs.get("episode")

                    # Only an explicit or catalog-validated series identity plus
                    # an explicit/parsed episode number may address episode memory.
                    # Filename-derived titles can be release-group noise or another
                    # show's episode title, so they are never used as memory keys.
                    if _ep_series and _ep_current:
                        _ep_pairs = load_episode_context(_ep_series, season=_ep_season, current_episode=_ep_current)
                        if _ep_pairs:
                            translator.seed_context_window(_ep_pairs)
                            _report.set_ep_context(len(_ep_pairs))
                            print(f"{Fore.GREEN}   [Bölüm Bağlam] Önceki bölümden {len(_ep_pairs)} bağlam satırı yüklendi.{Style.RESET_ALL}")
                except Exception as _ece:
                    pass  # Bağlam yüklenemezse sessizce devam et
                # ────────────────────────────────────────────────────────────────────

                print(f"{Fore.CYAN}   -> {stats_skipped} satır (Şarkı/Karaoke/Romaji) korundu.{Style.RESET_ALL}")

            # ============================================================
            # ANIMASYON FRAME COLLAPSE — DEDUP'tan once
            # ============================================================
            # Ardisik, ayni temiz metne sahip Signs animasyon karelerini
            # tek bir event'e birlestir (tek API cagrisi = verimli + dogru).
            _frame_input_count = len(to_process_events)
            _collapse_enabled = prefs.get('collapse_animation_frames', True)
            if _collapse_enabled:
                to_process_events = collapse_animation_frames(to_process_events)
            _frame_after_count = len(to_process_events)
            _frame_collapse_count = max(0, _frame_input_count - _frame_after_count)
            _frame_collapse_groups = sum(1 for item in to_process_events if item.get('collapsed_count', 0) > 1)
            # ============================================================

            # ============================================================
            # TEKİLLEŞTİRME (DEDUP) — Aynı metni sadece 1 kez çevir
            # ============================================================
            # Adım 1: Temiz metin → [event listesi] haritası oluştur
            _dedup_map = {}  # key (temiz metin) → [aynı metne sahip event'ler]
            for _ev in to_process_events:
                _dk = _get_dedup_key(_ev)
                if _dk not in _dedup_map:
                    _dedup_map[_dk] = []
                _dedup_map[_dk].append(_ev)

            # Adım 2: Her gruptan yalnızca ilk event'i çeviriye gönder
            _unique_events = [grp[0] for grp in _dedup_map.values()]
            _dedup_saved = len(to_process_events) - len(_unique_events)

            if _dedup_saved > 0:
                print(f"{Fore.GREEN}   [DEDUP] {_dedup_saved} tekrarlayan satır atlandı "
                      f"({len(_unique_events)} unique metin çevrilecek){Style.RESET_ALL}")
                try:
                    from notif_bus import push_notif as _pn
                    _pn('dedup', 'info')
                except Exception: pass
            _report.set_dedup_saved(_dedup_saved)

            # Bundan sonra sadece unique event'ler batch'e gönderilir
            to_process_events = _unique_events
            _flight_stage(
                'dedup_frame_collapse', 'ok',
                'FrameCollapse ve DEDUP tekil çeviri listesini oluşturdu.',
                metrics={
                    'frame_collapse_enabled': bool(_collapse_enabled),
                    'frame_collapsed_events': _frame_collapse_count,
                    'frame_collapse_groups': _frame_collapse_groups,
                    'dedup_skipped_duplicates': _dedup_saved,
                    'unique_lines': len(_unique_events),
                },
            )
            # ============================================================

            # batch_size: UI'dan gelen satır limiti (varsayılan 10)
            _ui_batch_size = prefs.get('batch_size', translator.config.get('batch_size', 10))
            max_bytes = translator.config.get("max_bytes_per_batch", 2000)

            print(f"{Fore.CYAN}   [*] Batch Modu: BYTE BAZLI (Max {max_bytes} byte / Max {_ui_batch_size} satır/batch){Style.RESET_ALL}")
            try:
                from notif_bus import push_notif as _pn
                _pn('batch_started', 'info')
            except Exception: pass

            pbar = tqdm(total=len(to_process_events), unit="satır", desc="Çevriliyor")

            # Etkinlikleri byte bazlı + satır sayısı bazlı gruplara ayır
            chunks = create_byte_based_batches(to_process_events, max_bytes, max_lines=_ui_batch_size)
            _flight_phase[0] = 'main_translation'
            _main_translation_started = __import__('time').perf_counter()

            for chunk in chunks:
                # 1. Hazırlık ve Cache Kontrolü
                texts_to_translate = []
                indices_to_translate = []
                tags_map = {}    # index -> tags list (eski sistem)
                tag_maps = {}    # index -> placeholder tag_map (yeni sistem)
                seg_meta  = {}   # ── [SEGMENT MOD] idx -> {structure, n_segs} bilgisi
                
                for idx, item in enumerate(chunk):
                    # Text is already cleaned and tags extracted in previous step
                    clean_text = item["text"]
                    tags = item.get("tags", [])
                    item_tag_map = item.get("tag_map", {})

                    # [FIX 1] ASS özel karakterleri koru: \N, \n, \h → __NL__, __SL__, __HS__
                    # [FIX DEDUP] protect öncesi çift \\N\\N → tek \\N (kaynak dosyadan gelebilir)
                    clean_text = re.sub(r'(\\N){2,}', r'\\N', clean_text)
                    clean_text_protected, has_newlines = protect_ass_newlines(clean_text)
                    # [FIX KRİTİK] __NL__ / __SL__ placeholder'larını AI'ya GÖSTERME.
                    # AI'ya tek satır gönder → translasyon sonrası auto_split_line
                    # akıllıca orta noktadan böler (max 2 satır, asla 3 satır olmaz).
                    clean_text_for_ai = (clean_text_protected
                                         .replace('__NL__', ' ')
                                         .replace('__SL__', ' ')
                                         .replace('__HS__', ' '))
                    clean_text_for_ai = ' '.join(clean_text_for_ai.split()).strip()
                    # has_newlines: auto_split'in karar vermesi için sakla
                    item["_has_ass_newlines"] = has_newlines

                    # Anything carrying real subtitle control syntax takes the
                    # lossless local reconstruction route. Never concatenate
                    # segments with ⟦SEP⟧ or send __Tn__/__ASSNL__ to the model.
                    _raw_cue = item.get('original_text', clean_text)
                    _ev_for_cue = item.get('_pysubs2_ev')
                    if _ev_for_cue is not None:
                        _raw_cue = _original_cues.get(id(_ev_for_cue), _raw_cue)
                    _protected_cue = _protect_inline(_raw_cue, dialect='ass')
                    if _protected_cue.reason or (not _protected_cue.chunks and
                                                  any(k == 'opaque' for k, _ in _protected_cue.parts)):
                        # Invalid delimiters, karaoke, vector shapes: no API call.
                        item['parts'][9] = _raw_cue
                        item['text'] = _raw_cue
                        item['_safety_skip'] = True
                        if _ev_for_cue is not None:
                            _ev_for_cue.text = _raw_cue
                        stats_skipped += 1
                        continue
                    if any(k == 'opaque' for k, _ in _protected_cue.parts):
                        item['_safe_direct'] = True
                        texts_to_translate.append(_raw_cue)
                        indices_to_translate.append(idx)
                        continue

                    # [SIGNS MOD] Ekran yazısı satırlarını işaretle → AI kısa/literal çevirir
                    if item.get('is_sign') and clean_text_for_ai:
                        clean_text_for_ai = "[SIGN] " + clean_text_for_ai

                    # ── [GARBAGE FİLTRE DEVRE DIŞI] ──────────────────────────────
                    # KALDIRILDI: Yanlış pozitif tespitler diyalog satırlarını siliyordu.
                    # Tüm satırlar API'ya gönderilir veya orijinal olarak korunur.
                    # ──────────────────────────────────────────────────────────────

                    # ── [SEGMENT MOD] Inline tag varsa segmentlere böl ────────────
                    # Tag'ler API'ya HİÇ gönderilmez — endüstri standardı yaklaşım.
                    # Metin tag sınırlarında bölünür, segmentler ⟦SEP⟧ ile birleşir,
                    # sonuçta tag'ler orijinal konumlarına programatik yerleştirilir.
                    _use_seg_mode = False
                    if _ASS_EXTRACTOR_AVAILABLE and item_tag_map:
                        # KRİTİK: _seg_split GERÇEK ASS tag'ları ister ({..} formatı).
                        # clean_text'te placeholder var (__T0__) → split_into_segments {..} bulamaz.
                        # original_text'te raw \N ve karaoke artefaktları olabilir → dosya bozulur.
                        # ÇÖZÜM: clean_text üzerindeki placeholder → gerçek tag dönüşümü yaparak
                        # "temiz ama taglı" bir metin oluştur → split_into_segments buna çalışır.
                        _seg_source = clean_text
                        for _ph, _orig_tag in item_tag_map.items():
                            _seg_source = _seg_source.replace(_ph, _orig_tag)
                        _seg_info = _seg_split(_seg_source)
                        if _seg_info['eligible'] and len(_seg_info['text_segments']) >= 1:
                            _use_seg_mode = True
                            # Tüm segmentleri ⟦SEP⟧ ile birleştir → tek batch girişi
                            _merged = _seg_merge(_seg_info['text_segments'])
                            seg_meta[idx] = {
                                'structure': _seg_info['structure'],
                                'n_segs': len(_seg_info['text_segments']),
                                'merged_text': _merged,
                            }
                            item['_seg_mode'] = True
                            texts_to_translate.append(_merged)
                            indices_to_translate.append(idx)
                            continue  # [KRİTİK] Cache/son-append atla — sadece merged text gider!
                    # ─────────────────────────────────────────────────────────────

                    # Store maps for restoration (sadece normal mod)
                    if tags: tags_map[idx] = tags
                    if item_tag_map: tag_maps[idx] = item_tag_map

                    
                    if not clean_text_for_ai or clean_text_for_ai.replace('__', '').strip() == '':
                        # Sadece tag varsa veya bossa: orijinali koru
                        # [FIX] raw_text burada tanimsiz! item["original_text"] kullan.
                        original_raw = item.get("original_text", clean_text)
                        item_tag_map = tag_maps.get(idx, {})
                        if item_tag_map:
                            item["parts"][9] = original_raw
                            item["text"] = original_raw
                        elif tags:
                            item["parts"][9] = restore_tags("", tags)
                            item["text"] = item["parts"][9]
                        continue
                        
                    # Cache Kontrolü
                    ignore_cache = translator.config.get("ignore_cache", False)
                    found_in_cache = False
                    
                    # Cache Key: normalize_cache_key() ile MD5 hash — buyuk/kucuk harf + bosluk farki artik sorun degil
                    # Ornek: 'Hello!' ve 'hello!' → ayni cache key → gereksiz API cagrisi kalmaz
                    from settings import normalize_cache_key as _nck
                    _cache_key = _nck(clean_text_for_ai)
                    if not ignore_cache and _cache_key in translation_cache:
                        cached_val = translation_cache[_cache_key]
                        
                        # [FIX KRİTİK] Boş veya çok kısa cache değeri → GEÇERSİZ!
                        # Eski merge koşusundan boş string cache'e yazılmış olabilir.
                        # Boş cache değerini geçerli sayarsak satır boş çıkıyor.
                        if not cached_val or len(cached_val.strip()) < 2:
                            found_in_cache = False
                            print(f"{Fore.YELLOW}  -> Cache ignored (empty value; içerik gizli){Style.RESET_ALL}")
                        else:
                            # Normalize for comparison
                            s_norm = clean_text_for_ai.strip().lower().replace('\n', ' ')
                            c_norm = cached_val.strip().lower().replace('\n', ' ')
                            
                            similarity = _string_similarity(s_norm, c_norm)
                            short_text = len(clean_text_for_ai) <= 4
                            is_same = (s_norm == c_norm)

                            if similarity > 0.85 and not short_text:
                                # Cache var ama çevrilmemiş gibi duruyor (>%85 benzerlik)
                                found_in_cache = False
                                print(f"{Fore.YELLOW}  -> Cache ignored (untranslated, sim={similarity:.2f}; içerik gizli){Style.RESET_ALL}")
                            elif is_same and not short_text:
                                 # Fallback strict check
                                 found_in_cache = False
                                 print(f"{Fore.YELLOW}  -> Cache ignored (exact match; içerik gizli){Style.RESET_ALL}")
                            else:
                                # Cache geçerli
                                translated_text = cached_val
                                translated_text = " ".join(translated_text.split())
                                # [FIX 1] ASS newline placeholder'larını restore et (__NL__ → \N vs.)
                                translated_text = restore_ass_newlines(translated_text)
                                _POS_PAT = r'\\(pos|move|org|clip|iclip|an[1-9])'
                                has_pos_tag = any(re.search(_POS_PAT, t) for t in tags)
                                if "\\N" not in translated_text:
                                    if prefs.get('_no_auto_split'):  # [Fix] WrapStyle=2
                                        pass
                                    elif has_pos_tag and len(translated_text) < 60:
                                        pass
                                    elif has_pos_tag:
                                        translated_text = auto_split_line(translated_text, max_len=_split_max_len, max_lines=2)
                                    else:
                                        translated_text = auto_split_line(translated_text, max_len=_split_max_len, max_lines=2)
                                
                                # Restore Tags
                                cached_tag_map = tag_maps.get(idx, {})
                                if cached_tag_map:
                                    final_text = restore_tags_from_placeholders(translated_text, cached_tag_map)
                                else:
                                    final_text = restore_tags(translated_text, tags)

                                item["parts"][9] = final_text
                                item["text"] = final_text
                                stats_translated += 1
                                found_in_cache = True
                                _report.add_cache_hit()
                    
                    if not found_in_cache and _RAPIDFUZZ_OK and _rfuzz_process and _rfuzz_key_index \
                            and len(clean_text_for_ai) >= 10 and not ignore_cache:
                        # ── [KATMAN 2] Fuzzy Cache (CAT tool standardı: ≥87% = fuzzy hit) ────────────
                        try:
                            _fuzz_m = _rfuzz_process.extractOne(
                                clean_text_for_ai,
                                _rfuzz_key_index,
                                scorer=_rfuzz.token_set_ratio,
                                score_cutoff=87.0
                            )
                            if _fuzz_m:
                                _fkey, _fscore, _ = _fuzz_m
                                _fcached = translation_cache.get(_fkey)
                                if _fcached and len(_fcached.strip()) >= 2:
                                    # Benzerlik %87+ ve çeviri doğrulaması geçti
                                    _fcs_n = _fcached.strip().lower()
                                    _fct_n = clean_text_for_ai.strip().lower()
                                    if _string_similarity(_fcs_n, _fct_n) <= 0.85:  # Çevrilmiş mi?
                                        # Yeni key'e de yaz — hit rate zaman içinde artar
                                        translation_cache[_nck(clean_text_for_ai)] = _fcached
                                        _rfuzz_key_index.append(_nck(clean_text_for_ai))
                                        # Normal cache akışına sokarak restore et
                                        cached_val = _fcached
                                        print(f"{Fore.CYAN}   [FuzzyTM] {_fscore:.0f}% hit; içerik gizli{Style.RESET_ALL}")
                                        _report.add_cache_hit()
                                        # Cache restore akışı— aynı restore path'i
                                        _fz_text = " ".join(cached_val.split())
                                        _fz_text = restore_ass_newlines(_fz_text)
                                        _fz_tag_map = tag_maps.get(idx, {})
                                        if _fz_tag_map:
                                            _fz_final = restore_tags_from_placeholders(_fz_text, _fz_tag_map)
                                        else:
                                            _fz_final = restore_tags(_fz_text, tags)
                                        item["parts"][9] = _fz_final
                                        item["text"] = _fz_final
                                        stats_translated += 1
                                        found_in_cache = True
                        except Exception:
                            pass
                        # ──────────────────────────────────────────────────────────────

                    if not found_in_cache:
                        # ── Batch öncesi ön filtre ──────────────────────────────
                        # Placeholder'ları silerek gerçek içeriği bul
                        _real_content = re.sub(r'__T\d+__|__NL__|__SL__|__HS__', '', clean_text_for_ai, flags=re.IGNORECASE).strip()

                        if not _real_content:
                            # Sadece tag var, içerik yok → API'ya gönderme, orijinal koru
                            item["parts"][9] = item.get("original_text", clean_text)
                            item["text"]     = item["parts"][9]
                            continue

                        # ── [NEW] Typesetting animasyon frame tespiti ───────────
                        # "LLLLLLLL..." gibi tek karakter tekrarı → karaoke/gradient frame
                        # Hiçbir çeviri değeri yok, API'ya gönderme.
                        _content_stripped = _real_content.strip()
                        if len(_content_stripped) >= 20:
                            _dominant_char = max(set(_content_stripped), key=_content_stripped.count)
                            _dominant_ratio = _content_stripped.count(_dominant_char) / len(_content_stripped)
                            if _dominant_ratio >= 0.85:
                                # %85'den fazlası aynı karakter → animasyon frame'i
                                item["parts"][9] = item.get("original_text", clean_text)
                                item["text"]     = item["parts"][9]
                                stats_skipped += 1
                                continue

                        # ── [NEW] Yüksek entropi / watermark string tespiti ─────
                        # Şifreli/random veri: harf-rakam-noktalama karmaşık karışımı
                        # Shannon entropy > 4.5 ve kelime sayısı < 3 → watermark
                        if len(_content_stripped) >= 60:
                            import math as _math
                            _freq = {}
                            for _c in _content_stripped:
                                _freq[_c] = _freq.get(_c, 0) + 1
                            _entropy = -sum(
                                (_v / len(_content_stripped)) * _math.log2(_v / len(_content_stripped))
                                for _v in _freq.values()
                            )
                            _word_count = len(re.findall(r'[a-zA-Z]{3,}', _content_stripped))
                            _special_ratio = len(re.findall(r'[^a-zA-Z0-9\s]', _content_stripped)) / len(_content_stripped)
                            if _entropy > 4.5 and _word_count < 5 and _special_ratio > 0.15:
                                # Random/encrypted watermark → orijinal koru, çevirme
                                item["parts"][9] = item.get("original_text", clean_text)
                                item["text"]     = item["parts"][9]
                                stats_skipped += 1
                                continue
                        # ────────────────────────────────────────────────────────

                        # Çevrilecek listeye ekle
                        texts_to_translate.append(clean_text_for_ai)
                        indices_to_translate.append(idx)

                # 2. Toplu Çeviri
                if texts_to_translate:
                    try:
                        _report.add_batch()
                        _report.add_translated(len(texts_to_translate))

                        # ── Batch-specific terminology only ───────────────────
                        _patf_orig_ctx = translator._additional_context
                        _batch_context_applied = False
                        _base_ctx = _patf_orig_ctx or ''
                        _base_lines, _skip_old_terms = [], False
                        for _ctx_line in _base_ctx.splitlines():
                            if 'ONAYLANMIŞ TERİMLER' in _ctx_line:
                                _skip_old_terms = True
                                continue
                            if _skip_old_terms:
                                if _ctx_line.strip() and set(_ctx_line.strip()) <= {'─', '-', '_'}:
                                    _skip_old_terms = False
                                continue
                            _base_lines.append(_ctx_line)
                        _base_ctx = '\n'.join(_base_lines)
                        # Remove stale Fandom block before adding this batch's subset.
                        _base_ctx = re.sub(
                            r'SERIES REFERENCE[^\n]*\n(?:  [^\n]*\n)*', '', _base_ctx
                        ).strip()
                        _batch_contexts = [_base_ctx] if _base_ctx else []
                        try:
                            _current_glossary_key = tuple(str(value if value is not None else '').casefold() for value in (
                                prefs.get('media_title', '') or prefs.get('series_title', ''),
                                prefs.get('media_type', 'anime'), prefs.get('season'),
                                prefs.get('season_title'), prefs.get('manual_title'),
                                prefs.get('media_year'), prefs.get('media_source'),
                                bool(prefs.get('_skip_unverified_media_enrichment')),
                            ))
                            _identity_is_current = (
                                prefs.get('use_fandom_glossary', True)
                                and prefs.get('_glossary_context_key') == _current_glossary_key
                            )
                            if _identity_is_current:
                                from termbase_manager import build_termbase_batch_injection
                                _tb_batch = build_termbase_batch_injection(
                                    prefs.get('_tb_data') or {},
                                    [_visible_text(t) for t in texts_to_translate],
                                    max_chars=900,
                                )
                                if _tb_batch:
                                    _batch_contexts.append(_tb_batch)

                                _active_terms = prefs.get('_active_terms') or {}
                                if _active_terms:
                                    from glossary_prescanner import build_active_injection as _patf_inject
                                    _fandom_batch = _patf_inject(
                                        active_terms=_active_terms,
                                        batch_lines=[_visible_text(t) for t in texts_to_translate],
                                        title=prefs.get('media_title', '') or prefs.get('series_title', ''),
                                        max_chars=900,
                                    )
                                    if _fandom_batch:
                                        _batch_contexts.append(_fandom_batch)
                        except Exception as _batch_glossary_err:
                            record("worker_error", level="WARNING", stage="termbase", exc=_batch_glossary_err)

                        # ── Diyalog Sürekliliği (Sliding Window + Sen/Siz Kilidi) ──
                        _cont_tracker = prefs.get('_continuity_tracker_inst')
                        if _cont_tracker is None:
                            try:
                                from processor.dialogue_continuity import ContinuityTracker as _CT
                                _cont_tracker = _CT()
                                prefs['_continuity_tracker_inst'] = _cont_tracker
                            except Exception:
                                _cont_tracker = False
                                prefs['_continuity_tracker_inst'] = False
                        if _cont_tracker:
                            try:
                                _batch_speakers = [
                                    str(chunk[idx_i].get('actor') or '').strip()
                                    for idx_i in indices_to_translate
                                ]
                                _cont_blk = _cont_tracker.build_continuity_block(
                                    next_speakers=[s for s in _batch_speakers if s] or None,
                                    max_chars=420,
                                )
                                if _cont_blk:
                                    _batch_contexts.append(_cont_blk)
                            except Exception:
                                pass

                        _merged_ctx = '\n\n'.join(block for block in _batch_contexts if block).strip()
                        if _merged_ctx != (_patf_orig_ctx or ''):
                            translator.set_additional_context(_merged_ctx or None)
                            _batch_context_applied = True
                        # ──────────────────────────────────────────────────────

                        # Enforce the boundary even for alternate translator
                        # implementations (test doubles, rescue adapters, etc.).
                        try:
                            results = _translate_safe_cues(
                                _flight_translate_batch, texts_to_translate,
                                dialect='ass',
                                max_chunks=min(20, max(1, _ui_batch_size)),
                                max_bytes=max_bytes,
                                whole_sentence_inline=True,
                            )
                        finally:
                            # Restore even when the original context was empty; never leak
                            # a previous batch's terms into a later request.
                            if _batch_context_applied:
                                translator.set_additional_context(_patf_orig_ctx)

                        
                        # Sliding context güncelle (sonraki batch için sen/siz + sahne devamlılığı)
                        if _cont_tracker and results:
                            try:
                                _rec_en = texts_to_translate[:len(results)]
                                _rec_tr = results[:len(_rec_en)]
                                _rec_sp = [str(chunk[idx_i].get('actor') or '').strip() for idx_i in indices_to_translate[:len(_rec_en)]]
                                _cont_tracker.record_batch(_rec_en, _rec_tr, speakers=_rec_sp)
                            except Exception:
                                pass

                        # [FIX] Güvenli index erişimi: result listesi batch'ten kısa gelebilir
                        result_count = min(len(results), len(indices_to_translate))
                        
                        # [DEBUG] Batch sonucu kontrolü
                        if len(results) != len(indices_to_translate):
                            print(f"{Fore.RED}   [!] UYARI: Batch beklenti={len(indices_to_translate)} sonuç={len(results)} — {len(indices_to_translate)-len(results)} satır YOK!{Style.RESET_ALL}")
                        
                        for i in range(result_count):
                            res = results[i]
                            original_idx = indices_to_translate[i]
                            item = chunk[original_idx]
                            original_text_ai = texts_to_translate[i]

                            if chunk[original_idx].get('_safe_direct'):
                                # The model saw only human dialogue fragments.
                                # Keep source timing, ASS syntax and inline tag
                                # positions exactly; no fuzzy tag restoration.
                                _safe_item = chunk[original_idx]
                                if res and res != original_text_ai and _same_control_spans(original_text_ai, res):
                                    # Akıllı Türkçe \N satır bölme (yalnızca uzun düz diyaloglarda, ASS tag'leri %100 korunur)
                                    if not _safe_item.get('is_sign') and r'\N' not in res and '{' not in res and len(res) > 46:
                                        try:
                                            from processor.turkish_subtitle_polish import smart_wrap_turkish_ass as _wrap_tr
                                            _wrapped = _wrap_tr(res, max_line_chars=46)
                                            if _wrapped and _same_control_spans(original_text_ai, _wrapped):
                                                res = _wrapped
                                        except Exception:
                                            pass
                                    _safe_item['parts'][9] = res
                                    _safe_item['text'] = res
                                    _safe_ev = _safe_item.get('_pysubs2_ev')
                                    if _safe_ev is not None:
                                        _safe_ev.text = res
                                    _safe_item['_batch_translated'] = True
                                    stats_translated += 1
                                else:
                                    stats_skipped += 1
                                pbar.update(1)
                                continue

                            # ── [SEGMENT MOD RESULT] ─────────────────────────────────────────
                            # Bu idx segment modundaysa → ⟦SEP⟧ ile ayır, tag'lerle yeniden birleştir
                            if original_idx in seg_meta and res:
                                _sm = seg_meta[original_idx]
                                _translated_segs = _seg_split_result(res, _sm['n_segs'])
                                _rejoined = _seg_rejoin(_translated_segs, _sm['structure'])
                                # [KRİTİK] Literal Python newline → ASS \N dönüşümü!
                                # AI bazen çeviri içine \n koyar → ASS satırını fiziksel ikiye böler
                                # → Subtitle Edit "zaman kodu okuma hatası" verir (satır bozulur).
                                _rejoined = _rejoined.replace('\r\n', r'\N').replace('\r', r'\N').replace('\n', r'\N')
                                # Çift \N\N → tek \N (temizlik)
                                import re as _re_nl
                                _rejoined = _re_nl.sub(r'(\\N){2,}', r'\\N', _rejoined)
                                _item = chunk[original_idx]
                                # [FIX] AI seg modda \\N yerine __ASSNL__ yazabilir — temizle
                                _rejoined = (_rejoined
                                             .replace('__ASSNL__', r'\N')
                                             .replace('__ASSn__',  r'\n')
                                             .replace('__ASSh__',  r'\h'))
                                _item['parts'][9] = _rejoined
                                _item['text'] = _rejoined
                                # ── [KRİTİK DÜZELTME] pysubs2 ev.text DOĞRUDAN güncelle ────────
                                # Dosya pysubs2 üzerinden yazılıyor: _ev.text → dosyaya gidiyor.
                                # Sadece parts[9] / item['text'] güncellemek YETERSİZ —
                                # _pysubs2_ev güncellenmezse orijinal İngilizce metin dosyaya yazılır!
                                _pysubs2_ev_seg = _item.get('_pysubs2_ev')
                                if _pysubs2_ev_seg is not None:
                                    _pysubs2_ev_seg.text = _rejoined
                                _item['_batch_translated'] = True  # Rescue pass bu satırı atlar
                                # ────────────────────────────────────────────────────────────────
                                stats_translated += 1
                                pbar.update(1)
                                # Translation cache'e de yaz (birleşik segment → birleşik çeviri)
                                from settings import normalize_cache_key as _nck2
                                translation_cache[_nck2(_sm['merged_text'])] = res
                                continue
                            # ─────────────────────────────────────────────────────────────────

                            # ── JAPONCA ZAMİR TEMİZLEYİCİ ──────────────────────────────────
                            # Gemini prompt kuralına rağmen bazen "boku", "ore" gibi kelimeler
                            # Türkçe çıktının başına yapıştırıyor. Kod tarafında temizle.
                            if res:
                                # Cümle başında zamir → kaldır (Ben zaten Türkçede özne belirtilmez)
                                res = re.sub(
                                    r'(?i)^(boku|ore|watashi|atashi|ware|washi|omae|kisama)\s+',
                                    '', res
                                ).strip()
                                # Büyük harfle cümle başında → kaldır
                                res = re.sub(
                                    r'(?i)^(Boku|Ore|Watashi|Atashi)([,!.]\s*)',
                                    r'\2', res
                                ).strip()
                                # '__NL__' sonrası (yeni satır başı) → kaldır
                                res = re.sub(
                                    r'(?i)(__NL__|__SL__)\s*(boku|ore|watashi|atashi)\s+',
                                    r'\1 ', res
                                ).strip()
                                # [SIGN] öneki AI çıktısında kalırsa temizle
                                if res.startswith('[SIGN]') or res.startswith('[sign]'):
                                    res = re.sub(r'^\[SIGN\]\s*', '', res, flags=re.IGNORECASE).strip()
                                # Temizleme boş bıraktıysa orijinali geri al
                                if not res.strip():
                                    res = results[i]
                            # ─────────────────────────────────────────────────────────

                            # ── KALİTE KONTROLÜ: Şüpheli çıktıları yakala → single-line retry ──
                            _quality_fail_reason = None
                            _tb_missed = []   # Adım 4'te retry hint için kullanılacak

                            # 1. Çıktıda Japonca/Çince karakter var → çeviri başarısız
                            if res and re.search(r'[\u3040-\u30ff\u3400-\u9fff]', res):
                                _quality_fail_reason = f"Japonca karakter çıktıda ({res[:30]})"
                                _report.add_quality_flag("jp_chars", original_text_ai, res[:60])

                            # 2. Kaynak uzun ama çıktı çok kısa → anlamsız / kesilmiş
                            elif res and not _quality_fail_reason:
                                # [FIX] [SIGN] prefix ve __T0__ placeholder'ları kelime sayımından çıkar
                                # "{\fnDroid\pos(726,...)}l" gibi sign satırlardaki tag içeriği sayılmasın
                                _src_for_count = re.sub(r'^\[SIGN\]\s*', '', original_text_ai, flags=re.IGNORECASE)
                                _src_for_count = re.sub(r'__(?:T\d+|NL|SL|HS)__', ' ', _src_for_count, flags=re.IGNORECASE)
                                _src_for_count = re.sub(r'\{[^}]*\}', ' ', _src_for_count)  # Ham ASS {tag} bloklarını soy
                                _src_for_count = _src_for_count.strip()
                                src_words = len(_src_for_count.split())
                                res_words = len(res.split())
                                if src_words >= 5 and res_words <= 1:
                                    _quality_fail_reason = f"Çok kısa çıktı ({res_words} kelime / {src_words} kelime kaynak)"
                                    _report.add_quality_flag("too_short", original_text_ai, f"{res_words}kw/{src_words}kw")

                            # 3. [YENİ] Termbase uyum kontrolü — EN→TR karşılığı yanlış/eksik
                            # Karakterler kategorisi MUAF (karakter isimleri çevrilmez zaten).
                            # Signs satırları da muaf (genellikle grafik/sinyal — terim içermez).
                            _is_sign_for_tb = chunk[original_idx].get('is_sign', False) if original_idx < len(chunk) else False
                            if res and not _quality_fail_reason and not _is_sign_for_tb:
                                try:
                                    _tb_lu = _build_tb_lookup_from_prefs(prefs)
                                    if _tb_lu:
                                        _tb_ok, _tb_missed = _check_termbase_compliance(
                                            original_text_ai, res, _tb_lu
                                        )
                                        if not _tb_ok and _tb_missed:
                                            _quality_fail_reason = (
                                                f"Terim kaçırıldı: "
                                                f"{_tb_missed[0][0]} → {_tb_missed[0][1]}"
                                            )
                                            _report.add_quality_flag(
                                                "term_miss",
                                                original_text_ai,
                                                f"{_tb_missed[0][0]}≠{_tb_missed[0][1]}"
                                            )
                                except Exception:
                                    pass  # Termbase hatası çeviriyi durdurmasın

                            if _quality_fail_reason:
                                print(f"{Fore.YELLOW}   [⚠ Kalite] Tek satır retry: {_quality_fail_reason}{Style.RESET_ALL}")
                                try:
                                    # Terim miss ise — retry prompt'una hint ekle (Adım 4)
                                    if _tb_missed:
                                        _hint = "TERIM ZORUNLU: " + "; ".join(
                                            f"{e}={t}" for e, t in _tb_missed[:5]
                                        )
                                        _orig_add_ctx = getattr(translator, '_additional_context', '') or ''
                                        _hint_ctx = (_orig_add_ctx + "\n\n" + _hint).strip()
                                        translator.set_additional_context(_hint_ctx)
                                        try:
                                            _sq = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                        finally:
                                            # No prompt context must leak into a later cue.
                                            translator.set_additional_context(_orig_add_ctx)
                                    else:
                                        _sq = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                    if _sq and _sq[0].strip():
                                        _new_res = _sq[0]
                                        if re.search(r'[぀-ヿ㐀-鿿]', _new_res):
                                            print(f"{Fore.CYAN}     [Kalite] Retry başarısız (Japonca var) → orijinal korundu{Style.RESET_ALL}")
                                        elif _tb_missed:
                                            _retry_ok, _ = _check_termbase_compliance(original_text_ai, _new_res, _tb_lu)
                                            if not _retry_ok:
                                                print(f"{Fore.CYAN}     [Kalite] Retry terimi yine içeremedi → orijinal korundu{Style.RESET_ALL}")
                                            else:
                                                res = _new_res
                                                print(f"{Fore.GREEN}     [Kalite] Retry başarılı (içerik gizli){Style.RESET_ALL}")
                                        else:
                                            res = _new_res
                                            print(f"{Fore.GREEN}     [Kalite] Retry başarılı (içerik gizli){Style.RESET_ALL}")
                                except ProviderHalt:
                                    raise
                                except Exception:
                                    pass  # Retry başarısız → mevcut res ile devam
                            # ────────────────────────────────────────────────────────


                            # ── ARDIŞIK BENZERLİK KONTROLÜ ──────────────────────────
                            # Çeviri önceki satırın çevirisine çok benziyorsa (>0.82)
                            # VE kaynak satırlar birbirinden farklıysa (<0.45)
                            # → AI muhtemelen önceki cümleyi tekrar çevirdi → retry.
                            # [FIX] Signs satırları (ekran yazısı) bu kontrolden MUAF:
                            # Özel isimler/yer adları doğası gereği aynı kalır — dialog akışıyla ilgisiz.
                            _is_sign_item = chunk[original_idx].get('is_sign', False) if original_idx < len(chunk) else False
                            if res and not _quality_fail_reason and i > 0 and not _is_sign_item:
                                _prev_tr  = chunk[original_idx - 1].get("_translated_text", "") if original_idx > 0 else ""
                                _prev_src = texts_to_translate[i - 1]
                                if _prev_tr and _prev_src:
                                    _src_sim = difflib.SequenceMatcher(
                                        None,
                                        _strip_for_sim(original_text_ai),
                                        _strip_for_sim(_prev_src)
                                    ).ratio()
                                    _tr_sim = difflib.SequenceMatcher(
                                        None,
                                        res.strip().lower(),
                                        _prev_tr.strip().lower()
                                    ).ratio()
                                    if _tr_sim > 0.82 and _src_sim < 0.45:
                                        _sim_fixed_flag = False  # retry sonrası güncellenecek
                                        print(f"{Fore.YELLOW}   [⚠ Tekrar] Çeviriler çok benzer "
                                              f"(TR={_tr_sim:.2f}, SRC={_src_sim:.2f}) → retry...{Style.RESET_ALL}")
                                        print("     Önceki / şimdiki çeviri gizli")
                                        try:
                                            _retry_r = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                            if _retry_r and _retry_r[0].strip():
                                                _r_sim2 = difflib.SequenceMatcher(
                                                    None,
                                                    _retry_r[0].strip().lower(),
                                                    _prev_tr.strip().lower()
                                                ).ratio()
                                                if _r_sim2 < _tr_sim:
                                                    res = _retry_r[0]
                                                    _sim_fixed_flag = True
                                                    print(f"{Fore.GREEN}     [Tekrar-Retry OK] İçerik gizli{Style.RESET_ALL}")
                                                else:
                                                    print(f"{Fore.CYAN}     [Tekrar-Retry] Retry da benzer → mevcut korundu.{Style.RESET_ALL}")
                                        except ProviderHalt:
                                            raise
                                        except Exception:
                                            pass
                            # Ardışık benzerlik raporuna kaydet
                            if "_sim_fixed_flag" in dir():
                                try:
                                    _report.add_consecutive_sim(
                                        _prev_tr, res, _tr_sim, _src_sim, _sim_fixed_flag
                                    )
                                except Exception: pass
                                del _sim_fixed_flag
                            # Bir sonraki satır için bu çeviriyi sakla
                            chunk[original_idx]["_translated_text"] = res
                            # ────────────────────────────────────────────────────────

                            # [FIX KRİTİK] API boş sonuç dönerse → RETRY tetikle
                            # [FIX 402] translate_batch 402 erken çıkışında orijinal metni döndürür
                            # (res == original_text_ai) → bu boş değil, sadece çevrilmemiş
                            # Similarity kontrolüne bırak, "boş sonuç" sayma.
                            _res_is_original = (res and res.strip() == original_text_ai.strip())
                            if not res or len(res.strip()) < 2:
                                print(f"{Fore.YELLOW}   [!] BOŞ SONUÇ (batch): idx={original_idx}; içerik gizli{Style.RESET_ALL}")
                                _empty_result = True
                            elif _res_is_original:
                                # 402 erken çıkış: orijinal döndü → similarity=1.0 olacak, normal retry yolu
                                _empty_result = False
                            else:
                                _empty_result = False

                            # CACHE YAZMA KONTROLÜ
                            # Similarity hesabı: __Txx__ placeholder ve TitleCase isimler çıkar
                            # Aksi halde 'Stay calm, Natsuki Subaru' vs 'Sakin ol, Natsuki Subaru'
                            # placeholder + isim benzerliği yüzünden yanlış yüksek sim çıkıyor.
                            def _strip_for_sim(t: str) -> str:
                                # Case-insensitive: __T0__ ve __t0__ her ikisini de temizle
                                t = re.sub(r'__[Tt]\d+__|__NL__|__SL__|__HS__', ' ', t, flags=re.IGNORECASE)
                                # [SIGN], [OP], [ED] gibi prefix'leri temizle
                                # Aksi halde "[SIGN] Do you know what time" vs "Do you know what time"
                                # similarity = 0.84 → retry tetiklenmiyor → Ingilizce kabul!
                                t = re.sub(r'^\s*\[[A-Z][A-Z0-9]*\]\s*', '', t, flags=re.IGNORECASE)
                                t = re.sub(r'\b[A-Z][a-z]{1,}\b', '', t)  # TitleCase kelimeler (isimler)
                                t = re.sub(r'\s+', ' ', t).strip().lower()
                                return t

                            s_norm = _strip_for_sim(original_text_ai)
                            r_norm = _strip_for_sim(res)

                            # PLACEHOLDER-DOMINANT CHECK:
                            # Orijinal metin tamamen placeholder + tek kelimeyse
                            # (örn: __T0__Beater, {\pos(x,y)}OK) → AI bunu korursa doğru davranış.
                            # Similarity 1.0 görünse de retry gereksiz — direkt atla.
                            _orig_no_ph = re.sub(r'__(?:[Tt]\d+|NL|SL|HS)__', '', original_text_ai, flags=re.IGNORECASE).strip()
                            _orig_word_count = len(_orig_no_ph.split()) if _orig_no_ph else 0
                            _has_placeholder = bool(re.search(r'__[Tt]\d+__', original_text_ai, re.IGNORECASE))
                            _ai_ph_count = len(re.findall(r"__[Tt]\d+__", original_text_ai, re.IGNORECASE))
                            _skip_due_to_placeholder = (
                                _has_placeholder and (
                                    # [FIX] <= 2 → <= 1: "__T0__ Hello" gibi tag+kelime
                                    # artik atlanmiyor (2-kelimeli diyaloglar kaybediliyordu)
                                    _orig_word_count <= 1 or
                                    (_orig_word_count <= 6 and _ai_ph_count >= _orig_word_count - 1)
                                )
                            )

                            # Temizleme sonrası boşsa orijinal normalize ile karşılaştır
                            if not s_norm or not r_norm:
                                s_norm = original_text_ai.strip().lower().replace('\n', ' ')
                                r_norm = res.strip().lower().replace('\n', ' ')
                            # [rapidfuzz] difflib yerine token_set_ratio — kelime sırası farklı bile doğru
                            if _RAPIDFUZZ_OK:
                                similarity = _rfuzz.token_set_ratio(s_norm, r_norm) / 100.0
                            else:
                                similarity = _string_similarity(s_norm, r_norm)

                            # [FIX KRİTİK] should_retry sıfırla — her item için, rapidfuzz/difflib bağımsız
                            should_retry = False

                            # [FIX] Boş sonuç → doğrudan retry tetikle
                            if _empty_result:
                                should_retry = True
                                _censored_result = False
                                print(f"{Fore.YELLOW}     [!] Boş sonuç → retry tetikleniyor (içerik gizli){Style.RESET_ALL}")
                            # A masked reply may reflect the source or a provider
                            # restriction. Preserve it for user review, but never
                            # rephrase, rotate keys, or retry solely to unmask it.
                            elif has_censored_content(res):
                                should_retry = False
                                _censored_result = False
                                _report.add_quality_flag("censored", original_text_ai, res[:60])
                                print(f"{Fore.YELLOW}     [!] Maskeli çıktı; otomatik tekrar denenmedi (içerik gizli){Style.RESET_ALL}")
                            # [MEVCUT] İngilizce kaldıysa retry
                            # _skip_due_to_placeholder: sadece tag+tek_kelime → AI doğru davrandı, atla
                            elif similarity > 0.85 and not _skip_due_to_placeholder:
                                _censored_result = False
                                # [FIX5] Onomatope/kisa unlem: 'Oh uh urgh...' gibi satirlar
                                # dogasi geregi TR/EN'de benzer ses → sim=1.00 normal
                                # NOT: 'hey' listeden CIKARTILDI — 'Hey, Mother?' gibi
                                # gercek diyaloglari yanlis engelliyor.
                                _ONOMA_WORDS = frozenset(['oh','ah','uh','um','hmm','ow','ugh','urgh','err','eww','hm','huh','mhm','shh','aah','ooh'])
                                _words_in_text = re.findall(r'[a-zA-Z]+', original_text_ai.lower())
                                _all_onoma = all(w in _ONOMA_WORDS for w in _words_in_text)
                                _is_short_onoma = (
                                    len(original_text_ai.strip()) <= 20 and
                                    len(original_text_ai.split()) <= 4 and
                                    similarity >= 0.99 and
                                    bool(_words_in_text) and
                                    _all_onoma
                                )
                                if _is_short_onoma:
                                    should_retry = False
                                    print(f"{Fore.CYAN}     [Info] Onomatope, retry atlanıyor (içerik gizli){Style.RESET_ALL}")
                                else:
                                    should_retry = True
                                clean_s = re.sub(r'[^\w\s]', '', s_norm).strip()
                                words_list = clean_s.split()
                                word_count = len(words_list)

                                if word_count <= 1:
                                    # Tek kelime: isim/unlem olabilir, retry gereksiz
                                    should_retry = False
                                    if len(clean_s) >= 2:
                                        print(f"{Fore.CYAN}     [Info] Tek kelime/isim, retry atlaniyor: '{clean_s}'{Style.RESET_ALL}")
                                # [FIX] Kisa Signs satirlari: kismî/animasyon metni
                                # Bunlari agresif retry'a sokma — AI zaten yapamiyor.
                                elif word_count <= 4 and item.get('is_sign'):
                                    should_retry = False
                                    print(f"{Fore.CYAN}     [Info] Kisa Signs satiri ({word_count}k), retry atlaniyor (içerik gizli){Style.RESET_ALL}")
                                elif words_list:
                                    # TitleCase isim listesi kontrolü KALDIRILDI.
                                    # Yerine: Fandom Glossary kelime seti ile kontrol
                                    # Satırdaki tüm kelimeler bilinen özel isim/terimse
                                    # → AI doğru davrandı (değiştirmedi) → retry GEREKSİZ
                                    _fandom_set = prefs.get('_fandom_terms_set') if prefs else None
                                    if _fandom_set and words_list:
                                        _src_words = set(re.findall(r'[a-zA-ZÀ-ɏ]+', original_text_ai.lower()))
                                        if _src_words and _src_words.issubset(_fandom_set):
                                            should_retry = False
                                            print(f"{Fore.CYAN}     [Info] Glossary özel isim satırı, retry atlanıyor (içerik gizli){Style.RESET_ALL}")
                                    # Diğer her durumda → retry yap (should_retry zaten True)

                                # Romanize Japonca şarkı sözü tespiti:
                                # Sim=1.0, AI değiştirmedi + romaji → AI doğru bıraktı, retry atla.
                                if should_retry:
                                    _romaji_chk = re.sub(
                                        r'__(?:[Tt]\d+|NL|SL|HS)__', '', original_text_ai,
                                        flags=re.IGNORECASE
                                    ).strip()
                                    _romaji_is_jp = False
                                    if prefs and prefs.get('content_detect', True) and _CONTENT_DETECTOR_OK:
                                        _cd_act, _, _ = _cd_classify_event(_romaji_chk, style_name if 'style_name' in dir() else '')
                                        _romaji_is_jp = _cd_act in ('skip_romaji', 'skip_karaoke_jp', 'skip_japanese')
                                    else:
                                        _romaji_is_jp = is_romaji_text(_romaji_chk)
                                    if _romaji_chk and _romaji_is_jp:
                                        should_retry = False
                                        print(f"{Fore.CYAN}     [Info] Romaji sarki/lyric -> retry atlaniyor (içerik gizli){Style.RESET_ALL}")
                            else:
                                _censored_result = False


                            if should_retry:
                                _retry_reason = 'Boş sonuç' if _empty_result else ('Sansürlü çeviri' if _censored_result else f'Sim={similarity:.2f}')
                                print(f"{Fore.YELLOW}  -> Retry başlıyor ({_retry_reason}); içerik gizli{Style.RESET_ALL}")
                                
                                max_sub_retries = 3
                                retry_succeeded = False
                                for attempt in range(1, max_sub_retries + 1):
                                    # [FIX] Boş sonuç için 2sn, benzerlik/sansür için 3sn
                                    _retry_wait = 2 if _empty_result else 3
                                    print(f"{Fore.YELLOW}     [Retry {attempt}/{max_sub_retries}] {_retry_wait}sn bekleniyor...{Style.RESET_ALL}")
                                    time.sleep(_retry_wait)
                                    
                                    try:
                                        retry_res_list = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                        if retry_res_list:
                                            retry_res = retry_res_list[0]
                                            
                                            # [FIX] Boş sonuç + 402 orijinal dönüş + Sansür kontrolü retry içinde de
                                            if not retry_res or len(retry_res.strip()) < 2:
                                                print(f"{Fore.RED}     [Retry {attempt}] Yine boş sonuç!{Style.RESET_ALL}")
                                                break
                                            if retry_res.strip() == original_text_ai.strip():
                                                # 402 erken çıkış: API hâlâ kota limitinde
                                                print(f"{Fore.RED}     [Retry {attempt}] 402 kota: orijinal döndü, daha fazla bekleme yok.{Style.RESET_ALL}")
                                                break  # Tüm key'ler 402'de, devam etmenin anlamı yok
                                            
                                            if has_censored_content(retry_res):
                                                print(f"{Fore.RED}     [Retry {attempt}] Maskeli yanıt; otomatik yeniden deneme durdu (içerik gizli){Style.RESET_ALL}")
                                                break  # [FIX] continue → break: sadece retry döngüsünü kır
                                            
                                            r_retry_norm = _strip_for_sim(retry_res)
                                            _s_norm_retry = _strip_for_sim(original_text_ai) or s_norm
                                            if not r_retry_norm:
                                                r_retry_norm = retry_res.strip().lower().replace('\n', ' ')
                                            retry_sim = _string_similarity(_s_norm_retry, r_retry_norm)
                                            retry_words = re.sub(r'[^\w\s]', '', retry_res.strip().lower()).strip().split()
                                            # [FIX] Verifier entegrasyonu: sadece similarity eşiği yerine
                                            # _verify_translation ile kalite + glossary bilinciyle kontrol
                                            if _VERIFIER_AVAILABLE:
                                                # Hedef dile göre doğrulama
                                                # (seçili dil ne ise o dilde
                                                #  çevrildi mi kontrolü — "uyku
                                                #  modu"/wrong-language fix)
                                                _tgt_code = 'tr'
                                                try:
                                                    if prefs:
                                                        from lang_registry import resolve_code as _rc
                                                        _tgt_code = _rc(prefs.get('target_language_code')
                                                                        or prefs.get('target_lang'), 'tr')
                                                except Exception:
                                                    _tgt_code = 'tr'
                                                try:
                                                    from lang_detector import language_score as _tr_sc
                                                except ImportError:
                                                    def _tr_sc(t, _l='tr'): return 0.5
                                                _vr = _verify_translation(
                                                    original_text_ai,
                                                    retry_res,
                                                    lang_score=_tr_sc(retry_res, _tgt_code),
                                                    known_terms=prefs.get('_fandom_terms_set') if prefs else None,
                                                    target_lang=_tgt_code,
                                                )
                                                retry_success = _vr.is_valid or len(retry_words) <= 1
                                                if not retry_success:
                                                    print(f"{Fore.YELLOW}     [Verifier] Retry {attempt} geçersiz: {_vr.reason} (skor={_vr.score:.2f}){Style.RESET_ALL}")
                                            else:
                                                # Verifier yok → eski eşik mantığı
                                                retry_success = (retry_sim <= 0.85 or len(retry_words) <= 1)
                                            
                                            if retry_success:
                                                print(f"{Fore.GREEN}     [Basarili!] Retry {attempt}; içerik gizli{Style.RESET_ALL}")
                                                res = retry_res
                                                translation_cache[_nck(original_text_ai)] = res
                                                retry_succeeded = True
                                                _report.add_retry(original_text_ai, _retry_reason, succeeded=True, result_text=res)
                                                break
                                            else:
                                                print(f"{Fore.RED}     [Retry {attempt}] Hala İngilizce (Sim={retry_sim:.2f}){Style.RESET_ALL}")
                                                if retry_sim < similarity:
                                                    res = retry_res
                                                    similarity = retry_sim
                                    except ProviderHalt:
                                        raise
                                    except Exception as retry_err:
                                        print(f"{Fore.RED}     [Hata] Retry {attempt} başarısız ({type(retry_err).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
                                
                                if not retry_succeeded:
                                    _report.add_retry(original_text_ai, _retry_reason, succeeded=False)
                                    # [FIX KRİTİK] Satır satır fallback modu
                                    # 3 retry da başarısız → satırı TEK BAŞINA gönder
                                    print(f"{Fore.YELLOW}     [!] Tüm retry'lar başarısız → SATIR SATIR MOD deniyor (içerik gizli){Style.RESET_ALL}")
                                    try:
                                        time.sleep(3)
                                        single_result = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                        if single_result and single_result[0] and len(single_result[0].strip()) >= 2:
                                            single_res = single_result[0]
                                            s2_norm = single_res.strip().lower()
                                            s2_strip = _strip_for_sim(single_res)
                                            s_strip   = _strip_for_sim(original_text_ai) or s_norm
                                            if not s2_strip:
                                                s2_strip = single_res.strip().lower()
                                            if _string_similarity(s_strip, s2_strip) <= 0.85:
                                                # Gerçekten çevrilmiş!
                                                res = single_res
                                                # ── [FIX] <br /> HTML tag temizleyici ────────────────────────────────
                                                # AI bazen \N yerine HTML <br /> tag'i uretir → ASS'de ham yazı cikiyor
                                                # <br />, <br/>, <BR />, <BR> varyantlarını temizle veya \N'e dönüştür
                                                res = re.sub(r'(?i)(<br\s*/?>\s*)+', r'\\N', res)  # tüm br varyantları → \N
                                                # ─────────────────────────────────────────────────────────────────────
                                                # [FIX 1] ASS newline placeholder'larını restore et (__NL__ → \N vs.)
                                                # Bu adım auto_split'ten ÖNCE olmalı — \N varsa bölme atlanır.
                                                # restore_ass_newlines() artık kendi içinde \N\N dedup yapıyor.
                                                res = restore_ass_newlines(res)
                                                # [FIX EKLENTI] Tüm kaynaklardan gelen çift \N son güvence olarak sil
                                                res = re.sub(r'(\\N){2,}', r'\\N', res)
                                                translation_cache[_nck(original_text_ai)] = res
                                                retry_succeeded = True
                                                print(f"{Fore.GREEN}     [Satır Satır OK] İçerik gizli{Style.RESET_ALL}")
                                            else:
                                                print(f"{Fore.RED}     [Satır Satır] Hala İngilizce — API rotasyonu deneniyor...{Style.RESET_ALL}")
                                                res = item.get('original_text', original_text_ai)
                                        else:
                                            print(f"{Fore.RED}     [Satır Satır] Boş/başarısız — API rotasyonu deneniyor...{Style.RESET_ALL}")
                                            res = item.get('original_text', original_text_ai)
                                    except ProviderHalt:
                                        raise
                                    except Exception as sf_err:
                                        print(f"{Fore.RED}     [Satır Satır Hata] ({type(sf_err).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
                                        res = item.get('original_text', original_text_ai)

                                    # ── [YENİ] API KEY ROTASYON FALLBACK ─────────────────────────────
                                    # Satır satır da çevrilemeyen satır için farklı bir key dene.
                                    # Başarılı olursa kabul et, ardından ESKİ KEY'E geri dön.
                                    if not retry_succeeded and hasattr(translator, 'key_manager') and translator.key_manager:
                                        _km = translator.key_manager
                                        # Mevcut key'i kaydet (geri dönmek için)
                                        _current_idx_before = _km.current_index
                                        _original_key = getattr(translator, 'selected_key', None)
                                        # Farklı key al
                                        _alt_key = _km.rotate_key()
                                        _tried_alt = _alt_key and _alt_key != _original_key
                                        if _tried_alt:
                                            print(f"{Fore.CYAN}     [KEY ROT] Farklı key deneniyor (değeri gizli){Style.RESET_ALL}")
                                            try:
                                                time.sleep(3)
                                                # simple_mode'da selected_key'i geçici değiştir
                                                if translator.simple_mode:
                                                    translator.selected_key = _alt_key
                                                _rot_result = _flight_translate_batch([original_text_ai], retry_attempt=1)
                                                if _rot_result and _rot_result[0] and len(_rot_result[0].strip()) >= 2:
                                                    _rot_res = _rot_result[0]
                                                    _rot_strip = _strip_for_sim(_rot_res)
                                                    _src_strip  = _strip_for_sim(original_text_ai) or original_text_ai.lower()
                                                    if not _rot_strip:
                                                        _rot_strip = _rot_res.strip().lower()
                                                    if _string_similarity(_src_strip, _rot_strip) <= 0.85:
                                                        # Farklı key başardı!
                                                        res = _rot_res
                                                        translation_cache[_nck(original_text_ai)] = res
                                                        retry_succeeded = True
                                                        print(f"{Fore.GREEN}     [KEY ROT OK] Farklı key başarılı; çeviri içeriği gizli{Style.RESET_ALL}")
                                                    else:
                                                        print(f"{Fore.RED}     [KEY ROT] Farklı key de başaramadı — orijinal korunuyor{Style.RESET_ALL}")
                                                        res = item.get('original_text', original_text_ai)
                                                else:
                                                    print(f"{Fore.RED}     [KEY ROT] Boş sonuç — orijinal korunuyor{Style.RESET_ALL}")
                                                    res = item.get('original_text', original_text_ai)
                                            except ProviderHalt:
                                                raise
                                            except Exception as _rot_err:
                                                print(f"{Fore.RED}     [KEY ROT Hata] ({type(_rot_err).__name__}); kaynak korunuyor{Style.RESET_ALL}")
                                                res = item.get('original_text', original_text_ai)
                                            finally:
                                                # ESKİ KEY'E GERİ DÖN (başarılı da olsa başarısız da olsa)
                                                if translator.simple_mode and _original_key:
                                                    translator.selected_key = _original_key
                                                    print(f"{Fore.CYAN}     [KEY ROT] Önceki key'e dönüldü (değeri gizli){Style.RESET_ALL}")
                                        else:
                                            print(f"{Fore.YELLOW}     [KEY ROT] Başka key yok veya tek key kullanılıyor — orijinal korunuyor{Style.RESET_ALL}")
                                            res = item.get('original_text', original_text_ai)
                                    elif not retry_succeeded:
                                        # key_manager yok (Antigravity/Ollama) → direkt orijinali koru
                                        res = item.get('original_text', original_text_ai)
                                    # ─────────────────────────────────────────────────────────────────
                            else:
                                # Başarılı çeviri — Cache'e yaz (boş değilse, normalize key ile)
                                if res and len(res.strip()) >= 2:
                                    translation_cache[_nck(original_text_ai)] = res
                            
                            # [FIX KRİTİK] Son güvenlik: sonuç hâlâ boşsa orijinal metni yaz
                            if not res or len(res.strip()) < 2:
                                print(f"{Fore.RED}     [!] Son güvenlik: boş sonuç → orijinal metin kullanılıyor{Style.RESET_ALL}")
                                item_obj = chunk[original_idx]
                                res = item_obj.get('original_text', original_text_ai)
                            
                            # [FIX KRİTİK] item güncelleme — should_retry değerinden BAĞIMSIZ
                            # Retry başarısız olsa bile en son elde edilen sonucu dosyaya yaz
                            # (İngilizce kalmasındansa en azından kısmen çevrilmiş hali daha iyi)
                            item = chunk[original_idx]
                            res = " ".join(res.split())
                            # ── [FIX] <br /> HTML tag temizleyici ────────────────────────────────
                            # AI bazen \N yerine HTML <br /> tag'i uretir → ASS'de ham yazı cikiyor
                            # Tek regex: tüm <br> varyantları + art arda gelenler → tek \N
                            res = re.sub(r'(?i)(<br\s*/?>[\s]*)+', r'\\N', res)
                            # ─────────────────────────────────────────────────────────────────────
                            # [FIX 1] ASS newline placeholder'larını restore et (__NL__ → \N vs.)
                            # Bu adım auto_split'ten ÖNCE olmalı — \N varsa bölme atlanır.
                            # restore_ass_newlines() artık kendi içinde \N\N dedup yapıyor.
                            res = restore_ass_newlines(res)
                            # [FIX EKLENTI] Tüm kaynaklardan gelen çift \N son güvence olarak sil
                            res = re.sub(r'(\\N){2,}', r'\\N', res)
                            # [FIX] Konumlandırma taglı satırları: kısaysa bölme, uzunsa geniş bölme
                            current_tags = tags_map.get(original_idx, [])
                            current_tag_map = tag_maps.get(original_idx, {})
                            _POS_PAT = r'\\(pos|move|org|clip|iclip|an[1-9])'
                            has_pos_tag = (
                                any(re.search(_POS_PAT, t) for t in current_tags) or
                                any(re.search(_POS_PAT, tag) for tag in current_tag_map.values())
                            )
                            if "\\N" not in res:
                                if prefs.get('_no_auto_split'):  # [Fix] WrapStyle=2 bypass
                                    pass
                                elif has_pos_tag and len(res) < 60:
                                    pass  # Kısa konumlu metin: bölme, konumu koru
                                elif has_pos_tag:
                                    res = auto_split_line(res, max_len=_split_max_len, max_lines=2)
                                else:
                                    res = auto_split_line(res, max_len=_split_max_len, max_lines=2)
                            # [FIX] Placeholder sistemi: tag'ler orijinal konumlarına
                            if current_tag_map:
                                final_res = restore_tags_from_placeholders(res, current_tag_map)
                            else:
                                final_res = restore_tags(res, current_tags)
                            
                            # [NEW] Restore Vectors (if any)
                            current_vectors = item.get("vectors", [])
                            if current_vectors:
                                print(f"Restoring {len(current_vectors)} vectors...")
                                def restore_vec_match(m):
                                    idx = int(m.group(1))
                                    if 0 <= idx < len(current_vectors):
                                        return " " + current_vectors[idx] + " "
                                    return m.group(0)
                                
                                final_res = re.sub(r'\s*__VEC\s*(\d+)\s*__\s*', restore_vec_match, final_res)

                            item["parts"][9] = final_res
                            item["text"] = final_res
                            # [FIX KRİTİK] pysubs2 ev.text doğrudan güncelle
                            _pysubs2_ev_ref = item.get('_pysubs2_ev')
                            if _pysubs2_ev_ref is not None:
                                _pysubs2_ev_ref.text = final_res
                            # [FIX] Rescue geçişい bu satırı atlasın (zaten çevrildi)
                            item['_batch_translated'] = True
                            stats_translated += 1

                            # ── CPS Tabanlı Otomatik Kısaltma (Ayarlar menüsünden açılıp kapatılabilir) ──
                            # Varsayılan: KAPALI (cps_shorten=False). Her satırda ekstra API isteği atar.
                            # Açmak için: Ayarlar menüsünde 'P. CPS Kısaltma' seçeneğini kullan.
                            if prefs.get('cps_shorten', False) and _VALIDATOR_AVAILABLE and not item.get('is_sign'):
                                try:
                                    from subtitle_validator import calculate_cps, strip_ass_tags, CPS_CRITICAL_MAX
                                    _parts = item.get('parts', [])
                                    _dur_ms = 0
                                    if len(_parts) > 2:
                                        from subtitle_validator import _ass_time_to_ms as _cps_t2ms
                                        _dur_ms = _cps_t2ms(_parts[2]) - _cps_t2ms(_parts[1])
                                    if _dur_ms > 100:  # Geçerli süre var mı
                                        _plain = strip_ass_tags(final_res.replace('\\N', ' ').replace('__NL__', ' '))
                                        _cps = calculate_cps(_plain, _dur_ms)
                                        if _cps > CPS_CRITICAL_MAX:  # >27 CPS → kritik
                                            _max_chars = int((_dur_ms / 1000.0) * (CPS_CRITICAL_MAX - 2))
                                            _max_chars = max(_max_chars, 15)
                                            print(f"{Fore.YELLOW}   [CPS] Kritik: {_cps:.1f} CPS (max {CPS_CRITICAL_MAX}) — kısaltma deneniyor (max {_max_chars} karakter){Style.RESET_ALL}")
                                            try:
                                                # [FIX v2] Dedicated shorten_line() metodu:
                                                # translate_single_line/batch formatindan tamamen bagimsiz,
                                                # direkt 'Shorten to X chars' meta-instruction gonderir.
                                                _sh_raw = translator.shorten_line(_plain, _max_chars)
                                                if _sh_raw and _sh_raw.strip():
                                                    _sh_text = _sh_raw.strip()

                                                    _sh_cps = calculate_cps(_sh_text, _dur_ms)
                                                    if _sh_cps <= CPS_CRITICAL_MAX and len(_sh_text) > 3:
                                                        # Basarili kisaltma -- tag'leri restore et
                                                        _sh_final = restore_tags_from_placeholders(_sh_text, current_tag_map) if current_tag_map else restore_tags(_sh_text, current_tags)
                                                        item["parts"][9] = _sh_final
                                                        item["text"] = _sh_final
                                                        if _pysubs2_ev_ref is not None:
                                                            _pysubs2_ev_ref.text = _sh_final
                                                        print(f"{Fore.GREEN}   [CPS] Kisaltildi: {_cps:.1f}->{_sh_cps:.1f} CPS; içerik gizli{Style.RESET_ALL}")
                                                        _report.add_quality_flag("cps_shortened", _plain[:60], f"{_cps:.1f}->{_sh_cps:.1f}")
                                                        item['_cps_shortened'] = True  # [STATS] GUI stats sayaci icin

                                                    else:
                                                        print(f"{Fore.CYAN}   [CPS] Kisaltma yetersiz ({_sh_cps:.1f} CPS) -- orijinal korunuyor{Style.RESET_ALL}")
                                            except ProviderHalt:
                                                raise
                                            except Exception:
                                                pass  # Kisaltma basarisiz --> orijinal korunuyor
                                except ProviderHalt:
                                    raise
                                except Exception:
                                    pass
                            # ───────────────────────────────────────────────────────────────────────

                            # ── [Asama 2] Renk kodu korunum kontrolu ─────────
                            if _VALIDATOR_AVAILABLE:
                                try:
                                    from subtitle_validator import validate_color_preservation as _vcp
                                    _orig_raw = item.get('original_text', '')
                                    if _orig_raw and '&H' in _orig_raw:
                                        _cr = _vcp(_orig_raw, final_res)
                                        if not _cr['ok'] and _cr['missing']:
                                            _report.add_quality_flag(
                                                'color_lost',
                                                item.get('original_text', '')[:60],
                                                f"Kayip: {_cr['missing'][:2]}"
                                            )
                                            _report.add_color_lost()  # [P2] Kalite skoru cezasi
                                except Exception:
                                    pass
                            # ──────────────────────────────────────────────────

                        
                        # [NEW] Eksik satır uyarısı (batch sonucu kısa geldiyse)
                        if len(results) < len(indices_to_translate):
                            missing = len(indices_to_translate) - len(results)
                            print(f"{Fore.RED}   [!] UYARI: {missing} satır batch sonucunda eksik! Bu satırlar orijinal haliyle kalacak.{Style.RESET_ALL}")
                            
                    except ProviderHalt:
                        raise  # A denial aborts the file; do not start another batch.
                    except Exception as e:
                        record("worker_error", level="WARNING", stage="translation", exc=e)
                        print(f"Batch Error ({type(e).__name__}); ayrıntılar gizli")
                
                # 3. İlerleme ve Kayıt
                # [SP1 FIX] Segment-mod satırları pbar.update(1) ile zaten sayıldı.
                # Sadece segment-mod dışındaki satırları say — çift sayım önlenir.
                _seg_counted = sum(1 for _idx in indices_to_translate if _idx in seg_meta)
                _non_seg_count = len(chunk) - _seg_counted
                pbar.update(max(0, _non_seg_count))
                save_translation_cache(translation_cache)
                    
            pbar.close()
            _flight_stage(
                'main_translation', 'ok', 'Ana çeviri batch döngüsü tamamlandı.',
                metrics={
                    'total_batches': _flight_batch_indexes.get('main_translation', 0),
                    'translated_lines': stats_translated,
                    'unique_input_lines': len(to_process_events),
                },
                duration_ms=(__import__('time').perf_counter() - _main_translation_started) * 1000.0,
            )
            _bt_count = sum(1 for e in structured_events if e.get('_batch_translated'))
            # (Debug bilgisi - session sonunda loglara yansir)
            if _bt_count == 0 and stats_translated > 0:
                print(f"{Fore.YELLOW}   [!] UYARI: _batch_translated=0 ama stats_translated={stats_translated} — kontrol et!{Style.RESET_ALL}")

            # [FIX] Dedup sonrası doğru istatistik:
            # Toplam beklenen = unique çeviriler (dedup kopyaları dahil değil)
            # _dedup_saved zaten şu an scope içinde tanımlı
            _expected = len(to_process_events)  # unique event sayısı (dedup sonrası)
            if stats_translated < _expected:
                missed = _expected - stats_translated
                print(f"{Fore.YELLOW}   [!] {missed} satır çevrilemedi veya orijinal haliyle kaydedildi.{Style.RESET_ALL}")
                try:
                    from notif_bus import push_notif as _pn
                    _pn('partial_failure', 'warning', 6000)
                except Exception: pass
            save_translation_cache(translation_cache) # Son kayıt

            # ============================================================
            # DEDUP BROADCAST — Çevrilmiş metni tüm kopyalara yay
            # ============================================================
            # Her dedup grubundaki ilk event başarıyla çevrildi.
            # Aynı temiz metne sahip diğer event'lere (kopyalara) çeviriyi uygula.
            # Her kopyanın kendi {\pos}, {\move}, {\color} tag'leri korunur — sadece metin değişir.
            if _dedup_saved > 0:
                _broadcast_count = 0
                for _dk, _group in _dedup_map.items():
                    if len(_group) <= 1:
                        continue  # Tekil satır, broadcast gerekmez

                    # Temsilci event (çeviriye gönderilenin güncel metnini al)
                    _rep = _group[0]
                    # Tag'leri ve placeholder'ları sıyırarak sadece saf çevrilmiş metni al
                    _translated_raw = _rep.get("text", "")
                    _translated_clean = BRACKET_PATTERN.sub('', _translated_raw).strip()
                    # Placeholder temizliği (restore edilmemişleri de temizle)
                    _translated_clean = re.sub(r'__T\d+__', '', _translated_clean).strip()

                    # Kopyalara uygula — her kopyanın kendi orijinal {\clip/\pos/\c/\fad} tag'lerini
                    # _protect_inline().rebuild() ile birebir koru (tag_map boş diye tag'leri sıyırma!).
                    for _dup in _group[1:]:
                        _dup_ev_ref = _dup.get('_pysubs2_ev')
                        _dup_raw = (
                            _original_cues.get(id(_dup_ev_ref), "")
                            if _dup_ev_ref is not None else ""
                        ) or _dup.get("original_text") or _dup.get("text", "")

                        _final = None
                        if _dup_raw and _translated_clean:
                            # 1. Per-character gradient duplicate (e.g. W{*\c&H...&}e...) -> smooth Turkish gradient!
                            try:
                                from ass_gradient_interpolator import (
                                    detect_per_char_gradient as _det_dup_grad,
                                    reapply_gradient as _reapply_dup_grad,
                                )
                                _dg = _det_dup_grad(_dup_raw)
                                if _dg is not None:
                                    _cand_g = _reapply_dup_grad(_translated_clean, _dg)
                                    if _cand_g and '\n' not in _cand_g and '\r' not in _cand_g:
                                        _final = _cand_g
                            except Exception:
                                pass
                            # 2. Standard single-span ASS cue (\clip/\iclip/\pos/\fad) -> lossless rebuild
                            if _final is None:
                                try:
                                    _dup_prot = _protect_inline(_dup_raw, dialect='ass')
                                    if not _dup_prot.reason and len(_dup_prot.chunks) == 1:
                                        _cand_final = _dup_prot.rebuild([_translated_clean])
                                        if _cand_final and _cand_final != _dup_raw and _same_control_spans(_dup_raw, _cand_final):
                                            _final = _cand_final
                                except Exception:
                                    _final = None

                        # 3. Safe fallback: NEVER call legacy restore_tags() (which shreds multi-word \fn tags!).
                        # Only preserve the intact leading {...} block verbatim.
                        if _final is None:
                            _lead_m = re.match(r'^((?:\{[^}]*\})+)', _dup_raw or '')
                            if _lead_m and not _translated_clean.startswith('{'):
                                _final = _lead_m.group(1) + _translated_clean
                            else:
                                _final = _translated_clean

                        _dup["parts"][9] = _final
                        _dup["text"]     = _final
                        if _dup_ev_ref is not None:
                            _dup_ev_ref.text = _final
                        _broadcast_count += 1

                if _broadcast_count > 0:
                    print(f"{Fore.GREEN}   [DEDUP] {_broadcast_count} kopya satira ceviri yayildi{Style.RESET_ALL}")
                    try:
                        from notif_bus import push_notif as _pn
                        _pn('dedup_broadcast', 'positive')
                    except Exception: pass
            # ============================================================

            # ============================================================
            # ANIMASYON FRAME BROADCAST — Collapse edilen karelere yay
            # ============================================================
            # to_process_events icindeki collapsed (birlestirilmis) eventlerin
            # cevirisi tamamlandi. Simdi bu cevirili metni structured_events
            # icindeki orijinal animasyon karelerine yayiyoruz.
            #
            # Neden to_process_events? Ceviri orada yapildi, metin orada guncellendi.
            # structured_events hala orijinal metni tutuyor (collapsed eventi icerir).
            if _collapse_enabled:
                BRACKET_P_BC = re.compile(r'\{[^}]*\}')
                _frame_broadcast_count = 0
                for _ce in to_process_events:
                    if _ce.get('collapsed_count', 0) <= 1:
                        continue
                    # Cevirili metni al
                    _tr_full = _ce.get('text', '')
                    _tr_clean = BRACKET_P_BC.sub('', _tr_full).strip()
                    _tr_clean = re.sub(r'__T\d+__', '', _tr_clean).strip()
                    if not _tr_clean:
                        continue
                    # Orijinal grup karelerine yay
                    for _frame in _ce.get('_collapsed_group', []):
                        # İlk frame collapse sırasında birleştirilmiş zaman aralığına
                        # mutasyona uğradı; orijinal karesinin zamanını geri yükle.
                        if _frame is _ce and '_orig_first_end' in _frame:
                            _frame['start'] = _frame.get('_orig_first_start', _frame.get('start', ''))
                            _frame['end'] = _frame['_orig_first_end']
                            if _frame.get('_orig_first_parts') is not None:
                                _frame['parts'] = list(_frame['_orig_first_parts'])
                        _frame_ev_ref = _frame.get('_pysubs2_ev')
                        _orig_frame_raw = (
                            (_frame_ev_ref.text if _frame_ev_ref is not None and _frame_ev_ref.text else None)
                            or _frame.get('original_text')
                            or (_frame['parts'][9] if _frame.get('parts') and len(_frame['parts']) >= 10 else '')
                            or ''
                        )
                        _f_final = None
                        if _orig_frame_raw:
                            try:
                                _fp_prot = _protect_inline(_orig_frame_raw, dialect='ass')
                                if not _fp_prot.reason and len(_fp_prot.chunks) == 1:
                                    _f_final = _fp_prot.rebuild([_tr_clean])
                            except Exception:
                                _f_final = None
                        if not _f_final:
                            _frame_tag_block = re.search(r'^((?:\{[^}]*\})+)', _orig_frame_raw)
                            if _frame_tag_block and not _tr_clean.startswith('{'):
                                _f_final = _frame_tag_block.group(1) + _tr_clean
                            else:
                                _f_final = _tr_clean
                        _frame['text'] = _f_final
                        if _frame.get('parts') and len(_frame['parts']) >= 10:
                            _frame['parts'][9] = _f_final
                        if _frame_ev_ref is not None:
                            _frame_ev_ref.text = _f_final
                        # Geçici collapse alanlarını temizle
                        _frame.pop('_orig_first_start', None)
                        _frame.pop('_orig_first_end', None)
                        _frame.pop('_orig_first_parts', None)
                        _frame_broadcast_count += 1
                if _frame_broadcast_count > 0:
                    print(f"{Fore.GREEN}   [FrameCollapse] {_frame_broadcast_count} animasyon karesine ceviri yayildi{Style.RESET_ALL}")
            # ============================================================

            # ============================================================
            # DIALOG KURTARMA GECISI (Rescue Pass)
            # ============================================================
            # Bazi dialog satirlari batch hizalama hatasi nedeniyle
            # Ingilizce kalabilir. Bu gecis onlari tek tek yeniden cevirerek
            # kurtarir. Sadece Default/DefaultItalics stilli, Ingilizce kalan,
            # ve kasitli atlanmamis satirlara uygulanir.
            _rescue_count = 0
            _rescue_candidates = []
            _rescue_line_indexes = {id(item): index for index, item in enumerate(structured_events)}
            _rescue_stage_started = __import__('time').perf_counter()
            _rescue_enabled = prefs.get('rescue_pass', True)
            if _rescue_enabled and translator:
                _TR_CHARS = set('\u011f\u015f\u00e7\u00f6\u00fc\u0131\u0130\u011e\u015e\u00c7\u00d6\u00dc')
                # Strict Ingilizce stop word listesi
                # 'her'=Turkce'de 'every', 'all'/'our'/'well' ambiguous -> KALDIRILDI
                _ENG_STOPWORDS = {
                    'the','and','for','are','but','not','you','can','was','will',
                    'would','could','should','what','when','where','they','have','been',
                    'that','this','with','from','just','even','like','right',
                    'sure','wait','want','need','into','still','then','than','about',
                    'some','after','very','now','your','his','their',
                    # Belirsiz olmayan Ingilizce kelimeler (Turkce'de bulunmaz):
                    'think','said','know','going','doing','saying','finding',
                    'look','looks','looked','find','found','make','made',
                    'let','get','got','put','take','took','keep','kept',
                    'come','came','give','gave','told','show','showed',
                    "i'm","i've","you're","he's","she's","it's","don't","can't",
                    "won't","isn't","aren't","i'll","we'll","i'd","you'd",
                    "he'd","she'd","they'd","we'd"
                }
                # Min 2 stop word: 'the' tek basina false positive olabilir
                # Ama contract formlar ("i'm","can't") tek basina yeterli
                _ENG_MIN_HITS = 2
                # Tek contractla da kabul et ('i\'m' gibi)
                _ENG_CONTRACTS = {"i'm","i've","you're","he's","she's","it's","don't","can't",
                                  "won't","isn't","aren't","i'll","we'll","i'd","you'd"}

                def _rescue_is_plain(event):
                    """Only current, source-aligned, unformatted dialogue may be retried."""
                    ref = event.get('_pysubs2_ev')
                    source = _original_cues.get(id(ref))
                    current = event.get('text')
                    parts = event.get('parts') or []
                    if (source is None or not isinstance(current, str) or
                            len(parts) < 10 or ref.text != parts[9]):
                        return False
                    for cue in (source, current):
                        check = _protect_inline(cue, dialect='ass')
                        if check.reason or any(kind == 'opaque' for kind, _ in check.parts):
                            return False
                    return True

                for _rev in structured_events:
                    if _rev.get('skip_translation') or not _rescue_is_plain(_rev):
                        continue
                    # [FIX] Batch'te zaten başarıyla çevrilmiş → rescue atla
                    if _rev.get('_batch_translated'):
                        # [FIX] Batch "baktım" demesi yetmez — gerçekten Türkçe mi kontrol et.
                        # 3 retry başarısız → res=original_english → _batch_translated=True ama hâlâ İngilizce!
                        _bt_text = re.sub(r'\{[^}]*\}', '', _rev.get('text', '')).strip()
                        if any(c in _bt_text for c in _TR_CHARS):
                            continue  # Gerçekten Türkçe → rescue'ya gerek yok
                        # Türkçe değil → batch başarısız → rescue devam etsin
                    _rst = _rev.get('style', '')
                    _rst_lower = _rst.lower()
                    # Dialog VEYA Signs — her ikisi rescue'ya girebilir
                    _is_dialog = (
                        'default' in _rst_lower or
                        'main' in _rst_lower or
                        'italic' in _rst_lower
                    )
                    _is_sign_line = 'sign' in _rst_lower
                    _is_song_line = is_song_style_name(_rst)

                    # [FIX] Song-stil satırları:
                    # - song_en_phase2 reason'lı → Phase 2 SongPass halleder, rescue dokunmasın
                    # - Romaji/Japonca şarkı → rescue dışı (koruma)
                    # - İNGİLİZCE şarkı sözü (phase2 değil) → rescue içi
                    if _is_song_line and _rev.get('reason') == 'song_en_phase2':
                        continue  # Phase 2 SongPass halleder

                    _is_rescuable = (_is_dialog or _is_sign_line or _is_song_line)
                    if not _is_rescuable:
                        continue
                    _cur_text = re.sub(r'\{[^}]*\}', '', _rev.get('text', '')).strip()
                    if not _cur_text or len(_cur_text) < 3:
                        continue
                    # Türkçe özel karakter varsa zaten çevrilmiş
                    if any(c in _TR_CHARS for c in _cur_text):
                        continue
                    # En az _ENG_MIN_HITS İngilizce stop word VEYA 1+ contract formu olmalı
                    _w = set(re.sub(r"[^\w']", ' ', _cur_text.lower()).split())
                    _hits = _w & _ENG_STOPWORDS
                    _contracts = _w & _ENG_CONTRACTS
                    # Signs için daha sıkı eşik
                    if _is_sign_line and not _is_dialog:
                        _sign_min_hits = 3
                        if len(_hits) < _sign_min_hits and not _contracts:
                            continue
                        if len(_cur_text) < 12:
                            continue
                    else:
                        if len(_hits) < _ENG_MIN_HITS and not _contracts:
                            continue
                    # [FIX] Şarkı stili → romaji mi kontrol et
                    # Romaji/Japonca şarkı sözü → rescue dışı bırak (bilerek korunan)
                    if _is_song_line and not _is_dialog:
                        try:
                            _clean_for_romaji = re.sub(r'__(?:T\d+|NL|SL|HS)__', '', _cur_text).strip()
                            if _clean_for_romaji:
                                _rfp = prefs or {}
                                if _rfp.get('content_detect', True) and _CONTENT_DETECTOR_OK:
                                    _cd_act2, _, _ = _cd_classify_event(_clean_for_romaji, '')
                                    _is_romaji_rescue = _cd_act2 in ('skip_romaji', 'skip_karaoke_jp', 'skip_japanese')
                                else:
                                    _is_romaji_rescue = is_romaji_text(_clean_for_romaji)
                                if _is_romaji_rescue:
                                    continue  # Romaji şarkı → koru, çevirme
                        except Exception:
                            pass
                    _rescue_candidates.append((_rev, _hits))



                if _rescue_candidates:
                    print(f"{Fore.YELLOW}   [Rescue] {len(_rescue_candidates)} satir hala Ingilizce \u2192 kurtarma...{Style.RESET_ALL}")
                    try:
                        from notif_bus import push_notif as _pn
                        _pn('rescue_started', 'warning')
                    except Exception: pass
                    import time as _time_rescue

                    # ── [FIX] Rescue DEDUP: Aynı metni sadece 1 kez çevir ──────────
                    # Aynı İngilizce metne sahip tüm event'leri grupla
                    _rescue_dedup: dict[str, list] = {}
                    for _rev, _orig_hits in _rescue_candidates:
                        _rdk = re.sub(r'\{[^}]*\}', '', _rev.get('text', '')).strip()
                        _rdk = _rdk.replace('\\N', ' ').replace('__NL__', ' ').strip().lower()
                        if _rdk not in _rescue_dedup:
                            _rescue_dedup[_rdk] = []
                        _rescue_dedup[_rdk].append((_rev, _orig_hits))

                    # Sadece unique metinleri çevir, sonucu tüm kopyalara yay
                    _rescue_dedup_list = [group[0] for group in _rescue_dedup.values()]
                    _rescue_skipped = len(_rescue_candidates) - len(_rescue_dedup_list)
                    if _rescue_skipped > 0:
                        print(f"{Fore.GREEN}   [Rescue-DEDUP] {_rescue_skipped} kopya satir birlestirildi "
                              f"({len(_rescue_dedup_list)} unique metin cevrilecek){Style.RESET_ALL}")
                    # ────────────────────────────────────────────────────────────────

                    for _rescue_index, (_rev, _orig_hits) in enumerate(_rescue_dedup_list):
                        if not _rescue_is_plain(_rev):
                            continue  # An earlier pass may have changed this event.
                        _cur_clean_r = _rev['text'].strip()
                        _rescue_outcome = 'rejected'
                        _rescue_after = _cur_clean_r
                        _rescue_line_index = _rescue_line_indexes.get(id(_rev), _rescue_index)
                        _rescue_style = _rev.get('style') or (_rev.get('parts') or [None] * 4)[3] or ''
                        try:
                            # Guard even the older single-line API: a retry must
                            # neither send controls nor accept invented ones.
                            _rres = _translate_safe_cues(
                                lambda chunks: [_flight_translate_single_line(t, retries=3)
                                                for t in chunks],
                                [_cur_clean_r], dialect='ass',
                            )[0]
                            if _rres and _rres.strip().lower() != _cur_clean_r.strip().lower():
                                _rw = set(re.sub(r"[^\w']", ' ', _rres.lower()).split())
                                _still = _rw & _ENG_STOPWORDS
                                if len(_still) < len(_orig_hits):
                                    # The source had no controls: there are no
                                    # style blocks to extract or reattach.
                                    _final_r = _rres
                                    _rev['text'] = _final_r
                                    if _rev.get('parts') and len(_rev['parts']) >= 10:
                                        _rev['parts'][9] = _final_r
                                    # [FIX] ev.text doğrudan güncelle
                                    _rescue_ev_ref = _rev.get('_pysubs2_ev')
                                    if _rescue_ev_ref is not None:
                                        _rescue_ev_ref.text = _final_r
                                    # [FIX] Rescue sonucunu cache'e yaz — bir daha rescue'ya düşmesin
                                    try:
                                        translation_cache[_cur_clean_r] = _final_r
                                    except Exception:
                                        pass
                                    _rescue_count += 1
                                    _rescue_outcome = 'rescued'
                                    _rescue_after = _final_r
                                    print(f"{Fore.GREEN}     [Rescue OK] İçerik gizli{Style.RESET_ALL}")
                                    # ── [FIX] Rescue DEDUP Broadcast: Kopyalara yay ──
                                    _rdk_key = _cur_clean_r.strip().lower()
                                    _rdup_group = _rescue_dedup.get(_rdk_key, [])
                                    _rbc = 0
                                    for _rdup_idx, (_rdup_ev, _) in enumerate(_rdup_group[1:], start=1):  # Temsilciyi atla (zaten güncellendi)
                                        if not _rescue_is_plain(_rdup_ev):
                                            continue
                                        _rdup_final = _rres
                                        _rdup_ev['text'] = _rdup_final
                                        if _rdup_ev.get('parts') and len(_rdup_ev['parts']) >= 10:
                                            _rdup_ev['parts'][9] = _rdup_final
                                        _rdup_ev_ref = _rdup_ev.get('_pysubs2_ev')
                                        if _rdup_ev_ref is not None:
                                            _rdup_ev_ref.text = _rdup_final
                                        _rbc += 1
                                        _flight_line(
                                            'rescue', _rescue_line_indexes.get(id(_rdup_ev), _rdup_idx),
                                            _rdup_ev.get('style', ''), 'still_english', 'rescued',
                                            before=_cur_clean_r, after=_rdup_final,
                                        )
                                    if _rbc > 0:
                                        _rescue_count += _rbc
                                    # ─────────────────────────────────────────────────
                                else:
                                    print(f"{Fore.CYAN}     [Rescue] Hala EN (içerik gizli){Style.RESET_ALL}")
                            else:
                                print(f"{Fore.CYAN}     [Rescue] Degismedi (içerik gizli){Style.RESET_ALL}")
                        except ProviderHalt:
                            raise
                        except Exception as _re:
                            print(f"{Fore.RED}     [Rescue] Hata ({type(_re).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
                        _flight_line(
                            'rescue', _rescue_line_index, _rescue_style, 'still_english',
                            _rescue_outcome, before=_cur_clean_r, after=_rescue_after,
                        )
                        _time_rescue.sleep(1)

                    if _rescue_count > 0:
                        print(f"{Fore.GREEN}   [Rescue] {_rescue_count}/{len(_rescue_candidates)} satir kurtarildi!{Style.RESET_ALL}")
                        try:
                            from notif_bus import push_notif as _pn
                            _pn('rescue_done', 'positive', 5000)
                        except Exception: pass
                else:
                    print(f"{Fore.GREEN}   [Rescue] ✓ Tum satirlar cevrilmis — kurtarmaya gerek yok.{Style.RESET_ALL}")
            _flight_stage(
                'rescue', 'ok' if _rescue_enabled and translator else 'skipped',
                f'Rescue { _rescue_count } satırı kurtardı; {max(0, len(_rescue_candidates) - _rescue_count)} satır kaldı.',
                metrics={
                    'candidate_lines': len(_rescue_candidates),
                    'rescued_lines': _rescue_count,
                    'remaining_lines': max(0, len(_rescue_candidates) - _rescue_count),
                },
                duration_ms=(__import__('time').perf_counter() - _rescue_stage_started) * 1000.0,
            )
            # ============================================================

        # ======================================================
        # PHASE 2 — Şarkı Sözü Çevirisi (İngilizce OP/ED)
        # Ana çeviri bitti, şimdi İngilizce şarkı eventlerini
        # ayrı, şiirsel bir prompt ile çeviriyoruz.
        # ======================================================
        # FIX9: İki GUI çipi aynı özelliği kontrol eder (use_song_lyrics_pass +
        # translate_song_lyrics) — eskiden sadece ilki okunuyordu, ikinci çip ölüydü.
        # AND: her ikisi de AÇIK olursa şarkı geçişi çalışır.
        _song_pass_on = (bool(prefs.get('use_song_lyrics_pass', True))
                         and bool(prefs.get('translate_song_lyrics', True)))
        _song_stage_started = __import__('time').perf_counter()
        _song_line_indexes = {id(item): index for index, item in enumerate(structured_events)}
        _song_count = 0
        _song_rejected = 0
        _song_plain_events = []
        if prefs.get('translate') and _song_pass_on:
            _song_media_ctx = {
                'title':   prefs.get('media_title', '') or prefs.get('series_title', ''),
                'season':  str(prefs.get('season_number', '') or prefs.get('season', '')),
                'episode': str(prefs.get('episode_number', '') or prefs.get('episode', '')),
                'use_style_suffix_detection':    prefs.get('use_style_suffix_detection', True),
                # Collapsing syllables destroys timed inline controls; an
                # explicit lossy karaoke export would be a separate workflow.
                'use_karaoke_collapse':          False,
                'ignore_song_style_for_romaji':  prefs.get('ignore_song_style_for_romaji', False),
            }
            print(f"{Fore.CYAN}   [♫ SongPass] Şarkı sözü geçişi başlıyor...{Style.RESET_ALL}")
            try:
                from notif_bus import push_notif as _pn
                _pn('song_started', 'info', 3000)
            except Exception: pass

            _song_count = 0
            _song_rejected = 0
            # ── [AŞAMA 5: YENİ ŞARKI ÇEVİRİ ORKESTRATÖRÜ] ────────────────────
            # song_classifier tarafından ayrılan OP/ED/INSERT gruplarını
            # lirik Türkçe prompt + medya/wiki bağlamı + ana çeviri pacing'i
            # + kod-kayıpsız geri yayım (\pos/\fad/karaoke/gradient) ile çevirir.
            try:
                from processor.song_classifier import (
                    SongCueInput as _SCue2,
                    partition_dialogue_and_songs as _part_songs,
                )
                from processor.song_translation_engine import (
                    SongGroupRequest as _SGrpReq,
                    SongMediaContext as _SMediaCtx,
                    SongPacingConfig as _SPacing,
                    translate_song_groups as _tr_song_groups,
                )
                _reserved_song_ev_map = {}
                _sc_inputs = []
                for _se_i, _se_item in enumerate(structured_events):
                    if _se_item.get('type') != 'song_reserved' and _se_item.get('reason') != 'song_en_phase2':
                        continue
                    _sref = _se_item.get('_pysubs2_ev')
                    _sparts = _se_item.get('parts') or []
                    if _sref is None or len(_sparts) < 10:
                        continue
                    _reserved_song_ev_map[_se_i] = _se_item
                    _sc_inputs.append(_SCue2(
                        index=_se_i,
                        start_ms=int(getattr(_sref, 'start', 0) or 0),
                        end_ms=int(getattr(_sref, 'end', 0) or 0),
                        style=str(_se_item.get('style', '') or ''),
                        text=str(_sparts[9] or ''),
                        effect=str(_se_item.get('effect', '') or ''),
                        actor=str(_se_item.get('actor', '') or ''),
                    ))
                if _sc_inputs:
                    _spart = _part_songs(_sc_inputs, translate_songs=True)
                    _sc_by_idx = {c.index: c.text for c in _sc_inputs}
                    _sreqs = [
                        _SGrpReq(
                            group_id=g.group_id,
                            section=g.section,
                            canonical_text=g.canonical_text,
                            raw_member_texts={
                                m_idx: _sc_by_idx[m_idx]
                                for m_idx in g.member_indices
                                if m_idx in _sc_by_idx
                            },
                            has_karaoke=g.has_karaoke,
                            has_gradient=g.has_gradient,
                        )
                        for g in _spart.song_groups
                    ]
                    if _sreqs:
                        _sctx = _SMediaCtx(
                            title=str(prefs.get('media_title', '') or prefs.get('series_title', '') or ''),
                            media_type=str(prefs.get('content_type', 'anime') or 'anime'),
                        )
                        _sbatch = max(1, int(prefs.get('batch_size', 10) or 10))
                        _sdelay = float(prefs.get('batch_delay_seconds', 3.0) if prefs.get('batch_delay_seconds') is not None else 3.0)
                        _srpm = int(prefs.get('account_rpm_limit', 8) or 8)
                        _spacing = _SPacing(batch_size=_sbatch, batch_delay_sec=_sdelay, max_rpm=_srpm)

                        def _song_tr_adapter(lines, sys_prompt):
                            _prev_ctx = getattr(translator, '_additional_context', '')
                            try:
                                if hasattr(translator, 'set_additional_context'):
                                    translator.set_additional_context(sys_prompt)
                                return translator.translate_batch(lines)
                            finally:
                                if hasattr(translator, 'set_additional_context'):
                                    translator.set_additional_context(_prev_ctx)

                        _sres = _tr_song_groups(
                            _sreqs,
                            _song_tr_adapter,
                            enabled=True,
                            media_ctx=_sctx,
                            pacing=_spacing,
                        )
                        for _se_i, _new_song_txt in _sres.updated_texts.items():
                            _se_item = _reserved_song_ev_map.get(_se_i)
                            if not _se_item:
                                continue
                            _sref = _se_item['_pysubs2_ev']
                            _orig_s = _original_cues.get(id(_sref))
                            if (_new_song_txt and '\n' not in _new_song_txt and '\r' not in _new_song_txt
                                    and (_orig_s is None or _same_control_spans(_orig_s, _new_song_txt))):
                                _sref.text = _new_song_txt
                                _se_item['parts'][9] = _new_song_txt
                                _se_item['text'] = _new_song_txt
                                _song_count += 1
                            else:
                                _song_rejected += 1
                        if _sres.translated_groups:
                            print(
                                f"{Fore.MAGENTA}   [♫ SongEngine] {_sres.translated_groups} şarkı grubu → "
                                f"{_song_count} satır çevrildi ({_sres.api_calls} API çağrısı){Style.RESET_ALL}"
                            )
                        if _flight is not None:
                            _flight.record_stage('song_engine', 'ok', f"{_sres.translated_groups} şarkı grubu -> {_song_count} satır", metrics={
                                'translated_groups': _sres.translated_groups,
                                'broadcast_lines': _song_count,
                                'failed_groups': _sres.failed_groups,
                                'api_calls': _sres.api_calls,
                            })
                        _rpt_se = get_report()
                        if _rpt_se and hasattr(_rpt_se, 'set_song_engine_stats'):
                            _rpt_se.set_song_engine_stats(
                                groups=_sres.translated_groups,
                                translated_lines=_song_count,
                                api_calls=_sres.api_calls,
                                failed_groups=_sres.failed_groups,
                            )
            except Exception as _se_err:
                print(f"{Fore.YELLOW}   [♫ SongEngine] Fallback ({type(_se_err).__name__}){Style.RESET_ALL}")
            # ─────────────────────────────────────────────────────────────────

            # Yedek: yeni motorun almadığı sade etiketsiz şarkı satırları
            _song_plain_events = []
            _song_before = {}
            for _song_ev in structured_events:
                if _song_ev.get('type') == 'song_reserved' and _song_count > 0:
                    continue
                _song_ref = _song_ev.get('_pysubs2_ev')
                _song_source = _original_cues.get(id(_song_ref))
                _song_parts = _song_ev.get('parts') or []
                if _song_source is None or len(_song_parts) < 10:
                    continue
                _song_current = _song_parts[9]
                if _song_ref.text != _song_current:
                    continue
                _song_checks = (_protect_inline(text, dialect='ass')
                                for text in (_song_source, _song_current))
                if any(check.reason or any(kind == 'opaque' for kind, _ in check.parts)
                       for check in _song_checks):
                    continue
                _song_plain_events.append(_song_ev)
                _song_before[id(_song_ev)] = (_song_current, _song_ev.get('text'), _song_source)
            _song_original_translate_batch = translator.translate_batch
            _song_adapter_installed = False
            def _song_tr_adapter(lines, *args, **kwargs):
                return _flight_call(
                    'song_engine', lines,
                    lambda: _song_original_translate_batch(lines, *args, **kwargs),
                )
            try:
                translator.translate_batch = _song_tr_adapter
                _song_adapter_installed = True
            except Exception:
                pass
            try:
                if _song_plain_events:
                    _song_count += translate_song_lyrics_pass(
                        _song_plain_events, translator, _song_media_ctx
                    )
            finally:
                if _song_adapter_installed:
                    try:
                        translator.translate_batch = _song_original_translate_batch
                    except Exception:
                        pass
            for _song_index, _song_ev in enumerate(_song_plain_events):
                _song_ref = _song_ev['_pysubs2_ev']
                _was, _was_item, _song_source = _song_before[id(_song_ev)]
                _now = _song_ev['parts'][9]
                _stripped_now = _strip_unrequested_song_list_prefix(_song_source, _now)
                if _stripped_now != _now:
                    _now = _stripped_now
                    _song_ev['parts'][9] = _now
                    _song_ref.text = _now
                _song_style = (_song_ev.get('parts') or [None] * 4)[3] or _song_ev.get('style', '')
                _song_line_index = _song_line_indexes.get(id(_song_ev), _song_index)
                _probe = _protect_inline(_now, dialect='ass')
                if (_probe.reason or any(k == 'opaque' for k, _ in _probe.parts) or
                        not _now.strip() or '\n' in _now or '\r' in _now or
                        _song_ref.text != _now):
                    _song_ref.text = _was
                    _song_ev['parts'][9] = _was
                    _song_ev['text'] = _was_item
                    _song_rejected += 1
                    _flight_line(
                        'song_engine', _song_line_index, _song_style,
                        'song_group_failed_or_rejected', 'kept_source',
                        before=_was, after=_was,
                    )
                elif _now == _was:
                    _flight_line(
                        'song_engine', _song_line_index, _song_style,
                        'song_group_failed_or_rejected', 'kept_source',
                        before=_was, after=_now,
                    )
            if _song_rejected:
                print(f'{Fore.YELLOW}   [Safety] {_song_rejected} unsafe song edits rejected.{Style.RESET_ALL}')
            if _song_count > 0:
                print(f"{Fore.MAGENTA}   [♫ SongPass] {_song_count} şarkı sözü satırı işlendi{Style.RESET_ALL}")
                try:
                    from notif_bus import push_notif as _pn
                    _pn('song_done', 'positive', 5000)
                except Exception: pass
            else:
                print(f"{Fore.BLUE}   [♫ SongPass] Şarkı sözü event'i bulunamadı (Romaji/JP satırları veya şarkı stili yok){Style.RESET_ALL}")
                try:
                    from notif_bus import push_notif as _pn
                    _pn('song_missing', 'warning', 4000)
                except Exception: pass
        elif not _song_pass_on:
            print(f"{Fore.YELLOW}   [♫ Motor] Şarkı sözü geçişi KAPALI — normal çeviri kullanıldı{Style.RESET_ALL}")
        _flight_stage(
            'song_engine', 'ok' if prefs.get('translate') and _song_pass_on else 'skipped',
            f'SongEngine {len(_song_plain_events)} satırı değerlendirdi; {_song_count} satır çevrildi.',
            metrics={
                'candidate_lines': len(_song_plain_events),
                'translated_lines': _song_count,
                'rejected_lines': _song_rejected,
                'batch_count': _flight_batch_indexes.get('song_engine', 0),
            },
            duration_ms=(__import__('time').perf_counter() - _song_stage_started) * 1000.0,
        )
        # ======================================================


        # ======================================================
        # [pysubs2] Güvenli kaydetme — event listesi korunur
        # ======================================================
        if _using_pysubs2 and _ass_reader is not None:
            # pysubs2: structured_events'teki güncel parts[9]'ları
            # SSAEvent.text'e uygula, ardından pysubs2 ile kaydet.
            _subs_ev_list = list(_ass_reader._subs)
            _se_idx = 0  # structured_events index'i
            for _psi, _ps_item in enumerate(_pysubs2_parts_list):
                if _ps_item.get('is_comment_event', False):
                    # Akilli Comment kontrolu: atlanmasi gereken mi, yoksa cevrilen mi?
                    _c_ev2  = _ps_item.get('_ev')
                    _actor2 = (_c_ev2.name   if _c_ev2 else '').strip()
                    _eff2   = (_c_ev2.effect  if _c_ev2 else '').strip()
                    _ctxt2  = re.sub(r'\{[^}]*\}', '', (_c_ev2.text if _c_ev2 else '')).replace('\\N', ' ').strip()
                    _was_skipped = (
                        bool(_actor2) or bool(_eff2) or
                        bool(re.match(r'^[ml]\s+[-\d]', _ctxt2)) or
                        len(_ctxt2) < 3 or
                        not re.search(r'[a-zA-Z]{3,}', _ctxt2)
                    )
                    if _was_skipped:
                        continue  # Bu Comment structured_events'te yok, atla
                    # Atlanmamis Comment → structured_events'te var, devam et

                if _se_idx >= len(structured_events):
                    break
                _se = structured_events[_se_idx]
                _se_idx += 1
                _sp = _se.get('parts', [])

                # Timing offset
                if time_offset != 0.0:
                    try:
                        if len(_sp) >= 3:
                            _st = parse_ass_time(_sp[1]) + time_offset
                            _et = parse_ass_time(_sp[2]) + time_offset
                            _sp[1] = format_ass_time(max(0, _st))
                            _sp[2] = format_ass_time(max(0, _et))
                            _psi_ev = _ps_item.get('_ev')
                            if _psi_ev:
                                _psi_ev.start = max(0, int(_st * 1000))
                                _psi_ev.end   = max(0, int(_et * 1000))
                    except Exception: pass
                # [FIX KRİTİK] ev.text BURADA YAZILMIYOR — çeviri sırasında
                # _pysubs2_ev_ref.text = final_res ile doğrudan güncellendi.



            # ── [Asama 3] Language header → 'tr' yaz ─────────────────────────
            if prefs.get('translate') and prefs.get('write_language_header', True):
                try:
                    from ass_file_reader import write_language_header as _wlh
                    _tgt_lang = prefs.get('target_language_code', 'tr')
                    if _wlh(_ass_reader, _tgt_lang):
                        print(f"{Fore.CYAN}   [ScriptInfo] Language: {_tgt_lang} yazildi{Style.RESET_ALL}")
                except Exception:
                    pass
            # ──────────────────────────────────────────────────────────────────

            # ── [FİNAL TEMİZLİK] — KAYDETMEDEN ÖNCE HER EVENT'E UYGULANAN FULL PASS ──
            # Yakalananlar:
            #   <br />, <br/>, <br>, <BR /> (tüm varyantlar) → \N
            #   {<br />} veya {\<br />} gibi bozulmuş tag içi br'ler → temizle
            #   __NL__ / __SL__ kaçak placeholder'ları → \N
            #   Baştaki / sondaki \N → sil (anlamsız boş satır)
            #   \N\N veya 3+ satır → auto_split_line ile max 2 satır
            _BR_ANY_RE  = re.compile(r'(?i)<br\s*/?>', re.IGNORECASE)
            _NL_PH_RE   = re.compile(r'__(NL|SL)__', re.IGNORECASE)
            _NN_RE      = re.compile(r'(\\N){2,}')
            _ASS_TAG_RE = re.compile(r'\{[^}]*\}')

            for _ev in _ass_reader._subs:
                if not (hasattr(_ev, 'text') and _ev.text):
                    continue
                _orig_for_layout = _original_cues.get(id(_ev))
                if _orig_for_layout is not None:
                    _layout_probe = _protect_inline(_orig_for_layout, dialect='ass')
                    if _layout_probe.reason or any(k == 'opaque' for k, _ in _layout_probe.parts):
                        # The legacy final pass moves style blocks to the end
                        # when a cue contains a hard break. Never run it on
                        # an originally formatted/timed cue.
                        continue
                _t = _ev.text

                # ── [GARBAGE DETECT DEVRE DIŞI] ──────────────────────────────────
                # KALDIRILDI: Yanlış pozitif tespitler geçerli event'leri siliyordu.
                # ──────────────────────────────────────────────────────────────────

                # 1) {<br />} gibi tag icine sikisik br → tag'i sil
                _t = re.sub(r'\{[^}]*<br[^}]*\}', '', _t, flags=re.IGNORECASE)

                # 2) Kalan <br> varyantlari → \N  [BUG FIX: r'\N' degil r'\\N' kullan]
                #    re.sub repl'de r'\\N' = literal backslash+N = ASS hard newline
                if '<br' in _t.lower():
                    _t = _BR_ANY_RE.sub(r'\\N', _t)

                # 3) Kacak placeholder'lar → \N
                if '__NL__' in _t or '__SL__' in _t:
                    _t = _NL_PH_RE.sub(r'\\N', _t)

                # 4) Satir basindaki \N → sil
                while _t.startswith('\\N'):
                    _t = _t[2:].lstrip()

                # 5) Satir sonundaki \N → sil
                while _t.endswith('\\N'):
                    _t = _t[:-2].rstrip()

                # 6) Coklu \N → max 2 satir (auto_split_line tek otorite)
                _nn_count = _t.count('\\N')
                if _nn_count >= 1:
                    # Tag'leri ayir, metni birlestir, yeniden bol
                    _tags_saved = _ASS_TAG_RE.findall(_t)
                    _tag_positions = [(m.start(), m.group()) for m in _ASS_TAG_RE.finditer(_t)]
                    _clean = _ASS_TAG_RE.sub('', _t)
                    _combined = ' '.join(p.strip() for p in _clean.split('\\N') if p.strip())
                    _split_result = auto_split_line(_combined, max_len=_split_max_len, max_lines=2)
                    # Tag'leri orijinal konumlarina gore geri ekle
                    # Basit strateji: pozisyon tag'leri basa, stil tag'leri oldugu yerde
                    _pos_tags = [tg for tg in _tags_saved if re.search(r'\\(pos|move|org|an|clip)', tg)]
                    _style_tags_str = ''.join(tg for tg in _tags_saved if tg not in _pos_tags)
                    if _pos_tags:
                        _t = ''.join(_pos_tags) + _split_result
                    else:
                        _t = _split_result
                    # Stil tag'leri (italic/bold) — _split_result icinde zaten yoksa sona ekle
                    if _style_tags_str and _style_tags_str not in _t:
                        _t = _t + _style_tags_str

                _ev.text = _t
            # ─────────────────────────────────────────────────────────────────────

            # Final read-independent invariant: cache, dedup and QA can all
            # change an event *after* batch reconstruction. Reject a cue whose
            # original opaque spans were moved, dropped or duplicated.
            _safety_started = __import__('time').perf_counter()
            _safety_reverted_count = 0
            for _safety_index, _ev in enumerate(_ass_reader._subs):
                _source = _original_cues.get(id(_ev))
                if _source is not None and _ev.text != _source:
                    if not _same_control_spans(_source, _ev.text):
                        print(f'{Fore.YELLOW}   [Safety] Control spans changed; keeping source cue.{Style.RESET_ALL}')
                        _flight_line(
                            'safety_check', _safety_index, getattr(_ev, 'style', ''),
                            'control_spans_changed', 'reverted_to_source',
                            before=_source, after=_ev.text,
                        )
                        _safety_reverted_count += 1
                        _ev.text = _source
                        stats_skipped += 1
            _flight_stage(
                'safety_check', 'ok', 'ASS control span güvenlik kontrolü tamamlandı.',
                metrics={'safety_reverted_count': _safety_reverted_count},
                duration_ms=(__import__('time').perf_counter() - _safety_started) * 1000.0,
            )

        # QA edits the in-memory events. Do not publish a partial file yet:
        # the sole atomic write happens after its changes are checked below.
        _before_qa = {id(ev): (ev.text, ev.type) for ev in _ass_reader._subs}
        _qa_res = {}
        _qa_started = __import__('time').perf_counter()
        _qa_line_rescued = 0
        _qa_line_rejected = 0
        _qa_rpt = None
        _qa_subs_all = None
        _qa_excluded = 0
        # ── [QA Rescue Pass] Post-çeviri kurtarma + HTML rapor ───────────────
        if prefs.get('qa_rescue_pass', True):
            try:
                from ass_qa_checker import run_qa_rescue_pass
                from processor.qa_rescue import filter_rescue_subs
                _qa_subs_all = _ass_reader._subs if hasattr(_ass_reader, '_subs') else None
                _qa_subs = None
                if _qa_subs_all is not None:
                    # Yayın öncesi Safety kapısıyla uyumsuz (etiketli /
                    # kod-korumalı) ya da çevrilmeye değmeyen (kısa özel
                    # isim / ünlem / ses efekti) satırlar modele hiç
                    # gönderilmez → boş AI çağrısı ve [Safety] reddi olmaz.
                    _qa_subs, _qa_excluded = filter_rescue_subs(
                        list(_qa_subs_all), _original_cues, prefs)
                    if _qa_excluded:
                        print(f"{Fore.YELLOW}   [QA-Rescue] {_qa_excluded} satır önceden elendi "
                              f"(Safety uyumu / çeviri gerekmez); AI çağrısı yapılmadı.{Style.RESET_ALL}")
                if _qa_subs is not None:
                    _qa_rpt  = get_report()
                    _qa_anime = prefs.get('media_title', '') or prefs.get('series_title', '')
                    _qa_original_translate_batch = translator.translate_batch if translator else None
                    _qa_original_single_line = getattr(translator, 'translate_single_line', None) if translator else None
                    _qa_adapter_installed = False
                    _qa_single_adapter_installed = False
                    if _qa_original_translate_batch is not None:
                        def _qa_tr_adapter(lines, *args, **kwargs):
                            return _flight_call(
                                'qa_rescue', lines,
                                lambda: _qa_original_translate_batch(lines, *args, **kwargs),
                            )
                        try:
                            translator.translate_batch = _qa_tr_adapter
                            _qa_adapter_installed = True
                        except Exception:
                            pass
                    if _qa_original_single_line is not None:
                        def _qa_single_adapter(text, *args, **kwargs):
                            return _flight_call(
                                'qa_rescue', [text],
                                lambda: _qa_original_single_line(text, *args, **kwargs),
                            )
                        try:
                            translator.translate_single_line = _qa_single_adapter
                            _qa_single_adapter_installed = True
                        except Exception:
                            pass
                    try:
                        _qa_res  = run_qa_rescue_pass(
                            pysubs2_subs = _qa_subs,
                            en_file_path = filepath,   # filepath = islenen ASS dosyasi
                            translator   = translator,
                            prefs        = prefs,
                            output_path  = output_path,
                            report       = _qa_rpt,
                            anime_title  = _qa_anime,
                            verbose      = True,
                            save_output  = False,
                        )
                    finally:
                        if _qa_adapter_installed:
                            try:
                                translator.translate_batch = _qa_original_translate_batch
                            except Exception:
                                pass
                        if _qa_single_adapter_installed:
                            try:
                                translator.translate_single_line = _qa_original_single_line
                            except Exception:
                                pass
                    if _qa_res.get('rescued', 0) > 0:
                        print(f"{Fore.GREEN}   [QA-Rescue] {_qa_res['rescued']} satır kurtarıldı, "
                              f"{_qa_res.get('remaining',0)} hâlâ İngilizce{Style.RESET_ALL}")
                        try:
                            from notif_bus import push_notif as _pn
                            _pn('qa_rescue', 'positive', 6000)
                        except Exception: pass
                    if _flight is not None:
                        _flight.record_stage('qa_rescue', 'ok', f"{_qa_res.get('rescued', 0)} satır kurtarıldı", metrics={
                            'rescued': int(_qa_res.get('rescued', 0) or 0),
                            'remaining': int(_qa_res.get('remaining', 0) or 0),
                        })
            except ProviderHalt:
                raise
            except Exception as _qa_err:
                print(f"{Fore.YELLOW}   [QA-Rescue] Atlandı ({type(_qa_err).__name__}); ayrıntılar gizli{Style.RESET_ALL}")
        if not isinstance(_qa_res, dict):
            _qa_res = {}
        # Filtreleme rapor sayaçlarını bozmasın: QA yalnızca uygun adayları
        # gördüğü için total_tr/ok, dosyadaki tüm Dialogue sayısıyla hizalanır.
        if _qa_excluded and _qa_rpt is not None and _qa_subs_all is not None:
            try:
                _qa_full_total = sum(
                    1 for _qe in _qa_subs_all
                    if getattr(_qe, 'type', '') != 'Comment')
                _qa_stats_now = dict(getattr(_qa_rpt, 'qa_stats', None) or {})
                if _qa_stats_now and int(_qa_stats_now.get('total_tr') or 0) != _qa_full_total:
                    _qa_stats_now['total_tr'] = _qa_full_total
                    _qa_stats_now['ok'] = max(
                        0, _qa_full_total - int(_qa_stats_now.get('untranslated') or 0))
                    _qa_rpt.set_qa_stats(_qa_stats_now)
            except Exception:
                pass
        _qa_rejected = 0
        for _qa_index, _ev in enumerate(_ass_reader._subs):
            _was_text, _was_type = _before_qa[id(_ev)]
            _qa_outcome = ''
            _source = _original_cues[id(_ev)]
            if _ev.text != _was_text or _ev.type != _was_type:
                _qa_probe = _protect_inline(_was_text, dialect='ass')
                _after_probe = _protect_inline(_ev.text, dialect='ass')
                # QA may change ONLY ordinary, single-line dialogue. A cue
                # with original inline controls, even a break added by local
                # layout, is ineligible for rescue. No model-invented break or
                # escaped formatting is allowed to enter this publication.
                _safe_qa = (not _qa_probe.reason and not _after_probe.reason and
                            not any(k == 'opaque' for k, _ in _qa_probe.parts) and
                            not any(k == 'opaque' for k, _ in _after_probe.parts) and
                            _ev.text != _was_text and _ev.text.strip() and
                            '\n' not in _ev.text and '\r' not in _ev.text and
                            (_ev.type == _was_type or
                             (_was_type == 'Comment' and _ev.type == 'Dialogue' and
                              prefs.get('qa_rescue_signs', True))))
                if not _safe_qa:
                    _ev.text, _ev.type = _was_text, _was_type
                    _qa_rejected += 1
                    _qa_outcome = 'rejected'
                elif _ev.text != _was_text:
                    _qa_outcome = 'rescued'
            if not _same_control_spans(_source, _ev.text):
                _ev.text = _source
                _ev.type = 'Comment' if _was_type == 'Comment' else _was_type
                _qa_rejected += 1
                _qa_outcome = 'rejected'
            if _qa_outcome:
                _flight_line(
                    'qa_rescue', _qa_index, getattr(_ev, 'style', ''),
                    'untranslated_in_main_or_song', _qa_outcome,
                    before=_was_text, after=_ev.text,
                )
                if _qa_outcome == 'rescued':
                    _qa_line_rescued += 1
                else:
                    _qa_line_rejected += 1
        if _qa_rejected:
            print(f'{Fore.YELLOW}   [Safety] {_qa_rejected} QA edit(s) rejected; prior safe cue retained.{Style.RESET_ALL}')
        _flight_stage(
            'qa_rescue', 'ok' if prefs.get('qa_rescue_pass', True) else 'skipped',
            f"QA-Rescue {_qa_line_rescued} satırı kurtardı; {_qa_line_rejected} satırı reddetti; "
            f"{_qa_excluded} satır önceden elendi.",
            metrics={
                'rescued_lines': _qa_line_rescued,
                'reported_rescued': _qa_res.get('rescued', 0),
                'remaining_lines': _qa_res.get('remaining', 0),
                'rejected_lines': _qa_line_rejected,
                'prefilter_excluded': _qa_excluded,
            },
            duration_ms=(__import__('time').perf_counter() - _qa_started) * 1000.0,
        )

        # Count the dialogue actually changed in memory, not successful API
        # attempts: a model can echo English or a later safety check can undo
        # an edit. Fail-safe must run BEFORE the sole file publication.
        if prefs.get('translate'):
            stats_translated = sum(
                _visible_text(ev.text) != _visible_text(_original_cues[id(ev)])
                for ev in _ass_reader._subs
            )
            _to_translate_count = sum(not item.get('skip_translation')
                                      for item in structured_events)
            if (prefs.get('fail_safe_translation', False) and
                    _to_translate_count and not stats_translated):
                _err_msg = (
                    f'[FAIL-SAFE] Altyazı çevirisi tamamen başarısız: '
                    f'{_to_translate_count} uygun satırdan hiçbiri çevrilmedi. '
                    'Önceki çıktı korundu.'
                )
                print(f'{Fore.RED}   {_err_msg}{Style.RESET_ALL}')
                try:
                    from notif_bus import push_notif as _pn
                    _pn('fail_safe', 'negative')
                except Exception:
                    pass
                raise SubtitleTranslationError(_err_msg)

        # Helper/QA paths may catch exceptions while retaining source text.
        # Never publish an apparently successful ASS after a provider's 4xx.
        if prefs.get('translate', True):
            require_translator(translator)

        # Final structural check and the ONE atomic publication. If any event
        # was reordered, a field changed, or a save fails, the output remains
        # absent (or keeps its previous contents) rather than half-translated.
        _save_output_started = __import__('time').perf_counter()
        _save_ass_keeping_source(
            filepath, output_path, _ass_reader._subs, _original_cues,
            encoding_used, time_offset=time_offset,
            language=(prefs.get('target_language_code', 'tr')
                      if prefs.get('translate') and prefs.get('write_language_header', True)
                      else None),
            style_mode=font_size_mode, source_bytes=_ass_source_bytes,
            disk_source_bytes=_disk_source_bytes,
            source_signatures=_source_signatures,
            allow_comment_promotion=(prefs.get('translate') and prefs.get('qa_rescue_pass', True)
                                     and prefs.get('qa_rescue_signs', True)),
        )
        _flight_stage(
            'save_output', 'ok', 'Çeviri çıktısı atomik olarak kaydedildi.',
            metrics={'output_file': os.path.basename(output_path)},
            duration_ms=(__import__('time').perf_counter() - _save_output_started) * 1000.0,
        )
        print(f"{Fore.GREEN}   [OK] Altyazı kaydedildi: {os.path.basename(output_path)}{Style.RESET_ALL}")
        try:
            from notif_bus import push_notif as _pn
            _pn('file_saved', 'positive', 4000)
        except Exception:
            pass
        # ─────────────────────────────────────────────────────────────────────

        # ── [Aşama 1] CPS/CPL Doğrulama Özeti ────────────────────────────
        _validator_started = __import__('time').perf_counter()
        _validator_warn_count = 0
        _validator_critical_count = 0
        _validator_average_cps = 0
        _timing_overlap_count = 0

        if _VALIDATOR_AVAILABLE and prefs.get('validate_cps_cpl', True):
            try:
                _val_results = _validate_all(structured_events)
                _val_summary = _summarize_validation(_val_results)
                _crit = _val_summary.get('criticals', 0)
                _warn = _val_summary.get('warnings', 0)
                _scroll = _val_summary.get('scroll_credits', 0)
                _avg_cps = _val_summary.get('avg_cps', 0)
                _validator_warn_count = _warn
                _validator_critical_count = _crit
                _validator_average_cps = _avg_cps
                _max_cps = _val_summary.get('max_cps', 0)
                _max_cpl = _val_summary.get('max_cpl', 0)
                if _crit > 0 or _warn > 0:
                    print(f"{Fore.YELLOW}   [Validator] CPS/CPL: {_warn} uyarı, {_crit} kritik "
                          f"| Avg CPS={_avg_cps}, Max CPS={_max_cps}, Max CPL={_max_cpl}{Style.RESET_ALL}")
                    # Kritik olanları rapora quality_flag olarak ekle
                    _rpt_now = get_report()
                    if _rpt_now:
                        for _vr in _val_summary.get('details_warn', [])[:20]:
                            if _vr.cps_critical:
                                _rpt_now.add_quality_flag(
                                    'cps_critical',
                                    _vr.plain_text[:80],
                                    f"CPS={_vr.cps:.1f} ({_vr.duration_ms}ms)"
                                )
                                _rpt_now.add_cps_violation()  # [P2] Kalite skoru cezasi
                            elif _vr.cpl_warning and not _vr.cps_warning:
                                _rpt_now.add_quality_flag(
                                    'cpl_long',
                                    _vr.plain_text[:80],
                                    f"CPL={_vr.max_cpl} karakter"
                                )
                else:
                    print(f"{Fore.GREEN}   [Validator] CPS/CPL OK — "
                          f"Avg={_avg_cps} CPS, Max={_max_cpl} CPL{Style.RESET_ALL}")
                if _scroll:
                    print(f"{Fore.CYAN}   [Validator] {_scroll} banner/scroll efekti satırı atlandı.{Style.RESET_ALL}")
            except Exception as _ve:
                pass  # Doğrulama opsiyonel — hata pipeline'ı durdurmasın
        # ────────────────────────────────────────────────────────────────

        # ── [Asama 3] Timing Ortusme Tespiti ─────────────────────────────
        if _VALIDATOR_AVAILABLE and prefs.get('check_timing_overlaps', True):
            try:
                from subtitle_validator import find_timing_overlaps, summarize_overlaps
                _ov = find_timing_overlaps(structured_events)
                _ov_sum = summarize_overlaps(_ov)
                _ov_crit = _ov_sum.get('critical', 0)
                _ov_total = _ov_sum.get('total', 0)
                _timing_overlap_count = _ov_total
                if _ov_crit > 0:
                    print(f"{Fore.RED}   [Timing] {_ov_crit} kritik ortusme (100ms+) tespit edildi!{Style.RESET_ALL}")
                    _rpt_ov = get_report()
                    if _rpt_ov:
                        for _o in _ov_sum.get('details', [])[:10]:
                            if _o.get('overlap_ms', 0) > 100:
                                _rpt_ov.add_quality_flag(
                                    'timing_overlap',
                                    _o.get('text_a', '')[:60],
                                    f"Ortusme: {_o['overlap_ms']}ms — sonraki: {_o.get('text_b','')[:30]}"
                                )
                                _rpt_ov.add_timing_overlap()  # [P2] Kalite skoru cezasi
                elif _ov_total > 0:
                    print(f"{Fore.YELLOW}   [Timing] {_ov_total} hafif dokunma/ortusme (< 100ms){Style.RESET_ALL}")
                else:
                    print(f"{Fore.GREEN}   [Timing] Timing OK — ortusme yok{Style.RESET_ALL}")
            except Exception:
                pass
        # ────────────────────────────────────────────────────────────────
        _flight_stage(
            'validator_timing',
            'ok' if (_VALIDATOR_AVAILABLE and (prefs.get('validate_cps_cpl', True) or prefs.get('check_timing_overlaps', True))) else 'skipped',
            'CPS/CPL ve timing örtüşme denetimleri tamamlandı.',
            metrics={
                'cps_warnings': _validator_warn_count,
                'cps_criticals': _validator_critical_count,
                'average_cps': _validator_average_cps,
                'timing_overlaps': _timing_overlap_count,
            },
            duration_ms=(__import__('time').perf_counter() - _validator_started) * 1000.0,
        )

        # ── Kalite Raporu + Kara Kutu Günlük Kaydı Finalize ─────────
        if prefs.get('generate_html_report', True):
            try:
                _rpt = get_report()
                if _rpt:
                    _mode = getattr(translator, "_mode_used", "EN") if translator else "EN"
                    _series = prefs.get("media_title", "") or prefs.get("series_title", "")
                    _dur = __import__("time").time() - _report_start_time
                    _rpt.finalize(output_path, duration_sec=_dur, mode=_mode, series_title=_series)
                    _rpath = _rpt.save()
                    if _rpath:
                        print(f"{Fore.CYAN}   [Rapor] HTML raporu oluşturuldu: {os.path.basename(_rpath)}{Style.RESET_ALL}")
            except Exception as _re:
                pass
        if _flight is not None and output_path:
            try:
                _flight.record_stage('save_output', 'ok', f"Çıktı kaydedildi: {os.path.basename(output_path)}", metrics={
                    'translated': int(stats_translated),
                    'skipped': int(stats_skipped),
                })
                _flight.finalize(success=True, final_stats={
                    'translated': int(stats_translated),
                    'skipped': int(stats_skipped),
                })
                _fl_paths = _flight.save_bundle(output_path)
                if _fl_paths and _fl_paths.get('markdown'):
                    print(f"{Fore.CYAN}   [Günlük] Kara kutu kaydı oluşturuldu: Günlük Kayıtları/{os.path.basename(_fl_paths['markdown'])}{Style.RESET_ALL}")
            except Exception:
                pass
        # ───────────────────────────────────────────────────────────

        # ── BÖLÜM BAĞLAMINI KAYDET (Cross-Episode) ───────────────────────────
        # Bu bölümün son satırlarını bir sonraki bölüm için sakla.
        if prefs.get('use_episode_context', True):
            try:
                from episode_context import save_episode_context
                _ec_series  = prefs.get("media_title", "") or prefs.get("series_title", "")
                _ec_season  = prefs.get("season")
                _ec_episode = prefs.get("episode")

                # Do not create unverified filename-based memory keys, and do
                # not store unordered context when an episode number is unknown.
                if _ec_series and _ec_episode and translator:
                    _ec_pairs = translator.get_context_window()
                    if _ec_pairs:
                        save_episode_context(_ec_series, _ec_pairs, season=_ec_season, episode=_ec_episode)
            except Exception as _ece2:
                pass
        # ─────────────────────────────────────────────────────────────────────

        # EKSTRA FORMATLAR (SRT / VTT)
        file_base = os.path.splitext(output_path)[0]
        
        needed_formats = prefs.get('sub_format', 'ASS')
        if needed_formats == 'ALL' or needed_formats == 'SRT':
            save_as_srt(structured_events, file_base + ".srt")
            
        if needed_formats == 'ALL' or needed_formats == 'VTT':
            save_as_vtt(structured_events, file_base + ".vtt")
        
        # ── [GUI Stats] _last_run_stats.json yaz ─────────────────────────────
        # manual_gui.py _on_done bu dosyayi okur ve kullaniciya gosterir.
        try:
            _stats_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_last_run_stats.json")
            _cache_hits  = stats_translated - sum(1 for e in structured_events if not e.get('skip_translation') and not e.get('_from_cache', False)) if hasattr(structured_events[0] if structured_events else {}, 'get') else 0
            # Daha guvenilir: translation_cache metadata yerine prefs'ten
            _fuzzy_hits  = getattr(translation_cache, '_fuzzy_hit_count', 0) if translation_cache else 0
            _cps_fixed   = sum(1 for e in structured_events if e.get('_cps_shortened', False))
            _song_lines  = sum(1 for e in structured_events if e.get('type') == 'song' or is_song_style_name(e.get('style', '')))
            _stats_data  = {
                "translated":    stats_translated,
                "skipped":       stats_skipped,
                "total":         len(structured_events),
                "fuzzy_hits":    _fuzzy_hits,
                "cps_shortened": _cps_fixed,
                "song_lines":    _song_lines,
                "output_file":   os.path.basename(output_path),
                "duration_sec":  round(__import__("time").time() - _report_start_time, 1),
                "force_mode":    bool(prefs.get('force_translate', False)),  # [STATS] cache devre disi mi?
            }
            import json as _json_stats
            import tempfile as _tmp_stats
            _sp_dir = os.path.dirname(_stats_path)
            with _tmp_stats.NamedTemporaryFile(mode='w', encoding='utf-8', suffix='.tmp',
                                               dir=_sp_dir, delete=False) as _sf:
                _json_stats.dump(_stats_data, _sf, ensure_ascii=False, indent=2)
                _sf_tmp = _sf.name
            os.replace(_sf_tmp, _stats_path)
        except Exception:
            pass
        # ─────────────────────────────────────────────────────────────────────

        # ── Adaptif Öğrenici: Bu dosyadan öğrenilen pattern'leri kaydet ──────
        # Her dosya çevirisi bittikten sonra _learned_skip_patterns.json güncellenir.
        # Böylece sistem her geçen dosyayla daha zeki hale gelir.
        try:
            _learner_save()
        except Exception as _le:
            record("worker_error", level="WARNING", stage="translation", exc=_le)
            print(f"   [Learner] Pattern kaydetme hatası (kritik değil, {type(_le).__name__}); ayrıntılar gizli")
        # ─────────────────────────────────────────────────────────────────────

        # Başarılı
        return _flight_return({
            "success": True,
            "translated": stats_translated,
            "skipped": stats_skipped
        })
            
    except SubtitleTranslationError as exc:
        try:
            if _flight:
                _flight.record_error('pipeline', f'{type(exc).__name__}: {exc}')
            _flight_finish(False)
        except Exception:
            pass
        raise  # Fail-safe has a fixed message/count, never user file content.
    except SubtitleDocumentError as exc:
        # Do not print an arbitrary exception message even from a document
        # adapter; only this exact, app-authored fail-safe text is public.
        record("worker_error", stage="translation", exc=exc)
        try:
            if _flight:
                _flight.record_error('pipeline', f'{type(exc).__name__}: {exc}')
            _flight_finish(False)
        except Exception:
            pass
        safe_error = ("No safe cue translation; fail-safe left the output untouched"
                      if str(exc) == "No safe cue translation; fail-safe left the output untouched"
                      else "Subtitle preflight failed; previous output untouched.")
        print(f"{Fore.RED}   [!] {safe_error}{Style.RESET_ALL}")
        return _flight_return({"success": False, "error": safe_error})
    except ProviderHalt as exc:
        # Numeric status and fixed guidance only: no account/body/prompt/URL.
        print(f"{Fore.RED}   [!] {exc}{Style.RESET_ALL}")
        try:
            if _flight:
                _flight.record_error('pipeline', f'{type(exc).__name__}: {exc}')
            _flight_finish(False)
        except Exception:
            pass
        return {"success": False, "error": str(exc)}
    except Exception as e:
        # HTTP exceptions can include ?key=... URLs, provider bodies or local
        # paths. The private journal retains only a closed-schema event/type and
        # app-owned frame; the live UI receives no exception text or traceback.
        record("worker_error", stage="translation", exc=e)
        try:
            if _flight:
                _flight.record_error("pipeline", f"{type(e).__name__}: {e}")
                _flight_complete_stages()
                _flight.finalize(success=False)
                _flight.save_bundle(output_path or filepath)
        except Exception:
            pass
        safe_error = "İşlem hatası; ayrıntılar Tanılama Günlüğü'nde (özel içerik gösterilmez)."
        print(f"{Fore.RED}   [!] {safe_error}{Style.RESET_ALL}")
        return {"success": False, "error": safe_error}

# -------------------------------------------------------------------------
# SOCIAL MEDIA HELPER FUNCTIONS (Subtitle Slicing & Censorship)
# -------------------------------------------------------------------------

BAD_WORDS = [
    "siktir", "amk", "aq", "amına", "yarak", "oç", "piç", "kahpe", "yavşak", 
    "sikik", "götveren", "götü", "memesi", "taşşak", "fuck", "shit", "bitch", 
    "bastard", "dick", "pussy", "anal", "oral", "porno", "sex", "seks", "31",
    "yarrak", "amcık", "tten", "gtten", "siktim", "sokayım"
]

def censor_text(text):
    """Metin içindeki küfürleri sansürler (*)."""
    text_lower = text.lower()
    
    # Basit kelime bazlı sansür
    for bad in BAD_WORDS:
        if bad in text_lower:
            # Kelimenin orijinal halini bulup eşleşen kısmı * yap
            # Regex ile Case-Insensitive replace
            pattern = re.compile(re.escape(bad), re.IGNORECASE)
            text = pattern.sub(lambda m: '*' * len(m.group()), text)
            
    return text

def extract_segment_subtitle(source_path, start_sec, end_sec, output_path, target_res_x=None, target_res_y=None):
    """
    Belirli bir zaman aralığındaki altyazıları kesip çıkarır.
    Zamanları 0:00:00'a göre öteler (Shift).
    Küfürleri sansürler.
    PlayRes değerlerini hedef çözünürlüğe göre günceller (Layout Fix).
    
    Args:
        source_path: Orijinal ASS dosyası
        start_sec: Kesitin videodaki başlangıç saniyesi
        end_sec: Kesitin videodaki bitiş saniyesi
        output_path: Çıktı ASS dosyasının yolu
        target_res_x: Hedef video genişliği (örn: 1080)
        target_res_y: Hedef video yüksekliği (örn: 1920)
    """
    if not os.path.exists(source_path): return False
    
    try:
        with open(source_path, 'r', encoding='utf_8_sig') as f:
            lines = f.readlines()
            
        header = []
        events = []
        styles = []
        
        # Parse logic
        format_idx = -1
        in_events = False
        in_styles = False
        style_format_indices = {} # map "Fontsize" -> index
        
        for line in lines:
            line_s = line.strip()
            
            if line_s == "[V4+ Styles]":
                in_styles = True
                in_events = False
                header.append(line)
                continue
                
            if line_s == "[Events]":
                in_events = True
                in_styles = False
                header.append(line)
                continue
            
            if in_styles:
                if line_s.startswith("Format:"):
                    # Format: Name, Fontname, Fontsize, PrimaryColour, ...
                    parts = line_s[7:].split(',')
                    parts = [p.strip() for p in parts]
                    for idx, p in enumerate(parts):
                        style_format_indices[p] = idx
                    header.append(line)
                    continue
                
                if line_s.startswith("Style:"):
                    # Style: Default,Arial,20,&H00FFFFFF,...
                    # Font normalization for social media clips
                    try:
                        prefix = "Style:"
                        content_part = line[len(prefix):]
                        style_parts = content_part.split(',')
                        
                        if "Fontsize" in style_format_indices:
                            fs_idx = style_format_indices["Fontsize"]
                            if fs_idx < len(style_parts):
                                old_size = float(style_parts[fs_idx])
                                # Normalize: ensure minimum readable size for TV viewing
                                # If too small (< 80), increase to 80
                                # Otherwise keep original size
                                if old_size < 80:
                                    new_size = 80
                                else:
                                    new_size = int(old_size)
                                
                                style_parts[fs_idx] = str(new_size)
                                
                                new_line = prefix + ",".join(style_parts)
                                header.append(new_line)
                                continue
                    except:
                        pass # Keep original if parsing fails
                    
                    header.append(line)
                    continue
                    
            if in_events:
                if line_s.startswith("Format:"):
                    header.append(line)
                    # "Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
                    # Default ASS Format
                    continue
                if line_s.startswith("Dialogue:"):
                    events.append(line)
            else:
                if not in_styles: # Header kısmı (Styles ve Events dışı)
                    # [FIX] Override PlayRes
                    if target_res_x and line_s.lower().startswith("playresx:"):
                        header.append(f"PlayResX: {target_res_x}\n")
                        continue
                    if target_res_y and line_s.lower().startswith("playresy:"):
                        header.append(f"PlayResY: {target_res_y}\n")
                        continue
                        
                    header.append(line)
        
        # [FIX] Ensure PlayRes exists if it wasn't there
        if target_res_x and not any(x.lower().startswith("playresx") for x in header):
            header.insert(1, f"PlayResX: {target_res_x}\n")
        if target_res_y and not any(x.lower().startswith("playresy") for x in header):
            header.insert(2, f"PlayResY: {target_res_y}\n")
        
        # Processing
        new_events = []
        
        def time_to_sec(t_str):
            # h:mm:ss.ms
            parts = t_str.split(':')
            h = int(parts[0])
            m = int(parts[1])
            s = float(parts[2])
            return h * 3600 + m * 60 + s
            
        def sec_to_time(sec):
            # h:mm:ss.ms (2 dijit ms for ASS)
            h = int(sec // 3600)
            rem = sec % 3600
            m = int(rem // 60)
            s = rem % 60
            # 0:00:05.15
            return f"{h}:{m:02d}:{s:05.2f}"
        
        segment_duration = end_sec - start_sec
        
        found_count = 0
        
        for evt in events:
            # Dialogue: 0,0:00:11.81,0:00:15.47,Default,,0,0,0,,Text
            parts = evt.split(',', 9)
            if len(parts) > 9:
                s_str = parts[1]
                e_str = parts[2]
                text = parts[9]
                
                try:
                    s_orig = time_to_sec(s_str)
                    e_orig = time_to_sec(e_str)
                    
                    # Kesişim Kontrolü
                    # Altyazı, bizim segment (start_sec -> end_sec) içinde mi?
                    # Veya bir kısmı giriyor mu? 
                    
                    # Basit Mantık: Altyazının ortası segment içindeyse al.
                    # Veya: Altyazı tamamen segment içindeyse.
                    
                    # Bizim durumumuz: Video kesilecek. Altyazıyı da videonun "yeni 0. saniyesine" göre ayarlamalıyız.
                    # Eğer altyazı 50. saniyede başlıyorsa ve biz 40-60 arasını kesiyorsak,
                    # Yeni altyazı 10. saniyede başlamalı (50 - 40).
                    
                    if e_orig < start_sec: continue # Segmentten önce bitmiş
                    if s_orig > end_sec: continue   # Segmentten sonra başlamış
                    
                    # Shift
                    new_s = max(0, s_orig - start_sec)
                    new_e = min(segment_duration, e_orig - start_sec)
                    
                    if new_e <= new_s: continue
                    
                    # Sansür
                    clean_text = censor_text(text)
                    
                    # Update Line
                    parts[1] = sec_to_time(new_s)
                    parts[2] = sec_to_time(new_e)
                    parts[9] = clean_text # New line
                    
                    new_line = ",".join(parts)
                    new_events.append(new_line)
                    found_count += 1
                    
                except: continue

        # Write Output
        with open(output_path, 'w', encoding='utf_8_sig') as f:
            f.writelines(header)
            f.writelines(new_events)
            
        return found_count > 0
        
    except Exception as e:
        record("worker_error", level="WARNING", stage="translation", exc=e)
        print(f"Sub Slice Error ({type(e).__name__}); ayrıntılar gizli")
        return False

