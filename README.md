**English** · [简体中文](README.zh-CN.md)

# FirstTape

[![CI](https://img.shields.io/github/actions/workflow/status/NaiL00ng/FirstTape/ci.yml?branch=main&label=CI)](https://github.com/NaiL00ng/FirstTape/actions/workflows/ci.yml)
[![License · MIT](https://img.shields.io/badge/License-MIT-236454)](LICENSE)
[![Python · 3.11](https://img.shields.io/badge/Python-3.11-346998?logo=python&logoColor=white)](requirements-weekly.txt)
[![Typst](https://img.shields.io/badge/Typst-0.15-247785?logo=typst&logoColor=white)](templates/weekly_common.typ)
[![Cloudflare Workers](https://img.shields.io/badge/Cloudflare-Workers-a84e13?logo=cloudflare&logoColor=white)](watchdog/worker.mjs)
[![Bilingual · EN/ZH](https://img.shields.io/badge/Bilingual-EN%20%2F%20ZH-1B365D)](src/language.py)

*A primary-source-first, serverless bilingual financial research & publishing engine.*

FirstTape turns filings, official releases and market observations into two weekday briefs and a Sunday research report. Every quoted number in a table has a Python calculation behind it. Readers can follow a headline back to the evidence behind the story.

<table>
  <tr>
    <td align="center" valign="top" width="50%">
      <a href="examples/weekly-digest-en-demo.pdf"><img src="docs/assets/weekly-en-p1.png" width="100%" alt="FirstTape synthetic weekly overview with 13 six-point sparklines and six funding indicators"></a><br>
      <sub><strong>Fig. 1 · Weekly overview</strong> — 13 assets and USD liquidity</sub>
    </td>
    <td align="center" valign="top" width="50%">
      <a href="examples/weekly-digest-en-demo.pdf"><img src="docs/assets/weekly-en-p2.png" width="100%" alt="FirstTape synthetic 26-week liquidity panel, weekly returns and three Treasury curves"></a><br>
      <sub><strong>Fig. 2 · Weekly charts</strong> — Funding pressure and Treasury yields</sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/assets/daily-en-demo.png" width="800" alt="Synthetic US daily brief with a seven-row macro liquidity table, a SOFR − IORB alert and L1 systemic risk, L2 fundamentals and L3 watchlist stories"><br>
  <sub><strong>Fig. 3 · US daily brief</strong> — A liquidity alert and L1–L3 market news</sub>
</p>

**Open a synthetic issue** · [English PDF](examples/weekly-digest-en-demo.pdf) · [中文 PDF](examples/weekly-digest-zh-demo.pdf) · [English HTML](examples/daily-brief-en-demo.html) · [中文 HTML](examples/daily-brief-zh-demo.html)

The sample week is fictional. In it, the two-year yield falls 9 bp while the ten-year rises 2 bp. Look for the resulting 11 bp steepening in the first table, the yield curve and the research notes. Every demo page is marked **SYNTHETIC DEMO**. Sample headlines link to an explanation inside the publication. Open the English HTML brief to see SOFR − IORB rise from +4 to +6 bp and trigger the +5 bp alert below the funding table. The L1 and L2 cards carry an `[Official]` label and separate **Facts & Data** from **Implications**, while the L3 research brief credits Orchard Lab.

[Build the demo](#build-the-demo) · [Configuration](#configuration) · [Operations](#operations) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md)

## Build the demo

Start in the repository root with CPython 3.11 and [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC) installed. On Ubuntu, install `fonts-noto-cjk`. Setup downloads dependencies once. Generation works offline without keys, a model, a separate Typst installation or a delivery account.

**1. Create an isolated environment.** On Windows use `.\.venv\Scripts\Activate.ps1` in place of the second line.

```sh
python -m venv .venv
source .venv/bin/activate
```

**2. Install the locked wheels.** The weekly lock includes daily dependencies and the Typst Python binding.

```sh
python -m pip install --only-binary=:all: --require-hashes -r requirements-weekly.txt
```

**3. Generate and validate all six files.**

```sh
python scripts/generate_demo.py
```

The [generator](scripts/generate_demo.py) stages four samples in `examples/` and two 216 dpi cover images in `docs/assets/`. It checks both four-page PDFs, vector paths, links, page boundaries and languages. The seed and editorial copy are fixed. Fonts can affect rendering across systems.

## What runs

| Edition | GitHub Actions · UTC | Optional check · UTC | Output |
| --- | --- | --- | --- |
| [US daily](.github/workflows/daily_brief.yml) | Mon–Fri 12:17 | 12:47 | Funding table, filings and market events |
| [China/Hong Kong daily](.github/workflows/daily_brief_cn.yml) | Mon–Fri 01:23 | 01:53 | Money markets, official releases and issuer disclosures |
| [Weekly Digest](.github/workflows/weekly_digest.yml) | Sun 21:17 | 21:47 | PDF attachment and a short email introduction |

The clocks stay on UTC. New York shifts by an hour at daylight saving time. The weekday schedules include exchange holidays. Each market has a separate edition date, concurrency group and deduplication history.

**Daily briefs.** Both weekday editions open with a funding table calculated in Python. The seven US indicators are SOFR, IORB, their spread, the Treasury General Account (TGA), ON RRP, bank reserves and overnight Treasury repo (an SRF proxy). The six China/Hong Kong readings cover FDR007, USD/CNY central parity, the 10-year CGB yield, the PBoC overnight reverse repo rate, FDR007 minus that rate and net overnight reverse repo injections. The English edition converts net injections from `亿元` to `CNY bn` by dividing by 10. L1 and L2 distinguish reported facts from possible market effects, with the source linked in each headline.

The core pass reviews up to 40 candidates, including filings from SEC EDGAR, CNINFO and HKEX, plus central bank and regulatory releases. A second pass checks broader news against selected events and requires attribution for secondary reporting. If it fails, readers still get the core brief. Each issue groups up to 15 stories into L1 systemic risks, L2 fundamental changes and L3 watchlist signals. On Mondays the usual 26-hour window expands to 74 hours for core sources and 72 for broad news. URL history expires after 14 days.

**Weekly Digest.** FirstTape provides automated broadsheet-grade PDF publishing with a seven-day editorial window and a Sunday 21:00 UTC cutoff. The opening tables cover 13 assets and six funding indicators. The next page pairs a 26-week liquidity panel with weekly returns and three yield curves. News and longer research notes follow. The two demo issues each fit four pages. Live copy can paginate naturally. Weekly URL history is independent and retained for up to 365 days, subject to cache eviction.

## Design

| Engineering choice | What it changes |
| --- | --- |
| **Deterministic-Probabilistic Hybrid** | [Python](src/weekly/metrics.py) aligns dates and units and calculates spreads, returns and [signals](src/weekly/rules.py). The model edits prose. It cannot set a table value or change a chart. |
| **Evidence-Grounded Guardrails & Targeted Repair** | [Daily validation](src/summarizer.py) binds stories to source URLs, checks numbers, attributes secondary reporting and [repairs rejected core stories](#when-daily-stories-are-missing). The [weekly editor](src/weekly/editorial.py) checks units, quotations and direction, then can repair just the rejected fields. |
| **Publication-Grade Typst PDF Engine** | [Typst](templates/weekly_common.typ) reads JSON as data and draws six-point area sparklines. [Matplotlib](src/weekly/charts.py) supplies two vector figures. Closed sessions carry the last close forward on the chart. |
| **Self-Healing Serverless Watchdog** | An independent [Worker](watchdog/worker.mjs) checks run state and delivery receipts. It can request a missing issue once and uses a per-edition [24-hour Resend idempotency key](https://resend.com/docs/dashboard/emails/idempotency-keys) for alerts. |

```mermaid
flowchart LR
  A[GitHub Actions] --> B[Fetch and deduplicate]
  B --> C[Python metrics and rules]
  B --> D[Editorial evidence]
  D --> E[LLM and validators]
  C -->|weekly facts and signals| E
  C --> F[Daily HTML or weekly Typst PDF]
  E --> F
  F --> G{Authorized live edition?}
  G -->|no| P[Preview only]
  G -->|yes| H[Reserved delivery]
  H -->|confirmed| J[Receipt and URL cache]
  W[Optional Worker] -. inspect runs and receipts .-> J
  W -. missing edition only .-> A
  S[Offline demo] -->|synthetic inputs and copy| T[Local samples only]
```

## Configuration

The demo needs none of these settings. For live data, use process environment variables or copy [the blank template](.env.example) to a local `.env`. Keep it private. Existing process variables take precedence. [GitHub Actions secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) and repository variables are separate from your workstation.

### Language and location

| Variable | Default | Configuration |
| --- | --- | --- |
| `US_BRIEF_LANGUAGE` | `Mandarin` | [config.yaml](config.yaml) |
| `CN_BRIEF_LANGUAGE` | `Mandarin` | [config.cn.yaml](config.cn.yaml) |
| `WEEKLY_DIGEST_LANGUAGE` | `Mandarin` | [src/weekly/config.py](src/weekly/config.py) |
| `REPORT_LOCATION` | `Global` | [src/weekly/config.py](src/weekly/config.py), display label only |

The only language values are `English` and `Mandarin`. Surrounding whitespace and letter case are normalized. Aliases such as `en` and `zh` are rejected. In Actions, an explicit manual `language` choice overrides the matching repository variable, then the file default applies. A blank manual choice keeps that default chain. The location label never changes the clock.

```powershell
$env:US_BRIEF_LANGUAGE = 'English'
$env:CN_BRIEF_LANGUAGE = 'Mandarin'
$env:WEEKLY_DIGEST_LANGUAGE = 'English'
$env:REPORT_LOCATION = 'Global'
```

### Keys and delivery

| Scope | Names | Use |
| --- | --- | --- |
| US data · Secrets | `FRED_API_KEY`, `SEC_USER_AGENT` | [FRED key](https://fred.stlouisfed.org/docs/api/api_key.html) for the US daily table. Identify your application and contact address for [EDGAR](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). Weekly data uses public series and can use the SEC header. |
| Model · Secret | `LLM_API_KEY` | Required for live editorial output. Choose an expiring key with a budget. |
| Model · Variables or Secrets | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL` | Daily supports `openai`, `gemini` and `anthropic`. Weekly requires OpenAI-compatible Chat Completions with strict JSON Schema. The default OpenAI model is `gpt-6.2-sol`. Use a model your account supports. Secrets take precedence for these settings. |
| Reasoning · Variables | `DAILY_REASONING_EFFORT`, `WEEKLY_REASONING_EFFORT` | `low`, `medium` or `high`, default `medium` for compatible reasoning models. |
| Email · Secrets | `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_TO`, optional `EMAIL_FROM` | SMTP delivers both daily issues and the weekly PDF. Use a dedicated app password. Commas separate multiple recipients. |
| SMTP · Variables or Secrets | `SMTP_HOST`, `SMTP_PORT` | Defaults to `smtp.gmail.com` and implicit TLS on `465`. Port `587` uses STARTTLS. |
| Daily email alternative · Secrets | `RESEND_API_KEY`, `EMAIL_TO`, `EMAIL_FROM` | Use a verified sender. SMTP takes precedence. Legacy `RESEND_TO` and `RESEND_FROM` are accepted as fallbacks. |
| Extra daily channels · Secrets | `TELEGRAM_BOT_TOKEN` with `TELEGRAM_CHAT_ID`, or `DISCORD_WEBHOOK_URL` | Complete pairs activate automatically. All configured channels must succeed before daily URL state advances. Deadline notices need email. |
| Operations · Variables | `ENABLE_SCHEDULED_DELIVERY`, `PUBLISH_REPORTS` | Both are off unless explicitly set to `true`. The first permits schedules and dated backup deliveries. The second permits short-lived report artifacts, including real source material. |

Use a separate private deployment repository for live delivery. The daily and weekly workflows share model credentials. If you change the daily provider, make sure the weekly job still has a compatible model, key and endpoint before enabling schedules. Edit the **Example watchlist** entries in the two YAML files. Preserve quoted CIKs and verify issuer identifiers with the exchange.

### Live-data previews

These commands **access external sources**. The first two skip the model. Weekly preview uses extracts without a model key or calls the configured model if present.

```sh
python -m src.main --dry-run --no-llm
python -m src.main --config config.cn.yaml --dry-run --no-llm
python -m src.weekly --dry-run
```

Local reports go under `output/`. Leave `dry_run=true` in **Actions → Run workflow** to preview without delivery credentials, receipts or URL-cache writes. A daily preview without a model key shows candidate statistics. The demo is the only offline path. With `PUBLISH_REPORTS=true`, Actions retains preview Markdown or weekly PDF/JSON artifacts for 14 days. Review licenses and repository visibility first.

## Operations

1. Keep both switches off while reviewing sources, sample output and credentials. Use the `main` branch. Manual live dispatch is a separate operator action. A daily `test_delivery=true` requires `dry_run=false` and a blank date and **sends a real test email**.
2. For scheduled delivery, set the GitHub repository variable `ENABLE_SCHEDULED_DELIVERY` to `true`. The job uses `github.repository`. A fresh fork skips scheduled jobs. Automatic delivery closes two hours after each slot. A late run may send one delay notice instead.
3. Optionally add the [Watchdog](watchdog/wrangler.toml.example) in your own Cloudflare account. Use a unique Worker name. Replace `OWNER/REPO` with your deployment repository. Give `GH_TOKEN` fine-grained Actions read/write access to that repository only. Store Worker secrets separately. The following PowerShell sequence deploys a disabled Worker first. Run the final command only when both sides are ready.

```powershell
if (!(Test-Path watchdog/wrangler.toml)) { Copy-Item watchdog/wrangler.toml.example watchdog/wrangler.toml }
npm ci --prefix watchdog --ignore-scripts
Set-Location watchdog
$env:GITHUB_REPOSITORY = 'OWNER/REPO'
npx --no-install wrangler login
npx --no-install wrangler deploy --var "GITHUB_REPOSITORY:$env:GITHUB_REPOSITORY" --var "ENABLE_SCHEDULED_DELIVERY:false"
npx --no-install wrangler secret put GH_TOKEN
npx --no-install wrangler secret put RESEND_API_KEY
npx --no-install wrangler secret put EMAIL_TO
npx --no-install wrangler secret put EMAIL_FROM
npx --no-install wrangler deploy --var "GITHUB_REPOSITORY:$env:GITHUB_REPOSITORY" --var "ENABLE_SCHEDULED_DELIVERY:true"
```

Use one alert recipient. For Discord-only alerts set `ALERT_WEBHOOK_URL` instead of Resend credentials. Resend has priority. Without an alert provider, failures appear only in Worker logs. Keep the deployment bindings in your ignored local configuration or pass them on **every** deploy. Verify all three triggers against the table above.

### When daily stories are missing

Both daily briefs validate each story separately in English and Mandarin. The editor normalizes spacing and paired bold markers in prose, so comparisons such as `growth > 1%` survive validation. Source URLs must still match exactly.

| What happened | What the brief keeps |
| --- | --- |
| One or more core stories failed validation | Valid stories stay in place. Call 1 can make **one extra request** for all rejected stories with a matching source URL. It sends only their source material and validation details. Each replacement must pass the same checks. |
| Call 1 returned an `items` list, but nothing qualified | Call 2 can still cover broader news if time and sources permit. A failed repair never discards accepted stories. |
| The initial request failed, timed out, was truncated or returned no usable `items` list | The broad pass is skipped. Look for `reason=core_failure` in the run log. |

In **Actions**, open the daily run and search for `call=Call1` or `call=Call2`. Validation warnings identify the field, item index and reason without printing draft text. Compare `repair_requested`, `repaired` and `dropped` in the Call 1 summary. A `-sent` receipt confirms delivery even when coverage was partial.

### A missing issue

Look for `delivery-<market>-<YYYY-MM-DD>-sent`, then the corresponding `-attempt` and any `-late-*` receipts. A successful receipt ends the check. Active work gets time to finish. Missing receipts plus proof of a pre-delivery failure may authorize one backup. Ambiguous delivery, incomplete job metadata and expired matching markers block automatic resends. Check the provider log before intervening. A weekly `recover_run_id` applies only to a verified failed upload with SMTP skipped, on a new undated manual run. Never erase an attempt to force a retry.

## Acknowledgments

Special thanks to **OpenAI’s ChatGPT** and **Google’s Gemini** for their outstanding and indispensable contributions to FirstTape.

## Data licensing and investment disclaimer

The offline generator uses [PyMuPDF](https://github.com/pymupdf/PyMuPDF#license-and-copyright) for PDF checks and thumbnails. Its licensing terms are separate from FirstTape’s MIT license. The samples embed subsets of [DejaVu Sans](https://dejavu-fonts.github.io/License.html) and [Noto Sans](https://github.com/notofonts/noto-cjk/blob/main/Sans/LICENSE). Review the applicable terms before bundling tools or fonts with your distribution.

> **The [MIT license](LICENSE) covers FirstTape code and original material.** Market data, news, filings, logos, third-party software and fonts remain subject to their respective terms. Access to a public URL does not grant redistribution rights. Check each provider's terms for automated access, model processing, storage, publication and commercial use. Avoid publishing live reports without permission.
>
> Synthetic samples are fictional. Live reports may contain stale data, omissions and model errors. Verify primary sources. FirstTape provides research tools and does not provide investment advice, an offer or a recommendation to trade.

[Security and known dependencies](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)
