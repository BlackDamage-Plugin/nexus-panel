# Hydra kaynak üretimi — kısmi çalışma

## Durum

- Drive'dan alınan `HYDRA_ARKADAS_PAKETI.zip`: 11.427.468 bayt; 35 ZIP öğesi.
- Paket `google_drive/extracted/` altında sandbox'a çıkarıldı; staging Git tarafından yok sayılır.
- ZIP yolları ve symlink girdileri çıkarılmadan önce kontrol edildi.
- Paket içindeki BAT/PowerShell/Python betikleri **çalıştırılmadı**.
- LevelDB dosyaları ve iç içe ZIP'ler PR'a eklenmedi.
- Dış pakette `.json` dosyası bulunmadı; iç içe arşivler taranmadı.
- `fetch_page` ile https://hydralinks.cloud/ ve https://library.hydra.wiki/sources/ açıldı.
- 20+ kaynak taraması, 100 kayıt toplama ve tek tek canlı URI doğrulaması **tamamlanmadı**.
- Doğrulanmış indirme sayısı: **0**. İçe aktarılabilir nihai katalog üretilmedi.

Bu PR tamamlanmış 100+ oyun kataloğu değildir. Ağ erişim listesi doğrudan sandbox
isteklerini sınırlar; araştırma aracındaki başarılı sayfa okuması dosyanın indirilebilir
olduğunu kanıtlamaz. HTTP 200, dosyanın Windows uyumluluğunu, güvenilirliğini veya
multiplayer servislerinin çalışmasını da kanıtlamaz.

## Komutlar

```sh
python -m venv .venv
.venv/bin/python -m pip install pytest
.venv/bin/python -m pytest tests/test_hydra_source_builder.py -q
.venv/bin/python tools/hydra/build_source.py candidates.json evidence.json --output verified-source.json
```

Windows'ta `.venv/bin/python` yerine `.venv\\Scripts\\python.exe` kullanılır.

Üretici yalnızca Python standart kütüphanesini kullanır. Mevcut `tests/` CI iş akışı
bu testleri de toplar. Yerel sonuç: **23 passed**. Testler sentetik/offline'dır;
indirme bağlantılarının çalıştığını iddia etmez.

## Girdi sözleşmesi

`candidates.json` bir dizidir. Her kayıt `title`, `fileSize`, `uris`, `uploadDate`
alanlarına ek olarak `platform: "windows"` ve aynı oyunun farklı sürümleri için
aynı kalan `canonicalId` içermelidir. Boyut iki ondalıklı KB/MB/GB/TB biçimindedir.
Yükleme tarihi kaynaktan alınmalı; kontrol tarihiyle doldurulmamalıdır.

`evidence.json`, anahtarı tam URI olan nesnedir. Her kanıt şu alanları içerir:

- `status: "verified"`
- `checkedAt`: saat dilimi içeren ISO 8601 kontrol zamanı
- `contentConfirmed: true`: insan inceleyici gerçek dosyayı doğrulamıştır
- `sourcePage`: URI'nin gözlendiği HTTPS kaynak sayfası

Bu alanlar dışarıdan sağlanan inceleme beyanlarıdır; betik bunları bağımsız olarak
kanıtlamaz, fetch_page çağırmaz, bağlantı ömrünü garanti etmez. Magnetlerin
bulunabilirliği HTTP sayfasıyla doğrulanamaz; torrent istemcisi kontrolü gerekir.

Üretici varsayılan olarak 100'den az kaydı, hatalı şemayı, desteklenmeyen URI'yi,
tekrarlı başlık/canonicalId/URI'yi veya eksik kanıtı reddeder. Hata varsa çıktı
**yazılmaz** (eski çıktı varsa yerinde kalır; komutun çıkış kodunu kontrol edin).
Çıktı `name` ve `downloads` içeren Hydra kaynak nesnesidir; gerçek Hydra içe
aktarma denemesi henüz yapılmadı. Oyun/program kimliği, platform ve kanıt
bilgileri yalnızca inceleme girdisinde kalır, Hydra kayıtlarına eklenmez.
