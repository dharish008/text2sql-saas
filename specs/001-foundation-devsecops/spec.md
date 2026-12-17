# Feature Specification: Foundation and DevSecOps Pipeline

**Feature Branch**: `001-foundation-devsecops`

**Created**: 2026-12-14

**Status**: Draft

**Input**: User description: "Foundation and DevSecOps pipeline for text2sql. Give the project a working skeleton and an automated safety net before any product feature is built, so every later feature starts with the checks the constitution requires already in place. The users of this feature are developers and contributors."

## Clarifications

### Session 2026-12-15

- Q: Will the project's GitHub repository be public or private? → A: Public, so merge-blocking branch protection and CI minutes are free.
- Q: How should we prove the checks really catch the planted problems? → A: A documented demonstration done by hand, run when this feature is accepted and again whenever someone chooses to; no automated self-test.
- Q: Which program should Windows developers use to run containers for the local cluster? → A: Docker Desktop with the WSL2 backend.

## User Scenarios & Testing *(mandatory)*

The users of this feature are **developers and contributors** to text2sql. The feature delivers
no product capability to end customers; its value is that every later feature (002 onward) is
built on a running skeleton with the constitution's quality and security gates already enforced.

### User Story 1 - Run the app locally with one command (Priority: P1)

A developer on a Windows machine clones the repository and runs a single documented command.
That command brings up a local cluster containing the API process and the application
database. The developer then calls the health check and sees that the app is
healthy, including a clear statement of whether the application database is reachable.

**Why this priority**: Nothing else can be built, tested or scanned without a running app.
The deeper checks in User Story 5 also need this local cluster to run against.

**Independent Test**: On a clean Windows machine with the documented prerequisites installed,
clone the repository, run the one start command, and call the health check. Delivers a running
skeleton that later features extend.

**Acceptance Scenarios**:

1. **Given** a fresh clone on Windows with the documented prerequisites installed, **When** the
   developer runs the single start command, **Then** the API process and the application database
   are both running in the local cluster without further manual steps.
2. **Given** the local cluster is running, **When** the developer calls the health check,
   **Then** it reports "healthy" and reports the application database as reachable.
3. **Given** the local cluster is running but the application database has been stopped,
   **When** the developer calls the health check, **Then** it reports "unhealthy" and states
   that the application database is unreachable, without exposing connection details.
4. **Given** the local cluster is running, **When** the developer runs the documented stop or
   reset command, **Then** the cluster is removed and a later start command works again from
   scratch.

---

### User Story 2 - Every change is checked automatically (Priority: P1)

A contributor opens a pull request. Every pull-request gate listed in the constitution runs
automatically. If any gate fails, the pull request cannot be merged. Deliberately planting a
violation proves each gate works: a fake secret, a known-vulnerable dependency, a type error
and a lint error each cause a failing, merge-blocking result.

**Why this priority**: The constitution (Principle IX) requires automated, merge-blocking
security and quality checks on every change. Setting them up before any product code exists
means no feature ever ships without them.

**Independent Test**: Open four throw-away pull requests, each planting exactly one violation
(fake secret, known-vulnerable dependency, type error, lint error); confirm each is blocked
from merging and names the failing gate. Open a clean pull request and confirm all gates pass.

**Acceptance Scenarios**:

1. **Given** a pull request with no violations, **When** it is opened, **Then** every
   constitution pull-request gate runs and all pass, and the pull request is allowed to merge.
2. **Given** a pull request that adds a fake secret, **When** it is opened, **Then** the secret
   scan gate fails and the merge is blocked.
3. **Given** a pull request that adds a dependency with a known high or critical vulnerability,
   **When** it is opened, **Then** the dependency scan gate fails and the merge is blocked.
4. **Given** a pull request that introduces a type error, **When** it is opened, **Then** the
   type-check gate fails and the merge is blocked.
5. **Given** a pull request that introduces a lint error, **When** it is opened, **Then** the
   lint gate fails and the merge is blocked.
6. **Given** a pull request where core code imports a vendor library directly (breaking the
   dependency rule in Principle IV), **When** it is opened, **Then** the import-boundary gate
   fails and the merge is blocked.
