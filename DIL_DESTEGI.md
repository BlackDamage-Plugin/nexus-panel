# 🌍 Çok Dil Desteği — Kapsamlı Rehber

Bu proje, çeviri doğrulama motorunu **12 popüler dil** için tam destekleyecek
şekilde genelleştirilmiştir. Seçilen hedef dil ne olursa olsun araç artık:

1. AI'a **o dile özgü prompt** gönderir (`{0}`=kaynak, `{1}`=hedef).
2. Dönen çevirinin **gerçekten hedef dilde olup olmadığını** sözlük +
   frekans + alfabe + rakip-dil analiziyle **kesin** doğrular.
3. Çevrilmemiş satırları (kopya / yanlış dil) güvenilir şekilde yakalar —
   eski "uyku moduna girme" (geçerli çeviriye yanlış "İngilizce kalmış"
   demesi) sorunu ortadan kalkar.

## Desteklenen Diller (12)

| Kod | Dil | Kaynak (GUI) | Hedef (GUI) |
|-----|-----|:---:|:---:|
| `tr` | Türkçe | ✅ | ✅ |
| `en` | İngilizce | ✅ | ✅ |
| `de` | Almanca | ✅ | ✅ |
| `fr` | Fransızca | ✅ | ✅ |
| `es` | İspanyolca | ✅ | ✅ |
| `pt` | Portekizce | ✅ | ✅ |
| `it` | İtalyanca | ✅ | ✅ |
| `ru` | Rusça | ✅ | ✅ |
| `ar` | Arapça | ✅ | ✅ |
| `ja` | Japonca | ✅ | ✅ |
| `ko` | Korece | ✅ | ✅ |
| `zh` | Çince | ✅ | ✅ |

## Hazır Kaynaklar (Sözlükler)

Kaynak: **[FrequencyWords](https://github.com/hermitdave/FrequencyWords)** (MIT)
— Wikipedia + OpenSubtitles corpus'larından türetilmiş, her dil için
**50.000 kelimelik frekans sıralı liste**. Ayrıntılar: `lang_data/LICENSES.md`

```
lang_data/
├── words_tr.txt.gz   (50.000 kelime, ~200 KB)  ← Türkçe
├── words_en.txt.gz   …                          ← İngilizce
├── words_de.txt.gz   …                          ← Almanca
├── words_fr.txt.gz   …                          ← Fransızca
├── words_es.txt.gz   …                          ← İspanyolca
├── words_pt.txt.gz   …                          ← Portekizce
├── words_it.txt.gz   …                          ← İtalyanca
├── words_ru.txt.gz   …                          ← Rusça
├── words_ar.txt.gz   …                          ← Arapça
├── words_ja.txt.gz   …                          ← Japonca
├── words_ko.txt.gz   …                          ← Korece
└── words_zh.txt.gz   …                          ← Çince
```

Toplam: **600.000 kelime, ~2.5 MB** (gzip). Türkçe için ek olarak mevcut
`tr_words_wiktionary.txt` / `tr_wordset_clean.pkl` korunmuştur.

## Motor Nasıl Çalışır?

### 1. `lang_registry.py` — Merkezi dil defteri
Her dil için: ISO kodu, adlar, alfabe karakter sınıfları, ek/sufiks
sinyalleri, stopword listesi, sözlük yolu. `resolve_lang()` / `resolve_code()`
her formattaki girdiyi (`"Turkish"`, `"Türkçe"`, `"tr"`) ISO koda çözer.

### 2. `lang_detector.py` — Genel dil tanıma
`language_score(text, lang)` → 0.0..1.0

Sinyaller:
- **Rank-kontrastif sözlük ağırlığı**: Frekans listeleri tüm dillerde İngilizce
  kelimeler içerdiğinden (the, party, tonight…), kelimenin *kendi dilindeki sırası
  / diğer dillerdeki en iyi sırası* oranlanır. Native kelimeler sıralarda 1-18'de,
  kirlilik 500+’da → ayrışma keskin.
- **Stopword isabeti**: `"ve/bu/için"` vs `"the/is/you"` vs `"der/die/das"`…
- **Alfabe özgü karakterler**: `çğıöşü` (tr), `äöüß` (de), `ñ` (es), `ãõ` (pt)…
- **Yazı sistemi oranı**: Kiril (ru), Arap (ar), Kana (ja), Hangul (ko), Han (zh)
  + sözlük karakter kapsaması (CJK token'sız çalışır).

Ölçülmüş ayrışma: doğru çeviri ≥ **0.60**, İngilizce kopya ≤ **0.19**.
Doğruluk: 28/28 tespit, 12/12 kopya ret, 0 yanlış ret.

### 3. `translation_verifier.py` — Hedef dil doğrulaması
`verify_translation(src, cand, target_lang="de", lang_score=None)`

Kapılar (sırayla):
1. **§0d Hedef dil kapısı**: `lang_score < 0.20` → kesin ret (wrong_language).
2. **§0e Rakip dil kapısı**: es/pt/it/fr ve ja/zh gibi yakın dillerde, *başka*
   bir dil ≥0.50 alıp hedefi 0.15+ geçiyorsa → ret (`wrong_language_es_is_pt`).
3. Benzerlik/uzunluk/rakam/özel isim/morfoloji ceza-bonusları (eski yapı).
4. `sim ≥ 0.90` ama aday **zaten hedef dilde** → bu kopya değil, geçerli
   (kaynak==hedef dil seçimi durumu dahil).

### 4. Entegrasyon noktaları
| Dosya | Ne yapıyor |
|---|---|
| `Sadece Çeviri/pages/translate.py` | GUI'de 12 dil seçimi (kaynak+hedef), ISO kod kaydı |
| `Sadece Çeviri/ng_config.py` | `target_language_code` varsayılanı |
| `Sadece Çeviri/manual_translator.py` | CLI dil menüleri (registry), prompt senkronu |
| `processor/pipeline/main.py` | Retry verifier `target_lang` ile; prefs → prompt `{0}/{1}` senkronu; dil header |
| `ass_qa_checker.py` | QA "çevrilmemiş" tespiti seçili hedef dile göre |
| `processor/song_translate.py`, `karaoke.py` | Şarkı prompt'ları hedef dile göre |
| `translator_pkg/subtitle_translator.py` | Prompt yükleyici (kök `prompt_template.json`), `{0}/{1}` |
| `prompt_template.json`, `translator_config.json` | Tüm "Turkish" sabitleri `{1}` yer tutucusuna çevrildi |

## Yeni Dil Ekleme (3 adım)
1. `lang_data/words_<kod>.txt.gz` koy (frekans sıralı, `kelime frekans` satırları).
2. `lang_registry.py` → `LANGUAGES`'e `LangSpec` ekle (alfabe, suffix, stopword).
3. `gui_options_en()` sıralamasına ekle. Başka kod değişikliği gerekmez —
   dedektör, verifier, QA, GUI ve prompt zinciri otomatik kullanır.

## Testler
```bash
python3 lang_detector.py              # 12/12 tespit
python3 translation_verifier.py       # 19/19 Türkçe vaka
python3 -m pytest tests/              # 23 passed (golden dahil)
```
