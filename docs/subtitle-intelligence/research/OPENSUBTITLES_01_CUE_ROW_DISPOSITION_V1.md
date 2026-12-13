# OpenSubtitles 01: multi-row per-character cue disposition (v1)

## Source context

A second issue was found while reviewing the unclassified/out-of-cue spans in the
same first OpenSubtitles archive batch. In the hash-identified member
`a14627b8eb44e703e9845a9a30ef532c15ce4f85bc3827a1b0266517ce99db2a`
(archive SHA-256
`493333c665d3dc11b6c55c4ea4cfea59bfbbd8ea02f50c89482d53c28612e6b1`), one
valid SRT cue contains a positioned/styled ASS override followed by four
single-letter physical rows (decoded lines 692–695, offsets 18245–18313). The
source text is deliberately not copied here. Additional isolated letters later
in the same area are outside a valid cue and remain untouched by the document
adapter.

The observed arrangement is not enough to infer whether the lettering is a
sign, logo, or another visual treatment. Its per-character layout and position
control make ordinary sentence translation unsafe. This is a cue-level
presentation candidate, not a new subtitle code or a semantic claim about the
letters.

## Runtime mechanism

`subtitle_safety.is_per_character_typesetting` evaluates all visible chunks
across one cue's physical rows. When there are at least four alphabetic chunks
and every chunk is at most two characters, the SRT document adapter skips the
whole cue. This closes a gap that per-row protection could not detect: each
single-letter row was individually passed as ordinary text even though the
combined cue was per-character typesetting. Source lines, ASS styling, timing,
and row layout remain byte-preserved; no fragment from that cue reaches the
provider. The same cue-level guard is used by the loose-SRT recovery route.

The rule is intentionally conservative. It does not attempt to reconstruct or
translate the visual phrase, and it can skip unusually short, intentionally
multiline dialogue. Human review or a richer layout-specific adapter is needed
to support those cases safely.

## Verification

- Synthetic SRT regression: a normal cue is translated, while an adjacent
  styled four-row per-character cue is omitted from provider input and remains
  exact in output.
- Local source check: the document route was run against the hash-identified
  source member with a no-op spy. The cue-level per-character skip reason was
  recorded, and none of the four isolated letter chunks appeared in provider
  input. No source line or member name is stored in test fixtures or logs.
- The generic SRT document, safety, and scanner tests plus the full suite are
  recorded in `IMPLEMENTATION_PROGRESS.md`.

## Adjacent cue timing rows and malformed timing-like payloads

A fresh scanner pass initially exposed 132 timing-arrow rows as payload
candidates. Source-context inspection showed these were valid SRT timestamps
for subsequent cues in blocks where the blank separator was omitted (130 rows
in one member and one each in two others). The old block parser could treat a
later cue's timestamp and identifier as text belonging to the first cue. The
SRT adapter now detects multiple valid time rows in a single block and routes
the whole file through the lossless loose-SRT splitter. It splits at each
validated timestamp, keeps numeric cue IDs and all original separators local,
translates only cue payloads, and rebuilds in source order. The scanner likewise
partitions each valid timing row as `cue_timestamp` rather than dialogue.

Hash-identified source replays with a no-op spy confirmed the original bytes
were unchanged and zero timing-arrow fragments were submitted; one irregular
member was split into 360 cues, and another into 1,098. A final post-fix 210-member
rescan reported 13 normalized signatures (including inline URL literals), SRT
only, and zero candidate signatures. That direct invocation was unmanifested; the earlier v1 manifest
scan remains the source-coverage authority.

A distinct malformed time-arrow shape (including colon-millisecond and
short-field forms) is also fail-closed if it appears inside a cue payload; the
scanner classifies it as a candidate, and synthetic document/safety/scanner
tests verify that the affected cue is not submitted and source markup remains
local. Exact source rows are not copied here.

The same context review found a source-site URL among SRT payload candidates.
URL literals are now opaque in both runtime protection and the scanner: visible
words around a URL remain translatable, while the URL is restored byte-for-byte.
The final scan contains 48 such occurrences, and a hash-identified source
replay confirmed that no URL-like fragment reached the provider.

## Remaining OpenSubtitles 01 work

The source folder has exactly two archives and all 210 members have an earlier
manifest-validated scan. All 37 initial `unclassified_text` spans are now
dispositioned in `OPENSUBTITLES_01_UNCLASSIFIED_REVIEW_CHECKPOINT_V1.jsonl`: 18
whitespace separators, nine no-timing source rows preserved, one numeric cue ID,
four malformed timing-related rows, two orphan markup rows, and three other
context-bound spans. No pending context cursor remains. The full suite and provider-boundary replay are recorded, but the final scanner rescan is still unmanifested. Folder 01 cannot advance until the updated scanner is rerun against the checked V11/source manifest and the manifest coverage is verified; this does not complete any later source folder or the wider research sequence.
