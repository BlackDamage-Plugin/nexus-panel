# DRIVE ENVANTERİ — NEXUS PRO Tam Dosya Listesi (İndirme Kararlarıyla)

> **Kaynak:** Google Drive proje klasörü — klasör ID/URL bu public kopyadan çıkarıldı; private connector context kullanın.
> **Sayım:** kök 75 öğe + tüm alt klasörler (2026-12-08 tarihli envanter).
> **Amaç:** Yeni oturum sıfırdan listelemesin; dosya ID'leri doğrudan
> `list_files` / `download_file` / `read_file_text` çağrılarında kullanılsın.

---

## ⚠️ ÖNCE OKU — İndirme yolu kararı (context bütçesi nedeniyle)

Arena Google Drive connector'ının bu oturumdaki `download_file` davranışı: başarılı indirmeler workspace'te `google_drive/<dosya-adı>` yoluna yazılıyor; payload sohbet bağlamına dökülmüyor. Hedef yola kopyaladıktan sonra staging dosyasını kaldırın. Aynı ada sahip dosyaları (özellikle çoklu `__init__.py`) sırayla indirip hemen yerleştirin. `read_file_text` ise metni bağlama döndürür; kaynak dosyaları taşırken `download_file` tercih edin.

| Yol | Nasıl | Öneri |
|---|---|---|
| **A — ÖNERİLEN: Manuel zip yükleme** | Kullanıcı projeyi kendi PC'sinden (zaten elinde var) zip'leyip **`BlackDamage-Plugin/nexus-panel`** reposuna GitHub web'den sürükler (veya PC'sinden `git push` eder) | ✅ Ana gövde için en hızlı ve güvenilir yol |
| **B — Otomatik: connector ile indirme** | Dosya ID'siyle `download_file`; çıkan workspace yolunu envanterdeki hedef repo yoluna kopyala | ✅ Küçük/orta kod dosyalarında bağlam maliyeti olmadan uygulanabilir |
| **C — Hibrit** | Bu repo oturumunda uygulandığı gibi: kod ve küçük veriler B ile, en büyük 10 runtime varlığı kullanıcının PC'sinden A ile | ✅ Pratik; büyük dosyalar için kullanıcı talimatına uy |

**Kategori anahtarı:**
- 🟢 **İNDİR**: metin veya küçük ikili — `download_file` ile workspace'e al
- 🟡 **İNDİR (dikkat)**: orta boy dosya — `download_file` ile al, hedefe taşı
- 🔴 **ELLE YÜKLE**: bu projede kullanıcı PC'sinden aktarılması kararlaştırılan en büyük 10 runtime varlığı (Bölüm 1)
- ⚪ **HARIÇ**: önbellek/kullanıcı verisi — git'e girmez (yeniden üretilir)
- 🔒 **SIR**: asla git'e girmez

---

## 1. 🔴 ELLE YÜKLE (büyük dosyalar — repo'ya doğrudan)

| Dosya | Drive ID | Boyut | Hedef repo yolu |
|---|---|---|---|
| `phrases.json` | `1pZKEW_ZcbubauIOsY2BoPQ8SZtFDrifP` | **27.2 MB** | `phrases.json` |
| `romaji_kanwa_set.pkl` | `1hYXDxdL41RN1IusxggSQBD6AZNSLyweq` | **9.0 MB** | `romaji_kanwa_set.pkl` |
| `tr_wordset_clean.pkl` | `1y3kSICiQsMNcqYJzTC8E4KO43_RkAagu` | **8.6 MB** | `tr_wordset_clean.pkl` |
| `glossary/series_glossary.json` | `1yxtO0tsFuLhrUhQGfpZGfJK-OMYFs4na` | **6.0 MB** | `glossary/series_glossary.json` |
| `data/romaji_corpus.txt.gz` | `10KMxG6eFXJZRIlN5EzqzvonQFi_PxWeD` | 1.8 MB | `data/romaji_corpus.txt.gz` |
| `data/english_words.txt.gz` | `1nzic04FUQF4iL0iDS_S-SjChNLmGpDlV` | 1.0 MB | `data/english_words.txt.gz` |
| `fonts/arial.ttf` | `1IhxmyDYhaLBqw_itK-hqtZ7wEC9WF6be` | 1.0 MB | `fonts/arial.ttf` |
| `data/turkish_freq.bin` | `1t9GsM6wNQwdYw-Z2CL7_XOqlFUNdXP0m` | 742 KB | `data/turkish_freq.bin` |
| `tr_words_wiktionary.txt` | `1NyhsbRYs5orlvUYPXLa-SSva8YcLCKg5` | 701 KB | `tr_words_wiktionary.txt` |
| `data/english_freq.bin` | `1ZLzutlNWm65E8Nn2-H83BfJrIY5EP6na` | 641 KB | `data/english_freq.bin` |

