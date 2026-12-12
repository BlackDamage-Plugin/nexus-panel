# NEXUS — Öğrenen Altyazı Biçim ve Kod Tanımlama Sistemi
## Ana mimari planı ve karar belgesi

**Sürüm:** 1.0 taslak
**Tarih:** 11 Aralık 2026
**Kapsam:** Korpus alımı, biçim tanıma, kod/işaret sınıflandırma, güvenli çeviri sınırı, geri yerleştirme, kalıcı kurallar, paketleme ve sürekli doğrulama.
**İlgili görev kaydı:** `NEXUS_SUBTITLE_INTELLIGENCE_TASK_REGISTER.md`

---

## 0. Yönetici özeti

NEXUS'un hedefi “bilinen her subtitle tag'ini ezberleyen dev regex dosyası” değildir. Hedef; girdinin biçimini güvenle tanıyan, dosya yapısını ve görünmeyen/kontrol amaçlı parçaları yerelde ayıran, yalnızca doğal dil içeriğini çeviri sağlayıcısına gönderen, dönen metni kaynak yapısına doğrulanabilir biçimde geri koyan bir **altyazı derleyici/çeviri sınırı** kurmaktır.

Temel kural:

> **Ham dosya hiçbir zaman doğrudan modele gitmez.** Yerel parser, dosyayı yapılandırılmış cue'lara ve metin/kontrol span'lerine ayırır. Her span için açık eylem vardır: çevrilebilir içerik, aynen korunacak kontrol, özel işlenecek ayraç veya belirsiz olduğu için dokunulmayacak cue. Çıktı doğrulaması başarısızsa kaynak span/cue korunur; zaman kodu veya kod tahmin edilerek değiştirilmez.

Bu sistem gerçek anlamda model fine-tuning'i değildir. Altyazı örnekleriyle dış sağlayıcının modelini eğitmek yerine NEXUS'un **yerel, sürümlü, test edilebilir ve taşınabilir bir biçim-kural tabanı** geliştirilir. Ham subtitle cümleleri varsayılan olarak öğrenme kaydına, uygulama paketi içine veya Git'e yazılmaz.

### Karar: bağımlılıkları büyütmeden ilerle

Repo'da zaten `_vendor/pysubs2`, `_vendor/ass_tag_parser`, `_vendor/pyonfx`, `ass_tags_database.py`, `ass_tag_reference.py`, `ass_content_classifier.py`, `subtitle_syntax_registry.py`, `subtitle_document.py`, `subtitle_safety.py`, `ass_skip_learner.py`, `ass_lossless_writer.py` ve gerçek pipeline bulunuyor. `requirements_full.txt` ayrıca `charset-normalizer` ve `ftfy` içeriyor. Bu yüzden ilk tercih yeni ağır parser/ML/GUI paketi eklemek değil; var olan parser ve güvenlik sınırlarını **ortak, belgelenmiş bir sözleşmede** birleştirmek ve korpus testlerini kalıcı hale getirmek.

---

## 0.1 Kullanıcı isteğinin NEXUS içindeki doğru anlamı

Kullanıcının istediği şey yalnızca altyazı tag'lerini modele göstermemek değil; **NEXUS otomatik çeviri hattına gömülü, her girdide çalışan, yeni yapıları fark edip güvenli biçimde sınıflandıran ve kurulumlar arasında kontrollü güncellenen bir alt sistemdir.** Sistem şu iki sonucu birlikte sağlamalıdır:

1. Her işlenen kaynak dosyada parser, sözcük/cümle içeriğini kontrol yapısından ayırır. ASS komutu, HTML/VTT tag'i, zaman kodu, ayraç, placeholder, altyazı metadata'sı, çizim/karaoke, görünür SDH/şarkı metni ve bilinmeyen yapı ayrı sınıflara girer.
2. Yeni bir dosyada ilk kez karşılaşılan kod-benzeri yapı anında aynı dosya için güvenli korunur/ayrıştırılır; yalnızca kişisel kullanıcı verisinde kodun **yapısal izi ve sayısal gözlemi** aday olarak kalıcılaşır. Sonraki dosyalarda bu aday tanıma ipucu olur. Örnek satır, doğal dil cümlesi, dosya adı veya çeviri sonucu öğrenme verisi yapılmaz.

Bu, “her yeni girdiyi dış modele yolla, model bunun tag mi kelime mi olduğuna karar versin” değildir. Her dosyada çalışan deterministik yerel scanner ve format parser ana otoritedir. Model; bilinmeyen bir kodu güvenli sınıflandırma/koruma konusunda yetkili değildir. Dil modeli yeni parser grammar'ı veya uygulama kodu üretemez.

### Üç güncelleme halkası — yerel anlık keşif, kişisel kalıcılık, ürün sürümü

- **A — Girdi anında (her dosya):** otomatik dosya/klasör seçimi, toplu kuyruk, tek dosya ve video içinden çıkarılan sidecar/track dahil her *kaynak* `process_and_replace_subtitle()` öncesi/başında aynı intake→probe→classify→translate→verify yolundan geçer. Her biçim bütün dosyayı değil kendi adapter'ını kullanır. Eş zamanlı dosya işinde kural profili dosya başına snapshot olur.
- **B — Kullanıcı kurulumunda (dosya bittiğinde):** her kaynak için format, parser/rule version, tanınan syntax ailelerinin anonimleştirilmiş kimliği, count, güvenli/karantina/atlama sonucu, failure reason ve kaynak hash'ı (gerekirse gizlilik için salt'lı) yazılır. Bilinmeyen ama sınırı dengeli kod kontrol-span olarak bu dosyada korunur; sınıflandırma izi/proposal kullanıcı profilinde candidate olur. “skip”, “çevrilebilir” veya yeni grammar gibi yüksek etkili kararlar otomatik etkinleşmez.
- **C — Ürün/başka kurulumlar (global):** onaylanmış ve testlenmiş küçük metadata kuralı NEXUS repo sürümüne girer; CI, release ve PyInstaller verisi doğrulanır. Kurulumlar imzalı/versiyonlu veri manifestiyle alır. Yeni parsing algoritması/veri kodu gerekiyorsa normal kod değişikliği+review+test+release şarttır. Yerel subtitle verisi GitHub'a, buluta veya diğer kullanıcılara otomatik gönderilmez.

“Her dosyadan öğrenme” burada her kaynakta scanner'ın çalışması ve yerel gözlem/profilin güncellenmesi anlamına gelir; **her dosyanın sonucu hemen ortak ve herkeste etkin bir kurala yükselir** anlamına gelmez. Bu sınır, tek hatalı veya adversarial subtitle'ın tüm NEXUS kurulumlarının çevirisini bozmasını önler.

### NEXUS'a özel gerçek bağlantı noktası

Kod keşfinde uygulamanın kullanıcı akışı şu şekildedir: `Sadece Çeviri/manual_translator.py::scan_and_process_directory()` dosya/klasör/recursive hedefleri bulur; `Sadece Çeviri/pages/translate.py` tek/toplu işi child worker'a verir; `processor/pipeline/main.py::process_and_replace_subtitle()` format route'unu seçer. Bu fonksiyon `.srt/.vtt/.sub/.smi` için `subtitle_document.py` adaptörlerine, `.ass/.ssa` için `pysubs2`/event ve `ass_content_classifier.py` akışına gider. `subtitle_safety.py` inline koruma ve sınırlı gözlem sağlar.

