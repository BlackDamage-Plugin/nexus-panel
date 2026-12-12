# Source item 44: W11 Kitsunekko archive C (v1)

Drive member ID `19RFbnW_pLvIy3RZVAzR9cG_CjUw38Hf-` identifies this archive in
the local source manifest. All 800 unique members matched the source index and
V11 `CHECKED_LINE_BY_LINE` manifest; no duplicates, missing hashes, or
mismatches. Provenance: `google_drive/NEXUS_KKC_44_SOURCE_MANIFEST_V1.jsonl`.

After optimizing large-file partition construction, the full archive completed
with `manifest_complete`, 800/800 files and complete partitions. This supersedes
the earlier partial subset attempts. Scanner v4 outputs:

- `google_drive/NEXUS_KKC_44_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_KKC_44_CODE_TEXT_INVENTORY_V1.jsonl`

Formats: 637 ASS/SSA, 161 SRT, two unknown `.srt`. Encodings: UTF-8 with BOM
797, UTF-16 2, CP1254 1. Sixty-six normalized code-family rows. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 15,544,282 | 151,764,732 |
| `translatable_text` | 890,474 | 15,091,185 |
| `visible_text_special` | 413,302 | 63,041,340 |
| `candidate_code` | 10,132 | 94,829 |
| `unclassified_text` | 2 | 40,445 |
| `document_separator` | 1,096,324 | 1,741,677 |

Candidates include 9,900 unknown SRT markup tags, 153 unknown ASS escapes, 74
unknown ASS tags, three unbalanced ASS braces, and two unknown ASS markup tags.
They are not automatic translation rules. This result is archive C only.
