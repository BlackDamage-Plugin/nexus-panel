# SRT code-family coverage and runtime intake audit — expanded local archive slices

**Date:** 2026-12-14
**Scope:** SRT only. ZIP members with `.srt` extension; no claim about other subtitle formats.
**Disposition:** Partial evidence; acceptance remains open. The file path originated with the 76-archive checkpoint; this edition supersedes earlier corpus-slice counts where stated.

## Latest expanded local archive slice (109 ZIPs)

A follow-up SRT-only pass covered all 109 ZIP archives locally available in `google_drive/` at scan time (waves 01–16), including newly recovered W11/W12 archives. The Google Drive parent-folder listing remains incomplete, so this is the complete local set observed, not a complete inventory of remote archives. It found 33,864 SRT members and 33,741 unique SRT hashes. All 33,741 hashes reconciled to `MANIFEST_SUBTITLE_INDEX.csv` by SHA-256 and byte length, with zero misses or mismatches. The index contains 38,132 unique SRT hashes; this local slice covers about 88.5%. **4,391 indexed unique hashes remain absent from the local archives**; the metadata-only residual breakdown associates them with source groups 36–43 (folder-associated counts can overlap when a hash appears in multiple folders). Therefore the scan is still not exhaustive.

Uncovered hashes are associated with these source-index folders (one hash may occur in multiple folders, so the counts below are **not additive**):

| Source-index folder | Uncovered unique hashes associated |
|---|---:|
| `36_raw_en_hq_movies_webdl_bluray` | 444 |
| `37_raw_en_hq_series_webdl_bluray` | 709 |
| `38_raw_en_hq_anime_ass_super` | 209 |
| `39_raw_en_hq_cinema_tv_super` | 1,008 |
| `40_raw_en_hq_addic7ed_subf2m_en` | 322 |
| `41_w10_kitsunekko_en_sweep` | 394 |
| `42_w10_subsource_subf2m_en` | 705 |
| `43_w10_jimaku_and_moviesub_deep` | 600 |

The scanner processed all 33,741 hashes with complete partitions: 33,733 detected as SRT, two as SAMI, five `unknown(.srt)`, and one `unknown(encoding_conflict:srt)`. Its inventory has 137 SRT signatures: 41 identified-code, 95 candidate-code, and one visible-text-special. `unknown_markup_tag` accounts for 89 candidate signatures; these observations are not approved runtime families and may include visible-text collisions. Thirty-one row-wise-fallback candidates from this 109-archive slice were replayed through production `.srt` dispatch using a deterministic fake translator: all 31 succeeded, source bytes stayed unchanged, and output line counts, timing rows, numeric cue-ID rows, and blank positions matched. One source had a numeric-only payload-row candidate; none had a malformed-arrow candidate. No live provider was called.

Metadata-only candidate triage counts, derived from the signature inventory:

| Candidate kind | Distinct signatures | Summed occurrence observations | Summed `files_seen` values |
|---|---:|---:|---:|
| SRT inline timestamp | 1 | 289,588 | 57 |
| SRT ASS-like override | 1 | 51,210 | 714 |
| SRT malformed timing | 1 | 15,269 | 2,136 |
| Unknown markup tag | 89 | 13,458 | 195 |
| Unclosed markup | 1 | 2,511 | 202 |
| SRT cue boundary | 1 | 351 | 88 |
| SRT timing suffix | 1 | 80 | 18 |
| **Total** | **95** | **372,467** | **3,410** |

Occurrence and file counts are sums across signature rows, not unique-file totals; files can overlap across kinds/signatures. Candidate surfaces are not written in this table, and no candidate is adjudicated by frequency.

**Closed-family integration crosswalk:** the full 109-archive signature inventory was compiled against `data/subtitle_code_families.json` and the checked-in runtime registry. All **137/137 SRT signatures** resolve to implemented family entrypoints; all **95/95 candidate signatures** stay marked `quarantined_candidate` and map to fail-safe behavior in an existing family, with no generic-unknown fallthrough and no executable per-signature rules. Specific SRT families now name the existing balanced-brace opaque-control behavior and fail-closed inline timestamp behavior. Family counts: `inline.markup_entities` 128 (90 candidates), `srt.timing_anomaly` 3 (3 candidates), `srt.braced_ass_control` 2 (1 candidate), `srt.inline_timestamp_candidate` 1 (1 candidate), and `srt.vtt.sbv.cue_structure` 3 (0 candidates). This is an inventory-to-implemented-family mapping, not proof that every individual candidate has bespoke logic or that every observed syntax is semantically understood. Metadata-only mapping artifact: `google_drive/NEXUS_SRT_RUNTIME_FAMILY_MAPPING_2026-12-14_109ARCHIVES.jsonl`.

