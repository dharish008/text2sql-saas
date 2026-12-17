# text2sql Constitution

## Core Principles

### I. Layered Read-Only Data Access

- Customer databases are only ever read.
- Read-only MUST be enforced in independent layers: a read-only login, a read-only session,
  static SQL validation and execution limits. No single layer is trusted alone.
- No feature may add a write path to a customer database.
- Specific limits (validation rules, timeouts, row caps) are defined in feature specs, not here.

Rationale: the system executes model-generated SQL against customer data, so any one layer
failing must not be enough to cause a write.

### II. Untrusted Input, Fail Closed

- User text, LLM output, retrieved documents and values read from customer databases are
  untrusted.
- SQL MUST NOT be built by joining strings. Values MUST be passed as bind parameters, and any
  change to a SQL statement MUST be made on its parsed syntax tree.
- If a safety or permission check raises an error or cannot reach a decision, the request MUST
  be rejected.

Rationale: prompt injection and SQL injection both enter through untrusted text, and an
ambiguous check that quietly lets a request through is a bypass.

### III. Least Privilege

- Users MUST only reach the databases, tables and columns they are permitted.
- This MUST be enforced before context retrieval and again on the generated SQL.
- Service accounts and containers MUST get only the permissions they need.

Rationale: the second check means a model referencing hidden objects is caught, and narrow
service permissions limit the damage of any compromise.

### IV. SOLID at the Seams

The LLM, identity provider, secret store, graph store and database dialects MUST sit behind
project-defined interfaces, applying SOLID:

- **Single responsibility**: each module has one reason to change.
- **Open/closed**: a new dialect, LLM or identity provider is added as a new adapter without
  editing core logic.
- **Liskov substitution**: every adapter of an interface MUST pass that interface's shared
  contract test suite.
- **Interface segregation**: interfaces stay small and role-specific; no catch-all interfaces.
- **Dependency inversion**: core logic depends only on interfaces; adapters are wired in one
  composition root; only adapters import vendor SDKs. This MUST be enforced by import-linter.

Outside these seams, use frameworks directly. SOLID is not a reason to add extra layers
(see Principle V).

Rationale: the SaaS and self-hosted editions need different vendors behind the same core, and
shared contract tests prove each adapter really is swappable.

### V. Simplicity

- Build the smallest design that meets the spec.
- The application is one Python package run as an API process and a worker process.
- Any additional deployable service MUST be justified in the plan's Complexity Tracking.
- Infrastructure listed under Stack (PostgreSQL, Neo4j, Valkey, Langfuse) is not counted as an
  additional deployable service.

Rationale: every extra service has to be deployed, secured, observed and tested.

### VI. Test-First and Integration-First (NON-NEGOTIABLE)

- Tests MUST be written before implementation and seen failing first.
- SQL behaviour MUST be tested against real containerised databases, not mocks.
- Unit tests MUST make no real network or LLM calls; the LLM is faked through its interface.

Rationale: mocks of SQL engines hide dialect differences, and real LLM calls in unit tests
make them slow, costly and flaky.

### VII. Observable by Default

- Every request MUST carry a trace ID through all components.
- Logs MUST be structured.
- Secrets, credentials and result rows MUST NEVER appear in logs or traces.

Rationale: a multi-step agent can only be debugged if each step is traceable, and
observability data must not become a data leak.

### VIII. Measured AI Quality

- Any change to prompts, models, retrieval or the semantic layer MUST run the eval suite before
  merge.

Rationale: LLM behaviour changes in ways unit tests can't catch, so quality is measured
directly.

### IX. Security in the Pipeline (DevSecOps)

- Security checks MUST be automated, run on every change and shift left: local pre-commit
  hooks first, then CI.
- High or critical findings MUST block merge.
- Any suppressed finding MUST be recorded with a justification, an owner and an expiry date.
- Standing lint configuration (for example, allowing assert statements in tests) is policy, not a
  finding suppression: it lives in `pyproject.toml` with a comment explaining why, and changes
  through normal review. The suppression rule above applies to individual findings.

Rationale: security issues are cheapest to fix where they are introduced, and suppressions
without an expiry become permanent.

## Technical & Security Constraints

