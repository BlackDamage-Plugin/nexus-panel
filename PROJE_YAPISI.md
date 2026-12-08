# Altyazı Çeviri Paneli (NEXUS PRO) — Bağımsız Uygulama Klasörü

Bu klasör, `Altyazı Çeviri Paneli.lnk` (`ng_app.py`) arayüzünün ve bağlı olduğu tüm çeviri motoru, alt paket, yapılandırma ve çalışma verilerinin eksiksiz ve bağımsız bir kopyasıdır.

## Hızlı Başlatma

- **Normal (konsollu, hata ayıklama için):** `BASLAT_PANEL.bat`
- **Gizli (konsolsuz masaüstü penceresi):** `BASLAT_PANEL_GIZLI.vbs`
- **Gerekli Python paketleri:** `pip install -r requirements_full.txt`

## Klasör Yapısı

- `Sadece Çeviri/` — NiceGUI arayüzü (`ng_app.py`, `ng_config.py`, `ng_styles.py`, `ng_sounds.js`, `pages/*.py`) ve manuel çeviri çalıştırıcısı (`manual_translator.py`).
- `processor/` — Ana altyazı çeviri pipeline'ı (`pipeline/main.py`, şarkı, karaoke, stil, etiket araçları).
- `translator_pkg/` & `translator.py` — API çeviri motoru ve anahtar yöneticisi (`key_manager.py`).
- `glossary/` & `termbase/` — Seri sözlükleri, Fandom wiki çekici, karakter/terim tabanı ve önbellekler.
- `ass_reader/` & `tag_library/` — ASS/SRT okuyucu, pysubs2 yardımcıları ve ASS etiket veritabanı.
- `detector/` & `romaji/` — Türkçe/İngilizce/Romaji dil ve içerik tespit modülleri.
- `media_id/` & `offline_db/` — Dizi/anime kimlik tespiti ve medya bilgi çekiciler.
- `utils_pkg/` & `_vendor/` — Ortak yardımcılar ve gömülü vendor kütüphaneleri.
- `data/`, `fonts/`, `assets/`, `anime_translations_cache_db/` — Hafif çalışma verileri, fontlar, ses efektleri ve çeviri önbelleği.
- Kök yapılandırma dosyaları: `user_preferences.json`, `translator_config.json`, `api_keys.txt`, `series_glossary.json`, `episode_context.json`, `prompt_template.json`, `tr_wordset_clean.pkl`, `romaji_kanwa_set.pkl`, `phrases.json`.

## Bilinçli Olarak Hariç Tutulan Büyük Dosyalar

Yer tasarrufu için yalnızca çevrimdışı dev veritabanı dökümleri (`offline_manami.json`, `offline_imdb_*.json`, `offline_tmdb_*.json` — toplam ~770 MB), eski `build/`/`dist/` derleme artıkları ve eski HTML rapor arşivleri dahil edilmemiştir. Uygulama bunlar olmadan çevrimiçi API'ler ve mevcut hafif verilerle tam olarak çalışır.
