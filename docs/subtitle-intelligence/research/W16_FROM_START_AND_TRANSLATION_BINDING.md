# W16 baştan sona: kaynak sırası, kod envanteri ve Nexus çeviri sınırı

Tarih: 2026-12-13  
Durum: W16 kayıtları tarihsel tarama anlık görüntüsüdür; bu belge, tarama bulgularının sonradan doğrulanmış mekaniklere bağlanmasını kaydeder.

## 1. W16 nedir?

**W16 = Wave 16**, 1–67 aralığında numaralanmış kaynak gruplarının sonundaki 64–67 numaralı dört gruptur. “16. dosya”, “16. kod” veya ilk araştırma dalgası değildir. Bu depoda Wave 16 için:

| Sıra | Kaynak grubu | Arşiv | Üye |
|---:|---|---:|---:|
| 1 | Item 64 | 2 | 1.259 |
| 2 | Item 65 | 3 | 1.097 |
| 3 | Item 66 | 2 | 1.610 |
| 4 | Item 67 | 2 | 1.600 |
| **Toplam** | **Item 64–67** | **9** | **5.566** |

Kaynak hash/byte üyeliği ve dokuz reviewer batch’i doğrulanmış, 5.566/5.566 parça taranmış, eksik hash sıfırdır. Bu **satır satır insan onayı** ya da sınıflandırma doğruluğu iddiası değildir. Kaynağın başlangıçtan gelen tüm araştırma zinciri, `docs/subtitle-intelligence/research/*_SCAN_V1.md` kayıtlarında 01–15, ardından W11–W16/Item 45–67 sırasıyla durur. İlk gruplar için dosya bazlı kontrol var; sonraki dalga gruplarının çoğu kaynak-hash/reviewer-batch doğrulamasıdır. Item 13 boş kaynaktır; bu yüzden ona içerik taraması atfedilmez.

W16'nın ilk compiler anlık görüntüsü `W16_CODE_SIGNATURE_REGISTER_V1.jsonl` içinde **126 normalize imza** tutar: 108 imza kapalı mekanik ailelerine bağlanmış, 18 imza aday olarak karantinada kalmıştır. Bu sayı bir imza sayısıdır; 5.566 dosyanın her birinin ayrı kod sayısı değildir. `W16_CODE_SIGNATURE_RECONCILIATION_V2.jsonl` V1'i değiştirmeden bugünkü veritabanıyla crosswalk üretir: belgelenmiş `\\xblur` ve `\\yblur` artık bilinen opaque-preserve ASS kökleridir; tarihsel 18 adayın 16'sı karantinada sürer. Bu **V2 çapraz eşleme, dosya içeriklerini yeniden tarama değildir**. Her iki kaydın da kapsam sayıları aynı 5.566 hash toplamından gelir; yeni yeniden-tarama ancak kaynak scan inventory tekrar sağlandığında yapılır.

## 2. Uygulama sınırı: kodu modele değil, yalnız görünür metni modele ver

- ASS'te dengeli `{...}` override bloğu, içindeki standart veya vendor/renderer uzantısı ne olursa olsun aynen korunur. Bilinmeyen ya da yanlış parametreli ASS uzantısı temizlenmez ve modele verilmez. Dengesiz blok, vektör çizim ve zamanlı karaoke cue'su fail-closed kalır.
- SRT/VTT/SBV'de cue numarası, zaman, koordinat/setting, metadata ve biçimlendirme kaynak aralığında kalır. Yalnız diyalog metni koruma katmanından sonra çevrilir; beklenmeyen model cevabı/markup değişikliği yazma kabulünden geçmez.
- Bilinmeyen biçim veya belirsiz sınır otomatik olarak “kod” diye çalıştırılmaz; mevcut aday/opaque/fail-closed yolu korunur. Araştırma katalogları veri indeksidir, çalıştırılabilir regex/kod üretmez.

## 3. Bulgu → mevcut kayıt → doğrulanmış ek → mekanik

### ASS/SSA: 57 kayıtla başlayan veritabanına eklenenler

