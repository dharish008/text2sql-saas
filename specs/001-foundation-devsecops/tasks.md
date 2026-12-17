---

description: "Task list for feature 001: Foundation and DevSecOps Pipeline"
---

# Tasks: Foundation and DevSecOps Pipeline

**Input**: Design documents from `specs/001-foundation-devsecops/`

**Prerequisites**: plan.md, spec.md, research.md (R1–R17), data-model.md, contracts/, quickstart.md

**Tests**: INCLUDED. Constitution Principle VI (non-negotiable) requires tests written first and
**seen failing** before implementation. Unit tests run with `--allow-hosts=127.0.0.1,::1`; anything touching
SQL runs against real PostgreSQL through Testcontainers.

**Organization**: tasks are grouped by user story, so each story can be built and tested on its own.

**Project rule (CLAUDE.md)**: before writing the code for each task, describe the approach and
agree it with the project owner. Code comments must explain intent and *why*, in simple terms.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on an unfinished task)
- **[Story]**: US1–US5, from spec.md
- Paths are from the repository root (single project: `src/`, `tests/`, `tools/`, `deploy/`, `ci/`)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: the Python project and its tool configuration.

- [X] T001 Create `pyproject.toml` and `.python-version` (`3.12`), per plan.md Technical Context:
  - **project**: name `text2sql`, `requires-python = ">=3.12,<3.13"`, src layout.
  - **Runtime dependencies**: fastapi, uvicorn, pydantic-settings, sqlalchemy>=2, psycopg[binary], structlog, opentelemetry-api, opentelemetry-sdk.
  - **`[dependency-groups]`**: `dev` = ruff, pyright, import-linter, pytest, pytest-socket, testcontainers[postgres], pre-commit; `ci` = pip-audit>=2, schemathesis>=4 (Semgrep runs from its pinned image instead, research R9).
  - **`[tool.uv] default-groups = ["dev"]`**, so `ci` is never installed by a plain `uv sync` (research R9).
- [X] T002 Add tool configuration to `pyproject.toml`:
  - **`[tool.ruff]`**:
    - lint `select` includes `E`, `F`, `I`, `B`, `UP`, `S` (security) and `PGH` (no bare `noqa`);
    - `per-file-ignores` allows `S101` under `tests/`, with a comment explaining that this is policy, not a suppression (research R11).
  - **`[tool.pyright]`**: strict for `src/`, standard for `tests/` and `tools/`.
  - **`[tool.pytest.ini_options]`**: `testpaths`, plus markers `unit` and `integration`.
- [X] T003 Add the import-linter contracts to `pyproject.toml` under `[tool.importlinter]`, per research R5, with `include_external_packages = true`:
  1. layers `text2sql.api` > `text2sql.adapters` > `text2sql.core`;
  2. `text2sql.core` forbidden from `text2sql.config`, fastapi, starlette, uvicorn, pydantic, pydantic_settings, sqlalchemy, psycopg, structlog, opentelemetry;
  3. `text2sql.adapters` forbidden from `text2sql.config`.
- [X] T004 [P] Create the empty package skeleton:
  - `src/text2sql/__init__.py`, plus `api/`, `adapters/`, `core/`, `config/` each with an `__init__.py` (plan.md Project Structure);
  - `tests/unit/` and `tests/integration/`.
- [X] T005 [P] Create `.gitignore` (Python, `.venv`, reports), `.dockerignore` (everything except `src/`, `pyproject.toml`, `uv.lock`), and `.gitattributes` (`* text=auto eol=lf`, so shell, YAML and Python files stay identical on Windows and Linux CI).
- [X] T006 Run `uv lock` and commit `uv.lock`. Verify that `uv sync` installs `dev` but not `ci`, and that `uv run lint-imports` passes on the empty skeleton.

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: settings, which both US1 (the database probe) and US4 (registering secrets with the redactor) need.

**⚠️ CRITICAL**: US1 and US4 cannot start until this phase is complete.

- [X] T007 Write failing unit tests in `tests/unit/test_settings.py` for `text2sql.config.settings.Settings`:
  - every field loads from its `TEXT2SQL_` environment variable, with the defaults and rules of data-model.md `Settings.db_host`, `Settings.db_port`, `Settings.db_name`, `Settings.db_user`, `Settings.db_password`, `Settings.db_probe_timeout_seconds` and `Settings.log_level`;
  - `repr()`, `str()` and `model_dump()` never reveal `db_password`;
  - a missing `TEXT2SQL_DB_PASSWORD` raises an error that names the variable but contains no value.
