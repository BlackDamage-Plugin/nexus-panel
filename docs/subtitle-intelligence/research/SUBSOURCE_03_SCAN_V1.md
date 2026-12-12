# Source folder 03: SubSource scan (v1)

Folder `03_subsource` (Drive ID `1Y0fgMo7jNOWN2gCwIcWj0gafWuO1Jl8r`) has two
source archives:

| Archive | Drive file ID | SHA-256 |
|---|---|---|
| `03_subsource_105subs.zip` | `1v2FcMlNFzIRMkfGPn-9gPjwEyc9V5uj1` | `122212475ac5181cabb6bdf21b013519ae1f88297d0512292d3a2bad84cb4333` |
| `03_subsource_wave2_105subs.zip` | `1Z7YZKTfceAt-5SuWY8RCnP-M7lrpDZWK` | `ddd3a75be6f592c1aadc891f508dcd55d024bf940a0bc9cb3b9602ebe4f5b5ec` |

All 210 unique subtitle members matched the source index and were present in the
V11 `CHECKED_LINE_BY_LINE` manifest; there were no duplicate members, missing
hashes, or mismatches. The subset manifest is
`google_drive/NEXUS_SUBSOURCE_03_SOURCE_MANIFEST_V1.jsonl`.

Schema v4 privacy-default outputs:

- `google_drive/NEXUS_SUBSOURCE_03_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_SUBSOURCE_03_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`, all 210 decoded-character partitions are
complete, and 52 normalized code-family rows were found. Format counts are 181
SRT, 24 ASS/SSA, three MicroDVD, one SubViewer2, and one unknown `.srt`.
Detected encodings: UTF-8 with BOM 177, CP1254 32, UTF-16 1. No code-shaped
candidate findings were emitted in this batch. The disjoint segment totals are:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 410,544 | 6,461,977 |
| `translatable_text` | 240,508 | 5,484,306 |
| `visible_text_special` | 19 | 1,537 |
| `candidate_code` | 0 | 0 |
| `unclassified_text` | 9,776 | 213,617 |
| `document_separator` | 730,232 | 1,383,830 |

The one `.srt` not recognized as SRT remains unknown; no dialogue is inferred
from its extension. This is the complete contents of folder 03 only.