## 2. 🔒 SIR — ASLA GİT'E GİRMEZ

| Dosya | Drive ID | Boyut | Not |
|---|---|---|---|
| `api_keys.txt` | **REDACTED — credential-bearing file; never fetch** | 7 090 B | **GERÇEK API ANAHTARLARI** → `packaging/api_keys.example.txt` şablonu yazılır; kullanıcıya rotasyon hatırlatılır |
| `tmdb_api_key.txt` | **REDACTED — credential-bearing file; never fetch** | 33 B | aynı kural |
| `exhausted_api_keys.txt` | **REDACTED — credential-bearing file; never fetch** | 0 B | tükenen anahtar listesi |
| `keys_status.json` (kök) | **REDACTED — credential-bearing file; never fetch** | 1 288 B | anahtar durumları → gitignore |
| `translator_pkg/keys_status.json` | **REDACTED — credential-bearing file; never fetch** | 64 B | aynı |

## 3. ⚪ HARIÇ (önbellek / kullanıcı verisi — git'e girmez, yeniden üretilir)

| Dosya/Klasör | Drive ID | Boyut |
|---|---|---|
| `anime_context_cache.json` | `1LRDKlHwl_1ehYdzFOOa5150wvmNYzqrh` | 356 KB |
| `episode_context.json` (kök) | `1aF-6g0KglIyS5YE4pPGRQdkvfykI54HS` | 62 KB |
| `prescanner_cache.json` | `1PwvlaoYrk0gANJl-QlSR-69mtAxH6Hw0` | 19 KB |
| `song_lyrics_cache.json` (kök) | `1aVahfcFP2Y008tC3I9kYSM7eopJtPjTg` | 2.1 MB |
| `user_preferences.json` | `1fcgI_ToIEno4YYP-tFSe9bPySkAy-ts-` | 3.7 KB |
| `anime_translations_cache.json` | `13BXZMzeiSNyILDsdmD90-_uSLA_N9d35` | 4.3 MB |
| `anime_translations_cache_db/cache.db` | `1WCGrIzAjUN7SmRmGP8h4rThblAoXefGc` | 32 KB |
| `media_id/anime_context_cache.json` | `1SqQ1_nyfXsdqD-4mPoCejyVPWSsC2dZT` | 41 KB |
| `processor/song_lyrics_cache.json` | `1W12PF5AiG_HlHOdBVTt0WkT-xh6YQJwK` | 27 KB |
| `processor/pipeline/_last_run_stats.json` | `1L1SS348CJo5Qb0UnQQTZKnYT7A14TOIR` | 213 B |
| `glossary/jikan_cache/` | `1zu7PPWEEFki1VjAvdYWul8TNPTZpNOHt` | 14 küçük JSON (toplam ~7 KB) |
| `Sadece Çeviri/episode_context.json` | `13hVeMVhBxy_gouHyMf5w8YlEqaJapnVK` | 1.8 KB |
| `Sadece Çeviri/reports/` | `13LuFy3ufkO4ro7TDHy7tbAaOueDS0ET9` | **boş** |
| `Sadece Çeviri/Çevrilecekler/` | `1USMJfQAglAj3i-zScxGhS8kI0NZR90vS` | **boş** |
| `Sadece Çeviri/Çevrilenler/` | `1X_pjdSTpGCPqDIz9kab5xbXFHlSYVrjM` | **boş** |

> **Not:** `offline_manami.json`, `offline_imdb_*.json`, `offline_tmdb_*.json` (~770 MB)
> zaten Drive'da bilinçli olarak yok (`PROJE_YAPISI.md`) — indirme listesinde de yok.

---

## 4. 🟢/🟡 KÖK DOSYALAR (indirilecek)

| # | Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|---|
| 1 | `_no_window.py` | `1SNke4ej0GWruqeVMRDJhbi_znCKhT5nD` | 1.7 KB | 🟢 İNDİR |
| 2 | `ass_content_classifier.py` | `12PWJtvR0QaO1ZsAXjiZXu9KwPvNjnE7X` | 22.9 KB | 🟢 |
| 3 | `ass_file_reader.py` | `1z1cBFs7rGszeUsmC0yjgApGRId_oCIoA` | 143 B | 🟢 |
| 4 | `ass_line_filter.py` | `16InPJv65RdoogUJa2PVmBVouiAH8iNKM` | 13.1 KB | 🟢 |
| 5 | `ass_qa_checker.py` | `1FK0uB3wVmeQ9ooBSvQ3JXWeXYe6alKRr` | 34.6 KB | 🟢 |
| 6 | `ass_skip_learner.py` | `1fnMgJMhfkoOaFxhZjYr9KfU9Ae30cfBJ` | 19.5 KB | 🟢 |
| 7 | `ass_style_conventions.py` | `1FaaNpQ0891-XOOCjJekZEIIm1v9xLykf` | 18.1 KB | 🟢 |
| 8 | `ass_tag_extractor.py` | `1p6y_ux8CXG2UcN2I0j6mj3Nr7vzWQ5fE` | 26.7 KB | 🟢 |
| 9 | `ass_tag_library.py` | `18aIOk4Wb034Rfebz_AWsw19L8ql6zJdw` | 144 B | 🟢 |
| 10 | `ass_tag_reference.py` | `1iQcDsLo425_Sene3SwD2481KC42Rs1o_` | 24.8 KB | 🟢 |
| 11 | `ass_tags_database.py` | `1TuTXBM0po4WGYixP619YlBEJNdih6hsx` | 35.3 KB | 🟢 |
| 12 | `ass_vendor_setup.py` | `1ySb4XP-se9cgAKr2AFRtgfny56KILzRF` | 2.0 KB | 🟢 |
| 13 | `BASLAT_PANEL.bat` | `14E054E_Bz53_ds-_NA-DAC25I6dxZvEG` | 77 B | 🟢 |
| 14 | `BASLAT_PANEL_GIZLI.vbs` | `1QtnZMC8kxC2KkOxpCMTSj5FDma_KUhGg` | 259 B | 🟢 |
| 15 | `content_detector.py` | `1OMFypRvYFNdEtc6jQHHVx8NKbSN6dIty` | 142 B | 🟢 |
| 16 | `episode_context.py` | `1Jevc3Ktem6lYsQQOFARf3rToIm3h4qxN` | 6.7 KB | 🟢 |
| 17 | `fandom_blacklist.json` | `1IkckQoHCSAPepFyzBHFMgk9JUBNSn-cF` | 3.6 KB | 🟢 |
| 18 | `fandom_glossary.py` | `11LD6robaq7idFXxSCURPEPG7Jt7JB5ad` | 873 B | 🟢 |
| 19 | `glossary_prescanner.py` | `19U9W2MfTAxgfV0jHDQGyQZDEIN041sIx` | 17.4 KB | 🟢 |
| 20 | `idiom_scanner.py` | `1n9tRz0mYpv0nmyOn2sCJ-GYNQLy31qGD` | 15.9 KB | 🟢 |
| 21 | `media_identifier.py` | `1Nwr5Nvc3XG5Y0ozt_HR0HkeISSeg5-p2` | 414 B | 🟢 |
| 22 | `notif_bus.py` | `1HS8pCoafVIBY0MfCjoDMARp9TpM4oXms` | 5.0 KB | 🟢 |
| 23 | `offline_db_manager.py` | `1xMSpo2IKRH6NB-iwboo01tnAP90d3zFo` | 499 B | 🟢 |
| 24 | `offline_db_meta.json` | `1T1qbtBOWRDocwVRSAEsKn2I4zzvh_d2d` | 1.1 KB | 🟢 |
| 25 | `offline_wikidata_chars.json` | `1gt39kCQ1taSt-intizKaE9pw_enNQKVM` | 139 KB | 🟡 |
| 26 | `offline_wikidata_entities.json` | `1F1M9tuLuzW14uM-SE5Ii6JGfgV2LVtz0` | 242 KB | 🟡 (gerekirse elle) |
| 27 | `PROJE_YAPISI.md` | `1DNRCMa5sayqnipsrtMVawePnUJ1_GOa2` | 2.2 KB | 🟢 |
| 28 | `prompt_template.json` | `1TqlMpSGhfbouR7v3QwoANEyJgdLEQuFH` | 6.1 KB | 🟢 |
| 29 | `requirements_full.txt` | `13ibtKwkNR5ap5XQ49lNp_eXDCcmS1OgC` | 823 B | 🟢 |
| 30 | `romaji_detector.py` | `1vpHNQThc5D3-dYFjLBjAUD3P2y4jnNOH` | 139 B | 🟢 |
| 31 | `romaji_filter.py` | `1j9CZPp9R_DD8KGNlwg_cJZX4uxRL_uv_` | 137 B | 🟢 |
| 32 | `series_glossary.json` (kök) | `120T80L1DnvlwKZjAXXwmMXHYrzdwvdjY` | 213 B | 🟢 (küçük olan; 6 MB olan `glossary/` içinde) |
| 33 | `settings.py` | `1k25q6-n6G4S6qgB3ZZpp0G0gmdUNpTd0` | 12.4 KB | 🟢 |
| 34 | `subtitle_position_helpers.py` | `1L0eIDTTFGHkvRSVOVD-bKxolv3ePBqkf` | 4.2 KB | 🟢 |
| 35 | `subtitle_processor.py` | `1fzxI2SyNprizUOWJQU2rK2hTGwmc0x8E` | 1.4 KB | 🟢 |
| 36 | `subtitle_tracks.py` | `1P_1-qAu0rRn1H_msYjBlYsDyGKrQEKPW` | 31.3 KB | 🟢 |
| 37 | `subtitle_validator.py` | `1CNQrZS1mkiVbNp_BtWSmL5ZPaKvTc-pp` | 22.0 KB | 🟢 |
| 38 | `termbase_manager.py` | `12KbCm1uKwgO40u4neACPpUPeiXR6M69F` | 261 B | 🟢 |
| 39 | `tr_lang_detector.py` | `1CZkmQ5iFVGxFrdJJL9jr8TLmA7Pz_h5e` | 15.5 KB | 🟢 |
| 40 | `translation_report.py` | `1pZ5oa8ESC9Xrt29QZc3FmmpK6jS0jrNF` | 45.1 KB | 🟢 |
| 41 | `translation_verifier.py` | `1ZviokodiCdXSgVDBeXdC9Awjku5uaYjl` | 18.2 KB | 🟢 |
| 42 | `translator.py` | `134Tdz0nFrRWgpWJ6utngNEqp0WC7kL0U` | 238 B | 🟢 |
| 43 | `translator_config.json` | `1J_ZyI4RSr-Z5tY7Bf-3JiSPFF4WViwgM` | 7.0 KB | 🟢 |
| 44 | `utils.py` | `1fh9ZJ3XjhTMNBCAbT-buHGBFD8dsG3-2` | 132 B | 🟢 |
| — | *yukarıdaki büyük veriler* | *bkz. Bölüm 1* | — | 🔴 ELLE |

