# PLAN — "Bozmadan Büyüme": Güvenlik/Çalışırlık Garantisi + Açık Kaynak Topluluk Modeli

> **Soru 1:** Bu yeni sistemler (canlı hafıza vb.) çalışan araca sorun çıkarmaz, umarım?
> **Soru 2:** Aracımı dünya çapında kullanılabilir hale getirip, tıpkı
> [MANCrimSon/YouTube-ReVanced-Extended](https://github.com/MANCrimSon/YouTube-ReVanced-Extended)
> gibi insanların hata bildirdiği, katkı verdiği, fork'ladığı bir projeye dönüştürebilir miyim?
>
> **Cevap 1:** Risk var ama **kontrollü** — aşağıdaki 7 kural bozulmayı matematiksel olarak imkânsıza yakın kılar.
> **Cevap 2:** Evet — modelin hazır, sana ait eksiklerin listesi ölçülmüş olarak aşağıda.
> **Tarih:** 10 Aralık 2026 · Kaynak: GitHub API ölçümleri + repodan inceleme + OSS uygulama rehberleri

---

## 0. Korkunu yere yatıran tek gerçek: "Değişiklik yapmamak" da riskli

Şu an aracında **6 doğrulanmış sessiz bozulma** var (önceki inceleme: JSON yok, ölü `validate_tag_restoration`, düşen `_missing`, leading blok, prompt çelişkisi, cp1254 eksik). Bunlar "çalışıyor" görünüyor ama kullanıcı "AI bozdu" dediğinde aslında **bunlar** bozuyor. Yani karar şu:

- ❌ "Hiç dokunma, bozulmasın" → sessiz bozulmalar devam eder
- ✅ **"Önce güvenlik ağını kur, sonra değiştir"** → aşağıdaki 7 kural

### 🛡️ Güvenli geliştirme kuralları (değişmez prensipler)

1. **Golden Test (altın test) — en önemli madde:** Değişiklikten ÖNCE elindeki iyi/kötü çalışan örnek altyazı dosyalarını (10-20 dosya: basit SRT, renkli ASS, karaoke, çizimli, VTT, bozuk kodlama) al → pipeline'dan geçir → **beklenen çıktıları sakla** (`tests/golden/*.ass`). Bundan sonra HER kod değişikliği bu testten geçmeden merge edilmez. Böylece "çalışan araç" değişmezliği **otomatik** garantilenir; test düşerse bilirsin nerede bozdun.
   - Zaten `tests/test_packaging_contract.py` var — üzerine golden test katmanı eklenir, CI'da (`build-windows.yml` yanına `test.yml`) zorunlu kılınır.
2. **Feature flag (özellik bayrağı):** Tüm yeni sistemler (canlı hafıza, JSON protokolü…) **varsayılan KAPALI** başlar; ayarlardan açılır. Kapat → eski yol aynen çalışır (offline fallback).
3. **Dual-path (çift yol):** JSON structured output bile *önce dene, olmazsa mevcut regex zincirine düş* — eski kod **silinmez**, yedek kalır. Kötü model gelir, JSON bozulur → araç yine çalışır.
4. **Tek sorumluluk per PR:** Bir PR = bir değişiklik. Test + değişiklik birlikte. 300 satır altında tut.
5. **Geri alınabilirlik:** Her faz ayrı commit/faz; ters giderse `git revert` — tek hamle.
6. **Opt-in toplama:** Toplama özelliklerinin tamamı kapalı başlar, kullanıcı açar (canlı hafıza için geçerli).
7. **Semver + changelog:** Her sürümde "ne değişti" yazılır; kullanıcı ne güncellediğini bilir.

> Sonuç: Golden test + flag + dual-path üçlüsü varken **"arıcı bozmak" neredeyse imkânsızdır.** Risk, bu üçlüsüz yapılan büyük değişikliklerdedir — biz onu yapmayacağız.

---

## 1. Hedef modelin analizi: MANCrimSon/YouTube-ReVanced-Extended neyi doğru yapıyor?

Repodan ölçülen gerçek veri (10.12.2026):

| Metrik | Onların değeri | Anlamı |
|---|---|---|
| Star / Fork | **668 ★ / 41 fork** | Topluluk gerçekten fork'luyor |
| Tag (sürüm) | **526 tag** | Aşırı sık otomatik release — CI her şeyi paketliyor |
| Commit | 1.005 | Yoğun katkı |
| Lisans | **GPL-3.0** | Fork'un hukuki temeli + kötü niyetli kullanıma karşı koruma |
| CI | `github-actions[bot]` commit'leri | **Her şey otomatik build** — insan eliyle paketleme yok |
| Issue template | Geçen hafta bile iyileştirilmiş (`clarify issue templates…`) | Hata raporları **kaliteli** geliyor, çünkü şablon var |
| Uygulama içi güncelleme | `in-app update checker` patch'i | Kullanıcı **hiçbir şey indirmeden** güncel kalıyor |
| Keşif | 12+ GitHub **topic**'i (revanced, update-checker…) | GitHub aramasında bulunabilirlik |
| Doküman | `CONFIG.md`, otomatik güncellenen README linkleri | Yeni gelen kaybolmuyor |

**Bu modelin sana taşıyabilecek 6 dersi:**
1. **Otomatik release** (tag + GitHub Releases + changelog) — her değişiklik paketlenir, kullanıcı indirir.
2. **Şablonlu hata raporu** — "şu dosyada şu satır bozuldu" formatında rapor gelir, sen düzeltirsin.
3. **Uygulama içi güncelleme** — senin de `registry updater` + release checker'ın olmalı.
4. **GPL-3.0** — fork'ları korur (fork yapan katkı geri döner, biri alıp kapatamaz).
5. **Topic/README/CONFIG** — bulunan, okunan, kurulan proje.
6. **Bot'la build** — senin `.github/workflows/build-windows.yml` zaten var; main'e alınıp her PR'da çalışacak.

---

## 2. Senin reposunun DURUM RAPORU (GitHub API ile ölçülmüş — dürüst tablo)

| Kriter | Durum | Not |
|---|---|---|
| Public olması | ✅ **Public** | Topluluk için hazır |
| **LICENSE** | ❌ **YOK** | **KRİTİK:** lisanssız repoda başkasının fork'laması/usağı yasal olarak güvensiz — hiçbir katkı gelmez |
| main'de çalışan kod | ❌ **Yok** (main = 11 veri dosyası) | Topluluk ana dala bakar; kod `arena/e6aae6f1` dalında |
| Issue template | ❌ Yok (`.github/` main'de hiç yok) | Raporlar dağınık gelir |
| PR template / CONTRIBUTING | ❌ Yok | Katkı yapan nereden başlayacağını bilmez |
| CI (main üzerinde) | ❌ Yok (workflow sadece kod dalında) | Test kapısı yok |
| Discussions | ❌ Kapalı | Soru-cevap kanalı yok |
| Topics | ❌ Yok | GitHub aramasında bulunamaz |
| README | ❌ 14 bayt (`# nexus-panel`) | İlk izlenim boş |
| Star / fork / issue | 0 / 0 / 0 | Yeni repo (08.12.2026'da açılmış) — daha 2 gün yaşında ✅ |

**İlk cümle:** Repo 2 günlük, yani eksikler utanılacak değil — ama **LISENSIZLIK** bugünden düzeltilmeli.

---

## 3. Yol haritası (fazlar — her faz geri alınabilir, test korumalı)

### Faz A — Temel (1-2 gün, topluluğa açılmadan ÖNCE şart)
1. **`LICENSE` ekle → GPL-3.0** (modelinle aynı; istersen MIT ama GPL fork'ları korur).
2. **Kodu main'e al:** `arena/e6aae6f1` → `main` PR'ı (golden test'ten sonra) — topluluk main'i okur.
3. **README (TR+EN):** ne yapar, ekran görüntüsü, kurulum (`BASLAT_PANEL.bat`), örnek çıktı, gizlilik cümlesi.
4. **`.github/ISSUE_TEMPLATE/`** → 3 şablon:
   - 🐛 Hata raporu: *beklenen davranış / gerçekleşen / dosya + satır / log / ortam*
   - 💡 Özellik isteği: *problem / öneri / kabul kriteri*
   - 🌱 İlk katkı: *neden yeni başlayanlara uygun, tahmini süre*
5. **`.github/PULL_REQUEST_TEMPLATE.md`** + **`CONTRIBUTING.md`** (kurulum, test komutu, PR kuralları, etiket listesi).
6. **Etiketler:** `good first issue`, `help wanted`, `bug`, `enhancement`, `docs`, `needs reproduction`.
7. **Topics** ekle: `subtitle-translator`, `turkish`, `ai-translation`, `ass-subtitles`, `nicegui`…
8. `SECURITY.md` (güvenlik açığı bildirimi e-posta yolu).

### Faz B — Kalite kapısı (2-3 gün)
1. **Golden test seti** (kural 1) + `test.yml` workflow → her PR'da otomatik koşar, düşerse merge yasak (**branch protection**).
2. **6 mikro-düzeltme** (önceki inceleme) — golden test korumasında, tek tek PR.
3. **GitHub Releases:** `v1.0.0` + changelog; build workflow'u tag'de Windows paketi üretsin (zaten `build-windows.yml` var).
4. **Uygulama içi güncelleme kontrolü:** açılışta `releases` API'sine bak → "yeni sürüm var" bildirimi (modelin `in-app update checker`'ı gibi).

### Faz C — Topluluk motoru (sürekli)
1. **Discussions** aç (soru-cevabı issues'tan ayır).
2. Her sürümde **2-3 `good first issue`** hazır tut (doküman, test, küçük düzeltme).
3. **48 saat ilk yanıt** taahhüdü (sessizlik reddedilmiş gibi hissettirir) [id:1](https://opensources.live/onboarding-contributors-a-playbook-to-grow-sustainable-open-) [id:3](https://pullpanda.io/blog/feature-branch-workflow-open-source-projects).
4. README'ye **Katkıda bulunanlar** bölümü; release notlarında teşekkür.
5. Discord/Telegram kanalı (destek), ama **kararlar hep issue'da** (asenkron, kayıtlı) [id:4](https://agentskills.so/skills/andreagriffiths11-open-source-best-practices-open-source-best-practices).

### Faz D — Keşif (dünya çapında kullanım)
1. Topics + iki dilli README (Faz A) zorunlu.
2. `goodfirstissue.dev` benzeri dizinlere kaydet (şartları: ≥3 good first issue, ≥10 katkıcı olana kadar beklet) [id:5](https://github.com/DeepSourceCorp/good-first-issue).
3. Site: **Vercel** bağlantın var → basit landing page (özellikler + indirme + demo).
4. Paylaşım: r/Subtitles, r/AnimeTurkey, fansub Discord'ları, Product Hunt/HN.

### Faz E — Canlı kod hafızası (önceki tasarımın Faz 1-5)
- **Sadece Faz B'den sonra** — golden test + flag'lerle, opt-in, sıfır risk.

---

## 4. Topluluğun sana ne kazandıracağı (dürüst beklenti)

- 🐛 **"Şu dosya bozuldu" raporları** — senin test setinin yerini tutamadığın gerçek-dünya dosyalarını bedavaya getirir (her rapor = yeni golden test adayı).
- 🔌 **Çekirdek katkı** — format desteği, dil, arayüz; sen review edersin.
- 🌍 **Yerelleştirme** — topluluk README'yi/ arayüzü 10 dile çevirir.
- ⚠️ **Dürüst uyarı:** İlk 1-2 ay katkı az olur; asıl iş Faz A+B'dir — *katkıyı alacak altyapıyı kurmak*. Modelin yıldızı bile 41 fork'uyla zamanla geldi. Repo'n 2 günlük; sabır + haftalık release ritmi + şablon = büyümenin formülü.

---

## 5. Tek cümlelik plan

**Önce:** golden test + LICENSE + main'e kod → **sonra:** 6 mikro-düzeltme (flag'li) → **sonra:** şablonlar/CONTRIBUTING/Releases/CI kapısı → **sonra:** topluluk + keşif → **en sonda:** canlı hafıza. Hiçbir adım, bir öncekinin güvenlik ağı olmadan atılmaz.
