# 🔎 NiceGUI Seçenek Denetimi — Baştan Sona

**Tarih:** 2026-12-10 · **Kapsam:** Çeviri motorunun tükettiği TÜM seçeneklerin
NiceGUI'de açılıp kapatılabilirliğinin denetimi (mevcut + eksik olanlar).

## Yöntem

1. Kod tarafında `prefs.get(...)` / `prefs[...]` ile okunan her anahtar tarandı
   (pipeline, manual_translator, ass_qa, subtitle_processor, media_id…).
2. `translator_config.json` + `translator.config` anahtarları tarandı.
3. Her anahtarın NiceGUI sayfalarındaki (translate/settings/datasources/api_keys/
   glossary/theme) karşılığıyla farkı alındı.
4. **Zincir testi:** GUI'de yazılan anahtar gerçekten koda ulaşıyor mu?
   (Yazan taraf var, okuyan taraf yoksa = ölü kontrol.)

---

## 🔧 Denetimde Bulunup DÜZELTİLEN zincir kırıkları

Bunlar GUI'de vardı **ama kodda karşılığı yoktu** (kullanıcı değiştiriyordu,
hiçbir şey değişmiyordu):

| GUI Kontrolü | Sorun | Çözüm |
|---|---|---|
| `natural_dialogue` chip (Doğal Diyalog) | sadece prefs'e yazılıyordu; prompt kuralı `config`'ten okuyordu | Pipeline'da prefs → `config['natural_dialogue']` senkronu |
| `only_english` chip (Sadece İngilizce) | `config['english_only']` ile eşleşmiyordu | prefs → `config['english_only']` senkronu |
| `hentai_glossary` chip (Yetişkin Sözlük) | `config['use_glossary']` ile eşleşmiyordu; chip VARSAYILAN'ı (False) etkili değerle (True) çelişiyordu | senkron + varsayılan True'ya hizalandı (etkili davranış aynen korundu) |
| `max_byte_batch` slider | kod `config['max_bytes_per_batch']` okuyordu, slider prefs'e yazıyordu | senkron + varsayılan 1500'e hizalandı (slider'da görünen = kodda kullanılan) |
| Settings "API ENDPOINT" alanı | `prefs.api_endpoint`'i hiçbir şey okumuyordu | senkron → `config['api_url']` + `translator.api_url` (Antigravity hariç) |
| Settings "MAX SATIR UZUNLUĞU" slider | **ölü** — kodda hiç okunmuyordu; satır bölme sabit `65`'ti | `auto_split_line(max_len=...)` 5 çağrıya `prefs.max_line_length` bağlandı; varsayılan 65'e hizalandı |
| Settings "API Gecikmesi (sn)" alanı | **ölü** — `delay_between_calls` hiçbir yerde uyumuyordu | `_post()` içinde istekler arası bekleme olarak bağlandı (varsayılan 0 = davranış değişmez) |

## ➕ Yeni eklenen kontroller

### 1) Translate sayfası → ⚡ SEÇENEKLER chip'leri (4 yeni)
| Chip | Anahtar | Varsayılan | Ne yapar |
|---|---|---|---|
| 🩺 QA Kurtarma Geçişi | `qa_rescue_pass` | Açık | Çeviri sonrası QA kurtarma turu |
| ✍️ QA İmza Kurtarma | `qa_rescue_signs` | Açık | Kaçırılan sign satırlarını kurtar |
| 🛑 Fail-Safe (Batch Durdur) | `fail_safe_translation` | Kapalı | Hiç satır çevrilmezse batch'i durdur/hata ver |
| 📥 HStream Hız Modu | `hstream_mode` | Kapalı | Prompt şişmesi önleme (bağlam/glossary kapalı, hızlı) |

### 2) Translate sayfası → 🎬 MEDYA BAĞLAMI (Manuel) kartı (YENİ)
Kodda okunan ama **hiç girilemeyen** bağlam alanları:
- **Başlık** → `series_title` + `media_title`
- **Sezon** → `season` + `season_number`
- **Bölüm** → `episode` + `episode_number`
- **📌 Sabitle**: `ctx_manual=True` — otomatik tepsit (TMDB/bağlam) bu alanları
  **ezmez** (manual_translator'da 2 koruma eklendi).
- **🤖 Otomatik**: sabitlemeyi kaldırır, eski otomatik akışa döner.
- Kullanım yeri: glossary başlık eşleşmesi, bölüm bağlamı (önceki/bölüm
  penceresi), HTML rapor künyesi.

---

## ✅ Denetlenip ÇALIŞIR bulunan mevcut kontroller (özet)

**Translate sayfası:** dosya/klasör yolu · aktif seri (glossary) · AI modeli ·
kaynak+hedef dil (12'er dil) · batch boyutu · batch gecikmesi · RPM limiti ·
AG güvenli ayarlar · 26 chip (fandom sözlük, HTML rapor, bölüm bağlamı, zorla
çevir, NSFW, konum koru, sadece İngilizce, romaji, doğal diyalo, temizle,
içerik tespiti, basit mod, kurtarma, akıllı birleştir, şarkı/karaoke/stil,
çeviri ana anahtarı, yetişkin sözlük, içerik analizi, romaji stilsiz + 4 yeni) ·
max byte batch · max retry · satır birleştirme · çıktı formatı (ASS/SRT/VTT/ALL) ·
dosya arası gecikme · prompt önizleme.

**Settings sayfası:** font boyutu modu · max satır uzunluğu (artık canlı) ·
API endpoint (artık canlı) · kalite kontrolleri (dil başlığı, zamanlama,
CPS/CPL, animasyon birleştirme) · çeviri ayarları toggle'ları · algılama
motoru (stil sondeci, romaji, şarkı, karaoke, içerik, CPS kısaltma) ·
içerik türü (auto/anime/dizi/film) · API key yönetimi · sistem prompt ·
API gecikmesi (artık canlı) · max retry · batch boyutu.

**Diğer sayfalar:** datasources (medya API kaynakları, TMDB/AG anahtarları,
AI fallback/gap) · api_keys (anahtar ekleme/sıfırlama) · glossary (sıralama) ·
theme (arka plan/font).

---

## ⚠️ Bilinçli olarak açılmayan / açılamayanlar

| Anahtar | Durum |
|---|---|
| `delay_sn` | **Ölü anahtar** — CLI menüsü yazıyor, hiçbir kod okumuyor. (GUI'de zaten yok; karşılığı `batch_delay_seconds` slider'ı çalışıyor.) |
| `custom_api_keys_path` | CLI-only + KeyManager bu yolu **okumuyor** (çekirdek eksik). Yanıltıcı olmasın diye GUI'ye açılmadı. |
| `split_long_lines`, `line_merge_type`, `max_bytes_per_call`, `timeout`, `batch_delay_seconds`(json), `lotr_api_key` | `translator_config.json`'da **ölü anahtarlar** — kod okumuyor, GUI'ye bağlanmadı (var olan çalışır akışı bozmamak için dokunulmadı). |
| `few_shot_examples` | `prompt_template.json` dosyasından yönetiliyor (dosya tabanlı, kod değişikliği gerekmeden düzenlenebilir). |
| `season/episode` otomatik dolgu | Dosya adı (SxxEyy) + TMDB akışı korundu; manuel giriş **yalnızca** "Sabitle" ile öncelik kazanır. |

---

## 🧪 Test Sonuçları (denetim sonrası)

| Test | Sonuç |
|---|---|
| `pytest tests/` (golden dahil) | **23/23 ✅** |
| Dil dedektörü (12 dil) | **12/12 ✅** |
| Verifier doğru çeviri / yanlış dil | **12/12 + 12/12 ✅** |
| Türkçe verifier built-in | **19/19 ✅** |
| Senkron zinciri simülasyonu (8 kontrol) | **8/8 ✅** |
| GUI sayfa importları (translate/settings/datasources/api_keys) | **✅** |
| Tüm düzenlenen dosyalar derleme | **✅** |

## Yeni kontrol nasıl eklenir (rehber)

1. Anahtarın **kodda okunduğunu** doğrula: `grep -rn "prefs.get('anahtar'" processor/ ass_qa...`
2. `ng_config.py` + `manual_translator.py` defaults'una ekle.
3. Translate sayfasındaki `_opt_items` listesine chip ekle (toggle ise) veya
   uygun karta slider/select ekle.
4. Eğer kod `translator.config`'ten okuyorsa, pipeline'daki senkron bloğuna
   prefs → config satırı ekle.

---

# TUR-2: Derin Denetim (satır satır, çakışma/duplicate/ölü-kontrol avı)

Tur-1'de "bütün kontrol–kod ilişkilerini tek tek doğrula" talebi üzerine repo-geneli
ikon taraması, dual-writer çakışma matrisi, CLI↔GUI parite okuması ve her prefs/config
anahtarının okuyucu–yazıcı zinciri çıkarıldı. **6 gerçek çakışma/ölü-kontrol + 1 ölü
feature** bulundu ve tamamı düzeltildi/doğulandı.

## Bulunan ve DÜZELTİLEN 6 çakışma/ölü kontrol

| # | Sorun | Etki | Düzeltme |
|---|-------|------|----------|
| **F1** | **api_url dual-writer**: settings alanı `prefs["api_endpoint"]` yazar; pipeline bunu `config['api_url']`'ye kopyalar; datasources ise doğrudan `tcfg["api_url"]` yazar → pipeline sync **datasources alanını eziyordu** (alan görünür ama etkisiz). | Kullanıcı datasource'tan endpoint girer, pipeline eski değeri yazarsa sessizce OpenRouter'a düşer. | **Tek mağaza: `tcfg["api_url"]`**. Settings alanı + handler + save_all doğrudan tcfg'ye yazar; ölü `api_endpoint` anahtarı temizlenir; pipeline sync'i kaldırıldı (load_config zaten apply eder). Datasources = aynı mağaza ✓ |
| **F2** | **Max Retry slider ölü**: translate'te `prefs["max_retries"]` yazar; pipeline `max_retries`'i config'e **kopyalamıyor** (load_config tcfg'den okur). Settings "Max Tekrar" alanı tcfg'ye yazar → iki alan farklı depolarda, slider etkisiz. | Slider'a basılır hiçbir şey olmaz. | Slider **çift-yaz** yapıldı (prefs + `tcfg["max_retries"]` — `batch_size` kalıbı). Artık her iki alan da aynı depoda. |
| **F3** | **SİSTEM PROMPT alanı ölü**: settings textarea `tcfg["system_prompt"]` yazar ama `subtitle_translator.load_config`, **`prompt_template.json`**'u okuyup tcfg'nin **üzerine** yazar → alan yazsa bile etki etmez (boş template yoksa). | Kullanıcı prompt'u düzenler, çeviri eski prompt'la gider. | Settings artık **canlı kaynağı** okur/yazar: `_prompt_template_path()` loader ile aynı öncelik (translator_pkg → repo kökü), textarea template'den doldurulur, `save_all` template'e yazar (tcfg fallback korunur). |
| **F4** | **Çapraz sayfa cache-çoğaltma**: settings handler'ları `load_prefs()` ile **disk'ten taze okuyup tek anahtar değiştirip geri yazar**; translate sayfası ise `get_prefs()` ile **paylaşımlı tek object** kullanır → settings'ta bir toggle, translate'in **kaydedilmemiş** diğer değişikliklerini **ezer** (son yazan kazanır). | Sayfalar arası sessiz veri kaybı. | settings'taki **9 handler + 2 build okuması** `get_prefs()` (paylaşımlı state) ile değiştirildi — disk-reload kalmadı. |
| **F5** | **`season_title` hiç kalıcı olmuyordu**: Katman 0 (`ai_tools`/`fetcher`) otomatik medya meta'sında `season_title` üretir; pipeline `prefs['season_title']` okur (glossary/rapor başlığı) — ama **hiçbir yerde yazmıyor**; GUI'de de alanı yoktu. | Otomatik ve manuel yolda sezon ADI hep None → rapor/glossary başlığı eksik. | **(a)** manual_translator enjeksiyon bloğuna `season_title` persist + cleanup eklendi (**ctx_manual guard'ı içinde** → manuel sabitleme ezilmez). **(b)** 🎬 MEDYA BAĞLAMI kartına **SEZON ADI** alanı eklendi (`season_title` + Otomatik reset). |
| **F6** | **Romaji dual-key desenkronu**: pipeline `romaji_block AND skip_romaji_mode` ister. Translate chip ikisini birlikte yazar ✓; **settings toggle sadece `romaji_block`**, **CLI 'R' sadece `skip_romaji_mode`** yazar → diğer anahtar eski kalır, toggle görünür-ama-etkisiz olabilir. | Ayarlar sayfası/CLI üzerinden filtre beklenmedik davranır. | Settings toggle → `skip_romaji_mode` ile senkron; CLI 'R' → `romaji_block` ile senkron. Artık 3 yazıcı da (chip/settings/CLI) **her zaman iki anahtarı birlikte** yazar. |

## Ek bulgu: ÖLÜ FEATURE (dokümante edildi — dokunulmadı)

- **`line_merge_mode` (🔀 SATIR BİRLEŞTİRME dropdown'ı + CLI 'H') tamamen etkisiz.**
  `should_merge_lines()` (utils_pkg/text.py) **hiç çağrılmıyor**; birleştirme kararı
  sabit sezgisellerle veriliyor. `line_merge_mode`/`line_merge_type` anahtarlarının
  kod-okuyucusu **yok**. Bağlama noktası kodda mevcut olmadığı için (kör entegre = 
  çalışma riski) bu turda **dokunulmadı** — bilinçli karar. *Talep edilirse merge
  mantığına entegre edilmeli veya kontrol kaldırılmalı.*
- `active_model_id`: `SubtitleTranslator(model_name=prefs['ai_model'])` →
  resolver'a gidiyor; `active_model_id` yalnızca AG kanal seçici ipucu — **çakışma değil**.
- `ignore_cache`: pipeline `force_translate` her çevrimde `config['ignore_cache']`
  yazar; manual CLI 'C' onu ezer — **önceden beri böyle** (öncelik: pipeline).

## Tur-2 Kapsam dışı bırakılanlar (önceden ölü, UI'suz)

`line_merge_type`, `lotr_api_key`, `max_bytes_per_call` (gui'de okunmuyor),
trans-cfg `timeout` (dead), `delay_sn`, `custom_api_keys_path` (KeyManager'da
okuyucu yok), `cps_rescue_threshold` — hepsi koddan da okunmuyor; UI açmak anlamsız.

## Tur-2 Kanonik defaults (tutarlılık)

`ng_config` + `manual_translator` defaults'larına kod-görünürlü eşleştirmesiyle
**+16/+10 anahtar** eklendi (`qa_rescue_pass`, `qa_rescue_signs`,
`fail_safe_translation`, `hstream_mode`, `rescue_pass`, `translate_song_lyrics`,
`line_merge_mode`, `max_retries`, `account_rpm_limit`, `batch_delay_seconds`,
`content_type`, `write_language_header`, `check_timing_overlaps`,
`validate_cps_cpl`, `collapse_animation_frames`, `cps_shorten`, ...) — böylece
settings/translate/manüel her yerde **aynı default** görünür (display conflict yok).
Ölü `api_endpoint` manual defaults'tan kaldırıldı.

## Tur-2 Doğrulama Sonuçları

| Test | Sonuç |
|------|-------|
| `py_compile` (translate, settings, datasources, manual, ng_config, pipeline) | ✅ 6/6 |
| `pytest` (golden + packaging) | ✅ **23 passed + 3 subtests** |
| FIX simülasyonu (18 kontrol: defaults, tcfg akışı, template, get_prefs, season_title, romaji senkron, save_all) | ✅ **18/18** |
| load_config akışları (api_url apply, max_retries=9, template→prompt, AG simülasyonu) | ✅ 4/4 |
| `lang_detector` self-test | ✅ **12/12** |
| `translation_verifier` self-test | ✅ **19/19** |
| `_post` delay sleep regresyonu | ✅ |
| GUI modül import (translate/settings/datasources/api_keys) | ✅ |
