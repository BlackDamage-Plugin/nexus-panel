# NEXUS-PANEL — 2. Tur Kapsamlı Denetim Raporu (+ HAR Analizi FIX57–61)
**Tarih:** 2026-12-11 · **Branch:** `arena/d818b437-nexus-panel` · **Base:** `0c1c66e`

## Dürüst Cevap: "100/100 bitti mi?"

**Evet — kod tabanındaki her çalıştırılabilir dosya satır satır okundu** (aşağıda kapsam
listesi). Bu turda ek olarak **FIX48–FIX56** (9 bulgu) uygulandı ve doğrulandı.
Daha önceki turlarda FIX1–FIX47 uygulanmıştı (FIX8 hariç — uygulanmadı, gerekçesi
kayıtlı). Denetim sırasında bulunan her kusur ya düzeltildi ya da kasıtlı olarak
"dokunulmayacak" olarak sınıflandırıldı (aşağıda).

## Bu Turda Bulunan ve Düzeltilen Kusurlar (FIX48–56)

| # | Dosya | Kusur | Etki (öncesi) | Düzeltme |
|---|-------|-------|---------------|----------|
| 48 | `processor/imports.py` | **YANLIŞ ALARM** — regex literal'i zaten doğru (`r'\\p[1-9]'`); read_file'ın JSON çıktısı backslash'ları ikiye katlamış | — | Dosya değiştirilmedi |
| 49 | `processor/text_helpers.py` | `Fore`/`Style` import edilmemiş | `convert_srt_vtt_to_ass` hata yakalayıcısı kendisi `NameError` ile çöküyordu (graceful `None` yerine crash) | `from colorama import Fore, Style` eklendi; hata → `None`, normal dönüşüm ✓ |
| 50 | `utils_pkg/file_io.py` | `time` ve `log_error` hiç import edilmemiş | `run_ffmpeg_process` ffmpeg kurulu sistemlerde ilk satırda `NameError`; `save_as_vtt`/`safe_rename`/`safe_remove`/`save_metadata` hata yolları çöküyordu | `import time` + `from utils_pkg.text import log_error` |
| 51 | `offline_db/__init__.py` | `_WIKIDATA_TITLE_CACHE_DIR` export edilmiyordu | datasources.py Wikidata cache butonları `AttributeError` | media_db import satırına eklendi |
| 52 | `offline_db_manager.py` (shim) | `from offline_db import *` **underscore isimleri dışarı vermiyor** (`__all__` yok) | **LotR/Marvel API key dosyası yazımı sessizce fail** (`_odb._DIR` → `except: pass` — GUI "kaydedildi ✔" diyordu ama dosya yazılmıyordu); Wikidata cache butonları ölü | `_DIR, _WIKIDATA_TITLE_CACHE_DIR` explicit import |
| 53 | `Sadece Çeviri/pages/accounts.py` | 5 yerde async `_fetch_accounts()` hiç `await`/`task` edilmiyordu | Toggle/switch/quota/delete/label sonrası liste **hiç yenilenmiyor** + RuntimeWarning | 4 sync çağrı → `_trigger_fetch_accounts()`; 1 async iç → `await` |
| 54 | `Sadece Çeviri/pages/glossary_page.py` | `_watch_glossary_file` içinde `_m2` hiç initialize edilmemiş | Her 2sn'de `NameError` → `except: pass` → **glossary dosya izleyicisi tamamen ölü** | `_m2 = 0.0` eklendi (girinti düzeltilerek) |
| 55 | `Sadece Çeviri/pages/translate.py` | `_lq` yalnızca `do_start` içinde tanımlıydı | `_proc_done_watcher` (SIRADAKI akışı + [RAPORLAR] kopyalama mesajları) `NameError` | `build_translate` kapsamına `_lq` eklendi |
| 56 | `fandom_glossary.py` (shim) | `_session_cache` export edilmiyordu | `_del_this`'te `AttributeError` → **try bloğunun tamamı** (disk cache temizliği dahil) ölü → silinen seri translator tarafından geri dirililiyordu | `from glossary.models import _session_cache` |

