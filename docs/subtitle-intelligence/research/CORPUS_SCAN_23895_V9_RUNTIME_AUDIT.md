# V9 corpus artifact and wave 11 source audit

**Audit date:** 2026-12-12 UTC  
**Claimed corpus scope:** 23,895 SHA-256-deduplicated checked records; 115,896 unique catalogue signatures; 154,496,917 reported occurrences.  
**Boundary:** this report independently checks report arithmetic/identity and locally available ZIP bytes. It does not verify a human reviewer’s line-by-line process or establish complete Drive scope.

## V9 artifact integrity

Locally downloaded artifacts and SHA-256:

| Artifact | SHA-256 |
|---|---|
| `NEXUS_CHECKED_MANIFEST_FINAL_23895_v9.jsonl` | `b30d64b8e0c1ee48d8142086b6c38ba8796feb2b440290f0d346c54f7f0318d1` |
| `NEXUS_SCANNED_FILES_LEDGER_FINAL_23895_v9.jsonl` | `baabef5bcabb425e40a48a6c2faea33ddfe99342662d057ba112c18c2d833ea6` |
| `NEXUS_PATTERN_CATALOG_FINAL_23895files_v9.jsonl` | `959e299e2508472863b05c370be8bfa62b1eb5b041b028c8744e97f9314c89be` |
| `NEXUS_PATTERN_SUMMARY_FINAL_23895files_v9.md` | `e5e9e76d056cb45ffbbda576abc98c26bba4304224c4969da2f0921154f0e775` |

`tools/audit_subtitle_scan_reports.py` reports `report_internal_consistency=pass`: 23,895 checked manifest rows, 23,895 unique checked hashes, 23,895 ledger rows and unique hashes, equal manifest/ledger hash sets, zero compared metadata mismatches, 115,896 catalogue rows, and 154,496,917 summed occurrences. There are 23 blocked manifest rows outside the checked count. The checked formats include 342 `unknown(.srt)`, 7 `unknown(.ass)`, 5 `unknown(.ssa)`, 3 `unknown(.sub)`, 1 `unknown(.smi)`, and a checked `unknown(.txt)` README; do not describe every checked record as a confidently parsed subtitle without further review.

The audit heuristic also flags 9,098 `unknown_or_rare_ass_token` signatures / 192,606 occurrences that look like `\\N` followed by a word. These may be ASS newline-plus-dialogue concatenation false positives, not unknown syntax. V9's catalogue is research evidence, not executable runtime rules. Compared with V8, the catalogue adds 9,881 signatures (4,718 ASS tags, 5,109 unknown/rare ASS tokens, 54 angle tags); none of the V8 signatures disappeared. The 9,881 new signatures account for 366,697 occurrences; total occurrence growth is 42,711,445 because existing signatures also recur in added files. All catalogue entries must remain non-sendable by default.

## Reconciliation with V8 and the nine wave 11 ZIPs

The checked V8 hashes are a strict subset of V9: 17,576/17,576 retained. The delta is exactly 6,319 hashes, with extensions `.srt` 4,068, `.ass` 2,213, `.ssa` 33, and `.sub` 5. These are the nine locally available wave 11 ZIPs below. Every archive passed `ZipFile.testzip()`. All 6,319 subtitle-like members had unique content hashes across the nine archives, and all 6,319 hashes occur in V9; no duplicates were found within the wave. Source verification was scoped to exactly these nine archives and matched all 6,319 expected wave hashes with zero byte-size, decoded line-count, decode/archive, oversized-member, or missing-hash errors.

