# v3 subtitle corpus: source verification and runtime integration

**Audit date:** 2026-12-11 UTC  
**Scope:** Drive Kontrol v3 checked manifest, the three W7 source ZIPs now present in the linked Drive tree, report consistency, and application-facing `.elrc` adapter work.

## v3 report artifacts

Downloaded from the user-provided v3 Drive file IDs to the ignored/local `google_drive/` directory:

| Artifact | Drive file | SHA-256 |
|---|---|---|
| Checked manifest `NEXUS_CHECKED_MANIFEST_FINAL_8315_v3.jsonl` | `1gaZKgxe65k7S3pU_mz8P_k12es2Lucik` | `1a377b88a6af5b45adc0c6f7a8031ddcad020dba7e6cda73f718f86c8cfa5d88` |
| Scanned-files ledger `NEXUS_SCANNED_FILES_LEDGER_FINAL_8315_v3.jsonl` | `1VfOyxhLrMJeR5MpHBP1Bqu0natJu12bP` | `0a0646e07788c594b1df6394e87f74a9fe0da371fe16a2b7f25c14c869271a1b` |
| Pattern catalog `NEXUS_PATTERN_CATALOG_FINAL_8315files_v3.jsonl` | `10UcnGeu800Mkk6PYSdXXrsMOTFCTRy-y` | `52a87f707ef34ba72fe991609866701f77b707a48ee1a10fbd6750c130288ffd` |
| Format rules `NEXUS_SUBTITLE_FORMAT_RULES_v2.md` | `1XI5K0-V9P8H5MPHCIjMmJlpajDVUu7ts` | `c1a2970d46ca1706da8010be5967a209c158e143b1c872025612ed87062d249e` |
| Scanner `scan_subtitle_codes_v2.py` | `1ITCUflt1yoQmhcmqH0lyUbj_irRaH-fb` | `9397ef6020748818f7467db9f2ee78a97d33c684508841b23a8685bd7e3b06d4` |

The grouped summary is `NEXUS_PATTERN_SUMMARY_FINAL_8315files_v3.md` (38,881 bytes). Report-internal consistency was checked with `tools/audit_subtitle_scan_reports.py`:

- 8,315 checked rows and unique hashes; manifest and ledger hash sets equal, with zero metadata mismatches.
- 23 additional blocked manifest rows are separate from the checked count.
- 64,736 catalog signatures and 27,874,670 occurrence totals; both match the grouped summary.
- The catalog identifies one `unknown(.txt)` README record; use “8,315 checked records,” not “8,315 subtitle files.”
- The audit explicitly reports `independent_source_scan_verification: false`; it checks internal report arithmetic, not how every source line was scanned.

## Source bytes independently verified

The three newly included source ZIPs were retrieved from Drive by exact archive name:

- `31_w7_pro_media_archive_138subs.zip` — 138 entries: 25 SRT, 47 ASS, 1 SSA, 1 ELRC, 62 VTT, 1 SBV, 1 SMI.
- `32_w7_jimaku_400subs.zip` — 400 entries: 219 ASS, 179 SRT, 2 SSA.
- `32_w7_kitsunekko_400subs.zip` — 400 entries: 228 ASS, 168 SRT, 4 SSA.

Source verification was run with:

```bash
.venv/bin/python tools/verify_subtitle_corpus_sources.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_8315_v3.jsonl \
  google_drive tests
```

Result: **8,315/8,315 distinct checked hashes matched**, zero missing hashes, zero byte-size or line-count mismatches, zero archive/decode errors. The command searched 62 source files, read 48 ZIP archives and examined 8,344 subtitle-like archive members; 29 additional source occurrences were repeated hashes. `tools/verify_subtitle_corpus_sources.py` now recognizes `.elrc` members so the new format cannot silently disappear from verification.

This proves that all checked v3 manifest records match source bytes in the available `google_drive/` and `tests/` paths, and that recorded lengths/line counts match the given encodings. It does not prove complete Drive-root inventory, independently replay the original scanner, or replace human review. The user reports one Drive folder (`23_wave5_extreme_karaoke_fansub`) as empty/inaccessible; the prior `13_anizium` folder was also reported empty. These remain scope/disposition notes, not checked files.

The corpus-reported sole ELRC member is in the Pro Media ZIP. It is 5,291 bytes and 31 decoded lines; its hash is `da892f31ee98e938dfbe485429f39b2ff7886f0c97d7750f53b4658ebb54924e`. Direct archive inspection found 31 line-leading timestamps and 341 inline word timestamps. This independently confirms the token structure in that sample, not a corpus-wide claim of translation quality.

## Click-to-translate production route: `.elrc`

The app's translation worker reaches `processor.pipeline.main.process_and_replace_subtitle()`, which dispatches text documents through `subtitle_document.DOCUMENT_ADAPTERS`. `.elrc` is now included in that same production dispatch as a strict Enhanced-LRC adapter, built on the tested lossless LRC span mechanism:

- `.elrc` must use `.elrc` for both input and output and contain at least one valid inline word timestamp inside a timestamped lyric line; otherwise it fails before the provider call.
- `[mm:ss.xx]` line timestamps and `<mm:ss.xx>` word timestamps are opaque source spans. They are never included in translator chunks and are copied back verbatim at their source positions.
- Only lyric text between timing spans is sent to the configured translator. Output remains `.elrc`; source bytes are not modified, and output uses the existing atomic write/validation path.
- `.lrc` remains supported separately. `.elrc` uses the same mapping only because its discovered syntax is a strict timestamped LRC family; the suffix is not routed to arbitrary text translation.
- Unsupported `.ytt` and `.scc` remain preflight rejections; no rule from the corpus catalog auto-enables translation.

Added tests cover unit-level timing preservation, provider payload exclusion, fail-closed behavior for an `.elrc` lacking inline word timing, production pipeline dispatch, manual folder-scan discovery/output suffix (the worker used by the Translate UI); `.elrc` and validated `.xml` are also listed in the relevant file pickers, and source verifier archive discovery. The focused document/pipeline/source/report/manual-worker suite passed **46 tests**. A complete run yielded **265 passed, 3 failed, 62 subtests passed**; the same three unrelated NiceGUI model-selector tests in `tests/test_model_catalog.py` still fail to find expected OpenRouter UI elements. The corpus findings are now on the user-clicked translation route, not merely documented.

## Remaining limits

- This single ELRC sample is not a substitute for a larger format fixture set or renderer/player compatibility review.
- Scanner patterns remain evidence, not runtime grammar. In particular, the v3 internal audit flags 2,468 suspected ASS hard-break/adjacent-word signatures (32,156 occurrences) as likely over-classifications, consistent with the existing `\\N` false-positive guard.
- Full Drive-root completeness and human reviewer line-by-line ledger are distinct from the successful source-byte checks above.
- `.scc`, `.ytt`, and currently unimplemented formats stay explicitly unsupported until their own tested adapters are approved.
