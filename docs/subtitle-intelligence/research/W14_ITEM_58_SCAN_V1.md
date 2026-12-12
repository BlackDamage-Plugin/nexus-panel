# W14 source group 58: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Three archives contain 2,273 members. Their hash/byte identities match the source index and corresponding WAVE14 reviewer Merkle batches 6–8; their union covers all 2,273 source-index rows exactly once. No cross-archive duplicate hashes were found. Each scan completed every partition with `source_index_complete`. Reviewer Merkle establishes hash-set membership, not per-file line review.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Gestdown | `1YEIDabFiXj6-xZ9MRd1M5vEt_CmZw6uT` | `2aeaad2671c79073da47bf87717cca5874bc766f8f640950b752a8190df56122` | 900 / 900 | 900 SRT | 446 UTF-8, 439 UTF-8 with BOM, 15 CP1254 | 4 |
| Movies A | `1EHKZKgyTghCqB0ZDDWjzI9X2kKWU9E6o` | `6c56a70693fb708e39d81267fc05bde8b2a2b4a5d67d5e7c6b8565c178d6cd12` | 700 / 700 | 700 SRT | 582 UTF-8, 75 UTF-8 with BOM, 43 CP1254 | 4 |
| Movies B | `1631tPPRrObW36dALCpIL2Xcf6Ce-L4sS` | `373e83262f17614410f1938ec80a0a461afedd187e8a2242bd36661f42a608c6` | 673 / 673 | 670 SRT, 3 ASS/SSA | 471 UTF-8, 157 UTF-8 with BOM, 44 CP1254, 1 Latin-1 | 11 |

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Gestdown | 20,914,672 | 20,571,963 | 5 | 16 | 161 | 5,707,463 |
| Movies A | 27,373,616 | 29,248,000 | 0 | 1,830 | 1,165 | 7,352,076 |
| Movies B | 31,758,781 | 30,057,945 | 4,464 | 701 | 1,026 | 8,181,120 |

Candidates remain quarantined: four unclosed SRT markup candidates in Gestdown; 23 in Movies A; and 13 unknown SRT markup tags plus 10 unclosed-markup candidates in Movies B. These observations are not validation or translation rules. Source manifests, compressed spans and inventories are in ignored local `google_drive/NEXUS_58_*` artifacts; no raw dialogue or subtitle member names are in this note.
