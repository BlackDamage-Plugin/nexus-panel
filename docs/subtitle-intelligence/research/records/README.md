# Public research records

This directory contains only sanitized, source-cited, reviewed JSON records accepted for long-term research traceability. It does **not** contain all incoming issues, private corpus observations, or executable registry rules.

- One independent finding per `NXS-R-<issue-number>-<two-digit-index>.json`.
- Copy `../templates/research-record.template.json`, replace every example value, cite the GitHub issue, add synthetic positive/negative/malformed fixture IDs, and document the decision.
- Validate with `python tools/validate_subtitle_research_records.py` before opening a PR.
- Records must pass `../schemas/research-record.schema.json`; unknown fields and positive privacy-risk flags fail validation.
- If a finding remains private or cannot be safely sanitized, keep it out of this public directory and coordinate privately with maintainers.

No research records have been accepted into this directory yet. That is intentional; future researchers start with an issue, not a fabricated sample result.
