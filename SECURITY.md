# Security policy

Security fixes target the latest release on `main`. Treat a deployed fork, its report archives and its credentials as one trust boundary.

## Report a vulnerability privately

1. Use **Security → Report a vulnerability** on the affected GitHub repository. See [GitHub's private reporting guide](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability).
2. If the button is unavailable, ask the maintainer to enable private reporting in a public issue **without disclosing the vulnerability**. Do not post credentials, delivery addresses, source text, live artifacts or exploit details.
3. Include the release or commit, platform, affected component, expected behavior, impact and a reproduction using fictional data. Coordinate publication after a fix is available. A leaked secret needs immediate revocation even if the report is private.

## Boundaries and defaults

| Boundary | Protection | Operator responsibility |
| --- | --- | --- |
| Community CI | `push` and `pull_request`, read-only repository permission, checkout credentials not persisted, no service secrets | Review workflow and dependency changes. Never run untrusted PR code in a privileged production context. |
| Scheduled editions | The job requires `main` and `ENABLE_SCHEDULED_DELIVERY=true`. The optional Worker has a separate, disabled-by-default switch. | Use a private production fork or private deployment repository. Protect `main` and restrict who may dispatch workflows or change variables. |
| Preview | Separate daily preview steps and a weekly compilation step receive no SMTP, Resend, Telegram or Discord credentials. Preview skips delivery markers and URL-cache saves. | A live-data preview can use source keys, spend model credits and leave diagnostics in logs. Only the synthetic build runs offline. |
| Publication | Report uploads require `PUBLISH_REPORTS=true`. Receipts contain edition and run metadata. Daily and weekly URL state is kept separately. | Review reuse rights and visibility before enabling uploads. Treat Actions caches, logs and artifacts as readable by others with repository access. |
| Outbound requests | FRED keys and SEC contact headers require exact official HTTPS hosts. Credential-bearing financial requests refuse redirects. Model POSTs also refuse redirects. | Set a trusted model endpoint and SMTP host. A custom model endpoint receives your key and submitted material. Use scoped keys with spend limits, short lifetimes and rotation. |
| Editorial input | External text is untrusted. Validators bind evidence and constrain output. Typst reads structured JSON as data. | Check the original source before relying on a report. Validation cannot establish truth or eliminate prompt-injection risk. |
| Recovery | The Worker reads receipts and job evidence. A missing or expired delivery proof can require human review. A failed dispatch is never blindly retried. | Use one fine-grained token limited to this repository's Actions read/write permission. Keep it in the Worker secret store, separate from GitHub Actions and mail credentials. |

For production, configure secrets in [GitHub Actions](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets) and the [Worker secret store](https://developers.cloudflare.com/workers/configuration/secrets/). Ordinary variables are visible configuration. Never put credentials into URLs, Markdown, examples, repository variables or YAML. Use dedicated notification accounts.

URL state retains the scheme, host, path and a short allowlist of identifier parameters. It strips fragments, tracking, unknown and authentication parameters on both read and write. Path segments and recognized identifiers may still be sensitive. Published links retain their original URL for verification. Do not configure feeds that require private signed links. Review [GitHub cache visibility](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching) before storing nonpublic material.

## Dependency review

FirstTape installs hash-locked CPython 3.11 wheels, pins each external Action to a full commit SHA and checks Linux Typst and actionlint archives before extraction. A failed checksum stops the job. The npm lock includes integrity hashes. Use `npm ci --prefix watchdog --ignore-scripts`. Weekly [Dependabot checks](.github/dependabot.yml) cover pip, GitHub Actions and the Watchdog npm project. Review generated diffs, provenance, platform wheel coverage and transitive dependencies before merging. Standalone CLI archives need a manual version and digest review. See [GitHub's secure use reference](https://docs.github.com/en/actions/reference/security/secure-use).

### Open advisory reviewed on 2026-12-30

**Pillow 13.0.0 · [CVE-2026-137940 / GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9)**

Matplotlib pulls in Pillow. The advisory describes a process crash in `ImageMath` integer division or modulo on particular signed input values. The public advisory listed no patched version at review time. The reporting and demo paths generate charts from numeric series and render pages from locally compiled PDFs. They do not call `ImageMath` or process user-uploaded TIFFs. We found no reachable path to this operation in the shipped application. The dependency is still affected.

Pillow is explicitly pinned in [the weekly lock](requirements-weekly.txt) so Dependabot can track it. Keep security alerts enabled on GitHub. When a fixed wheel is available, update the pin and hashes, verify the new release, rebuild both language editions and rerun the complete suite. Reassess this exposure before adding third-party image ingestion.

## If delivery or credentials are in doubt

- Turn off scheduling in both GitHub and the Worker. Check queued jobs and provider acceptance logs. Keep the original receipt evidence.
- Revoke and replace affected keys. Check provider activity, workflow logs, caches, releases and artifacts. Deleting a current file cannot revoke credentials already disclosed.
- A delivery attempt without confirmation can mean the provider accepted a message. Do not delete receipts or resend on that evidence alone. The weekly manual recovery path requires an identifiable failed reservation and proof that the SMTP step was skipped. There is no special-case run or commit override.
