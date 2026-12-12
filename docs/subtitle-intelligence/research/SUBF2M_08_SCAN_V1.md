# Source folder 08: SubF2M scan (v1)

Folder `08_subf2m` (Drive ID `1j7ZKkwZsitayz09bI2ANKoHxv5hwWP5o`) contains
two archives. Exact archive hashes, Drive IDs, and per-member reconciliation
are recorded in `google_drive/NEXUS_SUBF2M_08_SOURCE_MANIFEST_V1.jsonl`.

All 210 unique members matched the source index and V11
`CHECKED_LINE_BY_LINE` manifest. No duplicates, missing hashes, or mismatches
were found.

Scanner v4 privacy-default outputs:

- `google_drive/NEXUS_SUBF2M_08_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_SUBF2M_08_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`, with all 210 partitions complete. Formats:
189 SRT, 10 ASS/SSA, five SAMI, two unknown `.srt`, two MicroDVD, one unknown
`.sub`, and one WebVTT. Encodings: UTF-8 with BOM 180, CP1254 27, UTF-16 3.
Unknown extensions/formats remain unclassified rather than inferred from names.
There are 50 normalized code-family rows. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 570,603 | 8,973,088 |
| `translatable_text` | 317,178 | 7,244,465 |
| `visible_text_special` | 2,138 | 561,584 |
| `candidate_code` | 3,842 | 35,310 |
| `unclassified_text` | 12,220 | 222,463 |
| `document_separator` | 963,728 | 1,836,298 |

The candidate set consists of 3,818 unknown-markup spans in SAMI, 20
unknown-markup spans in SRT, and four unknown MicroDVD-control spans. All remain
quarantined and are not automatic translation rules. Given the volume in SAMI,
review candidates through sanitized evidence and fixtures rather than promoting
by frequency. Folder 08 only is covered; this is not a corpus-wide result.
