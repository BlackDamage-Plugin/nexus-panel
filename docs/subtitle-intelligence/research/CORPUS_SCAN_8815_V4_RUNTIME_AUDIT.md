# V4 corpus scan and runtime audit (8,815 checked rows)

## Evidence checks

Audited the locally supplied v4 manifest, ledger, catalogue, summary, and
`34_raw_en_hq_500subs.zip` against the current pipeline and safety tests.

- Source verification: **pass** — all 8,815 manifest hashes matched the provided
  source paths; 63 source files and 49 archives were read; 8,844 subtitle-like
  archive members examined; no size/line mismatches or archive/decode errors.
  Scope is only the supplied paths, not every item in Drive.
- Report consistency: **pass** — 8,815 manifest and ledger rows with equal
  unique SHA256 sets and no metadata mismatches; 68,016 catalogue rows sum to
  31,492,041 occurrences. This checks internal consistency, not an independent
  re-scan of all 8,815 original files.
- The 500-member ZIP independently contains **256 ASS, 12 SSA, and 232 SRT**
  files, matching the reported format counts.
- Compared with v3, v4 adds 3,280 `(kind, pattern)` records: 2,044 ASS tags,
  1,235 rare/unknown ASS tokens, and one angle-delimited tag. The new records
  all have `send_to_ai: false`; actions are opaque-preserve or
  opaque-preserve/fail-closed. The new catalogue therefore does not justify
  enabling any unsupported subtitle format.
- The scanner flags 3,220 suspected ASS newline-concatenation patterns (49,314
  occurrences). These are scanner over-classifications of ASS's two-character
  `\\N` escape plus following dialogue in the cases reviewed; the runtime
  consumes the exact escape and leaves adjacent words as text. The regression
  tests cover `\\NBeautiful`, `\\NFootball`, and related cases. A v4-only
  angle-delimited signature is now explicitly tested to stay opaque and out of
  the provider payload.

## Production route / corpus replay

The production entry point remains `processor.pipeline.main.process_and_replace_subtitle`.
Text formats dispatch through the registered same-format document adapters;
ASS/SSA uses the lossless reader/writer preflight and translation path. The
preflight verifies source event identity, text, style/actor/effect, margins,
timing, layer/marked fields and event counts before a provider is initialized
or receives text. Unsupported extensions return before provider invocation.
`.ytt` and `.scc` remain unsupported; corpus presence does not add a route.

A full offline replay of the 500 ZIP members through that production entry
point, using the repository's deterministic fake translator (no API calls),
returned success for all 232 SRTs and for 197 ASS/SSA files (185 ASS, 12 SSA).
The other 71 ASS files were rejected before sending subtitle text. A matching
lossless dry-run over the ASS/SSA set confirmed the observed rejection classes
were source/parser cue mismatches, unsupported/reordered Events Format, one
missing required Script Info header, and one I/O error. These rejections are
intentional safety stops, not successful translation coverage. This replay
predates the v5 fix for `ftfy` candidate cues. A follow-up dry-run with automatic
repair disabled produced 238 lossless preflight passes and left 15 source/parser
mismatches plus 15 structural/I/O rejections fail-closed; the current cue-level
skip behavior and its limits are recorded in
`CORPUS_SCAN_11011_V5_RUNTIME_AUDIT.md`.

## Remaining limits

- The corpus is a large structural sample, not proof that every subtitle syntax
  or every production ingress path is supported.
- The remaining source/parser mismatches and structural rejections need safe
  compatibility work or explicit unsupported reporting; do not relax preflight
  based on corpus signatures.
- Single-file, batch, recursive-folder, and video-track route equivalence is
  still not established by this corpus replay.
- `unknown(.srt)`, `unknown(.ssa)`, `unknown(.sub)`, and `unknown(.txt)` entries
  in the checked report require separate review; the catalogue is not a format
  enablement list.
- `CAP`, `STL`, `RT`, `SCC`, and `YTT` stay rejected before provider calls
  unless each receives a separately tested adapter.