**Önemli discovery-vs-runtime uyumsuzluğu:** `scan_and_process_directory()` `.sbv`, `.ttml`, `.dfxp`, `.lrc`, `.cap`, `.sami`, `.stl`, `.rt` ve video uzantılarını da tarama listesine alır; ancak `process_and_replace_subtitle()` şu anda yalnızca `.ass/.ssa/.srt/.vtt/.sub/.smi` kabul eder. `.smi` ile `.sami` eşlemesi de açıkça kanıtlanmamıştır; video container ise extracted track yoludur, video bytes doğrudan subtitle parser'a verilmez. Bu uzantıları “destekli” diye işaretlemek yerine intake contract her birini test edip `supported-v1`, `explicitly unsupported`, `extract-first` olarak sınıflandırmalıdır. `subtitle_syntax_registry.py` dialect allowlist'i de yalnızca `ass/ssa/srt/vtt`; `.sub` iç dialect'leri ve `smi/sami` için exact namespace/adaptör kimliği eklenmeden onlara yanlış `ass` gözlemi atanmamalıdır. Öğrenme bu mevcut halkaya tek ortak hook olarak bağlanmalı; UI'nin yanına pipeline'dan kaçan ikinci bir processor yazılmamalıdır.

**Kapsam notu:** Bugünkü uygulama kullanıcı/GUI tarafından başlatılan dosya, klasör veya video-track işidir; OS seviyesinde sürekli dizin watcher'ı olduğu doğrulanmamıştır. “Sisteme giren her dosya” bu planın zorunlu kapsamı olarak NEXUS'un çeviri kuyruğuna kabul ettiği her *source input*tur. Gerçek zamanlı watcher ayrıca istenirse ayrı, kapalı-varsayılan özellik olur; kendi input/output döngüsü, duplicate, lock, dosya yazımı tamamlanmadan okuma, iptal ve gizlilik kararlarıyla ayrıca tasarlanır.

### Kesinlik sözü: %100 tanıma değil, %100 fail-safe hedefi

Gelecekteki her yayıncı etiketini, bozuk encoding'i ve keyfi yeni formatı önceden veya otomatik olarak yüzde 100 doğru tanımak teknik olarak garanti edilemez. Planın hedefi **hiçbir unsupported/ambiguous girdinin sessizce yanlış çevrilmemesi**: her satır/span ve her dosya sonucu ya tanınmış bir eylem alır ya da orijinaliyle `preserved/skipped/unsupported` olarak çıkar; bilinmeyeni silme/uydurma yok; bütün korunan yapı doğrulanır; test/kanıt yoksa başarı raporu verilmez. Böylece otomasyon doğru bildiği yerde çalışır, bilmediği yerde güvenle durur.

## 1. Korpus için mevcut otomatik envanter (elle inceleme değildir)

### 1.1 Otomatik envanter ölçüsü

Google Drive'daki `NEXUS_Subtitle_RealCorpus_2026-12-11` klasöründeki 12 ZIP için daha önce otomatik bir envanter çıkarılmıştır. ZIP üyelerinin her biri arşiv yoluyla ayrı kayıt sayılmış; ham SHA-256 ile 5 birebir kopya belirlenmiştir. **Bu sayımlar, dosyaların tek tek ve satır atlamadan insan tarafından incelendiği anlamına gelmez.** Kullanıcının istediği zorunlu elle inceleme henüz tamamlanmamıştır; yürütülebilir kapsamı NXS-0110'dur. Bu görev ve bağımsız completion ledger kapanmadan gerçek korpus doğrulaması tamamlandı olarak raporlanamaz.

| Ölçü | Korpus sonucu |
|---|---:|
| Arşiv içindeki altyazı dosyası | 1.140 |
| Ham içerik SHA-256'sına göre benzersiz | 1.135 |
| Birebir kopya | 5 |
| Açılmış toplam bayt | 85.340.315 |
| `.srt` | 1.032 |
| `.ass` | 85 |
| `.ssa` | 14 |
| `.sub` | 7 |
| `.smi` | 2 |

Bu, kullanıcı manifestindeki 1.135 benzersiz altyazı rakamıyla eşleşiyor. ZIP'ler kaynak veri olarak kabul edilir; içerikleri Git'e/kurulum paketine taşınmaz.

### 1.1.1 Güncel V8–V10 korpus ve motor durumu

V8/V9/V10 arşiv, manifest, ledger ve katalog denetimlerinin ayrıntısı `docs/subtitle-intelligence/research/CORPUS_SCAN_17576_V8_RUNTIME_AUDIT.md`, `CORPUS_SCAN_23895_V9_RUNTIME_AUDIT.md` ve `CORPUS_SCAN_30367_V10_RUNTIME_AUDIT.md` dosyalarındadır. V10 artifact iç tutarlılığı geçti: 30.367 benzersiz checked hash, 127.825 pattern ve 178.701.146 occurrence; V9'daki 23.895 hash'in tamamı korundu, V10'a 6.472 yeni hash eklendi.

V10 v9.1 ledger kaynağındaki her hash için exact source provenance doğrulandı: 30.367/30.367 eşleşme, 89 kaynak referansı (86 ZIP ve iki E21 kaynağı + yerel fixtures), sıfır eksik veya boyut/satır/decode/CRC uyuşmazlığı. On wave 12 reviewer satırı gerçek arşiv ve ledger'a karşı yeniden hesaplandı: 10/10 PASS, 6.472 dosya, 17.573.606 satır, sıfır tekrar/mismatch. Bu, reviewer kaydının makine bütünlüğünü doğrular; araştırmacının öznel insan satır incelemesini doğrudan kanıtlamaz. `13_anizium` ve `23_wave5_extreme_karaoke_fansub` kullanıcı tarafından boş/erişilemez engelli kapsam olarak raporlanmıştır; V10'da taranmış kabul edilmez.

V10 katalog farkı V9'a göre 11.929 yeni pattern'dir; tüm katalog verisi araştırma kanıtıdır, otomatik runtime kuralı değildir. ASS `\\N/n/h` kaçışına bitişik diyalog ailesi V10'da 46.869 pattern / 898.368 occurrence olarak yeniden çıktı; `_ASS_ESCAPE` yalnız kaçışın iki karakterini korur ve ardından gelen diyalog kuyruğunu çevrilebilir kılar. Bu davranış regresyon testleriyle korunur; `\\h` hard-space kodu normalize edilmeden opaque kalır.

Wave 11'in 6.319 dosyası ve wave 12'nin 6.472 dosyası için production dispatcher replay'leri deterministic fake translator ile arka planda çalışıyor; henüz sonuç sayısı raporlanmamalı. Bir 79.968.647-byte kaynak production replay'in 64 MiB cap'ini aşar ve fail-closed sayılır. Kaynak hash denetimleri için daha yüksek audit-only limit kullanımı production güvenlik sınırını değiştirmez. Windows EXE/installer testi ayrıca tamamlanmalıdır.

