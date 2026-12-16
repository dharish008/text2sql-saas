# Data Model: Foundation and DevSecOps Pipeline

**Feature**: `001-foundation-devsecops` | **Date**: 2026-12-15

This feature stores **no application data**. It creates no database tables; the health probe
only runs `SELECT 1`. The "entities" below are in-memory values, configuration files and
records that the code and pipeline pass around. Field types are given in Python terms.

---

## Settings (`text2sql.config.settings.Settings`)

Loaded once at startup from environment variables with the prefix `TEXT2SQL_`.

| Field | Type | Env var | Default | Rules |
|---|---|---|---|---|
| `db_host` | `str` | `TEXT2SQL_DB_HOST` | `postgres` | required, non-empty |
| `db_port` | `int` | `TEXT2SQL_DB_PORT` | `5432` | 1–65535 |
| `db_name` | `str` | `TEXT2SQL_DB_NAME` | `text2sql` | non-empty |
| `db_user` | `str` | `TEXT2SQL_DB_USER` | `text2sql` | non-empty |
| `db_password` | `SecretStr` | `TEXT2SQL_DB_PASSWORD` | *(none)* | **required**; it always prints as `**********` |
| `db_probe_timeout_seconds` | `int` | `TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS` | `2` | whole number from 2 to 10 (libpq's `connect_timeout` counts whole seconds and its minimum is 2) |
| `log_level` | `str` | `TEXT2SQL_LOG_LEVEL` | `INFO` | one of DEBUG/INFO/WARNING/ERROR |

- If a required value is missing, startup fails with an error that names the **variable**, never
  its value.
- At startup, every `SecretStr` value is registered with the log redactor (see Log entry below).

## DependencyStatus (core, enum)

`reachable` | `unreachable`

## DependencyCheck (core, frozen dataclass)

| Field | Type | Notes |
|---|---|---|
| `name` | `str` | e.g. `"database"` |
| `status` | `DependencyStatus` | |

- No error text or connection detail is ever stored here, which is how FR-005 is met by design.
  The adapter logs the failure reason through the redacting logger, and the caller only ever
  sees `unreachable`.

## DependencyProbe (core, `typing.Protocol`)

```text
name: str
check() -> DependencyStatus     # MUST NOT raise; any error or timeout → unreachable (fail closed)
```

Implemented by `adapters.postgres_probe.PostgresProbe`, which runs `SELECT 1` through a
SQLAlchemy engine (`postgresql+psycopg`). The engine has `pool_pre_ping`, and passes
`db_probe_timeout_seconds` unchanged as libpq's `connect_timeout` (research R1).

## HealthReport (core, frozen dataclass)

| Field | Type | Rules |
|---|---|---|
| `status` | `"healthy"` \| `"unhealthy"` | `healthy` **only if every** check is `reachable`; otherwise `unhealthy` |
| `checks` | `dict[str, DependencyCheck]` | in this feature, exactly one key: `database` |

**State rule**: the overall status is derived from the checks, never set by hand. A `HealthReport`
with no checks counts as `unhealthy`; fail closed means "nothing checked" is not "healthy".
HTTP mapping: `healthy` → 200 and `unhealthy` → 503 (see `contracts/health-api.openapi.yaml`).

## TraceContext (per request, held in contextvars)

| Field | Type | Rules |
|---|---|---|
| `trace_id` | `str` | 32 lowercase hex characters, not all zeros |
| `span_id` | `str` | 16 lowercase hex characters, not all zeros |
| `source` | `"incoming"` \| `"generated"` | `incoming` only if the `traceparent` header passed validation |

**Lifecycle**: created when a request starts, bound to the structlog contextvars, returned in the
response headers, and cleared when the request ends. Validation rules are in
`contracts/tracing-headers.md`.

## LogEntry (JSON line on stdout)

Defined in `contracts/log-entry.schema.json`. Required keys: `timestamp`, `level`, `event`,
`logger` and `process`. `trace_id` and `span_id` are required on every entry written during a
request. Redaction rules, which are applied last, before writing:

1. The value of any key matching a sensitive pattern is replaced with `"[REDACTED]"`, recursively.
2. Every registered secret value found inside any string is replaced with `"[REDACTED]"`.
3. URL credentials (`scheme://user:pass@`) are masked.

## SuppressionRecord (`security/suppressions.toml`, `[[suppression]]` tables)

| Field | Type | Rules |
|---|---|---|
| `id` | `str` | finding identifier in the tool's own format (CVE/GHSA id, Trivy check id, gitleaks fingerprint, Semgrep rule id, ruff code, ZAP plugin id) |
| `tool` | `str` | one of `gitleaks`, `trivy`, `pip-audit`, `semgrep`, `ruff`, `zap` |
| `justification` | `str` | non-empty; at least 20 characters, so placeholder text such as `"n/a"` is rejected |
| `owner` | `str` | non-empty (GitHub handle) |
| `expires` | `date` (TOML date) | later than today **and** no more than 90 days from today |

- `(tool, id)` must be unique.
- **Lifecycle**: active → expired (when `expires` ≤ today, CI fails until the entry is renewed
  with a new justification or the finding is fixed and the entry removed).
- Cross-checks against native ignore files are described in research R11.
- The full contract is in `contracts/suppressions-register.md`.

## Gate (documentation and CI, not code)

| Field | Values |
|---|---|
| `name` | GitHub job name, which is also the required status check name |
| `trigger` | `pre-commit` \| `pull-request` \| `main` \| `release` |
| `blocks` | `true` for every gate in this feature |

The full list is in `contracts/ci-gates.md`.

## SBOM (release asset)

One CycloneDX JSON file per release, `text2sql-<tag>.cdx.json`, generated from the release image.
It covers operating-system packages and the Python packages installed in the image.
