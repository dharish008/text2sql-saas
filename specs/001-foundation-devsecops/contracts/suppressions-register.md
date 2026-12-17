# Contract: Suppression Register (`security/suppressions.toml`)

The single list of every accepted security or quality finding (Principle IX). It is validated by
`uv run tools/suppressions.py check` in the `suppressions` CI job.

## Format

```toml
# Every entry needs all five fields. Expiry is at most 90 days ahead.
[[suppression]]
id            = "GHSA-xxxx-xxxx-xxxx"
tool          = "pip-audit"          # gitleaks | trivy | pip-audit | semgrep | ruff | zap
justification = "Vulnerable code path (X) is not reachable: we never call Y. Upgrade blocked by Z."
owner         = "github-handle"
expires       = 2027-03-01           # TOML date, no quotes
```

The file may contain zero entries; that is the expected starting state.

## `check` fails (exit 1) when

1. any entry is missing a field, has an unknown `tool`, or has a `justification` shorter than
   20 characters;
2. `expires` is today or earlier (expired), or more than 90 days ahead;
3. two entries share the same `(tool, id)`;
4. the native ignore mechanisms and the register differ in either direction:
   - `.gitleaksignore` lines must be global fingerprints (`file:rule-id:line`) ↔ `tool = "gitleaks"` ids;
   - `.trivyignore.yaml` ids ↔ `tool = "trivy"` ids, and each `expired_at` must equal `expires`;
   - each `# nosemgrep: <rule-id>` in `src/`, `tests/` or `tools/` ↔ `tool = "semgrep"` ids (a bare `# nosemgrep` always fails);
   - each `S`-rule code in a `# noqa:` comment ↔ `tool = "ruff"` ids;
   - `.zap/rules.tsv` `IGNORE` plugin ids ↔ `tool = "zap"` ids;
5. the gitleaks hook `rev` in `.pre-commit-config.yaml` and the gitleaks image in
   `ci/tool-images.Dockerfile` have different **major** versions (R12). Ruff needs no check,
   because pre-commit runs the ruff from `uv.lock`.

Each failure prints the entry or file location and the rule broken. It never prints a secret value;
gitleaks fingerprints contain only path, rule and line.

## Other subcommand

`uv run tools/suppressions.py pip-audit-args` prints `--ignore-vuln <id>` for each non-expired
`pip-audit` entry. CI passes this output to pip-audit, so the register is the only place
pip-audit ignores are written.
