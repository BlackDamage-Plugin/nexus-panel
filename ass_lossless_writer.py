"""Source-preserving ASS/SSA publication after an independently checked parse.

The vendored pysubs2 reader understands events, but save() reserializes headers,
styles and unknown sections. Here only approved event Text, an explicit time
shift/language header, or an explicitly promoted Comment is patched into the
original document. A preflight must prove the fixed-layout pysubs2 event model
corresponds to EVERY source event before any dialogue is sent to an API.
"""

import os
import re
import tempfile

from subtitle_safety import same_control_spans


class ASSStructureError(ValueError):
    """Input cannot be mapped safely to parsed events."""


# pysubs2 1.8.x reads these *fixed* field orders, regardless of the Format:
# line. A reordered/custom Events Format must not be mistaken for this layout.
_EVENT_FIELDS = {
    '.ass': ('layer', 'start', 'end', 'style', 'name', 'marginl',
             'marginr', 'marginv', 'effect', 'text'),
    '.ssa': ('marked', 'start', 'end', 'style', 'name', 'marginl',
             'marginr', 'marginv', 'effect', 'text'),
}
_TIME = re.compile(r'(-?)(\d{1,2}):(\d{1,2}):(\d{1,2})[.,](\d{1,3})\Z')


def _newline(line: str) -> tuple[str, str]:
    content = line.rstrip('\r\n')
    return content, line[len(content):]


def _lines(document: str) -> list[str]:
    """Split on physical newlines ONLY (splitlines also splits U+2028 in cues)."""
    return [m.group() for m in re.finditer(r'.*?(?:\r\n|\n|\r|\Z)', document, re.DOTALL)
            if m.group()]