**Kök klasördeki diğer öğeler** (klasörler → aşağıdaki bölümler): `_vendor/`,
`anime_translations_cache_db/`, `assets/`, `data/`, `detector/`, `fonts/`, `glossary/`,
`media_id/`, `offline_db/`, `processor/`, `romaji/`, `Sadece Çeviri/`, `tag_library/`,
`termbase/`, `translator_pkg/`, `utils_pkg/` + gizli/kullanıcı dosyaları (Bölüm 2-3).

---

## 5. ALT KLASÖRLER

### 5.1 `Sadece Çeviri/` — UI (ana klasör) `112UFUf858iiusM3hhdmmZz4TMwQWC550`

| Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|
| **`ng_app.py` (GİRİŞ NOKTASI)** | `1SqXHyMWBtfL48Z1_7NU2wPfDF7mnDDwh` | 40.6 KB | 🟢 |
| **`manual_translator.py`** | `1db1FB-Uas8zFoNj2xwCZfqeQ_j-PYcz8` | 112.8 KB | 🟡 |
| `ng_config.py` | `1KXSuc4YfceJIhFl8zHlE5TCDj4FDPmM-` | 10.4 KB | 🟢 |
| `ng_styles.py` | `1DogK5xYoyM0xAza0JH9MWm6XjBPeENGR` | 35.6 KB | 🟢 |
| `ng_sounds.js` | `1-vzVlf_ka_3GbM1w9bhau_Es0A2VewoP` | 7.3 KB | 🟢 |
| `ng_pages_a.py` | `1BkAEHEMwoXbTPDvDDOZFknC5zGSxGMES` | 376 B | 🟢 |
| `ng_pages_b.py` | `1qshnxKkLGAboFsq7GGgMaC2BRo1d_B9k` | 410 B | 🟢 |
| **`build_manual.spec`** (eski PyInstaller denemesi) | `1BoBKk9p3RFyFIqp940J-wf9MaFCK5HO0` | 4.7 KB | 🟢 — başlangıç noktası olabilir |
| `requirements.txt` | `1Xq9Mja-6Jn66GmRcyZNAR7j3o7jNvOCd` | 1.4 KB | 🟢 |
| `kur_ve_baslat.bat` | `1LcU2mGbqQUE_1_Dn9E_aKzDOG30z-xH7` | 2.4 KB | 🟢 |
| `baslat_gizli.vbs` | `1ooHrGtzxOQh8VLj8LxoCpO2FQ6xdKGzd` | 357 B | 🟢 |
| `baslat_manual.bat` | `1W-ushj_w__u8mXjxA4iZfWR7YeailWYE` | 207 B | 🟢 |
| `baslat_manual.vbs` | `1BXFJQCcp6GlsgG6QqTS26TMulLjuonF2` | 812 B | 🟢 |
| `baslat_nicegui.bat` | `1pcmUW6KSyX8cLd6fidmwKWNaEyItOq_L` | 47 B | 🟢 |

