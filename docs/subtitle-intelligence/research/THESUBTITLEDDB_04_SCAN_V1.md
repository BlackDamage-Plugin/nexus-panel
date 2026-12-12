# Source folder 04: TheSubTitleDB scan (v1)

Folder `04_thesubtitledb` (Drive ID `1ST_3BxeY7VG3CKnhm2ABRI-3EgcWprWL`)
contains two archives:

| Archive | Drive file ID | SHA-256 |
|---|---|---|
| `04_thesubtitledb_105subs.zip` | `137jbZrXI3fmRzOv1dIEcJV_e9ZjeI_pl` | `4bdafeaff46ebf4041ad77d0c76ec20e6ca3289b8d7a86a51a5c340e849a3f4a` |
| `04_thesubtitledb_wave2_105subs.zip` | `1-_od2u_8Z0ntF51kHkbWd9QkIkLwj8Y4` | `90cf26db9979fb1ad9250e0396d7961dd0a5227c010fe1226fb31a1cec4306ee` |

All 210 unique members matched the source index and the V11
`CHECKED_LINE_BY_LINE` manifest. There were no duplicate members, missing
hashes, or mismatches. The subset manifest is
`google_drive/NEXUS_THESUBTITLEDDB_04_SOURCE_MANIFEST_V1.jsonl`.

Schema v4 privacy-default outputs:

- `google_drive/NEXUS_THESUBTITLEDDB_04_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_THESUBTITLEDDB_04_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`; all 210 partitions are complete. Format counts:
113 SRT, 96 ASS/SSA, and one MicroDVD. All 210 inputs were UTF-8 with BOM.
Disjoint segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 279,394 | 4,923,484 |
| `translatable_text` | 139,891 | 3,226,356 |
| `visible_text_special` | 1,540 | 3,571 |
| `candidate_code` | 5 | 24 |
| `unclassified_text` | 314 | 314 |
| `document_separator` | 301,976 | 301,976 |

Five candidate spans are quarantined: three unknown ASS tags and two unknown
markup tags. Provenance (decoded line and offsets, with file hashes) is retained
in the span report; no candidate is promoted to a runtime rule. The two markup
candidates share one exact surface hash across two source files, as do two of
the ASS candidates across another pair. Exact source strings are intentionally
not copied into this research note. This is the complete contents of folder 04
only, not a corpus-wide result.
