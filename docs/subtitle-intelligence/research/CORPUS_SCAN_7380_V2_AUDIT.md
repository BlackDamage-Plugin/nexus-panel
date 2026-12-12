# v2 checked manifest: source verification and runtime decisions

**Audit date:** 2026-12-11 UTC  
**Status:** source-byte verification completed for every checked hash in the v2 manifest; complete Drive-tree coverage and human line-by-line review are not claimed.

## Artifacts

These artifacts were retrieved from the linked Google Drive source tree and are stored under the ignored/local `google_drive/` workspace directory:

- `NEXUS_CHECKED_MANIFEST_FINAL_7380_v2.jsonl`
- `NEXUS_SCANNED_FILES_LEDGER_FINAL_7380_v2.jsonl`
- `NEXUS_PATTERN_CATALOG_FINAL_7380files_v2.jsonl`

SHA-256 identifies the exact local artifacts:

| Artifact | SHA-256 |
|---|---|
| Checked manifest | `aeeafd13fd74fecd1fe6f16a93b0e7be76d3f16840c6b46de449ab5eae07fcea` |
| Scanned-files ledger | `cda1b0b69bce7e0cbb125203226bdcfe786489129b07512730cef617ce3b6877` |
| Pattern catalog | `cf66be116579ea6831aa0dde17d023a48f0028cbd0585675805959499924f3a3` |

The source verifier is `tools/verify_subtitle_corpus_sources.py`. It reads ZIP members without extraction, checks checked-manifest SHA-256 values, compares byte lengths, and decodes with each manifest row's `encoding_detected` to compare line counts. Reproduce from the repository root with:

```bash
.venv/bin/python tools/verify_subtitle_corpus_sources.py \
  google_drive/NEXUS_CHECKED_MANIFEST_FINAL_7380_v2.jsonl \
  google_drive tests
```

The verifier only establishes coverage over the explicit source paths passed to it; it does not establish that unlisted Drive files do not exist.

## Reported scope and checks

- The v2 checked manifest contains **7,380 distinct SHA-256** records. It also has 26 separately classified blocked/non-subtitle rows; these are not checked subtitle records. One checked row is `README.txt`, so 7,380 must not be restated as an exact subtitle-file count.
- Re-running the verifier against `google_drive/` and `tests/` found **7,380/7,380 distinct checked hashes matched**, with **zero byte-size mismatches** and **zero line-count mismatches** under the manifest's recorded encodings. The run examined 60 source files, read 46 ZIP archives and checked 7,806 subtitle-like archive members; 26 repeated source occurrences correspond to already-matched hashes. There were no archive/decode errors or oversized members.
- The pattern catalog reports **53,597 signatures** and **23,168,260 occurrences**; all are marked `send_to_ai=false`. Catalog counts are observations, not executable grammar or evidence that every finding is correctly classified.
- The v2 additions were reported as 2,736 archive entries, with four hashes already present in the previous set; after deduplication, this is 2,732 newly distinct hashes.

This source-byte check confirms the correspondence of the checked records to available source bytes and validates the reported byte/line metadata. It does **not** independently reproduce every internal step of the original line scanner, establish that a human read every line, or prove full Drive-tree coverage.

## Explicit coverage boundaries

The linked Drive folder contains more than the artifacts named by this manifest. The v2 manifest excludes wave folders reported empty or inaccessible at retrieval time. In addition, archive `24_wave5_ytt_imsc_vtt_xml_144subs.zip` contains 30 `.ytt` members not represented in the v2 checked manifest. Accordingly, this report does not claim that all Drive source files have been inventoried, checked, or manually reviewed. The older 1,140-entry/4,648-entry reports describe different source scopes and must not be merged into the v2 count without an explicit hash-level reconciliation.

## Scanner and catalog caveats

- The supplied `scan_subtitle_codes.py` is a per-file analyzer and has no internal SHA-256 deduplication stage. The final manifest/ledger use unique hashes; archive-member deduplication therefore occurs in a separate/upstream step not represented by that script.
- The scanner's ASS token regex consumes letters following a backslash. It can therefore combine the `\\N` line-break escape with adjacent dialogue (e.g. `\\NBeautiful`) and report false unknown-tag findings. The corresponding catalog pattern is not an ASS grammar rule.
- Neither pattern frequency nor `send_to_ai=false` is a sufficient condition to automatically skip text or enable a parser.

## Production decisions informed by v2

1. **ASS hard break:** production protection keeps the `\\N` escape as a two-character token; adjacent words remain a separate translatable text span. Regression tests cover `Beautiful`, `Football`, and `the next word` immediately after the escape.
2. **Generic `.xml`:** only well-formed XML with a `<tt>` root in a recognized TTML namespace is routed through the TTML adapter. `.ttml`/`.dfxp` keep their prior namespace-less `<tt>` compatibility; generic `.xml` is stricter. Non-TTML roots such as `profile`/`sequence`, unknown namespaces, malformed XML, and ambiguous documents fail closed. Only explicitly timed paragraph text is eligible for translation; source markup/timing is preserved without serializing the XML tree anew.
3. **`.ytt` and `.scc`:** no production adapter is implemented. They remain unsupported and must be rejected before provider invocation. Discovery in a corpus is not support.

Focused regression and source/report audit tests passed after these changes (69 tests). The full suite was subsequently run: **260 passed, 3 failed, 62 subtests passed**. All three failures are existing NiceGUI model-selector tests in `tests/test_model_catalog.py` which cannot find expected OpenRouter UI elements; they are unrelated to subtitle adapter paths but remain unresolved. No full-suite green claim is made.

## Human review remains separate

Three activities must not be conflated: (a) source SHA-256 verification, (b) reproducing an automated per-line scanner with zero unprocessed lines, and (c) a human reviewer reading every line from first through last and recording completion. The first has been completed for the 7,380 checked hashes. The latter two are not claimed complete for the full Drive corpus. Raw subtitle files/archives are not added to Git or distribution packages.
