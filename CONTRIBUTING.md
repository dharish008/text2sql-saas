# Contributing to text2sql

Every change reaches `main` through a pull request, and every pull request must pass the gates
below. The rules come from the project constitution (`.specify/memory/constitution.md`).

## Gates

Each name is the **exact** GitHub job name in `.github/workflows/pr.yml`, and a required status
check on `main`. The full contract is in `specs/001-foundation-devsecops/contracts/ci-gates.md`.

| Check | What it runs | Fails on |
|---|---|---|
| `lint` | `ruff check` (including the `S` security rules) and `ruff format --check` | any finding or unformatted file |
| `typecheck` | `pyright` (strict on `src/`, standard on `tests/` and `tools/`) | any error |
| `import-boundaries` | `lint-imports` (the layer contracts in `pyproject.toml`) | any broken contract, e.g. `import fastapi` in `core` |
| `unit-tests` | `pytest tests/unit`, with every host blocked except this machine | any failure, or any real network call |
| `integration-tests` | `pytest tests/integration` against a real PostgreSQL container | any failure |
| `sast` | Semgrep, `p/python` and `p/owasp-top-ten` rules | any ERROR (high) finding |
| `dependency-scan` | pip-audit over every locked package, all groups | any vulnerability not in the register |
| `secret-scan` | gitleaks over the pull request's commits | any secret not in `.gitleaksignore` |
| `image-scan` | builds the app image; Trivy image scan | any fixable HIGH or CRITICAL CVE |
| `config-scan` | Trivy config scan of `deploy/` and `Dockerfile` | any HIGH or CRITICAL misconfiguration |
| `suppressions` | `uv run tools/suppressions.py check` | an incomplete or expired entry, or a register out of step with a tool's ignore list |

Every job fails closed: there are no `paths` filters and no `continue-on-error`, and a tool that
cannot reach its rules or vulnerability database fails its job. Run most gates locally before
pushing:

```sh
uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run lint-imports
uv run pytest tests/unit -m unit --allow-hosts=127.0.0.1,::1
uv run pytest tests/integration -m integration      # needs Docker running
uv run tools/suppressions.py check
```

## Pre-commit

Install the hooks once per clone:

```sh
uv run pre-commit install
```

From then on, every `git commit` runs these checks on the staged files and refuses the commit
if one fails:

| Hook | Blocks the commit when |
|---|---|
| `ruff` | any lint finding (the same rules as the `lint` gate) |
| `ruff-format` | a file is not formatted. The hook **rewrites** the file: review it, `git add` it again and re-commit |
| `gitleaks` | a secret is in the staged changes and not in `.gitleaksignore` |

The hooks use the same tools and configuration as CI. ruff comes from `uv.lock` and
`pyproject.toml`; gitleaks reads the same `.gitleaks.toml` and `.gitleaksignore`, and its major
version must match the CI pin (`tools/suppressions.py check`, rule 5).

Pre-commit is an early warning, not the gate. `git commit --no-verify` skips the hooks, but
**it does not skip CI**: the same checks run again as required pull-request gates, and the
pull request cannot merge until they pass. Run all hooks on every file with
`uv run pre-commit run --all-files`.

## Branch protection

Settings for `main` (GitHub → Settings → Branches, or an equivalent ruleset). They are what
turn "a failing gate blocks the merge" into something GitHub enforces.

- **Require a pull request before merging**, with **0 required approvals**. A solo maintainer
  cannot approve their own pull request; automated review (CodeRabbit) covers review.
- **Require status checks to pass before merging**, with all 11 checks above selected by name:
  `lint`, `typecheck`, `import-boundaries`, `unit-tests`, `integration-tests`, `sast`,
  `dependency-scan`, `secret-scan`, `image-scan`, `config-scan`, `suppressions`.
- **Require branches to be up to date before merging.**
- **Require conversation resolution before merging**, so open review comments block the merge.
- **Do not allow bypassing the above settings**, including for administrators.
- **Block force pushes** and **block deletions**.

Renaming a job in `pr.yml` means updating the required checks in the same pull request.

## Suppressing a finding