### 1.2 Gerçek biçim varyantları

`.sub` uzantısı tek biçim değildir. Bu korpusta:

- MicroDVD: kare numarası `{start}{end}`, ilk satırda olası FPS, metinde `|` satır ayıracı ve `{y:i}` gibi stil belirteçleri.
- SubViewer 2: `[INFORMATION]`, `[SUBTITLE]`, `[COLF]` stil tanımı, zaman aralığı ve `[br]` satır ayıracı.
- `.sub` uzantısı altında SRT benzeri virgüllü zaman ve WebVTT benzeri noktalı zaman satırları.

SAMI `.smi` dosyalarında `<SAMI>/<BODY>/<SYNC>/<P>` yapısı, HTML biçim etiketleri ve entity'ler vardır. SRT korpusunda cue numarası, zaman satırı ve metin arasına normal dışı boş satırlar koyan örnekler de vardır. Bu nedenle uzantıya tek başına güvenilmez; güçlü içerik imzası yoksa format tahmin edilmez.

### 1.3 Korpusta karşılaşılan kod aileleri

Bu liste bir “kapalı evren” değildir. Kod tabanı bunları ve tanımadığı kod şekillerini yapısal olarak ele alır.

| Aile | Gerçek örnek/biçim | Varsayılan güvenli eylem |
|---|---|---|
| ASS/SSA hizalama/konum | `\\an`, `\\a`, `\\pos`, `\\move`, `\\org` | `{...}` bloğunu eksiksiz ve yerinde koru; koordinatları modele gönderme |
| ASS font/stil/renk/alfa | `\\fn`, `\\fs`, `\\fscx/y`, `\\b/i/u/s`, `\\c`, `\\1c`–`\\4c`, `\\alpha`, `\\1a`–`\\4a` | Parametre ve sırayı değiştirmeden koru |
| Kenar/gölge/blur/dönüş | `\\bord`, `\\xbord/y`, `\\shad`, `\\xshad/y`, `\\be`, `\\blur`, `\\frx/y/z`, `\\fax/y` | Aynen koru; tag temizleyici olarak regex'le silme |
| Animasyon/geçiş/kırpma | `\\t`, `\\fad`, `\\fade`, `\\clip`, `\\iclip` | Tam blok opaque; iç içe parametreleri ayrıştırmadan modelden uzak tut |
| ASS kaçışları | `\\N`, `\\n`, `\\h`, reset `\\r` | Satır/boşluk/stil semantiğini koru; çeviri span'lerini ayrı tut |
| Zamanlı/çizim içeriği | `\\k`, `\\K`, `\\kf`, `\\ko`, `\\kt`, `\\p1..` ve vektör komutları | Karaoke için özel hece hattı doğrulanmamışsa cue'yu atla; çizim koordinatını çevrilebilir metin sayma |
| ASS yorum/uzantı | `{-...}`, bilinmeyen `\\vendorTag` | Yorum/kod bloklarını aynen sakla; bilinmeyen kodu silme/tahmin etme |
| SRT/HTML/WebVTT/SAMI | `<i>`, `<b>`, `<font>`, `<span>`, `<v>`, `<c>`, `<ruby>`, `<rt>`, `<br>`, `<SYNC>` | Tag/öznitelik/senkronizasyonu koru; yalnızca izin verilen text-node'ları çevir |
| Entity/Unicode | `&nbsp;`, diğer entity'ler, NBSP, bidi/zero-width karakterler | Entity ve kontrol karakterini normalize edip yok etme; sınıfa göre koru veya cue'yu karantinaya al |
| MicroDVD/SubViewer | `{start}{end}`, `{y:i}`, `|`, `[br]` | Zaman, stil ve satır ayraçlarını tam olarak geri koy |
| SDH/müzik/konuşmacı | `[DOOR SLAMS]`, `(whispering)`, `♪...♫`, `NAME:` | Bunlar varsayılan olarak **doğal dil/çeviri içeriğidir**, biçim kodu değildir; ayrı içerik politikası uygula |

**Önemli:** Kullanıcı özetindeki HTML/SDH/müzik sayıları farklı harvester sürümleri veya tekilleştirme bağlamlarında ölçülmüş olabilir. Yeni audit, her ölçünün paydasını, uzantısını ve tespit sürümünü belirtmelidir. Sayaçlar bir action kuralının doğruluğunun kanıtı sayılmaz.

---

## 2. Mevcut repo durumunun teknik fotoğrafı

### 2.1 Var olan güçlü parçalar

- ASS/SSA için `ass_tags_database.py` kategori/özellik verisi, `ass_tag_reference.py` referans ve `ass_content_classifier.py` sınıflandırması mevcut.
- `processor/pipeline/main.py` ASS/SSA hattı, `ass_file_reader.py`, `ass_lossless_writer.py`, `ass_line_filter.py` ve `ass_skip_learner.py` ile çalışıyor.
- `_vendor/pysubs2` format okuyucularında SRT, ASS/SSA, MicroDVD, SAMI, TTML, WebVTT ve başka format uygulamaları var. Bu parser'ların parse/save round-trip'inin kaynak dosyayı birebir koruduğu varsayılmamalı.
- `subtitle_safety.py` bilinmeyen ASS bloklarını ve inline markup'ı genel sınır olarak koruyor; belirsiz karaoke/çizim/bozuk syntax durumlarında fail-closed davranıyor.
- `subtitle_document.py` SRT/WebVTT için kayıpsız dosya sınırı sağlıyor. Bu çalışma dalında ayrıca MicroDVD, SubViewer 2, SAMI, yanlış uzantılı SRT/VTT ve satır-arası-boşluklu SRT adaptörleri eklenmiş durumda.
- `subtitle_syntax_registry.py` sınırlı veri-only marker manifesti, gözlem ve aday kayıtları sağlıyor. `nexus_paths.py` frozen kurulumda salt-okunur bundle ile AppData/user-data'yı ayırıyor ve veriyi güncelleme sırasında ezmiyor.

### 2.2 Tamamlanmamış boşluklar

