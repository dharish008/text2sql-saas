# Phase 0 Research: Foundation and DevSecOps Pipeline

**Feature**: `001-foundation-devsecops` | **Date**: 2026-12-15

Each entry records the decision, why, and what else was considered (R17 covers keeping pins up to date). Exact tool versions are
not fixed here: they are chosen as the latest stable release at implementation time and then
pinned (in `uv.lock`, `.pre-commit-config.yaml`, image digests and action commit SHAs), so the
plan does not go stale.

---

## R1. PostgreSQL driver for the health probe

- **Decision**: SQLAlchemy 2 (synchronous) with **psycopg 3**, installed as `psycopg[binary]`;
  dialect URL `postgresql+psycopg://`. Decided by the project owner on 2026-12-16 (this replaces
  the 2026-12-15 pg8000 choice).
- **Rationale**: psycopg 3 is SQLAlchemy's mainstream PostgreSQL driver: the best documented
  and most widely used, so later features (003 onward) get the fewest surprises. The `binary`
  extra ships prebuilt wheels that bundle `libpq` for Windows and Linux, so no compiler or
  system PostgreSQL client is needed on developer machines or in the `python:3.12-slim` image.
  **Licence**: LGPL-3.0, which constitution v2.2.0 allows ("any OSI-approved licence, including
  copyleft such as … LGPL"). It is copyleft, so it is one of the components the pre-commercial
  licence review must look at (the release SBOM lists it).
- **Note on the timeout**: libpq's `connect_timeout` is whole seconds and treats values below 2
  as 2. So `db_probe_timeout_seconds` is defined as a whole number from 2 to 10 (data-model.md),
  and the probe passes it unchanged: `connect_args={"connect_timeout": db_probe_timeout_seconds}`.
  The setting therefore always means exactly what libpq does.
- **Note on `binary`**: psycopg's docs present the binary package as the easy install, and
  building against a system `libpq` (`psycopg[c]`) as the option for tuned production builds.
  For a health probe in a slim image the bundled `libpq` is the simpler choice; revisit only if a
  later feature needs a specific `libpq` version.
- **Alternatives**: pg8000 (BSD-3, pure Python; it was chosen only because of the pre-v2.2.0
  copyleft rule, which no longer applies, and it is less widely used with SQLAlchemy); asyncpg
  (Apache-2.0, but async only, and the app is deliberately synchronous for simplicity).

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
  which wires settings, adapters and core. Its signature is `create_app(probe=None)`. Production
  passes nothing, so the real `PostgresProbe` is built from settings. Tests pass a stub
  `DependencyProbe`, so unit tests need no database and no network.
- **import-linter contracts** (in `pyproject.toml`, run as `lint-imports`):
  1. **Layers**: `text2sql.api` > `text2sql.adapters` > `text2sql.core`. A lower layer never
     imports a higher one.
  2. **Forbidden, core stays pure**: `text2sql.core` must not import `text2sql.config`,
     `fastapi`, `starlette`, `uvicorn`, `pydantic`, `pydantic_settings`, `sqlalchemy`,
     `psycopg`, `structlog` or `opentelemetry`. It may use only the standard library.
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
- **Startup does not need the database**: SQLAlchemy's engine connects lazily (on the first
  `check()`), so `create_app()` and Uvicorn start while the database is down. `/health/live`
  answers 200 and `/health` answers 503 until the database is ready. This covers the spec edge
  case where the database starts after the API.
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
  The `uv` binary comes from a named stage, `FROM ghcr.io/astral-sh/uv:<version>@sha256:… AS uv`,
  so Dependabot can see and update it (R17); the builder does `COPY --from=uv` and runs
  `uv sync --frozen --no-dev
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
  link to install it. It also reads `kind version` and **warns** (without failing) when kind is
  older than `MIN_KIND_VERSION`, a constant in `tools/dev.py` that is also documented in
  `CONTRIBUTING.md`. It is set to the kind version CI uses at implementation time, because the
  kind version decides the Kubernetes version (R17).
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
  | `unit-tests` | `pytest tests/unit --allow-hosts=127.0.0.1,::1` (pytest-socket blocks every host except this machine, R16) | any failure |
  | `integration-tests` | `pytest tests/integration` (real PostgreSQL through Testcontainers) | any failure |
  | `sast` | the Semgrep image named in `ci/tool-images.Dockerfile` runs `semgrep scan --config p/python --config p/owasp-top-ten --metrics=off --severity ERROR --error` | ERROR-severity (high) findings |
  | `dependency-scan` | `uv export --frozen --all-groups` then `uv run --group ci pip-audit -r … --require-hashes --disable-pip --strict` plus `--ignore-vuln` from the suppression file | any non-suppressed vulnerability |
  | `secret-scan` | the gitleaks image named in `ci/tool-images.Dockerfile`, `gitleaks git` over the pull request's commits | any non-suppressed finding |
  | `image-scan` | build the image, then the Trivy image from `ci/tool-images.Dockerfile` runs `trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1` | high or critical |
  | `config-scan` | the same Trivy image runs `trivy config --severity HIGH,CRITICAL --exit-code 1 deploy/ Dockerfile` | high or critical |

- **Where CI tool versions live** (so Dependabot can update all of them, R17):
  - **Python tools** (pip-audit, Schemathesis) are in a `ci` dependency group in
    `pyproject.toml`, locked in `uv.lock`, and run with `uv run --group ci …`. The group is not
    in `default-groups`, so developers' `uv sync` does not install it. As a bonus, pip-audit
    also audits these tools. Each has a lower bound at its current major version
    (`pip-audit>=2`, `schemathesis>=4`), so a conflict can never make uv quietly fall back to
    an old major release.
  - **Semgrep is not a Python dependency** (amended 2026-12-17). It runs from the official
    `semgrep/semgrep` container image, pinned by digest in `ci/tool-images.Dockerfile`, so its
    dependencies never share a resolution with the app. Reason: Semgrep pins many of its own
    dependencies tightly (for example `opentelemetry-api ~=1.45.2`, `structlog ~=26.1.0`,
    `mcp ==1.29.0`), and some of them are also app dependencies. In one shared `uv.lock`, an
    app bump to OpenTelemetry 1.46 made uv fall back to an old Semgrep (1.79.0 locally,
    0.86.3 in Dependabot's run, which could not be built). In its own image, Semgrep keeps its
    pins and the app keeps current versions.
  - **Container tools** (gitleaks, Trivy, Semgrep, ZAP) are each declared once, as a named
    `FROM <image>:<version>@sha256:… AS <name>` line in `ci/tool-images.Dockerfile`. That file
    is never built: it is a pin list that Dependabot's `docker` ecosystem can read. Workflows get
    an image reference with `uv run tools/ci_gates.py image <name>`, which reads that file.
    Nothing else contains these references.
  | `suppressions` | `uv run tools/suppressions.py check` (R11) | missing fields, expired entries or entries out of sync |

- **Integration tests on a pull request**: Principle VI requires real containerised databases
  for SQL behaviour, and the probe runs SQL. Testcontainers runs the same pinned Postgres image
  (the test fixture reads the `image:` line from `deploy/k8s/postgres-deployment.yaml`, so there
  is one pin, updated by Dependabot)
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

- **Decision**: the `pre-commit` framework, run on staged files. It is installed with
  `uv run pre-commit install`; `pre-commit` is a dev dependency.
  - **ruff**: two `repo: local` hooks (`language: system`) that run `uv run ruff check` and
    `uv run ruff format`, so pre-commit uses **the ruff in `uv.lock`**, exactly the one CI uses.
  - **gitleaks**: the official `gitleaks` hook, pinned by `rev`.
- **Keeping it the same as CI (FR-017)**:
  - **ruff** has one version (from `uv.lock`) and one configuration (`[tool.ruff]`), so local
    and CI results cannot differ, and no ruff version check is needed.
  - **gitleaks** has one configuration file (`.gitleaks.toml`, plus `.gitleaksignore`), read by
    both the hook and CI. Its version exists in two places (the hook `rev` and the CI image in
    `ci/tool-images.Dockerfile`), which Dependabot updates in separate weekly pull requests. So
    `tools/suppressions.py check` requires the **same major version** in both places, not the
    exact same version. Minor and patch versions may differ for up to about a week. That is
    accepted because CI is the gate that blocks; pre-commit is the early warning. A gitleaks
    major update fails the check until the other pin is bumped in the same pull request, which
    is intended, since majors can change rules.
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
  3. **runs ZAP**: the ZAP image pinned by version tag **and digest**
     (`ghcr.io/zaproxy/zaproxy:<version>@sha256:…`, never the floating `stable` tag, so every
     image in the project is pinned the same way, declared in `ci/tool-images.Dockerfile`) runs
     `zap-api-scan.py -t http://localhost:8000/openapi.json -f openapi -J zap.json -I`. Then
     `tools/ci_gates.py zap zap.json` fails the job if any alert has **riskcode 3 (High)** and
     is not ignored in `.zap/rules.tsv`. ZAP has no "critical" level, so High is its top level;
  4. **runs Schemathesis**: `uv run --group ci schemathesis run http://localhost:8000/openapi.json
     --checks all`, with the version locked in `uv.lock`. It fails on any server error or schema-conformance
     failure;
  5. uploads both reports as workflow artifacts.
