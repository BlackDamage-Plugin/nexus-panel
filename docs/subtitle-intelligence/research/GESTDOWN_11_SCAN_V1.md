# Source folder 11: Gestdown scan (v1)

Folder `11_gestdown` (Drive ID `1BMUOeFP8DxxVkAl-Dzqe3CJejFcjJe0n`) has two
archives. Exact IDs, archive SHA-256 values, and member-level source matching
are recorded in `google_drive/NEXUS_GESTDOWN_11_SOURCE_MANIFEST_V1.jsonl`.

All 210 unique members matched the source index and V11
`CHECKED_LINE_BY_LINE` manifest; there were no duplicates, missing hashes, or
mismatches.

Scanner v4 privacy-default outputs:

- `google_drive/NEXUS_GESTDOWN_11_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_GESTDOWN_11_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`; all 210 partitions are complete. Formats:
208 SRT and two unknown `.srt`. Encodings: UTF-8 with BOM 201, CP1254 7,
UTF-16 2. Four normalized code-family rows were found. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 295,182 | 4,561,556 |
| `translatable_text` | 200,253 | 4,386,155 |
| `visible_text_special` | 0 | 0 |
| `candidate_code` | 1 | 11 |
| `unclassified_text` | 2 | 58,595 |
| `document_separator` | 623,659 | 1,247,315 |

The single code-shaped candidate is an unclosed-markup candidate and remains
review-only. Two `.srt` files remain format-unknown. This covers folder 11 only,
not the full Drive corpus.
