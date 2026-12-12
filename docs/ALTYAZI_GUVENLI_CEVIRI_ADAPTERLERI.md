# Altyazı biçimleri: güvenli çeviri sınırı

NEXUS, bir altyazı dosyasını düz metin gibi modele göndermez. Dosya önce kendi biçim adaptöründe okunur; zamanlama, dosya yapısı ve biçim kodları yerelde tutulur. Modele yalnızca tanınmış diyalog parçaları gider. Yanıt sayısı, satır yapısı ve yeni kod/etiket üretimi denetlenir; şüpheli veya bozuk içerik kaynak hâliyle bırakılır. Çıktı aynı uzantıda ve atomik olarak yazılır.

## Desteklenen dosyalar

| Uzantı | Ayrıştırma sınırı | Korunan yapılar |
|---|---|---|
| `.ass`, `.ssa` | Mevcut ASS/SSA ayrıştırıcısı ve kayıpsız yazıcı | Başlık/stil/event satırları, zamanlar, override blokları, çizim/karaoke gibi güvenle çevrilemeyen cue'lar |
| `.srt` | Kayıpsız belge adaptörü | Sıra numarası, zaman kodu, BOM/kodlama, satır sonları, inline biçim ve bozuk cue'lar |
| `.vtt` | Kayıpsız belge adaptörü | WEBVTT başlığı, cue ID/zaman/ayarları, NOTE/STYLE/REGION ve inline WebVTT biçimi |
| `.sub` | İçerik imzasına göre MicroDVD, SubViewer 2 veya SRT gövdesi | Kare/zaman aralığı, `[br]`, stil başlığı, SRT cue sınırları ve inline biçim kodları |
| `.smi`, `.sami` | SAMI HTML belge adaptörü | SAMI/HEAD/BODY/SYNC/P yapısı, CSS/HTML etiketleri, öznitelikler, entity'ler ve satır sonları |
| `.sbv` | YouTube SBV zaman aralığı adaptörü | Timestamp satırları, inline HTML, cue ayraçları ve satır sonları |
| `.lrc` | Zaman damgalı LRC adaptörü | Metadata, satır timestamp'leri, satır sonları |
| `.elrc` | Enhanced LRC imzası tanınır; kelime-zamanlı çeviri şimdilik fail-closed | `<mm:ss.xx>` zamanları kaynakta korunur; bağımsız kelime parçaları bağlam/alignment kaybettirebildiği için dosya provider çağrısından önce reddedilir |
| `.ttml`, `.dfxp` | Well-formed TTML/DFXP XML + açıkça zamanlanmış `p` düğümü adaptörü | XML prolog/namespace/metadata, paragraf zamanlaması, öznitelik, satır içi etiket ve entity |
| `.xml` | Yalnızca kök elemanı `tt` ve namespace'i bilinen TTML ailelerinden biri ise TTML adaptörü | Genel XML kabul edilmez; metadata/yorum ve zamanlama korunur, yalnız açıkça zamanlanmış `p` metni çevrilir |

`.sub` uzantısı birden fazla biçim için kullanılır. v2 manifestteki 33 `.sub` girdisi MicroDVD (16), SRT (12), SubViewer (2), WebVTT-benzeri (1) ve unknown (2) olarak sınıflandırılmıştır. İçerik imzası olmayan veya binary/VobSub olan girdiler çevrilmez. `.cap`, `.stl`, `.rt`, `.scc` ve `.ytt` için runtime adapter yoktur; unsupported olarak preflight'ta reddedilir ve API'ye gönderilmez. `.xml` yalnızca doğrulanmış TTML kök imzasıyla kabul edilir; diğer genel XML belgeleri aynı adapter'a düşmez. Bilinmeyen veya desteklenmeyen uzantılar API'ye gönderilmeden reddedilir. Farklı biçime dönüştürme bu adaptörlerin işi değildir; aynı biçimde çıktı gerekir. Bu tablo kod rotalarının envanteridir; otomatik kaynak doğrulaması da insan satır-satır incelemesi anlamına gelmez.

## Güvenlik davranışı

