# Synthetic subtitle code/text scan v1

## Source and hash reconciliation

The user-shared Drive folder
`1xSpXwg85xk5G2F4EgVSV00Y4q9tkBzqx` contains
`NEXUS_Subtitle_TestCorpus_Synthetic_2026-12-11`
(folder ID `1Kpt48JaJArq6LUAGHg0ABJnDWfQAyaxu`). Its README describes 400
original machine-generated CC0-1.0 fixtures, 100 each of SRT, ASS, SSA, and
WebVTT, and explicitly says they are not scraped/media subtitles. This is a
parser test corpus, not a representative real-world translation corpus.

Downloaded source artifacts:

- `google_drive/nexus_synthetic_subtitle_test_corpus.zip` (Drive file ID
  `1ENY64eYFO_7Eab4jOncRVhA3sFbIwk4H`), SHA-256
  `3f4954180a4d1657c8de6d9b01d3bd34c290841fe6956ccb03600bfd5dd7099d`.
- `google_drive/manifest.json` (Drive file ID
  `18pixwA_aWM-0iV0HzEXGSZoLrAFgWGmW`), SHA-256
  `c5f0ed787734cfb93da51d32e12b84a4f1e4344f93cc5e901ac72e8d8f6d9801`.

Before scanning, all 400 manifest rows were reconciled against ZIP members by
SHA-256 and byte count. No mismatch or duplicate hash was found. A normalized
local JSONL manifest carries each checked hash, format, and encoding hint:
`google_drive/NEXUS_SYNTHETIC_CHECKED_MANIFEST_V1.jsonl`.

## Scanner outputs

Privacy-default outputs:

- `google_drive/NEXUS_SYNTHETIC_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_SYNTHETIC_CODE_TEXT_INVENTORY_V1.jsonl`

Final report metadata says `manifest_complete`, 400 unique files scanned,
zero missing manifest hashes, and 15 normalized code/candidate family rows. All
400 per-file partitions satisfy `partition_complete`. The source manifest's
format labels reconcile with the scanner: 100 SRT → `srt`, 100 WebVTT →
`webvtt`, and 100 each ASS/SSA → `ass_ssa`. There were zero format mismatches.
Detected encodings: UTF-8 367, UTF-8 with BOM 29, CP1254 4.

Disjoint partition segment totals:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 4,681 | 162,743 |
| `translatable_text` | 1,321 | 75,316 |
| `visible_text_special` | 16 | 940 |
| `candidate_code` | 75 | 1,350 |
| `unclassified_text` | 0 | 0 |
| `document_separator` | 4,969 | 6,638 |

The candidate inventory includes 50 `unknown_markup_tag` spans in ASS payloads
and 25 unbalanced ASS-brace spans; both stay quarantined. All 16 special
payload spans occur in ASS fixtures whose manifest marks a karaoke tag.
Counts are not precision/recall: the manifest records fixture features and file
formats, not a gold span annotation for every character. Ordinary speech that
resembles code still needs manual sampling.

## Encoding defect found and fixed

The first pass (superseded, not used for the results above) tried UTF-16 before
legacy single-byte encodings. A CP1254 SRT fixture without a BOM decoded as
plausible-but-garbled UTF-16 and was classified `unknown(.srt)`. The scanner
now trusts a checked-manifest encoding hint after BOM handling, detects
BOM-less UTF-16 only when NUL-byte parity is strong, then tries UTF-8 and
legacy encodings. Regression tests cover CP1254 SRT, explicit CP1254 hints, and
BOM-less UTF-16. Re-running the complete synthetic corpus yields the 400/400
format match and partition results above.

## Runtime boundary

This scan changes no automatic translation rules. Known ASS drawing/karaoke
payload must remain protected by runtime syntax handling; unknown and
malformed candidates are evidence only. The synthetic set validates supported
format routing and offset partitioning but does not prove real-world safety or
coverage. The separate E21 real-file spot check is documented in
[`DRIVE_E21_SAMPLE_REVIEW_V1.md`](DRIVE_E21_SAMPLE_REVIEW_V1.md) and remains
unverified against a checked manifest.