| ZIP | members | ZIP SHA-256 |
|---|---:|---|
| `44_w11_kk_en_a_800subs.zip` | 800 | `def8856e40d2c4d2c6ae00c5550ecaf6b03647242d1a61ecdf4fcd4b1def655a` |
| `44_w11_kk_en_b_800subs.zip` | 800 | `83151c8b71fead8812f64730ca53f4ddc6651875a57e6012d4549b40c87849db` |
| `44_w11_kk_en_c_800subs.zip` | 800 | `b5d0384e0b3296c2677e270e99939a913939fb4fc38f4af4708d387b5dcc4da0` |
| `45_w11_os_series_en_800subs.zip` | 800 | `013cf47fb47ed4c3e905a0c43035bd4a266339076cb9231cc605be0813b79f34` |
| `45_w11_os_yify_movies_en_719subs.zip` | 719 | `b6005694e86d1a3d89c1e98118b0aaed65fcc7906a95961205d2bbbfbc1ad98a` |
| `46_w11_gestdown_en_600subs.zip` | 600 | `f3504eecdb94cf6d778e883ab8b9a8a1a9db2283ba36228dcb11f0a302f8d619` |
| `46_w11_gestdown_en_b_600subs.zip` | 600 | `a515affefc1ea19187f50bc41b9f85bfd8d38e7db74145be349e091ac45bd822` |
| `47_w11_jimaku_11_600subs.zip` | 600 | `0cb02e8bff635bdb1644284d438db4c9e0b9544724e19c7684896fe99e5cabec` |
| `47_w11_moviesub_rem_600subs.zip` | 600 | `124f47b612067f1a411099a8d9db5de58a2c386d96d26614e57989d05b2e9ff2` |

This reconciles the earlier seven-ZIP / 5,119-member sample as a partial intake: the two additional archives contribute 1,200 members, giving nine archives / 6,319 members. It does not retroactively make the earlier 12-file replay a full-wave replay.

## Limits of whole-corpus source verification and replay

A broader source check against all 64 ZIPs currently present under local `google_drive/` plus eligible standalone subtitle files examined 17,948 subtitle-like members across 64 archives. It matched 17,919 of 23,895 V9 checked hashes and left 5,976 unmatched; there were no byte/line mismatches or read errors among matched entries, and 29 repeated source occurrences were found. Thus the locally available source packages are incomplete for the V9 baseline. The 5,976 missing hashes are not evidence of bad manifest rows; they are unresolved until the corresponding source packages are supplied and checked. Only the nine wave 11 archives receive a complete scoped source-hash reconciliation in this report.

No full 23,895-file scan replay or full nine-ZIP runtime replay was run. The earlier stratified replay covered 12 files from the first seven wave ZIPs only, with a deterministic fake translator; it remains sample evidence. The user's claim that all nine ZIPs were reviewed line by line remains user-reported because no independent reviewer ledger/process was available here.

## Reproduction

Report consistency:

```sh
.venv/bin/python tools/audit_subtitle_scan_reports.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_23895_v9.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_23895_v9.jsonl \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_23895files_v9.jsonl
```

Wave source verification (manifest subset made from the 6,319 V9 rows whose hashes occur in the nine archives): use `tools/verify_subtitle_corpus_sources.py` with those source archives. Full locally available source-package comparison:

```sh
.venv/bin/python tools/verify_subtitle_corpus_sources.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_23895_v9.jsonl \
  google_drive tests --max-member-bytes 134217728
```

This broad scan now matches 23,895/23,895 hashes against 76 ZIPs, two E21 files, and local fixtures. To verify each row against the exact `source_zip` pointer (rather than any package containing a duplicate), run:

```sh
.venv/bin/python tools/verify_subtitle_source_provenance.py \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_23895_v9_1_source_backfilled.jsonl \
  google_drive tests --repo-root . --max-member-bytes 134217728
```

The exact-source audit passed: 23,895/23,895 hashes matched their declared source, zero rows/source references missing, zero size/line/decode/CRC mismatches. The 128 MiB audit-only read cap is necessary for one 79,968,647-byte source member; production replay keeps its 64 MiB fail-closed cap. The earlier 5,976-unmatched result is a historical incomplete-local-source snapshot, superseded by the v9.1 exact-source reconciliation below.

Reviewer-record reproduction:

