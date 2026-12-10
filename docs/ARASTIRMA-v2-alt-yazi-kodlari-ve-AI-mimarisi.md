# NEXUS PRO — Alt Yazı Formatlarındaki Tüm "Kodlar" ve AI Öncesi Temizleme: **KAPSAMLI ARAŞTIRMA RAPORU (v2)**

> **Tarih:** 10 Aralık 2026
> **Kapsam:** ASS/SSA, SRT, WebVTT + popüler/az bilinen tüm alt yazı formatlarındaki renk, konum,
> hizalama, karaoke, animasyon, SDH, konuşmacı, yayın kontrol kodları, görünmez karakter vb.
> **tüm işaretlemelerin**; AI çevirisine gönderilmeden önce nasıl hatasız ayrıştırılacağını ve
> geri nasıl yerleştirileceğini araştıran rapor. Dil odakları: **Türkçe / İngilizce**.
>
> **Yöntem:** (a) Deep web araştırması (Aegisub resmi dokümanları, W3C/MDN, Subtitle Edit resmi
> dokümanları, kütüphane README'leri, hazır AI çeviri projelerinin mimari notları),
> (b) **GitHub API ile canlı bakım doğrulaması** (45+ repo'nun yıldız/son güncelleme/lisans verisi
> 10.12.2026'da sorgulandı), (c) Google Drive'daki önceki araştırmaların okunması
> (`01-Alt-Yazi-Kodlari-ve-AI-Oncesi-Temizleme-Arastirmasi.md`, `02-NEXUS-PRO-Diyagnoz-ve-Oncelikli-Duzeltmeler.md`),
> (d) `BlackDamage-Plugin/nexus-panel` repo'sunun kod dalının (`arena/e6aae6f1-nexus-panel`)
> **salt-okunur** doğrulanması.
>
> **Bu rapor neyi ekliyor?** Önceki iki dokümanı tekrarlamıyor; üzerine şunları ekliyor:
> 1) "Sürekli güncellenen" şartını **canlı GitHub verisiyle** kanıtlaması, 2) yayın/binary format
> sözlüğü (SCC/CEA-608, EBU STL) ve **Türkçe kodlama** (cp1254) derinlemesine, 3) dil dil
> kütüphane kataloğu + bakım durumu, 4) kod tabanıyla birebir eşleşen **7 katmanlı entegrasyon
> mimarisi**.

---

## 0. Özet (TL;DR) — "Bir tanem", tek cümlelik cevaplar

1. **"Tüm bilinen + bilinmeyen kodları bilecek tek açık kaynak program" yok — ama seviye atlatan
   bir yığın var:** en kapsamlı tek araç **Subtitle Edit** (380+ format, otomatik format algılama,
   `seconv` CLI, **15.280★, son push: bugün**); ASS kodlarının "gerçek anlamının" kaynağı
   **libass** (`ass_parse.c`, **1.219★, son push: 08.12.2026**); Python'da **pysubs2 + bubblesub
   ass_tag_parser** (iki ikisi de zaten nexus-panel'de `_vendor/` içinde). Sektörün "tek program"
   yerine uyguladığı şey **katmanlı bir pipeline**'dır: *ham dosya asla AI'a gitmez; yerelde
   ayrıştırılır, sadece görünür metin gider, çeviri sonrası her şey yerine oturtulur ve çıktı
   mutlaka doğrulanır.*
2. **"AI sapıyor" teşhisi önceki raporda (02) konmuştu; bu oturumda kod tarafını doğruladım:**
   `translator_pkg/subtitle_translator.py` satır 1544'te hâlâ metin tabanlı `_PARSE_PATTERNS`
   regex'i var, hiçbir yerde `response_format`/`responseSchema` (JSON structured output) **yok**;
   `processor/tag_tools.py` satır 91'de `_missing` listesi hâlâ **hiç kullanılmıyor** (sessiz
   tag kaybı). Yani 02 raporundaki P0-1, P0-2, P1-2 **uygulanmamış** — sorun hâlâ duruyor.
3. **"Sürekli güncellenen" şartı doğrulandı:** aşağıdaki tablolardaki her repo GitHub API'sinden
   10.12.2026'da sorgulandı. Canlı olanlar (push tarihi Ekim–Aralık 2026) ile **bayat olanlar**
   (son push 2018/2022/2024) açıkça ayrıştırıldı — bayat kütüphaneye üretimde güvenilmez.
4. **Nihai öneri (özet):** Mevcut vendored Python yığınını **değiştirme**; üzerine şu 4 eki
   ekle: (i) **cp1254/BOM algılayıcı** (Türkçe dosyalar), (ii) **WebVTT için tam ayrıştırıcı**
   (webvtt-py), (iii) **JSON structured output** + placeholder integrity doğrulayıcısı,
   (iv) **çıkış sanitization + round-trip QA**. Ayrıntı Bölüm 5'te.

---

## 1. Sorunun kökü: AI neden "sapıyor"? (kısa özet + bu oturum kanıtı)

AI'a ham alt yazısı gittiğinde model şunları "diyalog" sanır:

| Gürültü | Örnek | Modelin tipik tepkisi |
|---|---|---|
| Zaman kodu + sıra no | `1` / `00:00:01,500 --> 00:00:04,000` | Satırları kaydırır, sayıyı metne karıştırır → **drift** |
| ASS override blokları | `{\an8\pos(320,40)\c&H00FF00&}Merhaba` | `\pos`'u çevirmeye çalışır veya metne yazar |
| Çizim komutları | `{\p1}m 0 0 l 120 0 120 40 0 40` | Koordinatları "cümle" sanır |
| Karaoke süreleri | `{\k25}Mer{\k30}haba` | Hece sürelerini metne taşır |
| VTT blokları | `NOTE`, `STYLE`, `REGION`, cue settings | CSS/REGION satırlarını çevirir |
| HTML/artık tag'ler | `<font color="#ff0000">`, `{\an8}` | Kapanmamış tag'ler, yutulmuş metin |
| Görünmez karakterler | U+200B, U+FEFF, LRM/RLM, NBSP | Tokenizer bozulur; Türkçe `İ/i` normalizasyonu çöker |
| Hatalı kodlama | cp1254 yerine cp1252 varsayımı | `ş/ğ/ı` mojibake → model "tamir" edip uydurur |

**Sektör kanıtı (hepsi aynı cümleyi tekrar ediyor):**

