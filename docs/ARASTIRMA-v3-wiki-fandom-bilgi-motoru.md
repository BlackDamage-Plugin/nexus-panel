# NEXUS Panel — Wiki/Fandom Bilgi Motoru v3
## ID-Çapalı, Karakter-Doğrulamalı, Sıfır-Çöp ve 4 Saniyelik Terim Toplama Motoru — Mühendislik Raporu & Uygulama Planı (ARENA AI #2)

> **Durum:** Araştırma + Mimari Tasarım (kod değişikliği YOK — onay sonrası uygulamaya geçilecek)
> **Girdi:** Arena AI #1 `VerifiedMediaIdentity` (kesin kimlik paketi)
> **Çıktı:** Onaylı mimari + dosya bazlı uygulama planı + test planı
> **Kapsam:** `glossary/` paketi (`wiki_api.py`, `slug.py`, `fetcher.py`, `builder.py`, `extended_lore_sources.py` + yardımcıları), `termbase/`, `glossary_prescanner.py`, `Sadece Çeviri/pages/glossary_page.py` entegrasyonu

---

## 0. Yönetici Özeti

Mevcut `glossary/` paketi çalışır durumda ama **üç temel mühendislik açığı** var:

1. **Tahmin-öncelikli keşif:** `find_wiki_slug()` içinde AI slug tahmini *deterministik Wikidata yolundan ÖNCE* çalışıyor. Bu, "sıfır tahmin" hedefinin tersi.
2. **Yumuşak doğrulama:** Karakter probe'ı skora *bonus* katıyor ama veto eşiği `0.0`'da — yanlış wiki bazı durumlarda geçebiliyor.
3. **Çöp veri:** Gerçek SAO cache'i (`swordartonline`) kanıtıyla: `characters` içinde `Aaaa`, `locations` içinde `1`, `2`, `100th Floor (Aincrad)`, `terminology` içinde `16.8.5`, `4koma Manga` — filtre yetersiz. Ayrıca `CATEGORY_GROUPS × 7 sonek ≈ 637 kategori sorgusu` soğuk başlatma bütçesini patlatıyor.

**Önerilen mimari (özet):** Arena AI #1'in `VerifiedMediaIdentity` paketini tek girdi kabul eden, **Wikidata çapası (P4073/P6262/P856 + sitelinks + P179 franchise tırmanışı)** ile wiki'yi *tahmin etmeden bulan*, adayları **matematiksel karakter kapısıyla** (tek HTTP isteği, `>=2` veya `>=%30` eşleşme) eleyen, terimleri **toplu MediaWiki sorgularıyla + agresif gürültü filtresiyle** çıkaran, aynı franchise'ın tüm sezonlarını **tek doğrulanmış franchise önbelleğinde** paylaşan ve **varsayılan kapalı / tek tıkla açılan** bir motordur.

**Performans sözleşmesi:** Soğuk başlangıç ≤ 4–6 sn (paralel fazlarla ~3,5–5 sn hedef), franchise önbellekten okuma < 20 ms (bellek-içi < 1 ms), PyInstaller frozen Windows `.exe` (`%LOCALAPPDATA%\NEXUS`) uyumlu, 403/429/timeout'a dayanıklı, sıfır yeni ağır bağımlılık (yalnızca `requests`).

**Ek kapsam (Bölüm 7 — PATF & Termbase):** Mevcut akışta 1.430 terim *tarama öncesi* 24 dev AI çağrısıyla (çağrı başına ~10-24 KB) çevriliyor; doğru sıra **"önce tara → sadece geçen ~15-40 yeni terimi ≤15'lik küçük partilerle (~4-6 KB) çevir → her 10 satırlık batch'e yalnızca o batch'in terimlerini enjekte et"** olmalı. Eşleştirme, iyelik (`Kirito's`), honorific (`-kun/-san/-sama`), çekim/çoğul (`Knights`, `Fairies`, `Swordsmen`) ve tireli/bitişik (`Full-Dive`/`FullDive`) farkında, O(n) ve R1-R7 yanlış pozitif kurallarıyla (`Art≠Party`, `Cat≠Category`, `Rath≠Wrath`, `Ice≠Alice`) yapılmalı.

---

## 1. Mevcut Durum Analizi (Kod Envanteri)

### 1.1 Dosya envanteri ve rolleri

