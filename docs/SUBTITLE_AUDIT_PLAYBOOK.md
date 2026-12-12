# NEXUS Altyazı Denetim Playbook (v1)

> Bu dosya, altyazı korpusu denetiminin **yürütme mantığını ve kurallarını** kalıcı olarak saklar.
> Gelecekte bir oturumda "neyi, nasıl yapman gerektiğini" hatırlatmak için bu dosyayı Drive veya
> çalışma alanından oku ve buradaki protokolü uygula. Değişiklik olursa dosyayı güncelle.

Klasör: Kontrol → `1xSpXwg85xk5G2F4EgVSV00Y4q9tkBzqx`
Korpus kökü: `NEXUS_Subtitle_RealCorpus_2026-12-11` → `1svCK1L6dbHVfH3Y9kkH7mLTrVRE_O9px`

---

## 1. Amaç

Google Drive'daki tüm altyazı dosyalarını **tek satır atlamadan, baştan sona, format
fark etmeksizin** denetlemek; dosyalar içindeki **gerçek kelimeler/cümleler dışındaki her
konuşma-dışı yapıyı** (etiket, kod, konum, bulanıklık, zamanlama, biçimlendirme, bilinen +
bilinmeyen türevleri) yakalamak; bunları sistematik olarak gruplayıp **çeviri aracı için
kapsamlı kurallara** (koru / sakla / birleştir / işle; asla AI'a gönderme) dönüştürmek;
tekrar taramayı önlemek için **dosya adı + SHA256** ile izlemek ve tüm çıktıları Drive'a
yedeklemek.

## 2. Değişmez kurallar

1. **Satır atlama yok.** Her dosya baytları okunur, satırlara bölünür, satırlar `1..N`
   tek tek gezer. Boş satır, yorum satırı, başlık bloğu dahil.
2. **Ham altyazı metni saklanmaz.** Raporlara yalnızca: SHA256, dosya adı, satır no,
   sütun, token/etiket, imza, sayısal sayaçlar yazılır.
3. **İki katmanlı dedup (tekrar imkânsız):**
   - **Dosya katmanı:** SHA256(content). Aynı hash geçmişte taranmışsa dosya komple
     atlanır (adı/yolu/değişikliği önemli değil).
   - **İmza katmanı:** `kind + pattern`. Aynı kod imzası katalogda **tek satır** durur;
     geçiş sayısı `occurrences`, dosya sayısı `files_seen` sayaçlarında birleşir.
4. **Kodlar AI'a gitmez.** Tüm kontrol/markup/timing/positioning/drawing/karaoke/unknown-tag
   imzaları `send_to_ai=false`, `preserve/fail-closed`. AI'a yalnızca çıplak diyalog metni gider.
5. **Bilinmeyen = koru.** Şüpheli/ayırt edilemeyen her yapı fail-closed: olduğu gibi koru,
   AI'a gönderme, geri yaz.
6. **Yeni yükleme = devam.** Klasör/zip değişirse önce yeni olanları listele, SHA256 ile
   ele, yalnızca yenileri tara, sonra agregasyon + manifest + Drive yükle.
7. **Takılma = kayıt + alternatif.** Erişilemeyen klasör/dosya "blocked/empty" olarak
   manifeste yazılır; varsayılan yöntem tekrarlanmaz, alternatif denenir.

## 3. Yürütme hattı (pipeline)

```text
[listele]  Drive kök/klasör listesi → yeni zip/folder fark et
[indir]    google_drive.download_file (supports_all_drives=true)
[ayıkla]   zipfile.extractall → /tmp geçici dizin
[tara]     python3 tools/scan_subtitle_codes.py <dizin> --out /tmp/scan_*.jsonl
           (satır satır; JSONL başına dosya; SHA256; ham metin yok)
[sil]      geçici dizin + zip temizle (disk tasarrufu)
[eğele]    /tmp/aggregate_scans.py → SHA256 ile tüm batchleri birleştir
           (aynı hash atlanır; imzalar birleştirilir; sayaçlar toplanır)
[manifest] CHECKED_MANIFEST.jsonl/.md üret (CHECKED_LINE_BY_LINE + blocked listesi)
[yükle]    Drive Kontrol klasörüne: Özet (md) + Ledger (jsonl) + Manifest (jsonl) + Katalog (jsonl)
```

Araçlar:
- Tarayıcı: `tools/scan_subtitle_codes.py` (sürümlü; ELRC/LRC, .cap/.stl/.itt/.ebu/.pac destekli)
- Agregatör: `/tmp/aggregate_scans.py` (batch listesi dosyada; yeni batch = listeye ekle)
- Kurallar: `docs/SUBTITLE_FORMAT_RULES.md` (format-dispatch + AI sınırı + ELRC 3.8a)

## 4. Yeni dosya/tur geldiğinde (devam protokolü)

1. Kök klasörü listele; yeni klasör/zip var mı bak.
2. Her yeni zip için: indir → ayıkla → `scan_subtitle_codes.py` ile satır satır tara → sil.
3. Yeni `scan_*.jsonl` batch'lerini agregatör listesine ekle, çalıştır.
4. `CHECKED_MANIFEST.jsonl/.md` yeniden üret (yeni blocked/empty klasörleri de ekle).
5. Sayaçları doğrula (aşağıdaki §6), sonra 4 dosyayı Drive'a yükle (yeni sürüm adıyla).
6. Kullanıcıya: +kaç dosya, toplam unique, 0 duplicate, Drive linkleri.

## 5. Takılınca (hata durumları — tekrar denenmeyecekler)

| Durum | Bilinen çözüm |
|---|---|
| `list_files/search_files` 400 invalid_request | q/fields/order_by/page_token kombinasyonunu karıştırma; basit `"FOLDER_ID" in parents` dene |
| Klasör gömülü görünüm HTTP 500 / boş sayfa | `list_files` (connector) ile dene; olmazsa `FOLDER_EMPTY_OR_UNREADABLE` yaz ve geç |
| `.ass` binary/octet-stream okunamıyor | `read_file_text` değil, `download_file` kullan |
| Tam bellekte agregasyon OOM | streaming `/tmp/aggregate_scans.py` kullan (asla tümünü RAM'e alma) |
| Bilinen ID taraması NameError | `from pathlib import Path` importunu kontrol et, tekrar çalıştır |
| Zip içi dosya sayısı beklenenden az | Yine de içindeki her dosyayı tara; sayım farkını manifeste not et |
| Aynı dosya iki yerde | SHA256 zaten eler; ikinci yer için rapora yazma, tekrarlama |
| E21 `.tr.txt` vb. log dosyası | `NOT_SUBTITLE_LOG` olarak manifeste yaz, tarama |
| Ham metin merakı | Asla rapora/Drive'a yazma; sadece hash/satır/imza |

## 6. Doğrulama (her turdan sonra çalıştır — "kanıtsız söz sayılmaz")

```python
# docs/subtitle_scan/*.jsonl üzerinde:
# 1) katalog: (kind, pattern) tekrarı = 0 olmalı
# 2) ledger:  sha256 tekrarı = 0 olmalı
# 3) manifest: CHECKED_LINE_BY_LINE sha256 tekrarı = 0 olmalı
```

Beklenen son tur (v8) çıktıları:
- Katalog: 106.015 satır = 106.015 benzersiz imza, **0 duplicate**
- Ledger: 17.576 satır = 17.576 benzersiz SHA256, **0 duplicate**
- Manifest: 17.576 CHECKED, **0 duplicate hash**
- Toplam bulgu: 111.785.472 occurrence

## 7. Kalıcı çıktılar (Drive → Kontrol klasörü)

| Dosya | Son sürüm (v8) ID |
|---|---|
| Özet (md) | `1K78uq0W-nHM_CkFiTgkwO9PlMxRBucpB` |
| Ledger (jsonl) | `1xovUWzVDnAOLpojQ7r0twiw3Zs6SqM84` |
| Checked manifest (jsonl) | `1sVyD78p9Dgyo2L7rgTNbui2T1EjhNvZn` |
| Pattern katalog (jsonl) | `1wVAw-IMrGzPk_5PcMuwY1LZzNs1d4PWi` |
| Format kuralları v2 (md) | `1XI5K0-V9P8H5MPHCIjMmJlpajDVUu7ts` |
| Tarayıcı v2 (py) | `1ITCUflt1yoQmhcmqH0lyUbj_irRaH-fb` |
| **Bu playbook (md)** | `1n8xYX3Y5AkwO8KgXuhiEMaHy1Zo3VWu1` |

Sürümleme: her turda yeni adla yükle (`..._vN`), eskisini silme (izlenebilirlik).

## 8. Bilinen bloklar (kapatılana kadar)

- `13_anizium` (`1vUdpx6I5sBhPWOekf84Z7FfZ0fr02xt2`) — HTTP 500/boş
- `23_wave5_extreme_karaoke_fansub` (`152hhMlEYWuoDEE7cVRy5rN3GRHxr4-1d`) — erişilemez
- `E21 - Beyond Time.tr.txt` (`18PCVlZouYKxxjusC0H49LerOUZCNKhkN`) — log, altyazı değil
- w11 klasörleri 44–47 — yükleme bekliyor (boş; düştüğü anda §4 uygula)

## 9. Tek cümlelik hatırlatıcı (oturum başında oku)

> "Her altyazı dosyasını satır satır, eksiksiz tara; kod/etiket/konum/zaman/biçimlendirme
> her yapıyı yakala ve koru kuralıyla kaydet; SHA256 + imza dedup ile asla tekrarlama;
> ham metin saklama; her turu manifest+Drive ile yedekle; takılınca alternatif dene,
> aynı hatayı tekrarlama."

## 10. v11+ incremental merge protokolü (eski batch dosyaları silinse bile)

Eski tur batch JSONL'leri `/tmp` temizliklerinde kaybolabilir; bu yüzden agregatör
**base'ten yeniden kurmaz**, mevcut ledger+kataloğa **ekler**:

1. **Script:** `tools/merge_scans_incremental.py` — `BATCHES` listesine
   `(batch_path, source_zip_adı, beklenen_sayı, rescan)` ekle, çalıştır.
2. **Katı kurallar:**
   - SHA zaysa ledger'da → satır+bulgular atlanır (`rescan=True` ise base satırın
     `kind_counts`'u BOŞ olduğu doğrulanıp bulgular yeniden birleştirilir —
     asla çift sayım).
   - İmza zaysa katalogda → `occurrences/files_seen/examples` artar.
   - Yeni imza → kural haritası: önce base aile eşlemesi (tag adına göre),
     yoksa `KIND_DEFAULTS`, yoksa **hata ver** (fail-closed).
   - `angle_tag` imzaları şablonlaştırılır (`norm_angle`: renk/numara/attr
     sönümler, damga → `<hh:mm:ss.mmm>`); `lrc/elrc` değerleri template'e
     normalize edilir (`KEY_NORMALIZE`).
3. **Çıktılar** (yerinde yazılır; eski sürümler Drive'da): ledger, katalog,
   manifest, özet + `WAVE*/RETRO_REVIEWER_RECORD.jsonl` (batch başına:
   beklenen/sayı/eksik/merkle/`pass`).
4. **Doğrulama** §6 + ek olarak: kullanıcı manifest SHA kümesi ⊆ ledger
   (kapsama %100), katalog < 100 MiB (Drive indirme sınırı), yeni kinds
   için `send_to_ai=false`.
5. **Tarayıcı v3** (`tools/scan_subtitle_codes.py`): `.stl/.ytt/.elrc/.cap/
   .itt/.ebu/.pac` uzantıları + EBU STL binary parser (1024 GSI + 128 TTI,
   112-byte metin alanı, `stl_control_code` bulguları) + `stl_text` + SCC
   hex-pair dedektörleri + LRC/ELRC damgaları. Uzantı listesinin
   kaybolmaması için script'i git'e commit et.