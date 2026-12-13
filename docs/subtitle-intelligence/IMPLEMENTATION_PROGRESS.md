# Subtitle intelligence implementation progress

**Current branch:** `arena/6437e099-nexus-panel`  
**Scope:** Incrementally implement missing subtitle code mechanics and format routes from the research inventory. Do not stop at testing existing behavior: each work item must add an appropriate runtime mechanism where evidence justifies it, route provider payloads to verified text only, reconstruct locally, and fail closed when unsupported. This is the durable resume point.

## Resume instructions

Continue the source research in the explicit folder order below; do not resume from W16 or the V12 summary excerpt. For every signature/file family, keep an auditable record of the unique scope, intended mechanism, provider payload, local restoration, and unsupported cases. Implement small batches, add synthetic positive/negative/malformed/provider-boundary/rebuild tests, run targeted and full tests, and update this ledger. Corpus observations are evidence, not executable rules; never commit raw subtitle text or private corpus samples. Prefer correct shared mechanics for codes with identical semantics; do not invent a different parser just to make every code look unique.

## Current source-order checkpoint

**User-priority override:** the active implementation run is now the complete ASS code review across the researched ASS sources, in stable source/signature order. Keep the separate 01 OpenSubtitles status below; do not let its still-pending manifest rerun make completed ASS rows cycle back into review.

- ASS work ledger: `research/ASS_CODE_IMPLEMENTATION_LEDGER_V1.json`. This is the one durable no-repeat cursor: a completed record is skipped unless its source fingerprint, relevant runtime fingerprint, or evidence changes. Update the same record per batch; do not create duplicate reviews.
- Completed, verified W16 source subset: 63/63 ASS/SSA signatures, 3,345,232 occurrences within that scan scope; validator reports zero pending runtime traces.
- Completed V12 summary excerpt only: 17/17 visible priority rows; explicitly not full V12 coverage.
- Active next source: V12 full catalog `NEXUS_PATTERN_CATALOG_FINAL_54058files_v12.jsonl` (Drive file ID `1cPWrL73DDC4ozvq8GBIY8z2basTsjtn7`, Drive MD5 `296d2504ae44f229f375d987404e4450`), paired with checked manifest `NEXUS_CHECKED_MANIFEST_FINAL_54058_v12.jsonl` (Drive file ID `1Nkb7PDe9Sd3lwAtZLd5VyMdONbtmddue`, Drive MD5 `0e73a84712fa98c06656c6a420b696d4`). All-format total is 108,917 signatures; derive and validate the ASS-only slice before claiming an ASS denominator.
- Discovered ASS raw-source scopes (not yet manifest-validated): Drive file IDs `1fPTiJ0T0holNmlYSB6eHez8VyK89wgNr`, `1LdBzWA04xXwpuU5My_nsMq1o5ku6rKQv`; folders `1v1V1Q1ahwApY_ZbvFnEnwJQtwLt6FdaF`, `1uzUcii2rrLkOiirRwnp86R3qCwAT_djd`, `1doAZbaBtGOVZ_ttL8M6WyL-KjbfBsZT8`. Ledger contains exact IDs and status; no raw dialogue or member names.
- 01 remains separately open: all 37 spans are dispositioned; full suite and provider-boundary replay pass; final scanner rescan was unmanifested and cannot establish coverage. This is recorded in the 01 checkpoint; do not mislabel it complete.

The next action is the full-catalog ASS slice and ordered signature reconciliation. Do not switch to 02 source-folder scanning.

**Ordering correction:** an earlier turn ran unmanifested exploratory scans on one `02_SUBDL` archive and one `03_SUBSOURCE` archive before 01 was finished. This turn also mistakenly ran one unmanifested 02 scan while checking the manifest workflow. These outputs are staging only: they were not reviewed/dispositioned, are not coverage evidence, and did not advance the source cursor. This was out of order; do not reuse those results. Resume at the 01 manifest-validation gap above and do not open later folders.