- [X] T008 Implement `src/text2sql/config/settings.py` (pydantic-settings `BaseSettings`, `env_prefix="TEXT2SQL_"`) with the fields data-model.md `Settings.db_host`, `Settings.db_port`, `Settings.db_name`, `Settings.db_user`, `Settings.db_password` (`SecretStr`), `Settings.db_probe_timeout_seconds` and `Settings.log_level`, per research R2, so that T007 passes. Add a helper `secret_values()` that returns the plain secret strings, for the log redactor to use (US4).

**Checkpoint**: settings are ready, so user story work can begin.

---

## Phase 3: User Story 1 - Run the app locally with one command (Priority: P1) 🎯 MVP

**Goal**: `uv run tools/dev.py up` on Windows starts the API and PostgreSQL in kind. `/health` reports healthy, or unhealthy with `database: unreachable`.

**Independent Test**: quickstart.md section 1. On a fresh clone, `uv run tools/dev.py up` leads to `/health` returning 200 healthy within 15 minutes (SC-001). Scaling Postgres to 0 makes it return 503 unhealthy with no connection details. `reset` works.

### Tests for User Story 1 ⚠️ write first, see them fail

- [X] T009 [P] [US1] Create `deploy/k8s/postgres-deployment.yaml` before the tests that read it:
  - a 1-replica Deployment `postgres` in namespace `text2sql`, image `postgres:<major>-alpine@sha256:<digest>`;
  - `emptyDir` volumes for `PGDATA`, `/var/run/postgresql` and `/tmp`;
  - `runAsNonRoot`, `runAsUser: 70`, `readOnlyRootFilesystem`, all capabilities dropped, `seccompProfile: RuntimeDefault`, `automountServiceAccountToken: false`, resource requests and limits;
  - env from Secret `text2sql-db` (research R7).
- [X] T010 [P] [US1] Create the shared integration fixture in `tests/integration/conftest.py`. It starts a Testcontainers PostgreSQL using the **image line read from `deploy/k8s/postgres-deployment.yaml`** (one pin, research R17), and yields connection parts plus a function that stops the container.
- [X] T011 [P] [US1] Write failing unit tests in `tests/unit/test_health_report.py` for core:
  - data-model.md `HealthReport.status` is `healthy` only when every data-model.md `DependencyCheck.status` is `reachable`;
  - an empty data-model.md `HealthReport.checks` gives `unhealthy`;
  - data-model.md `DependencyStatus` has exactly two values.
- [X] T012 [P] [US1] Write failing integration tests in `tests/integration/test_postgres_probe.py` for data-model.md `DependencyProbe.check`:
  - it returns `reachable` against the running container;
  - it returns `unreachable` (never raises) when the container is stopped and when the host is wrong;
  - with the database stopped, it returns within `Settings.db_probe_timeout_seconds` plus 1 s.
- [X] T013 [P] [US1] Write failing integration tests in `tests/integration/test_health_endpoint.py`, using `fastapi.testclient.TestClient` on `create_app()` wired to the container:
  - `GET /health` gives 200 and the `HealthReport` body from `contracts/health-api.openapi.yaml`;
  - after stopping the container it gives 503 `unhealthy`/`unreachable`, and the body contains no host, user, password or port (FR-005);
  - `GET /health/live` gives 200 `{"status":"alive"}` even when the database is down;
  - with the database **never started** (a probe pointed at a closed port), `create_app()` still starts, `GET /health/live` gives 200 and `GET /health` gives 503 (spec edge case: the database starts after the API; research R6).
- [X] T014 [P] [US1] Write a failing unit test in `tests/unit/test_openapi_contract.py`: `create_app(probe=<stub>)` produces an `/openapi.json` whose `/health` and `/health/live` responses (including the 200, 503 and 500 codes) and response schemas match `contracts/health-api.openapi.yaml`.
- [X] T015 [P] [US1] Write failing unit tests in `tests/unit/test_dev_cli.py` for `tools/dev.py`, with `shutil.which` and `subprocess.run` replaced by fakes (no real Docker):
  - `check-prereqs` prints `OK`/`MISSING: <name> — install: <url>` for each of docker, kind, kubectl, uv and git, and fails when `docker info` fails;
  - `check-prereqs` prints the `WARNING: kind … is older than …` line when the faked `kind version` is below `MIN_KIND_VERSION`, and still exits 0;
  - `up` creates the cluster without an `--image` flag;
  - `up` stops at the first failed step with a message naming it;
  - every subprocess call is a list, never `shell=True`;
  - the generated password never appears in printed output (contracts/dev-cli.md).

### Implementation for User Story 1

