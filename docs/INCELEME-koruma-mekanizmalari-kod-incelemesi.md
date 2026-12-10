# NEXUS PRO — Koruma Mekanizmaları **Derin Kod İncelemesi** (file:line kanıtlı)

> **İncelenen:** `BlackDamage-Plugin/nexus-panel` → dal `arena/e6aae6f1-nexus-panel` (salt-okunur, `git show`/`git grep` ile)
> **Tarih:** 10 Aralık 2026
> **Kapsam:** "AI sapmasını engelleyen" tüm mekanizmaların tek tek doğrulanması — tahmin değil,
> okunmuş kod. Her iddia yanında **dosya:satır** kanıtıyla verilmiştir.
> **İncelenen dosyalar:** `ass_tag_extractor.py` (705 satır), `processor/tag_tools.py` (10 KB),
> `translator_pkg/subtitle_translator.py` (121 KB — `translate_batch` çekirdeği dahil),
> `processor/pipeline/main.py` (209 KB — extract, retry, restore, QA bölümleri),
> `translation_verifier.py` (465 satır, tamamı), `subtitle_validator.py` (551 satır),
> `ass_qa_checker.py` (791 satır), `prompt_template.json` (tamamı), `processor/batch.py`,
> `ass_reader/reader.py`, `ass_content_classifier.py` + repo geneli `git grep` taramaları.

---

## 0. Tek cümlelik sonuç

**Koruma yığının sektör standardının ÜSTÜNDE — ama "AI sapıyor"nun 5 kanıtlanmış kök nedeni
hâlâ duruyor:** (1) yanıt parse'ı hâlâ metin/regex tabanlı (JSON structured output yok),
(2) `validate_tag_restoration()` **hiç çağrılmıyor (ölü kod)**, (3) restore'un `_missing`
listesi **retry'a dönmüyor**, (4) satır başı `\an8\pos..` blokları hâlâ AI'a gidiyor,
(5) prompt ile kod birbiriyle **çelişiyor** ve prompt şişkin. Ek bulgu: encoding
fallback zincirinde **cp1254 yok**.

---

## 1. MEVCUT KORUMA YIĞINI — 7 katman (hepsi doğrulandı, gerçekten var ✅)

### K1 — Ayrıştırma & maskeleme (AI'a gitmeden önce) ✅ çok sağlam

