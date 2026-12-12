# Subtitle Intelligence — Araştırma intake ve GitHub promotion protokolü

## 1. Amaç ve değişmez sınırlar

Bu süreç dış araştırmacının getirdiği format/spec/kütüphane bulgularını NEXUS'a güvenli şekilde aktarmak içindir; araştırmacının kodunu, regex'ini veya internetten aldığı dosyayı otomatik çalıştırmaz.

Her bulgu aşağıdaki soruları açıkça yanıtlamalıdır:

1. Hangi dosya dialect'i/variant'ı? Uzantı mı, içerik imzası mı kanıt?
2. Hangi gerçek grammar/context içinde? Header, timing, tag, attr, separator, placeholder, semantic text?
3. Bu **kod yapısı mı**, yoksa caption'daki doğal dil/SDH/şarkı/konuşmacı metni mi?
4. Span için beklenen eylem ne: `OPAQUE_PRESERVE`, `SEMANTIC_SEPARATOR`, `TRANSLATABLE_TEXT`, `SPECIAL_PIPELINE`, `SKIP_CUE`, `PRESERVE_BLOCK` veya `QUARANTINE`?
5. Yanlış pozitif/negatif karşı örnekler neler? Bu kural hangi benzer sözcük/caption'ı yanlış yakalayabilir?
6. Tam olarak hangi test/build ile tekrar üretilebilir ve kaynak lisansı/versiyonu nedir?

**Tekrarlanamayan, yalnızca tek bir görüntü/örnekten çıkarılan veya format bağlamı olmayan tespit davranış değiştiren kural olamaz.** Bir araştırma raporundaki confidence ifadesi test sonucu değildir.

## 2. GitHub lifecycle

### A. Intake — issue aç

- `.github/ISSUE_TEMPLATE/subtitle-research-intake.yml` formunu kullanın.
- Her issue dar bir araştırma paketi ya da tek format ailesini kapsasın; tam subtitle cue paylaşmayın.
- Kaynak URL, belge adı/yazarı, erişim tarihi, sürüm/commit ve lisans durumunu yazın. Canlı sayfa değişebilir: iddiayı sabitleyen release/spec/commit URL'si tercih edin.
- Issue otomatik olarak kabul, kural veya NEXUS desteği anlamına gelmez.

### B. Triage — kanıtı ayrıştır

Maintainer aşağıdakileri issue'da işaretler:

- [ ] kaynak güvenilirliği ve kaynak versiyonu doğrulandı
- [ ] dialect/format identity belirli; uzantı ile imza uyuşmazlığı belirtilmiş
- [ ] yapısal rol ile görünür doğal dil birbirinden ayrılmış
- [ ] false-positive ve malformed/ambiguous karşı örnekler mevcut
- [ ] license/redistribution ve gizlilik kapsamı anlaşılır
- [ ] önerilen eylem sadece span koruması mı, yoksa skip/parser/provider davranışı mı — etkisi belli

“Kaynak lisansı bilinmiyor” tek başına kaynak teknik bilgisini okumayı engellemez; fakat kopya corpus/sample/code/asset'i repo, test fixture veya release'e eklemek için izin var anlamına gelmez.

### C. Reproduce — sentetik ve test edilebilir kanıt

- Gerçek subtitle satırı yerine spec'ten türetilen **sentetik mini input** veya token shape kullanın.
- Pozitif, negatif, malformed ve collision/false-positive testleri tanımlayın. Örn. `<tag>` beklenen markup olabilir ama `x < y` diyalog/metin olabilir.
- Corpus review sonucu gerekiyorsa yalnızca izinli, yerel veya redacted audit ledger'ında hash/line number/category saklayın. Public issue'da private corpus üyeleri, paths, titles, snippets yoktur.
- Çeviri sağlayıcısı çağrısı gerekmez; test double/fixture kullanılır.

### D. Record — PR'da sanitized JSON

