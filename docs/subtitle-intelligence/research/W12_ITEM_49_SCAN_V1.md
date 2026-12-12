# W12 source group 49: code/text extraction (v1)

**Scope:** two listed archives, 1,600 members. Both matched the source index and V11 manifest by SHA-256, bytes, encoding and decoded line count: 800/800 each. No duplicate members or missing hashes. Each scanner report completed all partitions with `manifest_complete` coverage. This is automated extraction only; it is not human review or proof of exhaustive Drive contents.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Series | `1m5paIIpkyW1CvhVQyVg1kI76qoTJr798` | `f90e04815217744bb841c49984a556456d2f415141394e4ad4122c48bd64987a` | 800 / 800 | 790 SRT, 10 ASS/SSA | 800 UTF-8 with BOM | 17 |
| Movies | `1laDIpJfv1AUmIVPtu6aCknlBHVJmRC2B` | `00e9f4a5ce59077e63055b54649bd49223373e06ae915c65fc2aec7436bd0c91` | 800 / 800 | 786 SRT, 9 unknown `.srt`, 1 unknown `.sub`, 3 ASS/SSA, 1 encoding-conflict/unknown | 774 UTF-8 with BOM, 15 CP1254, 9 UTF-16, 2 Latin-1 | 43 |

The movie archive contains one invalid-BOM fallback. Its SHA and manifest metadata reconcile, but the scanner flags `encoding_integrity=invalid_bom_fallback` and forces `unknown(encoding_conflict:srt)`. Its partition is entirely unclassified apart from physical separators; it is not treated as translatable text. This conservative holdout remains unresolved even though the manifest hash/encoding/line-count verification passed.

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified chars | Separator chars |
|---|---:|---:|---:|---:|---:|---:|
| Series | 17,257,342 | 16,943,675 | 0 | 319 | 25,044 | 4,318,280 |
| Movies | 32,032,768 | 30,077,393 | 2,312 | 840 | 528,136 | 8,242,290 |

Candidates remain unreviewed: series has five unclosed SRT markup candidates; movies has 42 unknown SRT markup tags and two unclosed markup candidates. These counts do not validate rules. Manifests, sanitized verifier JSON, compressed spans and inventories are under ignored local `google_drive/NEXUS_49_*` artifacts; subtitle member names and dialogue are omitted here.
