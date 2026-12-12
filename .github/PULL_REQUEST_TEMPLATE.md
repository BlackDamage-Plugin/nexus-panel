## Değişiklik / What changed

<!-- Kısa açıklama / Short description -->

## Neden / Why

<!-- Hangi problemi çözüyor / What problem does this solve -->

## Test / Testing

- [ ] `python -m pytest tests/ -q` **yeşil** / **green**
- [ ] `python tools/validate_subtitle_research_records.py` **yeşil** / **green**
- [ ] Davranış değiştiyse `tests/golden/expected/` güncellendi ve gerekçelendirildi
      / Behavior changed: `tests/golden/expected/` updated and justified above

## Research linkage (subtitle syntax / format changes only)

- Research issue: `#____` / N/A
- Record ID(s): `NXS-R-...` / N/A
- Source version, date, and license status cited: yes / N/A
- Synthetic positive, negative, malformed, and false-positive cases: yes / N/A
- If runtime behavior changes: corpus regression, provider-spy boundary, rollback, and package-data impact addressed: yes / N/A

## Kontrol listesi / Checklist

- [ ] Tek değişiklik (bu PR yalnız bir şeyi değiştiriyor) / One change only
- [ ] Gerçek API anahtarı veya kişisel veri yok / No real API keys or personal data
- [ ] Yeni özellik varsayılan kapalı / New feature ships off by default