1. Kod tabanı bir **format/kod öğrenme sistemi** ile bir **otomatik çeviri işi** kavramlarını tek manifestte ve tek yaşam döngüsünde henüz birleştirmiyor.
2. Registry'deki “candidate” özelliği yüksek güvenli placeholder şekilleri içindir; ASS tag'leri, `[br]`, entity'ler veya yeni format parser'ı için otomatik güvenli kural üretmez.
3. `AssSkipLearner` ayrı bir kullanıcı verisi ve karar sistemidir; genel bir syntax registry yerine kullanılamaz. Öğrendiği skip/protect kararları için onay, geri alma, sürüm geçişi ve deterministik test kapıları netleştirilmelidir.
4. Korpusun dosya/encoding/format/parse/action sonuçları her dosya için sürümlü ve tekrarlanabilir bir audit artefaktı olarak şu an ana CI sürecine bağlanmış değildir.
5. ASS/SSA'nın gerçek production pipeline'ından tüm 99 dosyayı fake translator ile toplu geçirme denemesi tamamlanmış bir release gate değildir. Var olan ASS testleri ve parser sonuçları tam korpus üretim pipeline testi yerine geçmez.
6. Korpus testiyle gerçek model/sağlayıcı çeviri kalitesi aynı şey değildir; gerçek sağlayıcıyı kullanmadan çeviri kalitesi veya “sıfır hata” iddia edilmemelidir.
7. Farklı encoding'lerde otomatik tahmin sessizce yanlış decode etmemelidir. BOM, UTF-8, cp1254 ve diğer charset adayları için belirsizlik/kalite metriği ve gerekirse kullanıcı onayı tasarlanmalıdır.
8. `process_and_replace_subtitle()` yeni girdi için ortak başlangıç noktası olsa da ASS/SSA ve text adapters bugün farklı parse/classify/yazma yolları izler; formatlar arası tek ve sürümlü bir “file audit/result” sözleşmesi henüz doğrulanmış değildir. Her girdi için aynı policy event'ine bağlanmalı, parser ise dialect'e özgü kalmalıdır.
9. `subtitle_syntax_registry.py` otomatik çağrıda yalnızca dar bir `@@TOKEN@@` şekil ailesini candidate olarak topluyor; bu, yeni ASS tag'lerini, açılış/kapanış tag grammar'ını, zaman/senkron/yapısal kodları veya sözcük/cümle dışı bütün yapıları genel olarak öğrenmez. `check_for_updates()` GitHub manifest fetch yardımcı fonksiyonudur; kod aramasında production startup/job başına otomatik çağrı doğrulanmamıştır. Güncelleme ürünü/başka kuruluma kendiliğinden senkronize oluyor varsayılmamalıdır.
10. `ass_content_classifier.py::classify_events()` belirli `skip` sonuçlarında `auto_learn_from_classifier_result()` çağırır; `ass_skip_learner.py` runtime'da etkin kararlar verir. Learner ham `example` satırı saklayabilir, `text_patterns` regex'ini yükleyip `re.match()` ile etkin çalıştırabilir ve `save()` dosyayı doğrudan `open(..., 'w')` ile yazar. Bu mekanizma genel syntax learner değildir; yeni sistem devreye alınırken ham örnek saklama, executable regex ve otomatik skip-promote davranışları için veri migration/karantina/rollback P0 güvenlik kapısıdır.
11. Korpus dokümanında `docs/ALTYAZI_GUVENLI_CEVIRI_ADAPTERLERI.md` tüm 1.140 girdinin “incelendiğini” ve fake-translator replay yapıldığını ifade ediyor; görev kayıt defterindeki insan satır-satır denetim ise açık kalmıştır. Otomatik parse/aggregates ile manuel satır incelemesi farklı kanıttır. Bundan başka eksik test/rapor/artefakt iddialarını da bir arada doğrulamadan “tam korpus pipeline replay” release gate'i geçmiş sayılmaz.
12. Yeni syntax discovery sınıflandırması ile çeviri kararını ayırmak zorunludur: ör. bir satırda yeni ASS tag'i tespit etmek tag'in kendisini koruma kararı için kanıt olabilir; aynı satırın diyalogunu çevirmeme kararı için tek başına kanıt değildir. Syntax-family confidence, format confidence, content-language confidence ve translation/skip kararı ayrı alanlar olur.
13. Adapters gerçek dialect identity'yi her `protect_inline()` çağrısına taşımayabilir: `subtitle_safety.py` şu anda `ass/ssa/srt/vtt` kabul ediyor; SAMI ve `.sub` alt biçimlerinde text protection bazı yollarla `srt` dialect'i kullanabiliyor. Format-specific classifier/registry namespace'ini tasarlarken çağrı başına gerçek format/sub-dialect aktarımı doğrulanmalı; mevcut yanlış namespace ile learned counts birleştirilmemeli.

### 2.3 Araştırma kararı: ne eklenmeyecek

**Yeni zorunlu parser, ML ağırlığı, renderer veya sürücü şu aşamada eklenmeyecek.** Neden:

- ASS/SRT/VTT/SAMI/MicroDVD için projede zaten parser kodu ve lossless wrapper'lar var.
- Parser'ı `.ass` objesine çevirip yeniden yazmak bazı özel event, header, encoding, line ending veya unknown field'ları kaybettirebilir.
- `Subtitle Edit` güçlü bir dış **karşılaştırma/manuel QA referansı** olabilir; ama .NET uygulamasını runtime'a gömmek, başka bir parser bağımlılığı, dağıtım boyutu ve conversion farkı yaratır.
- `libass` renderer/uyumluluk oracle'ı olarak opsiyonel CI veya manuel çıktı karşılaştırmasında değerlendirilebilir; çeviri metni parser'ı değildir, native bağımlılık ekler.
- FFmpeg dönüştürücü/renderer'dır; varsayılan çeviri yolunda kontrol kodlarını/metadata'yı koruma garantisi vermez.
- `webvtt-py` veya `pycaption` gibi yeni paketler ancak gerçek format coverage gap'i, lisans, sürüm/maintenance, payload round-trip ve installer boyut testleri geçerse **opsiyonel aday** olur. Mevcut manuel WebVTT scanner/adaptörünü replace etme kararı benchmark olmadan alınmaz.
- Altyazı metni işlemede donanım sürücüsü gerekmez. GPU/driver işi yalnızca harici AI runtime ayrıca GPU isterse ve NEXUS'un sağlayıcı mimarisi bunu gerçekten desteklerse ele alınır.

Upstream/GitHub incelemesi 2026-12-11 tarihinde yapılmıştır. `pysubs2` repo MIT lisanslı ve vendored format kodu projede zaten mevcuttur; `libass` repo ISC lisanslıdır; Subtitle Edit repo MIT olarak listelenmektedir. Upstream güncellik/rakamları release öncesi tekrar alınır; star sayısı seçim ölçütü değildir. Vendored `ass_tag_parser` için repo/meta bulunamadığı durumda mevcut vendor dosyalarının köken/lisans kanıtı ayrıca teyit edilir; isim tahmin edilerek dependency eklenmez.

---

## 3. Hedef mimari: parse → classify → translate → restore → verify

### L0 — Kaynak alım ve köken

- Kaynak ZIP/file ham SHA-256, boyut, kaynak manifest satırı ve extension'ıyla kayda alınır.
- ZIP path traversal, symlink, bomb, şifreli arşiv ve aşırı açılma oranı kontrolleri uygulanır.
- Aynı hash kopyaları tekilleştirilir; kaynak sitesi/record-id korunur ama rapor ve loglarda gereksiz başlık/metin tutulmaz.
- Lisans/kullanım şartı ve redistribüsyon ayrı metadata'dır; test için geçici kopya alınması repoya dağıtım izni anlamına gelmez.

### L1 — Format ve encoding tanıma

- Extension yalnızca ipucudur. BOM, imza, cue/timestamp yapısı, Section/HTML marker ve içerik örüntüsü birleşik karar verir.
- `.sub` için yalnızca doğrulanmış MicroDVD/SubViewer2/SRT/VTT imzaları kabul edilir; ikili VobSub veya belirsiz varyant unsupported olarak raporlanır.
- Encoding: BOM → strict UTF-8 → güvenilir charset adayı → format/dil bağlamlı kontrollü fallback. Belirsiz çoklu aday varsa metni sessizce yanlış çevirme; kullanıcıya encoding seçimi veya “dokunmadan bırak” seçeneği.
- Unicode normalize/ftfy gibi onarımlar sadece açık, ölçülmüş policy'de; ham byte ve orijinal metin her zaman korunur.

