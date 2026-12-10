# NEXUS PRO — GitHub'a Taşınma & Gerçek Windows EXE'ye Dönüşüm Rehberi
### (Kapsamlı teknik araştırma · mimari yol haritası · CI/CD planı · paketleme stratejisi)

> **Kapsam:** Bu belge, Drive'daki "Altyazı Çeviri Paneli (NEXUS PRO — AI Subtitle Engine v3.0)"
> projesini düzenli bir GitHub projesine dönüştürmek ve son kullanıcıya tek tıkla kurulan
> gerçek bir Windows masaüstü uygulaması (`.exe` + kurulum paketi) sunmak için hazırlanmış,
> adım adım uygulanabilir bir yol haritasıdır.
>
> **Dayandığı veriler:** Drive klasörünün tam envanteri (75 doğrudan öğe + tüm alt klasörler),
> `PROJE_YAPISI.md`, `requirements_full.txt`, paket/modül dosya listeleri ve 2026 güncel
> araç-dokümantasyon araştırması (kaynaklar bölümde listelenmiştir).

---

## Hızlı Karar Özeti (Önerilen Kararlar — TL;DR)

| # | Karar | Öneri | Gerekçe |
|---|-------|-------|---------|
| 1 | Paketleme aracı | **PyInstaller — `--onefile` DEĞİL, `onedir`** (nicegui-pack prensipleriyle) | NiceGUI'nin resmî yolu; en geniş uyum ekosistemi; hızlı iterasyon [2](https://nicegui.io/documentation/section_configuration_deployment) |
| 2 | Installer | **Inno Setup** | Daha yumuşak öğrenme eğrisi, sihirbaz + Pascal script, rollback, LZMA sıkıştırma, CI'da deterministik build [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html) |
| 3 | CI/CD | **GitHub Actions · `windows-latest` · tag → Release** | Kurumunuzda zaten çalışan referans var: `mpv-trsub/.github/workflows/build-installer.yml` |
| 4 | GitHub evi | **`BlackDamage-Plugin/nexus-panel` bağımsız hedef reposu; proje dosyaları repo kökünde** | Eski `nexus/` alt klasör önerisi geçersizdir |
| 5 | Sırlar | `api_keys.txt` (7 KB gerçek anahtar!) **asla git'e girmez**; `.example` şablonu + Faz 3'te **DPAPI** kasası | Düz metin anahtar sızıntısı = en acil risk |
| 6 | Büyük veriler | `phrases.json` (26 MB) + 2 `.pkl` (≈17 MB) Faz 1'de normal commit (GitHub limiti 100 MB/dosya); sonra LFS/Release-asset'e taşıma opsiyonu | Sıfır hareketli parça = ilk günde çalışan sistem |
| 7 | Alt süreç (.py) çağrısı | `subprocess` → **aynı process'te import** veya **tek-EXE argv dispatch** (`freeze_support` + `--worker` bayrağı) | Frozen ortamda `sys.executable script.py` ÇALIŞMAZ |
| 8 | Veri dizini | `%APPDATA%\NexusAI\` + **Portable mod** (yanına `portable.txt`) | Program Files yazma izni hatasına takılmamak için |
| 9 | Kod imzalama | Faz 1-2'de imzasız + "More info → Run anyway" talimatı; **Faz 3'te OV/EV sertifika** | İmzasız EXE SmartScreen uyarısı verir; sertifika maliyetli |
| 10 | Nuitka'ya geçiş | **Faz 4'te değerlendir**; Faz 1-2'de PyInstaller | Nuitka AV false-positive'i düşürür ama build 5-15 dk, C derleyici gerektirir [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives) |

---

## ARAŞTIRMA ÖZETİ (ne soruldu, ne bulundu)

1. **NiceGUI + pywebview paketleme:** NiceGUI'nin **resmî** paketleme aracı `nicegui-pack`
   (PyInstaller tabanlıdır). Doküman açıkça şunları şart koşar: `ui.run(reload=False)`,
   kök sayfa fonksiyonu, `multiprocessing.freeze_support()` main guard'ın **ilk** ifadesi,
   `app.native.window_args` ayarlarının main guard **dışında** tanımlanması ve
   `--windowed`'ın yalnız `native=True` ile kullanılması [2](https://nicegui.io/documentation/section_configuration_deployment).
   Ayrıca `--onefile` her açılışta dosyaları açtığı için **yavaş başlatır**; resmî öneri
   onedir çıkarıp kendiniz arşivlemektir [2](https://nicegui.io/documentation/section_configuration_deployment).
   Paketlenmiş native modda `__spec__` kaynaklı pencere-argümanı kaybı bilinen bir sorundur
   ve çözümü tartışmada belgelenmiştir [1](https://github.com/zauberzeug/nicegui/discussions/1714).
   Boş ekran / statik dosya sorunları ve `--add-data` ile nicegui statik dosyalarının
   zorunluluğu bilinen issue'lar arasında [4](https://github.com/zauberzeug/nicegui/issues/2550)
   [3](https://github.com/zauberzeug/nicegui/issues/1328).
2. **PyInstaller vs Nuitka vs cx_Freeze:** PyInstaller = paketleyici (CPython + .pyc bundle,
   soğuk açılış yavaş, geniş uyum, hızlı build); Nuitka = derleyici (Python→C→native, hızlı
   açılış, +%10-40 CPU performansı, kaynak kod koruması güçlü, build 5-15 dk, C derleyici
   gerekir) [1](https://blog.thoughtparameters.com/post/nuitka_vs_pyinstaller_python_packaging/)
   [5](https://pydevtools.com/handbook/reference/nuitka/). Nuitka onefile ürünlerde AV
   false-positive oranını belirgin düşürür; UPX kullanılmamalı [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives).
   Üç aracın da ortak derdi: **imzasız çıktı = SmartScreen/AV uyarısı**; bunun çözümü kod
   imzalama, paketleme aracının değil [3](https://pydevtools.com/handbook/explanation/how-do-i-ship-a-python-application-to-end-users/).
3. **GitHub Actions ile EXE:** Standart kalıp: `windows-latest` → `actions/checkout` →
   `actions/setup-python` (pip cache'li) → `pip install -r requirements.txt pyinstaller` →
   `pyinstaller spec` → `actions/upload-artifact` → tag'de release [1](https://ragug.medium.com/ci-cd-pipeline-for-pyinstaller-on-github-actions-for-windows-7f8274349278)
   [5](https://github.com/Jingr33/BLOBS_project/issues/19). Manuel tetikleme
   (`workflow_dispatch`) + PR-merge tetikliyor bir yapı kurulabilir.
4. **Frozen ortamda subprocess:** Frozen uygulamada `sys.executable` artık `python.exe`
   değildir; **herhangi bir `.py` dosyasını çalıştıramaz**. Doğru çözümler:
   (a) `multiprocessing` + `freeze_support()` ile import edilebilir worker fonksiyonları,
   (b) tek-EXE argv dispatch (girdi algılama + akış ayırma), (c) bağımsız instance için
   `PYINSTALLER_RESET_ENVIRONMENT=1` [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html)
   [3](https://stackoverflow.com/questions/79671773/subprocess-fails-in-pyinstaller-package)
   [5](https://github.com/orgs/pyinstaller/discussions/9095). `freeze_support()` çağrılmazsa
   **sonsuz spawn döngüsü** olur [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
5. **Gizli import & veri dosyaları:** Dinamik import (`importlib`, `__import__`, `exec`)
   PyInstaller statik analizinden kaçar; çözüm `hiddenimports` + `collect_data_files` +
   `--additional-hooks-dir` + `warn-*.txt`/`--debug=imports` raporlarını inceleme
   [4](https://www.pythontutorials.net/blog/how-to-add-dynamic-python-modules-to-pyinstaller-specs/)
   [2](https://pyinstaller.org/en/stable/hooks.html).
6. **API anahtarı güvenliği:** Windows'ta standart cevap **DPAPI** (`CryptProtectData`,
   CurrentUser kapsamı): anahtar OS tarafından yönetilir, dosya çalınsa bile başka
   makinede açılmaz; `dpapi:v1:` öneki ile şifreli/aynı düzeyde ayrım + atomik yazma +
   ilk açılışta plaintext→şifreli göç uygulanabilir [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912)
   [2](https://comcomponent.com/en/blog/2026/03/16/000-windows-app-secret-storage-best-practices-dpapi/).
   Alternatif: `keyring` (OS kimlik kasası) [5](https://blog.gitguardian.com/how-to-handle-secrets-in-python/).
   Unutulmamalı: DPAPI aynı kullanıcı düzeyindeki kötü amaçlı kodu durdurmaz; log
   kırmızılaştırma da şarttır [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).
7. **Installer seçimi:** Inno Setup → klasik sihirbaz, erişilebilir Pascal script, rollback,
   LZMA, WinGet tarafından tanınan `/VERYSILENT`; NSIS → daha küçük/low-level, makro
   karmaşası riski [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html)
   [3](https://www.advancedinstaller.com/choosing-the-right-windows-packaging-tool-as-developer.html).
   İkisi de yalnız `.exe` üretir (MSI gerekiyorsa WiX) [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html).

---

## 1. PROJE YENİDEN YAPILANDIRMA & GITHUB MİMARİSİ

### 1.1 Temel ilke: import yollarını bozma, proje kökünü koru

`BlackDamage-Plugin/nexus-panel` NEXUS PRO için ayrı ve bağımsız hedeftir. Uygulama
kodunu ve yapılandırmasını doğrudan repo köküne yerleştirin; **`nexus/` isimli ek bir
alt klasör oluşturmayın**. Var olan import yollarını koruyun:

```
nexus-panel/                         ← repo ve proje kökü (aynı dizin)
├── .github/workflows/build-windows.yml
├── README.md
├── PROJE_YAPISI.md
├── requirements_full.txt
├── Sadece Çeviri/                   ← UI ve CLI worker'ları
│   ├── ng_app.py, ng_config.py, ng_styles.py, ng_sounds.js
│   ├── pages/                        ← NiceGUI sayfaları
│   └── manual_translator.py
├── processor/ (+ pipeline/)
├── translator_pkg/  glossary/  termbase/
├── ass_reader/  tag_library/  detector/  romaji/
├── media_id/  offline_db/  utils_pkg/  _vendor/
├── data/  fonts/  assets/
├── packaging/                       ← PyInstaller spec ve build kontrolleri
└── tests/
```

Komutlarda `nexus/` öneki kullanmayın: örneğin entry point `Sadece Çeviri/ng_app.py`,
PyInstaller spec `packaging/nexus.spec`, gereksinimler `requirements_full.txt` olur.

### 1.2 `.gitignore` tasarımı (tam — kopyala-yapıştır)

```gitignore
# ═══════════ SIRLAR — asla commit edilmez ═══════════
api_keys.txt
exhausted_api_keys.txt
**/keys_status.json
.env
*.pem
*.key

