# ARENA AI #2 — 7 günlük Antigravity HAR denetimi

**Kapsam:** `ag_tools_7day_translation_logs.zip` ve `SUMMARY_7DAYS.md`
**Dönem:** 2026-12-08, 09, 10, 11, 13, 14, 15 (12 Aralık dosyası arşivde yok)
**Dal:** `arena/b6f0cbc6-nexus-panel`
**Gizlilik:** Ham günlükler, kullanıcı diyalogu, e-posta, hesap/anahtar ve istek kimlikleri rapora alınmadı; arşiv ve çalışma çıktıları Git dışında tutuldu.

## 1. Yöntem ve kapsama

- ZIP içindeki yedi günlük TXT dosyasının tamamı programatik olarak okundu: **103.588 satır**, **7.708.530 bayt**; ZIP **2.773.148 bayt**.
- Kayıtlar `ID=` başlığıyla ayrıldı. Genel `={20,}` ayıracı kullanılmadı; medya bağlamı içinde aynı görünümlü ayırıcılar var.
- **1.207/1.207** başlık, URL, varsa ERROR, SYSTEM PROMPT, USER REQUEST ve AI RESPONSE bölümü incelendi. Özet ile durum ve token toplamları birebir eşleşti.
- Dış JSON zarfları ayrı, `content` alanı ayrı değerlendirildi. 4.000 karakterlik dışa aktarma sınırı, modelin gerçekten boş/eksik yanıt verdiği anlamına gelmez.
- Sayılar aşağıda istek, giriş satırı, görünür yanıt veya eşleştirilmiş satır olarak açıkça etiketlenmiştir; bu birimler birbirine karıştırılmadı.

## 2. Günlük ve model istatistikleri

| Gün | İstek | 200 | 403 | 429 | 404 | 500 | Girdi token | Çıktı token |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 08 | 343 | 301 | 34 | 6 | 2 | 0 | 700.109 | 277.981 |
| 09 | 166 | 154 | 12 | 0 | 0 | 0 | 327.947 | 208.649 |
| 10 | 64 | 60 | 4 | 0 | 0 | 0 | 524.169 | 113.754 |
| 11 | 136 | 123 | 13 | 0 | 0 | 0 | 815.988 | 154.137 |
| 13 | 86 | 86 | 0 | 0 | 0 | 0 | 200.219 | 221.839 |
| 14 | 218 | 215 | 1 | 0 | 0 | 2 | 511.268 | 225.801 |
| 15 | 194 | 194 | 0 | 0 | 0 | 0 | 361.787 | 78.677 |
| **Toplam** | **1.207** | **1.133** | **64** | **6** | **2** | **2** | **3.441.487** | **1.280.838** |

Model dağılımı: `gemini-4-hydrogen-medium` 558, `gemini-4-hydrogen-high` 371, `gemini-4-hydrogen-low` 255, `gemini-3.5-flash-lite` 17; `gemini-2.5-flash`, `gemini-3-flash-agent`, `gemini-3.8-flash-tiered`, `gemini-4-neon-medium`, `claude-sonnet-5-5-medium`, `gemini-3.8-flash` her biri 1. İki eski medya isteğinde eşleme `None` idi; bunlar 404 model-not-exist kayıtlarıdır.

## 3. İstek aileleri

| Aile | İstek | 200 | 403 | 429 | 404 | 500 |
|---|---:|---:|---:|---:|---:|---:|
| Batch altyazı | 883 | 829 | 53 | 0 | 0 | 1 |
| Şarkı | 121 | 118 | 3 | 0 | 0 | 0 |
| Tek satır | 65 | 59 | 1 | 5 | 0 | 0 |
| Tek satır / kesilmiş prompt | 29 | 29 | 0 | 0 | 0 | 0 |
| Termbase | 65 | 60 | 4 | 0 | 0 | 1 |
| Medya / eski şema | 16 | 13 | 1 | 0 | 2 | 0 |
| Medya / mevcut şema ailesi | 26 | 25 | 1 | 0 | 0 | 0 |
| Probe | 2 | 0 | 1 | 1 | 0 | 0 |
| **Toplam** | **1.207** | **1.133** | **64** | **6** | **2** | **2** |

