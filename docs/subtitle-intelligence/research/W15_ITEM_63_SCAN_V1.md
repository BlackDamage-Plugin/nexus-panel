# W15 source group 63: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Two archive parts contain 1,600 members (800 each), with 1,600 unique source hashes and no duplicates. Their member hashes/byte counts reconcile to the shared source index; the parts cover the group’s 1,600 source-index rows exactly once. Reviewer Merkle checks pass for WAVE15 batches 10 and 9 (part 1 and part 2, respectively). This is source-index/reviewer-batch evidence, not human per-line review.

| Part | Reviewer batch | Files / complete partitions | Formats | Encodings | Unique signatures |
|---|---:|---:|---|---|---:|
| 1 | 10 | 800 / 800 | 428 ASS/SSA, 372 SRT | 629 UTF-8 with BOM, 171 UTF-8 | 58 |
| 2 | 9 | 800 / 800 | 486 ASS/SSA, 313 SRT, 1 WebVTT | 679 UTF-8 with BOM, 117 UTF-8, 4 Latin-1 | 65 |

| Part | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 35,765,839 | 6,187,415 | 15,244,952 | 23 | 40,075 | 2,074,777 |
| 2 | 77,189,145 | 6,733,799 | 26,381,077 | 201,642 | 61,981 | 2,433,254 |

Both reports record `source_index_complete`, 800/800 expected source hashes present, zero missing/unexpected hashes, and complete per-file offset partitions. Part 2’s largest member caused two earlier scanner terminations; reducing internal span-record overhead and using compact report spans allowed the complete run. The report was verified with a streaming JSON audit: 800 per-file records, 800 distinct archive/member pairs, zero partition failures, and exact manifest hash coverage. The compressed spans artifact is comparatively large because this source contains dense ASS/SSA syntax; verification streamed it without loading the giant record into memory.

Candidate and unclassified spans remain quarantined; automated counts do not establish correct linguistic classification. No candidates were promoted to automatic translation/runtime rules. Raw dialogue and subtitle member filenames are omitted. Source manifests, compressed spans, and inventories remain in ignored local `google_drive/NEXUS_63_*` artifacts. These scans do not close human-review, full-corpus-coverage, production-replay, or release gates.
