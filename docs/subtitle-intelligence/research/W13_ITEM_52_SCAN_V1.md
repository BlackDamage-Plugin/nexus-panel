# W13 source group 52: code/text extraction (v1)

**Evidence class: source-hash reconciled, not V11 line-by-line checked.** The full combined source archive exceeds Drive download's 100 MiB limit and was not downloaded. Its three available partition archives were each processed. Their member counts (280 + 319 + 85) total 684 and exactly cover all 684 source-index rows for this group once. For each part, archive member hashes and bytes matched the source index; each sorted-hash-set Merkle matched the corresponding batch in the WAVE13 reviewer record, with unique rows, zero missing ledger rows and zero duplicates. This validates source identity and ledger membership, but does not substitute for V11 checked-manifest status or independent line-by-line review.

| Part | Drive file ID | Archive SHA-256 | Members | Scanner partitions | Coverage | Signature rows |
|---|---|---|---:|---:|---|---:|
| 1 | `1VRTacrD4KD16AyOePeupV8hE2J5uUU-6` | `0ff30f372e125cbfcbee7c611e99b2c03ac08078345b0224b3b7a8e2ec77ab3c` | 280 | 280/280 | `source_index_complete` | 60 |
| 2 | `13oc-vOSjkv9uJ23U5JP25ni0I6rWtVDo` | `0348c52fc4f59339c551a770ec876b9db7710d79ef050d53fcc340422c608c2b` | 319 | 319/319 | `source_index_complete` | 61 |
| 3 | `1ziPua1r2HP06E0dTKIHuMZTIS-FSgqNg` | `17802b0b1eca6826d0bd485a83d9372d04cf5775ec69a577f57f16b3ecdf187c` | 85 | 85/85 | `source_index_complete` | 55 |

All detected formats in parts 1–2 were ASS/SSA or SRT; part 3 was ASS/SSA. Encodings were detected as UTF-8 with BOM for 677 files and UTF-8 without BOM for 7 files. No raw subtitle lines or member filenames are recorded here.

| Part | Identified code chars | Translatable text chars | Visible-special chars | Candidate code chars | Unclassified chars | Separator chars |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 193,925,384 | 4,264,238 | 306,388,868 | 37 | 0 | 736,548 |
| 2 | 289,762,205 | 7,904,162 | 253,554,492 | 412 | 3 | 1,148,334 |
| 3 | 135,943,516 | 1,422,424 | 39,277,868 | 74 | 0 | 634,022 |

Candidate syntax remains quarantined: unknown ASS tags and escapes in part 1, unknown ASS tags and unbalanced braces in part 2, and one unbalanced-brace candidate in part 3. These automated findings do not validate candidate rules. Source manifests, compressed spans and inventories are in ignored local `google_drive/NEXUS_52_*` artifacts. The WAVE13 reviewer record itself is an external provenance artifact; this report deliberately does not duplicate its archive/member names.