## Ordered implementation queue

| Order | Area | Status | Next action / completion boundary |
|---:|---|---|---|
| 0 | YouTube TimedText `.ytt` runtime route | Complete — strict subset only | Added a `.ytt` same-format adapter: validates XML and `<timedtext>` root/body, isolates numeric `t`/optional `d` timed `<p>` elements, sends plain text only, preserves XML/timing byte-lexically, escapes generated XML text, skips `<s>` timed spans. Next, grow supported YTT structures only from format evidence and dedicated timing-safe mechanics. |
| 1 | 01 OpenSubtitles source batch | Paused, not complete | Context dispositions and full suite are complete. A checked V11/source-manifest rerun is still required; its outcome must stay separate from ASS coverage. |
| 2 | ASS code-specific grammar/value mechanics | In progress | Reconcile the full V12 ASS-only slice against W16 and the 17-row V12 priority subset, then implement each uncovered semantic family with provider-boundary, malformed-input, source-preservation, and rebuild tests. Keep per-file/signature completion in `research/ASS_CODE_IMPLEMENTATION_LEDGER_V1.json`; completed fingerprints do not cycle back into review. |
| 3 | ASS complete-file runtime routes | Not started | Implement/strengthen verified source-span handling across direct, rescue, cache/QA, manual, karaoke/song and alternate translator paths; ensure every provider request receives only allowed text and every write validates original controls. |
| 4 | ASS v11/v12 and W16 reconciliation | Partial | W16 ASS register fully dispositioned; 17 visible V12 summary patterns dispositioned. Full V12 catalog and v11 full candidate set are not yet processed. Runtime baseline remains V10 (30,367 files; 127,825 pattern rows; 178,701,146 occurrences), versus Drive v12 54,058 files. Keep this separate from the active source-folder cursor; resume the full-catalog reconciliation only when it is reached as its own scheduled work. |
| 5 | Unknown/vendor/malformed signatures | Partial — unknown ASS root telemetry implemented | Balanced ASS override blocks stay opaque. Added a local root-name/count quarantine for unknown backslash tags; it stores no values or dialogue, exposes counts in the syntax UI/export, and never auto-promotes. Continue signature-by-signature semantic review and fail-closed boundary work from V12 candidates. |
| 6 | SubViewer2 controls `[colf]`, `[style]`, `[size]`, `[font]` | Not started | Probe confirmed these can reach provider as ordinary payload if placed inline; add bounded grammar-specific recognition and local reconstruction or fail-closed when value boundaries are ambiguous. Existing header records are already preserved by document structure. |
| 7 | EBU STL / broadcast formats | Not started | Keep binary `.stl`/`.scc` rejected until a lossless format parser is designed/tested; inspect research gaps and implement an adapter only with verified structure, else explicit source-preserving rejection. |
| 8 | SRT/VTT/SBV/SAMI/TTML/DFXP/MicroDVD/LRC/ELRC and YTT expansion | Not started | Reconcile each research family with adapter behavior, provider payload, exact reconstruction, malformed input, and unsupported subfeatures. |
| 9 | Runtime marker registry / UI / local learning | Not started | Audit trust boundaries, marker persistence, telemetry privacy and update flows. Remote data must not contain executable regex/Python. |
| 10 | Full corpus/end-to-end assurance | Not started | Run the regression runner over sanitized evidence; provide verified unique signature counts vs occurrences, implemented mechanics, unsupported formats and fail-closed limits. |

## Completed implementation — `.ytt` strict subset