7. **Given** a pull request whose container image or cluster manifest has a high or critical
   finding (for example, the container runs as root), **When** it is opened, **Then** the
   image/manifest scan gate fails and the merge is blocked.
8. **Given** a finding that the team has decided to suppress, **When** the suppression is
   recorded without a justification, owner and expiry date, **Then** the pipeline fails; **and
   when** a recorded suppression has passed its expiry date, **Then** the pipeline fails.

---

### User Story 3 - Catch problems before committing (Priority: P2)

A developer installs the local pre-commit checks once with a documented command. From then on,
any commit that contains a lint error, a formatting error or a secret is stopped before it is
created, with a message saying what was wrong and where.

**Why this priority**: The constitution asks for security to "shift left". Catching problems
before they reach a pull request is faster for the developer, but the pull-request gates in
User Story 2 remain the real safety net, so this is P2.

**Independent Test**: After installing the hooks, attempt three commits — one with a lint
error, one with a formatting error, one with a fake secret — and confirm each is refused; then
commit a clean change and confirm it succeeds.

**Acceptance Scenarios**:

1. **Given** pre-commit checks are installed, **When** a developer commits a file with a lint
   error, **Then** the commit is refused and the error location is shown.
2. **Given** pre-commit checks are installed, **When** a developer commits a badly formatted
   file, **Then** the commit is refused (the formatter may fix the file, which the developer
   re-stages).
3. **Given** pre-commit checks are installed, **When** a developer commits a file containing a
   fake secret, **Then** the commit is refused and the file and line are shown.
4. **Given** pre-commit checks are installed, **When** a developer commits a clean change,
   **Then** the commit succeeds.

---

### User Story 4 - Every request is traceable (Priority: P2)

Every request to the API gets a trace ID. The trace ID is returned to the caller in the
response, and it appears in every structured log entry written while handling that request. No
secret or credential ever appears in any log entry.

**Why this priority**: Principle VII makes tracing and safe logging mandatory. Building it into
the skeleton now means every later endpoint inherits it, but the app can run without it, so P2.

**Independent Test**: Call the health check, read the trace ID from the response, and confirm
every log entry for that request carries the same ID and that no log entry contains a planted
test secret or the database password.

**Acceptance Scenarios**:

1. **Given** the app is running, **When** a caller makes any API request without a trace ID,
   **Then** the response includes a newly generated trace ID.
2. **Given** the app is running, **When** a caller makes a request that already carries a valid
   trace ID from an upstream system, **Then** the same trace ID is used and returned.
3. **Given** a request has been handled, **When** the log entries for it are inspected, **Then**
   every entry is structured (machine-readable fields) and carries that request's trace ID.
4. **Given** the app is configured with database credentials and a planted test secret, **When**
   the app starts, handles requests and handles an error (including a database connection
   failure), **Then** neither the credentials nor the test secret appear in any log entry.
5. **Given** a request fails with an unexpected error, **When** the caller receives the error
   response, **Then** it contains the trace ID and no internal details such as stack traces or
   connection strings.

---

### User Story 5 - Deeper checks on main and releases (Priority: P3)

Every merge to main automatically starts the app in the local-style cluster inside the
pipeline and runs a dynamic security scan and API fuzzing against it. Every release publishes
a software bill of materials (SBOM) listing every component shipped.

**Why this priority**: These checks are required by the constitution for main and releases,
but they add little until there is a real API surface to test; they depend on User Story 1.

**Independent Test**: Merge a trivial change to main and confirm the dynamic scan and API
fuzzing both run against the running app and report results; create a release and confirm an
SBOM is attached to it.

**Acceptance Scenarios**:

1. **Given** a change is merged to main, **When** the main pipeline runs, **Then** it starts the
   app in a cluster, runs the dynamic security scan and API fuzzing against it, and fails if
   either reports a high or critical finding.
2. **Given** the API fuzzing runs, **When** it generates requests from the published API
   description, **Then** any server error (5xx) or response that does not match the API
   description is reported as a failure.