## HAR/Kayıt Analizi + FIX57–61 (Antigravity trafik kayıtları)

Google Drive klasöründeki **13 dosyanın tamamı satır satır tarandı** (1382 özet
kaydı + 1382 ham entry [part01–09] + 80 hata bölümü + E21 log + E21 .ass çıktısı).
Bulunan kusurlar ve düzeltmeler:

| # | Dosya | Kusur (kanıt) | Etki (öncesi) | Düzeltme |
|---|-------|---------------|---------------|----------|
| 57 | `media_id/quality.py` | **Media↔altyazı uyuşmazlığı**: 48 istekte Yu-Gi-Oh context + SAO (Kirito/Asuna) satırları; E21 çıktısında SAO sahneleri Yu-Gi-Oh terimleriyle kirlendi (18 SAO referansı, 0 Yu-Gi-Oh) | Yanlış bağlam → çeviri kalitesi bozuk + gereksiz 24.5KB terim | `_context_matches_subtitle`: altyazı özel isimleri meta ile kesişmiyorsa (meta characters doluysa) context `""` düşer — context'sizden kötü olmaz; sadece metin altyazı uzantılarında aktif |
| 58 | `termbase/manager.py` | Terim bloğu **24.583 B** (1373 terim, 87 istekte), `in≈9900` token, max içerik 34.7KB | Prompt şişkinliği + yanlış context'te tam terim dökümü | Kategori ≤12, toplam ≤50 terim, karakter ≤30 → **1.638 B** (−%93) |
| 59 | `prompt_template.json` + `subtitle_translator.py` fallback | SAO few-shot (Kirito/Asuna/AINCRAD) **1124/1366** istekte (Mushoku/Yu-Gi-Oh isteklerinde bile) | Yanlış eser çağrışımı | Örnekler nötrleştirildi (senpai/eğitim sahası) — SAO izi0 |
| 60 | `subtitle_translator.py` (parse) | Model `Translation>` alanına `N. ` numaralı başlık yazıyor (7 yanıt; E21 çıktısında5 satır: `1. Uzun uykundan uyandın mı?`) | Kullanıcıya görünür artefakt satırları | `_body` başında `\d{1,2}[.)] ` varsa ve kaynak satır numaralı başlıkla başlamıyorsa strip |
| 61 | `subtitle_translator.py` (batch + single-line) | **403 hammering**: 56×403 / 38 farklı hesap ("Verify your account"), her birinde aynı batch tekrar; batch 6×~16s, satır satır 3×/satır | Google TOS riski (ban), ~90sn kayıp/403 | 401/403'te `mark_as_exhausted` + **anında break** → satır-satır moda geç; her anahtar oturumda1 kez denenir |

