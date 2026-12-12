# Subtitle code/text partitioner v4 (research-only)

`tools/scan_subtitle_codes.py` reads subtitle files and ZIP members, optionally
reconciles them against a checked SHA-256 manifest, and writes two JSONL files:

1. A per-file report containing a complete decoded-character-offset partition
   and a classification for each span. Exact code-shaped surface hashes remain
   attached to individual findings.
2. A deduplicated, privacy-safe code-family inventory with normalized patterns,
   occurrence/file counts, representative surface hashes, and hash/line/offset
   provenance samples. Family aggregation keeps memory bounded and avoids
   copying unreviewed headers, cue IDs, or malformed text into the inventory.

The v4 JSONL report uses compact positional arrays for spans and segments to
avoid excessive duplicated JSON keys at corpus scale. `findings` rows retain
only identified/candidate code spans (including line, rule, and exact surface
hash); `segments` rows contain the complete decoded-character-offset partition
without a repeated line number. `span_columns` and `segment_columns` define each
row. Text and separator finding counts remain in metadata; line numbers for
segments can be derived from source offsets and the original file. Use a
`.jsonl.gz` report path for large corpora; gzip output is streamed with low
overhead and its final coverage metadata row is appended at end. Plain `.jsonl`
remains supported with metadata first. The in-memory API retains object-shaped
findings/segments for ergonomic tests. The v4 adapters cover ASS/SSA event
fields and override blocks; SRT/WebVTT/SBV cue structure; SAMI/TTML XML-like
payloads; validated YouTube TimedText `.ytt` transcript/text/start/dur XML;
MicroDVD/SubViewer; LRC/ELRC; and SCC fail-closed records. XML entity
references are preserved as syntax spans, not sent as translatable payload.
Other formats remain explicitly unclassified.

## Output labels and invariants

- `identified_code`: a structure recognized in a supported format context.
- `candidate_code`: code-shaped or malformed content that is unresolved; it is
  never silently counted as dialogue and never promoted to a runtime rule.
- `translatable_text`: a visible payload span under a recognized document/cue
  boundary. It is a scanner classification, not a quality or translation
  guarantee.
- `visible_text_special`: visible content with timing/encoding/decoder
  constraints (for example, word-timed ELRC or encoded SCC data).
- `unclassified_text`: no safe parser decision. This is not labeled dialogue
  and must not be automatically translated by the scanner.
- `document_separator`: physical source line boundary.

Every decoded source character is assigned exactly once in `segments`; spans in
`findings` can overlap when a parent structure contains child syntax. Offsets
refer to decoded text, while each report also contains the original file SHA-256
and detected encoding. Manifest encoding hints are preferred after BOM checks;
without a hint, UTF-16 requires a BOM or strong NUL-byte parity before UTF-8 and
legacy single-byte fallbacks are tried. `CHECKED_LINE_BY_LINE` manifests yield
`manifest_complete`; `SOURCE_SHA256_RECONCILED` subsets yield
`source_index_complete`, which means only that every source-index hash in that
subset appeared. Mixed evidence is labeled separately. The CLI reports missing
hashes rather than claiming complete coverage.

## Corpus command

```sh
python tools/scan_subtitle_codes.py google_drive/ tests/ \
  --manifest google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl \
  --report-out google_drive/NEXUS_CODE_TEXT_SPANS_V10_V1.jsonl.gz \
  --inventory-out google_drive/NEXUS_CODE_TEXT_INVENTORY_V10_V1.jsonl
```

The default reports store offsets and hashes, not raw source lines, member
names, or archive paths. `--include-text` adds the actual text segments;
`--include-raw-code` adds exact code/candidate surfaces. Use either only for
approved local research: these options can reproduce copyrighted dialogue or
personal/speaker text. Do not commit those local outputs.

For the earlier heuristic V10 catalogue, the separate transformer
`tools/build_subtitle_code_inventory.py` produces a path-stripped inventory.
Its reconciliation and counts are documented in
[`V10_CODE_INVENTORY_RECONCILIATION.md`](V10_CODE_INVENTORY_RECONCILIATION.md).
That transformation does not replace a fresh parse of the raw corpus.

## Limits and promotion gate

This is a format-aware lexical partitioner, not a complete formal grammar for
every subtitle dialect. It can miss undocumented syntax or flag ordinary text
that resembles markup. “Identified” means the parser assigned a supported
structural family, not that all semantics inside the structure were decoded.
No V10 result proves exhaustive detection.

Before observations affect automatic translation:

1. Independently reconcile every expected source hash and encoding.
2. Manually label a stratified sample of positive spans, candidate spans, and
   uncovered text—including malformed files, text resembling syntax, unknown
   formats, and rare dialects.
3. Measure recall, precision, collision rate, and coverage by format with
   explicit unscanned scope.
4. Keep candidates as evidence only. Promote a reviewed grammar-family policy
   through the research protocol and curated code family map, with regression
   tests proving visible speech and source timing are preserved.

No completeness claim is supported by this tool alone.