### L2 — Lossless belgenin span haritası

Parser, orijinal dosyanın byte/string span'leriyle cue/line/span haritası üretir. Kaynağı yeniden serializing etmek yerine yalnızca belirlenmiş metin span'leri değiştirilir. Belge modeli en az `format`, `encoding`, `BOM`, `newline`, `cue_id`, `start/end`, `settings`, `style`, `speaker`, `text spans`, `opaque spans`, `source hash` içerir.

### L3 — Syntax rule engine / action sözleşmesi

Her kural `rule_id`, `dialects`, `recognizer_id`, `category`, `scope`, `action`, `restore strategy`, `risk`, `evidence`, `tests` taşır. `recognizer_id` allowlist'ten gelir; manifestten Python, regex kodu veya executable plugin çalıştırılmaz.

İzinli eylemler:

1. `OPAQUE_PRESERVE`: span aynen model dışı, geri koyma kaynak konumuna göre.
2. `SEMANTIC_SEPARATOR`: `\\N`, MicroDVD `|`, SubViewer `[br]` gibi ayracı ayır/koru.
3. `TRANSLATABLE_TEXT`: normal diyalog, SDH, anlamlı müzik/şarkı içeriği; özel policy'ye tabi.
4. `SPECIAL_PIPELINE`: karaoke heceleme/lyrics, sign/onscreen text gibi mevcut alt sisteme ver.
5. `SKIP_CUE`: drawing, parse belirsizliği, malformed veya round-trip güveni olmayan cue'yu kaynak haliyle bırak.
6. `PRESERVE_BLOCK`: header/style/NOTE/REGION/SAMI metadata gibi cue dışı bütün bloğu aynen koru.

“Yeni kod gördüm, güvenliymiş gibi çevir” varsayılanı yasaktır. Bilinmeyen token, bilinen delimiter içindeyse generic opaque olabilir; delimiter dengesi bozuksa cue karantinaya alınır. Kontrol işaretini silerek çevirmek de yasaktır.

### L4 — İçerik sınıflandırma

Syntax ile dil içeriği ayrılır. `♪`, bracketed SDH, parantez, speaker label veya ALL CAPS otomatik olarak “kod” kabul edilmez. Sign/song/speaker/SDH kararları format kodlarından ayrı, gerekçeli classifier'larda tutulur. Statik sistem `AssSkipLearner` kararlarını override edebilecek ayrı rule priority/trace sağlar.

### L4.1 — Her girdide kullanılacak sınıflandırma taksonomisi

Her dosya için classifier **span-level** kayıt üretir; yalnızca dosya veya cue başına tek, açıklamasız `skip/translate` kararı üretmez. Bir satırın içinde farklı sınıflar beraber olabilir.

| Sınıf | Tipik örnek | Default classification/action |
|---|---|---|
| `DOCUMENT_STRUCTURE` | ASS `[Events]`/`Format:`, VTT `WEBVTT`, SRT cue-id/timestamp, SAMI `<SYNC>` | Parse et / blok olarak aynen koru; provider'a verme |
| `TIMING_AND_POSITION` | `00:00:01,000 --> ...`, `\\pos(...)`, MicroDVD `{123}{155}` | Tipli alan; aynen koru; koordinat/zaman asla doğal dil sayılmaz |
| `INLINE_FORMAT_CONTROL` | ASS `\\i1`, `<i>`, `<font color>` | Span kontrol olarak koru; sadece text-node çevrilebilir |
| `STYLE_OR_RENDER_CONTROL` | ASS font/renk/alpha/blur/clip/reset | Tag/parametreyi parse veya opaque; kaynakta aynen geri koy |
| `SEPARATOR_OR_ESCAPE` | `\\N`, `\\h`, MicroDVD `|`, SubViewer `[br]`, HTML `<br>` | Ayracı semantik class'a al; sıralama/satır yapısını koru |
| `PLACEHOLDER_OR_TOKEN` | `__T0__`, `@@TOKEN@@`, `[[NAME_1]]` | Kod biçimi doğrulanırsa token opaque; normal kelimelerle karıştırma |
| `METADATA_OR_COMMENT` | ASS comment event, VTT NOTE/STYLE/REGION, SAMI HEAD/CSS | Block preserve; asla diyalog batch'i olarak gönderme |
| `KARAOKE_OR_SYNC` | ASS `\\k/kf/kt`, zaman etiketli WebVTT | Özel altyapı doğrulanmışsa `SPECIAL_PIPELINE`; yoksa bütün cue unchanged |
| `DRAWING_OR_VECTOR` | ASS `\\p1` + vector paths | Kod/koordinat, çevrilecek söz değil; cue atla/koru |
| `VISIBLE_SEMANTIC_ANNOTATION` | `[DOOR SLAMS]`, `(whispering)`, `♪song words♪`, `JOHN:` | Altyazıda anlam taşıyan içerik; syntax diye silme. Kullanıcı policy'ye göre çevir/ayrı tut |
| `DIALOGUE_OR_ONSCREEN_TEXT` | Normal cümle, tabela/sign metni, isim | Mevcut translation/sign pipeline; yalnızca koruyucu denetimleri geçerse |
| `UNKNOWN_STRUCTURAL_CANDIDATE` | Dengeli, delimiter içinde görülen yeni tag/token şekli | Bu işte opaque preserve; sadece signature/count adayı tut; cue sınırı güvenilmezse tüm cue skip |
| `UNKNOWN_OR_AMBIGUOUS` | Bozuk tag, güvenilmez encoding, parse çelişkisi | `QUARANTINED`; provider yok; orijinaliyle result reason |

#### Doğal dilden ayrıştırma algoritması ve false positive guard

1. Önce dosya dialect'i ve context (ASS override block içi mi, markup tag yeri mi, document header mı, normal text node mu) tespit edilir. `\` ya da `<...>` gibi tek karakter/simge görünümü kendi başına yeterli değildir.
2. Yalnızca dialect grammar'ında tanımlı sentinel + lexical shape + yapısal konum kod adayı sayılır. Örn. ASS tag yalnızca balanced `{...}` override grammar'ında ve geçerli tag-token sınırında; VTT/HTML etiketi quote-aware, tag-name + attribute grammar'ında; SRT time yalnızca cue boundary'de time-range grammar'ında.
3. Candidate normalize edilir: format/dialect, delimiter family, lexical token kind, parameter shape/count, nesting depth, byte/text spans, parser version. Değişken parametre değerleri (koordinat, renk, sayı, font text) sadece type/shape'e indirgenir; kullanıcı diyalogu, filename/title ve tüm satır saklanmaz.
4. Dil/sözcük tespiti yalnızca **yapısal sınır dışında kalan visible text spans** üzerinde çalışır. `format tag names` ile `natural language / SDH / speaker labels` ayrı feature family'dir. All-caps, rakamlı isim, noktalama, kısa kelime, brackets, `♪` tek başına syntax/skip kanıtı olmaz.
5. Bilinmeyen balanced syntax current file'da kayıpsız opaque token olarak korunur ve candidate'e yazılır; grammar'ı tanımlanmamış markup/text ambiguity tüm cue'yu karantinaya alır. “Daha önce count oldu” confidence'ı çevirme/skip yetkisi vermez.
6. Her tag/candidate için `rule_id`, `category`, `match span`, `source dialect`, `recognizer version`, `confidence vector`, `evidence count`, `action`, `reason`, `candidate/approved/quarantined` status tutulur. `confidence vector` ayrı boyutlara sahiptir: `format_confidence`, `structure_confidence`, `content_confidence`, `restore_confidence`; tek ortalama puanla tehlikeli kararı saklamayız.