- [X] T016 [US1] Implement `src/text2sql/core/health.py`, standard library only:
  - `DependencyStatus` enum, frozen `DependencyCheck` and `HealthReport` dataclasses, and the `DependencyProbe` `Protocol`, per data-model.md `DependencyStatus`, `DependencyCheck.name`, `DependencyCheck.status`, `HealthReport.status`, `HealthReport.checks` and `DependencyProbe.check`;
  - an `evaluate(probes)` function that builds the report (fail closed).

  This makes T011 pass.
- [X] T017 [US1] Implement `src/text2sql/adapters/postgres_probe.py`, `PostgresProbe`:
  - it is built from connection values passed in, never from settings, per the import contract;
  - it implements data-model.md `DependencyProbe.check` (never raises);
  - it builds the URL with `sqlalchemy.URL.create("postgresql+psycopg", …)`, uses `pool_pre_ping` and passes data-model.md `Settings.db_probe_timeout_seconds` unchanged as `connect_args={"connect_timeout": …}` (research R1), and runs `text("SELECT 1")`;
  - any exception means `unreachable`, logged through stdlib `logging` with no connection details (research R1, R6).

  This makes T012 pass.
- [X] T018 [US1] Implement `src/text2sql/api/health.py` (`GET /health` returns 200 or 503 with the `HealthReport` body; `GET /health/live`) and `src/text2sql/api/app.py` `create_app()`, the composition root:
  - `create_app(probe=None)` (research R5): when `probe` is `None` it loads `Settings` and builds `PostgresProbe`; tests pass a stub `DependencyProbe` instead. It then registers routes;
  - it never connects at startup: SQLAlchemy's engine connects lazily on the first `check()`, so the app starts while the database is down (research R6);
  - the 503 and 500 responses are declared in the route metadata (research R6).

  This makes T013 and T014 pass.
- [X] T019 [P] [US1] Create the multi-stage `Dockerfile`:
  - a named `FROM ghcr.io/astral-sh/uv:<version>@sha256:… AS uv` stage;
  - a builder on `python:3.12-slim@sha256:…` that runs `uv sync --frozen --no-dev --no-editable`;
  - a runtime stage on the same pinned base that copies `/app/.venv` only, sets `USER 10001`, and runs `uvicorn text2sql.api.app:create_app --factory --host 0.0.0.0 --port 8000` (research R7).
- [X] T020 [P] [US1] Create `deploy/kind-config.yaml`: one control-plane node, with `extraPortMappings` from host port 8000 to container port 30080. No node image is set here or in `tools/dev.py`: kind uses its default node image for the installed kind version.
- [X] T021 [P] [US1] Create the rest of the manifests:
  - `deploy/k8s/namespace.yaml` (`text2sql`);
  - `deploy/k8s/api-deployment.yaml`: `text2sql-api`, image `text2sql:dev`, `imagePullPolicy: Never`, `TEXT2SQL_DB_*` env from Secret `text2sql-db`, the same hardened `securityContext` as T009 with `runAsUser: 10001`, an `emptyDir` `/tmp`, liveness and readiness probes on `/health/live`, and resource limits;
  - `deploy/k8s/api-service.yaml` (NodePort 30080);
  - `deploy/k8s/postgres-service.yaml`;
  - `deploy/k8s/kustomization.yaml` listing all of them.
- [X] T022 [US1] Implement `tools/dev.py` (standard library only) per contracts/dev-cli.md, making T015 pass:
  - `check-prereqs`, `up`, `status`, `down` and `reset`;
  - `check-prereqs` warns (exit code unchanged) when `kind version` is older than the `MIN_KIND_VERSION` constant, set to the kind version CI uses (research R8);
  - `up` is idempotent: create the cluster with kind's default node image (no `--image` flag) → `docker build -t text2sql:dev .` → `kind load docker-image` → create Secret `text2sql-db` from a `secrets.token_urlsafe` password passed to `kubectl` on **stdin**, if missing → `kubectl apply -k deploy/k8s` → `kubectl rollout status` → poll `/health` for up to 5 minutes;
  - it detects a half-created cluster and tells the developer to run `reset`.
- [X] T023 [US1] Manual check on Windows: run quickstart.md section 1 end to end (fresh clone → `up` → 200; scale Postgres to 0 → 503 with no connection details → scale back → 200; `up` twice; `reset`). Record the clone-to-healthy time (SC-001) in `specs/001-foundation-devsecops/acceptance-notes.md`.

**Checkpoint**: User Story 1 works and can be demonstrated on its own. This is the MVP.

---

## Phase 4: User Story 2 - Every change is checked automatically (Priority: P1)

