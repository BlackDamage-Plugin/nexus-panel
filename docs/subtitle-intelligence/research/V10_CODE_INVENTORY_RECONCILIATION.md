# V10 code-inventory reconciliation

## Purpose and source evidence

The V10 catalogue is a heuristic scanner artifact, not a grammar-complete parser.
To make its observations useful without turning every regex hit into a runtime
rule, `tools/build_subtitle_code_inventory.py` transforms catalogue rows into a
path/snippet-free JSONL inventory and assigns each row either a reviewed syntax
family or an explicit candidate/collision status.

Source artifacts (local research workspace):

- `google_drive/NEXUS_PATTERN_CATALOG_FINAL_30367files_v10.jsonl`
- `google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl`

The source manifest reports 30,367 checked file hashes. The catalogue reports
127,825 scanner pattern rows and 178,701,146 occurrences. These are verified
catalogue totals—not a claim that all possible syntax was detected or that all
catalogue classifications are correct.

## Generated, deduplicated inventory

Generated with:

```sh
python tools/build_subtitle_code_inventory.py \
  google_drive/NEXUS_PATTERN_CATALOG_FINAL_30367files_v10.jsonl \
  --manifest google_drive/NEXUS_CHECKED_MANIFEST_FINAL_30367_v10.jsonl \
  --out google_drive/NEXUS_CODE_INVENTORY_FINAL_V10.jsonl
```

The generated inventory contains the 127,825 deduplicated `(source kind,
observed pattern)` rows, frequency and files-seen counts, a pattern hash, a
runtime-family reference where appropriate, and source catalogue/manifest
hashes in its metadata. Current artifact SHA-256:
`17b5a7854c507e7c06d5ea53a13d7107d63e6f1e1383d342067b27f83f67047c`. It omits
example paths, titles, and full subtitle lines. However, unusual
candidate signatures may themselves contain short dialogue-like strings or
speaker names (for example, text misdetected as an angle tag); treat the local
inventory as private research data and review before sharing. It is intentionally
kept with the local `google_drive/` evidence rather than bundled as a 68 MB runtime
asset. The generator and the reviewed family map are versioned in the repository.

### Classification result

| Classification | Unique pattern rows | Meaning |
|---|---:|---|
| `recognized_family_signature` | 2,753 | Observations mapped to a supported syntax family; still parsed in format context. |
| `recognized_markup_family_signature` | 1,379 | Bounded markup vocabulary; context and parser validation remain required. |
| `recognized_parameter_variant` | 27,498 | Observed ASS values/arguments under known tag roots; not individual executable rules. |
| `recognized_prefix_with_text_collision_check` | 34,515 | Recognized short ASS escape prefixes; trailing letters may be dialogue and are not code by assumption. |
| `recognized_structural_signature` | 2 | ASS `Dialogue:` / `Comment:` record structure. |
| `collision_candidate` | 11,411 | Full catalogue token resembles `\\N`/`\\n` plus adjacent text; never promote the entire string as a code. |
| `candidate` | 50,266 | Unknown, malformed, or insufficiently contextualized signatures; quarantined. |
| `content_not_syntax` | 1 | Music glyph family; content policy, not control-code handling. |

The large candidate and collision totals are important evidence: blindly loading
the old catalogue as runtime rules would misclassify dialogue. Candidate status
means no token-specific rule is created. Existing generic parser behavior still
preserves a token inside a recognized control container; outside a supported
context the parser fails closed. The new inventory itself does not change
translation behavior.

## Runtime family map and current mechanics

`data/subtitle_code_families.json` is the compact, versioned map from syntax
families to their current handling. It is descriptive and does not execute
arbitrary patterns. Runtime mechanics remain in reviewed parser code:

- ASS event fields: `processor/pipeline/main.py` plus the declared ASS `Format`
  field parser; only the `Text` payload is considered for translation.
- ASS override blocks, text escapes, markup, malformed controls, drawing and
  karaoke: `subtitle_safety.py`; visible fragments are sent, original opaque
  spans are restored locally, and unsafe cues remain unchanged.
- SRT, WebVTT, SBV and supported legacy text documents (SAMI, TTML/DFXP,
  MicroDVD, SubViewer 2, LRC/ELRC): same-format adapters in
  `subtitle_document.py` preserve document structure and translate only
  validated payload segments.
- SCC and unsupported/binary dialects: reject/fail closed; never use a generic
  plain-text translation fallback.
- ASS detailed tag taxonomy: `ass_tags_database.py`; the runtime still preserves
  whole blocks, so a newly observed tag inside a balanced block does not need an
  unsafe one-off token rule.

The V10 observations were **not** used to add new skip/opaque rules. Existing
mechanics are tested separately. Corpus candidates must pass reproduction,
collision checks, reviewed synthetic tests, and explicit promotion before a
new runtime behavior is added.

## Important limits

- The inventory inherits the original scanner's detection boundaries.
- “Recognized” here means mapped to a family, not proof of semantic correctness
  for every dialect or sample.
- No inventory row stores the full subtitle line or corpus path. Candidate
  pattern strings can still contain short dialogue-like text or names, so keep
  the generated inventory local unless reviewed for sharing.
- A future corpus scan should use the versioned extractor and retain explicit
  unknown/unclassified categories; it must not overwrite earlier evidence.
- Do not report “all codes in subtitles were discovered” from V10 alone.