Standart veritabanı ile generated registry'de eşleşen **57** ASS kökü vardı. VSFilterMod'un yayımlanmış “New Tags” dokümanındaki ve gerçek korpus raporundaki kökler gözden geçirilip eksik olan **30** isim veritabanına eklendi; ardından korpusta karşılaşılan ve belgelenmiş YTSubConverter uzantıları da doğrulanıp eklendi. Güncel toplam **93 ASS kökü + 10 gramer ailesi = 103 registry girdisi**.

Eklenen kökler:

- `\\xblur`, `\\yblur` — yalnız X ya da Y yönünde blur.
- `\\1vc`–`\\4vc` ve `\\1va`–`\\4va` — renk/alpha için dört köşe gradyanı.
- `\\1img`–`\\4img` — her renk/outline/shadow katmanında resim dolgusu; harici resim yolu/argüman çeviri metni değildir.
- `\\fsvp`, `\\fshp`, `\\frs`, `\\z` — satır aralığı, yatay girinti, taban çizgisi eğikliği ve Z koordinatı.
- `\\jitter`, `\\mover`, `\\moves3`, `\\moves4`, `\\movevc`, `\\distort` — sallanma, polar/spline hareket, bağımsız vektör clip hareketi, köşe koordinatlarıyla distorsiyon.
- `\\rnd`, `\\rndx`, `\\rndy`, `\\rndz`, `\\ortho`, `\\blend` — kontur rasgele deformasyonu, projeksiyon ve karıştırma modu.

Bu uzantılar renderer'a bağlıdır; her oynatıcıda çalıştığı iddia edilmez. Nexus çeviri çalışma zamanı hepsini ASS override kabı içinde **opaque korur**; yeni ASS tag'leri model girdisine dönüşmez. Registry davranışı tek tek dinamik olarak yürütmez, kapalı `ass.position_animation_clip_style` ailesi ve mevcut koruma entrypoint'ine bağlar. `\\fsc` mevcut kayda dahil edildi ve VSFilterMod kaynağındaki “iki eksenli aggregate scale” olarak düzeltildi.

Gerçek raporda görülen YTSubConverter kökleri de resmi README ile eşleştirildi: `\\ytshake` bounded konum sarsımı, `\\ytchroma` RGB kopyalarının yaklaşma/dağılma efekti; ikisi kontrol span'i olarak aynen korunur ve görünür konuşma çevrilebilir. README'de tarif edilen ruby grameri `[base/reading]` olduğundan `\\ytruby` için özel tarayıcı eklendi: ruby açıldıktan sonra geçerli annotation çiftinin tamamı opak kalır, çevresindeki düz diyalog çevrilir; bozuk/yarım annotation bütün cue'yu fail-closed yapar. Base ve okuma alanı birlikte çevrilmiyor; hedef dilde eşleşen yeni okuma üretmek için güvenilir eşleme yok ve eski okumanın bırakılması dilsel olarak yanlış olabilir. Modelin yeni ruby bracket'ı enjekte etmesi de kontrol span doğrulamasında kaynak cue'yu korur. `\\ytkt`/`\\ytktFade` gelişmiş karaoke ve hece hizalamasıyla ilişkili olduğundan bütün cue fail-closed kalır. Böylece efekt parametreleri, ruby annotation içeriği ve karaoke sınırları sağlayıcıya gönderilmez.

Ham keşif raporundaki `\\vr`, `\\facx`, `\\ofrz`, `\\fap`, `\\fxcy`, `\\null`, `\\FX` ve kesilmiş/binary örneklerden gelen `\\f`, `\\R`, `\\M` gibi kökler otomatik olarak eklenmedi. Mevcut güvenilir referanslarda bu yazımların semantiği/dilbilgisi doğrulanamadı; mevcut opaque ASS blok koruması içinde kalırlar, modeli görmezler. `\\xblur`/`\\yblur` önceki W16 satırlarında adaydı; o eski imza satırları tarihsel kanıttır, bugünkü refreshed ASS DB'de artık bilinen köklerdir.

### SRT, WebVTT ve legacy text biçimleri

