# W13 source group 55: code/text extraction (v1)

**Scope:** three archives, 2,000 members. Each passed source-index/V11 hash, byte, encoding and decoded line-count checks (700/700, 700/700 and 600/600); no missing hashes, byte mismatches, encoding mismatches or line mismatches. All 2,000 scanner partitions completed with `manifest_complete` coverage.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Gestdown | `1E5HN0j8rdH9a7ROKBgaJoYEIp8ljxUpi` | `2f00d6c22a31fc4c63cd049db7e28608d48eaf315a9df6ab76afd199d485e9db` | 700 / 700 | 697 SRT, 3 unknown `.srt` | 688 UTF-8 with BOM, 9 CP1254, 3 UTF-16 | 4 |
| Movies | `1RiUMpfLVmOhU6HTwgcO84a1XkFz0Ye_9` | `ec17b86f0812dd09cd6166d890399678ce105fd8e94a16b0a5b152b657988a4f` | 700 / 700 | 674 SRT, 20 unknown `.srt`, 1 unknown `.txt`, 1 unknown `.sub`, 1 MicroDVD, 2 ASS/SSA, 1 unknown `.ssa` | 645 UTF-8 with BOM, 29 CP1254, 23 UTF-16, 2 Latin-1, 1 CP1252 | 11 |
| Jimaku | `1Ht0nfc_k39v7DVq1ikLX-5L3gB3IJG_k` | `97f4e80b09aa96944e17a952b4bc6a9c045590098afc5383a9a6e03924ac8ace` | 600 / 600 | 286 SRT, 314 ASS/SSA | 600 UTF-8 with BOM | 59 |

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Gestdown | 14,767,796 | 14,308,426 | 0 | 5 | 63,095 | 4,008,976 |
| Movies | 28,494,425 | 30,102,160 | 126 | 5,945 | 1,374,318 | 7,610,763 |
| Jimaku | 38,905,577 | 4,552,739 | 18,873,609 | 194 | 2,317 | 1,688,130 |

Unknown extensions/structures remain unresolved. Candidate markup is not validated or promoted: the movie archive has 270 unknown SRT tags and 106 unclosed-markup candidates; Jimaku has 42 unknown SRT tags and one unknown ASS tag; Gestdown has one unclosed-markup candidate. Manifests, sanitized verifier JSON, compressed spans and inventories are in ignored local `google_drive/NEXUS_55_*` artifacts; no dialogue or member filenames are included here.