- **Stack**: Python 3.12; uv for dependencies with a committed lock file; FastAPI; SQLAlchemy;
  sqlglot; LiteLLM; Neo4j Community Edition; PostgreSQL (application data); Valkey (BSD
  licence); pytest; Langfuse (tracing and online evals); OpenTelemetry (trace propagation);
  Logto (identity: Logto Cloud for the SaaS edition; self-hosted Logto or the customer's own
  OIDC provider for the self-hosted edition).
- **Supported customer databases**: PostgreSQL, MySQL, SQL Server, Oracle, SQLite. Any feature
  that runs SQL against customer databases MUST be tested on all five. The application's own
  database is tested against PostgreSQL only.
- **Data handling**: sample values and result rows MUST NOT be sent to the LLM unless the tenant
  opts in (default off). Secrets live only in the secret store, never in code, committed files
  or images.
- **Containers**: images MUST be built from minimal base images, run as non-root, and pin base
  image versions.
- **Licences**: any software may be used if its source code is publicly available and it is free
  to use. This includes all OSI-approved open-source licences (including copyleft such as GPL,
  AGPL and LGPL) and source-available licences (such as Elastic License 2.0, SSPL and BSL).
  Closed-source or paid software requires an architecture decision record (see Cost).
  Development-only tools that are free of charge are exempt, even if closed-source, because they
  are not shipped.
- **Licence review before commercial use**: before any commercial use, sale or public launch of
  the SaaS edition, a licence review of all shipped components MUST be completed using the
  release SBOM, and the result recorded in an architecture decision record.
- **Cost**: everything runs in a local kind cluster with free components. Adopting any paid
  service requires an architecture decision record.
- **Editions**: the SaaS and self-hosted editions share one core; differences live only in
  adapters and configuration.

## Development Workflow & Quality Gates

- Every change MUST start from a feature folder under `specs/` with `spec.md`, `plan.md` and
  `tasks.md`.
- Every plan MUST include a Constitution Check against Principles I–IX; deviations MUST be
  justified in Complexity Tracking.
- Plans for features that touch customer data, permissions, authentication or LLM prompts MUST
  include a short STRIDE threat model.
- **Pre-commit (local)**: ruff lint and format; gitleaks secret scan.
- **Every pull request MUST pass**: ruff; Pyright with zero errors; import-linter; unit tests;
  integration tests on all five databases when the change touches SQL generation, validation,
  execution or dialect code; SAST (Semgrep and ruff security rules); dependency
  scan (pip-audit); secret scan (gitleaks); container image and Kubernetes manifest scan
  (Trivy).
- **Every merge to main MUST pass**: the full five-database integration suite; and, against the
  app running in kind: DAST (OWASP ZAP API scan)
  and API fuzzing from the OpenAPI schema (Schemathesis); LLM red-team tests for prompt
  injection and data exfiltration (promptfoo).
- **Gate applicability**: a gate that tests a capability applies from the feature that introduces
  that capability. The five-database integration suite (on pull requests and on main) applies
  from feature 003, which first connects to customer databases. The LLM red-team tests apply
  from feature 007, the first LLM use. Every other gate applies from feature 001.
- **Every release MUST** publish an SBOM.
- Changes to SQL validation, execution limits or permissions MUST add tests proving unsafe or
  unauthorised queries are rejected.
- A release MUST be blocked if execution accuracy drops by more than 2 percentage points or the
  false-answer rate rises, compared with the previous release.
- Every pull request MUST get an automated code review and security review before merge.
- Decisions affecting one feature are recorded in that feature's `research.md`. Decisions
  affecting several features, or adopting a paid service, are also recorded as ADRs in
  `docs/adr/`.

## Governance

- This constitution overrides other project practices. If they conflict, the constitution wins.
- Amendments are made by pull request. Each amendment MUST include a version bump and a short
  reason.
- Versioning follows semantic versioning:
  - **MAJOR**: a principle is removed or redefined in a backward-incompatible way.
  - **MINOR**: a principle or section is added, or guidance is materially expanded.
  - **PATCH**: clarifications, wording and typo fixes.
- Compliance is reviewed at every plan (Constitution Check) and every pull request review.
- Runtime development guidance (coding style, explanation and commenting expectations) lives in
  `CLAUDE.md`.

**Version**: 2.2.1 | **Ratified**: 2026-12-14 | **Last Amended**: 2026-12-16
