# Contract: Gates

The names below are the **exact** GitHub job names. On `main`, the pull-request names are the
required status checks (see research R10). Renaming a job means updating branch protection in
the same pull request.

## Pre-commit (local, `.pre-commit-config.yaml`)

| Hook | Blocks commit on |
|---|---|
| `ruff` (lint; local hook running `uv run ruff check`) | any lint finding |
| `ruff-format` (local hook running `uv run ruff format`) | unformatted file (it rewrites the file; the developer re-stages) |
| `gitleaks` | any secret in staged changes not in `.gitleaksignore` |

## Pull request (`.github/workflows/pr.yml`, all required)

| Check name | Constitution gate | Planted violation that must fail it |
|---|---|---|
| `lint` | ruff (+ ruff security rules) | unused import / `eval()` call |
| `typecheck` | Pyright, zero errors | `x: int = "a"` |
| `import-boundaries` | import-linter | `import fastapi` inside `text2sql/core/` |
| `unit-tests` | unit tests | a failing assertion; any real network call |
| `integration-tests` | integration tests (real PostgreSQL) | probe returns the wrong status |
| `sast` | Semgrep | e.g. `subprocess.run(cmd, shell=True)` with untrusted input |
| `dependency-scan` | pip-audit | adding a dependency pinned to a version with a known high or critical CVE |
| `secret-scan` | gitleaks | a fake AWS-style access key in any file |
| `image-scan` | Trivy image | pinning the base image to an old digest that has fixed high CVEs |
| `config-scan` | Trivy config | removing `runAsNonRoot` from a manifest, or `USER` from the `Dockerfile` |
| `suppressions` | Principle IX register | an entry without `owner`, or with a past `expires` |

Not in this feature (each is added by the feature that first needs it): the five-database
integration suite (003), the eval suite and promptfoo red-team tests (007 onward).

## Main (`.github/workflows/main.yml`)

| Check name | Gate | Fails on |
|---|---|---|
| `dast` | OWASP ZAP API scan against the app in kind | any High alert not ignored in `.zap/rules.tsv` |
| `api-fuzz` | Schemathesis against `/openapi.json` | any 5xx, or any response not matching the schema |

## Release (`.github/workflows/release.yml`)

| Check name | Gate | Output |
|---|---|---|
| `sbom` | CycloneDX SBOM | `text2sql-<tag>.cdx.json` attached to the GitHub release |

## Workflow rules (all workflows)

- Triggered by `pull_request`, never `pull_request_target`.
- Top-level `permissions: contents: read`; widened per job only where needed (`sbom`: `contents: write`).
- Third-party actions are pinned to full commit SHAs; container images to version tag plus digest.
- Tool versions are written only in the files Dependabot reads (research R17): `uv.lock`,
  `ci/tool-images.Dockerfile`, `Dockerfile`, `deploy/k8s/*.yaml`, `.pre-commit-config.yaml` and
  workflow `uses:` lines. A version written inside a workflow `run:` command is not allowed.
- No `paths` filters on required jobs, and no `continue-on-error`.
