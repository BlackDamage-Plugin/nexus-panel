# Source folder 10: TVSubtitles scan (v1)

Folder `10_tvsubtitles` (Drive ID `1KREs0AjmPWR46lA9TRyVSxEkm7QNOFsP`) has
two archives. Their source IDs, archive SHA-256 values, and reconciled members
are recorded in `google_drive/NEXUS_TVSUBTITLES_10_SOURCE_MANIFEST_V1.jsonl`.

All 210 unique subtitle members matched the source index and V11
`CHECKED_LINE_BY_LINE` manifest; there were no duplicates, missing hashes, or
mismatches.

Scanner v4 privacy-default outputs:

- `google_drive/NEXUS_TVSUBTITLES_10_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_TVSUBTITLES_10_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`; all 210 partitions are complete. Formats: 199
SRT, 10 unknown `.srt`, and one MicroDVD. Encodings: UTF-8 with BOM 177, CP1254
23, UTF-16 10. The ten format-unknown files remain unknown. Seven normalized
code-family rows were identified. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 278,775 | 4,342,271 |
| `translatable_text` | 199,050 | 4,330,536 |
| `visible_text_special` | 0 | 0 |
| `candidate_code` | 155 | 1,083 |
| `unclassified_text` | 481 | 282,284 |
| `document_separator` | 601,525 | 1,167,511 |

The 155 code-shaped candidates comprise 154 unknown-markup spans and one
unclosed-markup candidate. All are quarantined and remain review-only. This
scan covers folder 10 only, not the complete Drive corpus.
