# Source folder 02: SubDL scan (v1)

The next source category in the user-shared Drive folder is `02_subdl` (folder
ID `1k3cY7QgITTJuEzXr3c8wp_rfllVl6UzV`). Its single archive,
`02_subdl_50subs.zip` (Drive file ID `1LfNWrk-4WyYP_tRu9VcLIrSQvb-DR4XV`), has
SHA-256
`bef56b4a946cc90604e71a3a9f4730041378b7188bd3c66274e23f8ca597c456`.

All 50 unique members matched the SHA-256/byte-size source index and the V11
`CHECKED_LINE_BY_LINE` manifest; there were zero duplicate members, missing
hashes, or mismatches. The local subset manifest is
`google_drive/NEXUS_SUBDL_02_SOURCE_MANIFEST_V1.jsonl`.

Privacy-default schema v4 outputs:

- `google_drive/NEXUS_SUBDL_02_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_SUBDL_02_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`; all 50 offset partitions are complete. Format
counts: 40 SRT, nine ASS/SSA, and one MicroDVD `.sub`. Encoding counts: 45
UTF-8 with BOM and five CP1254. Disjoint segment counts/characters:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 107,847 | 2,087,244 |
| `translatable_text` | 65,897 | 1,441,610 |
| `visible_text_special` | 2 | 10 |
| `candidate_code` | 4 | 28 |
| `unclassified_text` | 0 | 0 |
| `document_separator` | 197,006 | 342,081 |

The four candidates are `unknown_microdvd_control` spans from the single `.sub`
file. They remain quarantined; no observation was promoted to a runtime rule.
The existing MicroDVD adapter remains format-specific and fails closed for
unrecognized code-shaped spans. These 50 files are the complete contents of
folder 02 only, not a corpus-wide result.
