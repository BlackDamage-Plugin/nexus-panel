# W13 source groups 53–54: code/text extraction (v1)

**Scope:** four archives, 1,841 archive-member occurrences total. Each archive matched source-index content hashes/bytes and V11 checked-manifest encoding/line counts. Each also matched its WAVE13 reviewer record's sorted-hash-set Merkle and, where present, independent line-count check. All scans completed with complete partitions and `manifest_complete` coverage. These are source/automated scan results, not a replacement for a human quality review or proof of extra Drive scope.

## Group 53

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Archive.org SubRip/VTT | `1ghD0v1kM5Ri7XUuD-jsn3nQJMsrujr82` | `641df8be17f6c6d24e16fb26f2980e9076ebdad98f12d6be6dc9142cc5a95e14` | 133 / 133 | 87 WebVTT, 46 SRT | 133 UTF-8 with BOM | 7 |

Segment character counts: 24,089,712 identified code; 18,582,321 translatable text; 32,420 visible-special; 107,969 candidate code; 628,732 unclassified; 1,273,943 separators. The large candidate count includes 7,241 unknown WebVTT markup candidates. Candidates remain unreviewed and are not translation rules.

## Group 54

The three archives contain 1,708 member occurrences but only 1,663 distinct source-index hashes. There are 45 repeated hashes across archives (3 anime/bluray, 13 anime/web-download, 29 bluray/web-download). The union exactly matches all 1,663 source-index hashes; each archive has no internal duplicate member hashes. This is repeated archive membership, not missing coverage.

| Archive label | Drive file ID | Archive SHA-256 | Files / complete partitions | Formats | Encodings | Signature rows |
|---|---|---|---:|---|---|---:|
| Anime | `1d3ggBd_MIjET5JkyRNi6BeHZVXnZjCht` | `34926406102217672b98c9900bf5fd8e82a289484d381e6c034fa42175652a49` | 222 / 222 | 222 SRT | 222 UTF-8 with BOM | 5 |
| Blu-ray | `1WRCw6KO5bYYVa5RnhIzT-KB_RgZyu81D` | `920e24f8c3070c6a142e88056d8142c0404853a94d6bdc7d275c1e9ba2862bfd` | 711 / 711 | 709 SRT, 1 unknown `.srt`, 1 SAMI | 711 UTF-8 with BOM | 8 |
| Web-download | `1UFsg_2-8jvS71Rwls827teJ8t80rvJWt` | `5cc3d5b0117f5cee7a4afb1d992dbdd432eb946638317f2649c7305909052505` | 775 / 775 | 774 SRT, 1 unknown `.srt` | 775 UTF-8 with BOM | 6 |

| Archive | Identified code chars | Translatable text chars | Candidate code chars | Unclassified text chars | Separators |
|---|---:|---:|---:|---:|---:|
| Anime | 5,299,330 | 5,132,322 | 6,524 | 4,388 | 1,018,737 |
| Blu-ray | 23,598,556 | 23,146,541 | 3,696 | 50,239 | 5,544,512 |
| Web-download | 19,372,357 | 18,760,458 | 4,905 | 9,383 | 4,365,011 |

Unknown `.srt` rows remain unknown. Candidate markup and unknown candidates are quarantined; no inventory item was promoted to a runtime rule. Source manifests, sanitized verifier JSON, compressed spans and inventories are in ignored local `google_drive/NEXUS_53_*` and `NEXUS_54_*` artifacts. This prose excludes subtitle dialogue and member filenames.