Fix the finding if you can. If it is a false positive or genuinely not exploitable here, it can
be suppressed, but only like this (constitution Principle IX):

1. **Add an entry to `security/suppressions.toml`** with all five fields:

   ```toml
   [[suppression]]
   id            = "GHSA-xxxx-xxxx-xxxx"   # the finding's id, in the tool's own format
   tool          = "pip-audit"             # gitleaks | trivy | pip-audit | semgrep | ruff | zap
   justification = "Why it is not exploitable here (at least 20 characters)."
   owner         = "github-handle"
   expires       = 2027-03-01              # TOML date, no quotes; at most 90 days ahead
   ```

2. **Add the matching native ignore**, so the tool itself stops reporting it:

   | Tool | Where | Format |
   |---|---|---|
   | pip-audit | nowhere else | CI passes `--ignore-vuln` for each active register entry |
   | gitleaks | `.gitleaksignore` | a **global** fingerprint `file:rule-id:line` (never the commit-scoped form) |
   | Trivy | `.trivyignore.yaml` | `- id: <id>` with `expired_at:` equal to the register's `expires` |
   | Semgrep | the code line | `# nosemgrep: <rule-id>` (a bare `# nosemgrep` always fails) |
   | ruff (`S` rules) | the code line | `# noqa: S###` with a short reason |
   | ZAP | `.zap/rules.tsv` | `<plugin id><TAB>IGNORE<TAB>(name)` |

3. **Run `uv run tools/suppressions.py check`**. It fails if the two disagree in either
   direction, so an ignore without an entry, or an entry without an ignore, is caught.

When an entry expires, CI fails until it is renewed with a fresh justification or the finding
is fixed and the entry removed. Standing lint configuration (such as allowing `assert` in
`tests/` in `pyproject.toml`) is policy, not a suppression, and does not go in the register.

## Pins and Dependabot

Every tool, image and action is pinned to an exact version (images also by digest, actions by
full commit SHA), and **versions are written only in files Dependabot reads**:

| Pin | Lives in |
|---|---|
| Python packages, including CI tools (Semgrep, pip-audit, Schemathesis) and ruff | `pyproject.toml` and `uv.lock` |
| Container tools (gitleaks, Trivy, ZAP) | `ci/tool-images.Dockerfile`, read with `uv run tools/ci_gates.py image <name>` |
| App image base and `uv` | `Dockerfile` |
| PostgreSQL (cluster and integration tests) | `deploy/k8s/postgres-deployment.yaml` |
| GitHub Actions | `uses: owner/action@<sha> # vX.Y.Z` in `.github/workflows/` |

Rules:

- No version or digest may be written anywhere else, for example inside a workflow `run:` line.
- A new tool gets its pin in one of these files **in the same pull request** that adds it.
- Dependabot opens one grouped pull request per ecosystem per week for minor and patch updates,
  and a separate pull request for each major update. They pass the same gates as any other pull
  request and are never auto-merged.

## Demonstrating the gates

To show that the gates really block (FR-014; `specs/001-foundation-devsecops/quickstart.md`
section 4), push one throw-away branch per row, open a pull request for each, and confirm that
the named check **fails** and GitHub shows **Merge blocked**:

| Branch | Planted violation | Failing check |
|---|---|---|
| `demo/secret` | a fake AWS-style access key in `docs/demo.txt` | `secret-scan` |
| `demo/vuln-dep` | a dependency pinned to a release with a published high-severity advisory | `dependency-scan` |
| `demo/type-error` | `x: int = "a"` in `src/text2sql/core/` | `typecheck` |
| `demo/lint` | an unused import in `src/` | `lint` |

Optional extras that must also fail: `import fastapi` in `core` (`import-boundaries`), removing
`runAsNonRoot` from `deploy/k8s` (`config-scan`), or a register entry with a past date
(`suppressions`). Optional fail-closed check: point pip-audit at an unreachable index (for
example `--index-url http://127.0.0.1:9/`); the gate must fail, not pass.

Then open a clean pull request and confirm every check is green and merging is allowed. Record
the results and links in `specs/001-foundation-devsecops/acceptance-notes.md`, close the demo
pull requests without merging, and delete their branches.
