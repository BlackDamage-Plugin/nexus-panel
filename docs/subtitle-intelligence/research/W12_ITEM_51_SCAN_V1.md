# W12 source group 51: code/text extraction (v1)

**Scope:** two archives, 1,400 members. Source verifiers matched all 700/700 members in each archive against the source index and V11 checked manifest; no missing hashes, byte mismatches, encoding mismatches or line-count mismatches. Each scanner processed 700/700 with complete partitions and `manifest_complete` coverage. This does not prove exhaustive Drive coverage or complete human review.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Jimaku | `13HWwZ590XemYNSgM1xQtpdYqsUtLnDXM` | `07838cb059fe19ea63cc68cc93415b4b108015f5306ca676a691e16e6bae3cb1` | 700 / 700 | 356 ASS/SSA, 343 SRT, 1 encoding-conflict/unknown | 699 UTF-8 with BOM, 1 Latin-1 fallback | 58 |
| Movie subtitles | `1CVZgQ5FnoOkqOAH2oiiot_Xsq25RWL9S` | `53332c2bc1425fc1b58f0b0f92ac022dffe6a2bf5181cd49318e473c25ca44a0` | 700 / 700 | 594 SRT, 106 unknown `.srt` | 413 UTF-8 with BOM, 179 CP1254, 106 UTF-16, 2 Latin-1 | 4 |

The Jimaku archive has one invalid-BOM fallback. The source hash/line evidence matches, but the scanner flags `unknown(encoding_conflict:ass_ssa)` and keeps all ordinary content unclassified rather than using the ASS parser or exposing translatable text. Its encoding/conflict status remains unresolved. The 106 unknown `.srt` items in the second archive also remain unknown.

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Jimaku | 28,961,258 | 5,448,922 | 1,899,808 | 41,019 | 115,404 | 1,672,117 |
| Movie subtitles | 21,915,394 | 21,642,949 | 5 | 369 | 4,148,416 | 5,801,951 |

Candidate syntax remains quarantined. Jimaku candidates include one unbalanced ASS brace, one unknown ASS escape and two unknown ASS tags; movie subtitles have 22 unclosed SRT markup candidates. Manifests, sanitized verifier JSON, compressed spans and inventories are in ignored local `google_drive/NEXUS_51_*` artifacts. This note omits subtitle dialogue and member filenames.
