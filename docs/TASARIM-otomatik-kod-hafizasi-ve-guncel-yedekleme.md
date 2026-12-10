# TASARIM — "Canlı Alt Yazı Kod Hafızası": Otomatik Toplama · GitHub'da Liste Liste Yedekleme · Herkese Otomatik Güncelleme

> **Soru:** Her türlü altyazı dosyasında, normal metnin dışında kalan **tüm kodları** araç
> otomatik kendi hafızasına alabilir, bunları **açık kaynaklı GitHub'a liste liste** yükleyip
> yedekleyebilir, böylece **hangi çevirmen/grup olursa olsun** tüm farklı kodlar sürekli
> yakalanıp **senkron, yedekli ve tüm kullanıcılar için otomatik güncellenir** şekilde çalışabilir mi?
>
> **Cevap: EVET — mümkün, hatta teknik olarak sandığından kolay.** Aşağıda kanıtı, emsal
> sistemleri, tam mimari ve nexus-panel'e giriş noktaları var.
> **Tarih:** 10 Aralık 2026 · Araştırma: derin web (3 doğrulama) + mevcut kod tabanı okuması

---

## 0. Neden mümkün? (3 gerçek)

1. **Yakalama noktası zaten kodda var:** `ass_tag_extractor.classify_block()` her `{...}` bloğunu
   `tag | comment | empty` diye sınıflandırıyor. "Bilinmeyen kod yakalama" için eklenmesi gereken
   sadece: *bilinmeyen/Comments ise normalizasyon + kaydet* — yeni bir motor yazmıyorsun, mevcut
   motorun **hafıza uzantısını** yazıyorsun.
2. **Yerel "hafıza" zaten var:** `ass_tags_database.py` (35 KB) + `ass_tag_reference.py` (25 KB).
   Bunlar şu an **statik**; sistem onları **canlı** yapacak.