**Goal**: every constitution pull-request gate runs as a required check on every pull request, a failing gate blocks merge, and suppressions are governed.

**Independent Test**: quickstart.md section 4. A clean pull request is all green and can merge. Each of the 4 planted-violation pull requests is blocked by the named check (SC-002, SC-003).

### Pin list and its reader (first needed by `pr.yml`, T030) ⚠️ test before code

- [X] T024 [P] [US2] Create `ci/tool-images.Dockerfile`, the pin list that is never built (research R9, R17). It has one `FROM <image>:<version>@sha256:<digest> AS <name>` line for each of `gitleaks`, `trivy`, `semgrep` and `zap` (`ghcr.io/zaproxy/zaproxy:<version>`, never `stable`, research R14), plus a header comment explaining the file's purpose.
- [X] T025 [P] [US2] Write failing unit tests in `tests/unit/test_ci_gates_image.py` for `tools/ci_gates.py image <name>`:
  - it prints the full `image:tag@sha256:…` reference for a known stage name;
  - it exits 1 with a clear message for an unknown name;
  - it rejects any `FROM` line in the file that has no digest (fail closed).
- [X] T026 [US2] Implement the `image` subcommand in `tools/ci_gates.py` using only the standard library (`argparse`, `re`), reading `ci/tool-images.Dockerfile`, so that T025 passes.

### Tests for User Story 2 ⚠️ write first, see them fail

- [X] T027 [P] [US2] Write failing unit tests in `tests/unit/test_suppressions_tool.py` for `tools/suppressions.py check`, using temporary directories with sample files:
  - **field validation**: a missing field fails; an unknown data-model.md `SuppressionRecord.tool` value fails; a data-model.md `SuppressionRecord.justification` shorter than 20 characters fails; an empty data-model.md `SuppressionRecord.owner` fails;
  - **expiry**: a data-model.md `SuppressionRecord.expires` of today or earlier fails, as does one more than 90 days ahead;
  - **uniqueness**: a duplicate (`SuppressionRecord.tool`, `SuppressionRecord.id`) fails;
  - **cross-checks with native ignore lists, in both directions** (contracts/suppressions-register.md rule 4):
    - `.gitleaksignore` (a commit-scoped fingerprint fails);
    - `.trivyignore.yaml`, including `expired_at` ≠ `expires`;
    - `# nosemgrep` with no rule id fails;
    - `# noqa: S###`;
    - `.zap/rules.tsv` `IGNORE` lines;
  - an empty register with empty ignore files passes;
  - `pip-audit-args` prints `--ignore-vuln <id>` only for active `pip-audit` entries.

### Implementation for User Story 2

- [X] T028 [US2] Implement `tools/suppressions.py` (standard library only: `tomllib`, `argparse`, `datetime`, `re`, `pathlib`) with the `check` and `pip-audit-args` subcommands. Its rules are those of contracts/suppressions-register.md 1–4, and its fields are data-model.md `SuppressionRecord.id`, `.tool`, `.justification`, `.owner` and `.expires`. Messages show the location and the rule broken, never a secret value. This makes T027 pass.
- [X] T029 [P] [US2] Create the starting-state register and ignore files, each with a header comment pointing to `CONTRIBUTING.md`:
  - `security/suppressions.toml` with a commented example entry and the two `ruff` entries the existing `# noqa:` comments in `tools/dev.py` need (`S603`: subprocess with list arguments built by the script, no shell; `S310`: `urlopen` on the fixed `http://localhost:8000/health`), each with justification, owner and an expiry of at most 90 days;
  - empty `.gitleaksignore`, `.trivyignore.yaml` and `.zap/rules.tsv`;
  - `.gitleaks.toml` (extends the default rules; the one configuration file shared by pre-commit and CI, research R12).
- [X] T030 [US2] Create `.github/workflows/pr.yml` with the 11 jobs from contracts/ci-gates.md "Pull request", using the exact job names (data-model.md `Gate.name`), each with data-model.md `Gate.trigger` = `pull-request` and data-model.md `Gate.blocks` = `true` (made real by branch protection in T035):
  - **Commands**: as in the research R9 table; Python tools via `uv run` / `uv run --group ci`; container tools via `docker run "$(uv run tools/ci_gates.py image <name>)"`.
  - **Trigger and permissions**: `on: pull_request` to `main` only; top-level `permissions: contents: read`.
  - **Pinning**: every `uses:` pinned to a full SHA with a `# vX.Y.Z` comment.
  - **Fail closed**: no `paths` filters and no `continue-on-error`.
  - **Speed**: `astral-sh/setup-uv` with caching.
  - **`dependency-scan`**: exports with `uv export --frozen --all-groups --format requirements-txt` and passes `$(uv run tools/suppressions.py pip-audit-args)`.
  - **`secret-scan`**: checks out with `fetch-depth: 0` and scans `origin/main..HEAD`.