- ASS override blokları içindeki bilinen ya da bilinmeyen komutlar silinmez; aynen korunur. Çizim/karaoke ve belirsiz kontrol dizileri çevrilmeden bırakılır.
- SRT/WebVTT/MicroDVD/SAMI yapısal işaretleri modelden gizlenir; geri yerleştirme kaynak metindeki konumlara bağlıdır.
- `.elrc` içindeki kelime zamanları provider payload'ına girmez. Kelime düzeyinde ayrı çeviri cümle bağlamını ve hedef dildeki kelime-zaman hizasını bozabileceğinden, zamanlı `.elrc` dosyası şu an çeviri öncesi reddedilir; kaynak dosya değişmeden kalır. Güvenli satır-cümle çevirisi ve doğrulanmış hedef alignment tasarımı gelmeden başarılı çeviri iddia edilmez.
- Eksik/fazla yanıt, boş yanıt, yeni markup/kontrol kodu veya fiziksel satır kırma durumunda kaynak cue korunur.
- Kodlama çözümlenemiyorsa, yapısal kayıt bulunamıyorsa ya da kaynak çeviri sırasında değişmişse çıktı yayımlanmaz.
- Bilinmeyen biçim kodu tahmin edilip silinmez. Bu, eksik bir regex listesine güvenmek yerine muhafazakâr koruma yaklaşımıdır.

## Google Drive korpusu — güncel v3 kanıtı

