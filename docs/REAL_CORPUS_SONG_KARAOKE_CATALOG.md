# NEXUS Real-Corpus OP / ED / Insert / Karaoke Catalog (2,500 Real ASS Files, 1,244,779 Song Lines)

Empirical ground-truth mined from `D:\py kodlar\NEXUS_Subtitle_RealCorpus_2026-12-11` (2,500 sampled `.ass`/`.ssa` files; 1,340 contained song/karaoke lines; **1,244,779 total song lines**).

## 1. Compact & Real Fansub Song Style Patterns (CRITICAL!)
Real fansubs do **NOT** just use `"OP"` or `"ED"`. Both Arena #1 (`song_classifier.py`) and Arena #2 (`song_translation_engine.py`) MUST handle these real-world style families:

### A. Translatable English / Target-Language Song Styles (`is_translatable=True`)
- Compact English codes: `OP-E` (88,294), `ED-E` (14,695), `OPE` (6,444), `INS1-E` (6,516), `INS2-E` (7,520), `edeng` (912), `optran` (484), `OPED_Translation` (671)
- Prefixed/suffixed English styles: `Mahoiku OP - En` (44,736), `Asterisk-OP-Eng` (8,496), `song 03 eng` (9,382), `song eng` (9,109), `Owari - OP01 English` (5,924), `OP Eng Karaoke` (5,800), `rocks OPe - black` (1,788), `rocks OPe - white` (384)
- Directional / generic song styles (when visible text is English): `OP`, `ED` (6,258), `OPup` (271), `OPdown` (271), `EDdown` (261), `OpCima` (2,136), `Valkyrie ED`, `Valkyrie OP2`, `Konosuba-OP`, `Asterisk-ED`, `AOT S4__OP8`, `Signs - ED`, `Karaoke`

### B. Non-Translatable Romaji / Japanese / Chinese Song Styles (`is_translatable=False`, NEVER touch!)
- Compact Romaji codes: `OP-R` (137,483), `ED-R` (37,608), `OPR` (18,450), `EDR` (4,043), `INS1-R` (7,716), `INS2-R` (7,188), `rocks OPr - black` (5,068), `rocks OPr - white` (836)
- Explicit Romaji / Kanji / JP / CN styles: `OP Romaji` (113,442), `ED Romaji` (85,115), `Mahoiku OP - Rom` (60,384), `OP - Romaji` (27,935), `OP-romaji` (16,894), `OP_JP` (16,315), `Asterisk-OP-Rom` (14,616), `edjp` (13,681), `edcn` (13,635), `romaji ed` (13,320), `OP - Kanji` (11,434), `song 03 chs` (9,119), `OP_CN` (8,040), `OPJP` (6,246), `Lyrics Romaji` (5,940), `OPCN` / `OPCN_1` / `EDCN` / `EDCN_2`

### C. Confirmed False-Positive Style Traps (NEVER classify as Song!)
These real styles contain `op` or `ed` substrings and MUST NOT be treated as songs:
- `Reed sign` (56,525 — contains `ed`)
- `Credits` (6,254 — contains `ed`)
- `schedule` (2,762 — contains `ed`)
- `Main - Copy` (1,105 — contains `op`)
- `Default - Copy` (293 — contains `op`)
- `Sign - KGRedHands` (536 — contains `ed`)
- `Option`, `Top`, `Stop`, `Edited`, `Speed`, `Overlay`, `Red`, `Bed`

## 2. Real Song `Effect` & `Actor/Name` Field Markers
- **Effect field:** `fx` (773,985), `Effector [fx]` (23,861), `karaoke` / `Karaoke` (716), `!Effect` (87), `gradient @c88 1..13`
- **Actor/Name field:** `fx-LRC-ED` (1,764), `eng` (2,300), `rom` (2,260), `R` (2,126), `hi-light` (14,891), `lead-in` (5,890), `clipin` (1,424), `clipout` (1,344), `eff1`/`eff2`/`eff3`, `bubbles`, `shape`
  - **CRITICAL:** When `Actor` is `rom` or `R` on a song style, treat as Romaji (skip); when `Actor` is `eng`, treat as English translatable!

## 3. Real Song ASS Tag Fingerprints (1,244,779 Lines)
| Tag Family | Real Occurrences | Required Handling |
|---|---|---|
| Animation `\t()` / `\move()` / `\fad()` / `\fade()` / `\org()` | **1,092,960** | Preserve verbatim via `protect_inline().rebuild()` + DEDUP across identical frames |
| Vector Drawing `\p1`..`\p9` | **370,496** | **ALWAYS SKIP** (0 tokens, pure graphics/shapes!) |
| Per-Character Gradient `\c&H...&` / `\frz` | **69,171** | Detect & re-interpolate across Turkish chars via `ass_gradient_interpolator` |
| Karaoke Timing `\k` / `\kf` / `\ko` / `\K` / `\kt` | **11,163** | Redistribute exact centisecond total onto Turkish words via `ass_karaoke_retimer` |
| Vector Clip Masks `\clip(m ...)` / `\iclip(m ...)` | **8,242** | Preserve verbatim via `protect_inline().rebuild()` + DEDUP all layers (e.g. 269 layers = 1 API call!) |
| Music Symbols `♪` / `♬` | **5,928** | Strip/preserve cleanly; if text is English, translate! |