3. **Given** a release is created, **When** the release pipeline finishes, **Then** an SBOM is
   published with the release and lists the application's dependencies and container contents.

---

### Edge Cases

- The start command is run when a cluster from a previous run already exists: it MUST either
  reuse it cleanly or tell the developer how to reset, never leave a half-working state.
- A required prerequisite (container runtime, cluster tool) is missing or not running: the
  start command MUST stop early with a message naming the missing item.
- The application database takes longer to start than the API: the health check reports the
  database as unreachable until it is ready, then healthy, without the API crashing.
- A gate's tool or vulnerability database is temporarily unreachable in CI: the gate MUST fail
  (fail closed, Principle II), not pass silently.
- A pull request touches no Python code (e.g. docs only): gates still run and pass; none are
  skipped silently.
- A developer bypasses the local pre-commit checks: the same lint, format and secret checks
  still run on the pull request and block the merge.
- A caller sends a malformed or oversized trace ID: it is rejected and replaced with a new one,
  never echoed back unsafely or written to logs as-is.
- A secret appears inside an exception message or a configuration dump: it is still redacted
  before logging.
- A pull request comes from a fork of the public repository: every pull-request gate still runs
  and can block it, and no repository secret is exposed to code from the fork.

## Requirements *(mandatory)*

### Functional Requirements

**Local environment (US1)**

- **FR-001**: The project MUST provide one documented command that, on Windows, creates a local
  cluster and starts the API process and the application database in it.
- **FR-002**: The project MUST document the prerequisites for the start command, and the command
  MUST check for them (including that Docker Desktop is installed and running) and stop with a
  clear message if any is missing.
- **FR-003**: The project MUST provide documented commands to stop and fully reset the local
  cluster.
- **FR-004**: The API MUST expose a health check that reports overall status (healthy/unhealthy)
  and, separately, whether the application database is reachable.
- **FR-005**: The health check MUST report unhealthy when the application database is not
  reachable, and MUST NOT expose connection strings, hostnames with credentials, or passwords.
- **FR-006**: The application MUST be a single package; in this feature it runs only the API
  process, with no other deployable service (Principle V).
- **FR-007**: Container images MUST be built from pinned minimal base images and run as non-root;
  database and service credentials MUST NOT be stored in code, committed files or images.

**Pull-request gates (US2)**

- **FR-008**: Every pull request MUST automatically run every pull-request gate listed in the
  constitution's Development Workflow section: lint, type check with zero errors, import
  boundary check, unit tests, static security analysis, dependency vulnerability scan, secret
  scan, and container image and cluster manifest scan.
- **FR-009**: Any failing gate MUST block the pull request from merging into main, enforced by
  branch protection on main that requires every gate to pass (no direct pushes to main).
- **FR-010**: High or critical findings from any security gate MUST fail that gate.
- **FR-011**: The import-boundary rules MUST already encode Principle IV (core code depends only
  on project-defined interfaces; only adapters import vendor libraries), even though few
  adapters exist yet.
- **FR-012**: Every suppressed finding MUST be recorded in one place with a justification, an
  owner and an expiry date; a suppression missing any of these, or past its expiry date, MUST
  fail the pipeline.
- **FR-013**: Every pull request MUST receive an automated code review and security review
  before merge, as the constitution requires.
- **FR-014**: The contributor guide MUST include a step-by-step manual procedure that plants each
  violation (fake secret, known-vulnerable dependency, type error, lint error) and shows it
  being caught; it MUST be run once when this feature is accepted, with the results recorded.
  No automated self-test of the gates is required.

**Pre-commit checks (US3)**

- **FR-015**: The project MUST provide pre-commit checks, installable with one documented
  command, that run lint, formatting and secret scanning on staged changes.
- **FR-016**: A commit containing a lint error, formatting error or secret MUST be refused with
  a message naming the file and problem.
- **FR-017**: Pre-commit checks MUST use the same configuration and the same major tool version
  as the matching pull-request gates, so a change that passes locally does not fail the same
  check in CI.

**Traceability and safe logging (US4)**

- **FR-018**: Every API request MUST be assigned a trace ID, or reuse a valid incoming one, and
  that trace ID MUST be returned to the caller in every response, including error responses.