3. **Dağıtım altyapısı bedava ve kanıtlanmış:** GitHub'ın ham dosya CDN'i
   (`raw.githubusercontent.com`) + ETag/304 (değişmediyse **ücretsiz**, rate limit'e sayılmaz) ile
   küçük JSON listelerini günde bir kez çekmek; toplama tarafına Supabase (bağlantın hazır)
   + GitHub Actions cron; hepsi ücretsiz katmanda çalışır.

---

## 1. Emsaller — bu fikrin dünyadaki karşılıkları

| Sistem | Ne yapıyor | Sana ne öğretiyor |
|---|---|---|
| **GitHub Linguist** (`languages.yml`) | Tek bir YAML "liste dosyası"; topluluk PR'la yeni dil/uzantı ekliyor; **kanıt zorunlu** (son 1 yılda ≥2.000 dosya, gerçek kullanım linki); GitHub staff her release'da herkese dağıtıyor; `heuristics.yml` ile çakışma çözümü | **Tam senin istediğin model:** liste dosyası + kanıt eşikli katkı + release ile herkese otomatik dağıtım [id:1](https://github.com/github/linguist/blob/master/CONTRIBUTING.md) [id:2](https://deepwiki.com/github-linguist/linguist/6.1-adding-languages) |
| **Raw JSON repo kalıbı** | Birçok proje "veritabanını" ayrı bir repo'da JSON olarak tutuyor; uygulama build'inde/açılışında `raw.githubusercontent.com/.../db.json` çekiyor, cache'liyor, repo değişince webhook tetikliyor | Veri = repo, kod = repo ayrımı; sürümleme ve yedekleme **git ile bedava** [id:4](https://bobmonsour.com/blog/fetch-raw-github/) |
| **ETag/304 polling** | İstemciler `If-None-Match` gönderir; değişiklik yoksa **304 boş yanıt** (GitLab'ın resmi polling dokümanı, GitHub API'de 304 rate limit'e sayılmaz) | Günlük "güncelleme var mı?" sorgusu **neredeyse sıfır maliyetli** [id:3](https://github.com/diffblue/gitlab/blob/master/doc/development/polling.md) [id:5](https://github.com/alrayyes/forge-dashboard/pull/408) |
| **Subtitle Edit'in format listesi** (380+) | Her release'da yeni formatlar eklenir, herkese gider | Senin sisteminin "elle güncellenen" versiyonu — sen **otomatik** yapacaksın (önceki araştırmamızdan) |
| **OxideAV/oxideav-ass** | Bilinmeyen tag'leri **opaque pass-through** olarak saklar, round-trip'te bozmaz | Bilinmeyen kodu *silmeden koruma* yaklaşımının modern örneği [id:1](https://github.com/OxideAV/oxideav-ass) |

**Önemli:** Altyazı dünyasında **kalabalık-tabanlı, otomatik toplanan bir kod/etiket kaydı
bulunmuyor** (Aegisub docs, nikse ASSA sayfası, quicklrc hep *statik*). Yani bu sistemi
yaparsan sektörde **ilk** olursun — alan araştırması boşluk doğruluyor.

---

## 2. Hedef davranış (senin tarif ettiğin şey, madde madde)

1. ✅ Araç, çevirdiği **her** dosyada metin dışındaki her şeyi (ASS override, inline comment,
   VTT cue settings, SRT HTML, `\N` benzeri marker'lar, grup imzaları) **otomatik yakalar**.
2. ✅ Yakalananlar **normalize edilip imzalara** dönüştürülür (içerik değil, **şekil**) ve yerel
   hafızaya yazılır.
3. ✅ Opt-in kullanıcılar bu imzaları **merkeze** iletir (toplama).
4. ✅ Merkez, GitHub'da **liste liste** JSON dosyaları olarak yayınlar ve yedekler (her liste = bir
   kategori).
5. ✅ Her kullanıcının aracı açılışta (günde 1) bu listeleri çeker, yerel hafızasına **merge** eder →
   "herkes için otomatik güncelleme".
6. ✅ Yeni bir çevirmen/grup (`{-ts}`, `{\blargh}`, `{{ç}}` neyse) ilk kez kullansa bile, imzası
   24 saat içinde merkeze düşer, bir sonraki güncellemede **herkesin aracında** tanınır.

---

## 3. Mimari — 3 düzlem

```
┌── A D A M  (her kullanıcı) ──────────────────────────────────────────┐
│  ass_tag_extractor.classify_block()                                  │
│     ├─ bilinen tag   → normal akış (zaten var)                       │
│     └─ bilinmeyen / comment / yeni şekil → [HATIRLA]                │
│          normalize(şekil) + sha1(imza) + sayaç + first/last_seen     │
│          (DİYALOG METNİ, dosya adı, style adı ASLA toplanmaz)        │
│  yerel hafıza: ass_tags_database  ←── merge ── [GÜNCELLE]           │
└──────────────┬──────────────────────────────────▲───────────────────┘
               │ POST (opt-in, günlük, sıkıştırılmış) │ GET + If-None-Match (günlük)
               ▼                                       │
┌── M E R K E Z (Supabase — bağın hazır) ──────────────┴───────────────┐
│  tag_reports tablosu: install_uuid, format, category, canonical,     │
│  pattern_hash, count, client_ver, seen_at                            │
│  → edge function: şema doğrulama, uzunluk sınırı, imza tekilliği     │
│  → (kötü niyetli veri için inceleme kuyruğu)                         │
└──────────────┬───────────────────────────────────────────────────────┘
               │ GitHub Actions cron (6 saatte bir)
               ▼
┌── G I T H U B  (açık kaynak + yedek + sürüm) ────────────────────────┐
│  repo: BlackDamage-Plugin/subtitle-tag-registry  (ayrı PUBLIC repo)  │
│  registry/                                                            │
│   ├── manifest.json          ← sürüm, tarih, dosya listesi, sha      │
│   ├── ass/known.json         ← bilinen tag imzaları (kategorili)     │
│   ├── ass/unknown.json       ← toplanan yeni imzalar (frekanslı)     │
│   ├── ass/group-marks.json   ← grup yorum imzaları: {-ts}, {-san}…   │
│   ├── srt/html-tags.json     ← <font>, <span>, entity kalıpları      │
│   ├── vtt/cue-settings.json  ← line:, align:, region:, <v>, <c>…     │
│   └── SCHEMA.md + .github/workflows/validate.yml (JSON-Schema CI)    │
│  her commit = git geçmişi = sonsuz yedek + geri dönüş                 │
└──────────────────────────────────────────────────────────────────────┘
```

### Neden ayrı PUBLIC repo (aynı repo DEĞİL)?
- nexus-panel **private** ise `raw.githubusercontent.com` kimliksiz çekilemez → ayrı public repo şart.
- Ayrı repo: registry'nin sürümü kod sürümünden **bağımsız** (`registry-v2026.12.10` gibi),
  PR'lar/inceleme kod PR'larını kirletmez, API limitleri ayrı sayılır.

---

## 4. "Yakalama" tasarımı — ne toplanır, ne ASLA toplanır

### Toplanan (imza = şekil, içerik değil)
| Kategori | Normalize örneği |
|---|---|
| Bilinmeyen ASS tag | `{\blargh5}` → **`\<name><int>`** + tag adı `blargh` |
| Bilinmeyen argüman şekli | `{\pos(12.5,7)}` → `\pos(<float>,<float>)` (bilinen tag, yeni şekil) |
| Grup yorum imzası | `{-ts}`, `{-san}`, `{bro wtf}` → **`{-<token>}`** (metin **alınmaz**, sadece desen) |
| Kapanmamış artık | `{\c&H00CCB1A5&` (satır sonu) → **`unclosed-color`** |
| SRT HTML | `<font color="#..">`, `<span style>` → kalıp |
| VTT | `line:90%`, `<v Speaker>`, inline `<00:01:15.500>` |
| Encoding tuhaflığı | cp1254 mojibake desenleri (opsiyonel, içerik yok) |

Her kayıt: `{format, category, canonical, arg_shape, hash, count, first_seen, last_seen,
client_ver}` — **metin yok, diyalog yok, dosya adı yok.**

### ASLA toplanan
- Hiçbir altyazı metni/diyaloğu ❌
- Dosya/serie/bölüm adı ❌ (style adları bile elenir — grup imzası çıkarılabilir)
- API key, kullanıcı hesabı ❌ — yalnızca **rastgele install UUID** (cihazda üretilir, PII değil)

> Gizlilik satırı: "Sadece sözdizimi imzaları ve sayaçlar gönderilir" — ayarlarda tek satırlık
> açıklama + **opt-in anahtarı** (varsayılan: kapalı ya da açıktan açığa sorulur).

---

## 5. Senkron & güncelleme akışı (günlük)

1. **Açılışta:** `manifest.json` çek (ETag'li). 304 → hiçbir şey yapma. 200 → sürüm değişmiş →
   listeleri indir → yerel `ass_tags_database`'e **merge** (canonical key üzerinde birleşim:
   `count = max`, `last_seen = max`, yeni imza → tanındı listesine).
2. **Çeviri sırasında:** extractor her bilinmeyen imzayı yerel hafızaya işler (sayaç +1).
3. **Opt-in ise:** son 24 saatin **fark** kayıtlarını (delta, sıkıştırılmış) merkeze POST et —
   her gün bir kez, ~KB'larca.
4. **Actions cron (6s):** Supabase'de birikenleri normalize/merge → JSON listeleri yaz → commit +
   `registry-vX.Y.Z` tag → (isteğe bağlı) GitHub Releases.
5. **Toplama-şehir promosyon kuralı (otomatik, Linguist tarzı kanıt):** bir bilinmeyen imza
   **≥3 farklı install_uuid** ve **≥20 toplam görülme** sayısına ulaşınca `unknown → known`
   kategorisine terfi eder (CI bunu doğrular). İnsan PR'si elle katkı için opsiyonel.

---

## 6. nexus-panel'e giriş noktaları (dosya dosya)

| Faz | Ne | Nerede | Tahmini |
|---|---|---|---|
| **F1 — Yerel toplayıcı** | `classify_block` sonucu `comment`/bilinmeyen tag ise imza üret + yerel DB'ye yaz; ayar anahtarı | `ass_tag_extractor.py` (extract yolu) + `ass_tags_database.py` + `settings.py` | 1 gün |
| **F2 — Merkez** | `tag_reports` tablosu + edge function (şema doğrulama, UUID, rate limit) | Supabase (bağlantın açık) | 1 gün |
| **F3 — GitHub yayını** | Actions cron: Supabase → normalize → `registry/*.json` commit + validate CI (JSON Schema) | Yeni public repo `subtitle-tag-registry` | 1 gün |
| **F4 — İstemci güncelleyici** | Açılış/günlük ETag çek + merge; çevrimdışıysa mevcut statik DB | `ass_reader` yanına yeni `registry_updater.py`; çağrı: panel açılışı | 1 gün |
| **F5 — Görünüm** | Ayarlar sayfası: "Kod Hafızası — X imza, son güncelleme: bugün, en yeni 10 imza" | `pages/settings.py` | yarım gün |

**Geri uyum:** İnternet yoksa / merkez kapalıysa → mevcut statik veritabanı aynen çalışır (offline fallback).

---

## 7. Riskler ve savunmalar

| Risk | Savunma |
|---|---|
| **Zehirleme/sahte imza** (birisi saçma imzalar yüklesin) | İstemci doğrudan GitHub'a **yazamaz**; yol Supabase'den geçer → şema doğrulama, imza uzunluk sınırı (örn. ≤64 karakter), install UUID rate limit, ≥3 kaynak promosyon kuralı, Actions'ta JSON-Schema CI |
| **Gizlilik şikâyeti** | Metin yok, opt-in, açık manifest ("ne toplanıyor" listesi), tek tuşla kapatma |
| **GitHub rate limit / maliyet** | raw + ETag/304; günde 1 istek/kullanıcı; manifest ~1 KB |
| **Çakışma / çift kayıt** | canonical key + sha1 hash ile birleşim; `count=max` |
| **Kod versiyonu ile registry uyumsuzluğu** | `manifest.json` → `min_client_version`; eski istemci listeleri okumaz, statik DB'de kalır |
| **Kullanıcı çevrimdışı** | Statik DB zaten gömülü; güncelleme **bonus**, şart değil |

---

## 8. Sonuç

- **Mümkün mü?** Evet — hem teknik (3 zaten mevcut parça: extractor, yerel DB, GitHub CDN)
  hem ekonomik (ücretsiz katmanlar) hem de **emesal** (Linguist, raw-JSON repo, ETag polling)
  açısından kanıtlı.
- **Altyazida benzeri var mı?** Yok — Aegisub/nikse/quicklrc statik; bu **otomatik, kalabalık
  tabanlı, sürekli senkron** yaklaşımı sektörde ilk olur.
- **"Hangi çevirmen olursa olsun" şartını karşılar mı?** Evet — her kullanıcı aynı zamanda
  **sensör** ve **tüketici**; ilk gün bilinmeyen olan kod, 24 saat içinde herkesin hafızasında.
- **Sıradaki adım:** F1'i (yerel toplayıcı) başlatmak — tek başına bile değerli: çeviri sırasında
  yakalanan her yeni imza en azından **yerel hafızaya** düşer, merkez kurulana kadar bile.