- [X] T031 [P] [US2] Create `.github/dependabot.yml` per research R17, with `version: 2`, weekly schedules, a `minor`+`patch` group per ecosystem, majors ungrouped and no auto-merge. It covers three ecosystems now:
  - `uv` (`/`);
  - `docker` (`directories: ["/", "/deploy/k8s", "/ci"]`);
  - `github-actions` (`/`).

  The fourth, `pre-commit`, is added in T039 together with `.pre-commit-config.yaml` (research R17).
- [X] T032 [P] [US2] Create `.coderabbit.yaml`: automatic review of every pull request, with a profile asking for correctness and security review and path instructions referring reviewers to `.specify/memory/constitution.md` (research R13).
- [X] T033 [P] [US2] Create `.github/pull_request_template.md` with:
  - a summary;
  - a constitution checklist covering Principles I–IX;
  - a required item: "CodeRabbit review addressed, **or** the output of local `/code-review` and `/security-review` pasted below" (research R13 fallback).
- [X] T034 [US2] Write the US2 sections of `CONTRIBUTING.md`:
  - **"Gates"**: the table from contracts/ci-gates.md, with what each gate checks;
  - **"Branch protection"**: the exact settings from research R10;
  - **"Suppressing a finding"**: how to add a register entry and the matching native ignore entry;
  - **"Pins and Dependabot"**: versions only in the files listed in research R17, and a new tool's pin added in the same pull request;
  - **"Demonstrating the gates"**: the planted-violation procedure from quickstart.md section 4 (FR-014).
- [ ] T035 [US2] Manual, maintainer, on GitHub: push the branch, apply the branch protection settings from `CONTRIBUTING.md` → "Branch protection" to `main`, install the CodeRabbit app on the repository, and confirm that every pr.yml job appears as a required check.
- [ ] T036 [US2] Manual: run the planted-violation demonstration (quickstart.md section 4: `demo/secret`, `demo/vuln-dep`, `demo/type-error`, `demo/lint`, plus a clean pull request, plus the optional fail-closed check with an unreachable vulnerability database). Record links and the 4-out-of-4 result (SC-003) in `specs/001-foundation-devsecops/acceptance-notes.md`, then close the demo pull requests and delete their branches.

**Checkpoint**: User Stories 1 and 2 both work. Every later change is now gated.

---

## Phase 5: User Story 3 - Catch problems before committing (Priority: P2)

**Goal**: local pre-commit refuses commits with a lint error, a formatting error or a secret, using the same rules as CI.

**Independent Test**: quickstart.md section 3. Each of the 3 planted commits is refused, and a clean commit succeeds (SC-004).

### Tests for User Story 3 ⚠️ write first, see them fail

- [X] T037 [P] [US3] Add failing unit tests to `tests/unit/test_suppressions_tool.py` for contracts/suppressions-register.md rule 5:
  - `check` fails when the gitleaks hook `rev` in `.pre-commit-config.yaml` and the `gitleaks` stage in `ci/tool-images.Dockerfile` have different **major** versions, and passes when only minor or patch versions differ (research R12);
  - `check` passes when `.pre-commit-config.yaml` is absent.

### Implementation for User Story 3

- [X] T038 [US3] Extend `tools/suppressions.py check` with the gitleaks major-version rule, so that T037 passes.
- [X] T039 [US3] Create `.pre-commit-config.yaml`:
  - two `repo: local` hooks (`language: system`): `ruff` (entry `uv run ruff check --force-exclude`) and `ruff-format` (entry `uv run ruff format --force-exclude`), both on `types: [python]`, so the ruff version and configuration come from `uv.lock` and `pyproject.toml` (research R12);
  - the official `gitleaks` hook pinned by `rev`, with the same major version as `ci/tool-images.Dockerfile`, using `.gitleaks.toml`;
  - add the `pre-commit` ecosystem (`/`, weekly, `minor`+`patch` group) to `.github/dependabot.yml`, now that the file it watches exists (research R17).
- [X] T040 [US3] Add a "Pre-commit" section to `CONTRIBUTING.md`: install with `uv run pre-commit install`; what each hook blocks; that bypassing it does not bypass CI.
- [X] T041 [US3] Manual: run quickstart.md section 3 (3 planted commits refused, a clean commit succeeds) and record 3 out of 3 (SC-004) in `specs/001-foundation-devsecops/acceptance-notes.md`.

