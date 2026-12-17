# Contract: Developer Command (`tools/dev.py`)

Invocation: `uv run tools/dev.py <command> [options]`. The same command works in Windows
PowerShell and in Linux bash (CI). The script uses only the Python standard library.

| Command | Does | Exit code |
|---|---|---|
| `check-prereqs` | Checks that `docker`, `kind`, `kubectl`, `uv` and `git` are on `PATH`, and that `docker info` succeeds (Docker Desktop running). Prints one line per item: `OK` or `MISSING: <name> — install: <url>`. Also reads `kind version` and prints `WARNING: kind <found> is older than <MIN_KIND_VERSION>; upgrade: <url>` when it is older than the documented minimum (`MIN_KIND_VERSION` in `tools/dev.py`, also listed in `CONTRIBUTING.md`). The warning does not change the exit code. | 0 if all are OK (warnings allowed), else 1 |
| `up` | Runs `check-prereqs` (stops on failure), then: creates kind cluster `text2sql` from `deploy/kind-config.yaml` with kind's default node image for the installed kind version (no `--image` flag), if missing (otherwise reuses it) → builds image `text2sql:dev` → `kind load docker-image` → creates Secret `text2sql-db` if missing (random password, passed on stdin, never written to disk or printed) → `kubectl apply -k deploy/k8s` → waits for rollout → polls `http://localhost:8000/health` until it returns 200 or 5 minutes pass. It finishes by printing the health JSON and the URL. | 0 if healthy; 1 with a message naming the failed step otherwise |
| `status` | Prints the cluster's existence, pod states and the `/health` response. | 0 if healthy, 1 otherwise |
| `down` | Deletes the kind cluster `text2sql`. It succeeds if the cluster is already absent. | 0 |
| `reset` | `down` then `up`. | same as `up` |

**Rules**

- Every external call is `subprocess.run([...], check=...)` with a list of arguments, never
  `shell=True`.
- `up` run twice in a row is safe (idempotent). A half-created cluster from an interrupted run is
  detected (its node is not Ready) and the message says to run `reset`.
- The script never prints or logs the database password or the Secret's contents.