- **Rationale**: Using the official ZAP image and Schemathesis CLI directly keeps each version
  pinned in one place that Dependabot updates (R17). A 20-line results check gives an exact "High blocks" rule
  rather than ZAP's per-rule warn/fail settings.
- **Alternatives**: `zaproxy/action-api-scan` (its pass/fail rules are per rule, not by risk);
  scanning on every pull request (slower; the constitution puts it on main).

## R15. Release SBOM (FR-025)

- **Decision**: `.github/workflows/release.yml`, triggered on `release: published`. It builds
  the image, then the Trivy image from `ci/tool-images.Dockerfile` runs
  `trivy image --format cyclonedx --output text2sql-<tag>.cdx.json`, then
  `gh release upload`. The job has `permissions: contents: write`.
- **Rationale**: Trivy finds both the operating-system packages **and** the Python packages
  installed in the image's virtual environment. So **one** CycloneDX SBOM covers "application
  dependencies and container contents", with no second tool. Dev-only dependencies are rightly
  absent, because they do not ship.
- **Alternatives**: `cyclonedx-py` plus a separate image SBOM (two files and two tools for the
  same information); Syft (yet another tool; Trivy is already in use).

## R16. Unit-test network isolation (Principle VI)

- **Decision**: `pytest-socket`. The unit-test run uses `--allow-hosts=127.0.0.1,::1`, so any connection to
  another machine fails the test. Integration tests run separately without it.