| Mekanizma | Kanıt | Ne yapıyor |
|---|---|---|
| **Hibrit blok sınıflandırma** | `ass_tag_extractor.py:160-185` (`classify_block`, `_classify_via_lib`) | Birincil: bubblesub `ass_tag_parser` (typed, tam spec); fallback: regex `\`+harf kuralı — **libass/`ass_parse.c` mantığı**. Malformed bloklarda (`{\**-san}`) kütüphane patlar → regex'e düşer, çökmez |
| **Bilinen-tag veritabanı** | `ass_tag_extractor.py:57-100` (`ASS_VALID_TAGS` frozenset) + `ass_tags_database.py` (35 KB) + `ass_tag_reference.py` (25 KB) | 60+ tag adı; kaynak: libass + Aegisub — yani araştırmamda önerdiğim "üçlü senkron kaynağın" karşılığı **kodda zaten var** |
| **Inline comment silme** | `tag_tools.py:20-31`, extractor `extract_ass_tags` | `{-san}`, `{bro wtf}` → AI **hiç görmez** (yerine placeholder bile konmaz, silinir) |
| **Kapanmamış tag fragment** | `ass_tag_extractor.py` → `re.sub(r'\{[^}]*$', '', clean_text)` | `...\c&H00CCB1A5&` gibi `}`'siz parçalar temizlenir |
| **`\N` `\n` `\h` maskesi** | `_INLINE_SPECIAL_MAP` → `__ASSNL__/__ASSn__/__ASSh__` | Satır sonları AI'ın elinden korunur |
| **Drawing tespiti (3 katmanlı)** | `is_drawing_line()`: lib typed check → `\p[1-9]` regex → koordinat yoğunluğu >%60 | `{\p1}m 0 0 l...` çizim satırları çeviriye girmez |
| **Vektör maskeleme** | `main.py:635-662` → `__VEC0__` | Satırın >%60'ı koordinatsa maskele, çeviriye temiz metin girsin |

### K2 — Junk / atlama filtreleri (extract öncesi) ✅ çok kapsamlı

`main.py:422-880` arası: tag önce extract → sonra temiz metin üzerinde:
credit/song satırı silme (`is_credit_line`), keyword silme, banner/scroll efekti atlama,
romaji/karaoke atlama (`ass_skip_learner`), çok kısa satır/İngilizce beyaz liste,
rakam-junk kontrolü (placeholder'lar sayılmadan), watermark/benzerlik, boş satır eleme.
Sınıflandırıcı: `ass_content_classifier.py`, `ass_line_filter.py`, `detector/classifier.py`.

### K3 — Gönderim koruması ✅

- **Byte-bazlı batch:** `processor/batch.py:235` `create_byte_based_batches(events, max_bytes, max_lines)` — UI `batch_size` (varsayılan 10) ile birlikte çalışır.
- **Yeni satır gizleme:** `main.py:1385-1392` — `__NL__/__SL__` **AI'dan gizlenir** (boşluğa çevrilir), dönüşte geri gelir: *"AI'ya GÖSTERME"*.
- **`[SIGN]` ön eki** (`main.py:1397-1398`), çift `\N` kırpma (`main.py:1383`).
- **Sliding context window:** 15 satır (`subtitle_translator.py:318`, HStream'de 3), seed'leme desteği var.
- **Media context + glossary + termbase** inject (`subtitle_translator.py:766-791`); NSFW/HStream'te glossary kapatılır.
- **Prompt:** `prompt_template.json` — duygul/ton koruma kuralları, honorific yasağı, glossary "strict & mandatory", kural 13 "ASS tag'lerini aynen koru", kural 14 `__ASSNL__/__NL__/⟦SEP⟫` dokunulmaz, **12 few-shot**.

### K4 — Yanıt ön-işleme + çok katmanlı parse ✅ (raporumda bundan hafif bahsetmiştim, aslında daha derin)

`subtitle_translator.py:1500-1760`:
1. **Ön-işleme:** markdown ``` bloğu soyu, preamble kesme (ilk `#N`'den önceki her şey), suffix kesme (`Translation>`'dan sonraki açıklama satırları), `Translation>\nmetin` birleştirme.
2. **8 fallback pattern** (`_PARSE_PATTERNS`): `#N+Original/Translation>` → `#N+direkt` → inline → `[LN]` → `L32` → `N.` → `N:` → `Tr>N:`.
3. **%60 eşik:** `threshold = max(1, min(expected-2, expected*0.60))` — pattern eşik geçmezse **en iyi kısmi sonuç** ≥%40 ise kabul ("eksikler orijinal korunacak").
4. **Fuzzy eşleştirme:** model `Original>` satırını yakalamışsa kaynak metinle eşleşip eksik numarayı doldurur.
5. **Hedefli retry:** eksik ≤10 satır ve ≤%40 → sadece eksik satırlarla **mini batch** tekrar gönderilir (`translate_batch` recursive).
6. **HTTP dayanıklılık:** 429 → key rotasyonu + cooldown; 5xx → üstel backoff (10→120sn, 5 ardışık → batch atla); 413 → batch **yarıya bölünür** (recursive); beklenmeyen format → tekrar dene.

### K5 — Satır bazlı doğrulama + retry merdiveni ✅ (gerçekten var)

- **`translation_verifier.verify_translation()`** (465 satır, tamamı okundu): Jaccard token + 3-gram karakter benzerliği (kopya tespiti), uzunluk oranı (TR/EN), **sayı koruması**, **özel isim koruması** (glossary varsa "terim aynen kaldı" diye direkt geçer — `glossary_proper_noun`), alfanümerik oranı, Türkçe karakter sayısı, **Türkçe morfoloji sonekleri**, `tr_lang_detector` skoru, draw-command/garbled string reddi. Eşik: normal 0.38 / strict 0.45.
- **Retry merdiveni** (`main.py:2010-2130`): boş/sansürlü/kopya tespiti → **3 alt-retry** (2-3sn bekleme) → hâlâ başarısızsa **satır-satır mod** (1:1 = kayma imkânsız) → hâlâ başarısızsa **API key rotasyon fallback** → son çare **orijinal metni koru** (dosya bozulmaz).
- `<br>` → `\N` dönüşümü, çift `\N` kırpma retry içinde de (`main.py:2106-2110`).
- 402 erken tespiti ("orijinal döndü → kota", retry kırılır).

