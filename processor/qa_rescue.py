"""
processor/qa_rescue.py
======================
QA-Rescue aday eleme (prefilter) — yayın öncesi Safety kapısıyla birebir uyumlu.

Kök neden
---------
``run_qa_rescue_pass()`` (ass_qa_checker) aday seçerken ``_rescue_prefix``
ile *statik* ASS onekli satirları da aday yapar; pipeline'ın QA sonrası
Safety denetimi (``_safe_qa``) ise ne kaynak ne de aday metinde hiçbir
opak/etiketli parça (``{\\an8}``, ``\\N``, ``&H..`` vb.) kabul etmez.
Sonuç: model her bölümde aynı stil/kod-korumalı satırları çeviriyor,
Safety hepsini reddediyor → boş API çağrısı + ``[Safety] N QA edit(s)
rejected`` gürültüsü. Ayrıca kısa özel isim / ünlem / ses efekti gibi
satırlar modele gidiyor ve aynen geri gelince ``[QA-Rescue] Değişmedi``
üretiliyor.

Bu modül, QA'ya verilecek olay listesini yayın öncesi denetim kurallarıyla
önceden süzer; elenen satırlar modele hiç gitmeden kaynak haliyle korunur.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from subtitle_safety import protect_inline

# Kısa satır eşiği: bu uzunlukta ve 1-2 kelimeyi geçen, tamamı büyük harfle
# başlayan satırlar özel isim / ünlem / ses efektidir; çevrilmeleri AI'ya
# yalnızca "Değişmedi" yanıtı geri döndürür.
_TRIVIAL_MAX_CHARS = 24
_TRIVIAL_MAX_WORDS = 2

_BLOCK_RE = re.compile(r"\{[^{}]*\}")
_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")


def visible_plain(text: Any) -> str:
    """ASS blokları ve baskı komutları görülür metinden ayrılır."""
    if not isinstance(text, str):
        return ''
    out = _BLOCK_RE.sub(' ', text)
    for esc in (r'\N', r'\n', r'\h', r'\n'):
        out = out.replace(esc, ' ')
    return ' '.join(out.split())


def safety_eligible(text: Any, source: Any) -> bool:
    """QA bir düzenlemeyi Safety denetiminden geçirebilir mi?

    Denetim (pipeline ``_safe_qa`` + ``same_control_spans``) ile birebir
    aynı koşullar:
      * aday ve KAYNAK metin fiziksel yeni satır içermemeli,
      * her ikisi de ``protect_inline`` için ``reason`` ve opak parça
        içermemeli (etiket/kod-korumalı satırlar elenir),
      * kaynak bozuksa (``reason``) ``same_control_spans`` None döner →
        yayın öncesi denetim reddeder.
    """
    if not isinstance(text, str) or not text.strip():
        return False
    if '\n' in text or '\r' in text:
        return False
    if not isinstance(source, str) or not source.strip():
        return False
    for cue in (text, source):
        probe = protect_inline(cue, dialect='ass')
        if probe.reason or any(kind == 'opaque' for kind, _ in probe.parts):
            return False
    return True


def worth_rescuing(text: Any) -> bool:
    """Bu satıra AI çağrısı yapmaya değer mi?

    Hayır dönenler (QA'ya hiç gönderilmez):
      * harf içermeyen ses efekti / sembol / sayı satırları,
      * 24 karakteri geçmeyen ve 1-2 kelimesinin tamamı büyük harfle
        başlayan satırlar: kısa özel isim (``Eren!``), ünlem (``Tch.``),
        ses efekti (``Gasp!``).
    """
    visible = visible_plain(text)
    if not re.search(r'[A-Za-z]', visible):
        return False
    words = _WORD_RE.findall(visible)
    if not words:
        return False
    if len(visible) > _TRIVIAL_MAX_CHARS:
        return True          # gerçek cümle
    if len(words) > _TRIVIAL_MAX_WORDS:
        return True          # 3+ kelime → cümle ("GET OUT NOW" dahil)
    return not all(w[:1].isupper() for w in words)


def filter_rescue_subs(subs: Sequence[Any],
                       original_cues: Optional[Dict[int, str]],
                       prefs: Any) -> Tuple[List[Any], int]:
    """QA-Rescue'ya verilecek olay listesi ve eleme sayısı.

    * ``Comment`` olayları yalnızca ``qa_rescue_signs`` açıksa aday olabilir
      (kapalıyken QA zaten dokunmaz — sayılmaz).
    * Diğer tüm koşullar ``safety_eligible`` + ``worth_rescuing``.
    """
    try:
        signs_enabled = bool(prefs.get('qa_rescue_signs', True))
    except AttributeError:
        signs_enabled = True
    cues = original_cues if isinstance(original_cues, dict) else {}

    eligible: List[Any] = []
    excluded = 0
    for ev in subs:
        ev_type = getattr(ev, 'type', 'Dialogue')
        if ev_type == 'Comment':
            if not signs_enabled:
                continue  # QA aday yapmaz; israf yok, sayıma dahil değil.
        elif ev_type != 'Dialogue':
            excluded += 1
            continue
        text = getattr(ev, 'text', '')
        source = cues.get(id(ev))
        if not safety_eligible(text, source):
            excluded += 1
            continue
        if not worth_rescuing(text):
            excluded += 1
            continue
        eligible.append(ev)
    return eligible, excluded


__all__ = [
    'visible_plain',
    'safety_eligible',
    'worth_rescuing',
    'filter_rescue_subs',
]
