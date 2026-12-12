# W12 Kitsunekko source group 48: code/text extraction (v1)

**Scope:** four listed archives, 2,072 members total. All source hashes and byte counts matched the source index and V11 manifest, with no duplicates or missing hashes; the four archives collectively cover all 2,072 source-index rows exactly once. Automated partitions completed for all 2,072 members, with zero missing manifest hashes and `manifest_complete` scan coverage per archive.

**Important verification exception:** the independent encoding/line-count check fails for one member in archive 3. V11 declares UTF-16 and one line, but the byte stream begins with a UTF-8 BOM that does not decode as UTF-8. The scanner's conservative fallback detects CP1254 and 744 physical lines. It records `invalid_bom_fallback` and `unknown(encoding_conflict:ass_ssa)`, keeps the content unclassified (not translatable), and does not apply the ASS parser. Thus archive 3's hashes are all present, but one member's encoding/line-count evidence conflicts; do not treat group 48 as fully verified or claim that member was correctly classified. The verifier result for archive 3 is `fail` (one encoding mismatch and one line-count mismatch); archives 1, 2 and 4 pass.

| Archive | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows | Source verifier |
|---|---|---|---:|---|---|---:|---|
| 1 | `1G4T7u7Wvq1HG0s-046pRlSqp9rk8N4Cs` | `9d8b24d28249cf939722acb1984b5a75f631cc361cbabc17e6743b1772c19782` | 391 / 391 | 285 ASS/SSA, 85 SRT, 20 SAMI, 1 unknown `.srt` | 390 UTF-8 with BOM, 1 UTF-16 | 63 | pass |
| 2 | `1CjgQhjkd0ZR-RN1ZCQ1UZGyQcrNg2AmV` | `189c3de241ac47fea82294c49597443e74005eb1d500a6fb4d4ca72f3e45414c` | 537 / 537 | 429 ASS/SSA, 104 SRT, 4 unknown `.srt` | 528 UTF-8 with BOM, 5 CP1254, 4 UTF-16 | 62 | pass |
| 3 | `18EnXsJZwA_Hr0WMa3NvCVIw2srFCGhzw` | `34f9af84b35245be430f14a75bf2672ebd84d29786cad36a4a439b64d5b80c4e` | 550 / 550 | 460 ASS/SSA, 89 SRT, 1 encoding-conflict/unknown | 548 UTF-8 with BOM, 2 CP1254 fallback results | 69 | **fail: one encoding and line-count conflict** |
| 4 | `116nPiy81pU0Oh1kYLLIO4USc5r2jHLOn` | `0213c8520182d7d49307be85e70cf0bd0c8ce4d93395bb6002360bbb3aaabe8d` | 594 / 594 | 481 ASS/SSA, 113 SRT | 594 UTF-8 with BOM | 61 | pass |

Character counts are decoded offsets, not a translation-quality assessment. The one conflict in archive 3 is fully excluded from translatable text; its fallback partition contains 79,607 unclassified characters, 1,736 candidate-code characters and 1,488 separator characters. Other candidate syntax remains quarantined. Examples include unknown ASS tags, unbalanced braces and unknown markup; counts are not validation and do not create runtime rules.

Per-archive manifests, sanitized verifier results, inventories and compressed spans are in ignored local `google_drive/NEXUS_48_*` artifacts. No raw dialogue or subtitle member filenames are included here. This automated extraction does not satisfy the broader reviewer-led line-by-line task or establish that Drive contains no other files.
