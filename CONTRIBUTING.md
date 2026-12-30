# Contributing to FirstTape

A contribution should be reviewable without an API key, a live subscription or a real delivery address. For a security issue, follow [SECURITY.md](SECURITY.md).

## Set up

Use CPython 3.11, an up-to-date pip and Node 24 or 26. Install Noto Sans CJK for the bilingual build. On Ubuntu use `sudo apt-get install fonts-noto-cjk`. On Windows or macOS install [Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC) for the current user. Restart the terminal after installing fonts. The Python lock includes the Typst binding. A separate Typst CLI is optional locally.

```sh
python -m venv .venv
# Bash
source .venv/bin/activate
# PowerShell alternative
# .\.venv\Scripts\Activate.ps1
python -m pip install --only-binary=:all: --require-hashes -r requirements-weekly.txt
python -m pip check
npm ci --prefix watchdog --ignore-scripts
```

Use a clean shell without provider credentials. Do not create a local credentials file for tests. The daily subset installs from `requirements.txt` alone. The full weekly lock includes that subset. The locks target CPython 3.11 and prebuilt wheels. Missing hashes or incompatible wheels must fail the install.

## Reproduce the demo

```sh
python scripts/generate_demo.py
```

The generator uses a fixed simulated issue date and seed. It runs the production calculation, table, chart, Typst and HTML paths with original fictional material. It renders in a temporary directory and verifies both languages before replacing the four files in [examples](examples/) and the two preview PNGs in [docs/assets](docs/assets/). It does not load local credentials, access publisher sites, spend tokens, send notifications or write delivery state.

The PDF headers must say **SYNTHETIC DEMO** on every page. Check all four pages at reading size. Compare the six points and 1W direction in each row, axes, legends, dates, links and Chinese glyphs. Font and platform differences can change PDF bytes. Include updated sample binaries only for intentional presentation changes.

## Before a pull request

Run these checks at the repository root. Install [actionlint](https://github.com/rhysd/actionlint/releases) for your platform and verify the downloaded archive. CI pins the Linux build.

```sh
python -m pytest -q
python -m unittest discover -s tests
npm test --prefix watchdog
python tests/workerd/run.py
actionlint
python scripts/generate_demo.py
git diff --check
```

Run the Node suite under both supported majors when changing Watchdog behavior. The native workerd test replaces the internet with an in-process test service. No Cloudflare login is required. For changes to Actions or recovery, check behavior with an ambiguous attempt, a valid receipt, a disabled schedule and a failed pre-send job. The step names **Checkout source** and **Set up Python** are part of the recovery contract.

## Scope a change

- Describe the failure or user need, the smallest reproducible fixture and the checks you ran. Explain any gap in coverage.
- Keep calculations and grading in Python. Add tests for units, observation dates and missing values. Test English and Mandarin independently.
- Keep source-specific failures local. Supply minimal invented fixtures, never copied articles, raw API responses, live URLs with credentials or private logs.
- Use explicit paths when staging. Check the staged diff for generated credentials, signed links, account identifiers and unrelated assets.
- For dependency updates, verify the official release, preserve full commit pins and version comments, update the exact wheel hashes or npm lock, and run clean installs. Review [open advisories](SECURITY.md#dependency-review).
- Check that new code and fixtures can be released under the [MIT license](LICENSE). Keep provider terms and external font licenses separate.

Do not enable scheduled delivery, deploy a Worker or send a live test message as part of a pull request.