**Checkpoint**: US1–US3 work independently.

---

## Phase 6: User Story 4 - Every request is traceable (Priority: P2)

**Goal**: every request has a W3C trace ID that is returned in `X-Trace-Id` and appears in every JSON log line for that request. No secret ever appears in a log.

**Independent Test**: quickstart.md section 2, plus `uv run pytest tests/integration -k log_safety` (SC-005, SC-006).

### Tests for User Story 4 ⚠️ write first, see them fail

- [ ] T042 [P] [US4] Write failing unit tests in `tests/unit/test_redaction.py` for the `redact` processor in `text2sql.config.logging`, covering each redaction rule in data-model.md `LogEntry`:
  - values under sensitive keys are replaced with `[REDACTED]`, including nested dicts and lists;
  - a registered secret value inside any string, and inside formatted exception text, is replaced;
  - URL credentials are masked (`scheme://[REDACTED]@host`);
  - non-sensitive fields are unchanged.
- [ ] T043 [P] [US4] Write failing unit tests in `tests/unit/test_traceparent.py` for the header validator in `text2sql.api.tracing`, covering every row of contracts/tracing-headers.md "Incoming": a valid header is accepted; a 56+ character header is `oversized`; uppercase hex, version `ff` and garbage are `malformed`; all-zero trace or parent ids are `zero_id`; two headers are `duplicate`. The tests also check data-model.md `TraceContext.trace_id` and `TraceContext.span_id` formats and `TraceContext.source`.
- [ ] T044 [P] [US4] Write failing unit tests in `tests/unit/test_tracing_middleware.py` (TestClient on `create_app(probe=<stub>)`; logs captured as JSON lines) for each of contracts/tracing-headers.md "Test cases" 1–5:
  - with no header, a new `X-Trace-Id` and `traceparent` are returned;
  - with a valid header, the incoming trace-id is echoed;
  - with an invalid header, the request still gets 200 with a new id, and a `trace_header_rejected` warning is logged without the raw value;
  - a route that raises gives 500 with the `Error` body, whose `trace_id` equals the header;
  - a 404 still carries `X-Trace-Id`;
  - every log line for the request contains the same `trace_id` and `span_id`, and validates against `contracts/log-entry.schema.json`.
- [ ] T045 [P] [US4] Write a failing integration test in `tests/integration/test_log_safety.py` (FR-022):
  - settings use a planted unique password (`TEXT2SQL_DB_PASSWORD`), plus a planted test secret registered with the redactor;
  - it captures all stdout log output across app start-up, a `/health` request, a request that raises, and a `/health` request after the database container is stopped;
  - it asserts that neither planted value, nor any `user:password@` URL, appears anywhere.

### Implementation for User Story 4

- [ ] T046 [US4] Implement `src/text2sql/config/logging.py` per research R3, making T042 pass:
  - `configure_logging(level, secret_values)` with the structlog processor chain `merge_contextvars` → timestamp/level/logger/`process="api"` → `format_exc_info` → `redact` → `JSONRenderer`;
  - routes stdlib `logging` and Uvicorn's loggers through `structlog.stdlib.ProcessorFormatter`, so every line is JSON, per data-model.md `LogEntry` and `contracts/log-entry.schema.json`.
- [ ] T047 [US4] Implement `src/text2sql/api/tracing.py` per research R4 and contracts/tracing-headers.md, making T043 pass:
  - a `validate_traceparent(values) -> (ok, reason)` function;
  - middleware that extracts accepted headers with OpenTelemetry's `TraceContextTextMapPropagator` (otherwise starts a new trace) and starts a server span on a `TracerProvider` with no exporter;
  - it binds and later clears data-model.md `TraceContext.trace_id` and `TraceContext.span_id` in the structlog contextvars, and records data-model.md `TraceContext.source` (`incoming` only for an accepted header) as a span attribute;
  - it always sets the `X-Trace-Id` and `traceparent` response headers, including on errors.
- [ ] T048 [US4] Wire US4 into `src/text2sql/api/app.py`. `create_app()` must:
  - call `configure_logging(settings.log_level, settings.secret_values())` first;
  - install the tracing middleware as the outermost layer;
  - add an exception handler that returns 500 `{"error":"internal_error","trace_id":…}` (contracts/health-api.openapi.yaml `Error`) and logs the exception through the redacting logger.

  Also update the Dockerfile `CMD` to pass Uvicorn `--log-config` (or an equivalent setting) so the access logs use the JSON formatter. This makes T044 and T045 pass, and T013/T014 must still pass.
