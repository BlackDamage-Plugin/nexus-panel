# Source folder 01: OpenSubtitles scan (v1)

## Reproducible source set

The first source category in the user-shared real-corpus Drive folder is
`01_opensubtitles` (Drive folder ID `1f0y791hlkTRl87w38VeX6IF4zVuNLSy1`).
Its first two archives were downloaded and checked against both the V11
line-by-line manifest and the source index before scanning:

| Archive | Drive file ID | SHA-256 | Members checked |
|---|---|---|---:|
| `01_opensubtitles_105subs.zip` | `1lssMfyL9MW4qazgoImoHgU2YhSYH2am9` | `493333c665d3dc11b6c55c4ea4cfea59bfbbd8ea02f50c89482d53c28612e6b1` | 105 |
| `01_opensubtitles_wave2_105subs.zip` | `1BJixW2Iz9ArwmpGZvk0ewC5JUBVkqJa5` | `f2200ea514badfa6e4128d9d8c44a04c7449a085d170a4709b28b66daf748d65` | 105 |

All 210 member hashes were unique; each ZIP member's SHA-256 and byte count
matched both `MANIFEST_SUBTITLE_INDEX.csv` and a
`CHECKED_LINE_BY_LINE` V11 manifest record with the same `source_zip`. There
were zero size/source mismatches. The normalized subset manifest is
`google_drive/NEXUS_OPENSUBTITLES_01_SOURCE_MANIFEST_V1.jsonl`; its source V11
manifest SHA-256 is
`1db13abfd7e5bf7517ea45b73203c94520e2e54ea695e782595d9219926d3838`, and the
source-index SHA-256 is
`7b1a4c44c862cd429cf383b24f0d6c2033b0598b8f7c295a0c4fbdb919c5b44b`.

## Direct parse results

Outputs (schema v4, no raw dialogue or member names):

- `google_drive/NEXUS_OPENSUBTITLES_01_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_OPENSUBTITLES_01_CODE_TEXT_INVENTORY_V1.jsonl`

Coverage is `manifest_complete`: 210/210 checked hashes scanned, zero missing;
all 210 decoded-character-offset partitions are complete. All files were UTF-8 with BOM and
recognized as SRT. The disjoint segment totals are:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 331,070 | 5,135,493 |
| `translatable_text` | 220,919 | 5,078,774 |
| `visible_text_special` | 11 | 66 |
| `candidate_code` | 2 | 60 |
| `unclassified_text` | 37 | 282 |
| `document_separator` | 691,544 | 1,359,634 |

The initial v1 scan quarantined two spans as `unclosed_markup_candidate` (rule
`unclosed-markup`). They occur at decoded offsets 956–986 on line 32 of the
source files whose SHA-256 values are
`a14627b8eb44e703e9845a9a30ef532c15ce4f85bc3827a1b0266517ce99db2a` and
`115eb3923dd491150051ed26af8a657c6a1eae71b892e3911c1e7203b41ad524`. Their
surface hash is
`7d4799fe2e575982951ffcc0ec923d34de9a76a34b29b0cd78579108cdb112e5` in both
files. The exact source phrase is not copied into this scan record. Follow-up
context review and the narrow provider/rebuild mechanic are documented in
[`OPENSUBTITLES_01_LITERAL_REFERENCE_DISPOSITION_V1.md`](OPENSUBTITLES_01_LITERAL_REFERENCE_DISPOSITION_V1.md).
Both spans now classify as an editorial title plus a locally preserved numeric
reference; an early 210-member rescan emitted zero candidate signatures. A
separate per-character cue discovered during context review is documented in
[`OPENSUBTITLES_01_CUE_ROW_DISPOSITION_V1.md`](OPENSUBTITLES_01_CUE_ROW_DISPOSITION_V1.md).
After merged-cue, URL, and malformed-time mechanics were added, the final direct
rescan recognized 13 normalized signatures across 210 SRT members, with zero
candidate signatures. The final invocation was unmanifested; the initial v1
manifest-validated scan remains the only coverage authority, and a post-change
manifest-validated rerun remains required before folder 01 can advance. All 37 initial
unclassified spans now have dispositions in
[`OPENSUBTITLES_01_UNCLASSIFIED_REVIEW_CHECKPOINT_V1.jsonl`](OPENSUBTITLES_01_UNCLASSIFIED_REVIEW_CHECKPOINT_V1.jsonl).

A complete non-trashed listing of Drive folder `01_opensubtitles`
(`1f0y791hlkTRl87w38VeX6IF4zVuNLSy1`) returned exactly the two archives above;
there are no additional direct child files in that source folder. This
establishes the folder's archive list, not corpus-wide coverage. The initial
manifest-validated scan covered all 210 members, and this direct rescan still
does not establish precision/recall for every SRT dialect.
