# Phase 0 Research: Foundation and DevSecOps Pipeline

**Feature**: `001-foundation-devsecops` | **Date**: 2026-12-15

Each entry records the decision, why, and what else was considered. Exact tool versions are
not fixed here: they are chosen as the latest stable release at implementation time and then
pinned (in `uv.lock`, `.pre-commit-config.yaml`, image digests and action commit SHAs), so the
plan does not go stale.

---

## R1. PostgreSQL driver for the health probe

- **Decision**: SQLAlchemy 2 (synchronous) with **pg8000**.
- **Rationale**: psycopg 3 is LGPL-3.0. The constitution allows copyleft components in the
  self-hosted edition only as separate services, and a driver runs in-process. pg8000 is
  BSD-3-Clause, pure Python (no compiler or system libraries needed on Windows), and supported
  by SQLAlchemy 2 as `postgresql+pg8000://`. Its lower speed does not matter for a single
  `SELECT 1` probe. Decided by the project owner on 2026-12-15.
- **Alternatives**: psycopg 3 (fastest, but needs a constitution amendment or a recorded
  deviation); asyncpg (Apache-2.0, but async only, and the app is deliberately synchronous for
  simplicity).

## R2. Settings and secrets

- **Decision**: pydantic-settings `BaseSettings` with env prefix `TEXT2SQL_`. The database
  password is a `SecretStr`, so `repr()`, `str()` and `model_dump()` show `**********`. The
  connection URL is built with SQLAlchemy `URL.create(...)` at the moment the engine is created,
  and is never stored as a plain string field.
- **Rationale**: Secret types make "credentials never print" the default rather than something
  each log call has to remember. Building the URL from parts avoids a full DSN string with an
  embedded password ever sitting in settings.
- **Secret store seam (Principle IV)**: In this feature the only secret is the app database
  password, delivered as an environment variable from a Kubernetes Secret, which is the local
  secret store. A project-defined `SecretStore` interface is deferred to the first feature that
  reads secrets at runtime (customer database credentials, feature 003). Adding an interface
  with no second use now would breach Principle V.
- **Alternatives**: plain `os.environ` (no type validation or masking); a `.env` file (easy to
  commit by mistake; not used).

## R3. Structured logging and redaction

- **Decision**: structlog renders **every** log line as JSON, including stdlib `logging` calls
  and Uvicorn's own logs, through `structlog.stdlib.ProcessorFormatter`. Processor order:
  1. `merge_contextvars` adds `trace_id` and `span_id` bound by the request middleware.
  2. Add `timestamp` (ISO-8601 UTC), `level`, `logger` and `process` (`"api"`).
  3. `format_exc_info` turns exceptions into text **before** redaction, so exception messages
     are redacted too.
  4. **`redact`** is the last step before rendering. It:
     - replaces the value of any key whose name matches a sensitive pattern (`password`,
       `passwd`, `secret`, `token`, `authorization`, `cookie`, `api_key`, `dsn`,
       `connection_string`, `credential`) with `"[REDACTED]"`, recursing into dicts and lists;
     - replaces every occurrence of each **registered secret value** (all `SecretStr` values
       from settings, registered at startup) inside any string field with `"[REDACTED]"`;
     - masks URL credentials (`scheme://user:pass@host` → `scheme://[REDACTED]@host`) with one
       regular expression.
  5. `JSONRenderer`.
- **Rationale**: A single redaction step at the very end catches secrets however they entered
  the event, whether as a keyword, inside an exception message or inside a configuration dump.
  Matching known secret values is what makes the FR-022 test reliable: the test plants a value
  and asserts it never appears.
- **Core code and logging**: `text2sql.core` logs only through stdlib `logging`, so it does not
  import structlog (import-linter rule, Principle IV). The formatter still renders those lines
  as structured JSON.
- **Alternatives**: python-json-logger (no contextvars or processor pipeline); redacting at
  each call site (easy to forget, so it fails open).

## R4. Trace context (OpenTelemetry, W3C traceparent)

- **Decision**: `opentelemetry-api` and `opentelemetry-sdk` with a `TracerProvider` and **no
  exporter yet** (Langfuse/OTLP export arrives with later features). One small HTTP middleware
  in `text2sql.api.tracing`:
  1. Reads `traceparent`. If it is longer than 55 characters or does not match
     `^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$` (with non-zero trace-id and parent-id), the
     header is **ignored**: a new trace is started and a `trace_header_rejected` warning is
     logged without the raw header value.
  2. Otherwise it is extracted with OpenTelemetry's `TraceContextTextMapPropagator`.
  3. Starts a server span, binds `trace_id`/`span_id` into structlog contextvars, and clears
     them when the request ends.
  4. Always sets the response header `X-Trace-Id: <32 lowercase hex>` and also `traceparent`,
     including on error responses, because the middleware wraps the exception handler.