- [ ] T049 [US4] Manual: run quickstart.md section 2 against the kind cluster (valid and invalid `traceparent`, then check the pod logs) and record the result in `specs/001-foundation-devsecops/acceptance-notes.md`.

**Checkpoint**: US1–US4 work independently.

---

## Phase 7: User Story 5 - Deeper checks on main and releases (Priority: P3)

**Goal**: every merge to main runs ZAP and Schemathesis against the app in kind, and every release publishes a CycloneDX SBOM.

**Independent Test**: quickstart.md section 5. A merge to main shows green `dast` and `api-fuzz` jobs with report artifacts, and a release has `text2sql-<tag>.cdx.json` attached (SC-007).

### Tests for User Story 5 ⚠️ write first, see them fail

- [ ] T050 [P] [US5] Write failing unit tests in `tests/unit/test_ci_gates_zap.py` for `tools/ci_gates.py zap <report.json>` (research R14):
  - it exits 1 when any alert has `riskcode` 3 and its plugin id is not `IGNORE`d in `.zap/rules.tsv`;
  - it exits 0 for Medium, Low or Info alerts only, and for an ignored High alert;
  - it exits 1 when the report is missing or cannot be parsed (fail closed).

### Implementation for User Story 5

- [ ] T051 [US5] Implement the `zap` subcommand in `tools/ci_gates.py`, so that T050 passes.
- [ ] T052 [US5] Create `.github/workflows/main.yml` per research R14 and contracts/ci-gates.md "Main":
  - `on: push` to `main` plus `workflow_dispatch`; `permissions: contents: read`;
  - the `dast` and `api-fuzz` jobs each:
    - install kind and kubectl with the SHA-pinned `helm/kind-action` (`install_only: true`);
    - run `uv run tools/dev.py up`;
  - **`dast`** runs `docker run --network host "$(uv run tools/ci_gates.py image zap)" zap-api-scan.py -t http://localhost:8000/openapi.json -f openapi -J zap.json -I`, then `uv run tools/ci_gates.py zap zap.json`;
  - **`api-fuzz`** runs `uv run --group ci schemathesis run http://localhost:8000/openapi.json --checks all`;
  - both upload their reports as artifacts, with no `continue-on-error`.
- [ ] T053 [P] [US5] Create `.github/workflows/release.yml` per research R15:
  - `on: release: types: [published]`; job `sbom` with `permissions: contents: write`;
  - it builds the image, then runs the Trivy image from `ci/tool-images.Dockerfile` with `trivy image --format cyclonedx --output text2sql-${{ github.event.release.tag_name }}.cdx.json`, then `gh release upload` (data-model.md `SBOM`).
- [ ] T054 [US5] Manual: merge a clean pull request and create release `v0.1.0`. Confirm that `dast` and `api-fuzz` pass with artifacts, and that the SBOM lists Debian packages plus `fastapi` and `psycopg`. Record the result (SC-007) in `specs/001-foundation-devsecops/acceptance-notes.md`.

**Checkpoint**: all five user stories work independently.

---

## Phase 8: Polish & Cross-Cutting Concerns

- [ ] T055 Complete `CONTRIBUTING.md` (FR-026): add a "Prerequisites" section (Docker Desktop with WSL2, kind with its minimum version `MIN_KIND_VERSION`, kubectl, uv, git, with install links), "Run the app" (`tools/dev.py` commands), "Running tests locally" (quickstart.md section 6) and "Import boundaries" (add every new runtime dependency to import-linter contract 2, research R5), so that it contains every topic FR-026 lists.
- [ ] T056 [P] Add a short `README.md` that links to `CONTRIBUTING.md` and `specs/001-foundation-devsecops/quickstart.md` and gives the one-command start.
- [ ] T057 [P] Create `docs/adr/` with three short decision records (constitution 2.2.1: decisions affecting several features), each with Context, Decision, Consequences and a link to its research.md entry: `docs/adr/0001-dependabot-and-pin-list.md` (research R9, R17), `docs/adr/0002-coderabbit-review.md` (research R13) and `docs/adr/0003-postgresql-driver.md` (research R1).
- [ ] T058 Run the full local suite from quickstart.md section 6 (ruff, pyright, lint-imports, unit tests, integration tests, `tools/suppressions.py check`) and fix anything that fails.
- [ ] T059 Verify research R17's open item on the first Dependabot `docker` pull request: confirm that the digest in `deploy/k8s/postgres-deployment.yaml` is updated together with the tag. If it is not, apply the recorded fallback (declare Postgres in `ci/tool-images.Dockerfile` and have `tools/dev.py` run `kustomize edit set image`) and note the outcome in `specs/001-foundation-devsecops/research.md` R17.
- [ ] T060 Final acceptance: check that `specs/001-foundation-devsecops/acceptance-notes.md` covers SC-001 to SC-008, including how long the pull request gates took (SC-008: under 15 minutes), then mark the spec status as complete in `specs/001-foundation-devsecops/spec.md`.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: has no dependencies. T001 → T002 → T003 (same file) → T006. T004 and T005 can run in parallel with them.
- **Foundational (Phase 2)**: depends on Setup. It blocks US1 and US4, which use `Settings`.
- **US1 (Phase 3)**: depends on Foundational only. `tools/dev.py` uses kind's default node image, so it needs no pin list.
- **US2 (Phase 4)**: depends on Setup only. It starts with the pin list and its reader (T024 → T025 → T026), which `pr.yml` (T030) needs for its container tools. `pr.yml`'s `image-scan` job also builds US1's `Dockerfile` (T019), so in practice US2's workflow follows US1, but T024–T028 can be built in parallel with US1.
- **US3 (Phase 5)**: depends on T028 (it extends `tools/suppressions.py`) and T024 (its gitleaks major-version check reads the `gitleaks` stage in the pin list).
- **US4 (Phase 6)**: depends on Foundational and on T018 (`create_app()` exists to wire into).
- **US5 (Phase 7)**: depends on US1 (`tools/dev.py up` in CI) and on US2's T026 (the `zap` and `trivy` image references). Its jobs also report under US2's branch protection.
- **Polish (Phase 8)**: depends on every story being complete. T057 (decision records) depends only on research.md, so it can be written at any time.