### 5.2 `Sadece Çeviri/pages/` `154RJuvqMaFbvJ1BYR-Z7w_B0SI7ln2e3`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `13upa_bW7H9kfo_urgf0bflAwobvX-d2Q` | 1.0 KB |
| `about.py` | `1W0RKQ7yCtunJ_-9EjTZ64N7RS2VLr_MA` | 26.3 KB |
| `accounts.py` | `1cT74-csW-UFigcpSZxELpDVSsKGjd2M8` | 37.6 KB |
| `api_keys.py` | `1xxtsZBFiHmsM7KHmrd0iVvXYgHoPgFWp` | 18.9 KB |
| `dashboard.py` | `1iuGDKg33iXMtHDn3MvRNKF1wwnZttnLn` | 4.7 KB |
| `datasources.py` | `1cla_RM3xc98NJWcg5t-S4ukuvLuD5WFY` | 30.4 KB |
| `glossary_page.py` | `1gn9CiDrhtjTNu3vCEooTPgw4SpUlVnsv` | 59.5 KB 🟡 |
| `helpers.py` | `1b21JBF-6pM2Hy45q9_8tZMniv6Hks333` | 11.5 KB |
| `notifications.py` | `1es5ihLAGVnKis1KHaN2hqw9EaSItlfpo` | 13.9 KB |
| `reports.py` | `1t-nDLhMWfb6QPfLjlW3NUNQCAlZPj7W3` | 20.0 KB |
| `settings.py` | `1g3boz0JXFKrsHE1wQ2XOb_kN0rEMxdgz` | 23.3 KB |
| `theme.py` | `11KehdHcij0VLMQtbRVUmnjN55snLmdo2` | 21.7 KB |
| `translate.py` | `1eY8NmOt37NoLMG3HTSeyvOKtN6D4hOup` | 98.1 KB 🟡 |

### 5.3 `processor/` `1cd-ta7CWh1KZ8f99ersCg3oQ2vAZp7OV`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1Iq6b1tOosDc3uC4wIdLp-Xz_G-I-fv_W` | 2.7 KB |
| `batch.py` | `1q6q3g7GDIilO4EeB2UlzUYx9LHrQPYya` | 9.8 KB |
| `dedup.py` | `1Jma7s59TBwf97nqBM96xzMPXI5-RKIXx` | 4.6 KB |
| `imports.py` | `1Gx3_XEiHAzZ-hOc5VQKaCy1J9kpolbO9` | 10.5 KB |
| `karaoke.py` | `1p0BvCgy6QOJoNkjGEdXppt6K5jASwMK9` | 24.8 KB |
| `song_detect.py` | `16kOVDGyYRcbGH4qgvIY8jYMJ_U4-ogEM` | 12.0 KB |
| `song_translate.py` | `1csw-kpuID3val6V6YcvaXOrJO4RwVHpM` | 20.2 KB |
| `style_detect.py` | `1q6Dvh29NBi1pHWEUUy8ntNgz9xehLUW6` | 14.4 KB |
| `tag_tools.py` | `1mqhO4k1UijLGViG6RlpvNH4SrFAq4lpH` | 10.5 KB |
| `text_helpers.py` | `1QAQ0aCrIsyuDNa-hMSAhnU6mCMKcDbZJ` | 21.3 KB |

### 5.4 `processor/pipeline/` `1d3zxVkG0YqBmomxTTb32YQ1e8uGotU0V`

| Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|
| **`main.py` (ANA PIPELINE)** | `19uhnKaeioYAmFR4K3f9AAPaxb0KsFPDo` | **209.7 KB** | 🟡 — en büyük kod dosyası; tek turda indir |
| `__init__.py` | `1tvq9JXGATjZ3JP2tMi9Wb3LGy3b7sxe6` | 233 B | 🟢 |

### 5.5 `translator_pkg/` `17q5rlwcL9md3kDJwoaf8W6tcyilM_6_4`

| Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|
| **`subtitle_translator.py` (ÇEVİRİ MOTORU)** | `19f1IQvYSMAqcgbHFv8c4LZLNNelFtrlx` | 121.5 KB | 🟡 |
| `key_manager.py` | `1-cvlO1PBffK7ijnR0lL3STlW1l8gHseA` | 16.2 KB | 🟢 |
| `__init__.py` | `1ph_LLVpGOwOQhrROvx6sIRCvAAjvd1Rq` | 149 B | 🟢 |