- **Rationale**: W3C trace context is the standard that OpenTelemetry and Langfuse already use.
  The explicit length and pattern check runs *before* the propagator, so oversized or malformed
  input is never parsed further, echoed back or logged (spec edge case). Accepting only
  `version 00` is stricter than W3C's forward-compatibility rule, which is acceptable because
  nothing upstream sends other versions today.
- **Alternatives**: `opentelemetry-instrumentation-fastapi` (more automatic, but it hides
  header validation and adds dependencies); a custom `X-Request-Id` only (not interoperable).

## R5. Code layout and import boundaries

- **Decision**: `src/text2sql/{api,core,adapters,config}`. The health aggregation logic and a
  small `DependencyProbe` protocol live in `core`. The PostgreSQL probe is in
  `adapters/postgres_probe.py`. `api/app.py` holds `create_app()`, the **composition root**,
  which wires settings, adapters and core.
- **import-linter contracts** (in `pyproject.toml`, run as `lint-imports`):
  1. **Layers**: `text2sql.api` > `text2sql.adapters` > `text2sql.core`. A lower layer never
     imports a higher one.
  2. **Forbidden, core stays pure**: `text2sql.core` must not import `text2sql.config`,
     `fastapi`, `starlette`, `uvicorn`, `pydantic`, `pydantic_settings`, `sqlalchemy`,
     `pg8000`, `structlog` or `opentelemetry`. It may use only the standard library.
  3. **Forbidden, adapters take values not settings**: `text2sql.adapters` must not import
     `text2sql.config`.
- `include_external_packages = true` is required so third-party packages can be named in
  contracts. Any new runtime dependency must be added to contract 2 in the same pull request;
  this goes in the contributor guide.
- **Rationale**: This puts Principle IV's dependency inversion in place now, on the one real
  dependency (the database), while adding only one tiny protocol. The probe is not one of the
  constitution's named seams, so no shared contract test suite is needed (one adapter only).
- **Alternatives**: a flat package with no layers (Principle IV would arrive later and be harder
  to retrofit); a full ports-and-adapters scaffold for every seam (breaks Principle V).

## R6. Health endpoints and Kubernetes probes

- **Decision**: Two endpoints.
  - `GET /health` gives the full report, including a database check with a 2-second timeout. It
    returns `200` when healthy and `503` when unhealthy. This is what developers and CI call.
  - `GET /health/live` only answers "the process is up" (`200`). It is used for the Kubernetes
    liveness **and** readiness probes.
- **Rationale**: If readiness depended on the database, Kubernetes would remove the pod from
  the Service while the database is down. The developer could then not *see* the "unhealthy,
  database unreachable" answer that acceptance scenario US1-3 requires. Both status codes are
  declared in the OpenAPI description so API fuzzing's schema-conformance check accepts `503`.
- **Alternatives**: one endpoint for everything (the trap above); a non-`200` body with `200`
  status (monitoring tools could not tell healthy from unhealthy).

## R7. Local cluster (kind, kustomize, images)

- **Decision**:
  - The kind cluster `text2sql` has one node and an `extraPortMappings` entry from host port
    `8000` to NodePort `30080`, so `http://localhost:8000` works on Windows with no
    port-forward process to manage.
  - The manifests are plain YAML in `deploy/k8s/` with one `kustomization.yaml` (no overlays
    until a second environment exists), applied with the kustomize built into
    `kubectl apply -k`.
  - The app image is built as `text2sql:dev` and loaded with `kind load docker-image`;
    `imagePullPolicy: Never`.
  - **PostgreSQL** uses the official `postgres:<major>-alpine` image, pinned by digest, in a
    one-replica Deployment with `emptyDir` storage. Data is disposable and `dev reset` wipes it.
  - The **Secret** `text2sql-db` is created by `dev up` with a random password from Python
    `secrets`. It is only ever passed to `kubectl` on standard input, never written to disk. It
    is reused if it already exists.