- **SRT koordinatları:** `X1:n X2:n Y1:n Y2:n` zaman satırı eki olarak tanındı ve ayrı code span olur. Zaman satırının tamamı zaten çeviri batch'ine hiç girmez; koordinatların yazılışı değiştirilmez.
- **WebVTT cue ayarları:** `vertical`, `line`, `position`, `size`, `align`, `region` ad/değer grameriyle doğrulanır. Doğrulanmayan suffix aday/karantina kalır. Cue timing satırı model dışıdır; `%`/bölge/konum metni çevrilmez.
- **SRT içinde kalmış ASS hizalama:** `\\an1`–`\\an9` ve legacy `\\a` hizalama değerleri braced `{"\\anN"}` override olarak code span tanınır. Diğer braced ASS/vendor blokları aday/opaque kalır. Runtime dengeli brace bloğunu aynen geri kurar; diğer biçimlendirme markup'ı gibi modele sızmaz.
- **MicroDVD `.sub`:** `{y:...}`/`{Y:...}` yazı stili, `{c:...}`/`{C:...}` BGR renk, `{f:...}` font, `{s:...}` boyut, `{P:...}` yerleşim ve `{o:...}` satır koordinatı; `|` satır ayıracı ve `{DEFAULT}` satırı tanınır. `{H:charset}` yalnız `{DEFAULT}` satırına aittir. `P` için belgelenmiş player/uygulama farkı (0/1 konum ya da X,Y koordinatı) varsa içerik ayrıştırılmaz; her iki biçim de opaque korunur. Kontroller yalnız satır başında/pipe sonrası kabul edilir; kontrol gibi görünen bozuk önek cue'yu fail-closed bırakır. Bu koruma sayesinde stil kodları AI çeviri isteğine gitmez, `|` de model tarafından kaybolmaz.
- **SubViewer2:** `[INFORMATION]`/`[SUBTITLE]`, timing ve `[br]` mevcut parser'da tutulur; `[COLF]`, `[STYLE]`, `[SIZE]`, `[FONT]` stil alanları payload'a karışmayan metadata/stil işaretleri olarak kataloglanır.

## 4. Test ve üretim

Registry `tools/build_subtitle_code_registry.py` ile deterministik üretildi. Güncellenen testler yeni ASS köklerinin tarayıcı tarafından tanınmasını, bilinmeyen köklerin aday kalmasını, SRT koordinatlarının ve VTT ayarlarının ayrılmasını, SRT hizalama bloklarının ve MicroDVD stillerinin model girdisi olmamasını doğrular. ASS `\\N/n/h`, MicroDVD `|`, SubViewer `[br]` ve HTML `<br>` için ek regresyonlar noktalama bitişikliği, duplicate ayraç, boş metin slotu, çoklu break ve kontrol sırası round-trip durumlarını provider spy ile denetler; renderer davranışı iddia etmez. Testler kaynak byte'larının aynen kalması ve yalnız görünür diyalog parçalarının spy-translator'a gitmesi üzerine kuruldu.

Terimler: “tanındı” scanner/registry sınıflandırmasıdır; “renderer tarafından çizilir” anlamına gelmez. Nexus açısından güvenlik kabulü, içeriğin model girdisine sızmaması ve yazım sırasında kontrol span'lerinin kayıpsız geri gelmesidir.

## 5. Semantik kaynaklar

- VSFilterMod tag referansı: https://github-wiki-see.page/m/computerfan/VSFilterMod/wiki/New-Tags
- YTSubConverter tag referansı: https://github.com/arcusmaximus/YTSubConverter
- MicroDVD kontrol kodları: https://en.wikipedia.org/wiki/MicroDVD ve http://subtitles.hardnet.ro/pages/microDVD_pages/documentation.html
- SRT koordinatı/WebVTT ayar grameri: https://github.com/yama6a/subtitle-toolbox/issues/20
- WebVTT cue ayarları: https://developer.mozilla.org/en-US/docs/Web/API/WebVTT_API/Web_Video_Text_Tracks_Format
- Scanner/parser koruma: `tools/scan_subtitle_codes.py`, `subtitle_safety.py`, `subtitle_document.py`; regression: `tests/test_scan_subtitle_codes.py`, `tests/test_subtitle_document.py`, `tests/test_subtitle_safety.py`.
