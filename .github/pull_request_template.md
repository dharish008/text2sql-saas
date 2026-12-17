## Summary

<!-- What does this change do, and why? Link the spec or task (e.g. T030). -->

## Constitution checklist

<!-- Tick each item, or write "n/a: <reason>" next to it. -->

- [ ] **I. Layered read-only data access**: customer databases are only ever read; no new write path; read-only still enforced in independent layers.
- [ ] **II. Untrusted input, fail closed**: new input is validated; on any doubt or error the code refuses.
- [ ] **III. Least privilege**: no new permission, token scope or container privilege beyond what is needed.
- [ ] **IV. SOLID at the seams**: `core` imports only the standard library; `lint-imports` passes.
- [ ] **V. Simplicity**: the simplest design that works; no unused abstraction.
- [ ] **VI. Test first**: tests were written first and seen failing; SQL behaviour has integration tests.
- [ ] **VII. Observable by default**: requests carry a trace ID; logs are structured; no secret, credential or result row in any log or trace.
- [ ] **VIII. Measured AI quality**: any LLM change is covered by the eval suite (from feature 007).
- [ ] **IX. Security in the pipeline**: every gate is green; any suppression is in `security/suppressions.toml` with justification, owner and expiry; any new pin is in a file Dependabot reads.

## Review (required: one of the two)

- [ ] The CodeRabbit review is addressed and all its conversations are resolved, **or**
- [ ] CodeRabbit was unavailable, and the output of local `/code-review` and `/security-review` runs is pasted below.

<details>
<summary>Local review output (only if CodeRabbit was unavailable)</summary>

```text
```

</details>