- **Hardening** for both workloads, which also keeps the Trivy manifest scan clean:
  - `runAsNonRoot`, with an explicit `runAsUser` (`10001` for the app, `70` = alpine `postgres`);
  - `readOnlyRootFilesystem: true`, with `emptyDir` mounts for `/tmp` and, for Postgres,
    `PGDATA` and `/var/run/postgresql`;
  - `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`, `seccompProfile:
    RuntimeDefault`;
  - `automountServiceAccountToken: false`;
  - CPU and memory requests and limits.
- **App image**: a multi-stage `Dockerfile`, with both stages on `python:3.12-slim@sha256:…`.
  The builder copies `uv` from its pinned image and runs `uv sync --frozen --no-dev
  --no-editable`. The runtime stage copies only `/app/.venv`, sets `USER 10001` and runs
  `uvicorn text2sql.api.app:create_app --factory --host 0.0.0.0 --port 8000`.
- **Alternatives**: Helm (not needed yet); Docker Compose (the constitution requires kind);
  a PostgreSQL operator (far too heavy); a StatefulSet with a PersistentVolumeClaim (keeping
  data adds nothing for a disposable dev database).

## R8. Developer command

- **Decision**: one standard-library-only script, `tools/dev.py`, run as
  **`uv run tools/dev.py <command>`**. The commands are `check-prereqs`, `up`, `down`, `reset`
  and `status`. It calls `docker`, `kind` and `kubectl` with `subprocess.run([...])`, passing
  arguments as a list (never through a shell), so the same code works in PowerShell on Windows
  and in bash on Linux CI.
- **Rationale**: A literal `uv run dev up` would need a console-script entry point in the
  `text2sql` package, and that would then ship in the production image. Keeping developer
  tooling outside `src/` keeps the shipped package to the app only (Principle V).
- **`up` is idempotent**. It checks prerequisites, then:
  1. creates the cluster if it is missing, or reuses it;
  2. builds and loads the image;
  3. creates the Secret if it is missing;
  4. runs `kubectl apply -k deploy/k8s`;
  5. waits for rollout;
  6. polls `GET /health` until it is healthy or a 5-minute timeout passes.
  `check-prereqs` checks `docker`, `kind`, `kubectl`, `uv` and `git` with `shutil.which`, then
  runs `docker info` to confirm Docker Desktop is *running*. Each missing item is named with a
  link to install it.
- **Alternatives**: Makefile (no `make` on Windows by default); PowerShell plus bash scripts
  (two copies to keep in step); `tox`/`nox` (more to learn, no benefit here).

## R9. Pull-request CI (GitHub Actions)