### User Story Dependencies

```text
Setup ─► Foundational ─► US1 (MVP) ─┬─► US4
   │                                └─► US5 ◄─┐
   └──► US2 (pin list T024–T026 first) ───────┴─► US3
```

### Within Each User Story

- Tests are written first and **seen failing** before the code (Principle VI).
- Core → adapter → API → packaging → developer command.
- Manual verification tasks come last in each story and record their results in `acceptance-notes.md`.

### Parallel Opportunities

- Setup: T004 and T005 together, alongside T001–T003.
- US1 tests: T009–T015 together (T010 only needs T009's file to exist). In implementation, T019–T021 run alongside T016–T018.
- US2: T024 and T025 together, then T026. T029, T031, T032 and T033 together, once T027 is written.
- US4 tests: T042–T045 together.
- Polish: T056 and T057 together.
- Across stories: once US1 is done, US4 (app code) and US5 (workflows) touch different files, except `app.py`/`Dockerfile`, which only US4's T048 edits.

---

## Parallel Example: User Story 1

```text
# Write all US1 tests at once (after T009 creates the Postgres manifest):
Task: "T011 core HealthReport unit tests in tests/unit/test_health_report.py"
Task: "T012 PostgresProbe integration tests in tests/integration/test_postgres_probe.py"
Task: "T013 /health endpoint integration tests in tests/integration/test_health_endpoint.py"
Task: "T014 OpenAPI contract test in tests/unit/test_openapi_contract.py"
Task: "T015 dev CLI unit tests in tests/unit/test_dev_cli.py"

# Packaging alongside the app code:
Task: "T019 Dockerfile"
Task: "T020 deploy/kind-config.yaml"
Task: "T021 remaining deploy/k8s manifests"
```

## Parallel Example: User Story 4

```text
Task: "T042 redaction tests in tests/unit/test_redaction.py"
Task: "T043 traceparent validator tests in tests/unit/test_traceparent.py"
Task: "T044 middleware tests in tests/unit/test_tracing_middleware.py"
Task: "T045 log-safety integration test in tests/integration/test_log_safety.py"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Phase 1 Setup, then Phase 2 Foundational.
2. Phase 3 US1, then **stop and validate** with quickstart.md section 1 (T023).
3. The result is a running, health-checked skeleton on Windows.

### Incremental Delivery

1. Add **US2** straight after the MVP. It is also P1, and once branch protection is on (T035), every later task arrives through a gated pull request.
2. Then US3 (pre-commit), US4 (traceability), US5 (main and release checks).
3. Each story ends with its manual verification task recorded in `acceptance-notes.md`.

### Learning-paced delivery (this project)

Per `CLAUDE.md`, each implementation task starts with a short agreed approach. Good places to
pause, where you can write a key piece yourself:

- `evaluate()` in T016 (fail-closed aggregation);
- the `redact` processor in T046;
- `validate_traceparent` in T047.

---

## Notes

- [P] = different files, no dependency on unfinished tasks.
- Commit after each task or logical group, through a pull request once T035 is done.
- Never write a version or digest outside the files listed in research R17.
