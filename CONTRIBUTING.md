# Katkı Rehberi / Contributing Guide

Teşekkürler ilgin için! Bu rehber, katkının **hızlı ve güvenli** olmasını sağlar.

Thanks for your interest! This guide keeps contributions **fast and safe**.

---

## 🇹🇷 Hızlı Başlangıç

1. **Fork** + klonla: `git clone https://github.com/<senin-kullanıcın>/nexus-panel.git`
2. Ortamı hazırla:
   ```bash
   pip install -r requirements-test.txt   # test için yeterli
   pip install -r requirements_full.txt   # tam uygulama için
   ```
3. **Golden testler yeşil değilse hiçbir şey gönderme:**
   ```bash
   python -m pytest tests/ -q
   ```
4. Değişikliğini yap → testi tekrar çalıştır → commit → PR aç.

## 🇬🇧 Quick Start

1. **Fork** + clone.
2. `pip install -r requirements-test.txt`
3. **Never open a PR while golden tests are red:**
   `python -m pytest tests/ -q`
4. Make your change → rerun tests → commit → open a PR.

---

## 🇹🇷 Altın Kurallar / 🇬🇧 Golden Rules

| 🇹🇷 | 🇬🇧 |
|---|---|
| Bir PR = bir değişiklik (≤ ~300 satır tercih edilir) | One PR = one change (keep it ≤ ~300 lines) |
| Davranış değişiyorsa `tests/golden/expected/` kaydını **kasıtlı** güncelle ve PR'da açıkla | If behavior changes, update `tests/golden/expected/` **intentionally** and explain in the PR |
| Yeni özellik varsayılan **kapalı** gelir (feature flag) | New features ship **off by default** (feature flag) |
| Gerçek API anahtarı / kişisel veri asla commit edilmez | Never commit real API keys or personal data |
| Kod stili: mevcut dosyaların stiline uy | Match the style of the file you edit |

## 🇹🇷 Hata Bildirimi / 🇬🇧 Bug Reports

[Şablonu kullanın](../../issues/new/choose) — ne zaman, hangi dosya, beklenen/gerçek sonuç.
Mümkünse küçük bir altyazı parçası ekleyin (kişisel veriyi temizleyin).

Use the [issue templates](../../issues/new/choose) — when, which file, expected vs actual.
Attach a small subtitle snippet if possible (scrub personal data).

## 🇹🇷 Kod Katkısı / 🇬🇧 Code Contributions

1. `good first issue` etiketli görevlerle başlayın.
2. Branch: `fix/<kısa-açıklama>` veya `feat/<kısa-açıklama>`.
3. Commit mesajı açık: `fix: cp1254 encoding fallback for Turkish subtitle files`
4. PR şablonunu doldurun; golden test çıktısını ekleyin.
5. İnceleme (review) 48 saat içinde yanıtlanır.

## 🇹🇷 Çeviri Katkısı / 🇬🇧 Translation Contributions

- Prompt/çeviri kalitesi için `prompt_template.json` içindeki few-shot örneklerini geliştirebilirsiniz.
- Sözlük katkıları: `glossary/` ve `termbase/` JSON şemalarına uyun.

---

Sorular için [Discussions](../../discussions) veya issue açın. Katkıcılara README'de yer verilir!