### L4.2 — Bir dosyanın uçtan uca olay sırası

`INPUT_ACCEPTED → HASH_AND_SOURCE_SNAPSHOT → TYPE/ENCODING_PROBE → PARSE_AND_SPAN_LEDGER → CLASSIFY/CANDIDATE_OBSERVATION → TRANSLATION_PLAN → PROVIDER_REQUESTS(visible text only) → RESPONSE_VALIDATION → RESTORE → OUTPUT_INVARIANT_CHECK → ATOMIC_COMMIT → PROFILE_CANDIDATE_FLUSH → FILE_RESULT`.

- `INPUT_ACCEPTED` her tekil, çoklu, recursive, yeniden denenen veya video track'i çıkartılan input'ta aynı service fonksiyonunu çağırır. Auto-scan içinde çıkan kendi `.tr.*`, output/temp/backup dosyaları input sayılmaz.
- Candidate flush, translation success/failure durumuna bakılmaksızın tarama gözlemini kaydedebilir; ancak yalnızca source hash, result status ve syntax signature metadata'sı. Yarım/bozuk output hiçbir zaman yeni source learning olarak alınmaz.
- File result `translated`, `partially_translated_with_preserved_cues`, `preserved`, `unsupported`, `quarantined`, `failed_no_commit` gibi birbirini dışlayan açık sonuçlardan biridir. “success true” unsupported cue'ları gizlemez.
- Aynı content hash ve aynı parser/rule build için önceki scan cache'i kullanılabilir; her archive/file girişinin provenance event'i yine ayrı yazılır. Hash cache translation output-ı yeniden source sayıp öğrenme loop'u yaratamaz.
- Bir işin ortasında rule update install olsa bile aktif dosyanın snapshot'ı değişmez; yeni sürüm yalnızca sonraki file transaction'larında uygulanır.

### L5 — Sağlayıcıya güvenli çeviri

- Modele hiçbir ham dosya, timing, syntax placeholder anahtarı, source path, Drive ID veya manifest credential gönderilmez.
- Sadece ordered text chunks + gerekli doğal dil bağlamı gönderilir. Chunk ID'leri kaynak metinden türetilmiş olmamalı; request başına rastgele/yerel sıra ID olabilir.
- Batch sınırı satır/byte/token ve provider hard-limit ile belirlenir. Sıra, adet ve cue-group mapping saklanır.
- JSON/schema output sağlayıcı destekliyorsa strict response kullanılabilir; yine de local validator zorunludur.
- Model yanıtı boş, eksik/fazla, satır kırmış, syntax üretmiş, slot değiştirmiş veya string dışı ise kaynağı koru ve reason kaydet.

### L6 — Geri koyma ve doğrulama

- Yalnızca kaynak span mapping'i üzerinden restore.
- Original tag/order/count, timing, cue boundary, newline, encoding ve output extension doğrulanır.
- Tag'leri çıktıda regex'le silecek postprocess kullanma; kaynakta olmayan tag ise yanıtta reddet, kaynak tag'i yerinde tut.
- Per-cue hashes, protected span hashes, cue counts ve invariant testleri release report'a yazılır.
- Source çevri sırasında değişirse atomik replace iptal edilir. Output temp file ile yazılır, doğrulama sonrası atomic rename yapılır.
- Render/visual compare opsiyonel post-check'tir; farklı font/renderer output farkı metin corruption kanıtı sayılmaz.

### L7 — Kalıcı baseline, kullanıcı overlay'i ve öğrenme