- **Why not `--disable-socket`** (changed during implementation, 2026-12-17): FastAPI's
  `TestClient` runs an asyncio event loop, and on Windows asyncio creates an internal socket pair
  over `127.0.0.1` for its own signalling. `--disable-socket` blocks every socket, that one
  included, so unit tests using `TestClient` failed on Windows (on Linux asyncio uses a Unix
  socket). Allowing only the local machine keeps the guarantee that matters (no real network
  calls) and runs the same way on both.
- **Alternatives**: trusting review (fails open); patching `socket` by hand in a conftest
  (reinvents pytest-socket).

## R17. Keeping pins current

- **Decision**: Dependabot **version updates** (free), configured in `.github/dependabot.yml`
  (`version: 2`), for four ecosystems, each on a **weekly** schedule:

  | Ecosystem | `directories` | What it updates |
  |---|---|---|
  | `uv` | `/` | `pyproject.toml` and `uv.lock`: runtime, dev and `ci` dependencies (pip-audit, Schemathesis, ruff) |
  | `docker` | `/`, `/deploy/k8s`, `/ci` | `FROM` images in the `Dockerfile` (including the `uv` stage), `image:` references in the Kubernetes manifests, and the CI tool images (gitleaks, Trivy, Semgrep, ZAP) in `ci/tool-images.Dockerfile` |
  | `github-actions` | `/` | `uses:` references in `.github/workflows/*.yml` |
  | `pre-commit` | `/` | the gitleaks hook `rev` in `.pre-commit-config.yaml` (the ruff hooks are local and use `uv.lock`). This entry is added together with `.pre-commit-config.yaml` (US3), so Dependabot never looks for a file that does not exist yet |

  Each ecosystem has one group with `update-types: [minor, patch]`, so all minor and patch
  updates for that ecosystem arrive as **one pull request per ecosystem per week**. **Major**
  updates are left ungrouped, so each comes as its own pull request: majors are where breaking
  changes live and deserve a separate review.
