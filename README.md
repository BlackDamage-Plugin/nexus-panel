# NEXUS PRO — Altyazı Çeviri Paneli / Subtitle Translation Panel

> 🇹🇷 **Türkçe:** NEXUS PRO, anime/dizi/film altyazılarını (.ass/.srt/.vtt) otomatik çeviren,
> çeviri sonrası kalite kontrolü (QA) yapan masaüstü paneldir. NiceGUI arayüzü + çok katmanlı
> çeviri pipeline'ı çalıştırır.
>
> 🇬🇧 **English:** NEXUS PRO is a desktop panel that automatically translates subtitle files
> (.ass/.srt/.vtt) for anime, series and films, with post-translation quality assurance (QA).
> It runs a NiceGUI interface on top of a multi-stage translation pipeline.

[![tests](https://github.com/BlackDamage-Plugin/nexus-panel/actions/workflows/test.yml/badge.svg)](https://github.com/BlackDamage-Plugin/nexus-panel/actions/workflows/test.yml)
[![license: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

## 🇹🇷 Özellikler

- **Otomatik çeviri:** .ass/.srt/.vtt dosyalarını toplu çevirir (byte-bazlı batch, dedup, önbellek)
- **ASS zekâsı:** etiket koruma (`{\i1}` vb.), çizim/karaoke/sign/JP satırlarını otomatik atlar
- **Kalite güvencesi:** çeviri doğrulama motoru, CPS/CPL kontrolü, renk koruma, otomatik "QA rescue"
- **Sözlük & terim:** fandom/wiki sözlükleri, diziye özel terim tabanları, deyim tarayıcı
- **Çok katmanlı AI:** hStream/Gemini uyumlu, anahtar rotasyonu, 429/5xx dayanıklılık
- **Raporlama:** her çeviri için HTML raporu (retry, kalite bayrakları, QA özeti)

## 🇬🇧 Features

- **Automatic translation:** batch-translates .ass/.srt/.vtt files (byte-based batches, dedup, cache)
- **ASS awareness:** preserves formatting tags (`{\i1}` etc.), skips drawing/karaoke/sign/JP lines
- **Quality assurance:** translation verifier, CPS/CPL checks, color preservation, automatic "QA rescue"
- **Glossary & terms:** fandom/wiki glossaries, per-series term bases, idiom scanner
- **Multi-layer AI:** hStream/Gemini-compatible, key rotation, 429/5xx resilience
- **Reporting:** HTML report per run (retries, quality flags, QA summary)

## 🚀 Hızlı Başlangıç / Quick Start

```bat
:: 🇹🇷 Windows — paneli başlat
BASLAT_PANEL.bat

:: 🇹🇷 Bağımlılıklar
pip install -r requirements_full.txt
```

```bash
# 🇬🇧 Run the test suite (offline, no API keys needed)
pip install -r requirements-test.txt
python -m pytest tests/ -q
```

> 🇹🇷 **Golden test:** `tests/golden/` klasöründeki testler mevcut davranışını **kilitler**.
> Bir değişiklikten önce yeşil olmalıdır; sarıya dönerse davranış değişti demektir — kasıtlı mı, değilse geri al.
>
> 🇬🇧 **Golden test:** tests in `tests/golden/` **lock the current behavior**. They must be green
> before any change; turning yellow means behavior changed — intentional? If not, revert.

## 📁 Depo Düzeni / Repo Layout

| Yol / Path | Ne / What |
|---|---|
| `BASLAT_PANEL.bat` → `Sadece Çeviri/ng_app.py` | 🇹🇷 Asıl başlatıcı → açılır panel penceresi / main launcher → panel window |
| `Sadece Çeviri/` | 🇹🇷 Panel arayüzü (NiceGUI sayfaları) / panel UI |
| `processor/` | 🇹🇷 Ana çeviri pipeline'ı / main translation pipeline |
| `translator_pkg/` | 🇹🇷 AI çeviri motoru + anahtar yönetimi / AI engine + key manager |
| `ass_*.py`, `tag_library/` | 🇹🇷 ASS etiket zekâsı / ASS tag intelligence |
| `glossary/`, `termbase/`, `offline_db/`, `media_id/` | 🇹🇷 Sözlük/terim/veri katmanları / glossary, terms, data layers |
| `tests/` | 🇹🇷 Golden testler + paket sözleşmesi / golden + packaging tests |
| `NEXUS_HANDOFF/` | 🇹🇷 Göç notları / migration notes |

## 🤝 Katkı / Contributing

Hata bildirimi, çeviri ve kod katkısı bekleniyor! Başlamak için
[CONTRIBUTING.md](CONTRIBUTING.md)'a bakın. İyi ilk görevler için
`good first issue` etiketini filtreleyin.

Contributions welcome — bug reports, translations and code. See [CONTRIBUTING.md](CONTRIBUTING.md).
Look for the `good first issue` label to get started.

## 🔐 Güvenlik / Security

Gerçek API anahtarları asla bu repoya eklenmez. Bildirim için [SECURITY.md](SECURITY.md).

Real API keys must never be committed. See [SECURITY.md](SECURITY.md).

## 📄 Lisans / License

[GPL-3.0](LICENSE) © BlackDamage-Plugin
