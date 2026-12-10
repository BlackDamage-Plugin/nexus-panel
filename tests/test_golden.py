"""Golden testler — NEXUS PRO panel çeviri pipeline'ının MEVCUT davranışını kilitler.

Bu testler stabilizasyon güvenlik ağının parçasıdır:
- Değişiklikten ÖNCE yeşil olmalıdır (mevcut davranış kayıtlıdır).
- Bir değişiklik sarıya dönerse davranış değişti demektir: kasıtlı mı? bakılır.
- Çevrimdışı çalışır: sahte çevirmen + yalıtılmış önbellek (ağ yok, API yok).

Çalıştırma:  .venv/bin/python -m pytest tests/ -q
"""
import os
import re
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

GOLDEN_DIR = os.path.join(ROOT, "tests", "golden")
EXPECTED_DIR = os.path.join(GOLDEN_DIR, "expected")
FIXTURES = sorted(f for f in os.listdir(GOLDEN_DIR) if f.endswith(".ass"))

_TAG_RE = re.compile(r"\{[^}]*\}")


def _dialogue_texts(path):
    texts = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("Dialogue:"):
                texts.append(line.rstrip("\n").split(",", 9)[9])
    return texts


@pytest.fixture(scope="module")
def outputs(tmp_path_factory):
    """Tüm fixture'ları yalıtılmış pipeline'dan geçirir (bir kez)."""
    from tests._run_golden import run

    out = str(tmp_path_factory.mktemp("golden_out"))
    run(out)
    return out


# ── 1. Ana kilit: çıktının kayıtlı golden dosyasıyla bayt bayt aynı olması ──
@pytest.mark.parametrize("name", FIXTURES)
def test_golden_output_locked(outputs, name):
    gen = os.path.join(outputs, name)
    exp = os.path.join(EXPECTED_DIR, name)
    assert os.path.exists(exp), f"Golden kaydı eksik: {exp} — tests/_run_golden.py ile üret."
    with open(gen, "rb") as a, open(exp, "rb") as b:
        assert a.read() == b.read(), (
            f"DAVRANIŞ DEĞİŞTİ: {name}\n"
            f"Pipeline çıktısı golden kaydıyla uyuşmuyor. "
            f"Bu kasıtlı bir değişiklik mi? Değilse geri al."
        )


# ── 2. Event sayısı hiç değişmez ──
@pytest.mark.parametrize("name", FIXTURES)
def test_event_count_preserved(outputs, name):
    src = _dialogue_texts(os.path.join(GOLDEN_DIR, name))
    out = _dialogue_texts(os.path.join(outputs, name))
    assert len(out) == len(src), f"{name}: event sayısı değişti ({len(src)} → {len(out)})"


# ── 3. Etiket koruma (G4 kilidi): her eventteki {...} blokları birebir aynı ──
def test_tags_preserved_02(outputs):
    src = _dialogue_texts(os.path.join(GOLDEN_DIR, "02_tags.ass"))
    out = _dialogue_texts(os.path.join(outputs, "02_tags.ass"))
    assert len(src) == len(out)
    for i, (s, o) in enumerate(zip(src, out)):
        assert _TAG_RE.findall(s) == _TAG_RE.findall(o), (
            f"Event {i} etiketleri bozuldu:\n  kaynak: {s}\n  çıktı : {o}"
        )


# ── 4. Atlama modları: çizim / karaoke / JP stili olduğu gibi kalır ──
def test_skip_modes_untouched_03(outputs):
    src = _dialogue_texts(os.path.join(GOLDEN_DIR, "03_skip_modes.ass"))
    out = _dialogue_texts(os.path.join(outputs, "03_skip_modes.ass"))
    # 0: çizim (\p1), 1: karaoke (\k), 3: JP stili → çevrilmemeli
    for idx, label in ((0, "çizim"), (1, "karaoke"), (3, "JP stili")):
        assert out[idx] == src[idx], f"{label} satırı değiştirildi!\n  {src[idx]!r}\n→ {out[idx]!r}"
    # 2: Signs stili → MEVCUT DAVRANIŞ: kısa/literal modda çevrilir (kilit)
    assert out[2] != src[2], "Signs satırı artık çevriliyor — davranış değişti (golden güncellenmeli)"
    # 4: normal satır çevrilir
    assert out[4] != src[4], "Normal satır çevrilmedi"


# ── 5. Extract→Restore kimliği (G4): geçerli etiketlerde kayıpsız tur ──
@pytest.mark.parametrize("name", FIXTURES)
def test_extract_restore_roundtrip(name):
    from processor.tag_tools import (
        extract_tags_with_placeholders,
        restore_tags_from_placeholders,
    )

    checked = 0
    with open(os.path.join(GOLDEN_DIR, name), encoding="utf-8") as fh:
        for line in fh:
            if not line.startswith("Dialogue:"):
                continue
            text = line.rstrip("\n").split(",", 9)[9]
            extracted, payload = extract_tags_with_placeholders(text)
            restored = restore_tags_from_placeholders(extracted, payload)
            assert restored == text, (
                f"Roundtrip kaybı:\n  giriş : {text!r}\n  çıkış: {restored!r}"
            )
            checked += 1
    assert checked > 0, f"{name}: test edilecek satır yok"


# ── 6. Veri bütünlüğü (G10 kilidi): pipeline çalışması izlenmiş veri dosyalarını bozmaz ──
_DATA_FILES = [
    "tr_wordset_clean.pkl",
    "tr_words_wiktionary.txt",
    "phrases.json",
    "romaji_kanwa_set.pkl",
    "glossary/series_glossary.json",
    "data/english_freq.bin",
    "data/turkish_freq.bin",
    "fonts/arial.ttf",
]


def _hashes():
    import hashlib

    out = {}
    for rel in _DATA_FILES:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            with open(p, "rb") as fh:
                out[rel] = hashlib.sha256(fh.read()).hexdigest()
    return out


def test_pipeline_does_not_mutate_data_files(tmp_path):
    """G10: tr_lang_detector gibi modüller veri dosyalarını EZMEMELİ."""
    before = _hashes()
    assert len(before) == len(_DATA_FILES), "Bazı veri dosyaları eksik"

    from tests._run_golden import run

    run(str(tmp_path / "out"))

    after = _hashes()
    changed = [k for k in before if before[k] != after.get(k)]
    assert not changed, (
        f"Pipeline izlenmiş veri dosyalarını değiştirdi: {changed}\n"
        f"Bu bir gerileme (regresyon) — yazan kodu düzelt."
    )
