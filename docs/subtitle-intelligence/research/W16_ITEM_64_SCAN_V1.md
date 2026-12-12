# W16 source group 64: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Two archives contain 1,259 members and 1,259 unique hashes, with no duplicates. Member hashes and byte counts match the shared source index; together the parts cover their 1,259 group rows exactly once. WAVE16 reviewer Merkle batches 1 and 2 pass (584 and 675 hashes). This is source-index/reviewer-batch evidence, not human per-line review.

| Part | Reviewer batch | Files / complete partitions | Formats | Encodings | Unique signatures |
|---|---:|---:|---|---|---:|
| 1 | 1 | 584 / 584 | 565 SRT, 11 ASS/SSA, 4 MicroDVD, 3 SAMI, 1 SubViewer2 | 282 UTF-8 with BOM, 194 UTF-8, 104 CP1254, 2 CP1252, 2 Latin-1 | 26 |
| 2 | 2 | 675 / 675 | 663 SRT, 8 ASS/SSA, 2 SAMI, 2 MicroDVD | 372 UTF-8 with BOM, 217 UTF-8, 83 CP1254, 3 Latin-1 | 34 |

| Part | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 27,920,742 | 28,216,325 | 0 | 1,303 | 2,636 | 7,030,261 |
| 2 | 31,308,722 | 28,857,418 | 20 | 4,599 | 2,625 | 7,766,373 |

Both reports have `source_index_complete`, exact expected-hash coverage, zero missing/unexpected hashes, and complete per-file offset partitions. Candidates and unclassified spans remain observations/quarantine only; automated counts do not establish correct classification. No runtime rules were promoted. Raw dialogue and subtitle member filenames are omitted. Source manifests, compressed spans, and inventories remain in ignored local `google_drive/NEXUS_64_*` artifacts. This scan does not close human-review, full-corpus-coverage, production-replay, or release gates.
