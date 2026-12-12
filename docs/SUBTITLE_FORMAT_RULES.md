# NEXUS Subtitle Format & Code Rules (Corpus-Grounded)

**Date:** 2026-12-12  
**Status:** working reference / implementation rules (v3)  
**Source corpus:** Google Drive `Kontrol` folder (`1xSpXwg85xk5G2F4EgVSV00Y4q9tkBzqx`) → `NEXUS_Subtitle_RealCorpus_2026-12-11` (21 source folders, 30+ zip archives) and its `NEXUS_TAG_CODE_DISCOVERY_REPORT.txt` (4,234 unique subtitle files scanned); **v3 adds the v11 audit totals: 48,492 unique files / 106,916 signatures / 269,838,358 occurrences (100% of the user's 48,078-file manifest + 414 fixtures), covering waves 13–15 and the retro `.stl`/`.ytt`/`.scc` fixes.**  
**Local codebase anchors:** `subtitle_safety.py`, `subtitle_document.py`, `ass_tags_database.py`, `ass_content_classifier.py`, `ass_line_filter.py`, `ass_lossless_writer.py`, `processor/pipeline/main.py`.

This document defines how NEXUS must treat subtitle file content so that **only human-readable translatable text** reaches an AI/model, while **timing, layout, styling, control, drawing, karaoke, metadata, and unknown syntax** is preserved or fail-closed.

## 0. Non-Negotiable Invariants

1. **Never send a raw subtitle file to a model.** Parse into structured records first.
2. **Never send timing/position/style/control syntax to a model.** This includes timestamps, cue settings, ASS override blocks, HTML/VTT tags, coordinates, colors, alpha, paths, karaoke durations, style/header lines, and unknown control tokens.
3. **Translate only verified text payload.** For each cue/event, split into `OPAQUE` (control) and `TEXT` (human text) spans. Only `TEXT` spans may be translated.
4. **Fail closed.** If a cue/line is malformed, ambiguous, or contains timed/drawing/unknown control that cannot be safely isolated, keep the original cue/line unchanged and record a reason. Do not guess.
5. **Restore by source spans, not by model output.** Rebuild the original line/cue by replacing only the original text spans with validated translations. Never trust model-produced tags/placeholders/timestamps.
6. **Validate after rebuild.** Opaque/control span sequence must be identical (except explicitly allowed safe separators such as intentional `\N` handling where policy allows). Timing/count/order/encoding/newline/BOM must remain valid.
7. **Do not mutate non-target content.** Comments, metadata blocks, styles, headers, regions, NOTES, drawing commands, vector paths, karaoke timing, effect fields, and binary/unsupported formats remain untouched.
8. **Unknown does not mean translatable.** Unknown tag/token/markup inside a control context is `OPAQUE_PRESERVE` or `SKIP_CUE`; never strip, never “clean up”, never translate.

## 1. Corpus Evidence (Real-World)

### 1.1 Formats observed (4,234 unique files)
- `.srt` = 3,176 (dominant)
- `.ass` = 823
- `.vtt` = 101
- `.ssa` = 37
- `.sub` = 30 (mixed dialects; extension is not reliable)
- `.ttml` = 29
- `.smi` = 16
- `.scc` = 8
- `.sbv` = 7
- `.lrc` = 5
- `.dfxp` = 2

Encodings: utf-8=2,358, utf-8-bom=1,495, legacy_8bit_cp1254/1252=381.  
Line endings: CRLF=3,204, LF=1,030. BOM=1,495.  
SDH files: 2,032. Speaker-labeled files: 314.  
ASS comment lines in files: 252. Vector drawing blocks (`\p1+`): 185,320.

### 1.2 ASS/SSA override tags observed (frequency order, key samples)
Top real tags (count): `\fs` 762,366; `\pos` 416,908; `\an` 405,384; `\blur` 305,532; `\t` 299,681; `\bord` 289,356; `\c` 224,075; `\fad` 207,730; `\p` 203,967; `\1c` 178,878; `\clip` 129,908; `\shad` 124,640; `\3c` 112,583; `\move` 87,775; `\1a` 86,021; `\frz` 76,293; `\fn` 72,562; `\be` 69,913; `\alpha` 66,790; `\fry` 48,622; `\3a` 43,216; `\frx` 42,575; `\k` 37,315; `\org` 28,337; `\b` 27,949; `\fax` 14,825; `\4c` 13,691; `\i` 12,123; `\fr` 5,800; `\4a` 3,515; `\fay` 2,734; `\2c` 1,852; `\r` 1,805; `\iclip` 1,791; `\q` 1,169; `\K` 1,040; `\a` 378; `\xshad` 296; `\yshad` 152; `\2a` 149; `\u` 125; `\ybord` 101; `\s` 30; `\xbord` 7; `\fe` 4.

Also observed as rare/abnormal tokens (must be treated as unknown/malformed candidates, not normal tags): numeric-like `\24`, `\39`, `\42` etc. inside some files; `\1img` (Aegisub extension); `\1vc` (Aegisub extension); `\H00FF0000`/color-like malformed forms; accidental text concatenations such as `\Nbeslenme`, `\NBeautiful`, `\NIt`, `\Nbut` (escape + adjacent word, not a tag name); `\Yes`/`\note`/`\Defeat`/`\or` (comment-like/unknown).

### 1.3 ASS escapes / controls
- `\N` = 92,941 (hard line break; semantic separator)
- `\h` = 8,046 (hard/non-breaking space; preserve)
- `\n` = 666 (soft line break; preserve)

### 1.4 HTML/VTT/SAMI/XML angle-bracket tags observed

**v3 normalization:** `angle_tag` signatures are stored template-normalized in the catalog: tag name (the rule family key) is kept; quoted attribute values collapse to `"_"`; numbers collapse to `N`; hex colors collapse to `#RRGGBB`; timestamp-like tags collapse to `<hh:mm:ss.mmm>` / `<mm:ss.xx>`. Rules resolve by tag **name** (e.g. all `<font ...>` variants share one rule). Per-occurrence raw strings are not stored.
Common: `<i>`, `</i>`, `<b>`, `</b>`, `<br>`, `<br/>`, `<font ...>`, `</font>`, `<u>`, `</u>`, `<c.*>`, `</c>`, `<v ...>`, `</v>`, `<ruby>`, `<rt>`, `</rt>`, `<sync ...>`, `<p ...>`, `<body>`, `<sami>`, `<head>`, `<style>`. Rare/garbled/non-standard tags also exist in corpus; unknown tags must not be translated/stripped.

### 1.5 MicroDVD / SubViewer / SRT-coordinate / VTT-setting tags observed
- MicroDVD: `{y:i}` 172; rare `{Y:...}` 2, `{C:...}` 2, `{c:...}` 1, `{f:...}` 1, `{s:...}` 1.
- SubViewer: `[br]` 911; `[colf]` 3; `[style]` 3; `[size]` 3; `[font]` 3.
- SRT coordinates: `X1/X2/Y1/Y2` 5,655 each (legacy coordinate notation on time line).
- VTT cue settings: `align` 12,633; `position` 12,593; `size` 902; `line` 896; `region` 24.

### 1.6 Unicode/control/music observed
- Directional/zero-width/control: U+202B 16,492; U+202C 14,975; U+202A 11,316; U+200E 8,646; U+200F 2,177; U+200D 2,119; U+FEFF 222; U+200B 186; U+200C 2.
- Music symbols: `♪` 52,457; `♬` 2,638; `♫` 619; `♩` 108.
These are not ASS tags. Do not delete blindly; classify by content policy.

### 1.7 Known anomaly classes (must be handled)
- **Escape+text concatenation:** `\Nbeslenme`, `\NBeautiful`, `\NIt`, `\Nbut` show line-break escapes adjacent to text. Preserve escape token and keep adjacent text as translatable text.
- **Unknown/comment-like backslash tokens:** `\Yes`, `\note`, `\Defeat`, `\or` appear rarely. Treat as unknown control when inside an ASS override block; preserve/fail-closed.
- **Numeric-like malformed tags:** `\24`, `\39`, etc. are not standard ASS tags; preserve as unknown opaque if inside block.
- **Drawing payloads:** `\p1`..`\pN` followed by vector commands (`m/l/b/s/p/c/n`) are drawing, not text.
- **Malformed entities/markup:** broken `&...;`, unclosed `<...>`, nested braces, unbalanced brackets.
- **Encoding/line-ending variance:** BOM/no-BOM, CRLF/LF, cp1254/cp1252/UTF-8.
- **Extension lies:** `.sub` may be MicroDVD, SubViewer, SRT-like, VTT-like, or binary.

## 2. Format Dispatch (by real content, not extension only)

Detect in this order:
1. **BOM/encoding probe** (UTF-8 BOM, UTF-8 strict, UTF-16 LE/BE where applicable, cp1254/cp1252/other legacy candidates with confidence).
2. **Strong content signature**:
   - WebVTT: first meaningful line is `WEBVTT`.
   - ASS/SSA: `[Script Info]`, `[V4+ Styles]`, `[V4 Styles+]`, `[Events]`, `Dialogue:`, or `Comment:` markers.
   - SAMI: `<SAMI>`, `<BODY>`, `<SYNC>`.
   - TTML/DFXP/XML: XML root with TTML/DFXP namespace/elements (`<tt ...>`).
   - MicroDVD: `{start}{end}` frame lines (optional first numeric FPS line).
   - SubViewer 2: `[INFORMATION]` / `[SUBTITLE]` / `hh:mm:ss.xx,hh:mm:ss.xx` blocks.
   - SRT: `HH:MM:SS,mmm --> HH:MM:SS,mmm` (comma millis) cue blocks, optional numeric index.
3. **Extension as hint only.** If extension conflicts with signature, route by signature.
   - `.stl`: if `len >= 1040` and byte 1024 area carries TTI blocks (`01 <seq> 00 ff` marker stride / `(len-1024) % 128 == 0` with GSI `DFC` at bytes 3:11 containing `STL`) → **EBU STL binary** (§3.10). Else if text matches `HH:MM:SS:FF , HH:MM:SS:FF ,` → **stl_text** (§3.11). Else fail closed.
   - `.ytt` / `<timedtext>` → YTT/IMSC XML (TTML-family rules §3.7; YTT cue `<p>` text translatable, `ws`/`region`/`style` attributes opaque).
   - `.elrc` (by name) → §3.8a.
4. **Unsupported/ambiguous binary** (e.g. VobSub `.sub`, PGS/SUP bitmaps): reject/fail-closed; never attempt text translation. The only binary text format accepted is EBU STL (§3.10), which is parsed structurally, never decoded as text.

## 3. Per-Format Rules

### 3.1 SRT (`.srt`)

**Structure (preserve exactly):**
- Optional UTF-8 BOM.
- Cue index line (decimal, usually contiguous but do not renumber).
- Time line: `HH:MM:SS,mmm --> HH:MM:SS,mmm` (hours may be >2 digits; do not rewrite).
- Optional legacy coordinates/settings on time line (X1..Y2 observed in corpus): preserve as opaque tail.
- Text lines (1..N) until blank separator.
- Blank separator line(s); preserve EOF newline behavior.

**Translatable:** cue text lines only.
**Opaque:** index, timestamps, arrow, coordinates/settings, blank separators.
**Allowed inline markup in text:** HTML-like tags (`<i>`, `<b>`, `<u>`, `<font ...>`, `<br>`, etc.) and entities.
- Tags = `OPAQUE_PRESERVE`.
- Text nodes = `TRANSLATABLE_TEXT`.
- `<br>` / `<br/>` = `SEMANTIC_SEPARATOR`.

**Content policy (not syntax):** music symbols, SDH brackets/parentheses, speaker labels may be translated/preserved per user mode; they are not control syntax.
**Reject/fail closed:** malformed time line, broken cue boundary ambiguity that shifts indices, model output containing timestamps/tags/new cue separators, incomplete/extra output count.

### 3.2 ASS/SSA (`.ass`, `.ssa`)

**Structure (preserve exactly):**
- Sections: `[Script Info]`, `[Aegisub Project Garbage]` (optional), `[V4+ Styles]` / `[V4 Styles+]`, `[Events]`, `[Fonts]`, `[Graphics]` as present.
- `Format:` lines define field order. Never assume fixed field position globally.
- `Dialogue:` and `Comment:` keep prefix and all fields except the final `Text` field untouched.
- Split event fields by declared format field count only; final `Text` may contain commas.

**Translatable:** `Dialogue` text payload segments only, after isolating controls. `Comment:` is never translated.
**Opaque:** section headers, metadata keys, style definitions, format lines, `Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect` fields, override blocks `{...}`, drawing commands, karaoke tags, vector clips.

**ASS override block rules (`{ ... }`):**
- Everything inside `{` and `}` is control unless explicitly classified otherwise; default `OPAQUE_PRESERVE`.
- Nested braces malformed -> fail closed for that line.
- Unknown `\tag` inside braces: preserve (do not remove). If malformed/unbalanced, keep original line.
- Multiple tags in one block remain in original order.
- Tag arguments (numbers, coords, colors, paths, font names, transform params) are not translatable.

**ASS tag action table (core):**

| Family | Tags/examples | Action | Notes |
|---|---|---|---|
| Line break / hard space | `\N`, `\n`, `\h` | `SEMANTIC_SEPARATOR` | Preserve token; do not convert to physical newline inside ASS event text. `\h` is NBSP/hard space. |
| Alignment/position | `\an`, `\a`, `\pos(x,y)`, `\move(x1,y1,x2,y2[,t1,t2])`, `\org(x,y)` | `OPAQUE_PRESERVE` | Never send coords. `\pos/\move` may indicate sign; isolated text may be translatable as sign text. |
| Drawing mode | `\p0`, `\p1`..`\pN` | `SKIP_CUE` / `OPAQUE_PRESERVE` | If drawing mode active (`\p>=1`) or vector path payload present, do not translate. |
| Clip/mask | `\clip(...)`, `\iclip(...)` (rect or vector) | `OPAQUE_PRESERVE` | Vector clip args are drawing paths, not text. |
| Fade/animation | `\fad`, `\fade`, `\t(...)` | `OPAQUE_PRESERVE` | `\t` can nest tags/accel/time; parse conservatively. |
| Karaoke/timing | `\k`, `\K`, `\kf`, `\ko`, `\kt` | `SPECIAL_PIPELINE` or `SKIP_CUE` | Default skip unless a dedicated karaoke-safe rebalance path is explicitly validated. Never send durations to model. |
| Font/style | `\fn`, `\fs`, `\fscx`, `\fscy`, `\fsp`, `\fe`, `\b`, `\i`, `\u`, `\s`, `\r` | `OPAQUE_PRESERVE` | Keep with text; text around them may be translated. |
| Color/alpha | `\c`, `\1c`..`\4c`, `\alpha`, `\1a`..`\4a` | `OPAQUE_PRESERVE` | Keep values exactly (`&H...&` forms included). |
| Border/shadow/blur | `\bord`, `\xbord`, `\ybord`, `\shad`, `\xshad`, `\yshad`, `\be`, `\blur` | `OPAQUE_PRESERVE` | Visual only. |
| Rotation/shear | `\frx`, `\fry`, `\frz`, `\fr`, `\fax`, `\fay` | `OPAQUE_PRESERVE` | Visual only. |
| Wrap/baseline/other | `\q`, `\pbo` | `OPAQUE_PRESERVE` | Layout/behavior control. |
| Unknown/comment/extension | unknown `\*`, vendor tags (`\1img`, `\1vc` observed as extensions), rare numeric forms | `OPAQUE_PRESERVE` or fail closed | Preserve raw; log as unknown candidate; never invent meaning. |

**Drawing/vector detection:**
- `\p[1-9]` in overrides, or text payload that is vector commands (`m n l b s p c`) / point-number sequences -> `SKIP_CUE`.
- Never send drawing coordinates/commands to model.

**Karaoke/sign special handling:**
- Karaoke (`\k*`, `\K`, `\ko`, `\kf`, `\kt`) default: preserve timing; do not AI-rewrite syllable timing.
- Signs/typesets (high `\pos/\move`, layered masks, heavy effects, shape-clips) may be `translate_sign` only when text is clearly isolated and safe; otherwise preserve.
- Per-char typeset junk (many 1-2 char fragments between override blocks) must be skipped.

**ASS file-level lines:**
- `Comment:` lines: preserve, never translate.
- `Format:` lines: preserve.
- `Style:` lines: preserve.
- `[Script Info]` / `[Aegisub Project Garbage]` / `[Fonts]` / `[Graphics]`: preserve.

### 3.3 WebVTT (`.vtt`)

**Structure (preserve exactly):**
- `WEBVTT` header and optional header text.
- `NOTE`, `STYLE`, `REGION` blocks.
- Cue identifier (optional), cue timing line with optional settings (`align`, `position`, `size`, `line`, `region`, `vertical`).
- Cue payload text.
- Blank line separators.

**Translatable:** cue payload text nodes only.
**Opaque:** header, NOTE/STYLE/REGION blocks, cue IDs, timestamps, cue settings, `<c.*>`, `<v ...>`, `<lang ...>`, `<ruby>/<rt>/<rp>`, timestamps `<00:00:00.000>` inside cue, comments.
**Rules:**
- Do not convert VTT to ASS/SRT during translation.
- Keep cue settings byte/semantic-identical.
- Validate model output does not contain `<`, `>`, timestamps, or cue separators.
- Ruby/voice/class tags: preserve structure; only translate spoken text nodes by policy.

### 3.4 SAMI (`.smi`)

**Structure:** `<SAMI><HEAD>...<STYLE>...</HEAD><BODY>...<SYNC Start=...><P ...>...</BODY></SAMI>`.
**Translatable:** caption text nodes inside `<P>`/body segments only.
**Opaque:** all tags/attributes (`SYNC Start`, `Class`, style/css, metadata), comments, HEAD/STYLE/TITLE content.
**Rules:** preserve HTML entities and tag case/shape as much as possible; do not feed STYLE/HEAD to model.

### 3.5 MicroDVD (`.sub` MicroDVD dialect)

**Signature:** `{startFrame}{endFrame}text`.
**Translatable:** text payload only.
**Opaque:** frame numbers, pipe `|` line separator, control tags like `{y:i}`, `{y:b}`, `{Y:...}`, `{c:$...}`, `{f:...}`, `{s:...}`, `{P:...}`.
**Rules:** preserve frame numbers exactly; treat `|` as `SEMANTIC_SEPARATOR`; unknown `{...}` control tokens preserve.

### 3.6 SubViewer 2 (`.sub` SubViewer dialect)

**Signature:** `[INFORMATION]`, `[SUBTITLE]`, `HH:MM:SS.xx,HH:MM:SS.xx` lines.
**Translatable:** subtitle text payload only.
**Opaque:** metadata header, `[br]` separator token, color/style markers, timing lines.
**Rules:** `[br]` is `SEMANTIC_SEPARATOR` (not literal text to translate).

### 3.7 TTML / DFXP (`.ttml`, `.dfxp`, XML timed text)

**Translatable:** text nodes inside timed content elements (`<p>`, spans as applicable) per schema.
**Opaque:** XML tags, attributes, timing (`begin`, `end`, `dur`), regions, styles, namespaces.
**Fail closed:** malformed XML or unknown namespace structure -> do not guess; preserve original.

### 3.8a Enhanced LRC (`.elrc`)

**Structure:** LRC line timestamps `[mm:ss.xx]` plus inline word/phoneme timestamps `<mm:ss.xx>`.
**Translatable:** lyric text only (policy-controlled).
**Opaque:** all `[mm:ss.xx]` line timestamps, all `<mm:ss.xx>` word timestamps, metadata tags like `[ar:] [ti:] [al:] [by:] [offset:]`.
**Rules:** never rewrite timing values; never merge/split timed words without a dedicated karaoke-safe rebuilder; fail closed.

### 3.8 SCC / SBV / LRC / MPL / TMP and other plain/broadcast formats

- **SBV:** `h:m:s.mmm,h:m:s.mmm` line + text lines + blank line. Translate text only.
- **LRC:** `[mm:ss.xx]lyrics` timestamp tags opaque (`lrc_timestamp`, action OPAQUE_PRESERVE); lyric text translatable by policy.
- **SCC (corpus-proven, 12 files):** lines are `HH:MM:SS:FF timecode + space-separated 4-hex CEA-608 pairs`.
  - `scc_timecode` → OPAQUE_PRESERVE, never modify.
  - `scc_control_pair` (first hex digit 8–f, i.e. bytes 0x80–0xFF: preambles, mid-row, PAC, commands) → OPAQUE_PRESERVE; re-emit identical pair at same position; never send to AI.
  - `scc_char_pair` (first hex digit 2–7: character data) → SPECIAL_PIPELINE_OR_SKIP; never send raw hex to AI; a dedicated SCC pipeline decodes pairs → translates decoded text → re-encodes pairs, leaving control pairs untouched; if no such pipeline, keep cue original (fail closed).
- **MPL/TMP/plain text formats:** only parse with explicit dialect parser; do not run through generic SRT/ASS path.

### 3.10 EBU STL binary (`.stl`, EBU Tech 3264 — 60 files in corpus)

**Structure (verified against spec + 60 corpus files):** 1024-byte GSI block (`CPN` 0:3, `DFC` 3:11 e.g. `STL25.01`, `DSC` 11, `CCT` 12:14, `LC` 14:16) followed by 128-byte TTI blocks: bytes 0:16 control (SN/EBN/TCI/TCO/VP/JC/CF/TF), bytes 16:128 = 112-byte text field.
**Text field byte classes:**
- `0x0D` / `0x0A` → row/line breaks (structure; split rows, translate each row span, re-join as rows).
- `0x8F` (filler) and `0x00` → padding; cataloged as `stl_control_code` runs; strip for analysis, re-emit byte-identical on rebuild.
- Other C0 (`< 0x20`) and C1 (`0x80–0x9F`) bytes → teletext/positioning/color control codes: `stl_control_code`, OPAQUE_PRESERVE; never send to AI; never translate; re-emit at same offset in the 112-byte field (re-pad with `0x8F` to full width on write-back).
- Bytes `0x20–0x7E` and high-bit text per `CCT` → translatable text payload (decode per CCT; default Latin-1/ISO6937 family as declared in GSI).
**Rules:** never decode the file as a text subtitle; never drop or reorder TTI blocks; timecodes (`TCI`/`TCO`) opaque; GSI metadata preserved verbatim; fail closed if block structure does not match the stride detection.

### 3.11 stl_text (text rendition of STL, `.stl` extension but text — 2 files in corpus)

**Structure:** optional `//` comment header + `$Var = value` config lines, then `HH:MM:SS:FF , HH:MM:SS:FF , text` cue lines; `|` separates rows inside a cue; literal `\n` may appear as an escaped line break.
**Rules:** `stl_text_timecode` (both timecodes) OPAQUE_PRESERVE; `stl_text_config` (`$Var=`) OPAQUE_PRESERVE; `stl_text_row_break` (`|`) SEMANTIC_SEPARATOR — split rows, translate each row, rejoin with `|`; cue text translatable after isolation. Never send timecodes/config/separators to AI.

### 3.9 Unknown / malformed / binary

- Unknown extension or ambiguous signature: do not auto-translate.
- Binary subtitle data: reject.
- Malformed but partially parseable: translate only safely isolated cues; keep unsafe cues original.
- Always report reason counts.

## 4. Translation Boundary (What the AI May See)

### 4.1 Allowed to send to model
- Plain dialogue text.
- Isolated sign text (after controls removed and cue classified safe).
- Isolated song/lyric text only when karaoke timing is not being rewritten by AI.
- SDH content (e.g. `[door slams]`, `(whispers)`) only according to user policy; default can be translate/preserve by mode, but never misclassify as syntax.

### 4.2 Never send to model
- Timestamps / frame numbers / cue indices / durations.
- ASS event metadata fields (`Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Actor`).
- Full ASS/SRT/VTT/SAMI blocks or raw files.
- Any `{...}` ASS override block content.
- Any `<...>` tag/attribute content (HTML/VTT/SAMI/XML).
- Coordinates, colors, alpha values, font names, paths, clip vectors, drawing commands.
- Karaoke syllable timing tags/values.
- File paths, Drive IDs, hashes, user secrets, API keys.

### 4.3 Pre-send sanitization checklist (per cue)
- [ ] Format identified with confidence.
- [ ] Cue parsed by dialect parser.
- [ ] Control spans extracted into opaque list with source order.
- [ ] Text spans contain human text (not only symbols/drawing/numbers/empty).
- [ ] No timed drawing/karaoke-unsafe payload remains in text span.
- [ ] Placeholder strategy is local-only (model never sees real syntax; or model sees no placeholders at all).
- [ ] Batch size bounded by line count and bytes.

### 4.4 Post-model validation checklist (per cue)
- [ ] Output count matches input text-span count.
- [ ] No newlines / no cue separators / no timestamps injected.
- [ ] No `<tag>`, `{override}`, `\tag`, `-->` patterns introduced when not present in source text span.
- [ ] No empty translation for non-empty source unless policy allows.
- [ ] Opaque span sequence unchanged after rebuild.
- [ ] Original line/cue structure still parses.

If any check fails: keep original source cue/line.

## 5. Content Policy (Not Syntax)

| Content | Default action | Notes |
|---|---|---|
| Normal dialogue | `TRANSLATABLE_TEXT` | Main target. |
| SDH `[sound]` / `(sound)` | `TRANSLATABLE_TEXT` or policy-controlled | Keep meaning; do not treat as code. |
| Music notes `♪ ♫ ♬ ♩` | preserve symbols + translate lyrics by policy | Symbols are content markers, not file syntax. |
| Speaker labels `NAME:` | policy-controlled | Preserve colon/label structure. |
| Forced signs / on-screen text | `TRANSLATABLE_TEXT` when safely isolated | Position/style may be sign cues. |
| Karaoke lyrics | `SPECIAL_PIPELINE` | Do not break syllable timing. |
| Drawing/shape layers | `SKIP_CUE` | Not language. |
| Watermarks/credits | usually `SKIP_CUE` by style/effect policy | Must be explicit, not guessed from language. |

## 6. Codebase Gap Checklist (for this repo)

Current strengths (already present): `subtitle_safety.py` protects ASS/SRT/VTT inline syntax; `subtitle_document.py` has lossless SRT/VTT same-format path; `ass_tags_database.py` has broad ASS tag taxonomy; `ass_content_classifier.py` has sign/drawing/karaoke/skip heuristics.

Gaps to close (prioritized):
1. **Unified format detector**: extension + signature + confidence; handle `.sub` ambiguity (MicroDVD vs SubViewer vs SRT-like vs VTT-like vs binary).
2. **SAMI/TTML/DFXP/SBV/LRC/SCC parsers with same lossless contract** (or explicit fail-closed unsupported).
3. **Encoding/BOM policy**: strict UTF-8, UTF-8 BOM, UTF-16, cp1254/cp1252 fallback with confidence; never silently mojibake.
4. **ASS line parser by Format: field map** everywhere (no fixed split assumptions).
5. **Unknown-tag telemetry**: log unknown tag names/shapes as metadata counts only (no raw subtitle text) for rule review.
6. **Per-cue transaction**: partial multi-span failure => keep whole cue original.
7. **Karaoke-safe path**: no AI rewriting of `\k` timing unless dedicated rebalance validates durations/count.
8. **SRT coordinate tail support** in parser/protector.
9. **VTT region/NOTE/STYLE block preservation tests** (already partially handled; add fixtures).
10. **Regression corpus runner**: deterministic per-file audit JSONL (hash, format, dialect, cue count, skipped reasons, opaque families, no raw text).

## 7. Minimal Test Matrix (must pass before claiming support)

- SRT: BOM, CRLF/LF, coordinates tail, multi-line cue, HTML tags, music symbols, malformed timestamp (fail closed).
- ASS: complex override blocks, `\t(...)` nested, `\pos/\move`, `\p1` drawing, karaoke, `Comment:` lines, commas in text, unknown tag inside block, malformed braces (fail closed).
- VTT: header + NOTE/STYLE/REGION + cue settings + voice/ruby tags.
- SAMI: `<SYNC>/<P>` text extraction, HEAD/STYLE preserved.
- MicroDVD: frame numbers, `|` separators, `{y:i}` style tags.
- SubViewer: `[INFORMATION]`/`[SUBTITLE]`, `[br]`, color/style fields.
- Encoding: UTF-8 BOM, cp1254 Turkish, UTF-16 subtitle.
- Safety: model output injects `<i>` / `{\\pos}` / timestamp / extra line -> original cue retained.
- E2E: E21-style animated OP/sign lines (pos/move/fad/blur/clip) remain timed/placed identically; only text changes.

## 8. Operational Rule

When a new subtitle file contains an unseen pattern:
1. classify by structure (not filename);
2. isolate known-safe text spans;
3. preserve unknown syntax;
4. record pattern signature (metadata only);
5. add fixture + rule before enabling automatic translation for that pattern.

This gives the "learning" effect safely: the tool grows by reviewed rules/tests, not by letting the model improvise on control syntax.