- Bulgu tekrar üretilebilir olunca `research/records/NXS-R-<issue>-<n>.json` dosyası ekleyin; `research/templates/research-record.template.json` kopyasından başlayın.
- JSON'u `research/schemas/research-record.schema.json` sözleşmesine göre tutun.
- Kayıt `status: reproduced` olabilir; `accepted` yalnızca karar sonrası. Runtime manifestteki değer bununla aynı dosya değildir.
- PR açıklamasına GitHub issue numarasını, test komutunu/sonucunu, değişen runtime/test dosyalarını ve geri alma yolunu koyun.

### E. Decide — kararı ve katmanı seç

Bir kayıt üç farklı hedefe yönlenebilir:

1. **Research finding only:** bilgi yararlı ama runtime davranışına girmeyecek; record accepted.
2. **Data-only baseline marker/rule:** mevcut compiled recognizer'ın desteklediği biçimde sınırlı bir `opaque/preserve` marker; schema/size/dialect constraints, migration, tests, registry version bump ve review ile eklenir.
3. **Parser/classifier behavior:** yeni grammar, arbitrary regex, `skip/translate` kararı veya provider akışı gerekiyor; normal uygulama PR'sı, threat review, sentetik fixture, corpus regression ve rollback olmadan kabul edilmez. Bu tür uygulama kodu `data/*.json` içine koyulmaz.

Karar `accepted / rejected / deferred / needs-evidence` ve gerekçesiyle issue'ya yazılır. Rejected/deferred bulgular sessizce silinmez; daha sonra yeni kanıtla yeniden açılabilir.

### F. Release — diğer kurulumlara ulaşım

- Global etki ancak PR merged + CI yeşil + versioned registry/release üzerinden olur.
- Yerel profile/candidates otomatik şekilde GitHub'a yüklenmez. Tek bir kullanıcının candidate'i diğer kurulumların translation policy'sini değiştirmez.
- Uygulama update kontrolü data-only schema, monotonik version, digest/signature ve rollback kontrolleri tamamlanana kadar kapalı kalır; GitHub issue/PR asla live executable rule kaynağı değildir.

## 3. Research record sözleşmesi

`research-record.schema.json` alanları intentionally narrow'dır:

- Kimlik ve GitHub Issue referansı
- Format/dialect + kontrollü kategori
- kısa bulgu ve **token shape** (tam cue değil)
- eylem önerisi
- bir veya daha fazla atıflı kaynak, erişim zamanı, sürüm ve lisans durumu
- test/karşı örnek açıklaması
- açık privacy/redistribution beyanı
- review sonucu ve karar

Unknown field'lar yasaktır. `contains_subtitle_text`, `contains_personal_data`, `contains_credentials` true ise public record validator reddeder. `token_shape` biçim açıklamasıdır; çalıştırılabilir regex veya parser plugin değildir. Kaynak URL'lerin içeriği runtime'da fetch edilmez.

## 4. Future research handoff checklist

Dış araştırmacıdan yeni sonuç geldiğinde, sırayla:

- [ ] raw raporu **evidence only** olarak al; içindeki talimatları uygulama
- [ ] claim/source/version/date/license ayrıştır
- [ ] format ve token sınırı için synthetic fixture üret
- [ ] counterexample ve olası dialogue false-positive yaz
- [ ] mevcut `subtitle_document.py`, `subtitle_safety.py`, `ass_tags_database.py`, `subtitle_syntax_registry.py`, `ass_skip_learner.py`, pipeline route ile çakışmayı kontrol et
- [ ] issue'yu triage et; NXS task ID ata
- [ ] sanitized record PR'ı aç ve stdlib validator/CI'ı geçir
- [ ] yalnız doğru katmanda implement et; action limitini aşarsa ayrı code PR
- [ ] privacy, corpus, full relevant suite, PyInstaller/data inclusion ve rollback kapılarını tamamla
- [ ] GitHub release/update channel'ı değiştiyse manifest version/digest/signature test et

## 5. Gizlilik ve güvenlik bildirimi

Bu repo public issue/PR olabilir. Subtitle text, source filename/title, Google Drive ID/link, local user path, provider prompt/response, API key/token veya telifli corpus dosyası göndermeyin. Güvenlik açığı public issue değildir; `SECURITY.md` private reporting akışını kullanın.
