# OpenSubtitles 01: literal editorial reference disposition (v1)

## Scope and provenance

This resolves the two `unclosed_markup_candidate` spans recorded by
`OPENSUBTITLES_01_SCAN_V1.md`; it does not complete folder 01. Both observations
are on decoded line 32 at offsets 956–986 and have the same surface SHA-256,
`7d4799fe2e575982951ffcc0ec923d34de9a76a34b29b0cd78579108cdb112e5`.
The containing decoded source files have SHA-256 values
`a14627b8eb44e703e9845a9a30ef532c15ce4f85bc3827a1b0266517ce99db2a` and
`115eb3923dd491150051ed26af8a657c6a1eae71b892e3911c1e7203b41ad524`.
They were found in the two already documented OpenSubtitles archives:

- `01_opensubtitles_105subs.zip`, archive SHA-256
  `493333c665d3dc11b6c55c4ea4cfea59bfbbd8ea02f50c89482d53c28612e6b1`
- `01_opensubtitles_wave2_105subs.zip`, archive SHA-256
  `f2200ea514badfa6e4128d9d8c44a04c7449a085d170a4709b28b66daf748d65`

The raw source phrase is intentionally not copied into this note. Direct local
inspection of the hashed source rows shows the same closed angle-bracketed form
in both files: a Turkish possessive book/title name followed by a numeric
chapter-and-verse range. The apostrophe is part of the title, and the final
`chapter:verse-range` is reference metadata. It is not a well-formed HTML tag;
treating it as markup (or as malformed markup) would hide translatable title
text. Repetition with identical source and surface hashes corroborates the
interpretation, but does not establish a general angle-bracket grammar.

## Disposition and runtime behavior

- Narrow recognition requires a closed `<...>` wrapper, an apostrophe in the
  title, and a final numeric `chapter:verse` or `chapter:verse-range` value.
- Only the title is submitted to the translator. The opening/closing delimiters,
  intervening separator, and numeric reference remain exact local source spans.
- Rebuild preserves the original wrapper and reference; malformed or unmatched
  forms remain fail-closed. Ordinary markup handling is unchanged.
- The scanner now classifies the title as `translatable_text`, and the wrapper
  and reference as `identified_code`, instead of reporting this evidence as an
  unclosed-markup candidate.

This rule is intentionally limited to the observed editorial-reference shape;
it does not infer that arbitrary angle-bracketed text is dialogue or a title.
No corpus dialogue or member name is committed. Synthetic regression tests use
an unrelated title.

## Remaining 01 code-family reconciliation

The final direct rescan emitted 13 normalized signatures across the same 210
archive members. Counts below are from that unmanifested rescan, not a new
manifest claim. The matching original batch was already checked against the
source index and V11 manifest in the initial report.

| Observed code family | Occurrences | Provider / reconstruction disposition |
|---|---:|---|
| SRT cue identifiers and cue timestamps | 157,212 / 157,213 | Document structure only; preserved locally byte-for-byte. |
| `<b>` / `</b>` | 968 / 968 | Markup stays opaque; enclosed verified text is translated and restored in place. |
| `<i>` / `</i>` (including one uppercase open form) | 6,040 / 6,010 (+1 uppercase open) | Same opaque markup mechanism; tag spelling and order remain source-authored. |
| `<font>` / `</font>` | 1,330 / 1,328 | Full tag/attributes stay opaque; only enclosed text is exposed. |
| Encoded text entities | 11 | Exact entity spelling remains local/opaque; no control text is sent. |
| Inline URL literals | 48 | Newly recognized as opaque; surrounding visible words remain translatable, URL spelling is restored locally. |
| Editorial-reference delimiters / numeric values | 4 / 2 | Newly split: title text only is sent; wrapper and chapter/verse are restored locally. |

These signatures map to existing document/safety mechanics, with new
mechanisms for editorial references, local URL preservation, per-character cue
rows, and missing/ambiguous timing boundaries. The table is a behavior
reconciliation for the final direct rescan, not a corpus-wide result.

## Verification

- Re-scanning both exact-hash archives after the rule change covered 210 members,
  recognized SRT only, and emitted zero candidate signatures (12 normalized
  inventory entries). The direct invocation had `COVERAGE=unverified_inputs`
  because it did not pass a manifest; the earlier v1 scan independently
  established manifest-complete coverage for these same 210 members.
- `tests/test_subtitle_safety.py`: provider sees title only; generated title is
  restored inside the exact source wrapper/reference; control spans match.
- `tests/test_scan_subtitle_codes.py`: the same narrow form partitions cleanly;
  title payload is not serialized in the privacy-safe report; non-matching and
  malformed forms retain conservative behavior.
- Targeted verification: `python3 -m pytest -q tests/test_subtitle_safety.py
  tests/test_scan_subtitle_codes.py` — 61 passed.

## Remaining boundary

Only these two candidate spans from the first 210-file OpenSubtitles batch are
resolved here. The other files/archives in `01_opensubtitles` still need a
source-folder completeness check and sequential evidence review before folder
01 can be marked complete.