### 5.6 `glossary/` `1AF7dzSv7O_1iVA74tAKJlQlwSlQiGLk7`

| Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|
| `__init__.py` | `1LTHf19NCMCaSx_0_hCV7EBdhTdD-1znp` | 2.3 KB | 🟢 |
| `builder.py` | `13vk4Q2U3AG3J25Eq-fKNep8n8uWIpoDO` | 32.1 KB | 🟢 |
| `cache.py` | `19XmZgkqCaRhtpxc3dOjbXqD8xp7KOKoP` | 9.3 KB | 🟢 |
| `characters.py` | `1h8JCtJ4Au5EnlmFT4gck_xkljypnwmrh` | 15.6 KB | 🟢 |
| `fandom_blacklist.json` | `1BqTmfowfwjcESI0PyvZ6P235PoQ3s1V2` | 4.8 KB | 🟢 |
| `fetcher.py` | `1aQUCOygQ_eCAoIPD3Mv1lKoHspadGSrS` | 19.6 KB | 🟢 |
| `models.py` | `17knva29LTUuLvMVCuIIDCZEf7MezU_MO` | 2.9 KB | 🟢 |
| `resolver.py` | `10n5H0IyZnqMNA-mek3ogtvt2cKMfYTVP` | 15.7 KB | 🟢 |
| `slug.py` | `1jI8HAWv2QZr6x3XHIb8EZAhjck0l7OZ2` | 20.8 KB | 🟢 |
| `store.py` | `1uuCxSoiWtD3aIASLmvjd2qKd_MKeMvAT` | 13.2 KB | 🟢 |
| `titles.py` | `1-w01RhNh_lv8iZfz-i3y4ToXL_vjH0A_` | 11.9 KB | 🟢 |
| `wiki_api.py` | `1Ql_SqA47rTwgBphTSu1LdqlpM0c78vA-` | 14.5 KB | 🟢 |
| `series_glossary.json` | `1yxtO0tsFuLhrUhQGfpZGfJK-OMYFs4na` | **6.0 MB** | 🔴 ELLE |

### 5.7 `termbase/` `1nQQ0YC067hA-IDWbZYh3cZQEJeMWhTNv`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1Oyc0sRrNZaFa-Wxy86EPE2J2AoBNCMqd` | 173 B |
| `manager.py` | `1-ehqlm-1VzolM8IA6g_omlfR21KsaFH0` | 27.6 KB |
| `paths.py` | `1sHNBAjahK1ebhcdAtcXPlKgBe3YO3RLH` | 24.0 KB |
| `bokurema_base.json` | `1crS_nlwUHwmjf4FOaWWBnNlG0CszRHDh` | 2.0 KB |
| `bokurema_chars.json` | `1t5U8fgM9SreW0UnhA6igdoI817448xfC` | 907 B |
| `dorm_mother_base.json` | `17fplr2qSnsKqu_eYANazw_ZUKR-pHixL` | 433 B |
| `dorm_mother_chars.json` | `1wcTerbWJQNMaj_RfI2BuWwO_OhhPacT7` | 449 B |
| `shijou_saikyou_daimaou_base.json` | `1JPwwu3DIX3nkLAUY-Xj3AN34AsLZfapt` | 2.6 KB |
| `shijou_saikyou_daimaou_chars.json` | `1OShZrbjIfqz105ydr3hw6Qprvtdz3fz7` | 818 B |
| `swordartonline_base.json` | `1YIelrRr12aWaThdXPwawFABJx4FsOFCV` | 71.2 KB |
| `swordartonline_chars.json` | `1mkMOIvqW0bWgJ-CxF6ahncCY60hONUkM` | 1.0 KB |

### 5.8 `ass_reader/` `1afBMaele5uP4V7XbeBnAnnrCxGeYr9vP`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1A-q9AUV7sg306pBL71eghbtXA6RgqvrR` | 881 B |
| `pysubs_utils.py` | `1o-jr7K9bpBtV3Ev5pZfJ_YU4Hr7Xt17j` | 21.7 KB |
| `reader.py` | `1tuiINLo_zWNSk6fUY510Cje3649L8QMs` | 25.6 KB |

### 5.9 `tag_library/` `1GBFd10iZZz3YhXfMpK9KsRuxHPTlWsmE`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1VtpD9M0ZZmj-OCeESymK_8DD3BUl4mDZ` | 98 B |
| `color_time.py` | `1TdgDtI-WuT6SGvsKBt9PZbWZnfR8y3kE` | 22.4 KB |
| `core.py` | `1jgmP40tmv5DvhCiFWyNMXwJvPYgF463F` | 20.0 KB |

