# W14 source group 56: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** The archive contains 720 members and matches the 720 source-index rows exactly by SHA-256 and byte count. Its sorted-hash-set Merkle matches WAVE14 reviewer batch 1 (720 unique rows, zero missing or duplicate hashes). The reviewer record establishes batch hash-set membership; it does not provide per-file line-count evidence for this batch. All 720 members were partitioned with `source_index_complete`; do not equate that with `CHECKED_LINE_BY_LINE`.

Drive file ID: `1LdBzWA04xXwpuU5My_nsMq1o5ku6rKQv` · Archive SHA-256: `7591b8a1cc208731d0c7786b3ace1e25da12a23072c43d7420d2b76102036e2c`

| Detected format | Members |
|---|---:|
| ASS/SSA | 333 |
| TTML/DFXP | 138 |
| WebVTT | 110 |
| SRT | 72 |
| Fail-closed broadcast binary | 57 |
| MicroDVD | 3 |
| SCC | 3 |
| LRC | 2 |
| YouTube TimedText `.ytt` | 1 |
| Unknown `.sub` | 1 |

The `.ytt` member was previously omitted by the scanner's input extension set; support is now explicit and restricted to validated `<transcript>` XML whose child `<text>` records have `start` and `dur` attributes. Time-bearing XML attributes/tags and XML entity references remain syntax; caption payload text is partitioned separately. Malformed/nonmatching `.ytt` structures stay unknown. Synthetic positive and negative `.ytt` tests pass.

Aggregate segment character counts: 37,176,973 identified code; 11,939,529 translatable text; 2,423,518 visible-special; 10,296 candidate code; 363,159 unclassified; and 975,046 physical separators. Unknown candidates—including unrecognized WebVTT markup, ASS tags/escapes, malformed XML, and missing MicroDVD frame prefixes—remain quarantined, not translation rules. The binary formats remain fail-closed. Manifests, spans and inventories are in ignored local `google_drive/NEXUS_56_*` artifacts; dialogue and member filenames are omitted here.
