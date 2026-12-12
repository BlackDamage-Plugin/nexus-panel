# Real-corpus W16 source-index scan (v1)

## Provenance and scope

The user-shared Drive real corpus includes source index
`MANIFEST_SUBTITLE_INDEX.csv` (Drive file ID
`1JdQ0MEQRDopENOShQfMn0iV63RIktEM8`; SHA-256
`7b1a4c44c862cd429cf383b24f0d6c2033b0598b8f7c295a0c4fbdb919c5b44b`). The
index declares 53,644 rows. This pass scanned only seven W16 archives (3,966
unique subtitle members), not all 53,644 records.

| Archive | Drive file ID | SHA-256 |
|---|---|---|
| `64_w16_ytssubs_en_a_584subs.zip` | `1XCKX9jh6goSL_kPZ85dEKDPe0NSdYACt` | `5240c8c57ac824290934204652144354f0d98d08bb3ebd3d5d9e2cc87380517c` |
| `64_w16_ytssubs_en_b_675subs.zip` | `1sOk5kD-bnCuDY1zwtBiFynwy53ydipTd` | `24d8568da5d2d2105d900cc1ca1d7cb5faa8b406e91285df1f972bd963aa34b3` |
| `65_w16_sc_anime_muxes_342subs.zip` | `1jntq1R1kCfK5US0yXGF7kVFJBZC_xb2w` | `30e156fd3cc0cb0cb66881f17735e3c871777c7a17efce8f77af09541e0330a6` |
| `65_w16_sc_boutique_bluray_277subs.zip` | `1V7IzFp05EXMvCkFpR4If5djYHHJSDM6h` | `01a507d34487d005107625a6aa0c8a18ce425ee22b3d7a7c2f7a229bd5e1a52b` |
| `65_w16_sc_niche_platforms_478subs.zip` | `1I_2JicZayEYwDn3rEYfvnbL7iwnptyWU` | `3b5aaa4743d2e04cdc8f62093ef619782445a64638b98058f3e21887611562a5` |
| `66_w16_fresh_movies_os_tsdb_610subs.zip` | `1DKuM6EKslrQQimR6B5JHahqN6Ksli23_` | `c6ce981819e5c16c60c46d581d58bd8816d18ce5658cb82412063a133e7c40f1` |
| `66_w16_gestdown_deep_s8_1000subs.zip` | `1LlCGAefZmccItDDB_F6_CArIAt_qIMeB` | `c642acaba872b517a25fbacf54d8793df577b7b3423aaca92b99074297a41b47` |

Every subtitle member hash and byte count matched the source index; no duplicate,
unmatched, or size-mismatch members were found. A source-hash-only JSONL subset
manifest is
`google_drive/NEXUS_W16_64_66_SOURCE_SHA256_MANIFEST_V1.jsonl` (SHA-256
`48196d23cbe97a608772f6edec0677f7453c16661fed88212ad0210dc244ca5a`). Its
status is intentionally `SOURCE_SHA256_RECONCILED`, not the stronger
`CHECKED_LINE_BY_LINE` status. The scan's `source_index_complete` label means
all 3,966 unique hashes in this subset were present; it does **not** mean the
entire 53,644-row source index was scanned.

## Output and partition counts

Schema v4 privacy-default artifacts:

- `google_drive/NEXUS_W16_64_66_CODE_TEXT_SPANS_V1.jsonl.gz`
- `google_drive/NEXUS_W16_64_66_CODE_TEXT_INVENTORY_V1.jsonl`

All 3,966 per-file partitions are complete; missing hashes and non-indexed
members are both zero. Raw text, raw code surfaces, archive paths, and member
names are absent. The family inventory has 40 normalized rows; exact span
hashes and offsets remain in per-file code/candidate findings.

| Detected format | Files |
|---|---:|
| SRT | 3,926 |
| ASS/SSA | 19 |
| MicroDVD | 13 |
| SAMI | 5 |
| SubViewer2 | 1 |
| Unknown `.srt` | 1 |
| Unknown `.txt` | 1 |

Six `.sub` files matched SRT timing syntax. All 13 MicroDVD `.sub` files and one
SubViewer2 `.sub` file were classified separately. Encodings detected were
UTF-8 2,692; UTF-8 with BOM 1,051; CP1254 216; Latin-1 5; CP1252 2. Both CP1252
files are SRT. The automatic SRT adapter now tries CP1252 only when strict
CP1254 decoding fails; a regression test covers a representative unambiguous
CP1252 case and verifies byte-preserving output. When both legacy decoders could
succeed but disagree, this adapter still cannot infer the source encoding; that
ambiguity remains a fail-safe boundary rather than a frequency-based guess.

The disjoint segment totals are:

| Classification | Segments | Decoded characters |
|---|---:|---:|
| `identified_code` | 8,670,660 | 134,608,281 |
| `translatable_text` | 5,980,252 | 131,991,086 |
| `visible_text_special` | 4 | 20 |
| `candidate_code` | 3,685 | 31,586 |
| `unclassified_text` | 2,547 | 80,014 |
| `document_separator` | 18,002,434 | 34,143,495 |

Candidate findings are not runtime rules. They consist of 2,966 generic
code-shaped spans in the one unknown `.txt`, 400 unknown markup tags in SAMI,
152 unknown markup tags and 140 unclosed-markup candidates in SRT, 21 candidates
in the unknown `.srt`, and six unbalanced ASS braces. All remain review-only.

## Two unresolved inputs

- The `.srt` source hash
  `3540f0c9ddab1e8266cd347ed8567c881f0b46790668e28402b0366c853c9c49`
  (source-index global row 49,998) has 15 lines but no recognized SRT timing
  signature. It stays `unknown(.srt)` with candidate/unclassified spans; no
  dialogue is inferred.
- The `.txt` source hash
  `45a42ce18714c644b13e26a0ffc53241e083ae04dab7a83e5daf8ab346ccd696`
  (global row 50,785) has 1,483 lines and no recognized subtitle format. Its
  payload remains unclassified; the 2,966 code-shaped candidates are not
  promoted or treated as dialogue.

This W16 pass is a targeted later-wave sample to exercise formats and encodings.
The sequential source-folder-01 pass is separately recorded in
[`OPENSUBTITLES_01_SCAN_V1.md`](OPENSUBTITLES_01_SCAN_V1.md). Neither pass is a
complete scan of the Drive folder or a precision/recall evaluation.