### 5.10 `detector/` `1jmCri-ePIXvLOMW7dNBp_qfDhC43f8E-`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1V3TIfk26Z21KmBhUOyX8ekXmzgxLHjhC` | 95 B |
| `classifier.py` | `1vOintFeLjx7TJDLDk5S2bG_Plm8O26HQ` | 29.5 KB |
| `freq_tools.py` | `1dIAE2Z93btYhAOtp0qoNg-VICj6X1FgV` | 25.2 KB |

### 5.11 `romaji/` `1oeKn86ODbbtQ6kSVF0kzhErD3Sd5dlmt`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1OTQiWS6aGPZbhQ0YiqVOXD0xg-HaJnas` | 109 B |
| `detector.py` | `10987uCIaL5Xh9zheOazJlWbdBhuQ2_f6` | 26.0 KB |
| `filter.py` | `1s9HKqm3z7tu41-HGnoQU9OsPNMCl2hM0` | 30.2 KB |
| `kana.py` | `1MAImIGyiQ7kw_i5VohNoepPDVT3e03fS` | 3.6 KB |

### 5.12 `media_id/` `10axTUaIWVZFIczeSctYUIaxJfaRRTCbd`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1Tk0Mj4MJuxPagS2349pdoSXDJtK8yexN` | 652 B |
| `ai_tools.py` | `1QoKQ95rJWvseoDS1cyO0C2caXhz4nmGH` | 13.2 KB |
| `apis.py` | `1-pqJEAShMfPs8Un7Yu2d7nXDTVhB00dV` | 25.2 KB |
| `constants.py` | `1OLv-1XKkxry2i7Uz9etWZz7QP2e95DfO` | 6.9 KB |
| `episode.py` | `1Hjkmt-O7t9YiA-Lu7aG5M2Wmsw5_C1QE` | 25.3 KB |
| `fetcher.py` | `1VZex5ztYqlDRSFa09IU-4Tty1Xfn6tQk` | 25.6 KB |
| `quality.py` | `1AugaIRBX0_gfihdUXzxWKSnnMPFnWj9d` | 14.2 KB |

### 5.13 `offline_db/` `1GTnQhdI_H5cXQGDcnfUqCAP7CD4ysimX`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1A1mX5tagf1Qz8QZdPfjn6EUED52zhTDI` | 1.1 KB |
| `anime_db.py` | `162Wsc-NwdBGPTD1tePkPtQaT4v0IHmnN` | 10.5 KB |
| `characters.py` | `1ngbBi6y4ldxEvc_r0Z0Ke7rjO8TWNj8J` | 22.9 KB |
| `constants.py` | `18SaKL5jJQN1KxWpacBDC9vVufLoDPW2_` | 8.7 KB |
| `franchise.py` | `1aV5OH2k1LuNsc_B6_Xfe5VQGAnb24axM` | 17.0 KB |
| `lookup.py` | `1jeh75zI-xZ9qEq-ztwMXbyIjdw3wQnxk` | 22.0 KB |
| `media_db.py` | `1lEK8vVWhNFt_aA86PLgndxugR0WmhvEA` | 21.8 KB |
| `tmdb_cast.py` | `1aUkjiymWo3MgStHzftjuLTDiDW1S_QeE` | 6.6 KB |

### 5.14 `utils_pkg/` `1tGplBrdMBBrFMT55zzqjIPNNPI1P7xn2`

| Dosya | Drive ID | Boyut |
|---|---|---|
| `__init__.py` | `1iGkgrj4Q6tPmAqm57eUp5g0LHvh5pbqD` | 89 B |
| `file_io.py` | `1sc-9mFnjp_UVD2ibh1UFnbsoVeexNure` | 11.0 KB |
| `text.py` | `15IyOv0_fuPm0H2xWqPNVeT4IKUqlJCcR` | 10.8 KB |

### 5.15 `data/` `1IbwUu-pHRw54kv36BrnG6fo1jTqlMwXq`

| Dosya | Drive ID | Boyut | Karar |
|---|---|---|---|
| `anime_names.txt.gz` | `1YpAIfaihd89fPJ3lawMpSIy7Y6qxd0G3` | 29 KB | 🟢 |
| `anime_romaji.txt` | `1yO86v8g4kPfWnwHi5YX3Jg1mVcawd7O8` | 2.3 KB | 🟢 |
| `romaji_words.txt.gz` | `1Ob_9lEdt-4lUOKw3cOzasSVNfp5K-RfT` | 1 KB | 🟢 |
| `eng_rom_overlap.txt` | `1CSJguvCnTUYsEc3hApD9sh3sMWwiXKex` | 229 KB | 🟡 |
| `turkish_freq.bin` | `1t9GsM6wNQwdYw-Z2CL7_XOqlFUNdXP0m` | 742 KB | 🔴 |
| `english_freq.bin` | `1ZLzutlNWm65E8Nn2-H83BfJrIY5EP6na` | 641 KB | 🔴 |
| `english_words.txt.gz` | `1nzic04FUQF4iL0iDS_S-SjChNLmGpDlV` | 1.0 MB | 🔴 |
| `romaji_corpus.txt.gz` | `10KMxG6eFXJZRIlN5EzqzvonQFi_PxWeD` | 1.8 MB | 🔴 |

