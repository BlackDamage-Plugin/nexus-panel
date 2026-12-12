# V8 corpus evidence and runtime integration audit

**Audit date:** 2026-12-11 UTC  
**V8 reported scope:** 17,576 SHA-256-deduplicated checked records, 106,015 unique signatures, 111,785,472 occurrences.  
**Rule:** corpus summaries are evidence; they are not executable parser/rule configuration.

## V8 artifacts and report integrity

Artifacts were retrieved from the user-provided Drive IDs and hashed locally:

- Summary `NEXUS_PATTERN_SUMMARY_FINAL_17576files_v8.md` (Drive ID `1K78uq0W-nHM_CkFiTgkwO9PlMxRBucpB`): `55f1cc9777056eb3e3c3698d7cd7c880b27383b56c492476de796c554264fef3`
- Checked manifest (Drive ID `1sVyD78p9Dgyo2L7rgTNbui2T1EjhNvZn`): `af74314a464de32fbce34fb16255d64dd027cb1a40787d967f4ff5ab699427a6`
- SHA-256 ledger (Drive ID `1xovUWzVDnAOLpojQ7r0twiw3Zs6SqM84`): `6b44daae006848f7907e1572a61352c8a03d89c55bc3509ab95a9928ece62ac8`
- Pattern catalogue (Drive ID `1wVAw-IMrGzPk_5PcMuwY1LZzNs1d4PWi`): `83cdb0f1c0fc68d526da9cbc3ce3bc456a0753bfccee8f88ca865d5a561b5513`

`tools/audit_subtitle_scan_reports.py` returned `report_internal_consistency=pass`: 17,576 manifest and ledger rows, 17,576 unique hashes in each, identical hash sets, zero metadata mismatches, 27 blocked manifest rows, 106,015 catalogue rows, and 111,785,472 summed occurrences. The checked manifest includes one `unknown(.txt)` README row; therefore this artifact count is not itself proof that all 17,576 rows are subtitle documents. The user says the 380 difference between the agent's 17,576-record report and their 17,196 corpus count is synthetic/E21/local fixture material. That provenance split has not been independently reconciled from per-record source packages.

## V10 `43_w10_jimaku_10_600subs.zip` source verification

The archive was found in Drive (ID `133w2309nt8I_4fn8gDTJiAVMswmZ9vHt`), downloaded and read locally. Its archive SHA-256 is `d9dd8ff7ff984a0c4dde1881451551763cb31d644da971f29e0d3c6bd21c19fd`. All 600 subtitle members had unique SHA-256 values present in the V8 checked manifest. A scoped source verifier run passed for the 600 expected hashes: 600/600 matched, zero missing, zero duplicate occurrences, zero byte-size or line-count mismatches, and no ZIP/decoding errors. This verifies this archive against those manifest rows; it does not verify all V8 source archives or the completeness of the Drive root.

## Wave 11 ZIPs discovered in Drive after the user's pending-upload note

The user's message said the four wave 11 folders were empty and awaiting uploads. A subsequent Drive listing found ZIP files inside all four folder IDs; these are therefore **not empty in the Drive view observed during this audit**. Seven ZIPs were downloaded and inspected. Every archive passed ZIP CRC verification. The files and archive hashes are:

| ZIP | subtitle members | ZIP SHA-256 |
|---|---:|---|
| `44_w11_kk_en_a_800subs.zip` | 800 | `def8856e40d2c4d2c6ae00c5550ecaf6b03647242d1a61ecdf4fcd4b1def655a` |
| `44_w11_kk_en_b_800subs.zip` | 800 | `83151c8b71fead8812f64730ca53f4ddc6651875a57e6012d4549b40c87849db` |
| `44_w11_kk_en_c_800subs.zip` | 800 | `b5d0384e0b3296c2677e270e99939a913939fb4fc38f4af4708d387b5dcc4da0` |
| `45_w11_os_series_en_800subs.zip` | 800 | `013cf47fb47ed4c3e905a0c43035bd4a266339076cb9231cc605be0813b79f34` |
| `45_w11_os_yify_movies_en_719subs.zip` | 719 | `b6005694e86d1a3d89c1e98118b0aaed65fcc7906a95961205d2bbbfbc1ad98a` |
| `46_w11_gestdown_en_600subs.zip` | 600 | `f3504eecdb94cf6d778e883ab8b9a8a1a9db2283ba36228dcb11f0a302f8d619` |
| `47_w11_moviesub_rem_600subs.zip` | 600 | `124f47b612067f1a411099a8d9db5de58a2c386d96d26614e57989d05b2e9ff2` |

The seven archives contain 5,119 subtitle members: 3,181 `.srt`, 1,900 `.ass`, 33 `.ssa`, and 5 `.sub`. All 5,119 raw SHA-256 hashes are unique within these archives and **none** occur in the V8 manifest. A stratified 12-file sample (three each `.srt`, `.ass`, `.ssa`, `.sub`) was then run through the production dispatcher with the deterministic fake translator: 12/12 returned success, source bytes remained unchanged, and no real provider was configured. This small replay proves only that sample's routes, not all 5,119 members. No line-by-line human review or full wave 11 production replay was performed here. These newly discovered packages are not part of the V8 total; a future scan/replay report must account for them separately and must not silently call them already scanned.

## V7-to-V8 change and safe use

Relative to V7, V8 adds 184 `(kind, pattern)` signatures (76 `ass_tag`, 62 `unknown_or_rare_ass_token`, 46 `angle_tag`); all 184 rows set `send_to_ai: false`. V8 reports 7,445 suspected ASS newline-concatenation patterns. These are not safe to activate directly; in particular, `\\N` is a semantic ASS line break and adjacent dialogue must not be classified as an unknown control token solely from the scan report.

NEXUS uses format-specific parsers and local `ProtectedText` spans in its production dispatch. The corpus is used to guide regression fixtures and investigate gaps; it is not a giant token list pasted into the runtime. `.elrc` is recognized but currently fails closed before provider calls because independently translating word-timed spans can lose sentence context and target-language alignment. The V7 39-file replay remains targeted evidence only. This report does not claim full V8/V9 corpus replay, real-provider quality testing, or Windows EXE/installer verification.

## Reproduction

```sh
.venv/bin/python tools/audit_subtitle_scan_reports.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_17576_v8.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_17576_v8.jsonl \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_17576files_v8.jsonl
```
