"""Golden koşucusu — pipeline'ı sahte çevirmenle çalıştırır, çıktıları bir klasöre yazar.

Kullanım:  .venv/bin/python tests/_run_golden.py <cikti_klasoru>
Amaç:      Davranışı gözlemle → sonra test assertion'larını kilitle.

Determinizm için KAPALI TUTULAN yan etkiler:
- çeviri önbelleği (load/save no-op) — cache sızmalarını önler
- şarkı önbelleği, adaptif öğrenici kaydı
"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _isolate_side_effects(pipeline) -> None:
    """Yan etkileri kapat: önbellek, şarkı cache, öğrenici."""
    pipeline.load_translation_cache = lambda: {}
    pipeline.save_translation_cache = lambda _c: None
    pipeline._learner_save = lambda *a, **k: None
    try:
        pipeline._load_song_cache = lambda *a, **k: {}
        pipeline._save_song_cache = lambda *a, **k: None
    except Exception:
        pass


def run(out_dir: str) -> None:
    import processor.pipeline.main as pipeline
    from settings import load_prefs
    from tests.fake_translator import FakeTranslator

    _isolate_side_effects(pipeline)

    os.makedirs(out_dir, exist_ok=True)
    fixtures = sorted(
        os.path.join(ROOT, "tests", "golden", f)
        for f in os.listdir(os.path.join(ROOT, "tests", "golden"))
        if f.endswith(".ass")
    )
    prefs = load_prefs()
    for fx in fixtures:
        work = os.path.join(out_dir, os.path.basename(fx))
        shutil.copyfile(fx, work)
        print(f"\n=== {os.path.basename(fx)} ===", flush=True)
        try:
            pipeline.process_and_replace_subtitle(
                work, prefs, translator=FakeTranslator(), output_path=work
            )
        except Exception as exc:  # noqa: BLE001
            print(f"HATA: {type(exc).__name__}: {exc}", flush=True)
    print(f"\nÇıktılar: {out_dir}", flush=True)


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "/tmp/golden_out")