### 5.16 `assets/sounds/` `1l-eCiMPjKVyQ0kz4vY8Gfy_A-N1ZnkNQ` (toplam ≈531 KB — 🟡, tek tek veya elle)

| Dosya | Drive ID | Boyut |
|---|---|---|
| `click.wav` | `1YYg50bF-pIjv3lGv4jYVZQmA3wpdKjtf` | 13 KB |
| `hover.wav` | `1Sg2PpBUkgElaEW5wvRlwAuuojyeiRQWd` | 9 KB |
| `stop.wav` | `1cz92AlTRIne087XozJ797Iblh4cbdLtU` | 45 KB |
| `error.wav` | `11mdBGA6kqzX1Kjo-Czmie23fH1Im2Ust` | 67 KB |
| `file_done.wav` | `1hRoASPbkQJstzgEuhTGaIV8Td7_eLBwJ` | 62 KB |
| `start.wav` | `13lWkYebAx9RRqR0oNCFFSWRQMTaFcos2` | 93 KB |
| `done.wav` | `1AF-yUVVmX975fpNYGueW_Efbn-Ml7Xup` | 112 KB |
| `success.wav` | `19STg0G6R8aXzdP9irpoKxXh6FvleIuLJ` | 132 KB |

### 5.17 `_vendor/` — gömülü kütüphaneler (denetim: yamalı mı?)

| Klasör | Drive ID | İçerik | Not |
|---|---|---|---|
| `_vendor/ass_tag_parser/` | `1xo5gcsHkwMsRBYUa0bsjEgq-RgHaxaGC` | 10 py (≈53 KB) | `ass-tag-parser` pip paketi kopyası |
| `_vendor/pyonfx/` | `1Fg8zIyLAOZaVEzSwtEnu_t46tGE3lLUi` | 7 py (≈236 KB) | `pyonfx` pip paketi kopyası |
| `_vendor/pysubs2/` | `1pmONVU-nvlbg6LMVXKmqTOLQC8uTfwGp` | 10 py + `formats/` alt klasörü (`1QZ7gGKXSmKd2Y61TcIn3QeiytjQZTjaj` — LISTELENMEDİ) | `pysubs2` pip paketi kopyası |

> **Faz 0 denetimi:** pip sürümleriyle `diff` al; yamalıysa repo'da tut (spec'te `pathex`
> ile), yamalı değilse `requirements_full.txt`'deki pip sürümlerine geç.

### 5.18 Diğer klasörler

| Klasör | Drive ID | Not |
|---|---|---|
| `fonts/` | `1dPaXxxFrhsW3348M5b1iD6J2Ft1Wl8Do` | `arial.ttf` 1.0 MB → 🔴 |
| `anime_translations_cache_db/` | `1KFTwSKzxeiR6TIICWtXDLlsWwjjlnmuy` | yalnız `cache.db` → ⚪ |

---

## 6. Boyut özeti

| Kategori | Tahmini |
|---|---|
| 🔴 Elle yüklenecek (Bölüm 1) | ≈ **61 MB** |
| 🟢/🟡 Kod + küçük veri (indirilecek) | ≈ **1.7 MB** (~120 dosya) |
| ⚪ Hariç (önbellek) | ≈ 7 MB |
| 🔒 Sır (git'e girmez) | 8.4 KB |
| Toplam indirme (elle + connector) | ≈ **63 MB** |

## 7. Bu repo için kalan aktarım adımı

Kod ve küçük 🟢/🟡 dosyalar mevcut çalışma ağacına `download_file` connector'ı ile
aktarılmış ve envanterdeki hedef yolları korunmuştur. **Yalnızca Bölüm 1'deki 10 🔴
runtime dosyası kullanıcı PC'sinden repo köküne aktarılmayı bekliyor.** Sonrasında:

1. `python packaging/validate_build_inputs.py` ile asset hedeflerini doğrulayın.
2. `python packaging/check_secrets.py` ve `python -m unittest discover -s tests -v` çalıştırın.
3. Mevcut branch'te CI/Windows onedir build'ini çalıştırıp EXE'yi smoke-test edin.

Credential dosyaları ve cache/offline dump'lar hiçbir aşamada eklenmez.
