# 4,648-row subtitle scan report: source and report audit

**Audit date:** 2026-12-11 (UTC)
**Status:** all 4,648 checked manifest hashes and reported line counts independently matched to available source bytes; the report is not a complete scan of every source package currently in the shared Drive tree.

## Source artifacts retrieved

I inspected the user-linked Drive folder `1xSpXwg85xk5G2F4EgVSV00Y4q9tkBzqx`, including `NEXUS_Subtitle_RealCorpus_2026-12-11`, its 33 numbered subfolders, and the separate synthetic test-corpus folder. Source archives were downloaded to the ignored workspace directory `google_drive/`; ZIP contents were read in place and never extracted.

The source set used for manifest verification was:

- 45 ZIP archives under the real-corpus folder, plus the synthetic test-corpus ZIP (46 archives total).
- The standalone synthetic `README.txt` and the two E21 ASS files from the Drive folder.
- The 11 checked subtitle fixtures/golden files referenced by paths under the local repository's `tests/` tree.

The final report files were also downloaded to `google_drive/`:

- `NEXUS_CHECKED_MANIFEST_FINAL_4648.jsonl`
- `NEXUS_SCANNED_FILES_LEDGER_FINAL_4648.jsonl`
- `NEXUS_PATTERN_CATALOG_FINAL_4648files.jsonl`
- `NEXUS_CHECKED_MANIFEST_FINAL_4648.md`
- `NEXUS_PATTERN_SUMMARY_FINAL_4648files.md`
- `NEXUS_SUBTITLE_FORMAT_RULES_v1.md`
- `scan_subtitle_codes.py`

SHA-256 hashes identify the exact report artifacts audited:

| Artifact | SHA-256 |
|---|---|
| Checked manifest JSONL | `3abb0a8dfc6a045309a90c4728e6e6a8ffc270aaec8239411b2ac690c29f2ea1` |
| Scanned-files ledger | `020d7c25e04053cc075c6dc70bb83d0b1c1ff71dea4201932742006363bd3afe` |
| Pattern catalog | `48c1ec76391ceecac6edde79fdb7762557d00569c17867cd3b7b93d1fe2e76da` |
| Scanner script | `b1fdf75d71ac7f03548dbcb8a6baa0a878b4f95fcb14b7090060fe59a773d13d` |
| Format rules | `cf3a4494996c13ca921afee2187a55684ddad554da0d859a0351f3d00146b046` |

## Independent source checks

The checked manifest has **4,648 distinct SHA-256 values**. I recomputed hashes from the Drive ZIP members and direct source files, and from the local test fixtures named by the manifest. Results:

- **4,648 / 4,648** checked hashes matched exact source bytes; zero missing hashes.
- Byte-size comparisons: **0 mismatches**.
- Line counts, decoded using each manifest row's `encoding_detected`: **0 mismatches**.
- ZIP CRC/read/decode errors and files over the verifier's size limit: **0**.
- There were **22 repeated source-member occurrences** among matched hashes; the checked manifest itself contains no duplicate hashes.

This independently confirms that every manifest row corresponds to the matching source bytes and that its recorded line count agrees with decoding those bytes. It does not prove what the original scanning process did internally; it does provide a reproducible content-level check of the claimed inputs and counts.

Re-run from the repository root with the downloaded Drive files and local test fixtures present:

```bash
python tools/verify_subtitle_corpus_sources.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_4648.jsonl \
  google_drive tests
```

The verifier reads ZIP members without extraction, checks hashes/byte counts/line counts, and reports only the paths supplied. It does not claim that unlisted files elsewhere in Drive were covered.

The three report files also pass internal consistency checks:

- Manifest: **4,648** `CHECKED_LINE_BY_LINE` rows and **22** separately classified blocked/non-subtitle rows.
- Ledger: the checked hash set matches exactly, with no compared metadata mismatches.
- Catalog: **44,101** pattern rows whose occurrence counts sum to **13,466,872**; all are marked `send_to_ai: false`.

Re-run the report-only check with:

```bash
.venv/bin/python tools/audit_subtitle_scan_reports.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_4648.jsonl \
  google_drive/NEXUS_SCANNED_FILES_LEDGER_FINAL_4648.jsonl \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_4648files.jsonl
```

## Scope: checked report versus all current Drive source files

The verified 4,648 rows are **4,647 subtitle files plus one `README.txt`** included in the synthetic test-corpus set. The 4,234 unique hashes in the earlier real-corpus groups (folders 01–21) independently match the earlier format-rules snapshot. The 4,648 final manifest additionally covers the synthetic/test and E21/local fixture files.

However, the linked Drive folder also currently contains 12 later source archives in groups 22, 24–30, 32, and 33. Together they contain **3,170 members / 3,166 distinct hashes**; **zero** of those hashes appear in the final checked manifest. Folders 13, 23, and 31 returned no files. Therefore:

- The final manifest's 4,648 listed items are source-verified.
- The report does **not** cover every source archive now present in the linked Drive tree. The later archive groups should be scanned separately and appended through the same reviewed manifest/catalog process before claiming whole-folder coverage.

## Scanner/catalog limitations

1. The supplied `scan_subtitle_codes.py` is a per-file analyzer and does not itself contain a SHA-256 deduplication stage. The manifest and ledger do contain distinct hashes and were independently cross-checked against the source bytes; deduplication must therefore have happened in a separate or upstream step not represented by that script.
2. The scanner over-classifies valid ASS line-break escapes as unknown tags. Both its ASS-tag regex and unknown-token detector greedily consume letters after a backslash. The catalog contains **1,453** `unknown_or_rare_ass_token` signatures matching `\N` followed by a letter, totaling **7,422** occurrences (examples include `\Nthe` and `\NBeautiful`). In ASS, `\N` is the hard-line-break token; immediately adjacent letters are dialogue, not part of the escape. This is a demonstrated classification defect, not a runtime parsing rule.
3. The scanner's unknown-token pass runs on lines regardless of detected format. Its encoding loop selects the first decodable codec (including `cp1254` before `cp1252`, then `latin-1`), so reported encoding labels are heuristic. The angle-tag regex can also catalog arbitrary `<...>` substrings as tag-shaped findings. Treat rare-token families and encoding labels as review signals, not authoritative grammar.
4. The final report is accurate for its 4,648 manifest entries, but its catalog must not be generalized to the 3,170 later source-archive members until those files have been scanned.

## Production changes informed by the audit

- Added a regression test that preserves the established safe behavior for `text\Nword`: retain the two-character `\N` separator exactly and translate the adjacent word as text.
- Added `.scc` to the preflight-rejection test. SCC appears in the scanned corpus, but this repository has no SCC adapter, so SCC remains unsupported and is rejected before any provider call.
- Existing `.sub` content dispatch remains signature-based and fail-closed for unknown/binary inputs. No corpus-derived signature automatically enables a parser or learning rule.
