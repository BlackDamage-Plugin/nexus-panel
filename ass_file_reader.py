"""Compatibility exports for the vendored pysubs2 ASS reader.

The previous star-import from ``ass_reader`` imported no functions (its
__init__.py has no exports), so the pipeline always fell back to split(',', 9)
even when pysubs2 was installed. Keep the old import path, but expose the
actual reader and utilities explicitly.
"""
from ass_reader.reader import ASSFileReader, is_karaoke_line, detect_line_type
from ass_reader.pysubs_utils import (
    build_structured_events_pysubs2,
    pysubs2_event_to_parts,
    pysubs2_save_from_structured,
    validate_script_info,
    write_language_header,
)
