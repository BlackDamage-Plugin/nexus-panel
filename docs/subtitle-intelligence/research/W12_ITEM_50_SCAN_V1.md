# W12 source group 50: code/text extraction (v1)

**Scope:** two archives, 1,400 members. Each archive matched the source index and V11 checked manifest by SHA-256, byte count and decoded line count: 700/700 each. No duplicate members, missing hashes, byte/encoding/line mismatches. All 1,400 source-index entries for this group are represented exactly once across the pair. Both scans completed with all partitions complete and `manifest_complete` coverage.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Archive A | `1bNg-Bv3NF7T_ncFSiAUFmInsy-BvJSPr` | `360d010250b53427e815889108c0088bcaf6ec4bf3dd74128366c9f6d004903b` | 700 / 700 | 697 SRT, 3 unknown `.srt` | 691 UTF-8 with BOM, 6 CP1254, 3 UTF-16 | 3 |
| Archive B | `1g1jgYF72ytboit4A0UsGmeAO2h5c9d_f` | `86cf7a291a0fb0e5435c5e43e42618f3bd3a86a23598f5b8323395b58e876125` | 700 / 700 | 689 SRT, 11 unknown `.srt` | 676 UTF-8 with BOM, 13 CP1254, 11 UTF-16 | 4 |

| Archive | Identified code chars | Translatable text chars | Candidate code chars | Unclassified text chars | Separator chars |
|---|---:|---:|---:|---:|---:|
| A | 15,919,765 | 15,340,147 | 0 | 72,432 | 4,373,828 |
| B | 15,926,926 | 15,765,164 | 55 | 295,213 | 4,328,932 |

Archive B has two unclosed SRT markup candidates; both remain unreviewed. Unknown `.srt` entries remain unknown. No candidate was promoted to a translation rule. This is automated extraction, not human line-by-line review or proof of exhaustive Drive coverage. Manifests, sanitized verification, span reports and inventories are in ignored local `google_drive/NEXUS_50_*` artifacts; member filenames and subtitle dialogue are omitted from this note.