- **Pins stay pins**: an image written as `name:tag@sha256:…` gets both the tag and the digest
  updated. An action pinned to a commit SHA gets a new SHA and its trailing `# vX.Y.Z` version
  comment updated. Dependabot never turns a pin back into a floating reference.
- **Same gates**: Dependabot pull requests are ordinary `pull_request` events from a branch of
  this repository, so the following applies to them unchanged:
  - every required check in `contracts/ci-gates.md` runs;
  - branch protection applies (R10), and CodeRabbit reviews them (R13);
  - they run with a read-only token and no Actions secrets, which none of the gates need;
  - **auto-merge is not enabled**. A maintainer merges once the checks are green.
- **Rationale**: Pinning by digest and SHA (R9, R14) makes every build reproducible and stops a
  moved tag from changing what runs. The cost is that pins age and miss security fixes.
  Dependabot is free, built into GitHub, and turns every update into a pull request that must
  pass the same gates as human changes. Weekly grouping keeps the review load to about four
  pull requests a week.
- **Alternatives**: Renovate (more powerful, and its regex managers can update versions in any
  file, but it has much more configuration to learn; not needed, because every pin was moved
  into a file Dependabot reads, as listed below);
  Dependabot security updates only (pins would still age between advisories); updating by hand
  (gets forgotten).
- **Every pin is in a file Dependabot reads** (project owner decision, 2026-12-15). Dependabot
  only updates versions in files it understands, so pins that would have sat inside workflow
  commands, test code or hook revisions were moved:

  | Pin | Lives in | Updated by |
  |---|---|---|
  | pip-audit, Schemathesis | `ci` group in `pyproject.toml` / `uv.lock` (R9) | `uv` |
  | ruff (CI and pre-commit) | `uv.lock`; the pre-commit hooks are local and call `uv run ruff` (R12) | `uv` |
  | gitleaks, Trivy, Semgrep, ZAP images | `ci/tool-images.Dockerfile`, read by `tools/ci_gates.py image` (R9); Semgrep moved here from the `ci` group on 2026-12-17 so its pinned dependencies stay out of the app's resolution | `docker` |
  | `uv` binary in the app image | named `FROM … AS uv` stage in `Dockerfile` (R7) | `docker` |
  | PostgreSQL image (cluster **and** Testcontainers) | `deploy/k8s/postgres-deployment.yaml`, read by the test fixture (R9) | `docker` |
  | gitleaks pre-commit hook | `rev` in `.pre-commit-config.yaml` | `pre-commit` |
  | GitHub Actions | `uses: …@<sha> # vX.Y.Z` | `github-actions` |

  **Rule** (it goes in `CONTRIBUTING.md`): no version or digest may be written anywhere except
  these files. A new tool gets its pin in one of them in the same pull request that adds it.
- **kind node image: not pinned in our files** (project owner decision, 2026-12-16).
  `tools/dev.py` creates the cluster with kind's default node image. Each kind release names
  that image by digest in its own code, so the node image, and therefore the Kubernetes
  version, **follows the installed kind version**. In CI the kind binary comes from the
  SHA-pinned `helm/kind-action`, which the `github-actions` ecosystem updates. On developer
  machines it is whatever kind is installed, and `check-prereqs` warns when that is older than
  `MIN_KIND_VERSION` (R8).
- **To verify on the first Dependabot run**: the official docs confirm tag updates in Kubernetes
  manifests, but not, explicitly, digest updates there. If a manifest's digest is not updated
  along with its tag, the `config-scan` and integration jobs still pass (the old digest is still
  valid). The fallback is to declare the Postgres image in `ci/tool-images.Dockerfile` too, and
  have `tools/dev.py` set it with `kustomize edit set image`.