- **Decision**: `.github/workflows/pr.yml`, triggered on `pull_request` targeting `main`.
  - It uses **no `pull_request_target`**, so fork pull requests run with a read-only token and
    no repository secrets (spec edge case).
  - Top-level `permissions: contents: read`.
  - Every third-party action is pinned to a full commit SHA.
  - There are **no `paths` filters** and **no `continue-on-error`**. Every required check
    reports on every pull request, including docs-only ones, and any tool error fails the job
    (fail closed).
  - Jobs run in parallel. Each job name is a required status check:

  | Job (required check) | What it runs | Fails on |
  |---|---|---|
  | `lint` | `ruff check` and `ruff format --check` (rules include `S`, ruff's security rules) | any finding |
  | `typecheck` | `pyright` (strict on `src/`, standard on `tests/` and `tools/`) | any error |
  | `import-boundaries` | `lint-imports` | any broken contract |
  | `unit-tests` | `pytest tests/unit --disable-socket` (pytest-socket blocks the network) | any failure |
  | `integration-tests` | `pytest tests/integration` (real PostgreSQL through Testcontainers) | any failure |
  | `sast` | `semgrep scan --config p/python --config p/owasp-top-ten --metrics=off --severity ERROR --error` | ERROR-severity (high) findings |
  | `dependency-scan` | `uv export --frozen --all-groups` then `pip-audit -r … --require-hashes --disable-pip --strict` plus `--ignore-vuln` from the suppression file | any non-suppressed vulnerability |
  | `secret-scan` | the pinned gitleaks container, `gitleaks git` over the pull request's commits | any non-suppressed finding |
  | `image-scan` | build the image, then `trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1` | high or critical |
  | `config-scan` | `trivy config --severity HIGH,CRITICAL --exit-code 1 deploy/ Dockerfile` | high or critical |
  | `suppressions` | `uv run tools/suppressions.py check` (R11) | missing fields, expired entries or entries out of sync |

- **Integration tests on a pull request**: Principle VI requires real containerised databases
  for SQL behaviour, and the probe runs SQL. Testcontainers runs the same pinned Postgres image
  on Windows (Docker Desktop) and on GitHub's Ubuntu runners.
- **Semgrep severity**: Semgrep uses ERROR, WARNING and INFO rather than high and critical. The
  plan treats **ERROR as high** and blocks only on it, matching the constitution's
  "high or critical" rule.
- **Trivy `--ignore-unfixed`**: a high-severity CVE in a base image with no fix available would
  otherwise block every pull request with nothing anyone can do. Unfixed CVEs are still listed
  in the job log.
- **Fail closed**: pip-audit, Trivy and Semgrep all exit non-zero if they cannot download their
  vulnerability database or rules, so an outage fails the gate rather than passing it.
- **Speed (SC-008)**: parallel jobs plus `astral-sh/setup-uv` caching. The slowest job,
  image-scan, is expected to take about 3 to 5 minutes, well under the 15-minute target.

## R10. Branch protection (FR-009)

- **Decision**: a classic branch protection rule (or an equivalent ruleset) on `main`, recorded
  in `CONTRIBUTING.md` under "Branch protection":
  - require a pull request before merging, with **0 required approvals** (a solo maintainer
    cannot approve their own pull request; automated review covers FR-013);
  - require every job in the R9 table as a status check, plus "require branches to be up to
    date before merging";
  - require conversation resolution before merging, which makes open review comments block
    the merge (R13);
  - do not allow bypassing the settings, even for admins; block force pushes and deletions.
- **Rationale**: These rules are free on public repositories (spec clarification 2026-12-15),
  and together they turn "a failing gate blocks merge" into something GitHub enforces.

## R11. Suppressions: one register, kept in step with each tool

- **Decision**: one register file, **`security/suppressions.toml`**, read with the standard
  library's `tomllib` (no extra dependency). A small checker, `tools/suppressions.py`, does two
  things.
  - **Validates** each entry: `id`, `tool`, `justification`, `owner` and `expires` are all
    required. `tool` must be one of `gitleaks | trivy | pip-audit | semgrep | ruff | zap`.
    `expires` must be a date in the future and **no more than 90 days away**, so "expires
    2099" cannot slip through.
  - **Cross-checks** each tool's own ignore mechanism against the register. The rule is to
    verify rather than generate, because the tools keep reading their normal files, which is
    simplest.

  | Tool | Native ignore mechanism used | Kept in step by |
  |---|---|---|
  | gitleaks | `.gitleaksignore`, **global** fingerprints only (`file:rule-id:line`) | each line must have a matching register `id`, and each register entry must be in the file |
  | Trivy | `.trivyignore.yaml` (`id` plus `expired_at`) | ids match in both directions, and `expired_at` must equal the register's `expires`, so Trivy also stops honouring it on that date |
  | pip-audit | none; flags only | CI passes `--ignore-vuln <id>`, generated by `tools/suppressions.py pip-audit-args` from the register (single source) |
  | Semgrep | inline `# nosemgrep: <rule-id>` | the checker scans `src/`, `tests/` and `tools/`. A bare `# nosemgrep` with no rule id fails; each rule id must be registered |
  | ruff (`S` rules) | inline `# noqa: S###` | the same scan; ruff's `PGH004` already forbids a bare `# noqa` |
  | ZAP | `.zap/rules.tsv` `IGNORE` lines | the plugin ids match the register |

- **Why global gitleaks fingerprints**: commit-scoped fingerprints change when a pull request is
  squash-merged, which would make the register go stale.
- **Not suppressions**: standing rule configuration, such as allowing `assert` (`S101`) under
  `tests/` through `per-file-ignores`, is a policy kept in `pyproject.toml` and explained in a
  comment there. It is not a finding suppression and has no expiry.
- **Alternatives**: generating each tool's ignore file from the register (more code, plus
  generated files to keep in sync); one register per tool (the constitution wants one
  auditable list).

## R12. Pre-commit

- **Decision**: the `pre-commit` framework with the official `ruff-pre-commit` hooks (`ruff` and
  `ruff-format`) and the official `gitleaks` hook, run on staged files. It is installed with
  `uv run pre-commit install`; `pre-commit` is a dev dependency.
