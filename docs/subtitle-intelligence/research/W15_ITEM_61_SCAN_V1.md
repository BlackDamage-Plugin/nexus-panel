# W15 source group 61: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Four archives contain 2,690 member occurrences. Every hash and byte count matches the source index; the four sorted-hash sets match WAVE15 reviewer batches 2–5 by Merkle. The union exactly covers 2,656 source-index rows, with 34 repeated hashes across archives (no internal duplicate hashes). Each archive scan completed with `source_index_complete`; reviewer Merkle confirms ledger/hash membership, not per-file line review.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows | Reviewer batch |
|---|---|---|---:|---|---|---:|---|
| Recent hits | `1w8hGBl1WxH5AZwCacKS-bZKbJFBaQID1` | `88217438f616d4b65dda5015864f0a87b000263fc907ec04ea20fee281162cbf` | 647 / 647 | 647 SRT | 647 UTF-8 | 5 | 2 |
| Documentary/stand-up/UK | `1kFGUJcenG1G5-b2hat2oJC1RDQ7n6aL9` | `a12ea7274c2748fcd2a0fefaeee9c1a070512c4357cd86b7cf843098fcce60d6` | 434 / 434 | 434 SRT | 434 UTF-8 | 4 | 5 |
| Remux | `1XXgx98YoO9qk0-hH6aA2xCAwEjoRu_1i` | `148b7f7ed02bac8ebf2e73e12e5d746e0e73cfd147be715be227fef036116fcb` | 709 / 709 | 709 SRT | 709 UTF-8 | 5 | 4 |
| Web groups | `1aiAPfGm4Z0zvA_ElpZ4uvOEAjSVRAlFn` | `3d799b3000c20a27c0b79dd9b86934e033d4dad2903db29678a653ca7d1737d3` | 900 / 900 | 900 SRT | 900 UTF-8 | 5 | 3 |

| Archive | Identified code chars | Translatable text chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|
| Recent hits | 27,734,676 | 24,420,732 | 5,059 | 7,712 | 5,414,362 |
| Documentary/stand-up/UK | 12,157,470 | 13,337,116 | 3,663 | 6,655 | 2,906,280 |
| Remux | 21,518,395 | 20,589,231 | 3,220 | 21,131 | 5,126,694 |
| Web groups | 24,535,489 | 23,642,531 | 808 | 287 | 5,877,118 |

Unknown markup and unclosed-tag observations remain candidate-only: 374/26 in recent hits, 273 unclosed tags in documentary/stand-up/UK, 238/27 in remux, and 12/106 in web groups. No candidate was promoted to runtime rules. Local manifests, compressed spans and inventories are in ignored `google_drive/NEXUS_61_*` artifacts; no dialogue or member filenames are included.