> *"Timecodes, cue numbers, ASS headers, and VTT cue IDs are extracted locally — only dialogue
> text is sent to the engine, so the model can never disrupt your timeline."* —
> [rockbenben/subtitle-translator](https://github.com/rockbenben/subtitle-translator) (1.226★, API ile 09.12.2026'da güncellendi)
> *"Design invariant: the raw file is never sent to the LLM."* — azratul/llm-subs [id:2](https://github.com/azratul/llm-subs)
> *"Timing and styling never reach the engine, only text and light cue markers."* —
> [MontageSubs/subtitle-translator](https://github.com/MontageSubs/subtitle-translator) (97★, 02.12.2026)
> *"Override tags are stripped before sending to the AI and reinserted after — the AI never sees
> formatting noise."* — [imanedr/SubtitleTools](https://github.com/imanedr/SubtitleTools)

**Bu oturumda kod dalında doğrulananlar** (`arena/e6aae6f1-nexus-panel`, salt-okunur):

- ✅ İyi: `_vendor/pysubs2` (tüm format okuyucuları: subrip, substation, webvtt, ttml, sami, mpl2, microdvd, tmp, whisper), `_vendor/ass_tag_parser` (bubblesub, draw parser dahil), `_vendor/pyonfx`; `tag_library/core.py` (A1–A14 satır sınıflandırma); `extract_tags_with_placeholders` inline comment'leri (`{-san}`) zaten siliyor.
- ❌ Hâlâ duran sorun 1: `subtitle_translator.py:1544` → `_PARSE_PATTERNS` (metin tabanlı `#N / Original> / Translation>` protokolü + regex parse). `grep response_format|responseSchema|json.loads` → **sonuç yok**.
- ❌ Hâlâ duran sorun 2: `tag_tools.py:91` → `restored, _missing = _ass_restore(...)`; `_missing` sonrası sadece `__Txx__` kalıntıları siliniyor, **`_missing` hiç değerlendirilmiyor** → model tag sildiğinde sessiz kayıp.
- ⚠️ Not: Bu oturumun branch'i (`arena/5b354516-nexus-panel`) yalnızca **veri/varlık katmanını** (phrases.json, glossary, freq bin, font) taşıyor; kod `arena/e6aae6f1-nexus-panel` dalında. Uzak repo'da yalnızca `main` ve bu kod dalı var.

---

## 2. Format evreni ve içindeki tüm "kodlar" — tam sözlük

### 2.1 ASS / SSA — en karmaşık olan (AI'ın en çok öldüğü yer)

Dosya bölümleri: `[Script Info]` (PlayResX/Y, WrapStyle, ScaledBorderAndShadow), `[V4+ Styles]`
(Fontname, PrimaryColour, Alignment, MarginL/R/V, Outline, Shadow…), `[Events]` (Dialogue/Comment/
Picture/Sound/Command satırları), opsiyonel `[Fonts]`, `[Graphics]`, `[Aegisub Project Garbage]`.

`Dialogue:` satırındaki `Text:` alanı içindeki `{...}` blokları **override blokları**dır.
Tam kategori tablosu (resmi Aegisub referansı [id:1](https://aegisub.org/docs/latest/ass_tags/)):

| Kategori | Tag'ler | Not |
|---|---|---|
| **Satır başı konum (satırda en fazla 1, birbiriyle dışlayıcı)** | `\pos(x,y)` · `\move(x1,y1,x2,y2[,t1,t2])` · `\org(x,y)` · `\clip` / `\iclip` · `\fad(in,out)` · `\fade(a1..a3,t1..t4)` | `\pos`+`\move`, `\clip`+`\iclip`, `\fad`+`\fade` karşılıklı dışlayıcı; **satır başında olanlar AI'a asla gönderilmemeli** |
| **Hizalama** | `\an1`–`\an9` (numpad: 1=alt-sol … 8=üst-orta … 9=üst-sağ) · `\a<pos>` (eski SSA, deprecated) | `\an8` = altyazılarda en sık "üst-orta pozisyon kodu" |
| **Renk (BBGGRR hex, `&H..&`)** | `\c`(=\1c) · `\1c` dolgu · `\2c` karaoke ikincil · `\3c` kenarlık · `\4c` gölge | Örnek: `{\c&H00FF00&}` |
| **Alfa** | `\alpha` · `\1a`–`\4a` | `&H00&`=opak, `&HFF&`=tam şeffaf |
| **Font** | `\fn` · `\fs` · `\fscx` · `\fscy` · `\fsp` · `\fe<kodlama>` | `\fe128` = Shift-JIS (Japon dosyalarda sık) |
| **Stil bayrakları** | `\b0/\b1` (ve `\b<0-1000>` ağırlık) · `\i0/1` · `\u0/1` · `\s0/1` · `\r` / `\r<Stil>` | `\r` satır stilini sıfırlar |
| **Kenarlık/gölge/blur** | `\bord` · `\xbord` · `\ybord` · `\shad` · `\xshad` · `\yshad` · `\be` · `\blur` | `\xshad` negatif olabilir, `\shad` olamaz |
| **Döndürme/perspektif** | `\fr` · `\frx` · `\fry` · `\frz` · `\fax` · `\fay` | |
| **Animasyon** | `\t([t1,t2,][accel,]tag...)` | 4 farklı imza; içine yalnızca belirli tag'ler girebilir |
| **Karaoke (centisaniye!)** | `\k` · `\K` · `\kf` · `\ko` · `\kt` | `\K`≠`\k`; `\kt` sonraki hece başlangıcını kurar |
| **Çizim (vektör)** | `\p0`…`\p9` | Sonraki koordinatlar çizimdir (`m 0 0 l …`, Bezier `b`) — **diyalog değildir** |
| **Satır kırılımı** | `\N` (zorlu) · `\n` (yumuşak) · `\h` (kırılmaz boşluk) | Çevrilecek parçalar olarak **korunmalı** (placeholder) |
| **Bilinmeyen etiket** | Örn. `{\blargh}` | Spec: *"Unrecognized text within override blocks is silently ignored"* → **gruplar serbestçe yorum/etiket yazabilir** [id:1](https://aegisub.org/docs/latest/ass_tags/) |

Ek gerçekler:
- Fansub'larda sık: `Signs`, `OP`, `ED`, `Karaoke`, `Title`, `Staff` **style**'ları — genelde çevrilmemeli (çizim/efekt satırlarıdır).
- FFmpeg ASS→SRT `{...}` bloklarını siler ama `{\p1}` koordinatlarını ve style adlarını **silmez** — tek başına yeterli değildir.
- Subtitle Edit'in tam tag referansı ayrı bir sayfada yayımlanmıştır: [ASSA override tags](https://www.nikse.dk/subtitleedit/formats/assa-override-tags) [id:5](https://www.nikse.dk/subtitleedit/formats/assa-override-tags).

### 2.2 SRT (SubRip) — "sade" görünen ama kirletilebilen

Yapı: sıra no + `HH:MM:SS,mmm --> HH:MM:SS,mmm` + metin. Resmi spec yok; fiilen dolaşımda olanlar:

- HTML benzeri tag'ler: `<i> <b> <u>`, `<font color="#RRGGBB">`, `<font face>`, `<span style>`, `<div>/<p>`
- ASS artıkları: kötü dönüştürücülerden kalan `{\an8}`, `{\i1}` parçaları
- HTML entity'leri: `&amp; &nbsp; &#39;`
- SDH/erişilebilirlik işaretleri: `[KAPI ÇARPAR]`, `(FISILDAYARAK)`, `MARY:`, `♪♫`, `#şarkı#`
- Görünmez Unicode: U+200B, U+FEFF (BOM), U+200E/200F (LRM/RLM), U+00A0 (NBSP), akıllı tırnaklar, U+2026, em-dash
- **Bozuk kodlama: BOM'suz Türkçe dosya için cp1254 (Windows-1254) şart**; cp1252 varsayımı `ş→¿`, `ğ→ž` üretir.

### 2.3 WebVTT — spec'i en katı olan

Kaynak: W3C [id:3](https://www.w3.org/TR/webvtt1/), MDN [id:4](https://developer.mozilla.org/en-US/docs/Web/API/WebVTT_API/Web_Video_Text_Tracks_Format):

| Yapı | Örnek | AI'a gitmeli mi? |
|---|---|---|
| Zorunlu başlık | `WEBVTT` (+ opsiyonel metin başlığı, `X-TIMESTAMP-MAP`) | Hayır |
| Bloklar | `NOTE ...`, `STYLE ...` (CSS `::cue`), `REGION id:...` | Hayır — asla diyalog değil |
| **Cue settings** (zaman satırının sağı) | `line:90% align:center position:50% size:80% vertical:rl region:fred` | Hayır (konum/boyut/hizalama) |
| Cue identifier | zaman satırının üstündeki etiket | Hayır |
| Stil tag'leri | `<b> <i> <u>` · `<c.class>` · `<ruby>/<rt>` · `<v Speaker>` · `<lang>` | Metin korunur, tag'ler ayrılır; `<v>` **konuşmacı adıdır, çevrilmez** |
| **Inline timestamp (karaoke)** | `<00:01:15.500>` | Hayır — kelimeleri zaman damgasına böler |
| Karakter referansları | `&amp; &lt; &gt; &#39;` | Çözülüp metne çevrilmeli |
| Zaman formatı | `MM:SS.mmm` / `HH:MM:SS.mmm` (virgül değil **nokta**) | Hayır |

Önemli: VTT her zaman UTF-8'dir; cue metninde düz `&` ve `<` **yasaktır** (escape zorunlu) —
"bozuk" dosyalarda escape edilmemiş karakterler parser'ı düşürebilir. REGION ayarları
(`width/lines/regionanchor/viewportanchor/scroll`) neredeyse hiçbir oynatıcıda desteklenmez
ama dosyada durur [id:5](https://subtool.cc/help/en/pages/webvtt-protocol-guide.html).

### 2.4 Diğer metin formatları

| Format | Uzantı | İçindeki "kodlar" | Kullanım |
|---|---|---|---|
| **TTML / IMSC / DFXP / iTT** | `.ttml .dfxp .itt` | XML; `<span tts:color tts:fontSize tts:fontStyle tts:backgroundColor>`, `<br/>`, region'lar | Yayın, Netflix/Prime/Apple teslimatı |
| **SAMI** | `.smi .sami` | HTML benzeri `<SYNC Start=...>`, `<P Class=...>` | Eski Windows Media |
| **MicroDVD** | `.sub` | `{frame}text` — **frame tabanlı**, fps gerekir | Eski player'lar |
| **MPL2** | `.mpl2` | `[start][end]text` (desise ms) | MPlayer |
| **SubViewer** | `.sbv .sub` | `00:00:01.50,00:00:04.00` + alt satırda metin | Eski |
| **TMPlayer** | `.tmp` | `[ss]text` / `[ss.ss]text` | Eski |
| **LRC** | `.lrc` | `[mm:ss.xx]` + şarkı sözü (+ Enhanced LRC `<00:12.34>`) | Şarkı |
| **USF** | `.usf` | XML,Universal Subtitle Format v1.1 | Eski |
| **YouTube timed text** | `.ytt .srv3 .srv2 .srv1` | XML; `<text start dur>` + renk/konum attributeleri | YouTube dışa aktarım |
| **SBV** | `.sbv` | `0:00:01.500,0:00:04.000` (Google) | YouTube |

### 2.5 Yayın / binary formatlar (mezarda ama arşivde yaşıyor)

- **SCC (Scenarist Closed Caption)** — ABD yayını, CEA-608'in hex metin kodlaması:
  `Scenarist_SCC V1.0` başlığı, kare başına 2 byte'lık hex çiftleri; **okunabilir metin yoktur**.
  Renk/konum/silme her şey iki byte'lık **control code**'larda: `9420` (RCL/pop-on yükle),
  `942f` (EOC/ekrana bas), `942c` (EDM/ekranı sil), `94ae` (ENM), `9425-94a7` (roll-up 2/3/4 satır),
  `9429` (paint-on), PAC (satır+sütun+renk; sütun 4'ün katı olmalı), `97a1/a2/23` (Tab Over),
  `8080` (null padding). 15 satır × 32 sütun ızgarası, 29.97 fps, odd-parity bit [id:1](https://www.closedcaptioncreator.com/blog/articles/scc-file-format-explained.html) [id:3](https://www.closedcaptionconverter.com/formats/scc/).
  → Çeviri hattında metne dönüştürülmeden **asla** AI'a gitmez; dönüştürücü: Subtitle Edit veya CCExtractor.
- **EBU STL** — Avrupa yayını, **binary**: 1024 byte'lık GSI header (frame rate, karakter tablosu
  dil kodu, program başlığı, MNC…) + 128 byte'lık TTI blokları (in/out timecode, dikey konum,
  justification, 112 byte metin + teletext renk/yükseklik kontrol kodları) [id:5](https://www.closedcaptionconverter.com/formats/ebu-stl/).
  DİKKAT: `.stl` uzantısı **iki farklı formatı** da işaretler (EBU STL binary vs Spruce/DVD Studio Pro düz metin) [id:2](https://capz.app/blog/subtitle-file-formats).
- **MCC, DVB teletext, ARIB STD-B24, VobSub (.sub/.idx), Blu-ray PGS (.sup)** → görüntü tabanlı;
  metne **OCR** ile dönüştürülür (Subtitle Edit'in OCR motoru, Tesseract).
- **Matroska/MP4/TS içine gömülü track'ler** → ffmpeg/mkvextract ile dışarı alınır
  (CEA-608/708, tx3g, wvtt, stpp dahil).

### 2.6 Kodlama & görünmez karakterler (Türkçe odaklı kritik kısım)

- **Türkçe için kodlama sırası:** BOM var mı? → strict UTF-8 → **cp1254 (Windows-1254)** → cp1252 →
  charset-normalizer istatistiksel çözüm. `lang` ipucu olarak kullanılabilir
  (`tr` → cp1254 önceliği). llm-subs tam bunu yapıyor: BOM → UTF-8 → codepage hint → charset-normalizer.
- Görünmez temizliği: U+200B/ZWJ/ZWNJ, U+FEFF, U+200E/200F, U+00A0 (NBSP→space),
  Unicode normalize NFC, akıllı tırnak→düz tırnak kararı (çeviri kalitesi için tercihe bağlı),
  çift boşluk kırpma. **Tokenizer'ı bozan asıl düşman bunlardır, tag'ler değil.**

### 2.7 "Bilinmeyen kodlar" gerçeği — ve doğru strateji

ASS spec'i kapalı değil ama **tam değil**: spec dışı etiketler render'larda **sessizce yoksayılır**
[id:1](https://aegisub.org/docs/latest/ass_tags/). Bunun iki sonucu:

1. ❌ **Yanlış strateji:** "bilinen + bilinmeyen tüm kodları listeleyip regex'le silmek" —
   liste her zaman eksik kalır (gruplar `{-san}`, `{-ts}`, `{bro wtf}` gibi yorumlar yazar;
   bilinmeyen tag'ler spec'e göre geçerli sayılır).
2. ✅ **Doğru strateji (üç katman):**
   - **Katman A — yapısal parser:** her `{...}` bloğunu *generic* tokenize et (açılış `{\` ise tag,
     değilse yorum/sil), bilinenleri kategoriye ayır (Aegisub referansı + Subtitle Edit sayfası +
     `libass/ass_parse.c` = üç senkron kaynağı), bilinmeyenleri "bilinmeyen-ama-yapısal" diye
     koru/sil.
   - **Katman B — yerel sınıflandırma:** `tag_library/core.py` A1–A14 mantığı (çizim, per-char
     typeset, clip junk, watermark entropisi, animasyon frame'i, kapanmamış tag) zaten var —
     bunlar AI'a hiç gitmez.
   - **Katman C — son savunma:** restore sonrası **kaynakta bulunmayan** `{...}`/`<...>` kalıplarını
     çıkışta sil (Bölüm 5, L7). Model uyduruğu tag hiçbir zaman dosyaya sızmaz.

> "Tüm bilinen + bilinmeyen kodları bilecek program" dediğinde aradığın şey aslında **Katman A'nın
> kombinasyonudur:** *generic tokenizer + senkronize bilinen-tag veritabanı + bilinmeyenleri
> güvenle yok sayan/temizleyen sanitizasyon.* Tek başına hiçbir kütüphane bunu "sürekli güncellenen
> liste" olarak sunmaz; en yakın üç kaynak: **Aegisub resmi docs**, **Subtitle Edit ASSA reference**,
> **libass kaynak kodu**.

---

## 3. Açık kaynak "kod bilen" araç kataloğu — dil dil + CANLI BAKIM VERİSİ

> Tüm veriler **GitHub API'sinden 10.12.2026**'da sorgulandı (`stars`, `pushed_at`, `license`).
> 🟢 = Ekim–Aralık 2026'da güncellendi (canlı), 🟡 = 2025–2026 başı, 🔴 = 2024 ve öncesi (bayat).

### 3.1 Evrensel / masaüstü (dil farketmez)

| Araç | ★ | Son push | Lisans | Ne yapar | Karar |
|---|---|---|---|---|---|
| **[SubtitleEdit/subtitleedit](https://github.com/SubtitleEdit/subtitleedit)** | **15.280** | 🟢 **10.12.2026** | MIT | **380+ format** oku/yaz/dönüştür, otomatik format algılama, ASSA tool'ları, OCR (SUP/VobSub), gömülü track çıkarma, `seconv` CLI (`--remove-formatting` HTML **ve** ASS override bloklarını tek komutta siler), kütüphane olarak **libse (NuGet)** | ✅ **"Tek program" arayışının cevabı.** Hem kullanıcı aracı hem `seconv` subprocess'i hem de format keşfi için |
| **[libass/libass](https://github.com/libass/libass)** | 1.219 | 🟢 08.12.2026 | ISC | ASS/SSA'nın **de-facto render gerçeği**; `ass_parse.c` bilinen-tag'lerin kanonik uygulaması | ✅ Referans + ffmpeg içinden zaten kullanılıyor |
| **[Aegisub/Aegisub](https://github.com/Aegisub/Aegisub)** | 3.383 | 🔴 01.01.2025 | NOASSERTION (BSD ağırlıklı) | ASS editörü; **resmi docs site'i güncel** (tag referansının ana kaynağı) | ⚠️ Kod sessiz, dokümanlar güncel — referans olarak kullan |
| **[CCExtractor/ccextractor](https://github.com/CCExtractor/ccextractor)** | 922 | 🟢 30.11.2026 | GPL-2.0 | CEA-608/708, teletext, DVB → SRT/VTT/ASS; yayın formatlarının metne dönüşümü | ✅ SCC/broadcast tarafı için |
| **FFmpeg** (+ `subtitles`/`ass` filtresi, `mkvextract`) | — | — | — | Gömülü track çıkarma, dönüştürme, yakma | ✅ Zaten şart |

Kaynaklar: format listesi [id:1](https://subtitleedit.github.io/subtitleedit/reference/supported-formats.html) [id:2](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/reference/supported-formats.md), 335+ format CLI listesi [id:3](https://github.com/SubtitleEdit/subtitleedit/discussions/6993), genel bakış [id:4](https://en.wikipedia.org/wiki/Subtitle_Edit), resmi site [id:5](https://www.nikse.dk/subtitleedit), repo [id:6](https://github.com/SubtitleEdit/subtitleedit), FAQ/libse [id:9](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/faq.md).

### 3.2 Python (nexus-panel'in dili — mevcut yığınla uyumlu)

| Kütüphane | ★ | Son push | Lisans | Ne yapar | Karar |
|---|---|---|---|---|---|
| **[tkarabela/pysubs2](https://github.com/tkarabela/pysubs2)** (v1.9.1) | 462 | 🟢 10.11.2026 | MIT | SRT/ASS/SSA/VTT/TTML/MPL2/TMP/SAMI/Whisper JSON → **tek ASS modeli**; `event.plaintext`; "wild'da çıkan bozuk dosyalar" için tasarlanmış | ✅ **Zaten `_vendor` içinde** — değiştirme |
| **[bubblesub/bubblesub](https://github.com/bubblesub/bubblesub)** (`ass_tag_parser`) | 83 | 🟢 01.12.2026 | GPL-3.0 | Tip-güvenli ASS tag/draw parser (v2.4.1) | ✅ **Zaten `_vendor` içinde** |
| **[glut23/webvtt-py](https://github.com/glut23/webvtt-py)** | 238 | 🟢 06.12.2026 | MIT | Tam WebVTT: cue settings, **STYLE, REGION**, voice span, class, SRT↔VTT dönüşümünde `{\an1-9}`→cue setting çevirisi dahil | ✅ **Önerilen eki:** VTT'de eksik olan tam destek |
| [BrianMcBrayer/webvtt-python](https://github.com/BrianMcBrayer/webvtt-python) | 1 | 🟡 20.02.2025 | MIT | Spec-strict VTT (strict/lenient mod, region doğrulama) | 🟡 Alternatif |
| PyPI `srt` | — | Production/Stable | MIT | Sade SubRip parse/serialize | 🟡 SRT için yeterli |
| **[ratoaq2/cleanit](https://github.com/ratoaq2/cleanit)** | 27 | 🟢 06.12.2026 | Apache-2.0 | Java: SDH/OCR kalıntı temizliği (köprü projesi) | 🟡 İsteğe bağlı |
| charset-normalizer / ftfy | — | — | — | Kodlama tespiti + mojibake onarımı | ✅ **cp1254 için şart** |
| [YusufBeratZengin/subtitle-tools](https://github.com/YusufBeratZengin/subtitle-tools) | 0 | 🟢 24.10.2026 | MIT | Sıfır bağımlılık: strip-tags, lint | 🟡 Küçük yardımcı |

### 3.3 Node / TypeScript

| Paket | ★ / sürüm | Durum | Karar |
|---|---|---|---|
| **[gsantiago/subtitle.js](https://github.com/gsantiago/subtitle.js)** (`subtitle` npm 4.2.2) | 436★ / npm 16.11.2025 | 🟡 en iyisi | ✅ Node tarafı varsa tek seçim |
| npm `subtitles-parser` 0.0.2, `ass-parser` 0.2.0, `webvtt-parser` 2.2.0 | — | 🔴 **son yayın 2022** | ❌ üretim için önerilmez |
| [tenshowinnovation/subtitle-kit](https://github.com/tenshowinnovation/subtitle-kit) | 0★ | 🟡 09.07.2026 | ⚠️ bakımsız görünen yeni proje |

### 3.4 Go

| Kütüphane | ★ | Son push | Karar |
|---|---|---|---|
| **[asticode/go-astisub](https://github.com/asticode/go-astisub)** | **728** | 🟢 02.12.2026 | ✅ Go'da en kapsamlı: SRT/ASS/VTT/TTML/DFXP/EBU STL/teletext |
| [Songmu/go-webvtt](https://github.com/Songmu/go-webvtt) | 3 | 🟢 17.11.2026 | 🟡 Sadece VTT |
| [yama6a/subtitle-toolbox-go](https://github.com/yama6a/subtitle-toolbox-go) | 0 | 🟢 **10.12.2026** | 🟡 Çok yeni |
| [mouuff/GoSubAI](https://github.com/mouuff/GoSubAI) | 8 | 🟡 09.11.2025 | 🟡 AI pipeline örneği |

### 3.5 Rust

| Kütüphane | ★ | Son push | Ne yapar | Karar |
|---|---|---|---|---|
| **[subtitle-rs/subtitler](https://github.com/subtitle-rs/subtitler)** | 4 | 🟢 30.10.2026 | **17 format** (SRT/VTT/ASS/SSA/MicroDVD/SubViewer/TTML/IMSC/SBV/LRC/SAMI/MPL2/SCC/EBU STL/Spruce/DFXP/iTT/Whisper JSON), hazır `strip()`, encoding tespiti, format auto-detect, CLI+WASM | ✅ "Tek kütüphane çok format" arayan için |
| [OxideAV/oxideav-subtitle](https://github.com/OxideAV/oxideav-subtitle) | 2 | 🟢 07.11.2026 | **Tip ASS tag AST** (`AssTag::Transform/Pos/Move/Karaoke/Color/Alpha…`), `\t` 4 imza, byte-stable emit | ✅ **Referans implementasyon** (tag parser'ı örneklemek için) |
| [adracea/rsubs-lib](https://github.com/adracea/rsubs-lib) | 22 | 🟢 07.10.2026 | SRT/VTT/SSA dönüştürme + renk/zaman değişimi | 🟡 |
| [hey-jj/subcue](https://github.com/hey-jj/subcue) | 0 | 🟢 03.10.2026 | SRT/VTT/ASS parse+compose+convert, Span ağacı ile inline format (**ASS↔SRT tag render**) | 🟡 ilginç |
| [ylysyym/aspasia](https://github.com/ylysyym/aspasia) | 8 | 🔴 27.08.2024 | SRT/ASS/VTT/MicroDVD, loose parse, **strip formatting** | 🔴 bayat |

### 3.6 .NET / Java / Swift / C++

| Kütüphane | ★ | Son push | Not |
|---|---|---|---|
| [kitsumed/SubtitlesParserV2](https://github.com/kitsumed/SubtitlesParserV2) | 8 | 🟢 07.06.2026 | .NET: SRT/LRC/TMPlayer/MicroDVD/SubViewer/SSA/TTML/WebVTT/SAMI/**YouTube srv1-3**/MPL2/USF — **12 format**, auto-detect, LGPL-3.0 |
| **libse (NuGet)** | — | 🟢 | Subtitle Edit'in çekirdek kütüphanesi (BSD) — .NET tarafında 380+ format |
| [caseyscarborough/subtitler](https://github.com/caseyscarborough/subtitler) (Java) | 10 | 🔴 30.01.2024 | SRT/ASS/TTML/DFXP/VTT — bayat ama basit |
| [dioKaratzas/swift-subtitle-kit](https://github.com/dioKaratzas/swift-subtitle-kit) | 10 | 🟡 25.02.2026 | Swift 6: 9 format, unified document, round-trip fidelity |
| [subtitlesdog/Subtitle-Converter](https://github.com/subtitlesdog/Subtitle-Converter) | — | — | .NET: SRT/ASS/SSA/VTT/LRC/SUB + **bilingual çıktı** |
| [sorz/asstosrt](https://github.com/sorz/asstosrt) | 287 | 🔴 2018 | Küçük ASS→SRT referansı (kalıntı temizliği `--only-first-line --no-effact`) |

### 3.7 "Hangi tek araca güveneyim?" karar matrisi

| İhtiyaç | Tek cevap | Gerekçe |
|---|---|---|
| "Bana formatı otomatik algılayıp 380+ formatta okuyup yazsın" | **Subtitle Edit / seconv** | 15.280★, bugün güncellendi, MIT, CLI'si var [id:1](https://subtitleedit.github.io/subtitleedit/reference/supported-formats.html) |
| "Python pipeline'ıma entegre olsun" | **pysubs2 + ass_tag_parser** (zaten var) + **webvtt-py** + **charset-normalizer** | Hepsi 🟢 canlı; nexus-panel'in diliyle uyumlu |
| "ASS tag'lerinin *anlamını* doğru yorumlayayım" | **libass** davranışı + **oxideav-subtitle** AST'si + Aegisub docs | Bilinen-tag kanonik üçlüsü |
| "Tek kütüphaneyle çok format (Rust)" | **subtitle-rs/subtitler** | 17 format, strip, auto-detect |
| "Yayın/binary (SCC/STL/teletext)" | **ccextractor** veya Subtitle Edit | 🟢 canlı |

---

## 4. Hazır AI çeviri pipeline'ları — incelenecek projeler + canlı veri + ödünç alınacak FİKİRLER

| Proje | ★ | Son push | Lisans | Ödünç alınacak tek fikir |
|---|---|---|---|---|
| **[gnehs/subtitle-translator-electron](https://github.com/gnehs/subtitle-translator-electron)** | **1.689** | 🟢 17.10.2026 | MIT | Masaüstü UX: sürükle-bırak toplu çeviri, tag koruma |
| **[rockbenben/subtitle-translator](https://github.com/rockbenben/subtitle-translator)** | **1.226** | 🟢 **09.12.2026** | MIT | "Timecode/cue no/ASS header/VTT cue ID yerelde ayrıştırılır — motora yalnızca diyalog gider"; ID tabanlı protokol |
| [MontageSubs/subtitle-translator](https://github.com/MontageSubs/subtitle-translator) | 97 | 🟢 02.12.2026 | MIT | **Sahne düzeyi bağlam** (satır satır değil, sahne sahne), fansub standartları, glossary+QA |
| **[azratul/llm-subs](https://github.com/azratul/llm-subs)** | 9 | 🟢 14.10.2026 | GPL-3.0 | **Leading override bloğu asla AI'a gitmez**; `event.plaintext` + yerelde ayrıştırma; timing fidelity ±10ms doğrulama |
| [ozeddine/subtranslate](https://github.com/omarzeineddine-ai/subtranslate) | 5 | 🟢 10.11.2026 | MIT | **Drift detection + onarım merdiveni** (batch → yarı böl → 1:1 → orijinal); **structured output (JSON dizi)**; `⏎` sentinel ile çok satırlı cue korunumu |
| [SloMR/TransLora](https://github.com/SloMR/TransLora) | 5 | 🟢 22.10.2026 | MIT | **Blok-level validation** (sayı, zaman damgası değişmedi, boş slot), cast/register prepass, **deterministik onarım** (düşen tag'ler API'siz geri eklenir) |
| [LockhartKZ/SubLLMinal](https://github.com/LockhartKZ/SubLLMinal) | 1 | 🟡 04.07.2026 | MIT | Styling'i **placeholder maskesi** arkasına saklama + otomatik retry (batch → satır satır) |
| [scillidan/subsetzer-fork](https://github.com/scillidan/subsetzer-fork) | 0 | 🟢 21.11.2026 | GPL-3.0 | **Tag protection** chunking; `[MUSIC]` benzeri köşeli parçaları koruma seçeneği |
| [psjmz/ai-subtitle-translator](https://github.com/psjmz/ai-subtitle-translator) | 2 | 🟢 30.10.2026 | AGPL-3.0 | **Cümle-grubu birleştirme** (cue'ları tam cümleye birleştirip zaman çizelgesine geri bölme), sayı-atom koruması (`30%`, `$50` asla bölünmez) |
| [samestrin/llm-translate](https://github.com/samestrin/llm-translate) | 7 | 🟢 08.12.2026 | MIT | **Placeholder ve tag koruma** katmanı |
| [imanedr/SubtitleTools](https://github.com/imanedr/SubtitleTools) | 0 | 🟢 02.10.2026 | MIT | "Tag'ler AI'a gitmeden silinir, sonra geri eklenir — AI format gürültüsünü asla görmez" |
| [hanazaki05/subretrans](https://github.com/hanazaki05/subretrans) | 1 | 🟢 01.10.2026 | MIT | Çift dilli (EN-ZH) ASS'de timestamp eşleştirme + **%100 tag koruma** iddiası |
| [Alberiansyah/Translate-LLM](https://github.com/Alberiansyah/Translate-LLM) | 0 | 🟢 25.11.2026 | — | Yerel llama-server; dedupe + SQLite **translation memory** + context satırları |
| [amin13m/srt-to-dub](https://github.com/amin13m/srt-to-dub) | — | — | — | HTML tag'leri gönderimden önce silme + "sadece yanlışları düzelt" retry prompt'u |
| **Türkçe odaklı:** [redirhan/turkce-altyazi](https://github.com/redirhan/turkce-altyazi) | 0 | 🟢 27.10.2026 | MIT | **Türkçe büyük harf kuralları** (`İSTANBUL`, `I`/`ı` ayrımı), satır bölme kuralları (`ve/ile/bir` satır sonuna gelmez; `de/da/ki/mi` satır başına gelmez) — Türkçe çıktı QA'sı için altın örnek |
| **Türkçe odaklı:** [brkysfcn/altyazici](https://github.com/brkysfcn/altyazici) | 0 | 🟢 05.10.2026 | — | Yerel Whisper+NLLB hattı; cümle bazlı parça üretimi + "çok kısa kalan cümleleri yeniden bölme" |

**Ortak mimari kalıp (hepsi aynı 7 adımı uyguluyor):**

```
[1] Kodlama tespiti → [2] Yerel parse (sadece görünür metin) → [3] Sınıflandırma
    (çizim/OP/ED/karaoke/SDH atla) → [4] Korumalı gönderim (ID + placeholder,
    structured output) → [5] Doğrulama (sayı/sıra/timestamp/placeholder integrity)
    → [6] Onarım merdiveni (retry → yarı → 1:1 → orijinal) → [7] Restore +
    çıkış sanitization + round-trip QA
```

---

## 5. NEXUS PRO'ya entegrasyon mimarisi (kod tabanıyla birebir eşleşen, 7 katman)

> Mevcut durumdan başlıyoruz: parser katmanın (`_vendor/*`, `tag_library`, junk filtreleri,
> placeholder sistemi) **sektör standardının üstünde**. Eksik olan kısımlar aşağıda **kalın**
> ile işaretli.

### L0 — Kodlama katmanı (yeni)
- BOM → strict UTF-8 → **cp1254 (Türkçe)** → cp1252 → charset-normalizer.
- Çıktı her zaman UTF-8 (gerekirse BOM'suz). Görünmez karakter temizliği (Bölüm 2.6).
- *Nerede:* dosya açılış noktası (pipeline giriş).

### L1 — Parse katmanı (mevcut, bir ekleme)
- pysubs2 zaten her şeyi tek ASS modeline indiriyor; **eksik: tam WebVTT** (STYLE/REGION/inline
  timestamp/cue settings) → `webvtt-py` ekle (🟢 06.12.2026).
- Format auto-detect (uzantı + content sniffing) — pysubs2 + webvtt-py birlikte yeter.

### L2 — Sınıflandırma (mevcut — dokunma)
- `tag_library/core.py` A1–A14, `ass_content_classifier`, `ass_line_filter`, junk/entropi
  filtreleri **çalışıyor**. Signs/OP/ED/karaoke/Staff → AI'a gitmez.

### L3 — Bölme katmanı (mevcut + P1-1 eki) ⭐
Üç farklı şey birbirinden ayrılmalı:
1. **Leading override blok(lar)** (`^(\s*(?:\{[^}]*\})+)`): `\an8\pos..\fad..` gibi satır başı
   blokları → **asla AI'a gitmez**, restore'da başa eklenir (llm-subs/rockbenben yöntemi).
   Şu an `extract_tags_with_placeholders` *tüm* tag'leri `__T0__`'a çevirip modele bırakıyor —
   bu, modelin bozamayacağı yere taşınmalı.
2. **Inline dekoratif tag** (`{\i1}`, `{\c&H..&}`): `__Tn__` placeholder ile korunur (doğru tasarım).
3. **Yorum blokları** (`{-san}`, `{bro wtf}`): zaten siliniyor ✅.
4. `\N/\n/\h` → `__NL__/__SL__/__HS__` ✅ mevcut.

### L4 — Gönderim katmanı (P0-1 + P0-2) 🔴🔴
- **JSON structured output:** `#N / Original> / Translation>` metin protokolü +
  `_PARSE_PATTERNS` regex'i (`subtitle_translator.py:1544`) **kaldırılmalı**. Yerine:
  ```json
  {"1": "çeviri satırı bir", "2": "çeviri satırı iki", ...}
  ```
  OpenRouter `response_format`, Gemini `responseSchema` destekliyor. Placeholder'lar metnin
  *içinde* durur, JSON onları korur. Parse: `json.loads` + anahtar seti 1..N doğrulaması →
  kayma imkânsız (subtranslate'in yöntemi).
- **Prompt diyeti:** few-shot 12 → 4; placeholder kurallarının ~%80'i JSON ile gereksizleşir;
  glossary'yi user mesajının sonuna taşı; "en önemli 5 kural" bloğu ekle; yedek modeli
  (`gemini-2.0-flash-lite:free`) placeholder kurallarını taşıyabilecek seviyeye çek.
- Küçük modeller için **batch küçültme + context satırları** (TransLora/Translate-LLM yöntemi).

### L5 — Doğrulama katmanı (P1-2 + P2-2) ⭐
Restore'dan **önce**:
```python
want = re.findall(r'__(?:T\d+|NL|SL|HS)__', src, re.I)
got  = re.findall(r'__(?:T\d+|NL|SL|HS)__', out, re.I)
# missing / extra / order_ok kontrolü — tag_tools.py:91'deki _missing ARTIK KULLANILACAK
```
- `missing/extra/order_ok=False` → **onarım merdiveni:** (1) aynı batch tekrar,
  (2) yarıya böl, (3) satır satır (1:1 = kayma imkânsız), (4) hepsi başarısızsa **orijinal metin**
  (dosya en azından bozulmaz).
- `﴿SEP﴾` sayısı girdi≠çıktı → o satırı retry'a gönder (birleştirm/satlama tespiti).
- Sonuç sayısı, timestamp değişmezliği (±10ms), boş slot, aynen geçirme (untranslated) kontrolleri
  (subtranslate/TransLora deneyimi).

### L6 — Restore katmanı (mevcut + sertleştirme)
- Leading blok başa + inline `__Tn__` yerine + fuzzy restore (`__T 0__`, `[T0]`) ✅ mevcut.
- Yeni: restore **başarısızsa sessiz geçme yok** — L5'e geri bildirim (retry tetikler).
- Ters sıra/çoğaltma (`__T1__ ... __T0__`) düzeltilmeli.

### L7 — Çıkış sanitization + round-trip QA (P2-1) 🔴
```python
src_tags = set(re.findall(r'\{[^}]*\}', source_text))
out = re.sub(r'\{[^}]*\}', lambda m: m.group(0) if m.group(0) in src_tags else '', out)
out = re.sub(r'</?(?:br|b|i|u|font)\b[^>]*>', '', out, flags=re.I)
```
- Kaynakta **olmayan** `{...}`/`<...>` hiçbir zaman çıktıya sızmaz.
- Round-trip QA: stil adı korunumu, leading blok korunumu, timing ±10ms, satır sayısı,
  çift tag dengeleme (`{\i1}`↔`{\i0}`), Türkçe karakter bütünlüğü (İ/ı/ş/ğ —
  turkce-altyazi'nin kuralları).

### Çıktı formatı politikası
- **ASS çıktısı:** her şey korunur (leading blok, style, satır-içi tag'ler).
- **SRT çıktısı:** pozisyon yok → overlap'leri birleştirip üstteki satır önce gelecek şekilde
  flatten (llm-subs yöntemi); yalnız `<i>/<u>` bütün cue'u kaplıysa kalır.

---

## 6. Nihai öneri özeti

1. **Arayışın cevabı tek bir program değil, üçlü stack:** `Subtitle Edit/seconv` (evrensel ağ /
   format keşfi) + **mevcut vendored Python parser'ın** (pysubs2 + ass_tag_parser, zaten elinde)
   + `webvtt-py` ve `charset-normalizer` eklemeleri. "Bilinmeyen kodlar" için **generic
   tokenizer + bilinen-tag veritabanı (Aegisub + nikse + libass üçlüsünden senkron) + çıkış
   sanitization** kombinasyonu — liste tabanlı regex silme asla yetmez.
2. **Öncelik sırası (02 raporunun P0'ları, bu oturumda hâlâ uygulanmamış olduğu doğrulandı):**
   - **P0-1:** JSON structured output → `_PARSE_PATTERNS`'i öldür.
   - **P0-2:** Prompt diyeti + yedek model.
   - **P1-1:** Leading override bloklarını hiç gönderme.
   - **P1-2:** Placeholder integrity + onarım merdiveni (`_missing` artık kullanılsın).
   - **P2-1/2/3:** Çıkış sanitization, `﴿SEP﴾` sayımı, dinamik batch.
3. **Sürekli güncellenme garantisi:** tag veritabanını üç canlı kaynaktan senkronize et
   (Aegisub docs, Subtitle Edit ASSA reference, libass `ass_parse.c`) — hepsi bu araştırmada
   🟢 canlı bulundu. Bayat npm paketlerine (2022) ve 🔴 repolara güvenme.
4. **Türkçe özel:** cp1254 algılayıcı + İ/ı büyük-harf QA + `de/da/ki/mi` satır başı yasağı gibi
   kuralları çıktı doğrulamasına ekle (redirhan/turkce-altyazi'den).

---

## 7. Kaynakça

**Önceki bu oturum dokümanları (Google Drive):**
- `01-Alt-Yazi-Kodlari-ve-AI-Oncesi-Temizleme-Arastirmasi.md` (38 KB, 10.12.2026)
- `02-NEXUS-PRO-Diyagnoz-ve-Oncelikli-Duzeltmeler.md` (12 KB, 10.12.2026)

**Doğrudan araştırmadan (arama sonuçları):**
1. subtitler (Rust, 17 format) — [id:1](https://github.com/subtitle-rs/subtitler)
2. subcue (Rust) — [id:2](https://github.com/hey-jj/subcue)
3. subtitler (Java) — [id:3](https://github.com/caseyscarborough/subtitler/blob/master/README.md)
4. swift-subtitle-kit — [id:4](https://github.com/dioKaratzas/swift-subtitle-kit)
5. Subtitle-Converter (.NET) — [id:5](https://github.com/subtitlesdog/Subtitle-Converter)
6. srt-subtitle-kit (Python) — [id:6](https://github.com/emmam5405/srt-subtitle-kit)
7. aspasia (Rust) — [id:7](https://github.com/ylysyym/aspasia)
8. pysubs2 — [id:8](https://github.com/tkarabela/pysubs2)
9. rsubs-lib (Rust) — [id:9](https://github.com/adracea/rsubs-lib)
10. SubtitlesParserV2 (.NET) — [id:10](https://github.com/kitsumed/SubtitlesParserV2)
11. Aegisub — ASS Override Tags — [id:1](https://aegisub.org/docs/latest/ass_tags/)
12. Aegisub Manual yedek — [id:2](https://drpleaserespect.github.io/aegisub-documentation-backup/ASS_Tags.html)
13. nikse — ASSA override tags — [id:5](https://www.nikse.dk/subtitleedit/formats/assa-override-tags)
14. oxideav-subtitle — tip ASS tag AST (v0.1.3) — [id:9](https://github.com/OxideAV/oxideav-subtitle/releases/tag/v0.1.3)
15. Subtitle Edit — Supported formats — [id:1](https://subtitleedit.github.io/subtitleedit/reference/supported-formats.html)
16. Subtitle Edit — supported-formats.md — [id:2](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/reference/supported-formats.md)
17. Subtitle Edit — Discussion #6993 (335 format CLI listesi) — [id:3](https://github.com/SubtitleEdit/subtitleedit/discussions/6993)
18. Subtitle Edit — Wikipedia — [id:4](https://en.wikipedia.org/wiki/Subtitle_Edit)
19. Subtitle Edit — nikse.dk — [id:5](https://www.nikse.dk/subtitleedit)
20. SubtitleEdit repo (MIT, libse NuGet, seconv) — [id:6](https://github.com/SubtitleEdit/subtitleedit)
21. Subtitle Edit FAQ — [id:9](https://github.com/SubtitleEdit/subtitleedit/blob/main/docs/faq.md)
22. llm-subs — DeepWiki (mimari dökümü) — [id:1](https://deepwiki.com/azratul/llm-subs/2.2-subtitle-io-and-format-handling)
23. azratul/llm-subs — [id:2](https://github.com/azratul/llm-subs)
24. subtranslate (drift detection) — [id:3](https://github.com/omarzeineddine-ai/subtranslate)
25. subretrans — [id:4](https://github.com/hanazaki05/subretrans)
26. subsetzer-fork — [id:5](https://github.com/scillidan/subsetzer-fork)
27. Transl8-LLM — [id:6](https://github.com/Alberiansyah/Transl8-LLM)
28. srt-to-dub — [id:7](https://github.com/amin13m/srt-to-dub)
29. Translate-LLM — [id:8](https://github.com/Alberiansyah/Translate-LLM)
30. TransLora — [id:9](https://github.com/SloMR/TransLora)
31. SubLLMinal — [id:10](https://github.com/LockhartKZ/SubLLMinal)
32. webvtt-py Usage (cue settings, voice, SRT↔VTT) — [id:1](https://webvtt-py.readthedocs.io/en/latest/usage.html)
33. webvtt-python — [id:2](https://github.com/BrianMcBrayer/webvtt-python)
34. W3C WebVTT 1 — [id:3](https://www.w3.org/TR/webvtt1/)
35. MDN — WebVTT formatı — [id:4](https://developer.mozilla.org/en-US/docs/Web/API/WebVTT_API/Web_Video_Text_Tracks_Format)
36. WebVTT Protocol Guide (cue settings/REGION) — [id:5](https://subtool.cc/help/en/pages/webvtt-protocol-guide.html)
37. redirhan/turkce-altyazi (Türkçe İ/ı, satır bölme) — [id:1](https://github.com/redirhan/turkce-altyazi)
38. sorz/asstosrt — [id:2](https://github.com/sorz/asstosrt)
39. Montage Subtitle Translator (sahne bağlamı) — [id:3](https://subs.js.org/subtitle-translator/en/)
40. psjmz/ai-subtitle-translator — [id:4](https://github.com/psjmz/ai-subtitle-translator)
41. brkysfcn/altyazici — [id:5](https://github.com/brkysfcn/altyazici)
42. SCC formatı (CEA-608 control codes) — [id:1](https://www.closedcaptioncreator.com/blog/articles/scc-file-format-explained.html) · [id:3](https://www.closedcaptionconverter.com/formats/scc/)
43. Subtitle File Formats genel bakış — [id:2](https://capz.app/blog/subtitle-file-formats) · [id:4](https://translatebot.dev/en/blog/subtitle-file-format/)
44. EBU-STL formatı (GSI/TTI) — [id:5](https://www.closedcaptionconverter.com/formats/ebu-stl/)

**GitHub API ile 10.12.2026'da doğrulanmış canlı veriler** (yıldız / son push):
SubtitleEdit/subtitleedit 15.280 / 10.12.2026 · rockbenben/subtitle-translator 1.226 / 09.12.2026 ·
gnehs/subtitle-translator-electron 1.689 / 17.10.2026 · libass/libass 1.219 / 08.12.2026 ·
Aegisub/Aegisub 3.383 / 01.01.2025 · asticode/go-astisub 728 / 02.12.2026 · CCExtractor 922 / 30.11.2026 ·
gsantiago/subtitle.js 436 / 24.01.2026 · tkarabela/pysubs2 462 / 10.11.2026 · glut23/webvtt-py 238 / 06.12.2026 ·
MontageSubs 97 / 02.12.2026 · bubblesub/bubblesub 83 / 01.12.2026 · m-lyon/filter-subs 40 / 05.11.2026 ·
NebularNerd/subtotxt 34 / 12.04.2026 · ratoaq2/cleanit 27 / 06.12.2026 · adracea/rsubs-lib 22 / 07.10.2026 ·
azratul/llm-subs 9 / 14.10.2026 · kitsumed/SubtitlesParserV2 8 / 07.06.2026 · mouuff/GoSubAI 8 / 09.11.2025 ·
samestrin/llm-translate 7 / 08.12.2026 · ozzeddine/subtranslate 5 / 10.11.2026 · SloMR/TransLora 5 / 22.10.2026 ·
subtitle-rs/subtitler 4 / 30.10.2026 · Songmu/go-webvtt 3 / 17.11.2026 · psjmz/ai-subtitle-translator 2 / 30.10.2026 ·
OxideAV/oxideav-subtitle 2 / 07.11.2026 · dioKaratzas/swift-subtitle-kit 10 / 25.02.2026 ·
LockhartKZ/SubLLMinal 1 / 04.07.2026 · BrianMcBrayer/webvtt-python 1 / 20.02.2025 ·
imanedr/SubtitleTools 0 / 02.10.2026 · YusufBeratZengin/subtitle-tools 0 / 24.10.2026 ·
yama6a/subtitle-toolbox-go 0 / 10.12.2026 · hey-jj/subcue 0 / 03.10.2026 · scillidan/subsetzer-fork 0 / 21.11.2026 ·
redirhan/turkce-altyazi 0 / 27.10.2026 · brkysfcn/altyazici 0 / 05.10.2026 ·
🔴 bayat: sorz/asstosrt 287 / 2018 · caseyscarborough/subtitler 10 / 2024 · ylysyym/aspasia 8 / 2024 ·
npm subtitles-parser/ass-parser/webvtt-parser → son yayın 2022.