- **Keeping it the same as CI (FR-017)**:
  - Ruff reads the same `[tool.ruff]` section of `pyproject.toml` in both places.
  - The ruff version pinned in `.pre-commit-config.yaml` must equal the version in `uv.lock`,
    and the gitleaks version pinned there must equal the image tag used in CI.
  - `tools/suppressions.py check` also compares these versions, so a mismatch fails the
    `suppressions` job.
- **Alternatives**: running pre-commit itself in CI (duplicates the dedicated jobs and is slower
  per tool); Husky or lefthook (needs Node, or a second hook tool).

## R13. Automated code and security review (FR-013)

- **Findings**: CodeRabbit offers free reviews for public repositories
  ([CodeRabbit open source](https://www.coderabbit.ai/open-source)). Qodo's open-source plan
  has star-count eligibility rules that a new repository would not meet
  ([Qodo docs](https://docs.qodo.ai/open-source-program)). Self-hosted PR-Agent needs a paid
  LLM API key, which would breach the constitution's cost rule.
- **Decision**: **CodeRabbit** (free for public repositories), configured by a committed
  `.coderabbit.yaml` with:
  - a profile asking for both correctness and security review;
  - path instructions referring reviewers to the constitution;
  - automatic review on every pull request.

  Branch protection's "require conversation resolution" makes its unresolved comments block
  the merge. **Fallback**, written into the pull request template: if CodeRabbit is
  unavailable, the author pastes the output of local `/code-review` and `/security-review`
  runs into the pull request, and the template checklist requires one of the two.
- **Constitution fit**: a development-only service, so exempt from the licence rule; free, so
  the cost rule is met. The repository is public, so sending code to the service exposes
  nothing that is not already public. If its free terms change, the fallback applies at once
  and a replacement is chosen in an architecture decision record.
- **Alternatives**: GitHub Copilot code review (paid); a pull request template only (depends
  entirely on discipline); CodeQL (a free SAST tool for public repositories, but it would
  duplicate Semgrep; it can be revisited later).

## R14. Main-branch workflow: DAST and API fuzzing (FR-023, FR-024)

- **Decision**: `.github/workflows/main.yml`, triggered on `push` to `main` and on
  `workflow_dispatch`. It:
  1. installs the `kind` and `kubectl` binaries with the pinned `helm/kind-action`
     (`install_only: true`);
  2. runs `uv run tools/dev.py up`, which creates the cluster from the same
     `deploy/kind-config.yaml` and deploys exactly as developers do, so the CI path tests the
     developer path (and SC-001's start command is exercised on every merge);
  3. **runs ZAP**: the pinned `ghcr.io/zaproxy/zaproxy:stable` image runs
     `zap-api-scan.py -t http://localhost:8000/openapi.json -f openapi -J zap.json -I`. Then
     `tools/ci_gates.py zap zap.json` fails the job if any alert has **riskcode 3 (High)** and
     is not ignored in `.zap/rules.tsv`. ZAP has no "critical" level, so High is its top level;
  4. **runs Schemathesis**: `schemathesis run http://localhost:8000/openapi.json --checks all`,
     with the version pinned through `uvx`. It fails on any server error or schema-conformance
     failure;
  5. uploads both reports as workflow artifacts.
- **Rationale**: Using the official ZAP image and Schemathesis CLI directly keeps their
  versions pinned in one place. A 20-line results check gives an exact "High blocks" rule
  rather than ZAP's per-rule warn/fail settings.
- **Alternatives**: `zaproxy/action-api-scan` (its pass/fail rules are per rule, not by risk);
  scanning on every pull request (slower; the constitution puts it on main).

## R15. Release SBOM (FR-025)

- **Decision**: `.github/workflows/release.yml`, triggered on `release: published`. It builds
  the image, then runs `trivy image --format cyclonedx --output text2sql-<tag>.cdx.json`, then
  `gh release upload`. The job has `permissions: contents: write`.
- **Rationale**: Trivy finds both the operating-system packages **and** the Python packages
  installed in the image's virtual environment. So **one** CycloneDX SBOM covers "application
  dependencies and container contents", with no second tool. Dev-only dependencies are rightly
  absent, because they do not ship.
- **Alternatives**: `cyclonedx-py` plus a separate image SBOM (two files and two tools for the
  same information); Syft (yet another tool; Trivy is already in use).

## R16. Unit-test network isolation (Principle VI)

- **Decision**: `pytest-socket`. The unit-test run uses `--disable-socket`, so any real network
  call fails the test. Integration tests run separately without it.
- **Alternatives**: trusting review (fails open); patching `socket` by hand in a conftest
  (reinvents pytest-socket).
