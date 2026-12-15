"""Deterministic, privacy-preserving parsing of numbered subtitle responses.

The model's echoed Original field is never a translation. Indices are the only
alignment key; plain multi-line text is deliberately not positionally guessed.
This module has no network or subtitle content dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Iterable, Sequence


NX_RE = re.compile(r"⟪NX_[0-9]{4,}⟫")
NX_CANDIDATE_RE = re.compile(r"⟪[^⟫\r\n]{0,40}⟫|⟪NX_[0-9]{0,12}|(?<!\w)NX_[0-9]{1,12}|[⟪⟫]", re.I)
_RAW_ASS_RE = re.compile(r"\{[^{}\r\n]*\\[^{}\r\n]*\}|\\[Nnh]|\\(?:i|b|u|s|pos|move|an|fs|c|fad|t|k|p)(?=[0-9(]|$|[\s\\{}])", re.I)
_RAW_HTML_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9_.:-]*(?:\s[^<>]*)?\s*/?>", re.I)
_LEGACY_MARKER_RE = re.compile(r"__(?:[A-Za-z][A-Za-z0-9_]*|T\s*\d+)__|⟦SEP⟧|§§\d+§§")
_BULLET_RE = re.compile(r"^\s*(?:[-*•]\s+|[–—]\s+)")
_NUMBER_RE = re.compile(r"^\s*(?:\d{1,4}[.)]\s+|\d{1,4}:\s+)")
_HEADER_RE = re.compile(
    r"^\s*(?:(?:[-*•]\s+)?(?:#\s*(?P<hash>\d{1,4})|\[L\s*(?P<bracket>\d{1,4})\]|"
    r"L\s*(?P<letter>\d{1,4})(?=[:.\s])|(?P<plain>\d{1,4})(?=\s*[.)：:]|\s*$)))"
    r"(?:\s*[.)：:]\s*|\s+|$)(?P<rest>.*)$", re.I)
_LABEL_RE = re.compile(r"^\s*(?P<label>Original(?:\s*\([^)]*\))?|Reference(?:\s*\([^)]*\))?|Translation)\s*(?:>|:|：)\s*(?P<body>.*)$", re.I)
_REVERSE_RE = re.compile(r"^\s*Translation\s*(?:>|:|：)\s*(?:#\s*(?P<hash>\d{1,4})(?:[.)：:]\s*|\s+)|(?P<plain>\d{1,4})[.)：:]\s*)(?P<body>.*)$", re.I)
_NOTE_RE = re.compile(r"^\s*(?:(?:note|notes|explanation|summary|comment|açıklama)\s*:|here(?:'s| is| are)\b|sure[,!]?\s+(?:here|i)|of course[,!]?\s+(?:here|i)|i (?:kept|translated|have|cannot|can't|apologize)|as an ai|unable to|cannot assist|not allowed|çeviri(?:ler)?(?:nin|si)?(?: aşağıda|:))", re.I)
_FENCE_RE = re.compile(r"^\s*(```+|~~~+)(?:[A-Za-z0-9_-]+)?\s*$")
_PHYSICAL_RE = re.compile(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")

# Conservative: short names and interjections are not proof of untranslated
# English. The common short utterances are meaningful and translatable.
_ENGLISH = frozenset({
    'a', 'an', 'the', 'to', 'of', 'and', 'or', 'is', 'are', 'was', 'were', 'be', 'been', 'being',
    'i', 'you', 'he', 'she', 'it', 'we', 'they', 'me', 'him', 'her', 'us', 'them', 'my', 'your',
    'his', 'its', 'our', 'their', 'this', 'that', 'these', 'those', 'in', 'on', 'at', 'for', 'from',
    'with', 'by', 'as', 'not', 'no', 'yes', 'do', 'does', 'did', 'can', 'could', 'will', 'would',
    'should', 'have', 'has', 'had', 'what', 'why', 'where', 'when', 'who', 'how', 'please', 'hello',
    'hi', 'okay', 'ok', 'good', 'sorry', 'thanks', 'thank', 'stop', 'go', 'come', 'look', 'wait',
    'let', 'get', 'want', 'need', 'know', 'see', 'tell', 'take', 'make', 'open', 'close', 'here',
    'there', 'now', 'then', 'just', 'more', 'very', 'really', 'so', 'but', 'if', 'because', 'only',
    'all', 'one', 'two', 'about', 'into', 'over', 'out', 'up', 'down', 'back', 'again', 'never',
    'always', 'still', 'much', 'too', 'before', 'after', 'same', 'other', 'like', 'well', 'sure',
    'right', 'fine', 'understood', 'hurry', 'help', 'listen', 'stay', 'move', 'hold', 'leave', 'give',
    'say', 'said', 'think', 'going', 'got', 'something', 'anything', 'nothing', 'everything', 'someone',
    'anyone', 'everyone', 'time', 'world', 'way', 'day', 'night', 'morning', 'afternoon', 'evening',
    'home', 'school', 'door', 'room', 'house', 'friend', 'friends', 'father', 'mother', 'brother',
    'sister', 'man', 'woman', 'people', 'person', 'love', 'life', 'heart', 'mind', 'power', 'battle',
    'fight', 'work', 'place', 'find', 'little', 'first', 'last', 'long', 'short', 'new', 'old', 'young',
    'big', 'small', 'next', 'must', 'may', 'might', 'shall', 'cannot', 'am', 'oh', 'ah', 'hey', 'wow',
    'huh', 'uh', 'um', 'hmm', 'alright', 'nah', 'yeah', 'yep', 'nope', 'goodbye', 'welcome',
})
_SHORT_ENGLISH = frozenset({'yes', 'no', 'nah', 'yeah', 'yep', 'nope', 'ok', 'okay', 'alright',
                            'what', 'why', 'who', 'where', 'how', 'hello', 'sorry', 'thanks', 'stop',
                            'wait', 'hurry', 'help', 'understood', 'goodbye', 'please', 'welcome'})
_TURKISH = frozenset({'bir', 'bu', 'şu', 'ben', 'sen', 'biz', 'siz', 'onlar', 've', 'ile', 'için',
                      'ama', 'de', 'da', 'mi', 'mı', 'mu', 'mü', 'ne', 'nasıl', 'neden', 'nerede',
                      'kim', 'hayır', 'evet', 'merhaba', 'tamam', 'lütfen', 'oldu', 'gibi', 'çok',
                      'şimdi', 'sonra', 'önce', 'burada', 'orada', 'daha', 'yok', 'var', 'değil',
                      'sana', 'bana', 'ona', 'beni', 'seni', 'onu', 'bizi', 'sizi', 'onları', 'kadar',
                      'artık', 'hep', 'hiç', 'bile', 'ancak', 'şey', 'şeyler', 'olur', 'olmaz', 'yap',
                      'git', 'gel', 'dur', 'bak', 'bekle', 'al', 'ver', 'ol', 'kal', 'et', 'dedi',
                      'diyor', 'diyordu', 'olabilir', 'söyle', 'bilmiyorum', 'anladım', 'anlıyorum',
                      'üzgünüm', 'teşekkürler', 'sağol'})


@dataclass
class BatchParseResult:
    translations: dict[int, str] = field(default_factory=dict)
    originals: dict[int, str] = field(default_factory=dict)
    issues: tuple[str, ...] = ()
    format: str = "none"

    @property
    def missing(self) -> tuple[int, ...]:
        return tuple(self._missing)

    _missing: tuple[int, ...] = ()


def strip_nx_markers(text: str) -> str:
    """Remove NX-shaped tokens from context; never expose them as dialogue."""
    return NX_CANDIDATE_RE.sub('', text)


def nx_markers(text: str) -> tuple[str, ...]:
    return tuple(NX_RE.findall(text))


def has_malformed_nx(text: str) -> bool:
    return any(not NX_RE.fullmatch(m.group()) for m in NX_CANDIDATE_RE.finditer(text))


def raw_subtitle_control(text: str) -> bool:
    return bool(_RAW_ASS_RE.search(text) or _RAW_HTML_RE.search(text))


def marker_integrity(source: str, translation: str) -> bool:
    """NX and legacy markers must be exact, ordered and non-duplicated."""
    if has_malformed_nx(translation):
        return False
    if nx_markers(source) != nx_markers(translation):
        return False
    if raw_subtitle_control(translation):
        return False
    # The public boundary strips legacy markers from real subtitle cues;
    # when a caller explicitly supplies them, never let the model move them.
    return _LEGACY_MARKER_RE.findall(source) == _LEGACY_MARKER_RE.findall(translation)


def source_is_safe_for_nx(source: str) -> bool:
    return (not _PHYSICAL_RE.search(source) and not has_malformed_nx(source)
            and not raw_subtitle_control(source) and bool(nx_markers(source)))


def is_untranslated_english(source: str, translation: str) -> bool:
    """True only for a conservatively English, unchanged source/translation."""
    def clean(value):
        value = strip_nx_markers(value)
        value = _LEGACY_MARKER_RE.sub('', value)
        return ' '.join(re.findall(r"[\w]+(?:['’][\w]+)?", value.casefold(), re.UNICODE))
    src, dst = clean(source), clean(translation)
    if not src or src != dst:
        return False
    words = src.split()
    if any(word in _TURKISH for word in words) or re.search(r'[çğıöşü]', src):
        return False
    if len(words) == 1:
        return words[0] in _SHORT_ENGLISH
    if len(words) == 2:
        return (words[0] in {'i', 'you', 'we', 'they', 'it', 'he', 'she', 'this', 'that', 'there',
                             'here', 'please', 'do', 'don', 'let', 'what', 'why', 'where', 'who', 'how',
                             'is', 'are', 'can', 'will', 'would'} and words[1] in _ENGLISH)
    return sum(word in _ENGLISH for word in words) >= 2


def _strip_fences(text: str) -> tuple[str, bool]:
    lines = text.splitlines()
    nonempty = [i for i, line in enumerate(lines) if line.strip()]
    if not nonempty:
        return '', False
    first, last = nonempty[0], nonempty[-1]
    if _FENCE_RE.fullmatch(lines[first]) and _FENCE_RE.fullmatch(lines[last]) and first != last:
        return '\n'.join(lines[first + 1:last]), True
    # Some models add a closing fence after a suffix; remove standalone fence
    # lines without stripping literal triple backticks in dialogue.
    return '\n'.join(line for line in lines if not _FENCE_RE.fullmatch(line)), any(_FENCE_RE.fullmatch(line) for line in lines)


def _trim_added_prefix(value: str, source: str) -> str:
    value = value.strip()
    if not _BULLET_RE.match(source):
        value = _BULLET_RE.sub('', value, count=1)
    if not _NUMBER_RE.match(source):
        value = _NUMBER_RE.sub('', value, count=1)
    if not (source.startswith('**') and source.endswith('**')) and value.startswith('**') and value.endswith('**'):
        value = value[2:-2].strip()
    return value


def _header(line: str) -> tuple[int | None, str]:
    match = _HEADER_RE.match(line)
    if not match:
        return None, ''
    number = next((match.group(k) for k in ('hash', 'bracket', 'letter', 'plain') if match.group(k)), None)
    return (int(number), match.group('rest').strip()) if number else (None, '')


def parse_batch_response(text: str, expected: int, sources: Sequence[str] | None = None) -> BatchParseResult:
    """Parse a bounded, numbered provider answer; never infer positional rows.

    A single unnumbered answer is accepted only when it is plainly dialogue
    (not a structural label, refusal, fence or provider error). Duplicate
    conflicting entries are discarded, not shifted to another source index.
    """
    if expected < 1 or not isinstance(text, str) or not text.strip():
        return BatchParseResult(_missing=tuple(range(1, max(0, expected) + 1)))
    sources = list(sources or [])
    source = lambda number: sources[number - 1] if 0 < number <= len(sources) else ''
    cleaned, fenced = _strip_fences(text)
    issues = set()
    if fenced:
        issues.add('markdown_fence')
    if expected == 1:
        visible = [line.strip() for line in cleaned.splitlines() if line.strip()]
        if len(visible) == 1 and _NUMBER_RE.match(visible[0]) and not re.match(r'^\s*(?:#|\[L|L\s*\d)', visible[0], re.I):
            value = _NUMBER_RE.sub('', visible[0], count=1).strip()
            label = _LABEL_RE.match(value)
            if label and label.group('label').casefold().startswith('translation'):
                value = label.group('body').strip()
            if value:
                issues.add('number_bullet_prefix')
                if _NUMBER_RE.match(source(1)):
                    value = visible[0]
                if raw_subtitle_control(value):
                    issues.add('raw_ass_html')
                elif not marker_integrity(source(1), value):
                    issues.add('nx_marker_integrity')
                else:
                    return BatchParseResult({1: value}, {}, tuple(sorted(issues)), 'single_text', ())
                return BatchParseResult({}, {}, tuple(sorted(set(issues) | {'missing_entries'})), 'single_text', (1,))
    current = None
    mode = None
    values: dict[int, list[str]] = {}
    originals: dict[int, str] = {}
    seen: dict[int, list[str]] = {}
    format_name = 'none'
    saw_header = False
    saw_structure = False

    def save() -> None:
        nonlocal current, mode
        if current is None or mode != 'translation' or current not in values:
            return
        value = ' '.join(part.strip() for part in values[current] if part.strip())
        if value:
            seen.setdefault(current, []).append(value)

    for raw in cleaned.splitlines():
        line = raw.strip()
        if not line:
            continue
        reverse = _REVERSE_RE.match(line)
        if reverse and (current is None or reverse.group('hash') is not None):
            save(); current = int(reverse.group('hash') or reverse.group('plain')); mode = 'translation'; saw_header = True
            saw_structure = True; format_name = 'reverse_translation'
            values[current] = [reverse.group('body')]
            continue
        number, rest = _header(line)
        if number is not None:
            if _BULLET_RE.match(line) or re.match(r'^\s*\d+[.)：:]\s*', line):
                issues.add('number_bullet_prefix')
            save(); current = number; mode = None; saw_header = True
            if rest:
                label = _LABEL_RE.match(rest)
                if label:
                    kind = label.group('label').split()[0].casefold()
                    if kind == 'translation':
                        mode = 'translation'; values[current] = [label.group('body')]
                    elif kind == 'original':
                        originals[current] = label.group('body')
                    saw_structure = True
                else:
                    mode = 'translation'; values[current] = [rest]
            if format_name == 'none':
                format_name = 'numbered'
            continue
        label = _LABEL_RE.match(line)
        if label:
            kind = label.group('label').split()[0].casefold()
            if kind == 'original':
                save(); mode = 'original'; saw_structure = True
                if current is not None:
                    originals[current] = label.group('body')
                continue
            if kind == 'reference':
                save(); mode = 'reference'; saw_structure = True
                continue
            if kind == 'translation':
                if current is None:
                    if expected == 1:
                        current = 1
                    else:
                        continue
                save(); mode = 'translation'; saw_structure = True
                values[current] = [label.group('body')]
                if format_name == 'none':
                    format_name = 'translation_label'
                continue
        if current is not None and mode == 'translation':
            if _NOTE_RE.match(line):
                issues.add('response_note'); save(); mode = 'note'; continue
            prior = values.setdefault(current, [])
            if any(part.strip() for part in prior):
                issues.add('physical_newline')
            prior.append(line)
        elif current is not None and mode is None and not saw_structure:
            # Direct #N / next line text is safe only while no other format
            # has been seen. Once Original> appears, an unlabelled line is not
            # a translation.
            if not _NOTE_RE.match(line):
                mode = 'translation'; values[current] = [line]
        elif current is None and _NOTE_RE.match(line):
            issues.add('response_note')
    save()

    if not saw_header and not saw_structure and expected == 1:
        # A bare single response is safe if it is one dialogue row and not a
        # provider refusal or an instruction/JSON envelope.
        stripped = cleaned.strip()
        if (stripped and not _PHYSICAL_RE.search(stripped) and not _NOTE_RE.match(stripped)
                and not stripped.startswith(('{', '[', '<')) and not re.search(
                    r'(?i)\b(?:i cannot|i can\x27t|as an ai|unable to|cannot assist|not allowed)\b', stripped)):
            seen[1] = [stripped]; format_name = 'single_text'

    translations = {}
    for number, candidates in seen.items():
        if not 1 <= number <= expected:
            issues.add('out_of_range_index'); continue
        unique = list(dict.fromkeys(candidates))
        if len(unique) != 1:
            issues.add('conflicting_duplicate'); continue
        value = unique[0]
        if value:
            if _BULLET_RE.match(value) and not _BULLET_RE.match(source(number)):
                issues.add('number_bullet_prefix')
            if _NUMBER_RE.match(value) and not _NUMBER_RE.match(source(number)):
                issues.add('number_bullet_prefix')
            emphasis_candidate = value
            if not _BULLET_RE.match(source(number)):
                emphasis_candidate = _BULLET_RE.sub('', emphasis_candidate, count=1)
            if not _NUMBER_RE.match(source(number)):
                emphasis_candidate = _NUMBER_RE.sub('', emphasis_candidate, count=1)
            if emphasis_candidate.startswith('**') and emphasis_candidate.endswith('**') and not source(number).startswith('**'):
                issues.add('markdown_emphasis')
            value = _trim_added_prefix(value, source(number))
            if value:
                if raw_subtitle_control(value):
                    issues.add('raw_ass_html'); continue
                if has_malformed_nx(value) or nx_markers(source(number)) != nx_markers(value):
                    issues.add('nx_marker_integrity'); continue
                if _LEGACY_MARKER_RE.findall(source(number)) != _LEGACY_MARKER_RE.findall(value):
                    issues.add('legacy_marker_integrity'); continue
                translations[number] = value
    if any(number in originals and number in translations and originals[number] != source(number)
           and source(number) and originals[number].strip() != source(number).strip()
           for number in originals):
        issues.add('echoed_original_mismatch')
    missing = tuple(i for i in range(1, expected + 1) if i not in translations)
    if missing:
        issues.add('missing_entries')
    return BatchParseResult(translations, originals, tuple(sorted(issues)), format_name, missing)


def compact_prompt(text: str, *, max_chars: int = 1800) -> str:
    """Remove legacy conflicting format/code lines and collapse repeated prose."""
    if not isinstance(text, str):
        return ''
    output = []
    seen = set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            if output and output[-1]:
                output.append('')
            continue
        if (raw_subtitle_control(line) or
                re.search(r'(?i)(?:same\s+\[LN\]|\[L1\]|preserve ALL ASS/SSA|internal markers|never refuse|never say [\'"]?i cannot)', line)):
            continue
        key = re.sub(r'\s+', ' ', line).casefold()
        if key in seen:
            continue
        seen.add(key); output.append(line)
    compact = '\n'.join(output).strip()
    if len(compact) > max_chars:
        cut = compact[:max_chars]
        compact = (cut.rsplit('\n', 1)[0] if '\n' in cut else cut).rstrip()
    return compact


def prompt_marker_rules(sources: Iterable[str]) -> str:
    source = '\n'.join(sources)
    rules = []
    if NX_RE.search(source):
        rules.append('- Keep every ⟪NX_####⟫ token exactly once and in source order; never edit or invent one.')
    if re.search(r'__(?:NL|SL|HS|ASSNL|T\s*\d+)__', source):
        rules.append('- Keep source __NL__/__SL__/__HS__/__Tn__ markers exactly; never replace them with physical line breaks or HTML.')
    if '⟦SEP⟧' in source:
        rules.append('- Keep ⟦SEP⟧ exactly; translate each segment independently.')
    return '\n'.join(rules)
