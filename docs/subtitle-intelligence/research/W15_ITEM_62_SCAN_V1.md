# W15 source group 62: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** Three archives total 2,272 members. Their hashes and byte counts match the source index and their WAVE15 reviewer-record Merkle batches 6–8; the set covers all 2,272 source-index rows exactly once. No cross-archive repeats. Each scan completed all partitions with `source_index_complete`; these reviewer hashes do not establish per-file line review.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows | Reviewer batch |
|---|---|---|---:|---|---|---:|---|
| Movies A | `1mDxzf9N8s4ZcHAAj9o73J4nQwSMk8bmK` | `db9c8ff1057266503ff203a1995d6d9c66d7155a94d5fd9599fc5a10dfceef65` | 625 / 625 | 622 SRT, 1 unknown `.srt`, 2 ASS/SSA | 463 UTF-8, 159 UTF-8 with BOM, 3 CP1254 | 14 | 8 |
| Movies B | `1c25B9bSJP7PUWidAl0lLakP0pnomavyw` | `407060494ecb2bb103e595e4c500cc0f72c78b668adb2b0cfef043352e9103b7` | 647 / 647 | 645 SRT, 2 ASS/SSA | 545 UTF-8, 77 UTF-8 with BOM, 25 CP1254 | 12 | 7 |
| Gestdown | `1HeBp6XWNiPAhkX32q8-y4bOpoH0QJd1Q` | `e80ac60d9319965195a9f0930e77c5f229a29991c245f1c275591e51845398c4` | 1,000 / 1,000 | 1,000 SRT | 507 UTF-8, 464 UTF-8 with BOM, 28 CP1254, 1 Latin-1 | 4 | 6 |

| Archive | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|---:|
| Movies A | 34,780,408 | 30,312,655 | 80 | 653 | 70,604 | 8,774,232 |
| Movies B | 26,381,170 | 26,612,779 | 0 | 850 | 991 | 7,024,558 |
| Gestdown | 22,958,074 | 22,451,120 | 10 | 32 | 65 | 6,322,629 |

Candidates remain quarantined: one unknown SRT markup tag in Movies A, seven unclosed and 24 unknown SRT markup candidates in Movies B, and six unclosed SRT markup candidates in Gestdown. The unknown-format row in Movies A remains unclassified. Nothing was promoted to runtime rules. Source manifests, spans and inventories are in ignored local `google_drive/NEXUS_62_*` artifacts; dialogue and subtitle member filenames are omitted.
