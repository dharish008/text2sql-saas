# Implementation Plan: Foundation and DevSecOps Pipeline

**Branch**: `001-foundation-devsecops` | **Date**: 2026-12-15 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-foundation-devsecops/spec.md`

## Summary

This feature gives text2sql a running skeleton and its automated safety net before any product
feature exists:

- **Local app**: a FastAPI app (API process only) and its PostgreSQL application database run
  in a local kind cluster, started by one cross-platform command, `uv run tools/dev.py up`.
- **Health check**: `/health` reports whether the database is reachable, returning 200 when
  healthy and 503 when not.
- **Traceability**: every request carries a W3C trace ID that is returned in `X-Trace-Id` and
  bound into every structured JSON log line. A final redaction step strips secrets from all
  log output.
- **Checks**: pre-commit runs ruff and gitleaks. GitHub Actions runs every constitution
  pull-request gate as a required check, enforced by branch protection on the public
  repository. Main-branch runs do DAST (ZAP) and API fuzzing (Schemathesis) against the app in
  kind, and every release publishes a CycloneDX SBOM.
- **Suppressions**: one register file, cross-checked against each tool's own ignore list.

All technical decisions are in [research.md](./research.md).

## Technical Context

**Language/Version**: Python 3.12 (`requires-python = ">=3.12,<3.13"`, `.python-version` = 3.12)

**Primary Dependencies**:
- Runtime: FastAPI, Uvicorn, pydantic-settings, SQLAlchemy 2 (sync), psycopg 3 (`psycopg[binary]`), structlog,
  opentelemetry-api and opentelemetry-sdk.
- Dev: ruff, pyright, import-linter, pytest, pytest-socket, testcontainers (postgres),
  pre-commit.
- CI-only Python tools (a `ci` dependency group, locked in `uv.lock`): pip-audit,
  Schemathesis.
- CI-only container tools (pinned by tag and digest in `ci/tool-images.Dockerfile`): gitleaks,
  Trivy, Semgrep, OWASP ZAP. Semgrep runs from its image so its tightly pinned dependencies
  never share a resolution with the app (research R9). The kind node image follows the installed kind version (research R17).
- Every version and digest lives in a file Dependabot updates (research R17).

**Storage**: PostgreSQL (application database, official `postgres:<major>-alpine` pinned by
digest). No schema in this feature; the probe runs `SELECT 1` only.

**Testing**:
- pytest. Unit tests run with `--allow-hosts=127.0.0.1,::1`, so they make no network calls (research R16).
- Integration tests use a real PostgreSQL container through Testcontainers (Principle VI).

**Target Platform**:
- Linux containers in Kubernetes: kind locally and in CI.
- Developer machines: Windows 11 with Docker Desktop (WSL2 backend).
- CI: GitHub-hosted Ubuntu runners.

**Project Type**: web service (single Python package, API process) plus dev and CI tooling

**Performance Goals**:
- Clone to healthy app in under 15 minutes (SC-001).
- Pull-request gates finish in under 15 minutes (SC-008).
- `/health` answers within 2 s plus a small margin even when the database is down (probe
  timeout).

**Constraints**:
- Free components only.
- The app image runs as non-root, on a pinned minimal base image.
- No secret in code, committed files, images or logs.
- Fail closed: tool errors fail the gate.

**Scale/Scope**: 2 endpoints, 1 dependency check, 11 pull-request gates, 2 main gates, 1
release gate, about 15 source files.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design (below).*

| Principle | Status | How this plan complies |
|---|---|---|
| I. Layered read-only data access | N/A | No customer database is touched (feature 003). |
| II. Untrusted input, fail closed | PASS | `traceparent` is validated (length, pattern, non-zero ids) before parsing, and rejected headers are never echoed or logged. The probe uses a constant `SELECT 1` with no string building. Every probe error means `unreachable`; a report with no checks means `unhealthy`. CI tools that cannot fetch their databases or rules fail their gate. |
| III. Least privilege | PASS | Containers: non-root, read-only root filesystem, all capabilities dropped, no service-account token. CI: `contents: read` by default (`contents: write` only for the SBOM upload), no `pull_request_target`, so fork pull requests get no secrets. The app's database user is used only to connect and run `SELECT 1`. |
| IV. SOLID at the seams | PASS | Core depends only on a `DependencyProbe` protocol; the PostgreSQL adapter sits in `adapters/`; `api/app.py` is the single composition root. import-linter enforces layers and a core free of vendor imports from day one. **Secret store seam**: not created yet, because no code reads a secret store at runtime (the one password arrives as an env var from a Kubernetes Secret). It is added with feature 003 (research R2). |
| V. Simplicity | PASS | One package, one process (API). PostgreSQL is listed infrastructure. Plain kustomize, no Helm. A standard-library-only dev script. No new deployable service. |
| VI. Test-first, integration-first | PASS | Tests are written first for every module (see Phase 2 approach). Probe and log-safety tests run against real PostgreSQL through Testcontainers. Unit tests are network-isolated by pytest-socket. There is no LLM in this feature. |
| VII. Observable by default | PASS | W3C trace ID on every request and response; structured JSON logs carry `trace_id`; a final redaction processor handles secrets; an automated test proves zero leakage (FR-022). |
| VIII. Measured AI quality | N/A | No prompts, models or retrieval. The eval gate arrives with feature 007. |
| IX. Security in the pipeline | PASS | Pre-commit (ruff, gitleaks), then every pull-request gate as a required check, with high and critical findings blocking. One suppression register with justification, owner and expiry is validated in CI and cross-checked with each tool's own ignore list. |
| **Constraints: Stack** | PASS | Python 3.12, uv with a committed `uv.lock`, FastAPI, SQLAlchemy, pytest, OpenTelemetry, PostgreSQL, all as listed. |
| **Constraints: Licences** (v2.2.1) | PASS | Every shipped runtime dependency has public source and is free to use. Most are MIT, BSD or Apache; **psycopg 3 is LGPL-3.0**, which v2.2.0 allows explicitly (research R1). Closed-source dev tools that are free (Docker Desktop, CodeRabbit) are development-only and exempt; there are no paid components, so no architecture decision record is needed. **Licence review before commercial use**: not triggered (the project is non-commercial). The release SBOM (R15) is the input it will use, and psycopg is the one copyleft component to look at. |
| **Constraints: Containers** | PASS | `python:3.12-slim`, `postgres:<major>-alpine` and the ZAP image are all pinned by version tag and digest (no floating tags); non-root. Dependabot keeps the pins current through gated pull requests (R17). |
| **Constraints: Cost** | PASS | kind, GitHub Actions and branch protection on a public repository, and CodeRabbit are all free; no architecture decision record needed. |
| **Workflow: STRIDE** | N/A | The feature does not touch customer data, permissions, authentication or LLM prompts. |
| **Workflow: required gates** | PASS | All pull-request gates are present (`contracts/ci-gates.md`). Under the constitution's **Gate applicability** rule (v2.2.1), the five-database integration suite, on pull requests **and** on main, applies from feature 003, which first connects to customer databases, and the LLM red-team tests (promptfoo) apply from feature 007, the first LLM use. So neither is added here. Main gets DAST and fuzzing. Releases get an SBOM. Automated code and security review uses CodeRabbit (R13). |

**Result**: PASS, with no unjustified deviations, so Complexity Tracking stays empty.

## Project Structure

### Documentation (this feature)

```text
specs/001-foundation-devsecops/
├── spec.md
├── plan.md              # this file
├── research.md          # Phase 0: decisions R1–R16
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1: validation guide
├── contracts/           # Phase 1
│   ├── health-api.openapi.yaml
│   ├── tracing-headers.md
│   ├── log-entry.schema.json
│   ├── dev-cli.md
│   ├── suppressions-register.md
│   └── ci-gates.md
├── checklists/requirements.md
└── tasks.md             # Phase 2 (/speckit-tasks, not created here)
```

### Source Code (repository root)

```text
src/text2sql/
├── __init__.py
├── api/                       # HTTP layer and composition root (may import everything below)
│   ├── app.py                 # create_app(): wires settings → adapters → core; error handlers
│   ├── health.py              # GET /health, GET /health/live
│   └── tracing.py             # traceparent validation + trace middleware + X-Trace-Id
├── adapters/                  # vendor code lives only here (no import of config/api)
│   └── postgres_probe.py      # PostgresProbe: SQLAlchemy + psycopg 3, SELECT 1, never raises
├── core/                      # pure standard library: no framework or vendor imports
│   └── health.py              # DependencyStatus, DependencyCheck, DependencyProbe, HealthReport
└── config/
    ├── settings.py            # pydantic-settings Settings (SecretStr password)
    └── logging.py             # structlog setup + redact processor + secret registration