### K6 — Restore (yerine koyma) ✅ beklentimin çok üzerinde

`ass_tag_extractor.restore_ass_tags()` — 4 pass:
1. Özel karakterler (`__ASSNL__` vb.) → geri.
2. Exact placeholder eşleşmesi.
3. **Fuzzy kurtarma:** `__T 0__`, `__t0__`, `__T0 __`, `[T0]`, `(T0)`, `T0` varyantları.
4. **Akıllı yerleştirme:** pozisyon tag'leri (`\pos \move \org \an \clip \fad...`) → **başa**; stil tag'leri → orantısal kelime pozisyonuna (açılış tag'i kelime BAŞINA, kapanış tag'i kelime SONUNA).
- `restore` **çok yerden çağrılıyor**: `main.py:1508, 1548, 2221, 2276, 2375, 2423, 2595, 2619` (cache'li satırlar, segment modu, dedup kopyaları, retry sonuçları — hepsi restore'dan geçiyor).

### K7 — Çıkış öncesi QA katmanı ✅ (raporumda eksik sayılıyordu, var)

`main.py:2840-2965`:
- **Renk koruma kontrolü:** `subtitle_validator.validate_color_preservation()` — orijinaldeki `&H..&` renkleri ile çeviri sonraki renkleri karşılaştırır; **kayıp ve fazla** renk ayrı ayrı bulunur → `color_lost` quality flag.
- **CPS/CPL doğrulama:** `calculate_cps`, kritik satırlar rapora (`cps_critical`).
- **Timing overlap tespiti:** `find_timing_overlaps` — 100ms+ kritik çakışma bulunur, rapora.
- **QA Rescue Pass:** `ass_qa_checker.run_qa_rescue_pass()` — dosya kaydedildikten **sonra** bellekteki eventleri tarar, **hâlâ İngilizce kalan satırları** bulur, dedup'lu, özel-isim farkında bir şekilde tekrar çevirir, dosyayı **yeniden kaydeder** (kalan/kesilen satırları toplayan son savunma hattı).
- **HTML rapor:** `translation_report.py` (retry'lar, kalite bayrakları, renk kaybı, CPS, overlap dahil).

---

## 2. DOĞRULANMIŞ EKSİKLER (kanıtıyla — öncelik sırasıyla)

### G1 🔴 — Yanıt hâlâ metin tabanlı parse ediliyor; JSON structured output YOK
- **Kanıt:** repo geneli `git grep "response_format\|responseSchema"` → çeviri yolunda **hiçbir eşleşme** (json.loads'lar yalnızca glossary/media_id/notif taraflarında). Parse hâlâ `_PARSE_PATTERNS` (8 regex) + `%60/%40` eşikleri + `split('\n')` son çaresi (`subtitle_translator.py:1544+`).
- **Risk:** pattern hiç eşleşmezse `split('\n')` fallback'i klasik drift üretir; `Translation>` gövdesi çok satırlıysa yanlış bölünme; her yeni model yazım varyasyonu yeni bir pattern gerektirir.
- **Çözüm (mikro):** OpenRouter `response_format: {"type":"json_object"}` / Gemini `responseSchema` ekle; istek: `{"1":"...","2":"..."}`; parse: `json.loads` + anahtar seti `1..N` doğrulaması. Regex zinciri **güvenli yedek olarak** kalsın (silme, geri plana al).

### G2 🔴 — `validate_tag_restoration()` ölü kod (tanımlı, hiç çağrılmıyor)
- **Kanıt:** `git grep validate_tag_restoration FETCH_HEAD` → **tek eşleşme: tanımı** (`ass_tag_extractor.py:598`). Hiçbir çağrıcı yok.
- **Bu fonksiyon ne yapıyor:** restore sonrası `ok / missing_tags / extra_placeholders / score` döndürüyor — yani "model kaç tag düşürdü, kaç fazla placeholder bıraktı" bilgisini üretiyor. **Bu bilgi hiç üretilmiyor, üretilse de kullanılmıyor.**
- **Çözüm (mikro):** `tag_tools.restore_tags_from_placeholders` yanına restore sonrası çağrılacak; `score < 1.0` veya `extra` varsa → retry tetikle veya rapora `tag_lost` flag'i yaz (renk kontrolü gibi).

### G3 🔴 — Restore'un `_missing` listesi sessizce düşürülüyor
- **Kanıt:** `processor/tag_tools.py:91-93`:
  ```python
  restored, _missing = _ass_restore(text, tag_map)
  restored = re.sub(r'__[Tt]\d+__', '', restored)   # kalan kalıntıları SİL
  return restored                                    # ← _missing hiç kullanılmıyor
  ```
- **Anlamı:** extractor akıllı yerleştirme yapıyor (K6.4) ama "yerleşti ama orijinal konumundan farklı yerde" / "hiç yerleşmedi" durumu hiçbir doğrulayıcıya gitmiyor. Kalan `__Txx__` kalıntıları **sessizce siliniyor** (kaybolan tag = kaybolan renk/pos, kullanıcı "AI bozdu" diyor).
- **Çözüm (mikro):** `_missing`'i G2'deki `validate_tag_restoration` sonucuyla birleştir → retry kademesine veya rapora bağla.

### G4 🟡 — Satır başı (leading) override blokları hâlâ AI'a gidiyor
- **Kanıt:** repo geneli `git grep "leading\|LEADING"` → extractor'da yalnızca whitespace trailing/leading yardımcıları; **`^(\s*(?:\{[^}]*\})+)` ayrımı yok**. `{\an8\pos(320,40)\fad..}Merhaba` → `__T0__Merhaba` olarak AI'a gidiyor, AI'ın korumasına bırakılıyor.
- **Risk:** bu tag'ler hiç çevrilmeyecek şeyler; prompt'a "koru" kuralı yazmak yerine **hiç göndermemek** hem prompt'u kısaltır hem restore riskini sıfırlar (llm-subs/rockbenben yöntemi).
- **Çözüm (mikro):** extract sırasında leading bloğu ayır → `tag_map`'e değil, **yerel değişkende** tut → restore'da başa ekle. Prompt kural 13'ün yarısı da böylece gereksizleşir.

### G5 🟡 — Prompt ↔ kod çelişkisi + prompt şişkinliği
- **Kanıt A (çelişki):** prompt kural 14b: *"`__NL__` = same as `__ASSNL__`. Keep it EXACTLY where it is."* ve few-shot'ta `__NL__` örnek olarak verilmiş — ama batch yolu `main.py:1385-1392`'de `__NL__`'yi AI'dan **gizliyor** (boşluğa çeviriyor). Yani model'e "dokunma" dediğimiz token'ı zaten görmüyor; kural ve few-shot **gereksiz yük** (üstelik modeli yanlış yönlendirebilir: görmediği bir token'ı "tutmaya" çalışabilir).
- **Kanıt B (şişkinlik):** system prompt ~4 KB + 12 few-shot + placeholder kuralları + glossary + media context + `[SIGN]` kuralları → doküman 02'nin tespiti: kolayca 8-12K token. Yedek model `gemini-2.0-flash-lite:free` (`subtitle_translator.py:175-177`).
- **Çözüm (mikro):** kural 14b'yi few-shot'la birlikte temizle (gizleniyorsa); few-shot 12→4; glossary'yi user sonuna taşı.

### G6 🟡 — Encoding fallback zincirinde **cp1254 yok** (Türkçe riski)
- **Kanıt:** `ass_reader/reader.py:207-223` — charset-normalizer + ftfy **var** (güzel!), ama denenekler:
  `[tespit edilen, 'utf-8-sig', 'utf-8', 'cp1252', 'latin-1']` → **`cp1254` listede değil**.
- **Risk:** charset-normalizer Türkçe metni çoğu zaman `cp1252` olarak raporlar (alt küme olduğu için); `ş→¿, ğ→ž, ı→ı?` mojibake → verifier "garbled" der veya model "tamir" edip uydurur. Ayrıca `media_id/episode.py:135,180` kendi listelerinde `shift-jis/latin-1` var, cp1254 yok.
- **Çözüm (mikro):** `'cp1254'`'ü `cp1252`'den **önce** ekle (`... 'utf-8', 'cp1254', 'cp1252', 'latin-1'`).

### G7 🟡 — Tespit edilen sorunlar raporlanıyor ama otomatik onarılmıyor
- **Kanıt:** renk kaybı (`main.py:2296-2310`) → yalnız `color_lost` **flag**'i; CPS kritik → flag; overlap → flag. Onarım yok (renk tag'i kayıpsa kaybedildi gitti).
- **Çözüm (mikro):** `validate_color_preservation` `extra`/`missing` döndüğünde, `missing` renkleri (ve genel tag kaybını G2 ile) restore'a **geri besle**: kaybedilen `&H..&`/tag'ler orijinal konumuna eklenir — API çağrısı gerektirmez, deterministiktir (TransLora'nın "deterministik onarım" fikri).

---

## 3. Öncelikli mikro-düzeltme planı (kod değişikliği az, etki büyük)

| # | Boşluk | Dosya | Değişiklik | Etki |
|---|---|---|---|---|
| 1 | G1 JSON çıktı | `subtitle_translator.py` (batch isteği + parse) | `response_format/responseSchema` ekle; `json.loads`+1..N anahtarı; regex zincirini yedeğe al | 🔴 Drift büyük ölçüde biter |
| 2 | G3+G2 missing → aksiyon | `tag_tools.py:91` + `ass_tag_extractor.py:598` | `_missing` + `validate_tag_restoration` sonucunu `score<1` → retry/rapor | 🔴 Sessiz tag kaybı görünür + onarılır |
| 3 | G4 leading blok | `ass_tag_extractor.py` extract/restore | Leading bloğu AI'a verme, restore'da başa ekle | 🟡 Prompt kısalır, pos/fad hiç bozulmaz |
| 4 | G5 prompt diyeti | `prompt_template.json` | `__NL__` kuralını+örneklerini temizle, few-shot 12→4 | 🟡 Zayıf modelde kural tutma artar |
| 5 | G6 cp1254 | `ass_reader/reader.py:223` (+ `episode.py` listeleri) | `'cp1254'` ekle | 🟡 Türkçe mojibake biter |
| 6 | G7 deterministik onarım | `main.py` (renk/flag blokları) | missing tag/renkleri geri besle | 🟡 Kalite artar, API maliyeti 0 |

---

## 4. Dürüst kayıt: önceki raporla karşılaştırma

- **Abarttığım yer:** "yanıt parse'ı kırılgan" derken 8'li fallback zinciri, ön-işleme (markdown/preamble/suffix), %60/%40 eşikleri, fuzzy `Original>` eşleşmesi ve hedefli mini-retry'ı **hafife almıştım** — bu katman tahmin ettiğimden çok daha sağlam.
- **Az söylediğim yer:** QA Rescue Pass, renk koruma, CPS/overlap denetimi, translation_verifier'ın 9 sinyalli doğrulaması ve 4 katmanlı restore (fuzzy + akıllı yerleşim) raporda tam hak ettiği yerde değildi — bunlar ciddi mühendislik.
- **Doğru çıkanlar (kanıtlandı):** JSON structured output **yok**; `_missing` **kullanılmıyor**; `validate_tag_restoration` **ölü**; leading blok ayrımı **yok**; prompt şişkin + `__NL__` çelişkisi **var**; cp1254 **eksik**.
- **Sonuç:** "Köprü sağlam; sorun köprünün orta hattında" teşhisi aynen geçerli. Bu 6 mikro-düzeltme (özellikle 1 ve 2) uygulandığında "AI sapıyor" şikayetleri belirgin şekilde azalır; hepsi düşük riskli, yerel değişikliklerdir.
