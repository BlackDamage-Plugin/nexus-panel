# W14 source group 59: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Two archives contain 1,600 members; every hash/byte pair maps to the source index, and together they cover all 1,600 source-index rows exactly once. Their sorted-hash-set Merkle values match WAVE14 reviewer batches 9 and 10 (the reviewer batch mapping is reversed relative to archive part numbering). Each scan completed all partitions with `source_index_complete`; reviewer Merkle confirms identity/ledger membership, not per-file line review.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Part 1 | `1oYvIToa7TU1yJVyH1sX8ejurCJI06nFe` | `a6307962a49dc2ac358a5d138c1ad6a90fdd40b45533143f9bc642b5e0bdb05e` | 800 / 800 | 378 SRT, 422 ASS/SSA | 678 UTF-8 with BOM, 121 UTF-8, 1 Latin-1 | 61 |
| Part 2 | `18cBh-kQ_cw99uLSVvFrQ-9PH60RcSYPE` | `a72cdf5e335bd2f6d442a2a106c52ee7ee4bb8a8fb574e82c9b5b2b20f264102` | 800 / 800 | 429 ASS/SSA, 371 SRT | 666 UTF-8 with BOM, 134 UTF-8 | 64 |

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Part 1 | 59,279,779 | 6,595,737 | 12,822,699 | 48,488 | 92,189 | 2,371,358 |
| Part 2 | 48,272,682 | 5,963,246 | 6,184,510 | 2,784 | 91,621 | 2,269,407 |

Candidates and malformed syntax remain quarantined: part 1 has 809 malformed ASS event candidates, 33 unknown ASS tags, four unbalanced-brace candidates and 13 unknown SRT markup tags; part 2 has 35 unbalanced ASS braces, seven unknown ASS tags and 11 unknown SRT markup tags. No candidate was promoted into a runtime translation rule. Source manifests, compressed spans and inventories are in ignored local `google_drive/NEXUS_59_*` artifacts; dialogue and subtitle member filenames are omitted here.
