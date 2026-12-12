# Source folder 09: SubtitleCat scan (v1)

Folder `09_subtitlecat` (Drive ID `11BGaY79zoaOjcTow5AOSA1mqtRxvffEJ`) has
two archives. The source manifest records their Drive IDs and SHA-256 values:
`google_drive/NEXUS_SUBTITLECAT_09_SOURCE_MANIFEST_V1.jsonl`.

All 210 unique subtitle members matched the source index and V11
`CHECKED_LINE_BY_LINE` manifest. No duplicates, missing hashes, or mismatches
were found.

Scanner v4 privacy-default outputs:

- `google_drive/NEXUS_SUBTITLECAT_09_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_SUBTITLECAT_09_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`, and every one of 210 partitions is complete.
All files were SRT and UTF-8 with BOM. Five normalized code-family rows were
found. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 452,107 | 6,987,576 |
| `translatable_text` | 308,455 | 6,977,426 |
| `visible_text_special` | 0 | 0 |
| `candidate_code` | 59 | 1,231 |
| `unclassified_text` | 73 | 1,499 |
| `document_separator` | 952,698 | 1,666,425 |

The 59 code-shaped candidates comprise 31 unknown-markup and 28 unclosed-markup
spans. These stay review-only, not auto-translation rules. No raw subtitle
content or archive member names are copied into this note. This is folder 09
only, not a full corpus claim.
