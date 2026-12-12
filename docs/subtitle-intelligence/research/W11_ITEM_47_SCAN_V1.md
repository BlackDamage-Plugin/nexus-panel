# W11 source group 47: code/text extraction (v1)

**Scope:** two listed archives comprising 1,200 members. The source-index SHA-256 was `7b1a4c44c862cd429cf383b24f0d6c2033b0598b8f7c295a0c4fbdb919c5b44b`. Both archives matched their source-index rows and V11 checked records by hash, bytes and the scanner-consistent decoded line count: 600/600 each, zero duplicate members, missing hashes or mismatches. Together they cover all 1,200 source-index rows in this group exactly once.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Jimaku | `1JnU4AMPYJGL6DVgX1nQhE1FiLBct0CHR` | `0cb02e8bff635bdb1644284d438db4c9e0b9544724e19c7684896fe99e5cabec` | 600 / 600 | 287 SRT, 313 ASS/SSA | 600 UTF-8 with BOM | 60 |
| Movie subtitles | `1pIO9L7d7R6AENJL__gXxDAitCfCjTEC2` | `124f47b612067f1a411099a8d9db5de58a2c386d96d26614e57989d05b2e9ff2` | 600 / 600 | 533 SRT, 66 unknown `.srt`, 1 SAMI | 391 UTF-8 with BOM, 142 CP1254, 66 UTF-16, 1 Latin-1 | 7 |

Machine verification and source manifests are in the matching `google_drive/NEXUS_47_*_SOURCE_VERIFY_V1.json` and `NEXUS_47_*_SOURCE_MANIFEST_V1.jsonl` artifacts. Scanner spans and inventories are in the corresponding `NEXUS_47_*_CODE_TEXT_SPANS_V1.jsonl.gz` and `NEXUS_47_*_CODE_TEXT_INVENTORY_V1.jsonl` files. The detailed artifacts are local and ignored by Git.

Segment character totals:

| Archive | Identified code | Translatable text | Visible-special text | Candidate code | Unclassified text | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Jimaku | 24,320,922 | 4,581,623 | 920,030 | 75 | 26,380 | 1,497,120 |
| Movie subtitles | 18,129,550 | 17,535,521 | 5 | 318 | 2,411,422 | 4,721,799 |

Candidate syntax remains unreviewed: Jimaku produced three unknown ASS tags and one unbalanced ASS brace; movie subtitles produced 12 unclosed SRT markup candidates, six unknown SRT markup tags and four unknown SAMI markup tags. None were promoted to automatic translation rules. Unknown `.srt` rows remain unclassified. This is automated extraction, not a new human line-by-line review or proof that no additional Drive files exist.
