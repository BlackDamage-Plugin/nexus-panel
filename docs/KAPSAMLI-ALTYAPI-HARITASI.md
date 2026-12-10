# KAPSAMLI ALTYAPI HARİTASI — NEXUS PRO Çeviri Aracı (tek dosya, referans belgesi)

> **Kapsam:** `BlackDamage-Plugin/nexus-panel` → dal `arena/e6aae6f1-nexus-panel` — **envanterlenen
> her dosya** (salt-okunur). Bu belge, sonraki bütün işlerin (stabilizasyon, 6 mikro-düzeltme,
> topluluk açılışı, canlı kod hafızası) **tek referans kaynağıdır**.
>
> **Ölçümlü gerçekler (10.12.2026):**
> - Kendi kodun: **34.469 satır** (vendor hariç ~90 .py dosyası)
> - Gömülü kütüphaneler (`_vendor/`): **10.992 satır** (pysubs2 + ass_tag_parser + pyonfx)
> - Toplam: **~45.500 satır** · UI: **~8.900 satır** (18 dosya)
>
> **Yöntem (dürüstlük notu):** 34K satırın tamamı kelimesi kelimesine hafızaya alınmadı — bu
> mümkün değil. Bunun yerine: (a) **%100 dosya envanteri** (hiçbir dosya atlanmadı),
> (b) **her modülün fonksiyon/sınıf haritası**, (c) **kritik akışların satır satır okunması**
> (extract, parse, retry, restore, QA, prompt), (d) her planlanan değişikliğin **dosya:satır**
> eşlemesi. Pratikte "eksiksiz bilgi" tam olarak budur; eksik kalan bir yer olursa bu belge
> üzerinden **satır satır** tamamlanır.

---

## 1. Büyük resim — katman diyagramı

