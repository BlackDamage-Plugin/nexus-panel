# Source folder 07: YIFYSubtitles scan (v1)

Folder `07_yifysubtitles` (Drive ID `15xfIdc9YdzbA4TX8_nQEZHy4OXOjrg25`)
contains two archives. Drive IDs, SHA-256 values, and member-level evidence are
in `google_drive/NEXUS_YIFYSUBTITLES_07_SOURCE_MANIFEST_V1.jsonl`.

All 210 unique members matched the source index and V11
`CHECKED_LINE_BY_LINE` manifest; no duplicates, missing hashes, or mismatches.

Scanner v4 privacy-default outputs:

- `google_drive/NEXUS_YIFYSUBTITLES_07_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_YIFYSUBTITLES_07_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`; all 210 partitions are complete. Formats:
197 SRT, 10 unknown `.srt`, two MicroDVD, and one ASS/SSA. Encodings: UTF-8
with BOM 125, CP1254 74, UTF-16 10, Latin-1 1. Ten `.srt` documents remain
unrecognized and are not reclassified by extension. The scanner found ten
normalized code-family rows. Segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 635,793 | 9,788,214 |
| `translatable_text` | 425,202 | 9,691,104 |
| `visible_text_special` | 0 | 0 |
| `candidate_code` | 20 | 168 |
| `unclassified_text` | 231 | 542,816 |
| `document_separator` | 1,280,938 | 2,525,989 |

All 20 candidates are `unclosed_markup_candidate` and remain review-only; no
candidate was promoted to an automatic rule. This is the complete contents of
folder 07 only, not the full Drive corpus.
