# Quickstart and Validation Guide: Foundation and DevSecOps Pipeline

This guide proves the feature works end to end. Each section maps to a user story and its
success criteria. Commands are for **Windows PowerShell** unless noted otherwise; they work the
same in bash.

## 0. Prerequisites

Docker Desktop (WSL2 backend, **running**), kind, kubectl, uv and git. Check them all at once:

```powershell
uv run tools/dev.py check-prereqs     # every line must say OK
```

## 1. US1: Run the app locally with one command (SC-001)

Start a timer when you begin cloning.

```powershell
git clone <repo-url>; cd text2sql-saas
uv run tools/dev.py up
```

**Expected**: the command ends by printing the health JSON below. Stop the timer: it must read
under **15 minutes**.

```powershell
curl.exe -i http://localhost:8000/health
```

Expect `200` and the body `{"status":"healthy","checks":{"database":{"status":"reachable"}}}`,
with an `X-Trace-Id` header.

**Database down (US1-3)**:

```powershell
kubectl --context kind-text2sql -n text2sql scale deployment/postgres --replicas=0
curl.exe -i http://localhost:8000/health
```

Expect `503`, `"status":"unhealthy"`, `"database":{"status":"unreachable"}`, and no host,
user or password anywhere in the body.

```powershell
kubectl --context kind-text2sql -n text2sql scale deployment/postgres --replicas=1
```

After the database starts, `/health` returns to `200` without restarting the API.

**Reset (US1-4)**: `uv run tools/dev.py reset` ends healthy again. Running
`uv run tools/dev.py up` a second time is safe and changes nothing.

## 2. US4: Traceability and safe logs (SC-005, SC-006)

```powershell
curl.exe -i -H "traceparent: 00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01" http://localhost:8000/health
```

Expect `X-Trace-Id: 4bf92f3577b34da6a3ce929d0e0e4736`.

```powershell
curl.exe -i -H "traceparent: not-a-valid-header" http://localhost:8000/health
```

Expect `200` with a **new** `X-Trace-Id`.

```powershell
kubectl --context kind-text2sql -n text2sql logs deployment/text2sql-api --tail=20
```

Expect every line to be JSON, the request's lines to carry the same `trace_id`, and a
`trace_header_rejected` warning that does not contain `not-a-valid-header`.

**Automated proof**: `uv run pytest tests/integration -k log_safety` plants a secret value and
checks that it never appears in logs across startup, a normal request, an error and a database
failure (FR-022).

## 3. US3: Pre-commit (SC-004)

```powershell
uv run pre-commit install
```

Try three commits, one at a time, each on a throw-away change. Each must be **refused**:

| Planted change | Expected hook failure |
|---|---|
| `import os` unused in a `.py` file | `ruff` |
| `x=1;y =2` badly formatted | `ruff-format` (the file is fixed; re-stage it) |
| a fake AWS-style key in a text file | `gitleaks` |

A clean change then commits successfully. Record the 3 out of 3 result in the acceptance notes.

## 4. US2: Pull-request gates (SC-002, SC-003, FR-014)

On a throw-away branch per row, push and open a pull request. Each must show the named check
**failing** and **Merge blocked**:

| Branch | Planted violation | Failing check |
|---|---|---|
| `demo/secret` | fake AWS-style access key in `docs/demo.txt` | `secret-scan` |
| `demo/vuln-dep` | a dependency pinned to a release with a published high-severity advisory (pick one from the PyPI advisory database at demo time) | `dependency-scan` |
| `demo/type-error` | `x: int = "a"` in `src/text2sql/core/` | `typecheck` |
| `demo/lint` | unused import in `src/` | `lint` |

Optional extras (also must fail): `import fastapi` in `core` (`import-boundaries`), remove
`runAsNonRoot` from `deploy/k8s` (`config-scan`), or add a register entry with a past date
(`suppressions`).

Optional fail-closed check: on a throw-away branch, point a gate at an unreachable
vulnerability database (for example pip-audit with `--index-url http://127.0.0.1:9/`). The gate
must **fail**, not pass silently (spec edge case: a tool or vulnerability database is
unreachable).

A clean pull request must show every check in `contracts/ci-gates.md` green, with merge allowed.
Close the demo pull requests without merging, record the 4 out of 4 result with links in the
acceptance notes, and delete the branches.

**Branch protection**: confirm the settings in `CONTRIBUTING.md` → "Branch protection" match
GitHub → Settings → Branches for `main`.

## 5. US5: Main and release (SC-007)

- Merge any clean pull request. In Actions → `main`, the `dast` and `api-fuzz` jobs run against
  the app in kind and pass; `zap.json` and the Schemathesis report are attached as artifacts.
- Create a GitHub release (for example tag `v0.1.0`). The `sbom` job attaches
  `text2sql-v0.1.0.cdx.json`. Open it and confirm it lists both Debian packages and Python
  packages such as `fastapi` and `psycopg`.

## 6. Local test commands (for development)

```powershell
uv run ruff check; uv run ruff format --check
uv run pyright
uv run lint-imports
uv run pytest tests/unit --allow-hosts=127.0.0.1,::1
uv run pytest tests/integration          # needs Docker Desktop running
uv run tools/suppressions.py check
```

## References

- Contracts: `contracts/health-api.openapi.yaml`, `contracts/tracing-headers.md`,
  `contracts/log-entry.schema.json`, `contracts/dev-cli.md`,
  `contracts/suppressions-register.md`, `contracts/ci-gates.md`
- Entities and rules: `data-model.md`
- Decisions: `research.md`