tests/
├── unit/                      # run with --allow-hosts=127.0.0.1,::1
│   ├── test_health_report.py
│   ├── test_traceparent.py
│   ├── test_redaction.py
│   ├── test_settings.py
│   └── test_suppressions_tool.py
└── integration/               # real PostgreSQL via Testcontainers
    ├── test_postgres_probe.py
    ├── test_health_endpoint.py
    └── test_log_safety.py     # FR-022

tools/
├── dev.py                     # developer command (contracts/dev-cli.md), standard library only
├── suppressions.py            # register check + pip-audit-args (contracts/suppressions-register.md)
└── ci_gates.py                # ZAP JSON report → fail on High

ci/
└── tool-images.Dockerfile     # never built: pin list (gitleaks, Trivy, Semgrep, ZAP) Dependabot updates (R17)

deploy/
├── kind-config.yaml           # 1 node, hostPort 8000 → NodePort 30080
└── k8s/
    ├── kustomization.yaml
    ├── namespace.yaml
    ├── api-deployment.yaml    # text2sql-api, hardened securityContext, probes on /health/live
    ├── api-service.yaml       # NodePort 30080
    ├── postgres-deployment.yaml
    └── postgres-service.yaml

security/suppressions.toml     # the register (starts with the two ruff entries for tools/dev.py)
.gitleaksignore  .trivyignore.yaml  .zap/rules.tsv   # native ignore lists (start empty)
.github/
├── workflows/pr.yml  main.yml  release.yml
├── dependabot.yml             # weekly grouped version updates: uv, docker, github-actions, pre-commit (R17)
└── pull_request_template.md   # review checklist + /code-review fallback (R13)
.coderabbit.yaml
.pre-commit-config.yaml
Dockerfile  .dockerignore
pyproject.toml  uv.lock  .python-version
CONTRIBUTING.md                # FR-026: prerequisites, commands, gates, branch protection, suppressions, planted-violation procedure (FR-014)
docs/adr/                      # cross-feature decisions (constitution 2.2.1), each linking its research.md entry
├── 0001-dependabot-and-pin-list.md    # research R9, R17
├── 0002-coderabbit-review.md          # research R13
└── 0003-postgresql-driver.md          # research R1
```

**Structure Decision**: one Python package under `src/text2sql`, split into the four packages
the import-linter contracts govern (`api` > `adapters` > `core`, with `config` used only by
`api`). Developer and CI tooling lives in `tools/`, outside the shipped package, so the
production image contains only the app.

## Phase 2 Approach (for `/speckit-tasks`)

Tasks should be ordered by user story priority. Within each story, the test is written and seen
failing before the code (Principle VI).

1. **Setup**: `pyproject.toml` (with ruff, pyright and import-linter configuration, and the `ci`
   dependency group), `uv.lock`, package skeleton, `.gitignore`/`.dockerignore`.
2. **US1 (P1)**: in order, core health model → probe adapter → `/health` → settings → Dockerfile
   → manifests → `tools/dev.py`.
3. **US2 (P1)**: the pin list `ci/tool-images.Dockerfile` and its reader `tools/ci_gates.py
   image` (first needed by `pr.yml`) → `pr.yml` jobs → suppression register and checker → branch protection docs →
   `.github/dependabot.yml` (after the gates exist, so its first pull requests are gated) →
   CodeRabbit config and pull request template → planted-violation procedure in
   `CONTRIBUTING.md`.
4. **US3 (P2)**: `.pre-commit-config.yaml` (local ruff hooks through uv, official gitleaks hook)
   with its Dependabot `pre-commit` entry, plus the gitleaks major-version check.
5. **US4 (P2)**: redaction processor → logging setup → trace middleware → log-safety integration
   test.
6. **US5 (P3)**: `main.yml` (kind + ZAP + Schemathesis + `tools/ci_gates.py`) → `release.yml`
   (SBOM).
7. **Polish**: `CONTRIBUTING.md`, the three ADRs in `docs/adr/`, then run every step of the
   quickstart and record results.

## Constitution Check: post-design re-evaluation

The Phase 1 artifacts introduce nothing new that needs justification:

- the OpenAPI contract declares 503 and 500, so fuzzing will not fail on documented behaviour;
- the log schema forbids secrets;
- the suppression contract enforces justification, owner and expiry (max 90 days);
- the CI contract forbids `pull_request_target` and `continue-on-error`;
- the switch to psycopg 3 (R1) is a licence change only: the `DependencyProbe` design, the
  import boundaries (now forbidding `psycopg` in core) and the fail-closed behaviour are
  unchanged;
- the ZAP image is pinned by digest like every other image (R14);
- Dependabot (R17) is free (Cost) and adds no deployable service (V). Its pull requests pass
  every required gate and never auto-merge (IX). It improves III and IX by keeping pinned
  components patched.

- every pin now lives in a file Dependabot reads (R17): CI Python tools in a `ci` group in
  `uv.lock`; container tools in `ci/tool-images.Dockerfile` (the kind node image follows the
  installed kind version); ruff in
  pre-commit runs from `uv.lock`, so the version conflict with R12 is gone. This adds no
  deployable service (V): the tool-images file is never built. It strengthens III and IX,
  because the security tools themselves stay patched. One item remains to verify on the first
  Dependabot run (digest updates in Kubernetes manifests), with a fallback recorded in R17.

**Result: PASS.**

## Complexity Tracking

No constitution violations. The table is intentionally empty.

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| — | — | — |
