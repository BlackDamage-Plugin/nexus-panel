# W16 source group 67: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Two archive parts contain 1,600 members and 1,600 unique hashes, with no repeats. Member hashes and byte counts match the source-index rows in the group; WAVE16 reviewer Merkle batches 8 and 9 pass. This is source-index/reviewer-batch evidence, not human per-line review.

| Part | Reviewer batch | Files / complete partitions | Formats | Encodings | Unique signatures |
|---|---:|---:|---|---|---:|
| 1 | 8 | 800 / 800 | 427 ASS/SSA, 372 SRT, 1 WebVTT | 667 UTF-8 with BOM, 133 UTF-8 | 60 |
| 2 | 9 | 800 / 800 | 414 SRT, 385 ASS/SSA, 1 MicroDVD | 670 UTF-8 with BOM, 130 UTF-8 | 60 |

| Part | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 39,056,861 | 6,523,942 | 2,392,199 | 13,345 | 55,300 | 2,072,509 |
| 2 | 27,973,931 | 5,939,491 | 1,065,990 | 1,074 | 108,174 | 2,070,063 |

Both reports have `source_index_complete`, exact expected-hash coverage, zero missing/unexpected hashes, and complete per-file offset partitions. Candidate and unclassified spans remain quarantined; automation does not establish correct linguistic classification. No runtime rules were promoted. Raw dialogue and subtitle member filenames are omitted. Source manifests, compressed spans, and inventories remain in ignored local `google_drive/NEXUS_67_*` artifacts. This scan does not close human-review, full-corpus-coverage, production-replay, or release gates.