- **FR-019**: All application logs MUST be structured, and every log entry
  written while handling a request MUST include that request's trace ID.
- **FR-020**: Logging MUST redact secrets and credentials (including database passwords,
  connection strings, tokens and configured secret values) before any log entry is written.
- **FR-021**: Error responses to callers MUST NOT include stack traces, connection strings or
  other internal details.
- **FR-022**: An automated test MUST prove that a planted test secret and the database
  credentials never appear in logs across startup, normal requests and error paths.

**Main and release checks (US5)**

- **FR-023**: Every merge to main MUST start the app in a cluster inside the pipeline and run a
  dynamic application security scan against the running API; high or critical findings fail
  the run.
- **FR-024**: Every merge to main MUST run API fuzzing generated from the app's published API
  description against the running API; server errors or responses that do not match the
  description fail the run.
- **FR-025**: Every release MUST publish a software bill of materials covering application
  dependencies and container image contents.

**Documentation**

- **FR-026**: The project MUST include a contributor guide covering prerequisites, starting and
  resetting the local app, installing pre-commit checks, the list of gates and what each one
  checks, and how to record a suppression.

### Key Entities

- **Health report**: The result of the health check — overall status and the status of each
  dependency (in this feature, only the application database).
- **Trace ID**: A unique identifier per request that links the response and all log entries
  for that request.
- **Log entry**: A structured record with at least a timestamp, level, message, process name
  and trace ID (when inside a request); never contains secrets.
- **Gate**: A named automated check with a trigger (pre-commit, pull request, merge to main,
  release), a pass/fail result and a blocking effect.
- **Suppression record**: An accepted finding, with the finding identifier, justification,
  owner and expiry date.
- **SBOM**: The published list of components in a release.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A developer on Windows with prerequisites installed goes from a fresh clone to a
  healthy health check in under 15 minutes, using only the documented commands (target: one
  start command after cloning).
- **SC-002**: 100% of pull requests run every applicable constitution pull-request gate; no
  pull request is merged with a failing gate.
- **SC-003**: Each of the four planted violations (fake secret, known-vulnerable dependency,
  type error, lint error) is caught and blocks merge in 4 out of 4 attempts.
- **SC-004**: Each of the three planted pre-commit violations (lint error, formatting error,
  fake secret) stops the commit in 3 out of 3 attempts.
- **SC-005**: 100% of API responses, including errors, carry a trace ID, and 100% of log
  entries written during a request carry that same trace ID.
- **SC-006**: Zero occurrences of planted test secrets or database credentials in logs across
  the automated log-safety test.
- **SC-007**: 100% of merges to main run the dynamic security scan and API fuzzing against the
  running app, and 100% of releases have a published SBOM.
- **SC-008**: Pull-request gates complete in under 15 minutes for a typical change, so the safety
  net does not slow contributors down enough to tempt them to bypass it.

## Assumptions

- Developers use Windows with Docker Desktop (WSL2 backend) as the container runtime, plus the
  local cluster tool; the exact list is documented by this feature. Docker Desktop is free for
  this project under its personal, small-business and open-source terms, and is a
  development-only tool (exempt from the constitution licence rule). Other operating systems are not tested but are not
  deliberately broken.
- The repository is a public GitHub repository; its CI service and branch protection are used
  on the free tier (constitution cost rule).
- The automated code review and security review (FR-013) uses a free or already-available
  mechanism; the exact mechanism is chosen in the plan.
- "Release" means creating a version tag / release on the repository host.
- The application database in the local cluster is the project's own application database
  (PostgreSQL per the constitution Stack) and holds no customer data; no schema beyond what the
  health check needs is created in this feature.
- The API exposes only the health endpoints (and its machine-readable API description) in this
  feature, which is enough surface for the dynamic scan and fuzzing to run.
- Out of scope: customer database connections and the five-database test setup (feature 003),
  login and tenants (feature 002), any LLM use, eval suite or prompt red-team testing (feature
  007 onward), any user interface, and the worker process (arrives with feature 005, the first
  background job).
