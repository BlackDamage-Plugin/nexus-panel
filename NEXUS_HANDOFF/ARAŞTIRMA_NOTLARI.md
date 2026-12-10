# ARAŞTIRMA NOTLARI — NEXUS PRO paketleme & GitHub (2026-12-08)

> Bu dosya, ana rehberdeki (`NEXUS_GITHUB_EXE_REHBERI.md`) bulguların **detaylı ham
> notları**dır. Yeni oturumun yeniden web araştırması yapmaması için burada toplandı.
> Her başlık: soru → bulgular → karara yansıması → kaynak.

---

## A. NiceGUI + pywebview paketleme (resmî yol)

**Bulgular:**
1. NiceGUI'nin **resmî** paketleme aracı **`nicegui-pack`**'tir; PyInstaller tabanlıdır
   ve `python -m PyInstaller` çağırır (venv tutarsızlığına karşı) [2](https://nicegui.io/documentation/section_configuration_deployment).
2. Resmî şartlar:
   - `ui.run(..., reload=False)` — hot-reload frozen ortamda çalışmaz.
   - `ui.run(root=...)` kök sayfa fonksiyonu veya `@page` dekoratörü.
   - `multiprocessing.freeze_support()` → main guard'ın **ilk** ifadesi (sonsuz spawn
     döngüsünü önler) [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
   - `app.native.window_args[...]` main guard **DIŞINDA** tanımlanmalı (native pencere
     ayrı süreçte doğar, ayarları oradan okur) [2](https://nicegui.io/documentation/section_configuration_deployment).
   - `--windowed` yalnız `native=True` ile kullanılmalı; aksi halde çıkış konsol Ctrl+C'ye
     bağlı kalır.
   - `--onefile` **yavaş açılış** (her açılışta açma); resmî öneri: onedir çıkar → kendin
     arşivle/zip'le [2](https://nicegui.io/documentation/section_configuration_deployment).
3. **Bilinen paketleme tuzakları:**
   - Paketlenmiş native modda `window_args` uygulanmaması → `__spec__` çözümü:
     `main.__spec__ = None` (discussion #1714, maintainer onaylı) [1](https://github.com/zauberzeug/nicegui/discussions/1714).
   - **Boş/beyaz ekran** → nicegui statik dosyaları `--add-data`/`collect_data_files`
     ile paketlenmezse [4](https://github.com/zauberzeug/nicegui/issues/2550) [3](https://github.com/zauberzeug/nicegui/issues/1328).
   - `typing` (eski backport) PyInstaller ile uyumsuz → `pip uninstall typing`.
   - `mp.freeze_support()` yerinin doğru olup olmadığı tartışması; ideal: import'lardan
     hemen sonra, ağır importlardan **önce**.
   - Windows native mod: pywebview EdgeChromium backend (.NET/WebView2) gerektirir;
     minimal kurulumlarda eksik olabilir [2](https://nicegui.io/documentation/section_configuration_deployment).
4. **pywebview şişmesi:** Temiz venv'de pywebview tabanlı EXE ≈10-15 MB; ortamda PyQt/CEF
   varsa 80-90 MB'a çıkar → sadece gerekli paketler kurulmalı [5](https://github.com/r0x0r/pywebview/issues/353).

**Karara yansıması:** `ng_app.py` Bölüm 2.2'deki kalıba göre düzenlenir; spec
`collect_data_files('nicegui')` içerir; onedir + Inno Setup zip/kurulumu.

---

## B. PyInstaller vs Nuitka vs cx_Freeze

**Bulgular (karşılaştırmalı):**

| | PyInstaller | Nuitka | cx_Freeze |
|---|---|---|---|
| Mekanizma | Paketleyici: CPython + .pyc | Derleyici: Python→C→native (libpython) | Paketleyici |
| Soğuk açılış | Yavaş (onefile: açma) / iyi (onedir) | Hızlı (açma yok) | Orta |
| Performans | Python ile aynı | +%10-40 (CPU-bound'da); pystone 3.3x (LTO/PGO) | Aynı |
| Kaynak koruma | Zayıf (.pyc decompile) | Güçlü (native) | Zayıf |
| Boyut (basit app) | ~15-60 MB | ~10-50 MB (onefile 97 MB örnek de var) | ~30-70 MB |
| Build süresi | Saniyeler–1-2 dk | 5-15 dk + C derleyici (MSVC/gcc) | Orta |
| Uyum | **En geniş hook ekosistemi** | İyi; dinamik import'ta plugin/bayrak gerekir | Dar |
| Lisans | MIT | AGPL + runtime exception (çıktı etkilenmez); Commercial €250/yıl ek korumalar | MIT |

- Nuitka onefile'da dahi **false-positive oranı belirgin düşük** (PyInstaller bootloader
  davranışının aksine); UPX kullanılmamalı (malware imzası taşır) [4](https://dev.to/weisshufer/from-pyinstaller-to-nuitka-convert-python-to-exe-without-false-positives).
- Üçü de **kod imzalamaz**; SmartScreen/AV sorununun kaynağı budur — çözüm sertifika
  [3](https://pydevtools.com/handbook/explanation/how-do-i-ship-a-python-application-to-end-users/).
- PyInstaller bootloader'ı kaynaktan yeniden derleme önerisi (imza paylaşımı) [3](https://pydevtools.com/handobook/...) — bkz. pydevtools ship rehberi.
- Kullanım kriteri: hızlı iterasyon/geniş uyum → PyInstaller; üretim+koruma+hızlı açılış
  → Nuitka [1](https://blog.thoughtparameters.com/post/nuitka_vs_pyinstaller_python_packaging/) [5](https://pydevtools.com/handbook/reference/nuitka/).

**Karara yansıması:** Faz 1-2 PyInstaller **onedir**; AV/koruma sorunu çıkarsa Faz 4'te
Nuitka ikinci spec ile denenir.

---

## C. GitHub Actions ile Windows EXE

**Bulgular — standart kalıp:**
```yaml
on: {push: {branches: [main]}, workflow_dispatch: {inputs: {publish_release: ...}}}
jobs:
  build:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4/v7
      - uses: actions/setup-python@v5   # cache: pip
      - run: pip install -r requirements.txt pyinstaller
      - run: pyinstaller spec # veya --onefile --windowed
      - uses: actions/upload-artifact@v4
      - # tag/manuel: gh release create ... (GITHUB_TOKEN, contents: write)
```
- Manuel tetikleme `workflow_dispatch` + release girdisiyle [1](https://ragug.medium.com/ci-cd-pipeline-for-pyinstaller-on-github-actions-for-windows-7f8274349278)
  [4](https://github.com/mahmurodabdulloev-creator/Process-selector/issues/3).
- PR-merge'e bağlı koşu + `if: merged` kalıbı [5](https://github.com/Jingr33/BLOBS_project/issues/19).
- Çoklu OS matrix (windows/ubuntu/macos) örneği [2](https://github.com/NotCookey/Pyinstaller-Github-Actions);
  build → download-artifact → create-release → upload-release-asset zinciri [3](https://github.com/renanstn/github-actions-build-and-release-apps-using-pyinstaller).
- **Kurum içi referans:** `BlackDamage-Plugin/mpv-trsub/.github/workflows/build-installer.yml`
  — `workflow_dispatch` (version/publish_release/replace_existing_release girdileri),
  `permissions: contents: write`, `windows-latest` + NSIS, artifact → release. Yeni
  workflow aynı konvansiyonları taşır.

**Kritik PyInstaller dokümanı notları (CI hata ayıklama için):**
- Analiz hataları: `build/<ad>/warn-<ad>.txt` + `xref-*.html` (import grafiği) [1](https://pyinstaller.org/en/stable/when-things-go-wrong.html).
- Gizli import'lar: `--debug=imports` ile çalışma zamanı izleme [1](https://pyinstaller.org/en/stable/when-things-go-wrong.html).
- `sys.path` manipülasyonu → `--paths`/`pathex` [1](https://pyinstaller.org/en/stable/when-things-go-wrong.html).
- Hook'lar: `datas`, `hiddenimports`, `collect_data_files()` [2](https://pyinstaller.org/en/stable/hooks.html);
  kendi hook'ları `--additional-hooks-dir` [4](https://www.pythontutorials.net/blog/how-to-add-dynamic-python-modules-to-pyinstaller-specs/).
- Spec yapısı: `Analysis → PYZ → EXE` (+ COLLECT for onedir) [3](https://pyinstaller.org/en/stable/spec-files.html).

---

## D. Frozen ortamda subprocess / multiprocessing (EN KRİTİK)

**Bulgular:**
1. Frozen uygulamada `sys.executable` = **uygulamanın kendi .exe'si**, arbitrary `.py`
   çalıştıramaz. Resmî cevap: worker akışını argv ile ayırt et + `sys.executable` ile
   kendini çağır [5](https://github.com/orgs/pyinstaller/discussions/9095) [2](https://pyinstaller.org/_/downloads/en/v6.11.0/pdf/).
2. `multiprocessing.freeze_support()` **PyInstaller'da tüm platformlarda zorunlu**
   (PyInstaller override'ı argv'yi kontrol edip worker akışına ayırır); çağrılmazsa
   **sonsuz spawn döngüsü**. Worker'lar `sys.executable --multiprocessing-fork ...`
   ile başlatılır [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
3. **PyInstaller 6.9+ önemli değişiklik:** aynı exe ile spawn edilen süreç "worker"
   varsayılır; **bağımsız yeni instance** istiyorsan `PYINSTALLER_RESET_ENVIRONMENT=1`
   ortam değişkeni ile başlat [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
4. Pratik kalıplar:
   - Worker fonksiyonları **modül düzeyinde** (import edilebilir) → aynı süreçte import
     veya `mp.Pool` [3](https://stackoverflow.com/questions/79671773/subprocess-fails-in-pyinstaller-package).
   - Tek-exe CLI dispatch: `if len(sys.argv)>1 and sys.argv[1]=="--worker": ...` en üstte.
   - `freeze_support()` mümkünse ağır importlardan **önce** [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).
5. Alternatif multiprocessing çerçeveleri (dask, billiard vb.) PyInstaller tarafından
   **desteklenmez** [1](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).

**Karara yansıması:** Projedeki `subprocess [sys.executable, "x.py"]` çağrıları
(`manual_translator.py`, `ass_qa_checker.py`, `fandom_glossary.py`…) rehber Bölüm 2.4'teki
Çözüm A (aynı süreçte import) veya Çözüm B (`--nexus-worker` dispatch) ile dönüştürülür.

---

## E. API anahtarı güvenliği (DPAPI / keyring)

**Bulgular:**
1. **Windows DPAPI** (`CryptProtectData` / `CryptUnprotectData`, CurrentUser kapsamı):
   anahtar OS yönetiminde; dosya tek başına çalınsa bile başka makinede açılmaz; bağımlılık
   gerekmez (ctypes ile ~140 satır) [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).
2. Sağlam desen [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912):
   - `dpapi:v1:<base64>` öneki → şifreli/aynı düzeyde ayrımı, idempotent koruma, versiyon.
   - **İlk açılışta plaintext→şifreli göç** (okuma → koruma → atomik yazım).
   - Atomik yazım: `.tmp` + `os.replace` (yarım kayıt yok).
   - **DPAPI çözümü başarısızsa** (yeni PC/yedek): anahtar boş, dosya **geri yazılmaz**
     (ciphertext korunur), kullanıcıya yeniden giriş bildirimi.
   - Log kırmızılaştırma da aynı "hassas anahtar listesi" ile sürülür.
3. Sınırlama: aynı kullanıcı düzeyindeki kod DPAPI'yi kendisi açabilir → malware savunması
   değil, "dosya sızıntısı" savunmasıdır [2](https://comcomponent.com/en/blog/2026/03/16/000-windows-app-secret-storage-best-practices-dpapi/)
   [1](https://dev.to/madnessbrains_i/storing-users-api-keys-in-a-windows-desktop-app-with-dpapi-from-python-without-a-dependency-4912).
4. `keyring` alternatifi: OS kimlik kasası (Windows Credential Locker), 3 satırlık API;
   headless sunucuda zayıf; JSON'da çoklu anahtar + durum takibi olan yapımızda DPAPI'li
   JSON daha uygun [5](https://blog.gitguardian.com/how-to-handle-secrets-in-python/).
5. PowerShell tarafı: `ConvertTo-SecureString` deseni; **asla değeri loglama** (uzunluk,
   hash dahil) [3](https://www.reddit.com/r/vibecoding/comments/1vqy452/guide_how_to_secure_and_encrypt_your_api_keys/).

**Karara yansıması:** Faz 3'te `utils_pkg/secret_store.py` (DPAPI + önek + göç + atomik
yazım); Faz 0'da ise yalnız `.gitignore` + example şablon + rotasyon hatırlatması.

---

## F. Installer: Inno Setup vs NSIS

**Bulgular:**
- **Inno Setup:** 1997'den beri; Pascal script; sihirbaz + editör; rollback; LZMA/LZMA2
  (küçük kurulum); `/SILENT` `/VERYSILENT`; WinGet `JRSoftware.InnoSetup` tipi olarak
  tanınır; SignTool entegrasyonu; öğrenme eğrisi NSIS'ten yumuşak [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html)
  [5](https://blog.thefix.it.com/is-inno-setup-good-the-definitive-2026-developer-review/).
- **NSIS:** zlib/libpng lisansı; makro-tabanlı, low-level; daha küçük çıktı; karmaşık
  script "spaghetti" riski; `/S` silent; NSIS 3.11 güvenlik düzeltmesi (eski kurulumlar
  yeniden derlenmeli) [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html).
- İkisi de `.exe` üretir; **MSI** gerekiyorsa WiX/Advanced Installer [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html).
- Genel karşılaştırma özetleri [1](https://appmus.com/vs/inno-setup-vs-nsis) [2](https://gitnux.org/best/exe-software/)
  [3](https://www.advancedinstaller.com/choosing-the-right-windows-packaging-tool-as-developer.html).
- Dağıtım kanalı imzayı belirler: doğrudan indirme → CA sertifikası; Store → Store imzalar;
  Intune →自 imzalı [4](https://techdows.com/4-great-tools-to-create-windows-installer-packages.html).

**Karara yansıması:** Yeni kurulum için **Inno Setup** (`nexus.iss` taslağı rehberde);
NSIS biliniyor (mpv-trsub) — istenirse aynı CI kalıbıyla NSIS de kalabilir.

---

## G. Büyük veri & LFS stratejisi (bilgi notu)

- GitHub dosya limiti **100 MB/dosya** (sert); repo genelinde LFS ücretsiz kota: 1 GB
  depolama / 1 GB bant genişliği aylık → 43 MB'lık set sığar ama CI her koşutta LFS
  çeker (bant genişliği hızla erir).
- **Karar:** Faz 1'de normal commit (sıfır hareketli parça); LFS/release-asset'e taşıma
  ileriye bırakılır (rehber Bölüm 1.3).

---

## H. Araştırma için kullanılan sorgular (tekrar gerekirse)

1. `NiceGUI PyInstaller package pywebview frozen exe issues deployment`
2. `PyInstaller vs Nuitka 2025 comparison pros cons Python GUI app packaging`
3. `GitHub Actions windows-latest build PyInstaller exe upload release artifact workflow`
4. `PyInstaller frozen app subprocess call .py script solution multiprocessing freeze_support sys.executable`
5. `Windows Python store API keys securely DPAPI keyring vs plaintext config best practice desktop app`
6. `Inno Setup vs NSIS Windows installer comparison 2025 which to choose`
7. `PyInstaller lingua-language-detector fugashi data files hidden imports hook problem`
