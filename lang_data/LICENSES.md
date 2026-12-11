# Dil Sözlükleri — Kaynak & Lisans

Bu klasördeki `words_<kod>.txt.gz` dosyaları, her dil için en sık kullanılan
**50.000 kelime** içerir (frekans sırasına göre).

## Kaynak

**FrequencyWords** — https://github.com/hermitdave/FrequencyWords
- Lisans: **MIT License** (bkz. repo kökündeki LICENSE)
- Veriler: Wikipedia ve OpenSubtitles corpus'larından türetilen frekans listeleri
- Sürümler: 2018 (ja: 2016 — 2018'de mevcut değil)

| Dosya | Dil | Kaynak sürüm |
|-------|-----|--------------|
| words_tr.txt.gz | Türkçe | 2018 |
| words_en.txt.gz | İngilizce | 2018 |
| words_de.txt.gz | Almanca | 2018 |
| words_fr.txt.gz | Fransızca | 2018 |
| words_es.txt.gz | İspanyolca | 2018 |
| words_pt.txt.gz | Portekizce | 2018 |
| words_it.txt.gz | İtalyanca | 2018 |
| words_ru.txt.gz | Rusça | 2018 |
| words_ar.txt.gz | Arapça | 2018 |
| words_ja.txt.gz | Japonca | 2016 |
| words_ko.txt.gz | Korece | 2018 |
| words_zh.txt.gz | Çince (Basitleştirilmiş) | 2018 |

## Kullanım

Bu sözlükler `lang_detector.py` tarafından, çeviri doğrulama motorunun
("bu metin gerçekten hedef dile çevrilmiş mi?") dil tanıma katmanında kullanılır.
Yeni bir dil eklemek için: `words_<kod>.txt.gz` dosyasını bu klasöre koyup
`lang_registry.py`'ye bir kayıt eklemek yeterlidir.