## 4. HTTP 200 görünürlüğü ve dışa aktarma sınırı

| Ölçüm | Değer |
|---|---:|
| HTTP 200 | 1.133 |
| Görünür, boş olmayan `content` | 552 |
| `thinking` ve `content` birlikte | 313 |
| `content` alanı görünmeyen HTTP 200 | 581 |
| Bunlardan dış zarfı tam 4.000 karakter olan | 561 |
| Bunlardan 3.995–3.999 arası, kapanmamış zarf | 4 |
| Bunlardan kapalı JSON, `content` yok | 16 |
| Dış zarfı tam 4.000 karakter olan HTTP 200 (içerik görünür olsa da) | 630 |
| `content` alanı görünür ama dışa aktarımda kesilmiş | 46 |
| `content` alanı görünür ve kapalı | 506 |

16 kapalı/contentsiz kayıt: termbase 11, medya-current 3, medya-legacy 1, tek-satır/kesilmiş prompt 1. 13 Aralık gününün 86 kaydı da `thinking_signature` ile kapanmadan bitiyor ve görünür `content` yok. Bu, çalışma zamanı hatası ya da çeviri başarısızlığı kanıtı değildir. HTTP 200 tek başına kullanılabilir çeviri anlamına gelmez.

## 5. Altyazı yanıtı, ASS/HTML ve NX

| Ölçüm | Değer / yorum |
|---|---|
| Batch kaynak girişleri | 9.981 |
| Görünür batch yanıtı | 397 |
| Tam, açıkça eşleşen batch yanıtı | 355; 1.825/1.825 giriş eşleşti, eksik/ekstra 0 |
| Kesilmiş `content` batch yanıtı | 42; 41’i eksik, 1’i tüm girişleri içeriyor |
| Açık `Translation>` olmayan batch yanıtı | 3; kesilmiş yanıtlar içinde |
| Refusal dili içeren batch yanıtı | 6 |
| Batch yanıtında markdown fence | 0 |
| Batch yanıtında ek numara/madde ön eki | 0 |
| Tek satır görünür yanıtı | 45; 45’inde de sayısal ön ek |
| Batch kaynak verisinde ham ASS kaçışı | 115 istekte 297 giriş; `\N`/`\n`/`\h` ailesi |
| Batch kaynak verisinde braced ASS | 0 |
| Şarkı prompt’unda ham ASS talimatı | 121; 4 şarkı yanıtında ham ASS |
| Görünür veri/çıktıda bilinen HTML tag ailesi | 0; sentetik testlerle korunuyor |
| Batch yanıtında modelin eklediği fiziksel devam satırı | 0; yapısal `#N`/`Original>`/`Translation>` satırları ayrı tutuldu |
| NX içeren batch kaynak isteği | 13; 13 giriş, 19 belirteç |
| Kapalı yanıtla eşleşen NX girişleri | 8 giriş, 12/12 belirteç sıralı ve birebir |
| Kesilmiş yanıtta görünür NX eşleşmesi | 4 giriş, 6/6 belirteç birebir |
| NX kaynağı olup çıktısı görünmeyen giriş | 1 giriş, 1 belirteç; hata olarak sayılmadı |
| NX yalnızca bağlamda görünen istek | 25; tamamı önceki diyalog bağlamı |

Toplam NX görünümü: 38 batch isteğinde (13 veri + 25 bağlam), 12 yanıtında. Görünür eşleşmelerde kayıp, tekrar, sıralama hatası veya bozuk NX görülmedi; gözlenemeyen alanlar için sonuç iddia edilmedi. Yeni parser ile 397 görünür batch yanıtının yeniden oynatımında 355 tam, 41 `missing_entries`, 0 çakışan tekrar ve 0 ham çıktı sızıntısı bulundu.

## 6. İngilizce kalan/yarım çıktı

- 1.825 tam eşleşmiş batch girişinde yeni ihtiyatlı kural ile **0 açık, değişmemiş İngilizce cümle** bulundu.
- 276 birebir/aynı sayılan diğer eşleşme; isim, hitap, ünlem ve kekeme/stutter benzeri kısa tokenlar içeriyor. Bunlar çevrilmemiş İngilizce cümle kanıtı değildir.
- 159 karışık İngilizce/Türkçe adayın tamamında Türkçe diakritik, 131’inde yaygın Türkçe sözcük var; bu sayı “çevrilmemiş İngilizce” olarak raporlanmadı.
- 6 refusal dili yanıtı ayrı tutuldu. 42 kesilmiş batch `content` alanı ve 581 görünmeyen `content` alanı kalite değerlendirmesine dahil edilmedi.