| Dosya | Satır | Mevcut rol | Değerlendirme |
|---|---|---|---|
| `glossary/models.py` | 72 | `Candidate` dataclass, `REQUEST_TIMEOUT=4`, `HEADERS`, `_session_cache`, `_glossary_path()` | **Koru** (frozen path doğru: `user_root()/glossary/series_glossary.json`) |
| `glossary/cache.py` | 258 | Kanonik başlık cache'i, slug blacklist, `CATEGORY_GROUPS`, `_norm`/`_fuzzy` | **Koru + genişlet** (gürültü sözlükleri, kategori keşfi) |
| `glossary/resolver.py` | 351 | `resolve_media_details()` (offline DB + AniList + Jikan + Kitsu + TVMaze + TMDB), `find_wikidata_qid()` (haswbstatement) | **Sadeleştir:** kimlik işi Arena AI #1'e ait; burası fallback'e çekilmeli. `find_wikidata_qid` **korunmalı** (hızlı yol) |
| `glossary/slug.py` | 573 | `_make_slug_candidates`, `_check_wiki_and_get_real_slug`, `_verify_wiki_relevance`, **`_ai_find_wiki_slug` (OpenRouter)** | **Böl:** deterministik kısım `wiki_resolver`'a, AI kısım **son çare** olarak ayrılır |
| `glossary/titles.py` | 292 | Jikan/TVMaze/TMDB başlık varyantları (`_TRAVERSAL` sabiti burada) | **Fallback** (ID-çapalı yol başlığa ihtiyaç duymaz) |
| `glossary/characters.py` | 369 | Jikan/AniList karakter listesi | **Koru** (sezon filtresi için gerekli) |
| `glossary/wiki_api.py` | 371 | `candidates_from_wikidata` (P4073/P6262 + 2 seviye traversal), `slugify`, `candidates_from_fandom_search`, `verify()`, `probe_pages()`, `find_wiki_slug` (orkestratör) | **Yeniden yaz** (aşağıda §3–§4) |
| `glossary/fetcher.py` | 480 | Kategori hasadı, `canonicalize`, `_fetch_term_summaries`, `_fetch_all_terms` | **Yeniden yaz** (batched sorgular + gürültü filtresi §5) |
| `glossary/store.py` | 320 | `series_glossary.json` cache (atomic write ✓), `_is_fresh` (TTL 30g / not-found 1g + recentchanges) | **Şemayı v3'e taşı** (franchise + sezon katmanı §6) |
| `glossary/builder.py` | 803 | `build_glossary`, `get_prompt_terms` (Jikan sezon filtresi, kalite kapısı, noise pattern'lar, 6 fallback katmanı), `get_prompt_injection`, `get_merged_injection` | **Orkestratör olarak koru**, fallback katmanları sadeleşir |
| `glossary/extended_lore_sources.py` | 967 | İzole çoklu kaynak: wiki.gg/Miraheze/Fandom/AniList/Jikan/Wikipedia → `SelectableContextBundle` (checkbox'a hazır!) | **Koru** — zaten §7 ve §8'in çekirdeği; `mw_client` ile birleştirilir |
| `glossary_prescanner.py` | — | PATF: diyalogda gerçekten geçen terimleri filtreler (%65-80 prompt küçültme) | **Koru** (son faz entegrasyonu) |
| `fandom_glossary.py` | — | Geriye dönük import shim | **Koru** (kırılan import yok) |

### 1.2 Tespit edilen 8 kritik sorun (kanıtlarıyla)

**S1 — AI-öncelikli keşif (sıfır tahmin ihlali).** `wiki_api.find_wiki_slug()` adım sırası: (0) manuel override → (1) **AI slug tahmini** → (2) mekanik (Wikidata + slugify + unified-search). Deterministik ID yolu *ikinci sırada*. AI hata yaparsa `_verify_wiki_relevance` ile savunulmaya çalışılıyor ama mimari ters.

**S2 — Karakter kapısı yumuşak.** `verify()` içinde `probe_pages()` oranı `>=0.5` → `+0.25` bonus; veto yalnızca `ratio == 0.0`. `ratio=0.2` (8 karakterden 1) gibi zayıf durumlar bonusla geçebilir. Görev `>=2` **veya** `%30+` *hard gate* istiyor.

**S3 — Çöp veri (kanıt: `glossary/series_glossary.json`, `swordartonline`).**
```
characters   521 → 'Aaaa', 'Afasys' (oyun özgün), 'Absolute Sword' (unvan!)
organizations 164 → 'Ahn Si-eun' (karakter!), 'Aiko Konno' (karakter!)
locations    203 → '1', '2', '100th Floor (Aincrad)'
terminology  834 → '16.8.5', '4koma Manga', 'A Murder Case in the Area' (bölüm adı!)
```
Kategoriler arası sızıntı, sayısal başlıklar, bölüm/manga sayfası kirliliği. `get_prompt_terms`'deki `_NOISE_PATTERNS` (finans/şirket) bu sınıfları yakalamıyor.

**S4 — Kategori fan-outu bütçeyi patlatıyor.** `CATEGORY_GROUPS` = 91 kategori adı × 7 sonek (`""`, `(Anime)`, `(Manga)`, ...) ≈ **637 (grup, kategori) çifti**; `_fetch_all_terms` Phase-1'de hepsini sorguluyor (16 thread). Boş kategoriler bile bir HTTP isteği. 637 istek × ~200 ms / 16 ≈ **8–12 sn** — 4 sn bütçesinin 2-3 katı. `list=allcategories&acprefix=` ile kategorinin *var olup olmadığı* 10-15 istekte öğrenilebilir.

**S5 — Çift fazlı kategori detayı.** `_query_category_with_details` önce `generator=categorymembers`, sonra ayrı isteklerle `prop=categories` (40'lı batch). Tek istekte `generator=categorymembers&prop=categories|pageprops|redirects` mümkün (MediaWiki generator + property birleşimi belgeli: [4](https://www.mediawiki.org/wiki/API:Query)).

**S6 — Sezon önbelleği mantıksız kopyalama.** `build_glossary` adım 6.5: aynı slug'lı herhangi bir cache entry'si *olduğu gibi* kopyalanıyor (sezon filtresi yok). `store._load_cache` dedupe'u ise aynı slug'da "çok terimli olanı" tutup sezon overlay'lerini **silebilir**. Franchise paylaşımı iyi fikir ama şema bunu taşımıyor.

**S7 — `resolve_media_details` ikinci bir kimlik motoru.** AniList→Jikan→Kitsu→TVMaze→TMDB zinciri, `media_id/` (Arena AI #1) ile örtüşüyor. İki kaynaktan farklı sonuç gelirse wiki keşfi zehirlenir. Tek doğruluk kaynağı: `VerifiedMediaIdentity`.

**S8 — Küçük tutarsızlıklar.** `_parse_fandom_id` hem `wiki_api.py` hem `titles.py`'de tanımlı; `fandom_blacklist.json` kök + `glossary/` altında iki kopya; timeout'lar tutarsız (`REQUEST_TIMEOUT=4` ama `wiki_api`/`slug` içinde `timeout=8/10/15`); `_verify_wiki_relevance` 3 ayrı HTTP çağrısı yapıyor.

---

## 2. Hedef Mimarî — Genel Bakış

### 2.1 Veri akışı (soğuk başlangıç)

```
Arena AI #1: VerifiedMediaIdentity
  (canonical_title, franchise_title, media_type, year, season, episode,
   anilist_id, mal_id, tmdb_id, imdb_id, wikidata_qid, main_characters[5-15])
        │
        ▼
┌─ F1: ANCHOR (glossary/wd_anchor.py) ────────────────────────────┐
│  QID (varsa hazır) → wbgetentities/SPARQL tek sorgu:            │
│  P4073 (Fandom wiki ID) · P6262 (Fandom makalesi) · P856        │
│  sitelinks(enwiki,trwiki) · P179/P361/P144 → franchise kökü     │
└───────────────┬─────────────────────────────────────────────────┘
                ▼
┌─ F2: WIKI ADAY KÜMESİ (glossary/wiki_resolver.py) ─────────────┐
│  A: P4073 slug → {slug}.fandom.com        [güçlü çapa, 0.95]   │
│  B: P856 → wiki.gg / miraheze / resmi wiki [güçlü çapa, 0.90]  │
│  C: sitelinks → Wikipedia EN/TR           [terminoloji kaynağı] │
│  D: slugify-probe + unified-search        [yalnızca fallback]   │
└───────────────┬─────────────────────────────────────────────────┘
                ▼
┌─ F3: KARAKTER KAPISI (glossary/char_gate.py) ───────────────────┐
│  Tek istek: action=query&titles=Char1|Char2|...&redirects=1     │
│  KURAL: H>=2 veya H/N>=0.30 → KABUL; H=0 → RED (asla kabul yok)│
│  Yalnızca D-kaynaklı adaylar için ZORUNLU (A/B için sanity check)│
└───────────────┬─────────────────────────────────────────────────┘
                ▼
┌─ F4: TERİM HASADI (glossary/fetcher.py v2) ─────────────────────┐
│  allcategories ile kategori keşfi → generator=categorymembers    │
│  + prop=categories|pageprops|redirects (tek istek)               │
│  → GÜRÜLTÜ FİLTRESİ (§5) → rvsection=0 infobox+özet batch       │
└───────────────┬─────────────────────────────────────────────────┘
                ▼
┌─ F5: FRANCHISE ÖNBELLEK (glossary/store.py v3) ─────────────────┐
│  franchises/{wiki_slug}.json   → tüm sezonlar paylaşır           │
│  seasons/{stable_key}.json     → sezon aktif terim katmanı       │
└───────────────┬─────────────────────────────────────────────────┘
                ▼
   get_prompt_terms → PATF prescanner → prompt enjeksiyonu
   glossary_page → checkbox UI (SelectableContextBundle kalıbı)
```

### 2.2 Arena AI #1 ile arayüz sözleşmesi

```python
@dataclass(frozen=True)
class VerifiedMediaIdentity:          # Arena AI #1 çıktısı — TEK girdi
    canonical_title: str
    franchise_title: str              # "Sword Art Online" — F1 franchise tırmanışını kısaltır
    media_type: str                   # anime | series | movie | donghua | kdrama
    year: int | None
    season: int | None
    episode: int | None
    anilist_id: int | None
    mal_id: int | None
    tmdb_id: int | None
    imdb_id: str | None
    wikidata_qid: str | None          # ← QID varsa F1'de 1 HTTP tasarrufu
    main_characters: list[str]        # 5–15 kesin ana karakter (F3 probe'ı)
```

**Kural:** `glossary/` bu nesneyi *tüketir*, asla yeniden tahmin etmez. `resolve_media_details()` yalnızca identity yoksa (manuel "hızlı dene" modu) devreye girer ve sonucu `title:` anahtarıyla cache'ler.

---

## 3. BÖLÜM 1 — ID-Çapalı Wiki Keşfi (Sıfır Tahmin)

### 3.1 Wikidata özellik haritası (doğrulanmış)

| Property | Ad | Kullanım | Doğrulama |
|---|---|---|---|
| `P8729` | AniList anime ID | ID→QID ters arama | [1](https://www.wikidata.org/wiki/Property:P8729) (formatter `https://anilist.co/anime/$1`, single-value) |
| `P4086` | MyAnimeList anime ID | ID→QID ters arama | [2](https://www.wikidata.org/wiki/Property_talk:P4086) (7.1k kullanım, anime/film/OVA) |
| `P4947` | TMDB movie ID | ID→QID (film) | [1](https://www.wikidata.org/wiki/Property_talk:P4947) (`https://www.themoviedb.org/movie/$1`) |
| `P4983` | TMDB TV series ID | ID→QID (dizi) | [2](https://github.com/wa8eem/wikidata-identifier-extractor/blob/main/docs/GUIDE.md) (özellik tablosu) |
| `P345` | IMDb ID | ID→QID (`tt...`) | [2](https://github.com/wa8eem/wikidata-identifier-extractor/blob/main/docs/GUIDE.md) |
| `P4073` | **Fandom wiki ID** | **Wiki subdomain'ini doğrudan verir** (`swordartonline`; dil altı: `es.slug`) | [2](https://lists.sr.ht/~cadence/breezewiki-discuss/%3CCAEk1+xSg+SVt=CzhFA7VWmQ54y-PPRKbTc+01Cji2ZsYkoE7CA@mail.gmail.com%3E) (format tanımı), gerçek kullanım örneği [1](https://www.wikidata.org/wiki/Special:EntityData/Q123755676.n3) |
| `P6262` | **Fandom makalesi** | `slug:Sayfa_Adı` — seri ana sayfası/seed terim | [2](https://lists.sr.ht/~cadence/breezewiki-discuss/%3CCAEk1+xSg+SVt=CzhFA7VWmQ54y-PPRKbTc+01Cji2ZsYkoE7CA@mail.gmail.com%3E) |
| `P856` | Resmi web sitesi | wiki.gg / miraheze / resmi wiki URL keşfi | (P1343 yerine Fandom'a önerilen kanal; bkz. [3](https://www.wikidata.org/wiki/Property_talk:P1343)) |
| `P179` | part of the series | **Sezon → franchise kökü** tırmanışı | [2](https://github.com/wa8eem/wikidata-identifier-extractor/blob/main/docs/GUIDE.md) (ör: sezonun ana seriye bağlanması) |
| `P361` / `P144` | part of / based on | Yedek tırmanış (anime → manga franchise'ı) | genel Wikidata modeli |
| `sitelinks` | enwiki / trwiki | Wikipedia EN→TR `langlinks` ile resmi Türkçe karşılıklar | — |
| `P5646` / `P1985` | AniDB / ANN anime ID | Bonus ters arama (dar kapsama) | [3](https://github.com/anime-db/anime-db-plugins/issues/299) |

### 3.2 QID bulma — iki adımlı, her ikisi de tek HTTP

**Yol A — `haswbstatement` hızlı arama** (mevcut `find_wikidata_qid` korunur, ~200 ms/ID):

```
GET https://www.wikidata.org/w/api.php
  ?action=query&list=search&format=json&formatversion=2
  &srsearch=haswbstatement:P8729=11757        # anilist_id
```

Öncelik sırası: `P8729` → `P4086` → `P4983`/`P4947` (media_type'a göre) → `P345`. İlk tutan döner.

**Yol B — tek SPARQL ile her şeyi çek** (tüm ID'ler eldeyken tercih; ~400-800 ms):

```sparql
SELECT ?item ?fandom ?article ?series ?enwiki ?trwiki WHERE {
  VALUES (?prop ?val) {
    (wdt:P8729 "11757") (wdt:P4086 "2001")
    (wdt:P4983 "1399") (wdt:P4947 "27205") (wdt:P345 "tt1375666")
  }
  ?item ?prop ?val .
  OPTIONAL { ?item wdt:P4073 ?fandom }
  OPTIONAL { ?item wdt:P6262 ?article }
  OPTIONAL { ?item wdt:P179 ?series }
  OPTIONAL { ?article_en schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?enwiki }
  OPTIONAL { ?article_tr schema:about ?item ; schema:isPartOf <https://tr.wikipedia.org/> ; schema:name ?trwiki }
} LIMIT 5
```

> Not: `VALUES` ile tek istek; her ID ayrı `UNION` ile 12 sn'ye çıkabiliyorken `VALUES` tek sorgu kalır (alan deneyimiyle uyumlu: [5](https://github.com/benevi/kultura/pull/286) — aynı işi yapan sistem `OPTIONAL`+`VALUES` ile 0,3-0,4 sn'ye iniyor). WDQS erişilemezse Yol A + `wbgetentities` ile de tamamlanabilir.

**Yol C — QID biliniyorsa (identity'den geldiyse) tek `wbgetentities`:**

```
GET https://www.wikidata.org/w/api.php
  ?action=wbgetentities&ids=Q201593&props=claims|sitelinks|labels
  &languages=en|tr&format=json&formatversion=2
```

Çıkarılan alanlar: `P4073` (birden çok olabilir — dil varyantları), `P6262`, `P856`, `sitelinks.enwiki/trwiki`, `P179`.

### 3.3 Franchise tırmanışı (sezon/devam serisi problemi)

**Problem:** `Sword Art Online: Alicization` ayrı bir Wikidata maddesi (kendi `P8729`'u var) ama tek doğru wiki `swordartonline.fandom.com` franchise'ına ait; `Attack on Titan Final Season` kendi QID'siyle gelir, wiki yine `attackontitan`'dır.

**Algoritma (bounded BFS, max 3 sıçrama):**

```
franchise_roots(qid) =
  BFS(qid, edges = P179 (part of the series) ∪ P361 (part of) ∪ P144 (based on),
      max_depth=3, max_nodes=8)
  → sırala: P4073'ü OLAN düğümler önce; label'ı franchise_title ile fuzzy (mevcut _fuzzy) ≥ 0.6 olan önce
  → ilk P4073'lü düğüm = franchise kökü (cache: qid → root_qid)
```

Ayrıca ters yön: kökten kardeş sezonları bulmak için `?s wdt:P179 ?root` (SPARQL `P527 has part` de kullanılır) — mevsim/sezon listesi UI'da gösterilir.

**Çıktılar:**
1. `franchise_key = root_qid` (örn. `wd:Q146864`) → franchise önbellek anahtarı (§6).
2. Kökün `P4073`'ü → **tek gerçek wiki**.
3. `franchise_title` doğrulaması: kök label'ı ↔ identity.franchise_title fuzzy ≥ 0.6; değilse tırmanış şüpheli → F3 kapısı zorunlu.

### 3.4 Aday wiki kümesinin kurulması (öncelik kodları)

| Kod | Kaynak | Güven | Kapı zorunlu mu |
|---|---|---|---|
| **A** | `P4073` (kökten veya kendinden) | 0.95 | Hayır (sanity check yeterli) |
| **B** | `P856` URL'lerinden `*.wiki.gg` / `*.miraheze.org` / `*wiki*` host | 0.90 | Hayır (host kanıtı var) |
| **C** | `sitelinks` enwiki/trwiki | 0.70 (terminoloji kaynağı olarak) | Hayır |
| **D** | slugify-probe + Fandom unified-search | 0.55–0.85 | **EVET — karakter kapısı** |

Dil varyantı: mevcut `pick_language_variant` (interwikimap → `tr/api.php`) korunur; `P4073` dil-prefiksli (`es.slug`) ise `_parse_fandom_id` (birleştirilmiş tek kopya) çözer.

`overrides.json` mekanizması korunur (kullanıcı onayıyla üstünlük — §8 UX).

### 3.5 Sıfır tahmin garantisi

- Wiki adayı **yalnızca** kimlik ID'lerinden türetilir; başlık slugify'ı **yalnızca D yolunda** (ID'ler boşsa) çalışır.
- AI (`_ai_find_wiki_slug`) **yalnızca** A–D'nin tamamı boşsa ve kullanıcı "AI yedeği"ni açtıysa çağrılır; çıktısı **her zaman** F3 kapısından geçer (mevcut `_verify_wiki_relevance` + karakter kapısı ikilisi).
- Her aday `source` etiketi (`wikidata-p4073` / `wikidata-p856` / `slugify-probe` / `unified-search` / `ai`) cache'e yazılır — UI'da "bu wiki nereden geldi" şeffaflığı.

---

## 4. BÖLÜM 2 — Karakter Çapraz Doğrulama Kapısı (Sıfır Yanlış Wiki)

### 4.1 Formal kural

Girdi: aday wiki `api_base`, `main_characters` (N adet, 5–15; N<5 ise identity'nin tüm karakterleri), `name_variants()` (Japon sıra tersi: `Godou Kusanagi` ↔ `Kusanagi Godou`).

**Tek HTTP isteği** (MediaWiki `titles` limiti 50/istek — doğrulandı: [1](https://www.mediawiki.org/wiki/API:Query)):

```
GET {api_base}/api.php?action=query&format=json&formatversion=2
    &titles=Char1|Char1 Surname|Surname Char1|Char2|...   (≤ 20 ad)
    &redirects=1                                          # takma ad yönlendirmeleri otomatik
```

```
H = normalize(bulunan sayfa sayısı)      # redirect'le çözülenler dahil (takma ad = isabet!)
N = benzersiz karakter sayısı
```

**Karar tablosu (hard gate):**

| Durum | Karar |
|---|---|
| `H = 0` | **RED — asla kabul etme** (blacklist'e yaz, 1 gün TTL) |
| `H >= 2` **VEYA** `H/N >= 0.30` | **KABUL** |
| `H = 1, N >= 3` | **PROVISIONAL** — yalnızca `characters` grubu, limit 10, UI'da sarı rozet + "wiki doğrulanamadı" notu |
| `H >= 2` ama `H/N < 0.30` (N ≥ 8) | **PROVISIONAL** (büyük franchise wiki'lerinde sezon altı kirlenmesi şüphesi) |

Ek ağırlıklandırma (kabul skoru içine, veto yerine geçmez):
- `H >= 0.5·N` → `+0.10` güçlü kanıt bonusu.
- Nadir terim probe'ı (bölüm özgü terimlerden 2-3 adet, `titles=` ile aynı istekte) `>0` → `+0.05`.
- Crossover blocklist (`CROSSOVER_BLOCKLIST`: `hero`, `villains`, `vsbattles`, ... — mevcut regex korunur) → **mutlak veto** (`-1.0`).

### 4.2 Uç vakalar (görev gereği)

1. **Tek karakterli film** (N ≤ 2): `H/N >= 0.30` zaten `H >= 1` demek; ayrıca `P6262`'nin film sayfasına eşleşmesi veya `rare_terms` isabeti iste (yanlış tek-karakterli wiki riskine karşı ikinci kanıt).
2. **Yeni çıkan anime** (wiki < 2 hafta / < 30 sayfa): kapıdan geçemeyen aday **provisional** olur; `extended_lore_sources` (AniList/Jikan/Wikipedia) bundle'ı devreye girer — **yanlış wiki kabul edilmez**, sadece doğrulanabilir kaynaklardan terim gelir. UI: "Wiki henüz olgunlaşmamış — Wikipedia/AniList terimleri gösteriliyor".
3. **K-drama / donghua:** aday wiki yerelleştirilmiş adlar kullanabilir (`redirects=1` + `name_variants` + son çare `list=search&srsearch=intitle:"Ad"` = zayıf isabet ×0.5 ağırlık). TMDB cast Latin adları → wiki sayfa adları eşleşmesinde NFKD + diakritik-strip (mevcut `_norm`).
4. **Franchise wiki'leri** (Fate gibi tüm seriyi kapsayan): sezon karakterlerinin `%30`'u wiki'de olmalıdır; büyük N'de (`N ≥ 8`) `H/N < 0.30` → provisional (yalnızca eşleşenler).
5. **İsim biçimi:** `Last, First` ↔ `First Last` (Jikan `name, surname` ayrımı mevcut `characters.py`'de var), tek isimli takma adlar (`Asuna` → `Asuna Yuuki` redirect'le yakalanır).

### 4.3 Kanıt kayıt zinciri (şeffaflık)

`verification/{wiki_slug}.json`:
```json
{
  "wiki": "swordartonline",
  "decision": "accepted",
  "probed": 8, "hits": 7, "ratio": 0.875,
  "evidence": [{"name": "Kirito", "pageid": 123, "resolved": "Kazuto Kirigaya"}],
  "source": "wikidata-p4073",
  "at": "2026-12-14T12:00:00Z"
}
```
UI bu dosyayı "Neden bu wiki?" panelinde gösterir; `glossary_page` rozetleri buradan beslenir.

---

## 5. BÖLÜM 3 — Sıfır-Çöp Terim & İnfobox Çıkarımı

### 5.1 Kategori keşfi (S4'ün çözümü) — ~10 istek

Sıradaki 637 sorguluk fan-out yerine:

```
GET api.php?action=query&list=allcategories&acprefix=Char&aclimit=500   (~10 prefix:
   Char, Main, Major, Support, Protag, Org, Group, Fact, Guild, Loc, Place,
   World, Item, Weapon, Skill, Abil, Magic, Tech, Term, Gloss ...)
```

Dönen kategori adları mevcut `CATEGORY_GROUPS` kalıpları + çok dilli karşılıkları (`Personajes`, `キャラクター`, `登場人物`, ...) ile eşleştirilir; **sadece var olan kategoriler** sorgulanır. (Tipik anime wikisi: 200-800 kategori, 10-15 prefix isteğinde listelenir.)

### 5.2 Toplu (batched) hasat — istek matematiği

| İş | Sorgu | Batch |
|---|---|---|
| Kategori üyeleri + kategorileri + sayfa özellikleri | `generator=categorymembers&gcmtitle=Category:X&gcmtype=page&gcmnamespace=0&gcmlimit=500&prop=categories|pageprops|redirects&redirects=1&cllimit=max` | **1 istek / kategori** (üye + kategoriler + pageprops + redirect çözümleme **aynı yanıtta** — [4](https://www.mediawiki.org/wiki/API:Query): "combine the two API calls into one by using generator") |
| Kanonikleştirme + alias hasadı | `prop=redirects` (yukarıdakiyle birleşik) + `canonicalize()` (mevcut) | 50 başlık/istek |
| İnfobox + lead (özet) | `prop=revisions&rvprop=content&rvslots=main&rvsection=0` | **50 başlık/istek** (`rvsection=0` = ilk başlığa kadar olan kısım = infobox + lead!) |

> `prop=extracts` alternatifi: `exlimit` **maks 20** ([2](https://hyperresearch.ai/guides/wikipedia-api)) — 50'lik `rvsection=0` wikitext batch'i ondan verimli ve infobox ham wikitext'i verir. Karar: **wikitext yolunu kullan**, `extracts` yalnızca Wikipedia kaynağında (§7).

**Toplam (300 terimli wiki):** ~10 keşif + ~8 kategori + ~6 özet ≈ **24 HTTP isteği**; 6-yollu paralellikle ≈ **1,5–2,5 sn**. (Mevcut yapıda ~650+ istek.)

### 5.3 İnfobox çıkarımı (ham wikitext'ten)

İki Fandom infobox sözdizimi de desteklenir (regex tabanlı, `re` ile — yeni bağımlılık yok):

```
{{Infobox character
 | name = Asuna
 | jpn = 結城明日奈 (ゆうき あすな)      → native_name
 | aka = Asuna the Flash                → aliases[]
 | gender = Female                      → gender
 | affiliation = Knights of the Blood    → groups[]
 | occupation = ...
}}
<data source="japanese"><label>Japanese</label><value>...</value></value></data>   # Portable Infobox
```

Alan eşlemesi: `name/jpn/japanese/ja-kanji/kanji` → `native_name`; `aka/alias/nicknames/title` → `aliases`; `gender/sex`; `affiliation/organization/guild/team/group` → `groups`; `first/role/occupation` → `role`. Çıktı `metadata[title]["infobox"] = {...}` ve `SelectableContextItem.native_name/suggested_tr` alanlarına akar (şema hazır: [extended_lore_sources.SelectableContextItem](../glossary/extended_lore_sources.py)).

### 5.4 Agresif gürültü filtresi (hedef: %99,9 isabet)

Katmanlı eleme — her terim en az bir pozitif kanıt (whitelist kategori veya infobox) taşımak **zorunda**:

| Katman | Kural | Öldürdüğü çöp örneği |
|---|---|---|
| **L1 Başlık regex** | `^\d+([\.\d+]*)?$` (sayısal), `^List of\b`, `\b(OST\|Soundtrack\|Album\|Song\|Discography)\b`, `\b(Volume\|Chapter\|Episode\|Chapter\s*\d+|Episode\s*\d+)\s*(\(\w+\))?$`, `\b(Gallery\|Images\|Image Gallery\|Merchandise\|Figures\|Cosplay)\b`, `\b(Voice Actors?\|Seiyuu\|Staff\|Cast\|CV)\b`, `\b(Disambiguation\|Stub)\b`, `\b(Opening\|Ending\|Insert Song\|Theme)\b`, `\b(Game\|Video Game\|Mobile Game\|Collab)\b` (listeleri) | `1`, `16.8.5`, `4koma Manga`, `A Murder Case in the Area` (bölüm), OST sayfaları |
| **L2 Sayfa özellikleri** | `pageprops` içinde `disambiguation` → RED; ns ≠ 0 → RED; `_SUBPAGE_BLOCKLIST_RE` (mevcut: `/Relationships\|Gallery\|History\|Quotes\|Trivia...`) → RED | anlamlar ayrımı sayfaları |
| **L3 Kategori çapraz kontrol** | Sayfa **en az bir** pozitif kategoride (`Category:Characters` ağacı, `Locations`, `Organizations`, `Skills/Abilities/Magic/Techniques`, `Items/Weapons`, `Terminology/Glossary`) + negatif kategoride değilse RED. Negatif: `cast, crew, actor, actress, director, producer, writer, staff, seiyuu, voice actor, real people, births, deaths, albums, songs, music, volumes, chapters, episodes, games, merchandise, images, galleries` (mevcut `_query_category_with_details` cast/crew filtresi genişletilir) | `Aiko Konno` (karakterin organizasyona sızması: kategori çapraz kontrolüyle `Characters`'ta olmayan org terimi elenir), `Aaaa` (`Category:Non-Canon` + `Game-Original` → düşük güvenli alt liste) |
| **L4 Biçim** | uzunluk 2–60 (mevcut), **en az 1 harf** içerme, tek harf/emoji/saf noktalama RED, `Category:Disambiguation` RED | `1`, `2` |
| **L5 Kanonik** | `canonicalize()` + `_norm` dedupe (mevcut); alias'lar yalnızca redirect'ten (uydurma yok) | çift kayıtlar |
| **L6 Puanlama** | `infobox var` +3, `Characters` ana kategorisi +2, `redirect sayısı ≥ 3` +1 (popüler terim), `Non-Canon/Game-Original` −2 → eşik 0 altı: liste dışı (silinmez; `low_confidence` alt listesine) | aradaki gri bölge |

`Category:Non-Canon`, `Game-Original Characters` gibi gruplar **silinmez**, `metadata[title]["flags"]=["non-canon"]` ile işaretlenir; prompt'a varsayılan girmez, checkbox'ta "Non-canon dahil et" ile açılır (§8).

### 5.5 Kategori grubu keşfi — doğru grup eşlemesi

Mevcut `CATEGORY_GROUPS` (91 adet) korunur + genişletilir; kategori→grup eşlemesi **önce en spesifik kalıp** (ör. `Category:Sword Skills` → `skills`), çakışmada üste kategori değil **sayfanın en sık kategorisi** karar verir (L3'teki çapraz kontrolle birlikte `Ahn Si-eun` sızıntısı imkânsız hale gelir). Bölüm/arc kategorileri (`Story_Arcs`, `Arcs`) `terminology`'den **çıkarılır** (bölüm adı kirliliğinin kaynağı — kanıt: S3) ve `episode_notes` alt listesine taşınır (yalnızca `episode` verisi varsa, `extended_lore_sources._episode_relevance` mantığıyla).

---

## 6. BÖLÜM 4 — Hız, Paralellik ve Franchise Bazlı Kalıcı Önbellek

### 6.1 Zaman bütçesi (soğuk başlangıç ≤ 4–6 sn)

| Faz | İçerik | Süre (hedef) | Paralellik |
|---|---|---|---|
| F1 Çapa | SPARQL tek sorgu / wbgetentities | 400–800 ms | 1 istek |
| F2 Aday | P4073/P856 → api.php probe (siteinfo) | 150–300 ms | 2-3 aday paralel |
| F3 Kapı | `titles=` karakter probe | 150–250 ms | 1 istek (aday başına) |
| F4a Kategori keşfi | `allcategories` prefix | 300–500 ms | 10 istek, 4-yollu |
| F4b Hasat | generator+prop batch | 800–1500 ms | 6-yollu |
| F4c İnfobox/özet | rvsection=0, 50'lik batch | 500–1000 ms | 6-yollu |
| F5 Filtre+Yaz | L1-L6 + atomic cache yaz | < 100 ms | — |
| **Toplam** | | **≈ 2,3–4,5 sn** | deadline 6 sn |

Deadline mekaniği: her faz `deadline_monotonic()` ile süre alır; 6 sn dolarsa eldeki tamamlanmış gruplar `partial: true` ile cache'lenir, eksik gruplar arka planda (UI "eksik terimler tamamlanıyor") devam eder. `extended_lore_sources.run_with_deadline` deseni zaten mevcut — genelleştirilir.

### 6.2 Önbellek şeması v3 (`user_root()/glossary_cache/`)

```
glossary_cache/
├── index.json                  # stable_key → {franchise_key, wiki_slug, status}
├── franchises/
│   └── wd_Q146864.json         # FRANCHISE ANA VERİSİ (tüm sezonlar paylaşır)
│       { "wiki": "swordartonline", "source": "wikidata-p4073",
│         "anchor": {"qid": "Q146864", "p4073": "swordartonline", "enwiki": "...", "trwiki": "..."},
│         "verification": {...}, "terms": {...}, "metadata": {...},
│         "fetched_at": "...", "wiki_last_modified": "..." }
├── seasons/
│   └── anilist_11757_s2.json   # SEZON KATMANI: aktif terim kimlikleri + sezon karakter seti
│       { "franchise_key": "wd_Q146864", "season": 2,
│         "active": {"characters": [...], "skills": [...]}  # franchise terim adları (ID'ler)
│         "season_cast": ["Yuuki Asuna", ...], "fetched_at": "..." }
└── verification/
    └── swordartonline.json     # §4.3 kanıt dosyası
```

**Sezon paylaşımı (S6 çözümü):** `SAO S1 / II / Alicization / Film` → hepsi `wd_Q146864.json`'ı okur; sezon dosyası yalnızca *o sezonda geçen* terimleri `active` listesine alır. `build_glossary` adım 6.5'teki "kopyala" yerine **franchise referansı** yazılır (`entry = {"franchise_ref": "wd_Q146864", "season_layer": ...}`). `store._load_cache` dedupe'u franchise dosyalarına dokunmaz (eski `series_glossary.json` otomatik migrasyonla v3'e taşınır; `wiki` slug'ı bilinen kayıtlar `franchises/` altına yazılır).

**Sezon aktifleştirme kaynakları (birleşim):**
1. `VerifiedMediaIdentity.season` + Arena AI #1 sezon karakterleri (varsa),
2. `characters._jikan_get_characters(season_title)` (mevcut, korunur),
3. Bölüm senaryosu terim eşleşmesi (PATF corpus'u — zaten `glossary_prescanner` topluyor): `episode` verisi varsa aktif terimler `season_cast ∪ dialogda geçenler` ile sınırlandırılır.

### 6.3 Hız hedefleri

| Yol | Hedef | Mekanizma |
|---|---|---|
| Oturum içi (2. çağrı) | **< 1 ms** | `_session_cache` (mevcut) |
| Disk franchise cache | **< 20 ms** | Franchise başına tek JSON (tipik 100-400 KB); `json.load` ≈ 5-15 ms. (5,7 MB'lık tek dosya `series_glossary.json` bu hedefi karşılamaz — paylaştırma zorunlu.) |
| Soğuk | 4-6 sn | §6.1 |
| Not-found | 1 gün TTL | mevcut `NOT_FOUND_TTL_DAYS` korunur |

### 6.4 Dayanıklılık (403/429/timeout) + Windows/PyInstaller

- **Retry:** her HTTP çağrısında 2 tekrar, üstel geri çekilme (250 ms → 1 s) + jitter; `429`'da `Retry-After` başlığına uy; `5xx`/timeout → tekrar; `403` → **o host için 60 sn devre kesici** (circuit breaker, host bazlı).
- **Wikimedia nezaketi:** `maxlag=5` parametresi (WDQS/Wikipedia), `User-Agent` açık ve iletişimli (mevcut `HEADERS` yerine `NEXUS-Panel/0.1 (+github.com/BlackDamage-Plugin/nexus-panel)` — Fandom/Wikimedia politikası gereği).
- **Timeout bütçesi:** sabit `REQUEST_TIMEOUT=4` korunur ama *faz deadline'ı* üst kontrol olur; `slug.py` içindeki 8/10/15 sn'lik dağınık timeout'lar 4'e indirilir.
- **Frozen uyum:** yeni bağımlılık YOK (`requests` + stdlib; SPARQL HTTP GET ile — `rdflib` yok). Tüm kalıcı veri `nexus_paths.user_root()` altında (mevcut `_glossary_path` deseni genişletilir); `_SEED_FILES`'a `glossary_cache/` şeması eklenir (yalnızca boş iskelet). Atomic write (mevcut `os.replace` deseni) + franchise dosyası başına basit `O_EXCL` lockfile (çok işlemcili çeviri worker'ları aynı franchise'a yazarsa).
- **Yol uzunluğu:** cache dosya adları ASCII (`wd_Q146864.json`), Windows MAX_PATH güvenli.

---

## 7. BÖLÜM 5 — Fandom Dışı Çoklu Wiki (wiki.gg, Miraheze, Wikipedia EN/TR)

### 7.1 Tek çatı: `glossary/mw_client.py` (yeni, ~200 satır)

Tüm MediaWiki kurulumları aynı API'yi konuşur; adaptör yalnızca **api.php keşfi** ve host politikasında ayrışır:

```python
class WikiTarget:
    api_base: str            # https://slug.fandom.com/api.php | https://slug.wiki.gg/api.php | ...
    kind: str                # "fandom" | "wiki.gg" | "miraheze" | "wikipedia"
    lang: str                # "", "tr", ...
    trust: float             # §3.4 öncelik kodundan
```

`discover_api(host)`: `https://{host}/api.php?action=query&meta=siteinfo` → 200 ise kabul (mevcut `_get_fandom_api_url` mantığı host'a genellenir). `extended_lore_sources._mediawiki_source` / `_wiki_endpoints` bu client'ı kullanır (kod tekilliği S8 kapanır).

### 7.2 Kaynak keşfi (§3.4 B ve C yolları)

- **wiki.gg / Miraheze:** `P856` URL'leri + `P4073` alternatifi olarak `sitelinks`'teki interwiki'ler; ayrıca mevcut `extended_lore_sources._wiki_endpoints` bilinen slug listesi korunur. Toplulukların Fandom'dan wiki.gg'ye göç ettiği durumlarda (alan pratiği: [5](https://glama.ai/mcp/servers/tiiow-fedora/bestiary-mcp) aynı problemi `P4073`+`P856`+probing ile çözüyor) **iki aday da** kapıdan geçirilir; kazanan `wiki_last_modified` (tazelik) + terim sayısı ile seçilir, diğeri `alternatives` olarak UI'da sunulur.
- **Wikipedia EN→TR:** `sitelinks.enwiki/trwiki` → `action=query&prop=langlinks&lllang=tr&titles=EN_TERIM` (50'lik batch) → `suggested_tr` alanı. Resmi Türkçe özel isim karşılıkları buradan gelir (örn. "Eren Yeager" → trwiki). Wikipedia **terim kaynağı** olarak da kullanılır (`prop=extracts&exintro` ile), ama Fandom kapıdan geçtiyse prompt listesinde **ikinci sırada** (tamamlayıcı).
- Wikipedia gürültüsü: mevcut `_WIKIPEDIA_NOISE_RE` + `_WIKIPEDIA_PERSON_CATEGORY_RE` (yıl listeleri, video oyunu listeleri, doğum/ölüm kategorileri) korunur — bu filtreler zaten iyi.

### 7.3 Sıralama ve birleştirme

Aday wiki sıralaması: `trust` (P4073=0.95 > P856=0.90 > kapı geçmişi > arama) → `tazelik` (`wiki_last_modified`) → `kapsam` (terim sayısı). Birleştirme `extended_lore_sources._merge_items` (norm-ad üzerinden tekilleştirme) ile yapılır; çakışan terimde **yüksek trust kaynağı kazanır**, `native_name`/`suggested_tr` alanları birbirini tamamlar.

---

## 8. BÖLÜM 6 — Opt-in UX, Mevcut Kodla Entegrasyon ve Test Planı

### 8.1 UX: varsayılan kapalı, tek tıkla açılır

**Davranış:**
1. `prefs['use_fandom_glossary']` **varsayılan `False`** (pipeline'daki `prefs.get('use_fandom_glossary', True)` → `False` olur; ilk açılışta hiçbir wiki isteği atılmaz — son commit'teki "startup'ta ilgisiz Fandom sorgusu" hatasının kalıcı çözümü).
2. Çeviri sayfasında tek checkbox: **"Wiki Terim Motoru (Deneysel)"** — açılınca 4-6 sn'lik hazırlık (`build_active_termbase` arka planda), sonra "287 terim bulundu · wiki doğrulandı (7/8 karakter) · [Terimleri Seç]".
3. **Terim seçim paneli** (mevcut `SelectableContextBundle.render_prompt_context(selected_item_ids)` kalıbı): her terim checkbox'lı; varsayılan işaretliler = yüksek güvenli (infobox'lı, kanonik, kategorisi temiz); düşük güvenli/non-canon/PROVISIONAL gruplar **varsayılan boş**. Kategori bazlı "tümünü seç", arama filtresi (`render_rows` mevcut).
4. Rozetler: ✅ `wikidata-p4073` (doğrulanmış) · ⚠️ `PROVISIONAL` (kapı tam geçmedi) · 🔍 `slugify/unified-search` (kapıdan geçti). "Neden bu wiki?" → §4.3 kanıt dosyası.
5. Manuel `keep`/`translate` girişleri (`get_merged_injection`) her zaman en üstte ve motor açıksa bile geçerli.

### 8.2 Mevcut kodla entegrasyon — dosya bazlı kararlar

| Dosya | Karar | Değişiklik özeti |
|---|---|---|
| `glossary/resolver.py` | **Sadeleştir** | `resolve_media_details` → `accept_identity(VerifiedMediaIdentity)` + eski yol sadece fallback; `find_wikidata_qid` korunur |
| `glossary/wiki_api.py` + `glossary/slug.py` | **Böl + birleştir** | Deterministik kısım → `glossary/wiki_resolver.py` (yeni); `verify()` → `char_gate.py`; `_ai_find_wiki_slug` → `ai_fallback.py` (son çare, opt-in); `_parse_fandom_id` tek kopya |
| `glossary/fetcher.py` | **Yeniden yaz (v2)** | §5: allcategories keşfi + generator-batch + infobox + L1-L6 filtresi; `clean_wikitext`/`canonicalize` korunur |
| `glossary/builder.py` | **Koru (orkestratör)** | `build_glossary(identity, ...)` imzası; adım 6.5 franchise-ref; `get_prompt_terms` fallback katmanları (PotterDB/SWAPI/TVMaze/AniDB/TMDB/Wikidata-set) yalnızca motor boş dönerse |
| `glossary/store.py` | **Şema v3** | `franchises/` + `seasons/` + `verification/` (§6.2); eski JSON migrasyonu; dedupe kaldırılır (franchise dosyalarında gereksiz) |
| `glossary/cache.py` | **Genişlet** | L1-L6 gürültü sözlükleri + negatif kategori seti + `CATEGORY_GROUPS` çok dilli genişleme |
| `glossary/characters.py`, `titles.py` | **Fallback'e çekil** | Sezon filtreleme (`_jikan_get_characters`) korunur; başlık varyantları yalnızca D-yolunda |
| `glossary/extended_lore_sources.py` | **Koru** | `_mediawiki_source` → `mw_client`'a bağlanır; bundle/checkbox şeması zaten doğru |
| `fandom_glossary.py` | **Koru** | Shim aynı kalır |
| `termbase/manager.py`, `glossary_prescanner.py`, `processor/pipeline/main.py` | **Minik dokunuş** | Identity handoff (media_id → glossary), `use_fandom_glossary` default False, checkbox durum okuma |
| **Yeni:** `glossary/wd_anchor.py`, `glossary/char_gate.py`, `glossary/mw_client.py`, `glossary/noise.py` | **Ekle** | §3, §4, §7, §5 |

### 8.3 Test planı (offline-first, `tests/` konvansiyonlarına uygun)

Mevcut `tests/test_extended_lore_sources.py` deseni (Mock `requests`, offline contract) esas alınır; **canlı ağ testi yoktur** (CI güvenliği):

1. **`test_wd_anchor.py`** — SPARQL/`haswbstatement`/`wbgetentities` yanıtları mock'lanır: QID çözümü, P4073 çıkışı, `_parse_fandom_id` dil prefiksleri (`es.slug`), P179 tırmanışı (`SAO: Alicization` fixture → `swordartonline`), tırmanış döngü sınırı (3 sıçrama), cache kırılması durumunda fallback.
2. **`test_char_gate.py`** — formal kural tablosu: `H=0 → red`, `H=2/N=5 → kabul`, `H=1/N=8 → provisional`, `H=3/N=15 (%20) → provisional`, `N=1 film + rare-term isabeti → kabul`, `N=1 film + ek kanıt yok → red`, `redirect'le çözülen takma ad = isabet`, `name_variants` sıra tersi, `CROSSOVER_BLOCKLIST` vetosu, "10/10 ama 3 isim başka seriden" sentetik vakası.
3. **`test_noise_filter.py`** — **gürültü precision corpus'u**: gerçek SAO cache'inden `Aaaa`, `1`, `2`, `16.8.5`, `4koma Manga`, `A Murder Case in the Area`, `Accuracy International L115A3` (gerçek silah adı — kalmalı!), `Anneal Blade` (kalmalı) ayrımı; hedef: corpus'ta **yanlış eleme = 0**, sızma = 0. Kategori çapraz kontrolü (`Ahn Si-eun` org sızıntısı reddi).
4. **`test_mw_client.py`** — batch limitleri (50 titles, continue/batchcomplete akışı — [3](https://www.mediawiki.org/wiki/API:Continue)), 429 `Retry-After`, 403 devre kesici, timeout geri çekilmesi, `formatversion=2` ayrıştırma; wiki.gg/miraheze/fandom/wikipedia api keşfi.
5. **`test_cache_v3.py`** — franchise paylaşımı (SAO S1 → S2 aynı `franchises/` dosyasını okur, sezon katmanı farklı), migrasyon (eski `series_glossary.json` → v3), atomic write + kilitleme, TTL (30g/1g), `wiki_last_modified` stale uyarısı, < 20 ms okuma bütçesi (perf smoke: 300 KB'lık fixture `time.monotonic` ile).
6. **`test_identity_handoff.py`** — `VerifiedMediaIdentity` → `build_glossary` sözleşmesi (identity varsa `resolve_media_details`'ın **ağ isteği yapmadığı** assert edilir), `wikidata_qid` verildiğinde 1 istek tasarrufu.
7. **`test_frozen_paths.py`** (mevcut `test_frozen_media_id.py` deseni) — `sys.frozen` mock'u ile `user_root()/glossary_cache` yazma/okuma, seed dosyaları.
8. **Golden uçtan uca:** `tests/golden/` altına SAO (franchise çok sezonlu), tek karakterli film, yeni çıkmış anime (provisional), K-drama (yerelleştirilmiş adlar) fixture'ları — beklenen terim listeleri + kapı kararları.
9. **Perf smoke (offline):** 500 terimlik sahte wiki yanıtı ile toplam istek sayısı ≤ 30 assert (§5.2 matematiği) — S4 regresyonuna karşı.

---

## 9. BÖLÜM 7 — PATF & Termbase: "Önce Tara, Sonra Küçük Partilerle Çevir" + İnflection-Aware Eşleştirme

> **Kapsam:** `glossary_prescanner.py` + `termbase/manager.py` + `termbase/paths.py` + `processor/pipeline/main.py` çağrı sırası. Bu bölüm, ek görev tanımındaki (a)-(d) doğru akışı, İngilizce ek/çekim/honorific farkında eşleştirmeyi ve yanlış pozitif koruma kurallarını tasarlar. **Üretim koduna dokunulmaz.**

### 9.0 Mevcut akışta tespit edilen SIRA hatası (dosya + satır bazında)

**Kanıt zinciri (bugünkü çağrı sırası — `processor/pipeline/main.py`):**

| Adım | Konum | Ne yapıyor | Sorun |
|---|---|---|---|
| **ADIM 1** | `main.py:1222-1230` → `termbase/manager.py:pre_translate_terms` | **TÜM** Fandom/katalog terimlerini (örn. 1.430) EN→TR çeviriyor | ⛔ **Tarama ÖNCESİ** — bölümde hiç geçmeyen terimler de AI'ya gidiyor |
| ADIM 2 | `main.py:1232-1242` → `fandom_glossary.get_prompt_terms` | Rapor için tam terim listesi (tekrar) | Aynı kaynak 2 kez çekiliyor |
| **ADIM 4** | `main.py:1300-1323` → `glossary_prescanner.build_active_termbase` | PATF corpus taraması + filtre (~15-40 aktif terim) | ⛔ Doğru iş, **geç** yapılıyor — çeviri zaten bitti |
| Batch içi | `main.py:1773-1778` → `termbase/manager.py:build_termbase_batch_injection` | Her 10 satırlık batch'e o batch'teki terimleri enjekte | Zayıf eşleştirme (7.2) |
| Batch içi | `main.py:1784-1790` → `glossary_prescanner.build_active_injection` | Fandom aktif terim bloğu | Zayıf eşleştirme (7.2) |

**`termbase/manager.py:pre_translate_terms` içindeki israf noktaları:**

| Konum | Kod | Etki |
|---|---|---|
| `manager.py:269` (`if True:`) | Her zaman Fandom cache'inden **tüm** adayları toplar (5 kategori) | Doğru (kaynak erişimi) ama filtresiz |
| `manager.py:322-330` | `new_terms_by_cat` = "termbase'de **olmayan**" terimler | ⛔ Eksik koşul: "altyazıda **geçen**" süzmesi yok → 1.430 terim "yeni" sayılıyor |
| `manager.py:338-342` | `BATCH = 60` — 1.430 terim → **~24 AI çağrısı** | Her çağrı dev prompt üretiyor (aşağıda) |
| `termbase/paths.py:443-562` (`_build_prompt`) | Sabit başlık ~2,6 KB (**satır 460-537**) + terim başına `# Context: abstract \| Aliases \| Categories` satırı (**satır 546-559**, abstract 200 karakter + alias + kategori listesi) | 60 terim × (terim + bağlam) + başlık → **tek çağrıda ~10-24 KB** → ~9.900 token → **15 sn TTFT, 500 hataları** (FIX58 notu `manager.py:589-593` aynı şişkinliği `get_termbase_tr_list`'te 24,5 KB olarak tespit etmişti; gerçek yara `pre_translate_terms` döngüsünde duruyor) |
| `manager.py:360-366` | Çevrilmeyen terimleri `t = t` olarak kaydeder | Tasarruf değil — israf **önce** yaşanıyor |
| `manager.py:532` | `build_termbase_batch_injection`: her terim için `re.search(r"(?<!\w)"+re.escape(t)+r"(?!\w)")` | Regex her çağrıda yeniden; çoğul/çekim kaçar (aşağıda empirik tablo) |
| `manager.py:534` | `if len(matched) >= 10: break` | Kategori başına ilk 10 — dict sırası; **önemli terim dışarıda kalabilir** |

**`glossary_prescanner.py` içindeki eşleştirme hataları:**

| Konum | Kod | Sorun |
|---|---|---|
| `prescanner.py:35` (`_WORD_RE`) | Kelime sınıfı apostrof + tire **içerir** → `Kirito's` TEK token = `"kirito's"`; `Kirito-kun` = `"kirito-kun"` | Terim `Kirito` → `{"kirito"}` kümesi bunlarla **eşleşmez** |
| `prescanner.py:209-212` (`_term_words`) | Terimi kelime kümesine böler | — |
| `prescanner.py:236-243` (`filter_glossary_to_active`) | **OR-kelime** kuralı: terimin HERHANGİ bir kelimesi corpus'ta varsa tutulur | `Sword Skill` terimi, "Sword **Art** Online" + "skill check" yüzünden tutulur (false positive) |
| `prescanner.py:226` (docstring) | "'asuna', 'asuna-senpai' vb. yakalanır" iddiası | ❌ **Yanlış** — empirik testte `asuna-san` → `"asuna-san"` tek token, `Asuna` terimi kaçar |
| `prescanner.py:250-271` (`filter_for_batch`) | Aynı tokenizer + OR-kuralı | Aynı kaçırma/sızma |
| `prescanner.py:326-334` | `build_active_termbase` içinde `get_prompt_terms` **yeniden** çağrılır | Pipeline ADIM 2 ile çift çekim |

**Empirik kanıt (mevcut `glossary_prescanner` tokenizer + `manager.py:532` regex'i ile birebir test):**

| Altyazıdaki gerçek form | Mevcut tokenizer (`_WORD_RE`) | `Kirito`/`Knight` vb. terim aktif mi? | `manager.py:532` batch regex |
|---|---|---|---|
| `Kirito's sword broke` | `"kirito's"` (apostrof içeride) | ❌ KAÇAR (`{"kirito"} ∩ {"kirito's"}` = ∅) | ✅ (`'` = `\w` değil) |
| `RATH's agents` | `"rath's"` | ❌ KAÇAR | ✅ |
| `Underworld’s border` (Unicode ’) | `"underworld"` (’ iç sınıfın dışında → kırpılır) | ✅ (şans eseri) | ✅ |
| `Asuna-san`, `Kirito-kun`, `Alice-chan`, `Quinella-sama`, `Bercouli-dono` | `"asuna-san"`, `"kirito-kun"`, ... | ❌ **HEPSİ KAÇAR** | ✅ (`-` = `\w` değil) |
| `The Integrity Knights attacked` | `{"integrity","knights"}` | ⚠️ `"integrity"` sayesinde şans eseri tutulur; `Knight` tek başına ❌ | ❌ (`knight(?!\w)` → `knights`'ta `s` = `\w`) |
| `Fluctlights` / `Fairies` / `Swordsmen` | `"fluctlights"` / `"fairies"` / `"swordsmen"` | ❌ **KAÇAR** (`Fluctlight`/`Fairy`/`Swordsman` terimleri) | ❌ |
| `Full-Dive technology` | `"full-dive"` tek token | ❌ `Full Dive` terimi `{"full","dive"}` → ∅ | ❌ (tire: `full dive` ≠ `full-dive`) |
| `FullDive is absolute` | `"fulldive"` | ❌ KAÇAR | ❌ |
| `A party was formed` | `{"party","was","formed"}` | terim `Art` için: ✅ güvenli (token `"art"` yok) | ✅ güvenli (`Art` ≠ `Party`) |
| `Open the category page` | `{"category",...}` | ✅ güvenli (`Cat` ≠ `Category`) | ✅ güvenli |
| `Wrath consumed him` | `{"wrath"}` | ✅ güvenli (`Rath` ≠ `Wrath`) | ✅ güvenli |
| `Ice melted` / `Alice smiled` | `{"ice"}` / `{"alice"}` | ✅ güvenli (ayrı token'lar) | ✅ güvenli |
| `Sword Skill` terimi + "Sword Art Online ... skill check" corpus'u | OR-kuralı: `{"sword","skill"} ∩ corpus` ≠ ∅ | ⚠️ **FALSE POSITIVE** — kalıp hiç geçmediği hâlde aktif sayılır (çeviri israfı) | — |

**Sonuç:** Bugünkü eşleştirici hem **kaçırıyor** (iyelik, honorific, çoğul, tireli/bitişik varyant → karakter koruması ve terim enjeksiyonu kaybı) hem **sızdırıyor** (OR-kelime → gereksiz çeviri bütçesi) hem de **pahalı** (24 dev AI çağrısı). Aşağıdaki tasarım ikisini birden çözer.

### 9.1 Yeni akış — "Önce Tara, Sadece Geçen Yeni Terimleri Küçük Partilerle Çevir"

```
(A) KORPUS TARAMASI — en başta (mevcut pre_scan_corpus, prescanner.py:134-204, ÖNE alınır)
    corpus = pre_scan_corpus(all_target_files)
    + ek: occurrence haritası {token/bigram: [satır indeksleri], capitalized?, count}

(B) SÜZME — wiki/katalogdan gelen TÜM terimler → yalnızca altyazıda geçenler
    active = match_terms(all_terms, corpus)        # morph engine (§9.2), ~15-40 terim
    new_active = active − termbase[_base.json/_chars.json]   # yalnızca YENİ + EKSİK karşılık

(C) KÜÇÜK PARTİLERLE ÇEVİRİ — kalıcı termbase
    her partide ≤15 terim, ≤4-6 KB prompt (§9.3):
      for chunk in chunks(new_active, 15):
          response = api(_build_prompt_compact(chunk, metadata=truncate(120)))
          _base.json / _chars.json'ı atomic güncelle
    toplam: 40 terim → 3 çağrı × ~5 KB  (eskisi: 1430 terim → 24 çağrı × ~10-24 KB)

(D) ÇEVİRİ SIRASINDA — her 10 satırlık diyalog batch'ine YALNIZCA o batch'teki terimler
    build_termbase_batch_injection_v2(tb_data, batch_lines)   # morph eşleştirme, O(n)
    build_active_injection_v2(active_terms, batch_lines)      # aynı motor
```

**Yeni çağrı sırası (`processor/pipeline/main.py` — değişiklik önerisi):**

| Yeni adım | Konum (bugün) | Değişiklik |
|---|---|---|
| **0.** `corpus = pre_scan_corpus(_all_target_files)` | `main.py:1304-1315`'teki PATF bloğu **ADIM 1'e taşınır** | Tarama artık her şeyden önce |
| **1.** `all_terms = get_prompt_terms(...)` (tek çağrı) | `main.py:1232-1242` | ADIM 2'deki ikinci `get_prompt_terms` çağrısı kalkar (PATF de aynı sonucu kullanır — `prescanner.py:326-334`'teki tekrar kaldırılır) |
| **2.** `active = match_terms(all_terms, corpus)` | yeni (`filter_glossary_to_active` v2) | §9.2 motor |
| **3.** `pre_translate_terms(..., active_terms=new_active)` | `main.py:1223-1230` | `pre_translate_terms` artık **corpus-filtreli** terim alır; `manager.py:322-342`'deki "tüm yeniler" yerine `new_active` |
| **4.** batch içi enjeksiyon (değişmez akış) | `main.py:1773-1792` | v2 eşleştirici + 10'luk `break` yerine önem-puanlı sıralama |

**`pre_translate_terms` imza değişikliği (geriye dönük uyumlu):**

```python
def pre_translate_terms(anime_title, ..., active_terms: dict | None = None) -> dict:
    # active_terms verilirse: YALNIZCA bunları çevir (BATCH=15, kompakt prompt)
    # active_terms None ise (eski çağrılar): corpus uyarısı + mevcut davranış + telemetry
```

### 9.2 Morfolojik eşleştirme motoru — O(n), yanlış pozitif korumalı

#### 7.2.1 Motor seçenekleri

| Seçenek | Karmaşıklık | Bellek | Karar |
|---|---|---|---|
| **A. Tokenizer + normalleştirilmiş kök/öbek sözlüğü** (hash lookup) | O(n) toplam, küçük sabit | ~5-8k giriş ≈ 2-4 MB | ✅ **V1 önerisi** — bağımlılık yok, test edilmesi kolay |
| B. Aho-Corasick otomatı (yüzey formları üzerine) | O(n + eşleşme) | 50-80k form ≈ 10-15 MB | V2 opsiyonu — tek geçişte ham tarama; sınır doğrulaması yine gerekli |
| C. Tek mega-regex alternation (~35k dal) | Derleme O(m), eşleşme yavaş | — | ❌ Reddedildi (Python `re` derlemesi saniyeler sürer) |

İki seçenek de aynı **doğrulama kurallarına (R1-R7)** tabidir; arayüz ortaktır: `match_terms(terms, text) -> [Match(term, span, evidence)]`. V1 token-tabanlıdır; ham metinde tire/bitişik yakalama için terim tarafında varyant üretimi yapılır (§9.2.3).

#### 7.2.2 Tokenizer (metin tarafı)

1. ASS tagları/placeholder'lar soyulur (mevcut `_ASS_TAG_RE`, `_PLACEHOLDER_RE`, `_KARA_TAG_RE` korunur).
2. Kelime koşuları bulunur; **iyelik klitikleri** ayrılır: `'s`, `'`, `’s`, `’` (ASCII + Unicode).
3. Tireli bileşikler: hem bileşik anahtar (`full-dive` → `full dive`) hem parçalar (`full`, `dive`) üretilir.
4. Son ek sökücü (kapalı liste, aşağıda) çalışır; **kendini doğrulayan** söküm: sökülen kök ancak ve ancak terim-form kümesindeyse kabul edilir (R3).

**Kapalı ek listesi (whitelist) — başka hiçbir ek sökülmez:**

| Sınıf | Ekler | Yön | Örnek |
|---|---|---|---|
| İyelik | `'s`, `'`, `’s`, `’` | sök | `Kirito's` → `Kirito` |
| Honorific (Japonca takı, tire/boşluk/bitişik) | `kun, san, sama, chan, chama, dono, senpai, kouhai, sensei, tan, tachi, nii, nee, onee, onii, buchou, kaichou` | sök | `Asuna-san` → `Asuna`; `Kirito-tachi` → `Kirito` |
| Çoğul | `+s`; `+es` (s/x/z/ch/sh sonrası); `y→ies` (**yalnızca çoğul yönü**); `f/fe→ves` (küçük liste: wolf, wife, life, knife); düzensiz: `man→men, woman→women, person→people, child→children, mouse→mice, tooth→teeth, foot→feet` | iki yön (üret + sök) | `Knights`↔`Knight`, `Fairies`↔`Fairy`, `Swordsmen`↔`Swordsman`, `Fluctlights`↔`Fluctlight` |
| Fiilimsi/çekim | `+ed`/`+d` (e-final); `y→ied`; `+ing` (e-düşümü + ünsüz ikilemesi çözümleri: `running→run`); `+er`, `+est`, `+ly` | iki yön | `Wind Shears` gibi seyrek formlar |

**Kendini doğrulayan söküm (R3'ün mekaniği):** `knights` → `s` sök → `knight` terim sözlüğünde → KABUL. `categories` → `ies→y` → `category` sözlükte (o terim varsa) → KABUL; `cat` **asla** üretilmez (`egory` ek değil). `party` → yalnız `y` tek başına whitelist'te **değil** → söküm yok → `part` diye bir kök **asla** oluşmaz. `wrath` → hiçbir whitelist eki `wrath`'ı `rath`'a indirgemez (`th` ek değil). `alice` → `ice` yok (`al` ek değil).

#### 7.2.3 Terim tarafı form üretimi (sözlük inşası — glossary yüklemede bir kez)

Terim `T` (k words):
- **Birleşim varyantları** (k ≥ 2): boşluklu / tireli / bitişik → `Full Dive` → `full dive`, `full-dive`, `fulldive` (hepsi tek normalize anahtar: `full dive`).
- **Casefold** + Unicode NFKD (mevcut `_norm` deseni).
- **Düzensiz çoğul varyantları** (son kelimeye): `Swordsman` → `swordsmen` (kural: `man→men`).
- Terim başına ~2-5 giriş; 1.430 terim → **~5-8k sözlük girişi** (seçenek B'de yüzey formlarıyla 50-80k'ya çıkar; V1'de söküm metin tarafında olduğu için küçük kalır).

**Eşleştirme:** 1-3 kelimelik kayan pencere (unigram/bigram/trigram) → normalize anahtarla hash lookup. Toplam O(metin token sayısı). Her eşleşme `Match(term, span, evidence)` döner; `evidence`: `count`, `capitalized` (kaynakta büyük harfle başlıyor mu), `in_quotes`, `suffixes` (ne söküldü: `possessive`, `honorific`, `plural`).

#### 7.2.4 Yanlış pozitif koruma kuralları (formal)

| Kural | Tanım | Öldürdüğü tehlike |
|---|---|---|
| **R1 Kelime sınırı** | Eşleşme yalnızca token sınırlarında; komşu harf/rakam ile asla. | `Art` ≠ Pa**rty` (aslında ters yönde: `art` asla `party`'den türetilemez), `Cat` ≠ `Category`, `Rath` ≠ `Wrath`, `Ice` ≠ `Alice` |
| **R2 Kapalı ek listesi** | Yalnızca §9.2.2 whitelist'indeki ekler sökülür/üretilir; stemming değil, **üretim+söküm**. | `category`→`cat` sahte indirgeme yok; `egory`/`ral`/`lad` gibi uydurma ekler yok |
| **R3 Kendini doğrulayan kök** | Sökülen kök ancak bilinen terim/üretilmiş form ise kabul. | `party`→`part` sahte kökü yok |
| **R4 Asgari kök uzunluğu ≥ 3** | (`RATH` 4 harf — sorun yok; tek-iki harfli terimler korunan-kısa-liste ile.) | gürültü |
| **R5 Çok kelimeli bütünlük** | `Integrity Knight` yalnızca sıralı, aralarında tek boşluk/tire/hiçlik olan tam kalıp; `Knight`'ın tek başına eşmesi **ayrı** (ikincil) kanıttır, kalıp eşleşmesi sayılmaz. | parçalı sahte eşleşme |
| **R6 Duyusal çakışma (sense collision)** | Casefold'u yaygın İngilizce kelime olan (`data/english_freq.bin` üst-20k) **tek kelimeli** terimler: kanıt eşiği `count ≥ 2` **veya** kaynakta büyük-harf-başlangıç; aksi hâlde eşleşme "düşük güvenli" işaretlenir (tercüme partisine girmez, sadece rapor). | `Ice` (beceri adı) ↔ günlük "ice"; `Art`, `Party`, `Boss` gibi çok anlamlılar |
| **R7 Eşitlik durumu = tercih** | Tam birebir eşleşme (ek sökülmeden) her zaman tam güvenli; ek-sökümlü eşleşme `evidence.suffixes` notuyla işaretlenir (tercüme isteği buna göre gönderilir: `Knight`'ın çevirisi `Knights` için de geçerli — çoğul ek kalır). | aşırı/eksik çeviri |

**Not:** R1-R3 birlikte görevdeki 4 örneği **matematiksel olarak** kapatır: `Art≠Party` (R1+R3: `party`'den `art` türetilmez), `Cat≠Category` (R2: `egory` ek değil), `Rath≠Wrath` (R1: `w` ön-eki), `Ice≠Alice` (R1: `Al` ön-eki). Honorific/iyelik/çekim kaçırma durumları ise §9.2.2 söküm listesiyle kapanır.

#### 7.2.5 `build_termbase_batch_injection` v2 (batch içi, `manager.py:510-547`)

- `manager.py:532`'deki per-terim `re.search` → **tek geçişte** `match_terms(batch_text, tb_terms)` (O(n)).
- `manager.py:534`'teki `>= 10: break` → **önem puanlı** sıralama: (tam eşleşme > ek-sökümlü), (çok kelimeli > tek kelime), (sözlükte sıklık: dialogda kaç batch'te geçti — occurrence haritasından), sonra ilk `max_terms` (10) kesilir. Gerekli terim asla "ilk 10'a girmedi" diye kaybolmaz.
- Çıktı formatı (`Terim → Çeviri` satırları, `max_chars=900`) korunur; yalnızca seçicilik değişir.

#### 7.2.6 Performans bütçesi

| İş | Bugünkü | Yeni |
|---|---|---|
| AI çağrısı (1.430 terim → ~40 aktif) | 24 çağrı × 10-24 KB | **2-4 çağrı × 4-6 KB** |
| Batch enjeksiyon eşleştirme | 1.373 terim × regex × her batch | 1 ham tarama O(n) + hash lookup (µsn mertebesi) |
| Form sözlüğü inşası | — | ~5-8k giriş, 1 kez (termbase cache'i ile birlikte saklanır) |
| Bellek | — | +2-4 MB (V1) |

### 9.3 Küçük parti çeviri bütçesi (≤15 terim, ~4-6 KB)

`_build_prompt_compact` (mevcut `_build_prompt`'un kısaltılmış hali — `paths.py:443`'teki kategori rehberi **özetlenir**, sabit başlık ~2,6 KB → ~1,2 KB):
- Parti: **≤15 terim**.
- Terim satırı: `Terim = ?` + en fazla 1 bağlam satırı, `abstract` **120 karaktere** kırpılır (`extended_lore_sources._context_part` deseni), alias en fazla 3, kategori tek kelime.
- Hesap: 15 × (~140 char) + 1,2 KB başlık ≈ **~3,3-4,5 KB** (~1-1,5K token) → TTFT 15 sn riski biter, 500 hataları düşer.
- Çevrilmeyen/özel isim çıktıları (`Terim = Terim`) `_parse`'ta (mevcut `manager.py:15-45`) zaten ele alınıyor; harcanan token'ın tamamı artık **gerçekten kullanılan** terimlere gider.

### 9.4 Test senaryoları (offline; §8.3'e ek — `tests/test_morph_matcher.py`, `tests/test_patf_order.py`)

**T1 — Morfolojik eşleşme (birebir görev örnekleri):**

| # | Girdi (altyazı) | Terim | Beklenen | Kural |
|---|---|---|---|---|
| T1.1 | `Kirito's sword broke` | `Kirito` | ✅ (`possessive`) | §9.2.2 |
| T1.2 | `RATH's agents are here` | `RATH` | ✅ (`possessive`) | §9.2.2 |
| T1.3 | `Underworld’s border` | `Underworld` | ✅ (Unicode `’`) | §9.2.2 |
| T1.4 | `Knights of the Blood` / `The Knights' order` | `Knight` / `Knights` | ✅ çoğul + iyelik (`Knights'`) | §9.2.2 |
| T1.5 | `Kirito-kun`, `Asuna-san`, `Alice-chan`, `Quinella-sama`, `Bercouli-dono`, `Kirito-senpai`, `Asuna-nee`, `Kirito-tachi` | ilgili adlar | ✅ (honorific sökümü) | §9.2.2 |
| T1.6 | `Fluctlights are fragile` | `Fluctlight` | ✅ | çoğul |
| T1.7 | `The Fairies gathered` | `Fairy` | ✅ (`ies→y`) | çoğul |
| T1.8 | `He met the Swordsmen` | `Swordsman` | ✅ (`men→man`) | düzensiz |
| T1.9 | `The Integrity Knights attacked` | `Integrity Knight` | ✅ (kalıp + çoğul) | R5+çoğul |
| T1.10 | `Full-Dive technology`, `FullDive is absolute` | `Full Dive` | ✅ iki form da | birleşim varyantı |
| T1.11 | `They Full-Dived in` (seyrek) | `Full Dive` | ⚠️ düşük güvenli (ek-sökümlü) | R7 |

**T2 — Yanlış pozitif koruma (sıfır tolerans):**

| # | Girdi | Terim | Beklenen | Kural |
|---|---|---|---|---|
| T2.1 | `A party was formed` | `Art` | ❌ (asla) | R1+R3 |
| T2.2 | `Open the category page` | `Cat` | ❌ | R2 |
| T2.3 | `Wrath consumed him` | `Rath` | ❌ | R1 |
| T2.4 | `Ice melted` (küçük harf, 1 kez) | `Alice` | ❌ | R1 |
| T2.5 | `Ice melted` (küçük harf, 1 kez) | `Ice` (beceri adı) | ⚠️ düşük güvenli | R6 |
| T2.6 | `The party needs a knight` | `Party` (terminoloji) | ✅ tam güvenli (2. kez `Party` büyük harfle) | R6 istisnası |
| T2.7 | `Categorically wrong` | `Category` | ❌ (`categorically` sökülemez) | R2+R3 |
| T2.8 | `Alices are here` (uydurma çoğul) | `Alice` | ❌ (`alice`+`s` kuralı olsa da `Alices` → `alice` **sözlükte** → ⚠️ ama R6/R7 ile işaretli) | R3+R7 |

**T3 — OR-kelime sahte pozitifi (regresyon):**

| # | Girdi | Terim | Beklenen |
|---|---|---|---|
| T3.1 | Corpus: `Sword Art Online is a game. A skill check.` | `Sword Skill` | ❌ aktif DEĞİL (kalıp hiç geçmedi — mevcut sistem ✅ işaretliyordu) |
| T3.2 | Corpus: `He used a sword skill just now.` | `Sword Skill` | ✅ aktif (kalıp geçti) |

**T4 — Akış sırası (`tests/test_patf_order.py`, mock AI):**

| # | Senaryo | Beklenen |
|---|---|---|
| T4.1 | 1.430 terimlik sahte glossary + 32 terim geçen sahte altyazı | AI'ya giden toplam terim = **32** (veya termbase'de olmayanları), çağrı sayısı ≤ 3 |
| T4.2 | Prompt boyutu her çağrıda ≤ 6 KB assert | — |
| T4.3 | Termbase'de 20/32 terim zaten çevrili | AI'ya giden = 12 |
| T4.4 | Batch #5'te `Knights of the Blood` geçen 10 satır | enjeksiyonda `Knight → Şövalye` var, `Fireball → Ateş Topu` YOK |
| T4.5 | `pre_translate_terms(active_terms=None)` (eski çağrı) | geriye dönük davranış + telemetry kaydı |

**T5 — Performans smoke:** 1.430 terimlik form sözlüğü + 200 KB sahte altyazı → `match_terms` < 200 ms (masaüstü), bellek artışı < 8 MB.

### 9.5 Bölüm 7 özeti — net hedefler

1. **Sıra:** tarama → süzme → küçük parti çeviri → batch enjeksiyon (mevcut: çeviri → tarama).
2. **İsraf:** 1.430 terim/24 dev çağrı → **~15-40 terim/2-4 kompakt çağrı**; TTFT 500'leri biter.
3. **Eşleşme:** iyelik (`'s`/`’s`), honorific (`-kun/-san/-sama/-dono/-senpai/-chan/-nee/-tachi`), İngilizce çekim (`-s/-es/-ies/-ed/-ing/-er/-est/-ly`, `man→men`, `y→ies`), çok kelimeli + tireli/bitişik varyantlar → **sıfır kaçırma**.
4. **Güvenlik:** R1-R7 ile `Art≠Party`, `Cat≠Category`, `Rath≠Wrath`, `Ice≠Alice` → **sıfır yanlış pozitif**; OR-kelime sahte aktiflemesi kalkar.
5. **Maliyet:** O(n) tek geçiş, bağımlılık yok, ~2-4 MB bellek; Aho-Corasick V2 opsiyonu olarak aynı arayüzde saklı.

---

## 10. Uygulama Planı (Onay Sonrası — Arena AI #2 İş Paketleri)

**Ön koşul:** Arena AI #1 `VerifiedMediaIdentity` şeması donar (§2.2). Paralel geliştirme için arayüz bu raporda kilitli.

| Paket | İçerik | Tahmini |
|---|---|---|
| **P1** | `mw_client.py` + retry/devre kesici + batch altyapısı (§6.4, §7.1) | 1 gün |
| **P2** | `wd_anchor.py`: SPARQL/haswbstatement/wbgetentities + franchise tırmanışı + anchor cache (§3) | 1 gün |
| **P3** | `char_gate.py` + kanıt kayıt zinciri (§4) | 0,5 gün |
| **P4** | `fetcher.py` v2: allcategories keşfi, generator-batch, infobox çıkarımı, `noise.py` L1-L6 (§5) | 1,5 gün |
| **P5** | `store.py` şema v3 + migrasyon + sezon katmanı (§6.2) | 1 gün |
| **P6** | `builder.py` orkestrasyon + identity handoff + fallback'lerin geri çekilmesi | 1 gün |
| **P7** | UX: checkbox paneli, rozetler, `use_fandom_glossary` default False, glossary_page | 1 gün |
| **P8** | Test paketi (§8.3) + golden fixture'lar + perf smoke | 1,5 gün |
| **P9** | `extended_lore_sources` mw_client birleştirme + çoklu wiki sıralaması (§7.3) | 0,5 gün |
| **P10** | PATF sıra düzeltmesi: pipeline ADIM 0'a corpus taraması, `pre_translate_terms(active_terms=...)` imzası, çift `get_prompt_terms` çağrısının kaldırılması (§9.1) | 1 gün |
| **P11** | Morfolojik eşleştirme motoru (`glossary/morph_match.py`): tokenizer + ek whitelist + form sözlüğü + R1-R7; `filter_glossary_to_active`/`filter_for_batch`/`build_termbase_batch_injection` v2 (§9.2) | 1,5 gün |
| **P12** | Küçük parti çeviri: `BATCH=60`→`15`, `_build_prompt_compact` (başlık ~1,2 KB, abstract 120 char), importance-sıralı batch enjeksiyonu (§9.2.5, §9.3) | 0,5 gün |
| **P13** | Bölüm 7 testleri: `test_morph_matcher.py` (T1-T3), `test_patf_order.py` (T4-T5) (§9.4) | 1 gün |

Toplam ≈ 12 gün; P1-P3, P10-P11 ve P8/P13'ün bir kısmı paralel akabilir.

---

## 11. Riskler ve Karar Noktaları

| # | Risk | Azaltma |
|---|---|---|
| R1 | WDQS (SPARQL) geçici erişilemezlik | Yol A (`haswbstatement`) + `wbgetentities` her zaman yedek; SPARQL zorunlu değil |
| R2 | Küçük/niş serilerde Wikidata'da P4073 yok | D-yolu + karakter kapısı; kapıyı geçemezse `extended_lore_sources` (Wikipedia/AniList/Jikan) — **yanlış wiki yok, az terim var** |
| R3 | Fandom rate-limit (toplu istekler) | 6-yollu concurrency sınırı + 429 Retry-After + devre kesici; istek sayısı ~24'e indiği için yüzey küçük |
| R4 | İnfobox sözdizimi wikiden wikiye değişir | İki sözdizimi (klasik + Portable Infobox) + "infobox yoksa L3 kategori kanıtı yeterli" |
| R5 | Sezon aktifleştirme yanlışlıkla terim kaçırmayı | Katman fazla getirir, PATF sonradan filtreler (eksik değil fazla = güvenli) |
| R6 | Karakter adları yerelleştirilmiş wiki'lerde | `redirects=1` + `name_variants` + `intitle:` zayıf isabet + K-drama golden fixture |

**Onaya açık karar noktaları:**
1. PROVISIONAL wiki'lerde `characters` dışındaki gruplar kapalı mı gelsin? (Öneri: EVET)
2. `use_fandom_glossary` default `False` mevcut kullanıcılar için sessiz devre dışı bırakma mı, ilk açılışta bilgilendirme mi? (Öneri: bilgilendirme bandı)
3. Cache şeması v3'te `series_glossary.json` tamamen terk mi, migration sonra silinsin mi? (Öneri: migration + 1 sürüm sonra sil)

---

---

## 12. Uygulama Durumu (Arena AI #2 — kodlama turu 1)

Aşağıdaki modüller `arena/6cf967fb-nexus-panel` üzerinde **izole** olarak uygulandı
(mevcut `Sadece Çeviri/*` ve `media_id/*` dosyalarına dokunulmadı; hiçbir mevcut
dosya değiştirilmedi — yalnızca ekleme):

| Modül | İçerik | Test |
|---|---|---|
| `glossary/mw_client.py` | Tek MediaWiki adaptörü (Fandom/wiki.gg/Miraheze/Wikipedia), 50'lik batch, 429 Retry-After, devre kesici, `probe_existing`/`page_texts`/`category_pages`/`all_categories` | TestMwClient (15) |
| `glossary/id_wiki_discovery.py` | haswbstatement QID + wbgetentities çapa (P4073/P6262/P856/sitelinks) + P179/P361/P144 bounded BFS franchise tırmanışı + aday öncelik sırası | TestIdWikiDiscovery (13) |
| `glossary/char_gate.py` | Tek istekli karakter kapısı; formal karar tablosu (H=0 mutlak ret, H≥2 veya ≥%30 kabul, N≤2 ikinci kanıt, N≥8 seyreltme), `GateEvidence` ("Neden bu wiki?"), `default_selections` (Karar #1) | TestCharGate (17) |
| `glossary/clean_extractor.py` | L1-L6 gürültü filtresi (SAO çöp corpus: `Aaaa`/`1`/`16.8.5`/`4koma Manga`/bölüm adları elenir), infobox (klasik+Portable), allcategories keşfi, generator+prop hasat | TestCleanExtractor (19) |
| `glossary/franchise_cache.py` | `franchises/` + `seasons/` + `verification/` şeması v3, atomic yazma, <20 ms okuma, **migrasyon + `series_glossary.json.bak` yedekleme (Karar #3)** | TestFranchiseCache (10) |
| `glossary/inflection_matcher.py` | Pre-scan + O(n) morfolojik eşleştirme: iyelik (`'s`/`’s`/`Knights'`), honorific (`-san/-kun/-chan/-sama/-senpai/-dono/-nee/-tachi` + bitişik), çoğul/çekim (`-s/-es/-ies/-ed/-ing/-er/-est`, `Swordsman↔Swordsmen`), tireli/bitişik (`Full-Dive`/`FullDive`); R1-R6 FP koruması (`Art≠Party`, `Cat≠Category`, `Rath≠Wrath`, `Ice≠Alice`, `don't≠Don`) | TestInflectionMatcher (38) |
| `glossary/prescan_orchestrator.py` | P10 akışı: corpus tarama (ASS/SRT dahil), yalnız gerçekten geçen terimler, yalnız eksik yeniler ≤15 terim / ≤6 KB çeviri grupları (bağlam 120 karakter), 10 satırlık diyalog partilerine önem-sıralı enjeksiyon (`select_for_dialogue_batch`), `feature_banner_payload` (Karar #2) | TestPrescanOrchestrator (23) |

**Toplam: 162 offline unittest — `python -m unittest tests/test_wiki_v3_engine.py tests/test_inflection_prescan.py` → OK (112 + 50; T1-T5 senaryoları dahil), `git diff --check` temiz.**

Kalan entegrasyon (bir sonraki tur; UI/pipeline dosyaları Arena AI #1 ile paylaşımlı):
`processor/pipeline/main.py` sıralama değişikliği (P10: corpus taraması ADIM 0),
`termbase/manager.py` BATCH 15 + `pre_translate_terms(active_terms=...)` (P12),
`Sadece Çeviri/pages/glossary_page.py` bilgilendirme bandı + checkbox UX (Karar #2),
`glossary/builder.py` identity handoff (P6).

### Ek — Doğrulama Kaynakları

- Wikidata `P8729` (AniList anime ID): https://www.wikidata.org/wiki/Property:P8729
- Wikidata `P4086` (MyAnimeList anime ID): https://www.wikidata.org/wiki/Property_talk:P4086
- Wikidata `P4947` (TMDB movie ID): https://www.wikidata.org/wiki/Property_talk:P4947
- `P345`/`P4983`/`P179` özellik tablosu: https://github.com/wa8eem/wikidata-identifier-extractor/blob/main/docs/GUIDE.md
- `P4073` (Fandom wiki ID) / `P6262` (Fandom makalesi) format tanımı: https://lists.sr.ht/~cadence/breezewiki-discuss/%3CCAEk1+xSg+SVt=CzhFA7VWmQ54y-PPRKbTc+01Cji2ZsYkoE7CA@mail.gmail.com%3E
- P4073/P6262 gerçek kullanım örneği: https://www.wikidata.org/wiki/Special:EntityData/Q123755676.n3
- MediaWiki `API:Query` (50/500 titles limiti, generator+prop birleştirme): https://www.mediawiki.org/wiki/API:Query
- MediaWiki `API:Continue` (batchcomplete/continue): https://www.mediawiki.org/wiki/API:Continue
- Wikipedia API rehberi (`exlimit` max 20, batch örnekleri): https://hyperresearch.ai/guides/wikipedia-api
- Çevrimiçi örnek mimari (AniList→TMDB Wikidata çaprazı, VALUES tek sorgu performansı): https://github.com/benevi/kultura/pull/286
- Çoklu wiki resolver örneği (P4073+P856+probing): https://glama.ai/mcp/servers/tiiow-fedora/bestiary-mcp
