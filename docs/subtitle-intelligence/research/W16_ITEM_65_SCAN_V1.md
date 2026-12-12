# W16 source group 65: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Three archives contain 1,097 members and 1,097 unique hashes, with no cross-archive repeats. Member hashes and byte counts match source-index rows in the group; WAVE16 reviewer Merkle batches 3–5 pass. This is source-index/reviewer-batch evidence, not human per-line review.

| Part | Reviewer batch | Files / complete partitions | Formats | Encodings | Unique signatures |
|---|---:|---:|---|---|---:|
| 1 | 3 | 342 / 342 | 341 SRT, 1 unknown `.srt` | 342 UTF-8 | 5 |
| 2 | 4 | 277 / 277 | 277 SRT | 277 UTF-8 | 5 |
| 3 | 5 | 478 / 478 | 478 SRT | 478 UTF-8 | 5 |

| Part | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 8,482,000 | 7,872,907 | 0 | 511 | 403 | 1,866,326 |
| 2 | 8,884,048 | 8,515,832 | 0 | 1,724 | 2,147 | 2,024,452 |
| 3 | 11,387,779 | 11,076,775 | 0 | 418 | 3,707 | 2,803,466 |

The unknown-format `.srt` remains unclassified; it is not treated as confirmed SRT text. All three reports have `source_index_complete`, exact expected-hash coverage, zero missing/unexpected hashes, and complete per-file offset partitions. Candidate and unclassified spans remain quarantined; automation does not establish correct linguistic classification. No runtime rules were promoted. Raw dialogue and subtitle member filenames are omitted. Source manifests, compressed spans, and inventories remain in ignored local `google_drive/NEXUS_65_*` artifacts. This scan does not close human-review, full-corpus-coverage, production-replay, or release gates.