def _ass_time(ms: int) -> str:
    ms = max(0, int(ms))
    hours, rest = divmod(ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    seconds, rest = divmod(rest, 1000)
    return f'{hours}:{minutes:02d}:{seconds:02d}.{rest // 10:02d}'


def _ms(value: str) -> int:
    match = _TIME.fullmatch(value.strip())
    if not match:
        raise ASSStructureError(f'Invalid ASS/SSA event timestamp: {value!r}')
    sign, hours, minutes, seconds, fraction = match.groups()
    if int(minutes) >= 60 or int(seconds) >= 60:
        raise ASSStructureError(f'Invalid ASS/SSA event timestamp: {value!r}')
    total = ((int(hours) * 60 + int(minutes)) * 60 + int(seconds)) * 1000
    total += int(fraction) * 10 ** (3 - len(fraction))
    return -total if sign else total


def _original_document(raw: bytes, encoding: str) -> tuple[str, str, bytes]:
    """Decode once; encode back with exactly the source's BOM and endianness."""
    if raw.startswith(b'\xff\xfe'):
        codec, bom, payload = 'utf-16-le', b'\xff\xfe', raw[2:]
    elif raw.startswith(b'\xfe\xff'):
        codec, bom, payload = 'utf-16-be', b'\xfe\xff', raw[2:]
    elif raw.startswith(b'\xef\xbb\xbf'):
        codec, bom, payload = 'utf-8', b'\xef\xbb\xbf', raw[3:]
    else:
        codec = 'utf-8' if encoding.replace('_', '-').lower() == 'utf-8-sig' else encoding
        bom, payload = b'', raw
    try:
        return payload.decode(codec), codec, bom
    except (LookupError, UnicodeError) as exc:
        raise ASSStructureError(f'Cannot decode original ASS/SSA with {codec}') from exc


def _signature(fields: list[str], extension: str) -> tuple:
    """Canonical source event attributes independent of parser-side mutations."""
    cols = dict(zip(_EVENT_FIELDS[extension], fields))
    try:
        if extension == '.ass':
            marked_or_layer = int(cols['layer'].strip())
        else:
            if not re.fullmatch(r'Marked=[01]', cols['marked'].strip(), re.IGNORECASE):
                raise ValueError('invalid SSA Marked field')
            marked_or_layer = cols['marked'].strip().endswith('1')
        return (marked_or_layer, _ms(cols['start']), _ms(cols['end']),
                cols['style'], cols['name'], int(cols['marginl'].strip()),
                int(cols['marginr'].strip()), int(cols['marginv'].strip()),
                cols['effect'])
    except (ValueError, KeyError) as exc:
        raise ASSStructureError('Invalid ASS/SSA source event fields') from exc


def _parsed_signature(ev, extension: str) -> tuple:
    return ((ev.layer if extension == '.ass' else ev.marked), ev.start, ev.end,
            ev.style, ev.name, ev.marginl, ev.marginr, ev.marginv, ev.effect)


def save_ass_keeping_source(source_path: str, output_path: str, subs, original_cues: dict,
                            encoding: str, *, time_offset: float = 0.0,
                            language: str | None = None, style_mode: str = 'preserve',
                            source_bytes: bytes | None = None, dry_run: bool = False,
                            source_signatures: dict | None = None,
                            allow_comment_promotion: bool = False,
                            disk_source_bytes: bytes | None = None) -> dict:
    """Validate and patch source, or raise before touching output.

    Call with dry_run=True before translating; pass its source_signatures back
    on final publication. This binds every parsed event to its original row,
    even if later stages change the event's text, type or shifted times.
    """
    if style_mode != 'preserve':
        raise ASSStructureError('Lossless ASS writer requires font_size_mode=preserve')
    extension = os.path.splitext(source_path)[1].lower()
    if extension not in _EVENT_FIELDS or extension != os.path.splitext(output_path)[1].lower():
        raise ASSStructureError('Same-format .ass/.ssa output required')
    if source_bytes is None:
        with open(source_path, 'rb') as stream:
            raw = stream.read()
    else:
        raw = source_bytes
    document, codec, bom = _original_document(raw, encoding)
    lines = _lines(document)
    if not lines:
        raise ASSStructureError('Empty ASS/SSA document')
    in_events = in_info = False
    event_sections = 0
    fmt = None
    event_rows = []
    info_language_line = None
    info_insert_after = None
    newline_style = '\r\n' if document.count('\r\n') > document.count('\n') / 2 else '\n'

    for row_idx, original in enumerate(lines):
        content, ending = _newline(original)
        section = content.lstrip('\ufeff').strip().lower()
        if section.startswith('[') and section.endswith(']'):
            in_info = section == '[script info]'
            in_events = section == '[events]'
            if in_events:
                event_sections += 1
            continue
        if in_info:
            if section.startswith('language:'):
                info_language_line = row_idx
            if section.startswith('scripttype:'):
                info_insert_after = row_idx
        if not in_events:
            continue
        if re.match(r'^format\s*:', content, re.I):
            next_format = tuple(field.strip().lower() for field in content.split(':', 1)[1].split(','))
            if next_format != _EVENT_FIELDS[extension] or (fmt is not None and next_format != fmt):
                raise ASSStructureError('Unsupported/reordered ASS/SSA Events Format for pysubs2')
            fmt = next_format
            continue
        match = re.match(r'^(Dialogue|Comment)(\s*:\s*)(.*)$', content, re.I)
        if not match:
            continue
        if fmt is None:
            raise ASSStructureError('Event encountered before Events Format')
        fields = match.group(3).split(',', len(fmt) - 1)
        if len(fields) != len(fmt):
            raise ASSStructureError('Malformed ASS/SSA event field count')
        event_rows.append((row_idx, match, fields, ending))

    if event_sections != 1 or fmt is None:
        raise ASSStructureError('Expected exactly one [Events] section and its Format')
    if len(event_rows) != len(subs) or len(original_cues) != len(subs):
        raise ASSStructureError(f'Event count mismatch: source={len(event_rows)}, parser={len(subs)}')
    if source_signatures is not None and len(source_signatures) != len(event_rows):
        raise ASSStructureError('Source-event signature count changed')
    if language is not None and not re.fullmatch(r'[A-Za-z]{2,5}', language):
        raise ASSStructureError('Invalid language header')

    snapshots = {}
    translated = 0
    for row_idx, match, fields, ending in event_rows:
        ev = subs[len(snapshots)]
        event_id = id(ev)
        if event_id in snapshots or event_id not in original_cues:
            raise ASSStructureError('Parsed event identity changed during processing')
        original_sig = _signature(fields, extension)
        if fields[-1] != original_cues[event_id]:
            raise ASSStructureError(f'Source cue differs from parsed event at line {row_idx + 1}')
        if source_signatures is not None:
            if source_signatures.get(event_id) != original_sig:
                raise ASSStructureError(f'Source event mapping changed at line {row_idx + 1}')
        elif dry_run and (ev.type != match.group(1) or
                          _parsed_signature(ev, extension) != original_sig):
            raise ASSStructureError(f'Parsed event differs from source at line {row_idx + 1}')
        snapshots[event_id] = original_sig
        if ev.style != original_sig[3] or ev.name != original_sig[4] or ev.effect != original_sig[8]:
            raise ASSStructureError(f'Unrequested ASS/SSA style/actor/effect edit at line {row_idx + 1}')
        if (ev.marginl, ev.marginr, ev.marginv) != original_sig[5:8]:
            raise ASSStructureError(f'Unrequested ASS/SSA margins edit at line {row_idx + 1}')
        if ev.type != match.group(1):
            if not (allow_comment_promotion and match.group(1) == 'Comment' and
                    ev.type == 'Dialogue'):
                raise ASSStructureError(f'Unrequested ASS/SSA event type edit at line {row_idx + 1}')
        if not time_offset and (ev.start, ev.end) != original_sig[1:3]:
            raise ASSStructureError(f'Unrequested ASS/SSA timing edit at line {row_idx + 1}')
        if (ev.layer if extension == '.ass' else ev.marked) != original_sig[0]:
            raise ASSStructureError(f'Unrequested ASS/SSA layer/marked edit at line {row_idx + 1}')

        source_text = fields[-1]
        if ev.text != source_text:
            if not same_control_spans(source_text, ev.text):
                raise ASSStructureError(f'Unsafe ASS cue at source line {row_idx + 1}')
            fields[-1] = ev.text
            translated += 1
        if time_offset:
            delta = round(time_offset * 1000)
            fields[1] = _ass_time(original_sig[1] + delta)
            fields[2] = _ass_time(original_sig[2] + delta)
        if ev.text != source_text or time_offset or ev.type != match.group(1):
            lines[row_idx] = ev.type + match.group(2) + ','.join(fields) + ending

    if language is not None:
        if info_language_line is not None:
            content, ending = _newline(lines[info_language_line])
            current = content.split(':', 1)[1].strip()
            if current != language:
                prefix = content[:content.index(':') + 1]
                lines[info_language_line] = f'{prefix} {language}{ending}'
        elif info_insert_after is not None:
            lines.insert(info_insert_after + 1, f'Language: {language}{newline_style}')
        else:
            raise ASSStructureError('Cannot locate [Script Info] header for language update')

    result = ''.join(lines)
    try:
        data = bom + result.encode(codec)
        upgraded = False
    except UnicodeEncodeError:
        data = result.encode('utf-8-sig')
        upgraded = True
    info = {'translated_events': translated, 'encoding_upgraded': upgraded}
    if dry_run:
        info['source_signatures'] = snapshots
        return info
    parent = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(parent, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=parent, suffix='.ass.tmp', delete=False) as stream:
            temp = stream.name
            stream.write(data)
        _expected_disk = disk_source_bytes if disk_source_bytes is not None else source_bytes
        if _expected_disk is not None:
            # Preflight captured these bytes before an API call. An external
            # edit in the meantime must not be silently overwritten.
            with open(source_path, 'rb') as stream:
                if stream.read() != _expected_disk:
                    raise ASSStructureError('Source changed during translation; output untouched')
        os.replace(temp, output_path)
    finally:
        if temp and os.path.exists(temp):
            os.unlink(temp)
    return info
