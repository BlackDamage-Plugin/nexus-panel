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

## 🇹🇷 Altyazı Kod Kayıt Sistemi / 🇬🇧 Subtitle Syntax Registry

- Yeni genel format/kod araştırması önce [Subtitle Research Intake issue formu](.github/ISSUE_TEMPLATE/subtitle-research-intake.yml) ile gelir. Ayrıntılı kanıt, karşı-örnek, privacy ve issue→PR→release akışı [`docs/subtitle-intelligence/research/PROTOCOL.md`](docs/subtitle-intelligence/research/PROTOCOL.md) içindedir. Araştırma issue'su tek başına runtime kuralı değildir.
- Kabul edilmiş, temizlenmiş research JSON kayıtlarını `docs/subtitle-intelligence/research/records/` içine ekleyin; `python tools/validate_subtitle_research_records.py` ile stdlib validator'dan geçirin. Yeni parser/skip/translate behavior yine ayrı code PR, synthetic regression ve review gerektirir.
- Ortak, çalıştırılabilir olmayan kayıt `data/subtitle_syntax_registry.json` içindedir. Yeni kayıt yalnızca desteklenen formatı, dar kapsamlı bir belirteci ve regresyon testini içerir; uzaktan Python/regex çalıştırılmaz.
- Uygulamadaki **Altyazı Kodları** sayfasından kullanıcılar yalnızca bu bilgisayarda geçerli özel belirteç ekleyebilir ve altyazı satırı içermeyen bir öneri JSON'u dışa aktarabilir. Dışa aktarılan belirteç adları özel bilgi içerebilir; paylaşmadan önce inceleyin.
- Katkı için Subtitle Syntax Registry issue şablonunu kullanın. Tam cue, altyazı metni, dosya yolu, seri adı, hesap bilgisi veya API anahtarı göndermeyin. Öneriler test edilip incelenmeden ortak manifestoya alınmaz.
- Bakımcı, kabul edilen her değişiklikte `registry_version` değerini artırmalı ve koruma/round-trip testlerini çalıştırmalıdır. Uygulama ortak kaydı yalnızca kullanıcı arayüzünden isteğe bağlı olarak denetler; gözlemleri veya yerel altyazı verisini GitHub'a otomatik yüklemez.

## 🇬🇧 Subtitle Syntax Registry

- The shared, non-executable manifest lives in `data/subtitle_syntax_registry.json`. Entries are limited to supported dialects and bounded markers; remote Python/regex rules are never executed.
- The **Subtitle Syntax** page lets users add a marker on this machine and export a proposal JSON without subtitle lines. Marker names may still be proprietary; review the export before sharing.
- Use the Subtitle Syntax Registry issue template. Do not submit full cues, subtitle dialogue, file paths, series titles, account data, or API keys. Proposals are tested and reviewed before entering the shared manifest.
- Maintainers must increment `registry_version` for accepted changes and run protection/round-trip tests. The application checks GitHub only when a user requests it; it never automatically uploads observations or local subtitle data.

## 🇹🇷 Çeviri Katkısı / 🇬🇧 Translation Contributions

- Prompt/çeviri kalitesi için `prompt_template.json` içindeki few-shot örneklerini geliştirebilirsiniz.
- Sözlük katkıları: `glossary/` ve `termbase/` JSON şemalarına uyun.

---

Sorular için [Discussions](../../discussions) veya issue açın. Katkıcılara README'de yer verilir!