### Kayıt analizi özet kanıtları
- HTTP: 1302×200 · **56×403** · 6×429 · 18×404 (16'sı GET / health-check, zararsız)
- Model haritası: hydrogen-medium502 · flash-lite717 (eski dönem) · hydrogen-high140
- Yanıt formatı: `thinking`+`content` (gateway wrapper) — echo1077/1302 normal (parser bunu bekliyor)
- UPSTREAM doğrulaması: gateway bizim prompt'a dokunmuyor — `<system-instruction role="developer">`
  ile sarıp kendi Antigravity persona'sını (132 B) ekliyor; **bizim system+user aynen gidiyor**
- Gateway tarafı (bizim kontrolümüz dışı, NOT): safetySettings OFF, thinkingLevel HIGH,
  429'da6 model rotasyonu (claude dahil), 112 hesaplık havuz
- **Google politikası önlemleri**: (1) ölü hesapla tekrar bombardim yok (FIX61),
  (2) prompt34.7KB → ~6–8KB (FIX57+58+59), (3) yanlış bağlam/terim sızıntısı yok (FIX57+58),
  (4) hatalı çıktı artefaktları temiz (FIX60)

## NiceGUI ↔ Kod Tabanı Senkron Denetimi — FIX62–68

Çift yönlü senkron taraması (prefs/config zincirleri, rota, başlat akışı, thread
desenleri, default tutarlılığı, gerçek render) + statik analiz (pyflakes) +
canlı sunucu testi. Bulunan kusurlar:

| # | Dosya | Kusur | Etki (öncesi) | Düzeltme |
|---|-------|-------|---------------|----------|
| 62 | `pages/theme.py` + `pages/settings.py` + `ng_styles.py` | **VFX sistemi tamamen kopuk**: `_vfx_toggle` theme'de import edilmemiş (NameError), fonksiyon gövdesi yarım (click/JS/prefs yok), 4 efektin JS kodu boş, CSS karşılıkları yok | Theme sayfası ✨GÖRSEL EFEKTLER kartı **çöküyordu**; 6 efekt hiç çalışmıyordu | Toggle tam gövde (prefs `vfx_*` + click + JS + ilk açılış), import,5 JS kodu, `no-*` CSS (aurora/scanline/glass/card3d/pageanim/neon) |
| 63 | `pages/datasources.py` | `_scripts_dir` 3 yerde tanımsız (NameError yutuluyor) | Wikidata cache durumu hep **"name '_scripts_dir' is not defined"** gösteriyor, asla yüklenmiyor | Modül seviyesinde repo kökü tanımı |
| 64 | `processor/pipeline/main.py` | `delay_sn` (CLI "Gecikme0-10sn") hiçbir yere bağlanmamış | Kullanıcı ayarlıyordu, **hiçbir şey değişmiyordu** (ölü ayar) | `prefs.delay_sn > 0` → `config['delay_between_calls']` köprüsü |
| 65 | `pages/api_keys.py` | `custom_api_keys_path` GUI'de ayarlanamıyordu (CLI-only) | Özel anahtar dosyası seçilemiyordu | Sayfaya "📁 Özel Anahtar Dosyası" alanı (kaydet/sıfırla/validasyon) |
| 66 | `translator_pkg/key_manager.py` | `KEYS_FILE = translator_pkg/api_keys.txt` — GUI (ng_config) ve manual_translator **repo köküne** yazıyor; `custom_api_keys_path` hiç okunmuyordu | GUI'de eklenen anahtarlar KeyManager'a **görünmeyebilir**; özel dosya seçimi etkisiz | `_USER_DATA_DIR` (NEXUS_USER_DIR/köy) + `_resolve_api_keys_file()` (custom path dahil), `load_keys` başında tazeleme; EXHAUSTED_FILE da köke hizalandı |
| 67 | `pages/accounts.py` + `pages/translate.py` | `asyncio.create_task` ile UI context korumasız (`Slot.get_stack` task-id bazlı) | **"The current slot cannot be determined"** → hesap listesi/ag-log task'i hiç koşamıyordu (`task exception never retrieved`) | NiceGUI resmi API: `background_tasks.create(..., context=_body/_acc_select)` |
| 68 | `manual_translator.py` | `batch_size` default tutarsızlığı: manual=**1**, ng/GUI=**10** | Dosyada anahtar yoksa GUI10 gösterirken çeviri **1 satır/batch** çalışıyordu | 3 noktada10'a hizalandı |

### Doğrulanan SAĞLIKLI senkronlar (kanıt)
- **prefs zinciri**: kod94 okuyucu ↔ GUI77 yazan —0 gerçek eksik (9 "eksik":
  worker-ilgisiz UI anahtarları + legacy fallback + sahte)
- **config zinciri**: `max_byte_batch`→`max_bytes_per_batch` köprüsü ✓,
  `few_shot_examples` bilinçli prompt_template ✓, `proxy` dış sistem dosyası ✓
- **Rota**: NAV menüsü ↔ `PAGE_BUILDERS` **11/11 birebir**
- **Başlat akışı**: GUI `save_prefs` → worker `load_prefs` (dosya üzerinden) ✓
- **Settings alanları**: font_size_mode/custom_font_size/max_line_length/api_url/
  delay/retries/batch/system_prompt → **hepsi bağlı** (`save_all` + anlık on_change)
- **Thread'ler**:5/5 `queue.put`/flag deseni (thread'den UI çağrısı **yok**)
- **Default tutarlılığı**: ng↔manual50 ortak anahtar, FIX68 sonrası **0 fark**
- **Render smoke**:11/11 sayfa gerçek NiceGUI `Client` context'inde hatasız ✓
- **Canlı sunucu**: `ng_app.py` → NiceGUI ready, ana sayfa HTTP200 (95KB) ✓
- **pyflakes**:0 gerçek undefined (kalanları star-import + `globals()` kopya
  deseni — freq_tools'ta tanımlı, doğrulandı)
- **Kod tekrarı**: `ass_tags_database.py` `\kt`/`\fsc` çift tanımı — değerler
  birebir aynı (zararsız, dokunulmadı)

## Doğrulama (hepsi yeşil)

- `compileall` → **0 hata**
- `pytest` → **23 passed + 3 subtests**
- Golden E2E (`tests/_run_golden.py`, FakeTranslator ile tam pipeline) → **4/4 dosya byte-identical**
- `translation_verifier` → **19/19 (%100)**
- `ass_content_classifier` → 34/34 · `ass_style_conventions` → 28/28
- `romaji.filter` → 31/31 · `romaji.detector` → 10/10 · `tr_lang_detector` → 15/15
- `lang_detector` → 12/12 · `ass_line_filter` → 12/12 · `ass_skip_learner` smoke ✓
- **FIX62–68 senkron**: VFX render smoke ✓ · `_scripts_dir` pyflakes temiz ·
  `delay_sn` köprüsü ✓ · `custom_api_keys_path` GUI+KeyManager ✓ ·
  FIX67 sonrası render11/11 + "never retrieved" uyarısı yok ·
  `batch_size` default ng=manual=10 ✓ · ng↔manual değer farkı0
- FIX57 senaryo testi → 5/5 (SAO+YGO=False, SAO+MT=False, MT+MT=True, boş karakter=True, video guard pasif)
- FIX58 → 24.583 B → 1.638 B · FIX59 → SAO izi0/12 · FIX60 simülasyonu → 5/5 · FIX61 simülasyonu → 403=1 deneme (eski6)
- `tag_library` smoke: draw/karaoke/outline/backend v2.4.1 ✓
- offline_db: `import offline_db` ✓, franchise dict dönüşleri ✓, `fetch_tmdb_cast` gerçek ✓
- shim'ler: `fandom_glossary._session_cache` aynı obje ✓, `offline_db_manager._DIR` ✓

## Kapsam — Bu Tur + Önceki Turlarda SATIR SATIR OKUNAN dosyalar

**Paketler (100%):** `ass_reader/`(3), `tag_library/`(3), `romaji/`(4), `termbase/`(3),
`glossary/`(11), `media_id/`(7), `offline_db/`(8), `detector/`(3), `utils_pkg/`(3),
`processor/`(10+pipeline/main), `Sadece Çeviri/` kök (ng_app, ng_config, ng_styles,
manual_translator, ng_pages_a/b) + `pages/` **(14/14)**.

**Kök dosyalar (tümü):** translation_report, ass_tags_database, ass_qa_checker,
subtitle_tracks, ass_tag_extractor, translation_verifier, subtitle_validator,
ass_skip_learner, ass_content_classifier, ass_style_conventions, ass_tag_reference,
glossary_prescanner, lang_registry, idiom_scanner, tr_lang_detector, lang_detector,
ass_line_filter, episode_context, notif_bus, subtitle_position_helpers,
ass_vendor_setup, _no_window, settings + tüm shim'ler
(subtitle_processor, fandom_glossary, media_identifier, content_detector, translator,
termbase_manager, utils, romaji_filter, romaji_detector, ass_tag_library,
ass_file_reader, offline_db_manager).

## Kasıtlı Olarak Dokunulmayanlar (gerekçeli)

1. **`subtitle_position_helpers.py` — dead code.** `validate_and_fix_position_tags` /
   `normalize_alignment_tags` hiçbir yerden çağrılmıyor (sadece `processor/imports.py`
   fallback'i bağlı). Pipeline'a eklemek çıktı değiştirir → golden kırabilir;
   `protect_positioning` zaten tag-koruma olarak çalışıyor. **Rapor edildi, bağlanmadı.**
2. **`theme.py` `url(????)`** — geçersiz CSS, sessizce yok sayılır; gerçek arka plan
   `/api/bgimage` üzerinden uygulanır. Windows path'leri CSS'e gömmekten daha güvenli.
3. **`glossary/titles.py` stub `_parse_fandom_id`** — orada ölü; gerçek impl
   `wiki_api`'de (FIX40 ile).
4. **`termbase/paths.py` duplicate `_load_keys`** — kozmetik.
5. **`translate.py` `creationflags=0x08000000` koşulsuz** — ürün Windows hedefli
   (`os.startfile`, CREATE_NO_WINDOW deseni her yerde); Linux'ta GUI zaten hedef değil.
6. **Boş LotR/Marvel key dosyaları** — GUI kaydetta yazar (tasarım gereği; FIX52 ile
   artık gerçekten yazıyor).
7. **FIX8** — hiç uygulanmadı (kayıtlı: kapsam dışı bırakılmıştı).

## Bilinen Sınırlar

- GUI'nin görsel/etkileşim doğrulaması tarayıcıda manuel yapılmalıdır (burada
  NiceGUI sayfaları çalıştırılıp compile+import seviyesinde doğrulandı).
- Antigravity proxy uçları (`localhost:8045`) bu ortamda yok — bağlantı testi
  "çalışmıyor" gösterir, beklenen.

---

## FIX69–FIX70 + beta.5 Birleştirme (2026-12-11)

| # | İş | Detay |
|---|---|---|
| FIX69 | nicegui sürüm hizalama | `requirements_full.txt` `<3.0` istiyor; ortam 4.1.0 ile testler (2.x yazımı) kırılıyordu → 2.24.2'ye çekildi. 201 pytest +70 unittest yeşile döndü. |
| FIX70 | `ng_app._notify` slot guard | NiceGUI 2.x background task'ta slot'suz `ui.notify` RuntimeError fırlatıyordu → guard ile atlanır, akış bozulmaz. |
| — | beta.5 tag'i main'e birleştirildi | 15 çakışma dosyası iki taraf korunarak çözüldü: Inno Setup kurulum hattı (`nexus.iss`, `build_installer`, `release_metadata`, `smoke_installer`), provider guard (`require_provider`/`inspect_response`/`ProviderHalt`), privacy katmanı (hesap/günlük gizleme), beta test paketi. |
| — | Prompt politikası hizası | `NEVER refuse`/refusal-bypass ve subtitle kontrol kodları prompt'lardan çıkarıldı (beta politikası, Google güvencesi); `{1}` parametrize dil + numbered-prefix korundu. |
| — | CI | `build-windows.yml` source-check `requirements-test.txt` kuruyor; `publish_release` input'u ile etiketli release. |
| — | Release | **v0.1.0-beta.6** (main `089c93a`) — `NEXUS-Setup-v0.1.0-beta.6.exe` + `.sha256`. |

**Doğrulama (main):** compileall ✓ · pytest **201 passed** (+62 subtest) · unittest **70 OK** ·
golden **4/4** · render smoke **12/12** · verify-notes ✓ · check_secrets **324 dosya** ✓ ·
validate_build_inputs ✓ · ng↔manual kritik default **0 fark**.

**Not:** `v0.1.0-beta.7` (02:37) başka bir oturumun logo hotfix'idir; main'e merge edilmemiş
(`64b0dbb` main'de değil) — beta.6 güncel işi taşır.
