# Drive E21 direct code/text sample review (v1)

## Scope and provenance

This is a direct scanner pass over two source files from the user-provided Google
Drive folder `1xSpXwg85xk5G2F4EgVSV00Y4q9tkBzqx`. The files were downloaded with
Google Drive's file tool on 2026-12-12 and scanned locally with
`tools/scan_subtitle_codes.py` v4.

| Alias | Drive file ID | Bytes | SHA-256 | Scanner format |
|---|---|---:|---|---|
| E21 ASS | `1tls_P5qk7TUxdTA_NR2u8w3_xMotH8PB` | 2,311,944 | `e196f792c1bd677109107f796ad1c1a5bb7dace19df51594a8730c1a761d056d` | `ass_ssa` |
| E21 TXT | `18PCVlZouYKxxjusC0H49LerOUZCNKhkN` | 19,697 | `d6a6e9988086b7942bf23b3d94cfa900b31b1b0cfbad46e1aedc9e9f3be4ce2a` | `unknown(.txt)` |

The scan used no checked manifest. Its correct coverage label is
`unverified_inputs`; these two files do not establish corpus-wide coverage.
Per-file decoded-character offsets, findings, segment classifications, and the
deduplicated code/candidate inventory are in the local privacy-default artifacts:

- `google_drive/NEXUS_DRIVE_E21_SPANS_V1.jsonl`
- `google_drive/NEXUS_DRIVE_E21_CODES_V1.jsonl`

Raw text and raw code surfaces are absent. The files above are local working
artifacts, not a reviewed or complete corpus report.

## Direct scanner results

The ASS file has 4,978 source lines. Its per-file report contains 50,401
`identified_code` findings, 4,194 `translatable_text` payload findings, and 20
`visible_text_special` findings; the source-offset partition is complete. The
non-overlapping segment character totals are:

- identified code / metadata: 1,239,935 characters
- translatable payload under the ASS event structure: 122,376 characters
- visible-text-special payload: 938,930 characters
- physical line separators: 4,977 source line boundaries (10,466 decoded chars)

The 20 special payload segments coincide with 20 recognized ASS `\\p` drawing
mode tags in this file. Drawing commands must not be sent to translation as
ordinary dialogue. `subtitle_safety.py` already fails closed on ASS vector
drawing cues; this observation confirms the guard matters on this real sample,
but does not add or promote a runtime rule.

The `.txt` sibling has 257 lines but its syntax/format is unknown to the
partitioner. It has zero `translatable_text` findings: 18,186 characters are
labeled `unclassified_text`; seven additional code-shaped spans (55 characters)
are quarantined as `candidate_code`. This is deliberate; a `.txt` extension or
readable bytes alone are not enough to call its contents dialogue or feed them
to translation.

Across both files the scanner produced 33 normalized, privacy-safe
code/candidate family rows. Exact source strings were not emitted; exact
per-occurrence surface hashes stay in the span report. The manifest is absent,
so all these counts are sample observations only.

## Drive discovery report: lead, not ground truth

The same Drive folder contains `NEXUS_TAG_CODE_DISCOVERY_REPORT.txt`
(Drive file ID `16kZUPZ5XXdeKcuXyOWggxLux9mjrhU6O`, generated
2026-12-12 13:02:44), which *claims* 53,644 unique subtitles. It is a secondary
summary, not a source-manifest-verified result of this scanner. Its samples
include code-like runs adjacent to ordinary words and text inside braces. Such
samples require syntax-aware boundary checks; frequency alone is not a safe
translation rule. In particular, preserve the two-character ASS `\\N` / `\\n`
escapes without consuming following letters (for example, `\\Nto` leaves `to`
as payload). The scanner and runtime regression suite cover that exact boundary.

## Runtime gate and next pass

No observed signatures or uncertain spans from this sample were promoted to the
automatic translator. Keep the unknown TXT input and candidate signatures
quarantined. The next research pass should verify fresh V16 source archive hashes
against the Drive manifests, then repeat this exact partition/report process by
format and manually inspect a stratified sample of ASS dialogue, drawing,
karaoke, malformed tags, and unknown text. Only verified parser defects—not
frequency counts—should drive additional runtime changes.
