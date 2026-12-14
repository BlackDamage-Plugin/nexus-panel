# Kod envanteri ve mekanik bağlama: uygulanan hat

Bu belge, ham altyazı örneklerinden çalışma zamanı kuralı üretmediğimizi; gözlenen kod imzalarını tekilleştirip yalnızca kapalı, testli mekanik ailelere bağladığımızı açıklar.

## 1. Bir kod gözleminden sistem davranışına

`data/subtitle_code_registry.json`, doğrulanmış 93 ASS tag'ini tek tek (tam tag adı, mantıksal kategori, aksiyon ve çalışan entrypoint) ve 10 biçim gramer ailesini tekilleştirilmiş, üretilmiş toplam 97 girdi indeksinde saklar. `tools/build_subtitle_code_registry.py` bu dosyayı `ASS_TAG_DATABASE` ve `data/subtitle_code_families.json` kaynaklarından deterministik olarak üretir. Bu, örneğin `\\N` ayıracını `\\k` karaoke zamanlamasıyla aynı davranışa zorlamaz; ikisi farklı mekanik ailelere bağlanır.

1. `tools/scan_subtitle_codes.py` kaynak dosyada yapısal span'leri bulur. Her span, dosyanın SHA-256'sı ve offset/line bilgisiyle raporlanır. Normal metin, özel görünür içerik, tanınan kod ve belirsiz aday ayrı sınıflardır.
2. Tarayıcı envanteri artık biçimi de anahtara katar: `(format_detected, classification, kind, canonical_pattern)`. `<i>` ile `</i>` ayrı imzalardır; `<vendor-code attr="...">` için öznitelik değerleri değil normalize edilmiş tag adı tutulur. ASS tag'leri gerçek kök adı/case ile ayrılır (`\\k` ve `\\K` birleştirilmez). Kodlanmış entity gibi özel yapılar da ayrı imza türü olarak sayılır.
3. `tools/compile_subtitle_code_registry.py` çoklu arşiv envanterlerini okur ve aynı normalize edilmiş imzayı tek satırda toplar. Her satıra `family_id`, `logical_feature`, `mechanical_action`, `runtime_entrypoint` ve inceleme durumu bağlanır. ASS tag'lerinde mantıksal özellik, mevcut `ASS_TAG_DATABASE` kategorisinden alınır; örneğin alignment, karaoke, drawing, font veya color.
4. Bilinen aileler mevcut kapalı parser/koruma mekanizmasına gider. Örnekler: ASS override blokları aynen korunur; `\\N/n/h` ayraç olarak korunup bitişik diyalog çevrilebilir; çizim ve zamanlı karaoke cue'ları fail-closed kalır; markup ve entity span'leri text'ten ayrılır.
5. Yeni/bilinmeyen imzalar `quarantined_candidate` olarak listelenir. Tek başına sıklık, kuralı etkinleştirmez. Yeni davranış ancak anlamı gözden geçirilip uygun aile/handler güncellendiğinde ve olumlu, olumsuz, bozuk-girdi ve geri-koyma testleri eklendiğinde runtime'a geçer. Uzaktan gelen kayıt çalıştırılabilir regex/Python veya parser kodu taşıyamaz.

## 2. Tekilleştirme neyi garanti eder?

Derleyici çıktı dosyasında aynı `(format, sınıflandırma, tür, normalize imza)` için yalnızca **bir** kayıt üretir. Parametre/konum/rakam varyantları aileye göre normalize edilir; mekanik açıdan farklı tag'ler (`\\k`/`\\K`, açılış/kapanış markup) ayrı kalır.

`observed_occurrences_archive_scope` ve `files_seen_archive_scope` değerleri girdi envanterlerinin toplamıdır. Bir hash birden çok arşivde tekrarlandıysa bu sayılar tekrar içerebilir. Derleyici bunu `source_file_deduplication: not_claimed` olarak açıkça bildirir; dosya başına benzersiz sayım iddiası üretmez. Aynı imzaya ait tekrar satırları tekilleştirilir, fakat arşiv kaynak tekrarları ayrı bir provenance hesabı olmadan tekil dosya sayısına çevrilmez.

## 3. Kullanım

Bilinen kodların sürümlü mekanik indeksini yeniden üret:

```text
python tools/build_subtitle_code_registry.py
```

Yeni bir tarama kümesi için, tarayıcının ürettiği imza envanterlerini derleyiciye ver:

```text
python tools/compile_subtitle_code_registry.py google_drive/NEXUS_*_CODE_TEXT_INVENTORY_V1.jsonl --out google_drive/NEXUS_DEDUPED_CODE_FAMILY_REGISTRY_V1.jsonl
```

Çıktı ham diyalog, arşiv üye adı veya yerel yol içermez. `canonical_pattern` yalnızca normalize imza biçimidir; aday imzalar etkin runtime kuralları değildir. WAVE16 için önceki tarama envanterleri bu checkout'ta bulunmadığından bu derleyici henüz o küme üzerinde çalıştırılmış değildir; kaynak veriler yeniden alındığında rapor hash'leri ve kaynak kapsamı kayda eklenmelidir.
