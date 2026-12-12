# V10 corpus, source, reviewer, and runtime audit

**Audit date:** 2026-12-12 UTC  
**Scope reported by the supplied V10 artifacts:** 30,367 checked SHA-256 records, 127,825 unique patterns, and 178,701,146 pattern occurrences.  
**Boundary:** report consistency, downloaded source bytes, and machine reviewer records are independently checked below. This does not prove a subjective human line-by-line review beyond the supplied reviewer evidence.

## V10 artifact identity and report consistency

Downloaded Drive artifacts and SHA-256:

| Artifact | SHA-256 |
|---|---|
| `NEXUS_SCANNED_FILES_LEDGER_FINAL_30367_v10.jsonl` | `ca43ccfc76cf7c4d7fe340038931a2093738f7592ccfb031a591a9c757fe3885` |
| `NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl` | `ad6af77cda0216c24e3fab68c3aad65bde0d61d6edf7f17aaac0a3d4b0efb6f2` |
| `NEXUS_PATTERN_CATALOG_FINAL_30367files_v10.jsonl` | `67002809033ef93d31f743e04cb676eb4ce4b5d85c3ea93688ef9cbb3fa6e6f0` |
| `NEXUS_PATTERN_SUMMARY_FINAL_30367files_v10.md` | `66d1def501b88c556c66929f2035256dc5cebf5ebf1894c1fcf7096712fc1252` |
| `NEXUS_WAVE12_REVIEWER_RECORD_v1.jsonl` | `5e1a6e601086d6be5f66ba5408e78d3a0c2da9648f38bd114d261ede5c3e1f0c` |

`tools/audit_subtitle_scan_reports.py` returned `report_internal_consistency=pass`:

- 30,367 checked manifest rows / unique hashes and 30,367 ledger rows / unique hashes
- Manifest and ledger hash sets equal; zero compared metadata mismatches
- 127,825 catalogue records and 178,701,146 summed occurrences
- 23 blocked manifest entries outside the checked count

The report retains uncertain format classifications (`unknown(.srt)` 478, `unknown(.ass)` 7, `unknown(.ssa)` 6, `unknown(.sub)` 4, `unknown(.smi)` 1) and one `unknown(.txt)` README. Therefore, “checked records” is more precise than claiming every row is a confidently parsed subtitle.

## V9 to V10 corpus reconciliation

V9's 23,895 unique hashes are all retained in V10. V10 adds exactly **6,472** unique hashes, matching the ten wave 12 ZIPs; no old V9 hash disappeared. The V10 catalogue has **11,929** signatures not present in V9 and no removed signatures:

- 6,304 `ass_tag`
- 2,707 `unknown_or_rare_ass_token`
- 2,918 `angle_tag`

The total occurrence increase is 24,204,229 (178,701,146 minus 154,496,917), not only the occurrences on newly introduced signatures because prior signatures also recur in wave 12.

The V10 catalogue contains 46,869 ASS adjacency signatures matching a literal `\\[Nnh]` escape followed immediately by a suffix; their summed count is **898,368 occurrences**. All are currently marked `OPAQUE_PRESERVE_OR_FAIL_CLOSED` and `send_to_ai=false`. Production `_ASS_ESCAPE` intentionally consumes only the two-character escape and keeps suffix letters in translatable dialogue; focused regression tests protect that behavior. `\\h` itself remains an exact opaque hard-space escape rather than being normalized to an ordinary space.

## Exact source provenance

The V10 ledger's 30,367 rows were checked against each row's declared `source_zip` object with `tools/verify_subtitle_source_provenance.py`:

- `source_provenance_verification=pass`
- 30,367/30,367 unique hashes matched the declared source
- 89 source references, 86 ZIPs read
- Zero missing rows, byte-size mismatches, decoded line-count mismatches, decode/archive errors, or repeated members within a declared source
- Report contains neither subtitle text nor member paths

Aggregate machine result is saved locally at `google_drive/NEXUS_SOURCE_PROVENANCE_VERIFICATION_v10.json` (outside Git).

## Wave 12 reviewer-record verification

The ten-entry reviewer record was independently recomputed against all ten ZIPs and the V10 ledger using `tools/audit_wave11_reviewer_record.py --record-type wave12_zip_verification`:

- **10/10 ZIP PASS; 6,472/6,472 members matched**
- **17,573,606** decoded lines
- Zero missing ledger hashes, line/byte mismatches, decode/CRC errors, or duplicate hashes within/across the ten wave 12 ZIPs
- All per-ZIP sorted-hash commitments (SHA-256 of newline-joined sorted member hashes), first/last hashes, counts, and ledger source labels matched

Machine-readable summary is `google_drive/NEXUS_WAVE12_REVIEWER_AUDIT_v1.json` (outside Git). This validates the supplied reviewer record's arithmetic and link to the ZIP bytes; it cannot establish the reviewer's subjective line-by-line process without independent reviewer evidence.

## Production replay and unresolved scope

The full ten-ZIP production-dispatcher replay with the deterministic fake translator has been started in the background. It has **not** completed; no replay success or rejection totals are claimed yet. It uses the V10 checked manifest, `--require-manifest`, the production 64 MiB member limit, source-preservation checks, and metadata-only result reporting.

Two research sources remain user-reported blocked/unavailable scope: `13_anizium` and `23_wave5_extreme_karaoke_fansub`. They are not included in V10 source/reviewer verification and must not be silently counted as scanned.

## Reproduction

Report arithmetic and manifest/ledger reconciliation:

```sh
.venv/bin/python tools/audit_subtitle_scan_reports.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_30367_v10.jsonl \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_30367files_v10.jsonl
```

Exact-source provenance (audit-only 128 MiB member cap):

```sh
.venv/bin/python tools/verify_subtitle_source_provenance.py \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_30367_v10.jsonl \
  google_drive tests --repo-root . --max-member-bytes 134217728
```

Wave 12 reviewer cross-check:

```sh
.venv/bin/python tools/audit_wave11_reviewer_record.py \
  google_drive/NEXUS_WAVE12_REVIEWER_RECORD_v1.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_30367_v10.jsonl \
  --record-type wave12_zip_verification \
  google_drive/48_w12_kk_en_1_391subs.zip \
  google_drive/48_w12_kk_en_2_537subs.zip \
  google_drive/48_w12_kk_en_3_550subs.zip \
  google_drive/48_w12_kk_en_4_594subs.zip \
  google_drive/49_w12_os_series_s3_s8_800subs.zip \
  google_drive/49_w12_os_yify_movies_2_800subs.zip \
  google_drive/50_w12_gestdown_deep_a_700subs.zip \
  google_drive/50_w12_gestdown_deep_b_700subs.zip \
  google_drive/51_w12_jimaku_12_700subs.zip \
  google_drive/51_w12_moviesub_all_700subs.zip
```
