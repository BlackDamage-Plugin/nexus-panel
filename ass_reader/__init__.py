"""
ass_reader/__init__.py
======================
ASS okuma paketi public API.

FIX29: Bu dosya yanlışlıkla _vendor/__init__.py içeriğiyle değiştirilmişti
(vendor docstring'i) → `from ass_file_reader import build_structured_events_pysubs2`
ImportError veriyordu → pipeline her dosyada gizlice LEGACY split(',',9)
fallback'ine düşüyordu; pysubs2 yolu, KaraPre, validate_script_info ve
write_language_header HİÇ ÇALIŞMIYORDU.
"""
import ass_vendor_setup  # noqa

from ass_reader.reader import (
    ASSFileReader,
    detect_line_type,
    is_karaoke_line,
    actor_line_hints,
    get_plain_text,
    _color_to_ass,
)
from ass_reader.pysubs_utils import (
    build_structured_events_pysubs2,
    pysubs2_event_to_parts,
    pysubs2_save_from_structured,
    load_ass,
    quick_event_stats,
    validate_script_info,
    analyze_margin_positioning,
    write_language_header,
    analyze_fonts,
)

__all__ = [
    'ASSFileReader',
    'detect_line_type', 'is_karaoke_line', 'actor_line_hints', 'get_plain_text',
    'build_structured_events_pysubs2', 'pysubs2_event_to_parts',
    'pysubs2_save_from_structured', 'load_ass', 'quick_event_stats',
    'validate_script_info', 'analyze_margin_positioning',
    'write_language_header', 'analyze_fonts',
]
