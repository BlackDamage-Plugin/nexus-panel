# Source item 15: Kitsunekko fansubs scan (v1)

Drive archive `15_kitsunekko_fansubs_150subs.zip` (ID
`1NKL_cKixTo1cKTVSNDDtCW8k3tW5Qy-g`) contains 150 unique subtitle members.
All 150 matched the source index and V11 `CHECKED_LINE_BY_LINE` manifest; no
duplicates, missing hashes, or mismatches were found. Archive hash and
member-level evidence are in
`google_drive/NEXUS_KITSUNEKKO_15_SOURCE_MANIFEST_V1.jsonl`.

The archive included four unusually large members. To avoid treating a
single-run timeout as a completed scan, the scanner processed the other 146
members and the four large members in separate manifest-bound batches. The
privacy-safe per-file reports and signature inventories were combined and
verified: final status `manifest_complete`, 150/150 complete partitions, zero
missing hashes. The final schema v4 artifacts are:

- `google_drive/NEXUS_KITSUNEKKO_15_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_KITSUNEKKO_15_CODE_TEXT_INVENTORY_V1.jsonl`

Format counts: 89 ASS/SSA and 61 SRT. All files were UTF-8 with BOM. The
combined inventory has 60 normalized code-family rows. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 3,562,033 | 42,974,875 |
| `translatable_text` | 322,789 | 21,832,641 |
| `visible_text_special` | 78,095 | 21,017,854 |
| `candidate_code` | 32,119 | 115,492 |
| `unclassified_text` | 0 | 0 |
| `document_separator` | 650,996 | 904,260 |

Candidate findings include 30,342 unknown ASS tags, 1,742 unknown markup tags,
and 35 unbalanced ASS-brace candidates. They are quarantined and were not
promoted to automatic translation rules. Keep review format-aware; a high
candidate count alone is not evidence of valid syntax. This result covers only
this source archive, not the complete Drive corpus.