# ═══════════ Kullanıcı verileri & önbellekler (yeniden üretilir) ═══════════
user_preferences.json
episode_context.json
anime_context_cache.json
anime_translations_cache.json
prescanner_cache.json
song_lyrics_cache.json
**/_last_run_stats.json
**/cache.db
reports/
**/reports/
Sadece Çeviri/Çevrilecekler/
Sadece Çeviri/Çevrilenler/
trsub.log
*.log

# ═══════════ Derleme artıkları ═══════════
__pycache__/
*.pyc
*.pyo
build/
dist/
*.egg-info/
.venv/
venv/

# ═══════════ IDE / OS ═══════════
.vscode/
.idea/
.DS_Store
Thumbs.db
```

**Notlar:**
- `series_glossary.json`, `translator_config.json`, `prompt_template.json` **takip edilir**
  (küçük, varsayılan/ayar dosyası). Kullanıcıya özgü büyüyenler (`user_preferences.json`,
  `episode_context.json`) takip edilmez.
- `phrases.json`, `tr_wordset_clean.pkl`, `romaji_kanwa_set.pkl` bu listede **yok** —
  bilinçli olarak repo'ya giriyorlar (Bölüm 1.3).
- Drive'daki **offline büyük dump'lar (~770 MB: `offline_manami.json`, `offline_imdb_*.json`,
  `offline_tmdb_*.json`) zaten hariç** — öyle bırakın; uygulama onlarsız çevrimiçi API'lerle
  çalışır (`PROJE_YAPISI.md`).

### 1.3 Büyük veri stratejisi

| Dosya | Boyut | Karar | Alternatif (ileri tarih) |
|---|---|---|---|
| `phrases.json` | 26 MB | **Repo'ya commit** (100 MB limitinin altında) | Git LFS veya Release asset (`gh release upload`) |
| `tr_wordset_clean.pkl` | 8.2 MB | **Commit** | Aynı |
| `romaji_kanwa_set.pkl` | 8.6 MB | **Commit** | Aynı |
| `data/*.bin`, `*.gz` (frekans/romaji) | ≈4.5 MB | **Commit** (dil tespiti için gerekli model verisi) | — |
| `anime_translations_cache.json` | 4.3 MB | **gitignore** (önbellek) | — |
| `song_lyrics_cache.json` (kök) | 2.1 MB | **gitignore** | — |
| `tr_words_wiktionary.txt` | 0.7 MB | Commit | — |
| offline dump'ları | ~770 MB | **Asla git'e** | Release asset (opsiyonel, çevrimdışı mod için) |
| `_vendor/` (pysubs2, pyonfx, ass_tag_parser) | ? | Commit (Faz 0'da yamalı olup olmadığı denetlenir) | pip sürümlerine geçiş (Faz 4) |

**Faz 1 kararı: normal commit.** Hareketli parça yok, fresh clone anında çalışır, CI özel
işişi gerektirmez. İleride LFS'e taşıma:

```bash
git lfs install
git lfs track "phrases.json" "*.pkl"
git add .gitattributes
# 43 MB geçmiş — istenirse BFG/filter-repo ile temizlenir
```

### 1.4 GitHub Actions: source checks + Windows portable build

Aktif workflow dosyası `.github/workflows/build-windows.yml`'dir (repo kökünden
çalışır). `source-check` Python kaynaklarını derler, worker/build sözleşme testlerini
çalıştırır, gerekli runtime asset'lerini doğrular ve secret taraması yapar. Ardından
`build-windows` Windows runner'ında `requirements_full.txt` kurup PyInstaller onedir
paketi üretir ve NEXUS dizinini + portable ZIP'i artifact olarak yükler.

Workflow `main` push/PR'ları, tüm branch push'larını ve `workflow_dispatch` çağrısını
kabul eder. Installer, GitHub Release ve imzalama henüz bu ilk portable-build kapsamına
dahil değildir. `packaging/build_config.py`'deki büyük varlıklar yüklenmeden preflight
bilerek başarısız olur; bu koşulu gizleyip CI'ı yeşil göstermeyin.

### 1.5 Sırların temizlenmesi (ACİL — Faz 0, ilk adım)

- Drive'da `api_keys.txt` (≈7 KB) **gerçek API anahtarları içeriyor** ve klasör bağlantısı
  paylaşıma açık. Git'e **asla** koymayın; yerine `packaging/api_keys.example.txt` koyun:

  ```
  # Her satır: SAĞLAYICI=anahtar
  # openrouter=sk-or-...
  # gemini=AIza...
  ```

- **Anahtarları yeniden üretin (rotation):** Drive bağlantısını sizden başkası görmüşse
  (ve görmüş olabilir), tüm sağlayıcı panellerinden anahtarları iptal edip yenisini alın.
  Bu, bu belgedeki **en yüksek öncelikli güvenlik maddesidir**.
- Uygulama içi akış Faz 3'te DPAPI'ye taşınana dek: anahtarlar yalnızca kullanıcı makinesinde,
  `api_keys.txt` gitignore'da kalsın (Bölüm 3.1).
- `tmdb_api_key.txt` (33 B) da aynı kurala tabidir → example'a çevirin.

### 1.6 Repo ayrımı

Bu kısım tarihsel olarak `mpv-trsub` içinde bir `nexus/` alt klasörü planlandığı için
bulunuyordu. NEXUS PRO artık `BlackDamage-Plugin/nexus-panel` adlı bağımsız hedef repo
olduğundan subtree split veya başka bir repo taşıma adımı yoktur. Tüm komut ve yollar
mevcut repo köküne göredir.

---

## 2. GERÇEK PC UYGULAMASINA (.EXE / INSTALLER) DÖNÜŞÜM STRATEJİSİ

### 2.1 Araç karşılaştırması ve karar

| Kriter | **PyInstaller (onedir)** ✅ | Nuitka | cx_Freeze | Tauri/Electron + Python sidecar |
|---|---|---|---|---|
| Mekanizma | CPython + .pyc bundle | Python→C→native derleme | CPython bundle | Web UI + ayrı Python süreci |
| NiceGUI uyumu | **Resmî destek (`nicegui-pack`)** | Uyumlu ama plugin/bayrak gerekir | Kötü belgelenmiş | UI'ı yeniden yazım gerektirir |
| Soğuk açılış | Yavaş (onefile) / iyi (onedir) | Hızlı | Orta | Hızlı |
| Build süresi | Saniyeler–1–2 dk | 5–15 dk + C derleyici | Orta | Node toolchain |
| Kaynak kod koruması | Zayıf (.pyc decompile) | Güçlü | Zayıf | JS bundle (orta) |
| AV false-positive | Orta (onedir daha iyi) | **Daha düşük** | Orta | Düşük |
| Gizli import riski | Hook ekosistemi geniş | Plugin gerekir | Dar | — |
| **Bizim kararımız** | **Faz 1-2: EVET** | Faz 4'te değerlendir | Hayır | Hayır (yeniden yazım) |

**Sonuç:** NiceGUI'nin resmî yolu PyInstaller'dır; projeniz dinamik import ve veri dosyası
bakımından zengindir → PyInstaller `onedir` en düşük riskli, en hızlı yoldur. Nuitka, özellikle
AV false-positive'i sorun olursa veya kaynak kod koruması istenirse Faz 4'te ikinci bir
`nexus-nuitka.spec` ile denenir [1](https://blog.thoughtparameters.com/post/nuitka_vs_pyinstaller_python_packaging/).

### 2.2 nicegui-pack / PyInstaller — resmî gereksinimler (ng_app.py uyumu)

`Sadece Çeviri/ng_app.py` içinde şu düzenlemeler **zorunlu**dur [2](https://nicegui.io/documentation/section_configuration_deployment):

```python
# ng_app.py — EN ÜST (import bloğundan hemen sonra)
import multiprocessing
# ... diğer importlar ...

# app.native ayarları main guard DIŞINDA (pencere süreci onları oradan alır)
from nicegui import app, ui
app.native.window_args['width'] = 1280
app.native.window_args['height'] = 860
# __spec__ tuzağı (paketlenmiş native mod): discussion #1714
_main = sys.modules['__main__']
if hasattr(_main, '__spec__') and _main.__spec__ and \
   _main.__spec__.origin != getattr(_main, '__file__', None):
    _main.__spec__ = None

def root_page():            # ui.run'a kök sayfa ver
    ...

if __name__ == '__main__':
    multiprocessing.freeze_support()   # İLK ifade — yoksa sonsuz spawn döngüsü
    ui.run(native=True, reload=False, root=root_page)   # reload=False ZORUNLU
```

Kurallar:
1. **`reload=False`** — hot-reload frozen ortamda çöker.
2. **`freeze_support()`** main guard'ın ilk satırı — PyInstaller'ın override'ı worker
   süreçlerini yakalar; çağrılmazsa uygulama kendini sonsuz kopyalar [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
3. **`app.native.*` main guard dışı** — native pencere ayrı süreçte doğar, oradan okunur [2](https://nicegui.io/documentation/section_configuration_deployment).
4. **`--windowed` yalnız `native=True` ile** — konsolsuz modda çıkış yalnız pencere
   kapanışıyla olur [2](https://nicegui.io/documentation/section_configuration_deployment).
5. Statik dosyalar: `collect_data_files('nicegui')` şart — yoksa **boş ekran** [4](https://github.com/zauberzeug/nicegui/issues/2550).

### 2.3 Kritik paketleme tuzakları tablosu (projenize özel)

| # | Tuzak | Belirti | Çözüm |
|---|---|---|---|
| T1 | `freeze_support()` eksik | Sonsuz process döngüsü | `if __name__ == '__main__': freeze_support()` ilk satır |
| T2 | nicegui statik dosyaları | **Beyaz/boş pencere** | spec'te `collect_data_files('nicegui')` [4](https://github.com/zauberzeug/nicegui/issues/2550) |
| T3 | `window_args`/`__spec__` | Paketlenince pencere ayarları uygulanmaz | Bölüm 2.2 kodu [1](https://github.com/zauberzeug/nicegui/discussions/1714) |
| T4 | **`subprocess [sys.executable, "x.py"]`** | Worker hiç çalışmaz / exit code 0 sessizlik | Bölüm 2.4 — en kritik madde |
| T5 | `lingua-language-detector` modelleri | `ModuleNotFoundError`/çökme runtime'da | `collect_data_files('lingua')` + `collect_submodules('lingua')` |
| T6 | `fugashi` + unidic-lite sözlük | Japonca tespit çalışmaz | `collect_data_files('unidic_lite')` + `collect_data_files('fugashi')` |
| T7 | `_vendor/` sys.path manipülasyonu | Frozen'da import bulunamaz | Faz 0'da denetim: yamalıysa `pathex` ile kök ekleyin; değilse pip sürümlerine geçin |
| T8 | `pywebview` gereksiz paketleme | EXE 80-90 MB'a şişer | Temiz venv'de yalnız gerekli paketler; PyQt vb. hariç [5](https://github.com/r0x0r/pywebview/issues/353) |
| T9 | `--onefile` yavaş açılış | Her açılışta 3-10 sn açılama | **onedir** + installer/zip [2](https://nicegui.io/documentation/section_configuration_deployment) |
| T10 | Program Files'a yazma | `PermissionError` (api_keys, reports, cache) | Bölüm 2.5 %APPDATA% + portable |
| T11 | `typing` paketi (eski backport) | PyInstaller build hatası | `pip uninstall typing` |
| T12 | Dinamik import (sayfa yükleme, plugin tarzı) | Runtime `ModuleNotFoundError` | `warn-*.txt` + `--debug=imports`; `collect_submodules()` veya hook |
| T13 | ffmpeg/ffprobe yok | Video içinden altyazı çıkarma çalışmaz | Bölüm 2.6 |
| T14 | WebView2 eksik | Pencere açılmaz (nadir) | İlk açılışta kontrol + Microsoft Evergreen bootstrapper indirme |

### 2.4 Subprocess `.py` sorunu — 3 çözüm (projenizdeki çağrılar için)

Projeniz `ng_app.py` → `manual_translator.py`, `ass_qa_checker.py`, `fandom_glossary.py`
gibi `.py` dosyalarını **alt süreç** olarak çağırıyor. Frozen EXE'de `sys.executable`
artık `python.exe` olmadığı için bu çağrılar **sessizce başarısız olur** [5](https://github.com/orgs/pyinstaller/discussions/9095).

**Çözüm A — Aynı süreçte import (önerilen, en az risk):**

```python
# ESKİ
cmd = [sys.executable, str(base / "Sadece Çeviri" / "manual_translator.py"), *args]
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True)

# YENİ — modül import edilebilir hale getirilir (main() korumalı)
import importlib
mt = importlib.import_module("manual_translator")   # ya da paket içi göreli import
# arayüzü kilitlememek için thread veya nicegui.run.io_bound():
from nicegui import run
await run.io_bound(mt.run_translation, args)        # UI donmaz, süreç aynı
```

> `manual_translator.py`'de `if __name__ == "__main__":` bloğu korunur; test/CLI için
> ayrıca çalıştırılabilir. Log akışı için mevcut `notif_bus`/queue mekanizması kullanılır.

**Çözüm B — Tek-EXE argv dispatch (ayrı worker süreci şartsa):**

```python
# ng_app.py — dosyanın ÇOK BAŞINA
import sys
if len(sys.argv) > 1 and sys.argv[1] == "--nexus-worker":
    # worker akışı: UI asla yüklenmez
    mode, rest = sys.argv[2], sys.argv[3:]
    if mode == "manual":
        from manual_translator import main as worker_main
        raise SystemExit(worker_main(rest))
    if mode == "qa":
        from ass_qa_checker import main as worker_main
        raise SystemExit(worker_main(rest))
    if mode == "fandom":
        from fandom_glossary import main as worker_main
        raise SystemExit(worker_main(rest))
    raise SystemExit(2)

# ... normal UI akışı ...

if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()   # ilk ifade
    ui.run(native=True, reload=False, root=root_page)
```

Çağıran taraf (frozen tespiti ile):

```python
def launch_worker(mode: str, args: list[str]) -> subprocess.Popen:
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, "--nexus-worker", mode, *args]
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}  # bağımsız instance
    else:
        cmd = [sys.executable, str(SCRIPT_ROOT / f"{mode_script}.py"), *args]
        env = None
    return subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
```

**Çözüm C — `multiprocessing` worker'ları:** Havuz/tabandan süreç gerekiyorsa fonksiyonlar
**modül düzeyinde** olmalı (iç içe fonksiyon çalışmaz), `freeze_support()` şart [3](https://stackoverflow.com/questions/79671773/subprocess-fails-in-pyinstaller-package).

> **Karar kuralı:** Ayrı süreç gerçekten gerekiyorsa (uzun çeviri job'larının UI'ı
> kilitlememesi) **B**; sonuçlar bellek üzerinden zaten geçiyorsa **A**.

### 2.5 %APPDATA% + Portable mimarisi (T10)

```python
# utils_pkg/appdirs.py  (yeni modül)
import os, sys, tempfile
from pathlib import Path

APP_NAME = "NexusAI"

def is_portable() -> bool:
    if os.environ.get("NEXUS_PORTABLE"):
        return True
    if getattr(sys, "frozen", False):
        return (Path(sys.executable).parent / "portable.txt").exists()
    return False

def user_data_dir() -> Path:
    if is_portable():
        base = Path(sys.executable).parent / "userdata"
    else:
        base = Path(os.environ.get("APPDATA", Path.home())) / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base

def cache_dir() -> Path:      # cache.db, önbellekler
    if is_portable():
        d = Path(sys.executable).parent / "userdata" / "cache"
    else:
        d = Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_NAME / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d

def reports_dir() -> Path:
    d = user_data_dir() / "reports"
    d.mkdir(parents=True, exist_ok=True)
    return d
```

Kural: **kurulum klasörüne (Program Files) hiçbir zaman yazma**. İlk açılışta, mevcut kök
kullanıcı dosyaları (`api_keys.txt`, `user_preferences.json`, `series_glossary.json`,
`cache.db`, `reports/`) otomatik olarak `user_data_dir()`'e **taşınır/göç ettirilir**
(eski konum okunur → yeni konuma atomik yazım → eski dosyaya `.migrated` uzantısı).
Portable mod: EXE'nin yanına `portable.txt` koyan kullanıcı tüm veriyi yanında taşır.

### 2.6 ffmpeg / ffprobe stratejisi

| Seçenç | Artı | Eksi | Karar |
|---|---|---|---|
| (a) Bundle'a gömme | Sıfır kurulum | +80 MB; ffmpeg **GPL** → lisans etkileşimi | Hayır (Faz 1-2) |
| **(b) İlk açılışta indir + önbelleğe alma** | Hafif kurulum, güncel | İlk çalıştırma çevrimiçi olmalı | **EVET** |
| (c) Kullanıcının PATH'i | Sıfır iş | "ffmpeg bulunamadı" destek yükü | Yedek |

Uygulama: `user_data_dir()/bin/` altında `ffmpeg.exe`/`ffprobe.exe` aranır → yoksa panelde
"Video içinden altyazı çıkarma için ffmpeg indir" butonu (gyan.dev builds zip, MIT/GPL
seçenekli) veya sessiz otomatik indirme; sistem PATH'inde varsa oradan kullan. İndirme
URL'sini `translator_config.json`'a sabitleyin, hash doğrulaması yapın.

### 2.7 Installer: Inno Setup `.iss` taslağı

```ini
; packaging/nexus.iss
#define MyAppName "NEXUS PRO"
#define MyAppVersion "3.0.0"
#define MyAppPublisher "BlackDamage-Plugin"
#define MyAppExeName "NEXUS.exe"

[Setup]
AppId={{7F21F5CA-0000-4000-8000-NEXUSPRO0001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\NEXUS
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest          ; Program Files yerine kullanıcı kurulumu da desteklenir
OutputBaseFilename=NEXUS-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\NEXUS.exe
CloseApplications=yes

[Languages]
Name: "turkish"; MessagesFile: "compiler:Languages\Turkish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Masaüstü kısayolu"; GroupDescription: "Ek görevler:"

[Files]
Source: "..\dist\NEXUS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} başlat"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Portable/veri bilinçli olarak silinmez — kullanıcı isterse "Tüm verileri sil" checkbox'ı (Faz 3)
Type: files; Name: "{app}\NEXUS.exe"
```

CI'da `iscc nexus\packaging\nexus.iss` (windows-latest'da Inno Setup hazır gelir; gelmezse
`choco install innosetup -y`). NSIS'e sadık kalmak isterseniz mevcut
`installer/mpv-trsub.nsi` kalıbınızı kopyalayıp uyarlayabilirsiniz — mimari aynı kalır.

**Dağıtım iki katmanlı olsun:**
1. `NEXUS-Setup-x.y.z.exe` — normal kullanıcı için (kısayol, grup, kaldırma).
2. `NEXUS-Portable.zip` — taşınabilir (`portable.txt` hazır içinde) — power user / taşınabilir kurulum.

### 2.8 SmartScreen / Antivirüs gerçekleri ve kod imzalama

- İmzasız EXE'de Windows SmartScreen "Windows PC'nizi koruyor" uyarısı çıkar; kullanıcı
  **More info → Run anyway** demek zorunda. Bu, imzasız yazılımın normal davranışıdır.
- Gerçek çözüm **kod imzalama**dır (OV/EV sertifika; yıllık ≈$70-400, CI'da `signtool` +
  sertifika GitHub Secret'ı ile). EV, SmartScreen itibarını en hızlı toparlar.
- PyInstaller `onedir` + UPX **kapalı** tutulması false-positive riskini düşürür; Nuitka'ya
  geçiş Faz 4 opsiyonudur [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives).
- İlk 1-2 faz: README'de Türkçe "İlk çalıştırmada SmartScreen → Diğer bilgiler → Yine de
  çalıştır" talimatı; release notlarına ekle.

---

## 3. GÜVENLİK, PERFORMANS & ÜRÜNLEŞTİRME İYİLEŞTİRMELERİ

### 3.1 API anahtarları: DPAPI kasası (Faz 3)

**Hedef:** `api_keys.txt` düz metin yerine, yalnız aynı Windows kullanıcısının açabildiği
şifreli depo. Önerilen şema (bağımsız uygulamaların ortak deseni) [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912):

```python
# utils_pkg/secret_store.py
import base64, ctypes, json, os, sys
from pathlib import Path

PREFIX = "dpapi:v1:"

def _win_protect(data: bytes) -> bytes:
    # CryptProtectData — Windows API, bağımlılık yok (ctypes)
    ...

def _win_unprotect(blob: bytes) -> bytes:
    # CryptUnprotectData — başarısızlıkta sessizce boş DÖNME; istisna fırlat
    ...

def protect(value: str) -> str:
    if value.startswith(PREFIX):
        return value
    return PREFIX + base64.b64encode(_win_protect(value.encode())).decode()

def unprotect(value: str) -> str:
    if not value or not value.startswith(PREFIX):
        return value                      # plaintext (göç öncesi) — ayrıca işaretle
    return _win_unprotect(base64.b64decode(value[len(PREFIX):])).decode()
```

Kurallar:
- **CurrentUser** kapsamı: dosya tek başına çalınsa bile başka makinede açılmaz; makine
  taşınabilirliği pazarlığı (yeniden giriş gerektirir) [2](https://comcomponent.com/en/blog/2026/03/16/000-windows-app-secret-storage-best-practices-dpapi/).
- **İlk açılışta göç:** plaintext satırlar okunur → korunur → atomik yazım
  (`tmp` + `os.replace`) [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).
- **DPAPI çözülemiyorsa** (yedek/PC değişimi): anahtar boş muamelesi görür, dosya **geri
  yazılmaz** (ciphertext korunur), kullanıcıya "anahtarları yeniden girin" bildirimi [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).
- Alternatif: `keyring` (Windows Credential Locker) — daha basit API, ama çoklu anahtar
  rotasyonu + durum takibi (`keys_status.json`) olan yapınızda DPAPI'li JSON daha uygun [5](https://blog.gitguardian.com/how-to-handle-secrets-in-python/).
- **Log kırmızılaştırma:** tenacity/retry loglarına, hata traceback'lerine ve raporlara
  anahtar asla sızmaz — aynı "hassas anahtar listesi" hem şifreleme hem log maskesini
  sürer [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).

### 3.2 Başlangıç hızı (büyük dosyalar)

| Dosya | Sorun | Çözüm |
|---|---|---|
| `phrases.json` (26 MB) | Açılışta tam yükleme → saniyeler | Lazy-load: ilk `idiom_scanner` çağrısında; veya **SQLite'a** çevir (`idioms(key PRIMARY KEY, value)`), tek sorgu |
| `tr_wordset_clean.pkl` (8.2 MB) | `pickle.load` yavaş | Lazy-load + bellekte tek kopya (module-level cache); Faz 4'te `.npz`/SQLite |
| `romaji_kanwa_set.pkl` (8.6 MB) | Aynı | Aynı |
| `lingua` modelleri | İlk tespit yavaş | Modelleri süreç başında değil, ilk kullanımda init et |
| `data/*.bin` frekanslar | — | Zaten iyi (binary) |

Ölçüm hedefi: **panel ilk pencere ≤ 3 sn** (soğuk açılış, onedir). `about.py`'ye açılış
süresi metriği ekleyin; Faz 3'te regresyon eşiği olarak CI'a konur.

### 3.3 Otomatik güncelleme, crash loglama, tray, tek-örnek

- **Güncelleme:** Uygulama açılışında GitHub Releases API'sine `GET /repos/.../releases/latest`
  (rate-limit için 6 saatte bir `cache_dir()/update_check.json`). Yeni sürüm varsa panelde
  banner → indirme sayfası. (Faz 3; tam otomatik self-replace **yapmayın** — SmartScreen +
  imza sorunları yüzünden indir+öğret modeli daha sağlamdır.)
- **Crash loglama:** `user_data_dir()/logs/nexus-YYYYMMDD.log` — `sys.excepthook` +
  `threading.excepthook`; UI'daki "Hata bildir" butonu son 200 satırı panoya kopyalar.
- **Tek-örnek kilidi:** `msvcrt.locking` veya adlandırılmış mutex
  (`CreateMutexW("NexusAI_SingleInstance")`) — ikinci açılışta mevcut pencereye odaklanır.
- **System tray:** Faz 3 opsiyonu (`pystray`); kapatınca tepsiye küçülür, çeviri job'ı
  arka planda sürer.
- **Tek-örnek + freeze_support birlikte:** mutex kontrolü `freeze_support()`'ten **sonra**
  çalışır.

---

## 4. ÖNCELİKLİ YOL HARİTASI (Faz 0 → Faz 4)

> Hedef: "ilk günden çalışan temiz bir .exe" — sıralama buna göre tasarlandı.

### Faz 0 — Drive'dan GitHub'a temiz taşıma (güncel durum)

- [x] Envanterdeki kod ve küçük dosyalar repo köküne aktarıldı; cache'ler ve yaklaşık
      770 MB'lık offline dump'lar dışarıda bırakıldı.
- [x] Secret dosyaları indirilmedi; `translator_config.json` içindeki dolu credential
      alanları temizlendi; placeholder-only `packaging/api_keys.example.txt` hazırlandı.
- [x] `.gitignore`, README, handoff güncellemeleri, paketleme spec/CI iskeleti ve worker
      dispatcher eklendi. Proje dosyaları hedef repo kökündedir, `nexus/` altında değildir.
- [x] Python syntax, 16 JSON dosyası ve 7 dependency-free contract testi geçti.
- [ ] **Kullanıcı PC'sinden yüklenmesi gereken 10 runtime asset**: `phrases.json`,
      `romaji_kanwa_set.pkl`, `tr_wordset_clean.pkl`, `glossary/series_glossary.json`,
      `data/romaji_corpus.txt.gz`, `data/english_words.txt.gz`, `fonts/arial.ttf`,
      `data/turkish_freq.bin`, `tr_words_wiktionary.txt`, `data/english_freq.bin`.
- [ ] Vendored paketlerin pip sürümleriyle farkı ve temiz Windows import/build testi.
- [ ] Commit/PR/push ve ilk yeşil CI; henüz yapılmadı.

**Preflight şu an bu 10 dosyanın eksikliğini doğru biçimde raporlar.** Bunlar gelmeden
PyInstaller/Windows build çalıştırılmamalıdır.

### Faz 1 — İlk çalışan EXE (≈3-5 gün) 🎯 "ilk temiz .exe"

- [x] `ng_app.py` freeze guard, `freeze_support()`, native window ayarları ve worker dispatcher eklendi.
- [x] `packaging/nexus.spec` onedir taslağı, runtime asset preflight'ı ve `.github/workflows/build-windows.yml` eklendi.
- [x] UI worker çağrıları `worker_command()`/`prepare_worker_env()` kullanıyor; 7 contract testi geçti.
- [ ] Büyük runtime asset'leri geldikten sonra Windows build ve artifact üretimi.
- [ ] Bilinen tuzakların (boş ekran, ses, sayfa yükleme, child stdout ve worker davranışı) gerçek Windows EXE'de test edilmesi.
- [ ] **Farklı, Python'suz temiz bir Windows makinesinde** portable klasör test edilmesi.
- **Kabul kriteri:** CI artefaktı Python kurulmamış makinede paneli açar, çeviri sayfası
  yüklenir, tema/ses çalışır.

### Faz 2 — Installer + frozen tam uyum (≈1-2 hafta)

- [x] Frozen subprocess dispatcher eklendi (`manual_translator`, `ass_qa_checker`,
      `glossary.builder`); Windows EXE'de doğrulama hâlâ bekliyor.
- [ ] %APPDATA% + portable mimarisi + göç (Bölüm 2.5)
- [ ] `packaging/nexus.iss` + CI'a ISCC adımı → `NEXUS-Setup-x.y.z.exe`
- [ ] ffmpeg first-run indirme (Bölüm 2.6)
- [ ] WebView2 kontrolü (eksikse indirme yönlendirmesi)
- [ ] Release akışı: `workflow_dispatch + publish_release` → GitHub Release
- [ ] Kurulum/kaldırma testi; Program Files'a kurulmuş hâliyle veri yazımı testi
- **Kabul kriteri:** Temiz makineye `Setup.exe` ile kurulur, çalışır, veriler
  `%APPDATA%\NexusAI`'ya yazılır, kaldırınca iz bırakmaz; Release sayfasında indirilebilir.

### Faz 3 — Ürünleştirme (≈2-3 hafta)

- [ ] DPAPI anahtar kasası + plaintext göçü + log kırmızılaştırma (Bölüm 3.1)
- [ ] Açılış hızı: phrases.json lazy/SQLite, pkl lazy, lingua lazy (Bölüm 3.2) — hedef ≤3 sn
- [ ] GitHub Releases tabanlı güncelleme kontrolü + banner
- [ ] Crash loglama + "Hata bildir" + tek-örnek kilidi (+ops. tray)
- [ ] Kod imzalama araştırması/bütçe kararı (SmartScreen kalıcı çözümü)
- [ ] QA: uzun iş akışında UI donması, bellek, ağ hataları (retry/breaker zaten var)

### Faz 4 — Yeniden yapılandırma & ölçek (sürekli)

- [ ] `src/` + `pyproject.toml` düzenine geçiş (tek seferlik, test eşliğinde)
- [ ] Test kapsamı: pipeline birim testleri, provider mock testleri, UI smoke testi
- [ ] `ruff` + `mypy` + `pre-commit`
- [ ] Nuitka deneme build'i (AV false-positive ölçümüyle) [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives)
- [ ] `_vendor` → pip sürümleri (yamalar upstream'e katkı olarak)
- [ ] Linux/macOS desteği (NiceGUI cross-platform; ffmpeg stratejisi aynı)
- [x] Repo ayrımı: hedef repo zaten bağımsızdır; `nexus/` subtree adımı yoktur.

---

## 5. DEVAM İÇİN SIRADAKİ ADIMLAR

1. Kullanıcı, envanter Bölüm 1'de listelenen 10 büyük runtime dosyasını kendi PC'sinden
   **repo kökündeki hedef yollarına** yüklemelidir. Bu dosyalar connector ile indirilmez.
2. `python packaging/validate_build_inputs.py`, `python packaging/check_secrets.py` ve
   `python -m unittest discover -s tests -v` tekrar çalıştırılır.
3. PyInstaller spec Windows runner'ında çalıştırılır; build logundaki eksik import/data
   uyarıları giderilir ve portable artifact oluşturulur.
4. EXE ilk açılış, NiceGUI statikleri, native window, manual/QA/glossary worker'ları,
   asset yolları ve temiz Windows ortamında doğrulanır. İlk gerçek yeşil CI ancak bu
   kontroller başarılı olduktan sonra tamamlanmış sayılır.
5. Drive'da bulunmuş olabilecek tüm API anahtarlarını sağlayıcı panellerinden iptal edip
   yenileyin; gerçek anahtar veya key-status dosyalarını repo'ya eklemeyin.

## KAYNAKÇA (araştırma kaynakları)

**NiceGUI / pywebview paketleme**
- [1](https://github.com/zauberzeug/nicegui/discussions/1714) — Native mode, but packaged/frozen (NiceGUI Discussion #1714)
- [2](https://nicegui.io/documentation/section_configuration_deployment) — NiceGUI · Configuration & Deployment (resmî: nicegui-pack, freeze_support, onefile uyarısı)
- [3](https://github.com/zauberzeug/nicegui/issues/1328) — The pyinstaller didn't work in nicegui 1.3.7
- [4](https://github.com/zauberzeug/nicegui/issues/2550) — NiceGUI shows blank screen with pyinstaller
- [5](https://github.com/r0x0r/pywebview/issues/353) — Very big filesize when using pywebview with PyInstaller

**PyInstaller vs Nuitka vs cx_Freeze**
- [1](https://blog.thoughtparameters.com/post/nuitka_vs_pyinstaller_python_packaging/) — Nuitka vs PyInstaller vs cx_Freeze (2026)
- [2](https://medium.com/@jasonyang.algo/from-python-script-to-stand-alone-exe-a-practical-guide-with-pyinstaller-and-nuitka-cf0dd81271dc) — Practical guide: PyInstaller and Nuitka
- [3](https://pydevtools.com/handbook/explanation/how-do-i-ship-a-python-application-to-end-users/) — How do I ship a Python application to end users?
- [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives) — From PyInstaller to Nuitka (false positives)
- [5](https://pydevtools.com/handbook/reference/nuitka/) — Nuitka reference (modlar, pluginler, lisans)

**GitHub Actions ile EXE derleme**
- [1](https://ragug.medium.com/ci-cd-pipeline-for-pyinstaller-on-github-actions-for-windows-7f8274349278) — CI/CD Pipeline for PyInstaller on GitHub Actions
- [2](https://github.com/NotCookey/Pyinstaller-Github-Actions) — PyInstaller GitHub Actions şablonu (çoklu OS)
- [3](https://github.com/renanstn/github-actions-build-and-release-apps-using-pyinstaller) — Build + release otomasyonu örneği
- [4](https://github.com/mahmurodabdulloev-creator/Process-selector/issues/3) — workflow_dispatch + artifact örneği
- [5](https://github.com/Jingr33/BLOBS_project/issues/19) — PR-merge tetikli workflow kabul kriterleri

**Frozen ortamda subprocess / multiprocessing**
- [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html) — PyInstaller: Common Issues and Pitfalls (freeze_support, spawn döngüsü, PYINSTALLER_RESET_ENVIRONMENT)
- [2](https://pyinstaller.org/_/downloads/en/v6.11.0/pdf/) — PyInstaller Documentation (sys.executable davranışı)
- [3](https://stackoverflow.com/questions/79671773/subprocess-fails-in-pyinstaller-package) — Subprocess fails in PyInstaller package
- [4](https://github.com/pyinstaller/pyinstaller/commit/73d7710613e26c3d59212e9e031f41a916c1e892) — Runtime hooks: multiprocessing works with onefile
- [5](https://github.com/orgs/pyinstaller/discussions/9095) — Handling the Python Interpreter after PyInstaller (resmî cevap)

**Gizli import / veri dosyaları / spec**
- [1](https://pyinstaller.org/en/stable/when-things-go-wrong.html) — When Things Go Wrong (warn dosyaları, --debug=imports)
- [2](https://pyinstaller.org/en/stable/hooks.html) — Understanding PyInstaller Hooks (collect_data_files)
- [3](https://pyinstaller.org/en/stable/spec-files.html) — Using Spec Files
- [4](https://www.pythontutorials.net/blog/how-to-add-dynamic-python-modules-to-pyinstaller-specs/) — Dynamic modules → hiddenimports
- [5](https://pyinstaller.org/en/stable/hooks.html?highlight=hiddenimports) — Hooks (ayrıntılı)

**API anahtarı güvenliği (DPAPI / keyring)**
- [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912) — Storing users' API keys with DPAPI (prefix deseni, göç, atomik yazma)
- [2](https://comcomponent.com/en/blog/2026/03/16/000-windows-app-secret-storage-best-practices-dpapi/) — What Is DPAPI — Storing Secrets on Windows in Practice
- [3](https://www.reddit.com/r/vibecoding/comments/1vqy452/guide_how_to_secure_and_encrypt_your_api_keys/) — Guide: secure & encrypt API keys with Windows DPAPI
- [4](https://learn.microsoft.com/en-us/aspnet/core/security/data-protection/implementation/key-encryption-at-rest?view=aspnetcore-9.0) — Microsoft Learn: key encryption at rest (DPAPI)
- [5](https://blog.gitguardian.com/how-to-handle-secrets-in-python/) — Python Secrets Management: Best Practices (keyring)

**Installer seçimi**
- [1](https://appmus.com/vs/inno-setup-vs-nsis) — Inno Setup vs NSIS Comparison (2026)
- [2](https://gitnux.org/best/exe-software/) — Best Exe Software ranked (2026)
- [3](https://www.advancedinstaller.com/choosing-the-right-windows-packaging-tool-as-developer.html) — Choosing the Right Windows Packaging Tool
- [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html) — 4 great tools to create Windows installer packages (Inno/NSIS/WiX özellikleri)
- [5](https://blog.thefix.it.com/is-inno-setup-good-the-definitive-2026-developer-review/) — Is Inno Setup Good? (2026 review)