Metadata-only artifacts for this expanded slice are listed under [109-archive evidence artifacts](#109-archive-evidence-artifacts). The earlier 76-archive result, 36-archive W12–W15 scan, and prior 95-archive scan are retained as historical bounded slices; their counts are not added to the 109-archive totals.

## Findings at a glance

| Gate | Latest bounded evidence | Status |
|---|---|---|
| SRT code-family coverage | 109 local ZIPs yielded 33,864 SRT members / 33,741 unique hashes, reconciled to the source index. The index has 38,132 unique SRT hashes; 4,391 are absent from the local archive set. | **Not exhaustive** |
| Scanner inventory | 33,741/33,741 archive-scoped hashes scanned; zero missing manifest hashes; 137 SRT signatures (41 identified, 95 candidate, 1 visible-text-special). Candidate observations are not approved rules. | **Partial; unresolved candidates** |
| Runtime behavior | 31 row-wise-fallback candidates in this 109-archive slice all passed production-dispatch replay with a deterministic fake; source/output structural invariants held. Earlier bounded replays covered 35 (76-archive) and four (W12–W15) inputs separately. No live provider was called. | **Validated for these inputs only** |
| Automatic download / intake | Local file, explicit batch, and directory-scan paths reach the production SRT adapter. No online subtitle downloader or scanner/registry hook in an automatic-download path was found. | **Not integrated / not established** |

The source-index reconciliation is archive-scoped, not full-index coverage. Automated scanning and replay do not replace human line-by-line review.

## Declared runtime families versus observed candidates

The current registries declare SRT-relevant mechanics for:

- SRT cue structure: retain identifiers, timing, separators, and payload positions while translating eligible text (`subtitle_document.translate_document`).
- SRT timing anomalies: preserve an ambiguous cue and fail closed instead of treating boundary-shaped rows as dialogue.
- Inline markup/entities: preserve recognized controls opaquely and fail closed on unsafe or ambiguous spans (`subtitle_safety.protect_inline`).
- Bounded exact-marker registry: local or manually updated manifest literals for SRT can be protected through `subtitle_syntax_registry.automatic_marker_at()`; this handles configured delimiter-shaped markers, not a general SRT-family scanner or automatic rule discovery.

| SRT family / behavior | Current runtime disposition | Regression evidence |
|---|---|---|
| Cue IDs, timestamps, blank separators, CRLF/BOM, cue payload placement | Preserve source structure; translate eligible payload only. Comma/dot milliseconds and optional X1/X2/Y1/Y2 coordinates are parsed and preserved. | `subtitle_document.py`; `tests/test_subtitle_document.py` SRT round-trip, mixed timestamps, coordinates, BOM/CRLF cases; `tests/test_pipeline_safety.py` production dispatch. |
| Irregular row-wise cue layout | Production fallback tries row-wise boundary recovery; ambiguous numeric rows cannot shift subsequent cues. | `test_srt_parser_recovers_blank_lines_between_every_record_row`, `test_loose_srt_numeric_dialogue_never_shifts_following_cue`, malformed-region and alignment tests in `tests/test_subtitle_document.py`; 31 corpus-shaped deterministic-fake production replays in the latest local slice. |
| Malformed timing, missing separators, unknown timing suffixes | Quarantine/preserve ambiguous cue; timestamp-shaped rows are not sent as dialogue. | Scanner tests in `tests/test_scan_subtitle_codes.py`; document and dispatcher tests in `tests/test_subtitle_document.py` / `tests/test_pipeline_safety.py`. |
| Recognized inline markup and entities | Exact tags/entities remain opaque at original spans; eligible surrounding dialogue can translate. Unknown, malformed, misnested or unsafe spans fail closed for that cue. | `subtitle_safety.protect_inline()`; nested, mismatched, malformed, ruby/annotation and literal-angle collision tests in `tests/test_subtitle_safety.py`. |
| SRT braced ASS-like controls | Alignment override `\\an` has an identified rule; other bounded brace blocks are preserved opaquely/candidate-only; unbalanced blocks fail closed. | `test_srt_braced_ass_alignment_is_recognized_and_other_blocks_stay_opaque_candidates` and scanner/runtime crosswalk in `tests/test_scan_subtitle_codes.py`; `tests/test_subtitle_safety.py`. |
| Inline timestamp-shaped spans / custom exact markers | Inline time-shaped spans fail closed. Custom marker literals are protected only when they match the bounded registry grammar and are locally configured or present in a validated manifest. | `test_srt_inline_timestamp_is_candidate_and_runtime_fails_closed`; `tests/test_subtitle_syntax_registry.py` covers local and fetched literal markers. |
| SDH, speaker labels, lyrics and visible annotation text | Treated as payload/content, not syntax solely because of brackets, capitalization or music glyphs; translation policy is separate from code protection. | Safety/content tests and candidate-policy unit tests; scanner special-text classification is evidence only and not proof of semantics. |

These are family-appropriate implemented mechanics for the recognized/declared set, not proof that every SRT dialect or non-ordinary-text family has been discovered.

In the original 76-archive slice, the SRT scanner inventory contained 68 candidate signatures; the 95-archive slice contained 89, and the latest 109-archive slice contains 95. Across these results, candidate categories include brace-shaped ASS-like controls, inline timestamp-shaped spans, timing/cue-boundary anomalies, unclosed markup, and unknown tag-shaped spans. Many tag-shaped spans may be dialogue collisions; inventory status alone does not decide that. They have not all been human-adjudicated or promoted into a complete, test-backed SRT family catalog. Thus the declared runtime mechanics are not proof that every SRT code family is defined.

## Row-wise fallback and numeric-only payload check

A corrected production-shape scan found 35 candidate sources among the 18,492 unique SRT hashes. All 35 were replayed through `processor.pipeline.main.process_and_replace_subtitle()` using the deterministic test translator. Results: 35 successes, zero rejections, source unchanged for all, and all four structural comparisons passed (line count, timing rows, numeric cue identifiers, and blank-row positions). No malformed arrow row occurred inside a cue in these candidates.

One source, SHA-256 `7dadbd2f5890d4dd543b1428cfc7fe2766333e64c8b1de3e1398e50460728049` (source-index folder `66_w16_fresh_en_movies_series`), was heuristically flagged for one number-only payload row at physical line 554. The replay sent 1,913 provider items and zero number-only items. `ProtectedText.chunks` admits alphabetic text; an alphabet-free line produces no provider chunk and remained unchanged at its source position. This demonstrates runtime preservation for that row, but does **not** prove that a human would classify it as dialogue rather than another numeric payload. The source hash, not subtitle text or archive member name, is recorded in evidence.

The previous two hash-reconciled row-wise examples remain valid evidence; the new scan broadens the observed archive slice but does not close malformed-arrow or human semantic review gates.

## Production call path observed

For user-supplied SRTs, the source path is:

1. `Sadece Çeviri/pages/translate.py` starts a manual worker with a single path or `--files` batch arguments.
2. `Sadece Çeviri/manual_translator.py::main()` passes these to `scan_and_process_directory()`; the function accepts direct files, local directories (including recursive auto-scan), or explicit batch targets.
3. Each SRT reaches `processor.pipeline.main.process_and_replace_subtitle()`.
4. The `.srt` route selects `_DOCUMENT_ADAPTERS['.srt']` and calls `subtitle_document.translate_document()`, which uses `subtitle_safety.protect_inline()` for inline payload protection and writes through the source-preserving adapter.

This is production integration for locally selected or scanned SRT input. It is not an automatic subtitle-file download flow. There is a separate, user-triggered GitHub syntax-manifest update (`subtitle_syntax_registry.check_for_updates()` from the syntax settings page); the manifest is constrained to declarative rules and exact literal markers and can participate in runtime `subtitle_safety.protect_inline()` decisions. That updater fetches registry metadata, not subtitles, is not a background auto-download, and is not connected to a subtitle-download event. Repository search and call-path inspection found no online SRT download provider/call site and no production import/call of the corpus scanner `tools.scan_subtitle_codes.py` or its inventory. There is no demonstrated common versioned intake/probe/classify/result hook connecting an automatically downloaded SRT to the parser and corpus inventory.

## 109-archive evidence artifacts

All artifacts are metadata-only: no raw subtitle text or archive member names are recorded.

- `google_drive/NEXUS_SRT_SCOPE_SOURCE_HASH_MANIFEST_2026-12-14_109ARCHIVES.jsonl` — per-hash reconciliation manifest and archive-slice metadata.
- `google_drive/NEXUS_SRT_SCOPE_SOURCE_HASH_AUDIT_2026-12-14_109ARCHIVES.json` — reconciliation counts and mismatch/miss samples.
- `google_drive/NEXUS_SRT_SCOPE_CODE_INVENTORY_2026-12-14_109ARCHIVES.jsonl` — compact scanner signature inventory.
- `google_drive/NEXUS_SRT_SCOPE_SCAN_SUMMARY_2026-12-14_109ARCHIVES.json` — scan totals, formats, classifications, and coverage limits.
- `google_drive/NEXUS_SRT_ROW_WISE_FALLBACK_REPLAY_2026-12-14_109ARCHIVES.jsonl` — deterministic-fake production replay summary and per-source structural results.
- `google_drive/NEXUS_SRT_SCOPE_UNCOVERED_INDEX_2026-12-14_109ARCHIVES.json` — hash-count residual by source-index folder; folder-associated counts overlap and are not additive.

## Follow-up source-discovery and intake callsite check

A further Google Drive discovery pass used paginated broad ZIP browsing (two pages of 50) and exact name predicates for `subtitle`, `opensubtitles`, `kitsunekko`, `subf2m`, `jimaku`, and `raw_en_hq`. The `subtitle` query returned 18 items, primarily audit notes/scripts; `opensubtitles` returned one source file; the latter four archive-family predicates returned zero named matches. Additional combined source-family queries surfaced Kotlin/source-code and planning ZIPs, not caption corpus archives; name searches for `w10`–`w17` returned zero, `name contains '38'` / `'39'` ZIP searches returned zero, and the `'40'` ZIP result was an unrelated project package. A source-group `fullText` query for groups 38–40 without sorting returned zero. The two broad ZIP pages contained unrelated project archives. A separate Dropbox pass found zero matching ZIPs in searches by filename and content, an empty recursive account-root listing, and no shared folders. These are bounded Drive/Dropbox searches, not proof that the missing source archives are absent from every remote location. Previously noted exact searches for several W11 archives also returned zero; those results likewise remain non-exhaustive.

The production syntax registry updater was traced separately: the user-triggered settings action fetches a small GitHub manifest, validates bounded declarative rules and exact markers, and caches it; configured SRT markers can affect inline protection. This is not a subtitle-file downloader or background fetch path and does not receive a file-arrival event. Locally selected SRTs continue through the production parser/dispatcher; the corpus scanner remains a research tool outside that path. No automatic download-to-intake hook was found in the inspected repository callsites.

A name search for subtitle/SRT/ASS-related ZIPs surfaced a Kotlin source package, not caption data; its 24 members were 23 `.kt` files and one `.md`. A separate `sub` + ZIP query returned one small AniSub planning/source patch, not a corpus archive. These downloads were not added to the corpus set. The broad archive-name search remains partial. Two malformed-timing candidate samples from the verified 109-archive manifest were replayed through `process_and_replace_subtitle()` with the deterministic fake: both succeeded with source bytes unchanged; the 37,427-byte source used 36 batches / 717 items, and the 64,363-byte source used 57 / 1,128. Separately, the production document adapter processed 526 cues (525 translated, one skipped) in the first source and 742 (all translated) in the second. An in-memory spy observed each source's provider items; for both, the one exact scanner finding span appeared verbatim in zero provider items. No candidate text was stored. The global scanner signature is seen in 2,136 files / 15,269 occurrences; these two spans/sources do not adjudicate their semantics or establish protection for all other findings. These are not two row-wise-fallback edge cases and do not close NXS-0302; no live provider was used. Metadata: `google_drive/NEXUS_SRT_MALFORMED_TIMING_REPLAY_2026-12-14.json`.

## Verification

- Full test suite rerun on the current worktree: **374 passed, 69 subtests passed** (one unrelated `DeprecationWarning` for an invalid `\\k` escape).
- Earlier targeted SRT/document, scanner, registry compilation, registry behavior, and pipeline safety tests: **91 passed**.
- Latest 109-archive deterministic-fake replay: **31/31 succeeded**, zero rejected, source unchanged for all, all recorded structural invariants equal; no real provider used.
- No real translation provider was used for any corpus replay.
- Metadata-only artifacts (ignored research outputs):
  - `google_drive/NEXUS_SRT_SCOPE_SOURCE_HASH_MANIFEST_2026-12-14_76ARCHIVES.jsonl`
  - `google_drive/NEXUS_SRT_SCOPE_SOURCE_HASH_AUDIT_2026-12-14_76ARCHIVES.json`
  - `google_drive/NEXUS_SRT_SCOPE_SCAN_SUMMARY_2026-12-14_76ARCHIVES.json`
  - `google_drive/NEXUS_SRT_SCOPE_CODE_INVENTORY_2026-12-14_76ARCHIVES.jsonl`
  - `google_drive/NEXUS_SRT_ROW_WISE_FALLBACK_REPLAY_2026-12-14_76ARCHIVES.jsonl`

**Conclusion:** SRT structure/timing and inline-protection mechanics exist and are exercised. The latest bounded scan includes 33,741 locally available, index-reconciled SRT hashes; 4,391 indexed hashes are not present in the local archive set. The latest 109-archive replay covers 31 real-shaped row-wise fallback candidates; earlier 76-archive and W12–W15 replays remain separate historical evidence. Exhaustive SRT code-family coverage is not established, unresolved candidates and missing source ZIPs remain, and automatic download-to-intake integration is not present in the inspected call chain. NXS-0302 and NXS-0008 remain open.
