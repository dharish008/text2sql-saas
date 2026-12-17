# Acceptance Notes: 001-foundation-devsecops

Results of the manual and measured checks. Each entry records what was run, what was
seen, and anything still open.

## US1: Run the app locally with one command (T023, quickstart.md section 1)

**Date**: 2026-12-17 · **Machine**: Windows 11, Docker Desktop 29.7.2 (WSL2), kind v0.33.0,
uv 0.13.15 · **Commit**: part B of US1

| Check | Result |
|---|---|
| `uv run tools/dev.py check-prereqs` | all `OK`, Docker running |
| `up` from no cluster to healthy | **71 s**, then `200 {"status":"healthy","checks":{"database":{"status":"reachable"}}}` |
| `curl -i /health` | `200`, healthy body |
| Postgres scaled to 0 | `503 {"status":"unhealthy","checks":{"database":{"status":"unreachable"}}}`: no host, user, port or password in the body (FR-005) |
| `/health/live` while the database is down | `200 {"status":"alive"}` |
| Postgres scaled back to 1 | `/health` back to `200` **without restarting the API** (API pod restarts: 0) |
| `up` a second time | safe: reuses the cluster, ends healthy, does not restart the API (after the provenance fix below) |
| `status` | cluster, both pods `Running`, `/health` 200, exit code 0 |
| `reset` | deletes and recreates the cluster, ends healthy in **72 s** |

**SC-001 (clone to healthy in under 15 minutes)**: provisionally met. The measured 71 s
started from no cluster, but the Python, uv and Postgres base images were already in the
local Docker cache, and this was not a fresh clone (the repository has no remote yet).
The first run on a new machine also downloads those images (a few hundred MB). **Still to
do**: time a real fresh clone once the repository is on GitHub (US2), and record it here.

**Not yet checkable**: quickstart.md expects an `X-Trace-Id` header on `/health`. That
header arrives with US4 (T043–T047).

**Found and fixed during this check**: every `docker build` produced a new image ID even
when nothing changed, because Docker Desktop attaches a timestamped provenance record to
each build. `up` therefore restarted the API every time. `tools/dev.py` now builds with
`--provenance=false`, covered by `test_build_is_repeatable_so_a_second_up_changes_nothing`.

## US3: Catch problems before committing (T041, quickstart.md section 3)

**Date**: 2026-12-17 · Run in a throw-away git worktree with the hooks installed
(`uv run pre-commit install`), so no demo commit reached the feature branch.

| Planted change | Hook that failed | Result |
|---|---|---|
| `import os` unused in a `.py` file | `ruff (lint)` | **refused** |
| `x=1;y =2` | `ruff (format)` (file rewritten; `ruff (lint)` also failed: two statements on one line) | **refused** |
| a fake AWS-style access key (`AKIA` + 16 random characters, generated at run time) in a text file | `Detect hardcoded secrets` (gitleaks, "leaks found: 1") | **refused** |
| `print("hello")` | all three passed | **committed** |

**SC-004**: 3 out of 3 planted commits refused; the clean commit succeeded.
`uv run pre-commit run --all-files` also passes on the whole repository.