**Güncel rapor:** `NEXUS_CHECKED_MANIFEST_FINAL_8315_v3.jsonl`, `NEXUS_SCANNED_FILES_LEDGER_FINAL_8315_v3.jsonl`, `NEXUS_PATTERN_CATALOG_FINAL_8315files_v3.jsonl` ve `NEXUS_SUBTITLE_FORMAT_RULES_v2.md` (Kontrol klasörü; Drive dosya ID'leri ve SHA-256 doğrulamaları `docs/subtitle-intelligence/research/CORPUS_SCAN_8315_V3_AUDIT.md` içinde).

- Manifest ve ledger **8.315 checked hash** taşıyor; rapor denetimi ayrıca 23 blocked satır gösteriyor. Bir checked kayıt `README.txt`, bu nedenle 8.315'i altyazı dosya sayısı diye adlandırmıyoruz.
- Katalog **64.736 pattern imzası / 27.874.670 occurrence** rapor ediyor. Report consistency testi ledger-manifest hash set'lerini ve katalog toplamını doğruladı; `independent_source_scan_verification=false` alanı da ayrıca korunuyor.
- İndirilen kaynaklar üzerindeki bağımsız doğrulama **8.315/8.315 hash** eşleşmesi, sıfır byte/line count uyuşmazlığı ve sıfır okuma hatası verdi; 48 ZIP ve 8.344 subtitle-like archive member tarandı. Bu Drive ağacında listelenmeyen başka dosya olmadığını veya insanın tüm satırları okuduğunu kanıtlamaz.
- V3'te gelen 31 Pro Media arşivinde 138 dosya var; sayımlar 25 SRT, 47 ASS, 1 SSA, 1 ELRC, 62 VTT, 1 SBV, 1 SMI olarak kaynak ZIP'ten doğrulandı. Tek `.elrc` dosyası 31 satır zaman damgası ve 341 kelime zaman damgası içeriyor.
- Kullanıcı, `23_wave5_extreme_karaoke_fansub` klasörünü boş/erişilemez ve `13_anizium` klasörünü boş bildirdi; bu konumlar kaynak doğrulaması dışındaki açık kapsam başlıklarıdır.

**Güncel `.elrc` kararı:** production dispatch uzantıyı tanır ve Enhanced-LRC doğrulamasına yönlendirir; ancak kelime zaman damgalarını kaynak dildeki sözcüklere sabitleyip her parçayı ayrı çevirmek cümle bağlamını ve hedef dil alignment'ını bozabilir. Bu nedenle `.elrc` şu an provider öncesi açık hata ile fail-closed olur; kaynak dosya değişmez ve AI çağrılmaz. Güvenli destek için önce tam lyric phrase çevirisi + hedef kelime-timestamp hizalaması ve bunun golden corpus testleri gerekir. Önceki v3 runtime eklentisi bunu translation-safe olarak varsaymıştı; bu varsayım testle düzeltilmiştir.

## Önceki v2 korpus kanıtı (tarihsel kapsam)



**Güncel rapor:** `NEXUS_CHECKED_MANIFEST_FINAL_7380_v2.jsonl`, `NEXUS_SCANNED_FILES_LEDGER_FINAL_7380_v2.jsonl` ve `NEXUS_PATTERN_CATALOG_FINAL_7380files_v2.jsonl` (Drive'daki Kontrol klasörü; yerel denetim notu `docs/subtitle-intelligence/research/CORPUS_SCAN_7380_V2_AUDIT.md`).

- Manifestte **7.380 benzersiz SHA-256** kaydı ve ayrıca 26 blocked/non-subtitle kaydı var. Bir checked kayıt `README.txt`; bu nedenle checked kayıt sayısı 7.380 olsa da altyazı dosyası sayısı tam olarak 7.380 değildir.
- Pattern kataloğu **53.597** imza ve **23.168.260** occurrence bildiriyor; bütün imzalar `send_to_ai=false` olarak işaretli.
- Kaynak ZIP'ler/direkt dosyalar ile yerel `tests/` fixture'ları üzerinde bağımsız SHA-256, byte boyutu ve manifest encoding'iyle satır sayısı karşılaştırması yapıldı: **7.380/7.380 hash eşleşti; 0 boyut ve satır sayısı uyuşmazlığı**. Bu, rapordaki her manifest kaydının kaynak baytlarını doğrular; insanın her satırı gözle incelediğini tek başına kanıtlamaz.
- v2'ye eklenen dosyalar 2.736 arşiv girdisinden gelir; dört hash daha önce görüldüğü için dedupe sonrası **2.732 yeni benzersiz hash** eklenmiştir.

**Kapsam sınırı:** Sonuç, manifestteki 7.380 dosyanın kaynak doğrulamasıdır; Drive ağacındaki her dosyanın tarandığı anlamına gelmez. v2 manifesti erişilemeyen/boş bildirilen wave klasörlerini kapsamaz. Wave 24 arşivinde ayrıca 30 `.ytt` üyesi vardır; bunlar v2 checked manifestinde bulunmuyor. `.ytt` için doğrulanmış production adapter henüz yoktur ve uzantı şu anda provider öncesi reddedilir. `docs/subtitle-intelligence/research/CORPUS_SCAN_7380_V2_AUDIT.md` kapsamı ve test komutunu kaydeder.

**Catalog'dan üretim koduna taşınan kararlar:**

1. ASS `\N` hard-break'inden sonra bitişik gelen kelimeyi bilinmeyen etikete katmamak: runtime koruyucusu `\N` token'ını aynen korur, arkasındaki metni ayrı diyalog span'ı sayar. v2 katalogda bu yanlış sınıflandırmanın 2.178 imza / 22.915 occurrence biçimindeki izi vardır; regresyon testleri `\NFootball` gibi örnekleri kilitler. Bu katalog etiketlerini executable grammar olarak kullanmıyoruz.
2. `.xml` için yalnızca iyi biçimlenmiş XML, `<tt>` kökü ve bilinen TTML namespace'i kabul eden same-format adapter eklendi. Kaynak manifestteki 61 `.xml` örneğinin 56'sı TTML `<tt>` köklü; profile/sequence veya bozuk XML örnekleri fail-closed kalır. DTD/entity bildirimi, belirsiz namespace, açık zaman attribute'u olmayan paragraf ve modelin ürettiği markup çevrilmez.
3. `.scc` (9 checked kayıt) ve `.ytt` desteklenmiyor; uygulama bunları model çağrısı yapmadan reddeder. Katalogda görülmesi format desteği veya yeni rule'un otomatik etkinleşmesi anlamına gelmez.

Sağlanan `scan_subtitle_codes.py` tek dosya analiz aracıdır ve kendi içinde hash dedupe yapmaz; final manifest/ledger benzersiz hash taşıyor ve kaynakla karşılaştırıldı. Arşiv dedupe adımı ayrı bir süreçte gerçekleşmiş olmalı. Tarayıcının ASS regex'i `\N` ve ardından harfleri tek token gibi tüketerek katalogda false-positive üretir; bu nedenle `unknown_or_rare_ass_token` etiketini otomatik skip/translate kuralına çevirmiyoruz.

**İnsan incelemesi ayrı kapıdır:** kaynak hash'lerini ve satır sayılarını bağımsız doğrulamak; otomatik line scanner'ın her satırı işlediğini tekrar üretmek; ve insan reviewer'ın dosya başından sonuna gözle kontrol etmesi aynı kanıt değildir. Otomatik doğrulama mevcut, insan incelemesi ve tüm Drive ağacının tam kapsam taraması tamamlandı diye beyan edilmemiştir. Ham arşivler Git'e/kurulum paketine eklenmez.

“Her biçimde sıfır hata” garantisi verilemez. Kabul edilen güvenlik sınırı: tanınmış yapı aynı biçimde kayıpsız korunur; belirsiz/unsupported input açıkça reddedilir veya orijinaliyle bırakılır; model yanıtı yapısal doğrulamadan geçmezse çıktı yayımlanmaz.