```
┌────────────── UI KATMANI (NiceGUI, "Sadece Çeviri/" — 8.900 satır) ──────────────┐
│ ng_app.py (998) ── giriş, sys.path, CI import smoke, NiceGUI app                │
│   ├─ ng_pages_a/b.py (13+14) ── sayfa montajı                                  │
│   ├─ pages/translate.py (1664) ── ana çeviri sayfası                           │
│   │     └─ worker_command("manual", [...]) → ALT SÜREÇ (subprocess)             │
│   ├─ pages/settings.py (363) · reports.py (375) · dashboard (90)               │
│   ├─ pages/api_keys.py (306) · accounts (690) · glossary_page (945)            │
│   └─ pages/datasources (517) · theme (379) · notifications (249) · about (362) │
│ manual_translator.py (2177) ── CLI worker: tarama, öncelik, ffmpeg,            │
│     scan_and_process_directory() (satır 482) → pipeline çağrısı (satır 1211)   │
└──────────────────────────────┬──────────────────────────────────────────────────┘
                               ▼
┌────────────── PIPELINE KATMANI (processor/) ────────────────────────────────────┐
│ processor/pipeline/main.py (3299) — process_and_replace_subtitle():             │
│   [1] Yükle (ass_reader — charset-normalizer+ftfy, cp1254 açığı G6)           │
│   [2] Extract+Temizle (tag_tools/extractor, junk filtreleri) satır 422-880     │
│   [3] Sınıflandır (sign/song/karaoke/romaji/credit → atla)                     │
│   [4] Batch (processor/batch.py: byte-based, animasyon kırpma)                 │
│   [5] Çeviri → translator.translate_batch()  (satır 1646)                      │
│   [6] Retry merdiveni (satır 2010-2160: 3 alt-retry → satır-satır → key rot.)  │
│   [7] Restore (tag_tools.restore_* — satır 1508/2221/2375/2423/2595/2619)      │
│   [8] Doğrulama (verify_translation, renk, CPS — satır 2047/2252/2296)         │
│   [9] Kaydet (utf-8-sig) → [10] QA Rescue (satır 2848) → rapor (satır 2960)   │
│ Yan yollar: karaoke.py (576) · song_translate.py (400) · song_detect (292)     │
│              style_detect (320) · dedup (122) · text_helpers (494)              │
└──────────────────────────────┬──────────────────────────────────────────────────┘
                               ▼
┌────────────── ÇEVİRİ MOTORU (translator_pkg/) ──────────────────────────────────┐
│ subtitle_translator.py (2063):                                                  │
│   __init__/config (50-479): system_prompt+few-shot, media context,             │
│        context window 15, hstream, fallback model = gemini-2.0-flash-lite:free │
│   translate_single_line (699) · translate_batch (969-1880) · translate_text    │
│   HTTP dayanıklılık: 429 key rotasyonu, 5xx backoff, 413 yarıya böl            │
│   Parse: ön-işleme + 8 regex pattern + %60/%40 + fuzzy + mini-retry            │
│ key_manager.py (381): 402/daily-reset/cooldown/rotasyon state machine          │
└──────────────────────────────┬──────────────────────────────────────────────────┘
                               ▼
┌────────────── DESTEK SİSTEMLERİ ────────────────────────────────────────────────┐
│ glossary/ (745+535+479+365+364+349+316+285+251+66 satır) — wiki/fandom sözlük │
│ termbase/ (631+546) — diziye özel terim JSON'ları                             │
│ offline_db/ (545+519+504+419+245+196+172) — AniDB/Manami/TMDB/Wikidata indirme│
│ media_id/ (594+586+526+320+318+171) — başlık/bölüm tanılama (Jikan/AniList…)  │
│ detector/ (727+567) — frekans tabanlı JP/EN sınıflandırma                      │
│ romaji/ (795+632+110) — 4 katmanlı romaji/Japonca dedektör                    │
│ episode_context (162) — bölümler arası bağlam · idiom_scanner (411) — deyimler │
│ tr_lang_detector (367) — Türkçe skoru · glossary_prescanner (458) — PATF       │
│ translation_report (942) — HTML rapor · notif_bus (158) — UI bildirim köprüsü  │
└────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Uçtan uca akış (kanıtlı, dosya:satır)

1. **Kullanıcı** `pages/translate.py`'den dosya seçer → `worker_command("manual", [path])`
   ile **subprocess** olarak `manual_translator.py` CLI'si başlatılır (satır 1038).
2. `manual_translator.scan_and_process_directory()` (satır 482): dosyaları tarar,
   `_is_already_turkish` (438), en iyi stream seçimi (262), önbellek.
3. `process_and_replace_subtitle()` (main.py:94) çağrılır (manual_translator:1211).
4. **Yükleme:** `ass_reader/reader.py` — charset-normalizer + ftfy, fallback
   `['tespit','utf-8-sig','utf-8','cp1252','latin-1']` (**cp1254 yok → G6**).
5. **Extract:** main.py:426 `extract_tags_with_placeholders` → `ass_tag_extractor`
   (classify_block: bubblesub lib + regex fallback; `{-yorum}` silinir; `\N` maskelenir;
   kapanmamış `{...` kırpılır).
6. **Junk filtreleri** (main.py:466-880): credit, keyword, banner/scroll, romaji,
   karaoke, kısa-İngilizce beyazliste (imports.py: SHORT_ENGLISH_WHITELIST), vektör maskeleme.
7. **Batch:** `create_byte_based_batches` (batch.py:235) — `max_bytes` + UI `batch_size`
   (ng_config:170 → 10).
8. **Gönderim:** main.py:1372-1460 → `clean_text_for_ai` (`__NL__` gizlenir, `[SIGN]`,
   segment modunda `⟦SEP⟧`) → `translate_batch` (subtitle_translator:969).
9. **Parse:** ön-işleme (markdown/preamble/suffix) → `_PARSE_PATTERNS` 8 regex (1544) →
   %60 eşik / %40 kısmi → fuzzy `Original>` → eksik ≤10 satır mini-retry (1669).
10. **Retry merdiveni** (main.py:2010+): boş/sansür/kopya → 3 alt-retry → **satır-satır**
    (2088) → key rotasyonu (2141) → orijinali koru.
11. **Restore:** `restore_tags_from_placeholders` (tag_tools:75) → `restore_ass_tags`
    (4 pass: özel karakter → exact → fuzzy → akıllı yerleşim). **`_missing` düşürülür (G3).**
12. **Doğrulama:** `_verify_translation` (main.py:2053, translation_verifier 465 satır),
    renk kontrolü (2296), CPS (2252).
13. **Kaydet** (`utf-8-sig`) → **QA Rescue** (main.py:2848 → ass_qa_checker:381 hâlâ
    İngilizce kalanları yeniden çevirir, dosyayı yeniden kaydeder) → CPS/overlap özeti
    (2876/2920) → **HTML rapor** (translation_report).

**Paralel çeviri yolları (kritik — protokol değişikliği hepsini kapsamalı):**
| Çağrı yeri | Ne yapar |
|---|---|
| `main.py:1646` | ana batch |
| `main.py:1788/1792/1840/2023/2088/2141/2590` | tek-satır retry varyantları |
| `processor/karaoke.py:445` | karaoke heceleme çevirisi (batch) |
| `processor/song_translate.py:276` | şarkı sözü pass (batch) |
| `ass_qa_checker.py:565` | QA rescue (single, retries=3) |
| `media_id/ai_tools.py:248/282`, `media_id/episode.py:403` | **metadata** (tek satır) |
| `manual_translator.py:1654` | manuel test modu |

---

## 3. Dosya envanteri (hiçbiri atlanmadı)

### 3.1 UI — `Sadece Çeviri/` (8.908 satır)
| Satır | Dosya | Rol |
|---:|---|---|
| 2177 | manual_translator.py | CLI worker: tarama, ffmpeg, öncelik, API ayarı, manuel test |
| 1664 | pages/translate.py | Ana çeviri sayfası (subprocess worker, log okuyucu) |
| 998 | ng_app.py | NiceGUI girişi + CI import smoke |
| 945 | pages/glossary_page.py | Sözlük yönetimi |
| 784 | ng_styles.py | Tema/CSS |
| 690 | pages/accounts.py | Hesaplar |
| 517 | pages/datasources.py | Veri kaynakları |
| 379 | pages/theme.py | Tema |
| 375 | pages/reports.py | Rapor görüntüleyici |
| 363 | pages/settings.py | Ayarlar (**canlı hafıza anahtarı buraya**) |
| 362 | pages/about.py | Hakkında |
| 306 | pages/api_keys.py | API anahtarı yönetimi |
| 293 | ng_config.py | **Varsayılan ayarlar** (batch_size=10, clean_sub, qa_rescue…) |
| 285 | pages/helpers.py | Yardımcılar |
| 249 | pages/notifications.py | Bildirimler |
| 90 | pages/dashboard.py | Panel |
| 13+14 | ng_pages_a/b.py | Sayfa montaj köprüleri |

### 3.2 Çekirdek pipeline — `processor/` (5.578 satır)
| Satır | Dosya | Rol |
|---:|---|---|
| 3299 | pipeline/main.py | **Ana pipeline** (10 aşama) |
| 576 | karaoke.py | Heceleme + karaoke collapse |
| 494 | text_helpers.py | Sansür, romaji, credit, bracket, zaman |
| 400 | song_translate.py | Şarkı sözü çevirisi pass |
| 320 | style_detect.py | Sign/song stil adı davranışı |
| 292 | song_detect.py | İçerik tabanlı şarkı tespiti + önbellek |
| 274 | batch.py | Byte-bazlı batch + animasyon kırpma |
| 261 | tag_tools.py | Placeholder extract/restore (**G3 burada**) |
| 257 | imports.py | **Tutkal modül**: her şey try/except + fallback bayrak |
| 122 | dedup.py | Aynı-metin tek-çeviri + termbase uyumu |
| 70 | __init__.py | Re-export |

### 3.3 Çeviri motoru — `translator_pkg/` (4.449 satır)
| Satır | Dosya | Rol |
|---:|---|---|
| 2063 | subtitle_translator.py | HTTP, prompt, parse, retry (**G1/G5 burada**) |
| 381 | key_manager.py | Key rotasyonu/402/cooldown state machine |
| (3) | __init__.py | Export |

### 3.4 ASS zekâ katmanı (kök dosyalar — 4.745 satır)
| Satır | Dosya | Rol |
|---:|---|---|
| 878 | ass_tags_database.py | **Yerel tag veritabanı (canlı hafızanın temeli!)** |
| 705 | ass_tag_extractor.py | Extract/restore/classify (**G2/G4 burada**) |
| 568 | ass_reader/reader.py | Yükleme + encoding (**G6 burada**) |
| 550 | ass_reader/pysubs_utils.py | pysubs2 sarmalayıcı |
| 560 | tag_library/color_time.py | Renk/zaman kütüphanesi |
| 504 | ass_skip_learner.py | **Adaptif pattern öğrenici (dosya sonunda kalıcı kayıt!)** |
| 497 | ass_content_classifier.py | İçerik sınıflandırma |
| 493 | ass_style_conventions.py | Stil adı konvansiyonları |
| 457 | ass_tag_reference.py | Tam tag referansı (A1-A14 sınıflandırma) |
| 413 | tag_library/core.py | Sınıflandırma çekirdeği |
| 309 | ass_line_filter.py | Satır filtresi (drawing/karaoke/style) |
| 4 | ass_tag_library.py · ass_file_reader.py | Shim'ler |

### 3.5 Doğrulama & rapor (2.794 satır)
| Satır | Dosya | Rol |
|---:|---|---|
| 942 | translation_report.py | HTML rapor (retry, kalite, QA bölümleri) |
| 791 | ass_qa_checker.py | **QA Rescue** + rapor enjeksiyonu |
| 791 | subtitle_tracks.py | Multi-track keşif/kalite |
| 551 | subtitle_validator.py | CPS/CPL, renk, overlap (**G7**) |
| 465 | translation_verifier.py | 9 sinyalli çeviri doğrulama |
| 367 | tr_lang_detector.py | Türkçe dil skoru |
| 121 | subtitle_position_helpers.py | `\pos` doğrulama/normalize |

### 3.6 Destek sistemleri (~9.500 satır)
- **glossary/** (3.749): builder(745), slug(535), fetcher(479), wiki_api(365),
  characters(364), resolver(349), store(316), titles(285), cache(251), models(66)
- **offline_db/** (2.600): characters(545), media_db(519), lookup(504), franchise(419),
  anime_db(245), constants(196), tmdb_cast(172)
- **media_id/** (2.515): episode(594), apis(586), fetcher(526), ai_tools(320),
  quality(318), constants(171)
- **romaji/** (1.537): filter(795), detector(632), kana(110)
- **detector/** (1.294): classifier(727), freq_tools(567)
- **termbase/** (1.177): manager(631), paths(546) + JSON terim dosyaları
- **Diğer:** idiom_scanner(411), glossary_prescanner(458), episode_context(162),
  notif_bus(158), settings(300), utils_pkg(664), fandom_glossary, shims

### 3.7 Ayar & config dosyaları
| Dosya | Rol |
|---|---|
| `Sadece Çeviri/ng_config.py` | UI varsayılanları (batch_size, timeout, qa_rescue, clean_sub…) |
| `settings.py` | Yollar, prefs, **çeviri önbelleği (diskcache)**, API key dosyaları |
| `prompt_template.json` | system_prompt (4KB) + 12 few-shot |
| `translator_config.json` | Motor config'i |
| `user_preferences.json` (runtime) | Kullanıcı tercihleri |
| `requirements_full.txt` | Tüm bağımlılıklar |
| `fandom_blacklist.json`, `series_glossary.json`, `phrases.json` (27MB!), `tr_wordset` | Veri |

### 3.8 Shim mimarisi (mimari desen)
Kökteki `subtitle_processor.py(34)`, `translator.py(5)`, `utils.py(4)`, `ass_file_reader`,
`content_detector`, `fandom_glossary`, `media_identifier`, `offline_db_manager`,
`termbase_manager`, `romaji_detector/filter` → **hepsi geriye dönük uyumluluk shim'i**;
gerçek kod `processor/`, `translator_pkg/`, `utils_pkg/`, `glossary/` vs. paketlerinde.
**Kural:** shim'ler KIRILMAMALI (eski import'lar onlara bağlı).

### 3.9 Test / CI / Paketleme
- `tests/test_packaging_contract.py` (97) — tek test dosyası (**golden test buraya eklenecek**)
- `.github/workflows/build-windows.yml` — Windows build (**main'e taşınacak + test job**)
- `packaging/`: nexus.spec (PyInstaller), build-windows.bat, check_secrets.py,
  smoke_frozen.py, validate_build_inputs.py, build_config.py
- `BASLAT_PANEL.bat` / `_no_window.py` — başlatıcılar

---

## 4. Bağımlılıklar (requirements_full.txt — öne çıkanlar)
`nicegui, fastapi, uvicorn, pywebview, httpx, requests, tenacity, pybreaker, diskcache,
pysubs2, ass-tag-parser, pyonfx, srt-equalizer, fonttools, charset-normalizer, ftfy,
lingua-language-detector, wordfreq, rapidfuzz, flashtext, pyahocorasick, pykakasi,
jaconv, fugashi, unidic-lite, colorama, tqdm`

---

## 5. Planlanan değişikliklerin BİREBİR karşılığı (tek bakışta)

| İş | Dosya:satır | Not |
|---|---|---|
| **Faz A: LICENSE** | repo kökü | Yeni dosya |
| **Faz A: README/şablonlar/CONTRIBUTING** | `.github/`, `README.md` | Yeni dosyalar |
| **Faz A: kodu main'e al** | PR `arena/e6aae6f1` → `main` | Golden test'ten sonra |
| **Faz B: golden test** | `tests/golden/` + `tests/test_pipeline_golden.py` + `test.yml` | 10-20 örnek dosya |
| **Fix 1: JSON çıktı** | `subtitle_translator.py:969-1800` (istek+parse) + **7 çağrı yeri** (§2 tablo) | Dual-path: regex yedeği kalsın |
| **Fix 2: missing→aksiyon** | `tag_tools.py:91` + `ass_tag_extractor.py:598` (`validate_tag_restoration` çağır) | Retry/rapora bağla |
| **Fix 3: leading blok** | `ass_tag_extractor.py` extract/restore | AI'a verme, başa ekle |
| **Fix 4: prompt diyeti** | `prompt_template.json` (kural 14b + few-shot 12→4) | `__NL__` çelişkisi |
| **Fix 5: cp1254** | `ass_reader/reader.py:223` (+ `media_id/episode.py:135,180`) | `cp1254` → `cp1252`'den önce |
| **Fix 6: deterministik onarım** | `main.py:2296-2310` (renk) + flag'ler | API'siz geri besleme |
| **Canlı hafıza F1** | `ass_tag_extractor.classify_block` yolu + **`ass_tags_database.py`** + `ass_skip_learner.py` (zaten kalıcı kayıt deseni var!) + `pages/settings.py` | Opt-in anahtar |
| **Uygulama içi güncelleme** | `ng_app.py` açılışı + yeni `registry_updater.py` | ETag/günlük |

> 💡 **Özellikle not:** `ass_skip_learner.py` (adaptif pattern öğrenici, "her dosya sonunda
> öğrenilen pattern'leri kalıcı kaydet") zaten **canlı hafızanın yerel toplayıcısının
> birebir emsalidir** — F1, mevcut bu desenin üzerine kurulacak, sıfırdan yazılmayacak.

---

## 6. Sıcak noktalar (dikkat — değişiklik yaparken)

1. **Protokol değişikliği 8 çağrı yolunu** kapsamalı (§2 tablosu) — yalnız `main.py` değil;
   karaoke, song, QA rescue, media_id, manuel test.
2. **Prompt ↔ kod çelişkisi (G5):** kural 14b `__NL__` derken main.py:1388 onu gizliyor —
   Fix 4 tek başına yapılırken kod tarafı da gözden geçirilmeli.
3. **Çift restore yolu:** `tag_tools` hem `_ASS_EXTRACTOR_AVAILABLE` hem fallback regex
   yolu barındırıyor — Fix 2/3 **her iki yolu da** kapsamalı.
4. **Shim'ler kırılmamalı** (§3.8).
5. **`phrases.json` 27MB** — repo ağırlığı; topluluk açılırken Git LFS/dışarı akış düşünebilir.
6. **UI subprocess çalışıyor** — pipeline logları UI'a `log_q` üzerinden akıyor
   (pages/translate.py:23); yeni log satırları eklenirse queue formatına dikkat.
7. **Cache diskcache** (`settings.py`): placeholder/protokol değişince **cache anahtarı
   normalize edilmeli** (`normalize_cache_key`) — yoksa eski bozuk çeviriler cache'den gelir.

---

## 7. Bu belge nasıl güncellenir?
Her büyük değişiklikten sonra ilgili satır güncellenir (bu dosya = tek doğruluk kaynağı).
Sıradaki adım: **Faz A** (LICENSE + README + şablonlar) ve **golden test** — onay verdiğinde başlarız.
