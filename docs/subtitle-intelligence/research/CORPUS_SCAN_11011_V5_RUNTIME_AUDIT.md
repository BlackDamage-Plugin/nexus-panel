# V5 corpus and runtime audit (11,011 checked rows)

## Independently checked inputs

V5 artifacts were downloaded from the user-provided Drive IDs. These hashes
identify the local audit inputs (the artifacts themselves are not runtime
translation rules):

- Manifest: `bf76cf30f5d03b201242bc253225777516c587985c31ba1d7b5a6a80c9157d10`
- Ledger: `b19134b21384f5be408bb8544e44cf662e129d444ca5c65341a96a5fb7cd6aef`
- Pattern catalogue: `d2e3a72945a8ad4e2856f69a2d2e32bf521dd6d0aec3e8e190166035804cf472`
- Format rules: `c1a2970d46ca1706da8010be5967a209c158e143b1c872025612ed87062d249e`
- Scanner v2: `9397ef6020748818f7467db9f2ee78a97d33c684508841b23a8685bd7e3b06d4`

The manifest/ledger source-hash audit **passed** for all 11,011 unique checked
hashes against the supplied local source paths: 68 source files, 54 archives,
11,040 subtitle-like archive members examined, 29 duplicate source occurrences,
zero missing hashes, and no size/line-count/decode/archive errors. This does
not rule out unlisted Drive sources. The report consistency audit also passed:
11,011 manifest and ledger rows, identical hash sets, zero metadata mismatches,
76,586 catalogue rows summing to 47,682,210 occurrences. The catalogue audit
explicitly reports that it is not an independent scanner re-run; one `unknown`
`.txt` entry remains in the checked report, and 23 blocked rows are outside the
checked count.

The five newly supplied ZIPs were checked locally against their extension
counts: 500 + 500 + 446 + 250 + 500 = **2,196 archive members**, including
3 `.smi`, 2 `.sub`, and 2 `.vtt` members. Their reported counts are consistent
with the ZIP contents. As before, a checked corpus file is evidence of an input
shape—not authorization to support a format.

## What changed in the corpus and how it is used

Compared with v4, v5 adds 8,570 `(kind, pattern)` rows: 4,004 `ass_tag`, 4,545
`unknown_or_rare_ass_token`, and 21 `angle_tag`. All additions have
`send_to_ai: false`; they are catalogue observations, not executable rules.
The new ASS forms include `\\fnLeckerliOne`, `\\frz900`, and `\\fnAshley`.
NEXUS's ASS path treats the containing override block as opaque, independent
of whether a token is in a known-tag dictionary. A regression test now proves
these exact corpus-derived examples stay out of the provider payload while
surrounding dialogue remains translatable. New angle-delimited forms likewise
remain opaque under the existing markup parser.

The v2 scanner's token regex is intentionally not loaded as application code.
It is useful for inventory but can over-classify `\\N` plus adjacent dialogue
as a long token and can count one source spelling in more than one category.
Runtime policy therefore comes from reviewed parsers, local span protection,
round-trip validation and tests—not a raw “known token” list copied from the
scanner or report.

## Runtime tests and a concrete fail-closed improvement

The production entry remains `processor.pipeline.main.process_and_replace_subtitle`:
SRT/VTT/SAMI/SBV/LRC/ELRC/TTML/SubViewer/MicroDVD text routes use the existing
same-format adapters; ASS/SSA uses its event parser and source-preserving writer.
Unsupported `.cap/.stl/.rt/.scc/.ytt` remain rejected before provider calls.
`.xml` is accepted only after the TTML adapter confirms a recognized TTML root
and namespace.

The earlier 500-file v4 replay exposed whole-file ASS/SSA preflight failures
where the reader's automatic `ftfy` repair changed parsed cue text before the
lossless writer could verify source identity. The reader now records repair
candidates but the production lossless route does not rewrite them: each such
cue is retained verbatim and skipped for translation, while other safe cues in
the file can proceed. Standalone reader callers keep their prior default repair
behavior. The pipeline regression test uses a deterministic repair candidate,
proves neither the candidate nor its proposed “fixed” text reaches the
translator, and proves a separate ordinary cue can still translate.

On the v4 268-file ASS/SSA set, a dry-run with automatic text repair disabled
raised lossless preflight passes from 197 to 238; 15 source/parser text
mismatches and 15 structural/I/O rejections still fail closed. This is a
preflight-only result, not a full translation replay. A stratified 39-file
production replay from the five new ZIPs then succeeded for 36 files: 12/12 SRT,
11/12 ASS, 6/8 SSA, 3/3 SMI, 2/2 SUB, and 2/2 VTT. The remaining 3 ASS/SSA
samples were rejected by structural preflight before subtitle text was sent.
This targeted replay is useful coverage, not a claim that all 2,196 new members
were translated end-to-end.

Focused safety, document-adapter, pipeline, lossless ASS writer, manual ELRC,
corpus audit and report-audit tests pass: **104 passed**. The full repository
test suite was not rerun in this audit.

## Explicit remaining work

- The remaining 15 v4 ASS/SSA parser/source differences need individual
  structural classification; do not bypass or relax the lossless writer.
- The other 2,157 members of the five new archives were not all replayed
  through translation. Do not infer complete runtime coverage from a stratified
  sample or hash verification.
- Single-file, batch, recursive-folder and extracted-video-track ingress
  equivalence remains unverified. Every route must still terminate at the same
  production pipeline and produce the same safe result contract.
- Unknown `.smi`, `.srt`, `.ssa`, `.sub`, and `.txt` reports require review;
  unknown/binary inputs stay unchanged or rejected.
- Keep `.ytt`, `.scc`, `.stl`, `.cap`, and `.rt` unsupported until each format
  has its own parser, lossless writer and provider-boundary integration tests.