```sh
.venv/bin/python tools/audit_wave11_reviewer_record.py \
  google_drive/NEXUS_WAVE11_REVIEWER_RECORD_v1.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_23895_v9_1_source_backfilled.jsonl \
  google_drive/44_w11_kk_en_a_800subs.zip \
  google_drive/44_w11_kk_en_b_800subs.zip \
  google_drive/44_w11_kk_en_c_800subs.zip \
  google_drive/45_w11_os_series_en_800subs.zip \
  google_drive/45_w11_os_yify_movies_en_719subs.zip \
  google_drive/46_w11_gestdown_en_600subs.zip \
  google_drive/46_w11_gestdown_en_b_600subs.zip \
  google_drive/47_w11_moviesub_rem_600subs.zip \
  google_drive/47_w11_jimaku_11_600subs.zip
```

## V9.1 provenance, reviewer cross-check, and ASS adjacency rule (2026-12-12 follow-up)

The user supplied an updated ledger and a nine-row reviewer record through Drive. Downloaded artifact SHA-256 values:

- `NEXUS_SCANNED_FILES_LEDGER_FINAL_23895_v9_1_source_backfilled.jsonl`: `ad301dbce820e81fcf6a88df371919f82095433c31bbc1d902f25a92e0bd1932`
- `NEXUS_WAVE11_REVIEWER_RECORD_v1.jsonl`: `ac44802e3b2530e84455a7bbe06c0df011905d29a01a2c65286abd27e685aa1f`

The v9.1 ledger has 23,895 rows / 23,895 unique hashes, **zero empty `source_zip` fields**, and 79 distinct source references. I located and downloaded the 12 missing wave 9/10 ZIPs and the two E21 source files referenced by those rows, then verified every record against its **declared** source (not merely any matching archive): 23,895/23,895 exact-source SHA-256 matches; zero missing source rows, byte-size mismatches, decoded line-count mismatches, decode/archive errors, or repeated member hashes within their declared sources. The 79 references comprise 76 ZIPs, two E21 Drive files, and the local fixture reference. A separate search over the supplied archive set found 38 extra occurrences of hashes repeated across distinct source packages; these are not duplicates within a declared source and do not change the deduplicated manifest count. This supersedes the initial 5,976-local-unmatched snapshot above.

I recomputed the reviewer record against the nine actual ZIPs and the v9.1 ledger: all nine ZIP CRC checks passed; file counts, decoded total line counts, sorted-hash first/last values, and SHA-256 of newline-joined sorted hashes all matched; each content hash mapped to the same `source_zip`; there were zero duplicates, missing ledger matches, or line mismatches. Result: **9/9 ZIPs, 6,319/6,319 members, 18,006,471 lines, PASS**. This independently corroborates the machine-readable cross-check record and archive identity. It cannot prove the human reviewer's subjective line-by-line reading process beyond the supplied reviewer evidence.

The V9 catalogue itself independently confirms the ASS tokenizer-adjacency finding: exactly 39,483 patterns matching `^(\\[Nnh])(.+)$`, 695,387 occurrences, and all have `action=OPAQUE_PRESERVE_OR_FAIL_CLOSED` and `send_to_ai=false`:

| Escape prefix | Signatures | Occurrences |
|---|---:|---:|
| `\\N` + suffix | 34,324 | 646,109 |
| `\\n` + suffix | 3,886 | 21,455 |
| `\\h` + suffix | 1,273 | 27,823 |

Production code already recognizes only the two-character escape (`_ASS_ESCAPE` in `subtitle_safety.py`), then exposes subsequent letters as dialogue text; no catalogue lookup or raw-token regex rewrite is needed at runtime. I added explicit tests that verify `to`, `the`, `and`, `world`, `you`, and `I` after `\\N/\\n/\\h` reach the fake translator while the escape is restored in place. `\\h` remains locally preserved as ASS hard-space syntax; it is not normalized into an ordinary space. The full nine-archive production-dispatcher replay with the deterministic fake translator is currently running; no completion/pass count is asserted here yet.