- Added `subtitle_document.translate_ytt_document` and registered it in `DOCUMENT_ADAPTERS` and the pipeline's supported document routes.
- The adapter requires `.ytt` same-format output, valid XML, a `<timedtext>` root, a `<body>`, and timed `<p t="digits">` paragraphs; optional `d` must be numeric. DTD/entity declarations, malformed XML, missing body/root/timed cue, unsupported paragraph structure, and count mismatches fail before provider calls.
- Only plain text in timed `<p>` paragraphs is submitted. Existing entities/markup are opaque and retained; `<s>` spans are treated as timed and skipped in their paragraph. The source XML is never reserialized; only validated text spans are replaced, so attributes, timing, declarations, and formatting remain source-authored.
- Regenerated `data/subtitle_code_registry.json` to include the YTT grammar under the TTML/XML family; the evidence baseline was deliberately not changed and remains V10.
- Added direct adapter and real pipeline tests for valid paragraphs, entity restoration, timed `<s>` skip, malformed root/DTD/no timed paragraph, and provider payloads.
- Targeted suite: `python3 -m pytest -q tests/test_subtitle_document.py tests/test_pipeline_safety.py tests/test_subtitle_code_registry.py tests/test_build_subtitle_code_inventory.py` — 51 passed, 7 subtests passed.
- Full suite after implementation: `python3 -m pytest -q` — 324 passed, 69 subtests passed.
- Not claimed: full YouTube TimedText support. The adapter intentionally skips timing-sensitive `<s>` segments and may reject unsupported variants.

## Existing ASS inventory baseline (not a feature change)

- `data/subtitle_code_registry.json`: 57 distinct ASS tag strings, 10 grammar families, 67 total rows.
- `data/subtitle_code_families.json`: 16 runtime families; evidence baseline V10. These counts are not corpus signature totals.
- Current design treats 48 style/position/animation/color tags as a balanced opaque block, 5 karaoke tags plus `\\p` as cue-level fail-closed, and `\\N/n/h` as exact two-character escapes.
- New runtime addition: when a balanced ASS block contains an unregistered backslash tag, count only the normalized root name locally; never store its parameter/dialogue, never send it as telemetry automatically, and never auto-promote it. The syntax UI and explicit review export expose these candidates for human review.

## Research baselines / prior findings

- W16 ASS register pass: all 63 ASS/SSA signatures dispositioned across source lines 2–127; ASS-only occurrence sum is 3,345,232 within that scan scope. No unresolved classification remains in this register.
- V12 partial pass: 17 patterns explicitly visible in `NEXUS_PATTERN_SUMMARY_FINAL_54058files_v12.md` have individual dispositions in `ASS_V12_PRIORITY_DISPOSITIONS_V1.jsonl`; includes seven `\\N`+text forms, four unusual known-tag values/roots and four unknown vendor roots plus two other known forms. This is not the full 108,917-signature catalog. The cursor and both source manifests are in `ASS_REVIEW_CHECKPOINT.json`. No raw subtitle text or member filename is stored.
- Drive v12 summary: 54,058 files / 108,917 deduplicated signatures / 278,602,392 occurrences. Observed signatures/occurrences are not runtime-rule counts.
- Drive format rules require that only verified text reaches AI, control syntax remains local, restoration uses source spans, rebuilt output is validated, and unknown syntax is opaque or fail-closed.
- Other confirmed gaps: SubViewer inline `[colf]/[style]/[size]/[font]` can leak as plain payload; `.stl`/`.scc` remain rejected; corpus v11/v12 has not been reconciled into runtime family evidence.

## Change log