## 7. Medya ve termbase şemaları

### Medya

- Eski medya: 16 istek; 12 görünür yanıt, hepsi eski prompt’un tam yedi anahtarlı JSON şemasıyla geçerli. 1 kapalı 200’de içerik yok; 2 model-not-exist 404; 1 hesap 403.
- Mevcut medya: 26 istek; 22 görünür yanıt. 14’ü modern yedi anahtarlı şema, 4’ü eski “folder/episode_title” input-echo şeması, 1’i açıkça istenen `title/year` şeması (fenced), 3’ü kapanmamış string nedeniyle geçersiz JSON. Üç geçersiz JSON’un dış zarfı kapalıdır; dışa aktarma sınırı değildir.
- 4 `missing_keys` ve 4 `unexpected_keys` sayımı, modern şemaya göre eski input-echo varyantının farkıdır; o prompt açık anahtar listesi istemediği için “model eksik anahtar üretti” diye yorumlanmadı.
- Modern `media_id/ai_normalizer.py` kesin yedi anahtarı korur; eksik/ekstra şema için ayrı kural kodu verir. Typed OpenAI içerik, Google thought filtresi ve urllib `body` zarfı desteklenir. Fenced JSON doğrudan ve zarf içinde aynı şekilde reddedilir.

### Termbase

- 65 istek; 60 HTTP 200, 4 hesap 403, 1 stream 500. 15 görünür yanıt: 13 kapalı, 2 kesilmiş.
- 172 eşleme satırı, 77 kaynak=hedef satırı, 1 eşleme olmayan satır; fence, numara veya JSON yok.
- 65 USER REQUEST’in tamamı 4.000 karakterde kesilmiş görünüyor. Eski prompt her kategori için sabit örnekleri tekrarlıyordu; yeni prompt yalnızca istenen kategorileri ve sınırlı metadata’yı gönderiyor.
- `termbase/manager.py` zaten diyalogla eşleşen terimleri `scan_corpus`/`select_active_terms(strict=True)` ile filtreliyor; batch enjeksiyonu varsayılan 900 karakter. Yeni parser yalnızca istenen terimleri kabul eder; çakışan tekrarları kaynakla korur.

## 8. HTTP/proxy ve retry

| Kural | Bulgu / davranış |
|---|---|
| `HTTP_403_ACCOUNT` | 64; 63 hesap doğrulama JSON’u, 1 HTML 403 |
| `HTTP_429_RATE_LIMIT` | 6 |
| `HTTP_404_MODEL_NOT_EXIST` | 2; eski medya ailesi |
| `HTTP_500_STREAM` | 2; 1 batch, 1 termbase; stream collection error |
| `GATEWAY_SCHEDULING` | 71; 63 hesap + 6 rate + 2 model hatası |
| `HTTP_200_NO_CONTENT` | 581 görünmeyen `content`; 16 kapalı, 565 kesilmiş/kapalı olmayan zarf |

Mevcut `provider_guard` AG/Google için 4xx’ü (413 hariç) kilitler; hesap/kota/model hatası tekrar prompt, daha küçük batch veya başka sağlayıcıyla otomatik denenmez. 413 ayrı batch bölme yoludur. 200’de düşünme/usage çeviri sayılmaz. Translator’ın mevcut 5xx backoff’u korundu; termbase AG yoluna HTTP 5xx ve `ChunkedEncodingError` için tek sınırlı tekrar eklendi. Timeout davranışı ve açık OpenRouter hazırlık yedeği opt-in sözleşmesi değiştirilmedi.

## 9. Prompt, token ve enjeksiyon

