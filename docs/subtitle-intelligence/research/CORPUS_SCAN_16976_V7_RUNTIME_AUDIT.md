# V7 corpus evidence and runtime integration audit

**Audit date:** 2026-12-11 (UTC)  
**Scope:** V7 manifest, SHA-256 ledger, pattern catalogue and the user's reported wave 9/10 line-by-line review.  
**Important distinction:** report consistency, source-ZIP verification, human review and NEXUS production replay are separate evidence gates.

## V7 artifacts and integrity

The four locally available V7 report artifacts have these SHA-256 hashes:

- Checked manifest: `b3eb8ed6443fafbfa0aad5a34bfde7a6f5577d9d812e6abfe5ba2d823733f6e9`
- SHA-256 ledger: `82151c557d6e649cb4649722ae72a13bcfdcedd967370e09c69c4ba799377c99`
- Pattern catalogue: `55de02720f5a35ebce2d514c0131acdd65547d136ef66d9a70a8db9fe5dce5b5`
- Summary: `700548e4c23653277a10690c0bdadf0835d5d902e00f0a1c866ee96a5ab45c05`

`tools/audit_subtitle_scan_reports.py` was run against the checked manifest, ledger and catalogue. Result: `report_internal_consistency=pass`; the manifest and ledger each have 16,976 unique checked hashes, their hash sets match, and there are zero metadata mismatches. The catalogue has 105,831 rows and the occurrence sum is 108,952,214. The manifest separately contains 23 blocked rows. It also counts one `unknown(.txt)` README among the checked records, so the reported 16,976 should be described as checked records/files, not asserted to be 16,976 valid subtitle documents without disposition review.

**Independent source verification is not complete.** The `38_`–`43_` source ZIPs reported for waves 9 and 10 were not present among the local `google_drive/` ZIP inputs at audit time. The report auditor confirms internal consistency only; it does not prove the scanner was independently rerun against those ZIPs, confirm that every source ZIP is present, or verify that no Drive sources are omitted. The user's claim below is recorded as user-reported evidence, not independently reproduced source evidence.

## User-reported wave 9/10 review

The user reports that each listed package was reviewed file-by-file and line-by-line, with no skipped lines:

| ZIP | Reported checked |
|---|---:|
| `38_w9_kk_en_1_500subs.zip` | 500/500 |
| `38_w9_kk_en_2_500subs.zip` | 500/500 |
| `38_w9_kk_en_3_500subs.zip` | 500/500 |
| `39_w9_cinema_en_447subs.zip` | 447/447 |
| `39_w9_series_en_588subs.zip` | 588/588 |
| `40_w9_addic7ed_en_322subs.zip` | 322/322 |
| `41_w10_kk_1_600subs.zip` | 600/600 |
| `41_w10_kk_2_600subs.zip` | 600/600 |
| `41_w10_kk_3_600subs.zip` | 600/600 |
| `42_w10_yify_os_en_600subs.zip` | 600/600 |
| `42_w10_subsource_117subs.zip` | 117/117 |
| `43_w10_tv_movie_600subs.zip` | 600/600 |

These 12 reported counts sum to 5,974 archive members, matching the reported +5,974 unique checked files. The user says duplicate contents were SHA-256-deduplicated rather than rescanned. This is not an independently verified reviewer ledger: the underlying per-file/per-line ledger was not supplied in this workspace. The user continues to report `13_anizium` and `23_wave5_extreme_karaoke_fansub` as empty or inaccessible, and no other new ZIPs.

The user-reported current V7 totals are **16,976 unique SHA-256 checked records, 105,831 unique pattern signatures and 108,952,214 findings**. Only the artifact row/hash/pattern/occurrence consistency was independently recomputed here.

## Runtime decisions from V7

- V7 is evidence for parser tests and support-gap decisions; its catalogue is **not executable configuration**. The local V5-to-V7 comparison found 29,245 additional `(kind, pattern)` signatures: 10,851 `ass_tag`, 10,005 `unknown_or_rare_ass_token`, and 8,389 `angle_tag`. Every added row is marked `send_to_ai: false`. Some angle-tag rows contain binary-looking/control-byte material, reinforcing that catalogued strings cannot simply become runtime text rules. Do not promote those patterns directly into runtime actions or enable a format from an extension/signature count alone.
- V7 reports 7,422 suspected ASS newline-concatenation signatures. The audit identifies likely scanner over-classification around `\\N` followed by ordinary text. `\\N` remains a semantic ASS line break; do not classify it plus following dialogue as unknown control syntax or skip the cue on this evidence alone.
- The current production boundary remains `processor.pipeline.main.process_and_replace_subtitle()`: ASS/SSA use the source-preserving event path; supported text formats use same-format adapters in `subtitle_document.py`; unknown or unsupported formats are rejected before provider calls. The supported adapters are not a claim of universal format coverage.
- V7 format inventory includes ordinary/unknown SRT and ASS/SSA, WebVTT variants, TTML/DFXP, SAMI, MicroDVD, SubViewer, LRC/ELRC and SCC. `.scc`, `.ytt`, `.cap`, `.stl` and `.rt` remain unsupported unless separately validated; catalogue presence is not permission to route them to a text adapter.
- The existing 39-file V5 runtime replay and its intentional ASS/SSA preflight rejections remain targeted evidence only. No full 16,976-file production replay, real-provider translation-quality evaluation, Windows frozen-EXE smoke test, or installer upgrade test is claimed by this audit.

## Reproduction

```sh
.venv/bin/python tools/audit_subtitle_scan_reports.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_16976_v7.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_16976_v7.jsonl \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_16976files_v7.jsonl
```

This command validates artifact consistency, not source ZIP membership or human review completeness.