- **Baseline:** `data/` altında sürüm kontrollü, küçük ve read-only default rule data. `packaging/nexus.spec`/`build_config.py` ve hidden imports/data testleriyle pakete girer.
- **Overlay:** `nexus_paths.user_root()` altında AppData (`LOCALAPPDATA/NEXUS`) veya `NEXUS_USER_DIR`; kurulum klasörüne yazılmaz. `nexus_paths.initialize_runtime()` seed dosyaları için exclusive create, atomic replace, cross-process lock, schema migration uygular.
- Her profile `schema_version`, `classifier/parser/rule version`, evidence source (salt'lı content hash veya offline corpus id), dialect, syntax-family/parameter-shape, count, first/last seen, action, confidence-vector, status (`candidate/approved/rejected/quarantined`), test linkage ve rollback id eklenir.
- Her yeni kaynak input'ta event/profile güncellenir. Ham subtitle satırı, dialogue, title, filename, account/API key, local path ve prompt asla registry/candidate/log'a yazılmaz. Sayısal code family count da makul privacy threshold ve local consent altında tutulur.
- Herhangi bir *file-level* yeni syntax candidate, güvenli sınır içinde tanınırsa aynı dosyada hemen `OPAQUE_PRESERVE` olur; delimiter veya cue sınırı belirsizse `SKIP_CUE/QUARANTINED`. Bu anlık davranış için global rule promote gerekmez.
- Dosya sonrası analiz local profile'a candidate/signature ve sayısal evidence ekler; bu profile sonraki file transaction-ın tanımaya yardım eder. Recurrence/hit count sadece gözlemdir; adayın kod olduğu, çevrilebilir olmadığı ya da global kural olmaya uygun olduğu kanıtı değildir.
- Adayın davranışını kalıcı/kurulum bazlı değiştiren approval sınırları: syntactic exact token'ı opaque korumak reviewer onayıyla kullanıcı overlay'ine eklenebilir; `skip/translate`, yeni biçim parser'ı, regex, grammar executable ya da provider behavior otomatik promote edilemez. Yeni parser/code algoritması review+tests+release gerektirir.
- `AssSkipLearner` mevcut auto-active ASS öğrenicisiyle aynı overlay'e doğrudan karıştırılmaz. Legacy v1 DB yedeklenir, `example` satırları kullanıcı onayı olmadan yeni raporlara taşınmaz, regex kayıtları yürütülebilir profile olarak kabul edilmez; eski pattern'ler pasif karantinaya alınır ve yalnız test/inceleme sonrası açıkça yeniden onaylanır. Eski davranışı sessizce silmek yerine rollback ve geri alma planı gerekir.
- Profile parse/apply dosya başında snapshot alır; process/worker güncellemeleri atomik ve cross-process lock'lu olur. Dosya ortasında kural değişmez. Bozuk/uyumsuz overlay sadece baseline'a fallback eder; app translation kaynak kaydetmeden durur.
- **Global/remote update:** repo release'ine bağlı data-only manifest, HTTPS, schema + monotonik version + digest doğrulaması, rollback/stale protection, mümkünse release key ile dijital imza. Mevcut `subtitle_syntax_registry.check_for_updates()` HTTPS GitHub Contents/ETag ve schema validation sağlıyor; imza doğrulaması veya otomatik zamanlanmış production çağrısı kodda bu araştırmada doğrulanmış değildir. V1 kararı: signature-key provisioning/verify ve hangi app lifecycle'da check edileceği ayrıca tasarlanıp test edilmeden otomatik update açılmaz. Offline/timeout/429/host değişimi durumunda son geçerli cache + bundled baseline; asla GitHub'a yerel candidate upload yok.

### L8 — Audit, telemetri ve performance

- Per-file audit: source hash, apparent/detected format, encoding, cue/event count, code family counts, skipped reason counts, unsupported reason; raw subtitle lines hariç.
- Tarama tekrar çalıştırılabilir ve deterministic olmalı; aynı SHA + same parser build = same result.
- Gözlem logu count/enum only; exception trace içine tüm subtitle cue'su yazılmaz.
- Benchmark 10 MB/85 MB gerçek corpus, büyük `.ass`, uzun tag'li cue, worst-case malformed input; memory, CPU, parse throughput, translation request count, restore validation time ölçer.
- Zip bomb, pathological nesting, 10 MB single cue, malformed bytes, invalid Unicode adversarial testleri sınırları doğrular.

---

## 4. Rule/action matrisi (ilk sürüm)

| Dil/format construct | Tanıma | Çeviri aksiyonu | Geri koyma / güvenlik |
|---|---|---|---|
| `{\\an8\\pos(...)\\blur...}` | ASS override block generic tokenizer + tag DB category | Tag parametrelerini gönderme; yalnızca text slot'larını çevir | Tam raw block, original sıra ve slot konumu |
| `\\N`, `\\n`, `\\h` | ASS escape scanner | Boundary/separator semantics; newline yapısını provider'a çiğ verme | Aynı escape aynen restore edilir |
| `\\p1 ... vector ... \\p0` | drawing mode + vector command | `SPECIAL_PIPELINE` veya `SKIP_CUE`; koordinat çevirisi yok | Orijinal cue korunur; render QA opsiyonel |
| `\\k/K/kf/ko/kt` | Database category + karaoke parser | Hece bazlı alignment translator doğrulanırsa özel pipeline; yoksa cue skip | Orijinal timestamp/karaoke duration dizisi birebir korunur |
| `<i>`, `<font>`, VTT `<c>`, speaker `<v>` | dialect-specific markup scanner | Text node'ları çevrilir; tag/attributes opaque | Token order/nesting/equality doğrula |
| `<ruby><rt>…` | WebVTT ruby scanner | Okunuş anotasyonunu ayrı policy'ye ver veya local preserve; bilinçsizce birleştirme | Ruby structure/tag içerikleri korunur |
| `&amp;`, `&nbsp;`, numeric entities | HTML entity recognizer | Görünür anlamlı entity için explicit decode-to-text+escape policy; aksi halde preserve | Escape/re-encode exact tests |
| SRT cue/time/settings | SRT block parser/fallback | Metin span'i dışında hiçbir şeyi gönderme | Sequence id/time/blank separators/encoding byte-preserve |
| VTT header/NOTE/STYLE/REGION/settings | VTT parser | block preserve | original bytes/span restore |
| SAMI `<SYNC>/<P>` | SAMI structural parser | `<P>` text nodes only; head/style/title/attributes preserve | Sync timing, CSS, tags exact; SAMI validator |
| MicroDVD frames/style/pipe | strong signature | Text between controls only | frame ranges, FPS declaration, `{y:i}`, `|` exact |
| SubViewer2 `[br]`/times/style header | strong signature | Subtitle text only | `[INFORMATION]`, `[SUBTITLE]`, `[COLF]`, time, `[br]` exact |
| SDH `[DOOR SLAMS]`, `(whispering)` | content classifier, not markup parser | Default translate as semantic text; user's SDH policy may preserve | Never strip bracketed content as if code |
| Unknown/malformed | exact recognizer missing or delimiter imbalance | unknown delimiter-safe span = opaque; malformed whole cue = skip | Original kept, reason only stored; no auto-enable |

---

## 5. Doğrulama stratejisi / release gate'leri

### Gate A — coverage

- Corpus archive list/hash locked; expected file counts and duplicate groups checked.
- 100% archive entries end in exactly one: `parsed_supported`, `safe_rejected_with_reason`, `empty/metadata_only`, `container_non_subtitle`. “Exception silently ignored” count zero.
- Every supported sample gets parser-version + rule-version report.

### Gate B — lossless source boundary

- For all non-translatable spans, byte/hash identical after round-trip.
- Timecodes/cue IDs/ASS event fields/encoding/BOM/newlines/cue order unchanged.
- Unknown provider output controls never enter output.
- Randomized property tests: opaque spans in random orders/casing/attributes/Unicode cannot shift slots.

### Gate C — update/install persistence

- Fresh install, first startup seed, existing AppData overlay, portable mode, explicit `NEXUS_USER_DIR`, upgrade with old schema, corrupt overlay, read-only install directory, two workers concurrent write.
- Rule profile persists between files and application updates, but never writes into bundle/installer folder.
- Uninstall/reinstall policy documented; user rule export/import and reset with backup available.

### Gate D — translation/data quality

- Fake translator/contract tests first; then opt-in provider test on synthetic owned/public-domain fixture; never use all downloaded copyrighted subtitles as prompts just for QA.
- Human review uses a small licensed/consented stratified gold set, especially EN↔TR, anime, signs, SDH, songs, multi-line and code-heavy cues.
- Separate metrics: syntax-preservation rate, skip rate, stale/unknown-code rate, translation adequacy, latency, cost. Never collapse them into one “accuracy” score.

### Gate E — package/release

- PyInstaller/frozen tests confirm baseline rule files included, user overlay seeded, local rules survive version update.
- App opens if overlay malformed or unsupported; it falls back safely.
- Native tools like libass/Subtitle Edit remain optional QA unless packaging proves their cost/licensing/platform support.

---

## 6. Risk register and mitigations

| Risk | Impact | Mitigation / fallback |
|---|---|---|
| Unknown code mistaken for dialogue | AI mutates control or timing | opaque generic span + skip malformed cue; no code stripping |
| Natural SDH/music mistaken for syntax | content removed/untranslated | content/action classification separate from code tokenization; human gold test |
| Wrong encoding auto-detection | mojibake/mistranslation | strict decode candidates, confidence, cp1254 corpus fixtures, user choice on ambiguity |
| Parser/re-serializer loses unsupported fields | corrupt output | original-source span patching; never rewrite whole document casually |
| Overlarge regex/tag list | slow/catastrophic parsing | bounded files/cues, finite parsers, no untrusted regex in remote manifest, fuzz benchmarks |
| Learned rule causes future false positives | many cues skipped or altered | proposals only, approvals, per-rule tests, rollback, hit/miss telemetry without raw text |
| Legacy ASS learner auto-promotes text-derived skips | valid dialogue can be silently skipped; raw examples/regex persist locally | NXS-0500 quarantine + backup/migration, disable unreviewed active regex, preserve rollback |
| New-file discovery omitted on one intake route | some newly submitted subtitles never update profile or bypass safety checks | one versioned intake/result hook; test GUI single/batch/recursive/video-extract routes |
| Scanner advertises more types than worker parses | user believes unsupported `.sbv/.ttml/...` is safely translated | explicit extension capability matrix; unsupported is a visible file result, not silent provider pass |
| Code-shaped word / markup-looking dialogue false positive | ordinary text misclassified, not translated | contextual dialect grammar; separate language class; gold false-positive suite; ambiguity preserve |
| Wrong dialect label on observation | MicroDVD/SAMI observations pollute SRT or ASS stats | actual adapter dialect passed end-to-end; reject/segregate unknown namespace |
| Bundle rule file not shipped/overwritten | fresh install differs from dev | build manifest + installer smoke test + schema startup check |
| Personal/uncleared source data in Git/Drive report | legal/privacy risk | report only hashes/counters/code enums; ignore raw archives; provenance/license gate |
| Additional dependency bloat | size/install/security burden | no new required parser until benchmark proves gap; reuse vendored stack |
| “Zero errors” promise | unsafe automation | fail-closed outputs, explicit uncertainty and skip report; never guarantee arbitrary formats |
| Provider prompt/control leakage | security/privacy | only visible chunks plus minimal context; redact log; inspect provider payload contract |

---

## 7. GitHub üzerinden araştırma alma ve ürüne terfi ettirme

Bu düzen şimdi repo içinde hazır olmalıdır; başka araştırmacıdan gelecek raporu aldıktan sonra yeniden mimari icat etmeyelim. Başlangıç kılavuzu `docs/subtitle-intelligence/README.md`, ayrıntılı süreç `docs/subtitle-intelligence/research/PROTOCOL.md`, araştırma formu `.github/ISSUE_TEMPLATE/subtitle-research-intake.yml`, mevcut dar marker öneri formu ise `.github/ISSUE_TEMPLATE/subtitle-syntax.yml` olarak ayrı kalır.

### Handoff dosyaları ve otomatik kontrol

- Sanitized, kabul edilmiş her research fact `docs/subtitle-intelligence/research/records/NXS-R-<issue>-<index>.json` formatında `research-record.schema.json` sözleşmesine uyar. Örnek şablon records folder'ına değil templates folder'ına konur.
- Python stdlib validator `tools/validate_subtitle_research_records.py` JSON schema'nın bu projede kullanılan sınırlı anahtarlarını ve kayıtları doğrular; yeni production dependency yoktur. GitHub Actions aynı validator'ı tests ile birlikte çalıştırır.
- `.github/PULL_REQUEST_TEMPLATE.md` issue, record id, evidence/test/rollback bağlantılarını kural/format PR'ında görünür kılar. `CONTRIBUTING.md` bu workflow'u tanımlar.
- Issue'daki serbest metin veya dış araştırmacı dosyası runtime'da okunmaz. Accepted JSON record dahi *research ledger*'dır; uygulama onu çalıştırmıyor. Uygulama davranışına terfi için ayrı implementation PR gerekir.

### Promotion decision tree

1. **Araştırma sonucu ama runtime etkisi yok:** cite edilmiş record accepted; baseline değişmez.
2. **Mevcut parser ile güvenle opaque korunabilecek statik marker:** format kapsamı, exact marker ve privacy/redistribution kontrolü; synthetic positive/negative/malformed test; maintainer onayı; shared manifest version bump; package smoke test.
3. **Yeni format grammar/parser veya skip/translate kararı:** research JSON'dan otomatik rule üretme yok. Code PR, threat/false-positive review, corpus regression + replay, decision rationale ve rollback; ondan sonra CI ve release.
4. **Kanıt yetersiz/çelişkili/lisans belirsiz:** `needs-evidence/deferred` olarak kalır. Adayı global ya da kişisel aktif profile'a otomatik yükseltme.

Başka araştırmacıdan malzeme geldiğinde `docs/subtitle-intelligence/research/PROTOCOL.md` Future Research Handoff Checklist sırası kullanılır: kaynak/sürüm/lisansı doğrula → bulguyu sentetik token shape'e indir → karşı örnekle test et → repo call graph/registry ile çakışmayı incele → issue/task aç → sanitized record PR → test/review → gerekirse ayrı runtime code PR → release. Bu sıra “araştırma tamamlandı” ile “üründe etkin” arasındaki izlenebilir zincirdir.

## 8. Done tanımı

Sistem ancak şu maddelerin hepsi tamamlanınca “korpus temelli ve kalıcı syntax intelligence v1 hazır” olarak işaretlenir:

1. NEXUS'un her source-ingress yolu ortak, versioned intake hook'i kullanır; her input ayrı file-result ve per-file audit event üretir. Aynı input + parser/rule build deterministik.
2. Her format/code family için action sahibi, test fixture, restore invariant ve failure reason tanımlıdır; discovery listesi/runtime adapter capability matrix'i birebir testlidir.
3. Her kaynak tamamlandığında kişisel learning profile candidate/evidence durumu güvenle güncellenir; bir dosyanın snapshot'ı iş ortasında değişmez; output/input feedback loop yoktur.
4. Runtime app'nin kullandığı bundled baseline ve per-user overlay aynı schema/upgrade sözleşmesine bağlı; remote release manifest yalnızca verify edilebilir, versiyonlanmış, data-only kurallar içerir.
5. İlk kez görülen code-shaped span aynı dosyada güvenli opaque preserve olur veya ambiguity ise quarantine; count/hit tek başına translate/skip/parser kararını etkinleştirmez. Legacy auto-skip learner ayrıca migration gate'i geçmiştir.
6. Her incoming format ya supported adapter route'la, ya `extract-first`, ya `explicitly unsupported` olarak net sonuç verir; SRT, VTT, ASS, SSA, MicroDVD, SubViewer2, SAMI ve tüm gerçekten desteklenen dialect'ler parser/restore regression'dan geçer.
7. Fresh, portable, AppData, upgrade ve offline install testleri geçer; packaged rule files vardır.
8. 1.140 arşiv girdisinin hepsi ayrı satır-satır insan review ledger'ında kapanmıştır; NXS-0007 claim/evidence reconciliation ve NXS-0110 manual review gate'leri pass'tir.
9. Human-verified gold set translation quality'yi ayrı raporlar; syntax guard testleri sağlayıcı/modelden bağımsızdır.
10. Unsupported/ambiguous file'a “çevirildi” denmez; neden ve orijinalin korunup korunmadığı raporlanır.
11. Raw copyrighted subtitles Git'te/pakette yoktur; approval'lı rule/profile yalnızca minimum metadata'yı tutar.

**Garanti sınırı:** Herhangi bir rastgele/bozuk/gelecekteki formatı hatasız yorumlama garantisi verilmez. Güvenli davranış: tanı → kanıtlı action; tanımadığında preserve/skip; asla sessizce syntax bozma.
