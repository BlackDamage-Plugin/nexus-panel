# NEXUS PRO — Altyazı Çeviri Paneli / Subtitle Translation Panel

> 🇹🇷 **Türkçe:** NEXUS PRO, anime/dizi/film altyazılarını (.ass/.srt/.vtt) otomatik çeviren,
> çeviri sonrası kalite kontrolü (QA) yapan masaüstü paneldir. NiceGUI arayüzü + çok katmanlı
> çeviri pipeline'ı çalıştırır.
>
> 🇬🇧 **English:** NEXUS PRO is a desktop panel that automatically translates subtitle files
> (.ass/.srt/.vtt) for anime, series and films, with post-translation quality assurance (QA).
> It runs a NiceGUI interface on top of a multi-stage translation pipeline.

[![tests](https://github.com/BlackDamage-Plugin/nexus-panel/actions/workflows/test.yml/badge.svg)](https://github.com/BlackDamage-Plugin/nexus-panel/actions/workflows/test.yml)
[![license: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

## 🇹🇷 Özellikler

- **Otomatik çeviri:** .ass/.srt/.vtt dosyalarını toplu çevirir (byte-bazlı batch, dedup, önbellek)
- **ASS zekâsı:** etiket koruma (`{\i1}` vb.), çizim/karaoke/sign/JP satırlarını otomatik atlar
- **Kalite güvencesi:** çeviri doğrulama motoru, CPS/CPL kontrolü, renk koruma, otomatik "QA rescue"
- **Sözlük & terim:** fandom/wiki sözlükleri, diziye özel terim tabanları, deyim tarayıcı
- **Çok katmanlı AI:** hStream/Gemini uyumlu; AG/Google 4xx reddinde durdurma, geçici 5xx için sınırlı tekrar
- **Raporlama:** her çeviri için HTML raporu (retry, kalite bayrakları, QA özeti)

## 🇬🇧 Features

- **Automatic translation:** batch-translates .ass/.srt/.vtt files (byte-based batches, dedup, cache)
- **ASS awareness:** preserves formatting tags (`{\i1}` etc.), skips drawing/karaoke/sign/JP lines
- **Quality assurance:** translation verifier, CPS/CPL checks, color preservation, automatic "QA rescue"
- **Glossary & terms:** fandom/wiki glossaries, per-series term bases, idiom scanner
- **Multi-layer AI:** hStream/Gemini-compatible; stop on AG/Google 4xx refusals, bounded transient 5xx retries
- **Reporting:** HTML report per run (retries, quality flags, QA summary)

## 🪟 Windows kurulum / Windows installation

**🇹🇷 Beta.11 adayı:** Yayımlanmış beta.9, beta.8'in donmuş MKV/MediaID hatasını
düzeltir. Ancak gerçek bağlı istemcinin Tema sayfasına ilk geçişi yine boş kalabilir.
Beta.11 bu geç içe aktarmayı düzeltir, `main`'in çift dilli kurulum lisansını içerir ve
Çeviri/QA/Sözlük sayfalarında uyarılı, **gizlenmemiş yerel işçi çıktısını** gösterir.
Bu çıktı yol, altyazı veya anahtar içerebilir: paylaşmadan önce inceleyin.
Yapılandırılmış JSONL Tanılama Günlüğü ayrı ve kısıtlı kalır.
Bkz. [beta.11 notları](docs/releases/v0.1.0-beta.11.md).

**🇬🇧 Beta.11 candidate:** Published beta.9 repairs beta.8's frozen MKV/MediaID
failure, but a connected client's first Theme navigation could still show a blank
page. Beta.11 fixes that late import, incorporates `main`'s bilingual installer
license and shows warned, **unredacted local worker output** on Translate, QA and
Glossary. It may contain paths, subtitles or keys: review it before sharing.
Structured JSONL diagnostics remain separate and limited. See
[beta.11 notes](docs/releases/v0.1.0-beta.11.md).

**🇹🇷** beta.11'in Windows testleri tamamlanıp yeni sürümü yayımlanınca
[GitHub Releases](https://github.com/BlackDamage-Plugin/nexus-panel/releases)
sayfasından `NEXUS-Setup-v0.1.0-beta.11.exe` ve eşleşen `.sha256` dosyasını indirin.
**Setup.exe gerçek kurulumdur**; `NEXUS-Portable-*.zip` kurulum gerektirmeyen ayrı
bir pakettir. Kurulum kullanıcıya özeldir; yönetici yetkisi gerekmez. Başlat menüsünden
**NEXUS**'u açın. Arayüzü, model listesini, küçük bir test dosyasını ve raporunu yerel
olarak kontrol edin. Beta imzasızdır, SmartScreen uyarısı verebilir. Kurulumun
bütünlüğünü yayımlanan `.sha256` dosyasıyla doğrulayın:

```powershell
Get-FileHash .\NEXUS-Setup-v0.1.0-beta.11.exe -Algorithm SHA256
```

**🇬🇧** After beta.11 passes Windows checks and is published, get
`NEXUS-Setup-v0.1.0-beta.11.exe` and its matching `.sha256` from
[GitHub Releases](https://github.com/BlackDamage-Plugin/nexus-panel/releases).
Setup.exe installs per user (no administrator rights needed); the separate portable ZIP
is not an installer. Test a small subtitle and its report using your own configured
proxy. This unsigned beta may trigger SmartScreen; check the published SHA-256 first.

**🇹🇷 Logo/kısayol:** Masaüstü simgesi isteğe bağlıdır; kurulumda **Masaüstü simgesi
oluştur** seçeneğini işaretleyin. Eski görev çubuğu sabitlemesinde logo önbellekte kalırsa
sabitlemeyi kaldırıp yeni NEXUS kısayolunu tekrar sabitleyin.
**🇬🇧 Icon/shortcut:** Select the optional **Create desktop icon** setup task. If an old
pinned taskbar shortcut still shows a cached icon, unpin it and pin the new NEXUS shortcut.
Windows CI checks EXE/shortcut icon resources and the favicon, but cannot visually verify
the native window or taskbar on your desktop.

**🇹🇷 Çevrimdışı ilk test:** Raporlar & QA sayfasında var olan küçük bir ASS/SRT/VTT
altyazıyı seçin, QA Çalıştır'a basın ve Yenile ile raporu açın; bu adım API anahtarı
istemez. Ardından çeviri sayfasındaki QA Kontrol düğmesini de tek bir dosyayla deneyin.
Bildirim geçmişi oluştuktan sonra JSON/TXT dışa aktarımlarını `%LOCALAPPDATA%\NEXUS` altında
arayın. **🇬🇧 Offline first test:** Run QA on one subtitle in Reports & QA, refresh to
inspect its report, then try QA Check on the Translate page. Once notification history
exists, check both exports in `%LOCALAPPDATA%\NEXUS`. Windows CI starts the installed
EXE's local HTTP UI and tests QA/report access, but **cannot prove a native window opened
or a live provider translation succeeded on your desktop**; please check those yourself.

**🇹🇷 Kalıcı tanılama:** Kenar çubuğundaki **Tanılama Günlüğü** sayfası hata/uyarı ve işçi
çıkışlarını gösterir. **Klasörü Aç** ile `%LOCALAPPDATA%\NEXUS\diagnostics` altındaki
JSONL olay dosyalarını bulun (taşınabilir sürüm: `userdata\diagnostics`). Kayıt sürekli
ve yereldir; otomatik gönderilmez. İşlem başına 1 MiB + iki yedek döner; yaklaşık 36 dosya
ve 14 gün sınırı, çalışmakta olan işlemlerin dosyalarını silmeden uygulanır. Olay kodu,
zaman, `run` kimliği, çıkış/HTTP kodu, QA sayısı ve izinli hata türü/kod konumu tutulur;
**API key, dosya yolu, ham altyazı/istek içeriği veya hata mesajı bu dosyaya yazılmaz.**
Canlı çeviri günlüğü ve HTML QA raporları yine özel metin içerebilir. Bir hata için aynı
`run` altındaki *önceki* kayıtlara bakın; yalnız MediaID hazırlık uyarısı çıkış kodu 1'in
kanıtlanmış sebebi değildir. Dosyayı paylaşmadan önce kalan üstveriyi de gözden geçirin.

**🇬🇧 Persistent diagnostics:** Open the sidebar **Diagnostic Journal** to filter failures,
worker exits, and QA/provider warnings. **Open Folder** leads to local JSONL files under
`%LOCALAPPDATA%\NEXUS\diagnostics` (portable: `userdata\diagnostics`). Each process has
1 MiB + two rotating backups; closed files are pruned at roughly 36 files/14 days while
active files are retained. Only structured codes, times, run IDs, numeric statuses/counts,
allowlisted error classes, and app module/line numbers are stored — **not keys, paths, raw
subtitle/request text, exception messages, or stdout**. The live UI and HTML reports may
still contain private text. Look for the *preceding* event with the same `run` ID; a MediaID
preparation fallback alone does not prove why a worker exited 1. Review metadata before sharing.

- **🇹🇷 Kullanıcı dosyaları / 🇬🇧 user data:** `%LOCALAPPDATA%\NEXUS` (ayarlar,
  anahtarlar, sözlükler, önbellekler, raporlar). Güncelleme veya kaldırma bu klasörü **silmez**.
  Eski taşınabilir sürümün EXE yanındaki kullanıcı dosyaları otomatik taşınmaz; bunları
  gerekiyorsa elle ve dikkatle aktarın. Previous portable user data beside an EXE is **not**
  migrated automatically; copy it manually if needed, without sharing credentials.
- **🇹🇷 Test paketi / 🇬🇧 test artifact:** yayınlanmadan önce Windows Actions çalışmasındaki
  `NEXUS-Setup-...` artefaktı geçici olarak indirilebilir; GitHub Release eki daha kalıcıdır.
  Test builds can be downloaded as a temporary Actions artifact; a published Release asset
  is the durable download. Neither a ZIP nor `dist/NEXUS/NEXUS.exe` is an installer.
- **🇹🇷 Yeni sürüm / 🇬🇧 next release:** `nexus_version.py` içindeki `VERSION` değerini
  artırın, aynı etiketle `docs/releases/v<version>.md` dosyasına **Türkçe ve İngilizce**
  not ekleyin. Windows CI kaynak, PyInstaller, kurulum/yeniden kurulum/kaldırma kontrolleri
  geçtikten sonra mevcut `NEXUS Windows build` workflow'unu `workflow_dispatch` ile
  `publish_release=true` olarak **elle** çalıştırın. Workflow yalnızca yeni etikete
  prerelease ve sürümlü EXE/SHA-256 yayımlar; mevcut etiketi/varlığı değiştirmez.
  Bump `VERSION`, write matching bilingual notes, and manually dispatch the Windows workflow
  with `publish_release=true` after checks pass. Use a fresh version for each new release.
- **🇹🇷 Yerel derleme / 🇬🇧 local build:** Windows x64, Python 3.11 ve Inno Setup 6 gerekir;
  `packaging\build-windows.bat` PyInstaller paketini, kurulum EXE'sini ve yerel sessiz kurulum
  testini çalıştırır. This Linux checkout cannot compile or run a real Windows installer.

## 🚀 Hızlı Başlangıç / Quick Start

```bat
:: 🇹🇷 Windows — paneli başlat
BASLAT_PANEL.bat

:: 🇹🇷 Bağımlılıklar
pip install -r requirements_full.txt
```

```bash
# 🇬🇧 Run the test suite (offline, no API keys needed)
pip install -r requirements-test.txt
python -m pytest tests/ -q
```

> 🇹🇷 **Golden test:** `tests/golden/` klasöründeki testler mevcut davranışını **kilitler**.
> Bir değişiklikten önce yeşil olmalıdır; sarıya dönerse davranış değişti demektir — kasıtlı mı, değilse geri al.
>
> 🇬🇧 **Golden test:** tests in `tests/golden/` **lock the current behavior**. They must be green
> before any change; turning yellow means behavior changed — intentional? If not, revert.

### 🤖 Model seçimi / Model selection

- Çeviri sayfasında **OpenRouter** ve **Antigravity Tools** ayrı, canlı model listeleri kullanır.
  OpenRouter key'i `api_keys.txt` içindeyse hesaba açık modeller `/api/v1/models/user` ile;
  yoksa yalnızca genel katalog `/api/v1/models` ile gösterilir (key olmadan çeviri başlatılmaz).
- AG için yerel proxy'yi başlatın; Veri Kaynakları veya Çeviri sayfasında proxy URL'sini/key'ini
  ayarlayın (proxy kök adresi veya `/v1/chat/completions` URL'si kabul edilir). Liste
  yapılandırılmış proxy'nin `/v1/models` yanıtından gelir. `↻ Modelleri Yenile`
  ile listeleri tekrar kontrol edebilirsiniz. Bağlantı kesilirse eski modeller sunulmaz.
- `AG:<model-id>` seçimi altyazı çevirisini yalnızca AG proxy'ye, `author/model-id` yalnızca
  OpenRouter'a gönderir. Önceki seçimler sağlayıcı başına saklanır; artık katalogda bulunmayan
  model yerine canlı bir seçenek seçilir. Katalog erişilemezse çeviri durur; model erişimi ve
  bakiye yine her istekte sağlayıcı tarafından belirlenir.
- **AG ile OpenRouter hazırlık yedeğini aç/kapat:** **Çeviri → Aktif Çeviri API’si** kartının
  hemen altındaki **“AG hazırlığında OpenRouter yedeği”** anahtarını kullanın. **Varsayılan
  kapalıdır** (önceki kurulumlarda da): AG geçici bağlantı/5xx hatasında MediaID dosya adı
  sınıflandırması regex/açık veri kaynaklarıyla devam eder; Termbase'in AI terim çevirisi
  başarısızsa mevcut terimler korunur. Açıkken geçici AG hazırlık hatasında, canlı OpenRouter
  modeli ve key varsa yedek denenebilir. **AG/Google 400/401/402/403/404/429 reddinde veya
  kullanılabilir çeviri içeriği olmayan HTTP 200'de otomatik yedek/yeniden deneme yoktur.**
  Altyazı çevirisi **AG olarak kalır**. OpenRouter
  çeviri modeli seçiliyse bu anahtar onu kapatmaz; OpenRouter doğrudan ana sağlayıcıdır.
  **Veri Kaynakları → Medya AI Tespiti** bu anahtar değildir: medya AI aşamasının kendisini
  açıp kapatır. AG seçiliyken hazırlıkta OpenRouter'a varsayılan otomatik geçiş yapan
  `v0.1.0-beta.2` sürümünde bu yeni anahtar **henüz yoktur**.
- `returncode=1` işçi başarısızlığını gösterir; opsiyonel MediaID yedeğinin yokluğu **tek
  başına** nedeni değildir. Kaynak/dosya adları gizlenmiş durum özetini ve aynı koşunun
  **Tanılama Günlüğü** olaylarını inceleyin. Ham işçi çıktısını, proxy loglarını veya HAR'ı
  paylaşmayın. E21 incelemesi ve 403/429 ile içeriksiz HTTP 200 ayrımı:
  [güvenli denetim notu](docs/audits/E21-HAR-denial-review.md). Bu denetim düzeltmeleri
  beta.4 kurulumunda bulunmaz; **v0.1.0-beta.5** sürümüne aittir.

**English:** With an AG translation model selected, the **“AG preparation OpenRouter backup”**
control directly below **Translate → Active Translation API** opts in to OpenRouter for optional
MediaID/Termbase/Fandom AI preparation only; it is **off by default**. A transient AG
connection/5xx error may use that opt-in fallback; an AG/direct-Google 400/401/402/403/404/429
refusal or a translation HTTP 200 without usable content **stops this worker without switching**.
The selected subtitle translation model stays on AG. With an OpenRouter translation model selected,
OpenRouter remains the primary provider. The Data Sources “Media AI Detection” switch controls
metadata AI, not provider routing. The opt-in control was **not present in the beta.2 installer**.
Investigate a nonzero worker exit using the same run's privacy-filtered diagnostic events, not
shared raw console output. An optional MediaID fallback failure alone does not identify its cause.
See the [E21/HAR audit note](docs/audits/E21-HAR-denial-review.md); these audit fixes are
in beta.5, **not in the earlier beta.4 installer**.

- The provider buttons fetch **separate live catalogs** (account-filtered OpenRouter when a key
  exists; otherwise a public preview, and the configured AG proxy's `/v1/models`). Offline or
  malformed catalogs never fall back to the old static model list. Refresh after changing keys
  or proxy settings. AG IDs are stored with an `AG:` prefix, preserving endpoint routing.

## 📁 Depo Düzeni / Repo Layout

| Yol / Path | Ne / What |
|---|---|
| `BASLAT_PANEL.bat` → `Sadece Çeviri/ng_app.py` | 🇹🇷 Asıl başlatıcı → açılır panel penceresi / main launcher → panel window |
| `Sadece Çeviri/` | 🇹🇷 Panel arayüzü (NiceGUI sayfaları) / panel UI |
| `processor/` | 🇹🇷 Ana çeviri pipeline'ı / main translation pipeline |
| `translator_pkg/` | 🇹🇷 AI çeviri motoru + anahtar yönetimi / AI engine + key manager |
| `ass_*.py`, `tag_library/` | 🇹🇷 ASS etiket zekâsı / ASS tag intelligence |
| `glossary/`, `termbase/`, `offline_db/`, `media_id/` | 🇹🇷 Sözlük/terim/veri katmanları / glossary, terms, data layers |
| `tests/` | 🇹🇷 Golden testler + paket sözleşmesi / golden + packaging tests |
| `NEXUS_HANDOFF/` | 🇹🇷 Göç notları / migration notes |

## 🤝 Katkı / Contributing

Hata bildirimi, çeviri ve kod katkısı bekleniyor! Başlamak için
[CONTRIBUTING.md](CONTRIBUTING.md)'a bakın. İyi ilk görevler için
`good first issue` etiketini filtreleyin.

Contributions welcome — bug reports, translations and code. See [CONTRIBUTING.md](CONTRIBUTING.md).
Look for the `good first issue` label to get started.

## 🔐 Güvenlik / Security

Gerçek API anahtarları asla bu repoya eklenmez. Bildirim için [SECURITY.md](SECURITY.md).

Real API keys must never be committed. See [SECURITY.md](SECURITY.md).

## 📄 Lisans / License

[GPL-3.0](LICENSE) © BlackDamage-Plugin
