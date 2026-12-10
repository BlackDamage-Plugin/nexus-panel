"""tests/fake_translator.py — API'siz, deterministik sahte çevirmen.

Gerçek `SubtitleTranslator` arayüzünün pipeline'ın kullandığını taklit eder,
ağa çıkmaz. Çıktı, translation_verifier'ın geçeceği şekilde **sözde-Türkçe**'dir:
- kaynak benzerliği düşük (kopya değil)
- Türkçe karakter + morfoloji sinyalleri var
- `__NL__`, `[SIGN]` vb. işaretçiler korunur (bozulursa restore patlar)
"""
import re

# Sözde-Türkçe kelime havuzu: Türkçe karakter + -di/-yor/-lar morfolojisi içerir
_TR_POOL = [
    "geldi", "yolu", "kapıdan", "geçti", "görüldü", "zamanla", "birlikte",
    "çünkü", "şöyle", "gördüm", "yapıyorlar", "edecek", "olabilir",
    "diyerek", "baktı", "koştu", "geliyordu", "onların", "bizimle",
    "arıyor", "bulmuş", "söylemişti", "gitti", "kaldı", "bilemez",
    "herkes", "sonunda", "yeniden", "kapalı", "uzakta", "içinde",
    "dışarı", "bakıyor", "çıkacak", "duruyor", "istedi", "vermeli",
]

# Pipeline'ın çevirmene gönderdiği, değiştirilmemesi gereken işaretçiler
_PROTECTED = ["__NL__", "[SIGN]", "[SPOILER]", "[CONTEXT]", "[SONG]", "⟦SEP⟧"]

_WORD_RE = re.compile(r"[A-Za-z]+")


def _pseudo(text: str) -> str:
    """Metni noktalama/işaretçi korunarak sözde-Türkçe'ye çevirir."""
    if not text:
        return text
    # 1) işaretçileri sakla
    stash = []
    for p in _PROTECTED:
        if p in text:
            stash.append(p)
            text = text.replace(p, f"\x00{len(stash)-1}\x00")
    # 2) kelimeleri değiştir (tümü-büyük harf korunur: kısaltma/etiket)
    idx = [0]

    def _repl(m):
        w = m.group(0)
        if w.isupper() and len(w) >= 2:
            return w
        t = _TR_POOL[idx[0] % len(_TR_POOL)]
        idx[0] += 1
        if w[:1].isupper():
            t = t[:1].upper() + t[1:]
        return t

    out = _WORD_RE.sub(_repl, text)
    # 3) işaretçileri geri koy
    for i, p in enumerate(stash):
        out = out.replace(f"\x00{i}\x00", p)
    return out


class FakeTranslator:
    def __init__(self, **_kwargs):
        self.config: dict = {}
        self.model_name = "fake/golden"
        self.simple_mode = True
        self.selected_key = None
        self.key_manager = None
        self._additional_context = None

    # ── bağlam penceresi ──
    def get_context_window(self):
        return []

    def seed_context_window(self, *_a, **_k):
        pass

    def set_additional_context(self, ctx, *_a, **_k):
        self._additional_context = ctx

    def set_hstream_mode(self, *_a, **_k):
        pass

    def shorten_line(self, text, *_a, **_k):
        return text

    # ── çeviri ──
    def translate_batch(self, texts, **_kwargs):
        return [_pseudo(t) for t in texts]

    def translate_single_line(self, text, retries=3, **_kwargs):
        return _pseudo(text)
