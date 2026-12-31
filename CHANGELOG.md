# Changelog

## Unreleased

### Fixed

- Both daily briefs now keep valid stories when another story fails validation. One optional repair request covers only rejected items that match an original URL. Each replacement is checked again.
- A readable core `items` list lets the broad news pass proceed even if no core story survives. Initial provider failures, truncation and unusable responses still stop the broad pass.
- English and Mandarin editors handle unusual whitespace, paired bold markers and inline financial comparisons. Validation warnings report the field and reason without quoting the draft.

## v1.0.0 · First public edition

- Publish independent US and China/Hong Kong daily briefs in English or Mandarin. Rank events by systemic risk, fundamental revisions and forward signals.
- Calculate funding spreads, reserve ratios, cross-asset moves and assessment labels in Python. Retain observation dates and mark data gaps.
- Compile a weekly report with 13 six-point sparklines, two SVG figures, evidence-linked stories and research notes. Validate editorial fields and retry only the rejected parts.
- Deliver daily issues via SMTP, Resend, Telegram or Discord. Send the weekly PDF by SMTP.
- Coordinate an optional Cloudflare Worker with serialized GitHub Actions runs and delivery receipts. Block automatic retries when the outcome is uncertain.
- Ship a reproducible offline demo with two four-page PDFs and two HTML briefs. All prices, events and article text in these samples are synthetic.
- Keep schedules and report archives opt-in. Pin Actions and Python dependencies, verify downloaded tools, isolate delivery credentials and restrict credential-bearing endpoints.
