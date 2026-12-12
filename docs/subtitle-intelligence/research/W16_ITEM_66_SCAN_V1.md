# W16 source group 66: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Two archives contain 1,610 members and 1,610 unique hashes, with no repeats. Member hashes and byte counts match source-index rows in this group; WAVE16 reviewer Merkle batches 6 and 7 pass. This is source-index/reviewer-batch evidence, not human per-line review.

| Part | Reviewer batch | Files / complete partitions | Formats | Encodings | Unique signatures |
|---|---:|---:|---|---|---:|
| 1 | 6 | 610 / 610 | 602 SRT, 7 MicroDVD, 1 unknown `.txt` | 610 UTF-8 | 8 |
| 2 | 7 | 1,000 / 1,000 | 1,000 SRT | 397 UTF-8 with BOM, 574 UTF-8, 29 CP1254 | 4 |

| Part | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 24,162,259 | 25,230,936 | 0 | 22,929 | 68,471 | 6,450,573 |
| 2 | 22,509,951 | 22,173,673 | 0 | 102 | 25 | 6,202,044 |

Both reports have `source_index_complete`, exact expected-hash coverage, zero missing/unexpected hashes, and complete per-file offset partitions. The unknown-format `.txt` remains unclassified; it is not counted as confirmed SRT text. Candidate spans remain quarantined, and automated counts do not establish correct linguistic classification. No runtime rules were promoted. Raw dialogue and subtitle member filenames are omitted. Source manifests, compressed spans, and inventories remain in ignored local `google_drive/NEXUS_66_*` artifacts. This scan does not close human-review, full-corpus-coverage, production-replay, or release gates.
