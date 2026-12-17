# PIN LIST: this file is never built (research R9, R17).
#
# Each line declares one container tool that CI runs, pinned by version tag AND
# digest. It is written as a Dockerfile only so that Dependabot's `docker`
# ecosystem can read it and open update pull requests.
#
# Workflows never write these references themselves; they ask for one by name:
#     docker run "$(uv run tools/ci_gates.py image trivy)" ...
# A FROM line without a digest is rejected by that command (fail closed).
#
# gitleaks: keep the same MAJOR version as the gitleaks hook in
# .pre-commit-config.yaml (research R12; checked by tools/suppressions.py).

FROM ghcr.io/gitleaks/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f AS gitleaks
FROM ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36 AS trivy
# Semgrep: run from its own image, not the uv `ci` group, because it pins its
# dependencies tightly and they clashed with the app's in one uv.lock (research R9).
FROM semgrep/semgrep:1.189.0@sha256:2408c330d17e5454690bb878ecbe48161ca20dca131c763128f0dc4b01e27d40 AS semgrep
# ZAP: a version tag, never the floating `stable` tag (research R14).
FROM ghcr.io/zaproxy/zaproxy:2.17.1@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c AS zap