| Date | Queue item | Change and verification |
|---|---|---|
| 2026-12-13 | 0 | Implemented strict YTT timed-text adapter and wired the runtime dispatch/family index; direct + pipeline regression tests. Targeted: 51 passed, 7 subtests; full: 324 passed, 69 subtests. |
| 2026-12-13 | 1 | Sequentially dispositioned all 63 ASS/SSA signatures from W16 (source lines 2–127) into the sanitized JSONL and checkpoint. Found 50 existing tag/escape mechanics, 5 unknown tags routed through opaque quarantine plus new local root-name telemetry, and 8 structural/malformed/entity signatures covered by existing preserve/fail-closed boundaries. Validator confirms 63/63 rows and cursor integrity. |
| 2026-12-13 | 5 | Implemented local unknown ASS tag-root/count telemetry in `subtitle_syntax_registry.py`, called from balanced-block protection, and exposed it in the syntax UI/export. It stores names/counts only, no arguments or dialogue, and never promotes candidates. Targeted registry tests: 8 passed; full suite: 325 passed, 69 subtests passed. |
| 2026-12-13 | 4 | Dispositioned the 17 ASS patterns explicitly visible in the V12 summary excerpt. The seven `\\N`+text signatures map to separator-plus-dialogue handling; known tag/value forms remain whole-block opaque; four unknown roots stay opaque and are now locally counted for review. Full V12 signature catalog remains unprocessed and is not the current source-order cursor. |
| 2026-12-13 | 1 | Resolved the two 01 OpenSubtitles unclosed-markup candidates after verifying identical source context in both hash-identified members: strict apostrophe-title + numeric chapter/verse recognition sends only the title to translation and preserves wrapper/reference locally. Updated scanner classification and added synthetic safety/rebuild/malformed/report tests. Drive folder listing confirmed exactly the two previously scanned archives; fresh 210-member rescan found zero candidates (direct rescan itself was unmanifested; prior v1 scan validated manifest coverage). Targeted suite: 61 passed; full suite before the second addition: 328 passed, 69 subtests. |
| 2026-12-13 | 1 | Reviewed a positioned/styled SRT cue whose caption was split into four one-character physical rows. Added a cross-row typesetting guard in both strict and loose SRT routes; it skips the full cue and sends none of its fragments to the provider. The hash-identified source member was checked locally; a no-op spy confirmed the per-character skip and no isolated-letter provider fragments. Added synthetic source-preservation/provider-boundary coverage. **Current resume point:** continue with the nine pending contexts in the checkpoint; exact cursor is member SHA `b81b50ceaba30cab2715c7f7d5d72fe0fd48a96a5a5d3330e4941a0e33165013`, line 403 / offset 7288. |
| 2026-12-13 | 1 | Added a malformed SRT time-arrow guard to the safety parser and scanner so colon-millisecond/short-field timing syntax cannot be sent as caption text; verified the cue fails closed and source remains unchanged. Reconciled the numeric cue ID at the cursor with loose-SRT recovery and preserved its exact source. Updated the privacy-safe checkpoint: 18 whitespace separators, nine outside-cue spans, one cue identifier resolved; nine contexts remain. |
| 2026-12-13 | 1 | Context-reviewed and dispositioned all 37 initial spans in the privacy-safe checkpoint (zero pending). Added inline URL literal protection to runtime/scanner and reconciled final direct rescan: 210 members, SRT only, 13 normalized signatures including 48 scanner URL occurrences, zero candidate signatures. This rescan was unmanifested and is not coverage evidence. Full no-op provider-boundary replay: 209 parseable members; one no-valid-cue member failed closed before provider calls; 219,281 fragments; zero URL-like fragments and zero exact pending-span leaks; 209/209 replayed outputs byte-identical. Full suite: 338 passed, 69 subtests. **Still in progress:** rerun final scanner with checked V11/source manifest; do not open 02 before this validation. |

| 2026-12-13 | ASS ledger / source cursor | Pinned complete and pending records in `research/ASS_CODE_IMPLEMENTATION_LEDGER_V1.json`; W16 63/63 and V12 visible priority 17/17 are marked complete and excluded from routine re-review. Located the full V12 catalog and checked manifest by Drive file ID and MD5, plus the ASS source archives/folders; exact status is in the ledger. Drive confirms the catalog is 82,540,622 bytes and the text extraction route has a 25 MB cap, so no ASS denominator or cursor is fabricated. Full-catalog review remains active at source acquisition/ASS-slice validation; the no-repeat ledger is now pushed to the current GitHub branch and synchronized to the matching Drive file. |
