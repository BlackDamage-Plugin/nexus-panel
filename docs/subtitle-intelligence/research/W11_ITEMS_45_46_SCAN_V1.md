# W11 source groups 45–46: code/text extraction (v1)

**Scope:** four listed archives only. This is an automated, privacy-default syntax/text partition scan, not a human line-by-line review and not proof that Drive contains no additional sources. It does not promote candidates into translation rules. Archive member names and subtitle dialogue are omitted from this note.

## Source reconciliation and coverage

The source-index SHA-256 for these checks is `7b1a4c44c862cd429cf383b24f0d6c2033b0598b8f7c295a0c4fbdb919c5b44b`. Every listed archive member matched the source index by unique source identity and matched the V11 `CHECKED_LINE_BY_LINE` record by SHA-256, byte count and decoded line count. There were no duplicate members, mismatches or missing hashes. The two archives in group 46 together cover all 1,200 source-index rows for that group exactly once.

| Group/archive label | Drive file ID | Archive SHA-256 | Members | Unique checked hashes | Verifier | Scanner result |
|---|---|---|---:|---:|---|---|
| 45 series | `1lYFdgdJ8FWPKsdE6WkCce1ilqtbSCjNn` | `013cf47fb47ed4c3e905a0c43035bd4a266339076cb9231cc605be0813b79f34` | 800 | 800 | pass, 800/800 | `manifest_complete`, 800/800 partitions, 5 signature rows |
| 45 movies | `1uMfaOmyLMEXQrjhrxuFpzhfiJKNiLXC_` | `b6005694e86d1a3d89c1e98118b0aaed65fcc7906a95961205d2bbbfbc1ad98a` | 719 | 719 | pass, 719/719 | `manifest_complete`, 719/719 partitions, 14 signature rows |
| 46 archive A | `1nnJ_dJbVtbpekR5kpCi0GqKafyOsLPmt` | `f3504eecdb94cf6d778e883ab8b9a8a1a9db2283ba36228dcb11f0a302f8d619` | 600 | 600 | pass, 600/600 | `manifest_complete`, 600/600 partitions, 4 signature rows |
| 46 archive B | `1rd8U027pLqHuCa0LMBX-k39HHn5SIf5G` | `a515affefc1ea19187f50bc41b9f85bfd8d38e7db74145be349e091ac45bd822` | 600 | 600 | pass, 600/600 | `manifest_complete`, 600/600 partitions, 3 signature rows |

Provenance manifests and machine verification results are in `google_drive/NEXUS_*_SOURCE_MANIFEST_V1.jsonl` and `google_drive/NEXUS_*_SOURCE_VERIFY_V1.json`. Span reports and inventories are in the corresponding `google_drive/NEXUS_*_CODE_TEXT_SPANS_V1.jsonl.gz` and `google_drive/NEXUS_*_CODE_TEXT_INVENTORY_V1.jsonl` files. These local research artifacts are ignored by Git.

## Format, encoding and partition results

Counts below are decoded characters in each class. `unclassified_text` and unknown format rows remain unresolved; the scanner does not infer that these are safe dialogue or valid subtitle syntax.

| Group/archive | Detected formats | Detected encodings | Identified-code chars | Translatable-text chars | Visible-special chars | Candidate-code chars | Unclassified chars | Separator chars |
|---|---|---|---:|---:|---:|---:|---:|---:|
| 45 series | 800 SRT | 800 UTF-8 with BOM | 17,716,991 | 17,207,194 | 20 | 721 | 3,676 | 4,570,320 |
| 45 movies | 702 SRT, 12 unknown `.srt`, 5 ASS/SSA | 689 UTF-8 with BOM, 18 CP1254, 12 UTF-16 | 32,857,085 | 31,072,563 | 55 | 139 | 714,119 | 8,549,596 |
| 46 archive A | 589 SRT, 11 unknown `.srt` | 582 UTF-8 with BOM, 7 CP1254, 11 UTF-16 | 12,860,779 | 12,504,781 | 0 | 8 | 242,021 | 3,508,922 |
| 46 archive B | 587 SRT, 13 unknown `.srt` | 580 UTF-8 with BOM, 7 CP1254, 13 UTF-16 | 12,565,320 | 13,119,335 | 0 | 0 | 291,889 | 3,494,104 |

Candidate syntax remains quarantined: group 45 series has 10 unknown SRT markup and 8 unclosed-markup candidates; group 45 movies has 3 unknown SRT markup and 1 unclosed-markup candidate; group 46 archive A has 2 unclosed-markup candidates; archive B produced none. These observations are not syntax validation or an instruction to change runtime translation behavior.

## Next gates

This advances automated extraction for these source groups only. It does not complete the broader corpus task, the required individual human review, production replay, or release gates in `NEXUS_SUBTITLE_INTELLIGENCE_TASK_REGISTER.md`. Continue with the next source-index group after verifying its Drive membership and checked-manifest evidence; keep automated extraction, source-hash verification and human review as separate claims.
