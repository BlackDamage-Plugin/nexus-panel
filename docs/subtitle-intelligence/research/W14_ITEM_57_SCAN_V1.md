# W14 source group 57: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** The four archives contain 2,500 member occurrences. Each archive's hash set and bytes match the source index and its corresponding WAVE14 reviewer-record batch Merkle (batches 2–5), with no internal duplicate hashes. Their union is exactly the 2,478 source-index hashes; 22 repeated hashes occur across archive boundaries. Reviewer-record Merkle evidence establishes identity/ledger membership, not per-file line review. The scan completed all partitions with `source_index_complete` for each source-hash subset.

| Archive label | Drive file ID | Archive SHA-256 | Members / complete partitions | Detected formats | Signatures |
|---|---|---|---:|---|---:|
| Anime groups | `1zZnmVlVmcyQatGk36X4YF1qwsgpxFv8G` | `a0cb92164624030555dd250a71f52cc70b673cd760981105d652692a1a32ba31` | 227 / 227 | 227 SRT | 4 |
| Platform A | `1m9ycwE51RNoJV-Qv6_kp-FbXA-68ofF4` | `4d59800b0e9cb62f24b9e1a3b6a133b07f19849a9d51cfd1c2ac85831eea6ba3` | 774 / 774 | 773 SRT, 1 unknown `.srt` | 6 |
| Platform B | `1T7mICLTxSMH3gAGC-ZOFfcuBdlgMJZEu` | `6cdbb8a6690f2c0e68c05c7c83991081483425d8e22c295880ea01209f734958` | 900 / 900 | 900 SRT | 5 |
| Scene/HI-CC | `1O58vlts5RdONgohAMupxHh6fgGkzajIs` | `076257798baf3ae1d77c047015c57ef1202db653397496a4f33cc78fbe5bd11d` | 599 / 599 | 598 SRT, 1 unknown `.srt` | 6 |

All members were detected as UTF-8 without BOM. Segment character counts:

| Archive | Identified code | Translatable text | Candidate code | Unclassified text | Separators |
|---|---:|---:|---:|---:|---:|
| Anime groups | 5,258,212 | 4,982,472 | 756 | 177 | 1,172,516 |
| Platform A | 19,163,966 | 18,634,885 | 1,339 | 22,202 | 4,675,709 |
| Platform B | 24,923,274 | 25,783,284 | 1,020 | 10,277 | 5,854,643 |
| Scene/HI-CC | 18,303,638 | 17,970,610 | 3,735 | 24,787 | 4,158,333 |

Unknown `.srt` entries remain unknown. Candidate syntax—unclosed SRT markup and unknown markup tags—remains quarantined and is not a translation rule. Source-hash manifests, compressed spans and inventories are in ignored local `google_drive/NEXUS_57_*` artifacts; dialogue and subtitle member filenames are not included here.
