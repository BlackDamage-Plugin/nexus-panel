# NEXUS_HANDOFF — Devir Teslim Paketi (Yeni Oturum İçin)

> **Ne bu klasör?** NEXUS PRO (Altyazı Çeviri Paneli) projesini GitHub'a taşıma ve
> gerçek Windows EXE'ye dönüştürme çalışmasının tüm araştırmalarını, envanterini ve
> planlarını içeren devir paketi. Yeni oturum buradan doğrudan devam edebilir.

---

> **Güncel repo notu (2026-12-08):** Kod ve küçük veriler connector ile bu çalışma ağacına alındı; henüz commit/push edilmedi. Envanterdeki 10 büyük runtime dosyası yerel PC’den hedef yollarına eklenmeyi bekliyor. `nexus/` dizini kullanan eski rehber örnekleri bu bağımsız repo için geçerli değil; yollar repo köküne göredir.
>
> Güvenlik için bu public kopyada Drive kök klasör bağlantısı/ID’si ve credential dosyalarının ID’leri çıkarıldı. Gerçek anahtar dosyaları indirilmedi; `translator_config.json` içindeki dolu credential alanları temizlendi. Drive’daki anahtarları yine de iptal edip yenileyin.


## 1. Durum özeti (2026-12-08 itibarıyla)

| Konu | Durum |
|---|---|
| Proje kaynak yeri | **Google Drive klasörü** (henüz GitHub'a YÜKLENMEDİ) |
| Drive kök klasör ID | **REDACTED in this public copy** (keep the ID in private connector context) |
| Drive bağlantısı | Intentionally omitted from public handoff files; use private Drive access |
| Hedef GitHub reposu | **`BlackDamage-Plugin/nexus-panel`** (public, kullanıcı tarafından oluşturuldu — 2026-12-08) |
| GitHub auth | Arena bağlantısı üzerinden; kimlik bilgileri bu dosyada tutulmaz |
| Araştırma | ✅ Tamamlandı (7 başlık — bkz. `ARAŞTIRMA_NOTLARI.md`) |
| Ana rehber | ✅ Hazır — `NEXUS_GITHUB_EXE_REHBERI.md` |
| Drive envanteri | ✅ Kararlar ve dosya yolları mevcut; secret dosya ID’leri public kopyada redakte edildi — bkz. `DRIVE_ENVANTER.md` |
| Drive'dan indirme | 🟡 Kod ve küçük dosyalar çalışma ağacına alındı; 10 büyük runtime dosyası bekleniyor |
| Kodun GitHub'a yüklenmesi | ❌ Henüz commit/push edilmedi |
| EXE derlemesi | ❌ YAPILMADI |

## 2. Dosyalar

| Dosya | İçerik |
|---|---|
| **`NEXUS_GITHUB_EXE_REHBERI.md`** | ANA REHBER: araştırma özeti, GitHub mimarisi, .gitignore, GitHub Actions YAML, PyInstaller spec taslağı, Inno Setup .iss, tuzak tablosu, DPAPI, yol haritası (Faz 0→4), kaynakça |
| **`DRIVE_ENVANTER.md`** | Drive klasörünün tam envanteri: her dosyanın ID'si, boyutu ve indirme/hariç/sır kararı — indirme sırasında doğrudan kullanılacak |
| **`ARAŞTIRMA_NOTLARI.md`** | 7 araştırma başlığının detaylı ham notları ve tüm kaynak linkleri |
| **`README.md`** | Bu dosya |

## 3. Sıradaki adımlar (güncel çalışma ağacı)

1. Kullanıcı kendi PC'sinden envanter Bölüm 1'deki **10 büyük runtime dosyasını** doğrudan belirtilen repo-kökü yollarına yükler; bu dosyalar bilerek Drive connector ile çekilmedi.
2. `python packaging/validate_build_inputs.py` ve `python packaging/check_secrets.py` ile preflight/secret kontrolleri yeniden çalıştırılır.
3. Testler ve CI çalıştırılır; Windows `dist/NEXUS/NEXUS.exe` portable onedir çıktısı oluşturulup temiz Windows makinesinde smoke test yapılır.
4. Build/runtime hataları giderilir. Installer, AppData veri göçü ve yayınlama adımları ancak portable EXE doğrulandıktan sonra ele alınır.

## 4. KRİTİK UYARILAR

1. 🔴 **Gerçek API anahtarları:** `api_keys.txt`, `tmdb_api_key.txt`, `exhausted_api_keys.txt` ve `keys_status.json` asla Git'e girmez. Bu dosyalar indirilmedi; placeholder-only `packaging/api_keys.example.txt` kullanılır. Drive'daki olası anahtarları iptal edip yenileyin.
2. 🔴 **Frozen subprocess uyumu:** UI worker çağrıları `ng_config.worker_command()` ve `ng_app.py --nexus-worker` dispatcher'ına geçirildi; testler geliştirme/frozen komutlarını doğruluyor. PyInstaller/Windows çalışma zamanı henüz doğrulanmadı.
3. 🔴 `multiprocessing.freeze_support()` main guard'ın ilk ifadesidir; yine de native Windows build'de doğrulanmalıdır.
4. 🟡 **10 büyük asset eksik:** `packaging/build_config.py` ve envanter Bölüm 1'de hedef yolları listelidir. Dosyalar gelmeden build preflight kasıtlı olarak başarısız olur.
5. 🟡 `offline_*` büyük dump'ları (~770 MB) envantere göre bilinçli biçimde hariçtir; eklenmemelidir.
6. 🟡 **Yerleşim:** `nexus-panel` bağımsız repo olduğu için proje dosyaları repo köküne aittir; eski `nexus/` önekli örnekler geçersizdir.

## 5. Proje künyesi (proje ne?)

**NEXUS PRO — AI Subtitle Engine v3.0**: Anime/dizi/film altyazılarını (.ass/.srt/.vtt +
video içi akış) OpenRouter/Gemini/DeepSeek/Claude/OpenAI uyumlu API'lerle Türkçe'ye çeviren
masaüstü panel.

- **UI:** NiceGUI + FastAPI + pywebview (native pencere) — `Sadece Çeviri/ng_app.py`
- **Çalıştırma:** `BASLAT_PANEL.bat` (konsollu) / `BASLAT_PANEL_GIZLI.vbs` (gizli)
- **Pipeline:** medya tespiti → sözlük/bağlam → ASS ön işleme (etiket koruma, karaoke,
  şarkı sözü) → dil/romaji eleme → batch AI çeviri + anahtar rotasyonu → QA/CPS doğrulama →
  HTML rapor
- **Paketler:** `processor/` (+`pipeline/main.py` 209 KB), `translator_pkg/`
  (`subtitle_translator.py` 121 KB, `key_manager.py`), `glossary/`, `termbase/`,
  `ass_reader/`, `tag_library/`, `detector/`, `romaji/`, `media_id/`, `offline_db/`,
  `utils_pkg/`, `_vendor/` (pysubs2, pyonfx, ass_tag_parser)
- **Bağımlılıklar:** `requirements_full.txt` (nicegui, pywebview, pysubs2, lingua,
  fugashi, pykakasi, tenacity, pybreaker, diskcache, wordfreq, rapidfuzz...)
- **Önceki deneme:** `Sadece Çeviri/build_manual.spec` mevcut (eski PyInstaller denemesi —
  başlangıç noktası olabilir ama doğrulanmamış)