| Prompt işareti | İstek sayısı |
|---|---:|
| Medya bağlamı | 1.090 |
| Önceki diyalog | 845 |
| Synopsis | 150 |
| Translation notes | 150 |
| Series reference | 65 |
| Idiom | 42 |
| `[LN]` formatı | 121 |
| Ham ASS talimatı | 121 |
| Refusal override ifadesi | 153 |
| English-only ifadesi | 180 |
| Numbered format ifadesi | 88 |
| İnsan diyalogu/format çakışması işareti | 209 |

- 121 şarkı prompt’u `[LN]` ve ham ASS talimatını birlikte içeriyor; 29 kesilmiş tek-satır prompt’u 4.000 karakterde deyim ortasında bitiyor.
- Batch prompt’ları `#N + Original> + Translation>` kullanıyor; eski `[LN]` ve ham ASS örnekleri yeni üretimde kaldırıldı. Tek yetkili format korunuyor.
- Varsayılan bundled sistem prompt’u 1.800 karaktere kadar sıkıştırılıyor; kullanıcıya ait özel prompt disk üzerinde değiştirilmeden korunuyor. Güvenli few-shot örnekleri en fazla 2.
- NX kuralı yalnızca kaynakta NX varsa ekleniyor. Önceki diyalog ve referanslardan NX/ham ASS temizleniyor; 25 bağlam-only NX isteği bu boşluğu doğruladı.
- Deyimler yalnızca mevcut batch’te görünen ifadeler için ekleniyor; idiom bloğundan sonra gelen aktif `BATCH TERMBANK` bloğu artık düşmüyor.

## 10. Uygulanan kural kodları

| Kod | Uygulama |
|---|---|
| `R-BATCH-INDEX` | Açık indeks tek hizalama anahtarı; Original echo çeviri değil; eksik/çakışan indeks kaydırılmaz; küçük eksikler için tek sınırlı kurtarma |
| `R-NX-EXACT` | ASCII `⟪NX_0001⟫` biçimi, birebir sıra ve tekrar kontrolü; kurtarma başarısızsa bozuk/eksik/ekstra belirteçte kaynak korunur |
| `R-RAW-CONTROL` | Modelin ürettiği ham ASS/HTML reddedilir; fiziksel devam satırı raporlanır ve tek cue içinde boşlukla birleştirilir |
| `R-PROMPT-COMPACT` | Çelişen format/ham kod/refusal satırları ve tekrarlar kaldırılır; örnek ve bağlam enjeksiyonu sınırlı |
| `R-MEDIA-SCHEMA` | Modern yedi anahtar kesin; `missing_keys`, `unexpected_keys`, `invalid_schema`, `invalid_json` ayrı; thought/usage çıktı değil |
| `R-TERMBANK` | Dinamik kategori/metadata, sınırlı prompt, yalnızca istenen eşlemeler, çakışan tekrar fail-closed, 5xx tek tekrar |
| `R-ASS-STRICT` | Standalone strict ASS geri yüklemede sıra/tekrar/tek taraflı belirteç hatası; default’ta sıralama/tekrar bozulursa kaynak |

İzinli dosyalar: `translator_pkg/*`, `ass_inline_span_translator.py`, `media_id/ai_normalizer.py`, `termbase/*`, izole testler ve bu rapor. `processor/pipeline/main.py` ve `processor/pipeline_flight_recorder.py` değiştirilmedi.

## 11. Offline doğrulama

- `python -m unittest discover -s tests -p 'test_har_response_and_prompt_audit.py' -v`: **28/28**.
- `python -m unittest discover -s tests -p 'test_*.py' -q`: **1.201 test, OK** (tam unittest keşfi).
- İlgili pytest seti: **386 passed, 1.249 subtests passed**.
- `test_subtitle_safety.py` ek kontrolü: **52 passed, 1 deselected**; deselected test `test_real_corpus_ass_tag_families_are_opaque_and_restored_in_place` HEAD’de de aynı şekilde başarısız. Değiştirilmemiş `subtitle_safety.py`/`ass_gradient_interpolator.py` gradient yoludur; bu görevde izinli dosyalarda yeni regresyon değildir.
- `python packaging/check_secrets.py`: **0** (474 aday dosya).
- `python -m py_compile` tüm değişen Python dosyaları: **0**.
- `git diff --check`: **0**.

Ham arşiv ve günlükler Git’e eklenmedi; rapor ve testler yalnızca sayım, kural kodu ve sentetik örnek içerir.
