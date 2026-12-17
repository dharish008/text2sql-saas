"""Tests for tools/suppressions.py (contracts/suppressions-register.md rules 1-4,
data-model.md SuppressionRecord).

Each test builds a tiny repository in a temporary folder: the register, the
native ignore files, and source files with inline comments.
"""

from datetime import date, timedelta
from pathlib import Path

import pytest

from tools import suppressions

pytestmark = pytest.mark.unit

TODAY = date.today()
SOON = TODAY + timedelta(days=30)
JUSTIFICATION = "Only reachable from a developer tool, never from the app."


def entry(
    *,
    id: str = "S603",  # named like the register field, although it shadows id()
    tool: str = "ruff",
    justification: str = JUSTIFICATION,
    owner: str = "maintainer",
    expires: date | str = SOON,
    omit: str = "",
) -> str:
    """One [[suppression]] table as TOML text; `omit` drops one field."""
    expires_text = expires.isoformat() if isinstance(expires, date) else f'"{expires}"'
    fields = {
        "id": f'"{id}"',
        "tool": f'"{tool}"',
        "justification": f'"{justification}"',
        "owner": f'"{owner}"',
        "expires": expires_text,
    }
    lines = [f"{key} = {value}" for key, value in fields.items() if key != omit]
    return "[[suppression]]\n" + "\n".join(lines) + "\n"


def make_repo(tmp_path: Path, register: str = "", **files: str) -> Path:
    """Write the register and any other files (keys use / for folders)."""
    (tmp_path / "security").mkdir(parents=True)
    (tmp_path / "security" / "suppressions.toml").write_text(register, encoding="utf-8")
    for name, text in files.items():
        path = tmp_path / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def check(root: Path) -> int:
    return suppressions.main(["check", "--root", str(root)])


def uses_noqa(code: str) -> dict[str, str]:
    """A tools/ file whose real comment suppresses one ruff code."""
    return {"tools__script.py": f"x = 1  # noqa: {code} - reason\n"}


# --- starting state -------------------------------------------------------------


def test_empty_register_and_empty_ignore_files_pass(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path, **{".gitleaksignore": "", ".trivyignore.yaml": "", ".zap__rules.tsv": ""}
    )
    assert check(root) == 0


def test_missing_register_fails(tmp_path: Path) -> None:
    # A gate must never pass because its input is missing (fail closed).
    assert check(tmp_path) == 1


def test_valid_entry_with_matching_comment_passes(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(), **uses_noqa("S603"))) == 0


# --- rule 1: fields -------------------------------------------------------------


@pytest.mark.parametrize("field", ["id", "tool", "justification", "owner", "expires"])
def test_missing_field_fails(
    tmp_path: Path, field: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check(make_repo(tmp_path, entry(omit=field), **uses_noqa("S603"))) == 1
    assert field in capsys.readouterr().out


def test_unknown_tool_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(tool="eslint"))) == 1


def test_short_justification_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(justification="n/a"), **uses_noqa("S603"))) == 1


def test_empty_owner_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(owner=""), **uses_noqa("S603"))) == 1


# --- rule 2: expiry -------------------------------------------------------------


@pytest.mark.parametrize(
    "expires",
    [TODAY, TODAY - timedelta(days=1), TODAY + timedelta(days=91)],
    ids=["today", "yesterday", "more-than-90-days"],
)
def test_bad_expiry_fails(tmp_path: Path, expires: date) -> None:
    assert check(make_repo(tmp_path, entry(expires=expires), **uses_noqa("S603"))) == 1


def test_expiry_exactly_90_days_ahead_passes(tmp_path: Path) -> None:
    later = TODAY + timedelta(days=90)
    assert check(make_repo(tmp_path, entry(expires=later), **uses_noqa("S603"))) == 0


def test_expiry_written_as_text_fails(tmp_path: Path) -> None:
    # "2027-01-01" in quotes is a string, not a TOML date.
    assert check(make_repo(tmp_path, entry(expires=SOON.isoformat()), **uses_noqa("S603"))) == 1


# --- rule 3: uniqueness ---------------------------------------------------------


def test_duplicate_tool_and_id_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry() + entry(), **uses_noqa("S603"))) == 1


# --- rule 4: cross-checks with native ignore mechanisms ---------------------------

FINGERPRINT = "deploy/app.yaml:generic-api-key:12"


def test_gitleaks_matching_global_fingerprint_passes(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        entry(id=FINGERPRINT, tool="gitleaks"),
        **{".gitleaksignore": f"# comment\n{FINGERPRINT}\n"},
    )
    assert check(root) == 0


def test_gitleaks_line_without_register_entry_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, **{".gitleaksignore": f"{FINGERPRINT}\n"})) == 1


def test_gitleaks_register_entry_without_line_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(id=FINGERPRINT, tool="gitleaks"))) == 1


def test_gitleaks_commit_scoped_fingerprint_fails(tmp_path: Path) -> None:
    # commit:file:rule:line changes when a pull request is squash-merged (R11).
    scoped = f"0123456789abcdef0123456789abcdef01234567:{FINGERPRINT}"
    root = make_repo(
        tmp_path, entry(id=scoped, tool="gitleaks"), **{".gitleaksignore": f"{scoped}\n"}
    )
    assert check(root) == 1


def trivy_file(check_id: str, expired_at: date) -> str:
    return (
        "misconfigurations:\n"
        f"  - id: {check_id}\n"
        f"    expired_at: {expired_at.isoformat()}\n"
        "    statement: accepted for local dev only\n"
    )


def test_trivy_matching_id_and_expiry_passes(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        entry(id="AVD-KSV-0014", tool="trivy"),
        **{".trivyignore.yaml": trivy_file("AVD-KSV-0014", SOON)},
    )
    assert check(root) == 0


def test_trivy_expired_at_different_from_expires_fails(tmp_path: Path) -> None:
    root = make_repo(
        tmp_path,
        entry(id="AVD-KSV-0014", tool="trivy"),
        **{".trivyignore.yaml": trivy_file("AVD-KSV-0014", SOON + timedelta(days=1))},
    )
    assert check(root) == 1


def test_trivy_ignore_without_register_entry_fails(tmp_path: Path) -> None:
    root = make_repo(tmp_path, **{".trivyignore.yaml": trivy_file("AVD-KSV-0014", SOON)})
    assert check(root) == 1


def test_trivy_register_entry_without_ignore_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(id="AVD-KSV-0014", tool="trivy"))) == 1


def test_bare_nosemgrep_fails(tmp_path: Path) -> None:
    root = make_repo(tmp_path, **{"src__app.py": "run(cmd)  # nosemgrep\n"})
    assert check(root) == 1


def test_nosemgrep_with_registered_rule_passes(tmp_path: Path) -> None:
    rule = "python.lang.security.audit.subprocess-shell-true"
    root = make_repo(
        tmp_path,
        entry(id=rule, tool="semgrep"),
        **{"src__app.py": f"run(cmd)  # nosemgrep: {rule}\n"},
    )
    assert check(root) == 0


def test_nosemgrep_with_unregistered_rule_fails(tmp_path: Path) -> None:
    root = make_repo(tmp_path, **{"src__app.py": "run(cmd)  # nosemgrep: some.rule\n"})
    assert check(root) == 1


def test_noqa_security_code_without_register_entry_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, **uses_noqa("S310"))) == 1


def test_ruff_register_entry_without_noqa_fails(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path, entry(id="S310"))) == 1


def test_non_security_noqa_codes_are_ignored(tmp_path: Path) -> None:
    # Only S (security) codes are findings that need the register.
    assert check(make_repo(tmp_path, **uses_noqa("E501"))) == 0


def test_comment_text_inside_a_string_is_not_a_comment(tmp_path: Path) -> None:
    # Only real comments count; this file itself is full of such strings.
    root = make_repo(tmp_path, **{"tests__test_x.py": 'TEXT = "x = 1  # noqa: S603"\n'})
    assert check(root) == 0


def test_zap_ignore_line_must_match_register(tmp_path: Path) -> None:
    rules = "10020\tIGNORE\t(Missing Anti-clickjacking Header)\n"
    assert check(make_repo(tmp_path, **{".zap__rules.tsv": rules})) == 1
    assert check(make_repo(tmp_path / "b", entry(id="10020", tool="zap"))) == 1


def test_zap_matching_ignore_passes(tmp_path: Path) -> None:
    rules = "10020\tIGNORE\t(Missing Anti-clickjacking Header)\n10021\tWARN\t(other)\n"
    root = make_repo(tmp_path, entry(id="10020", tool="zap"), **{".zap__rules.tsv": rules})
    assert check(root) == 0


# --- pip-audit-args -------------------------------------------------------------


def test_pip_audit_args_lists_only_active_pip_audit_entries(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    register = (
        entry(id="GHSA-aaaa-bbbb-cccc", tool="pip-audit")
        + entry(id="GHSA-dddd-eeee-ffff", tool="pip-audit", expires=TODAY - timedelta(days=1))
        + entry(id="S603")
    )
    root = make_repo(tmp_path, register)

    assert suppressions.main(["pip-audit-args", "--root", str(root)]) == 0
    assert capsys.readouterr().out.split() == ["--ignore-vuln", "GHSA-aaaa-bbbb-cccc"]


# --- rule 5: gitleaks major version, pre-commit vs CI (research R12) ---------------

DIGEST = "sha256:" + "b" * 64


def gitleaks_versions(hook_rev: str, ci_tag: str) -> dict[str, str]:
    """A pre-commit config and a CI pin list naming the given gitleaks versions."""
    return {
        ".pre-commit-config.yaml": (
            "repos:\n"
            "  - repo: local\n"
            "    hooks:\n"
            "      - id: ruff\n"
            "  - repo: https://github.com/gitleaks/gitleaks\n"
            f"    rev: {hook_rev}\n"
            "    hooks:\n"
            "      - id: gitleaks\n"
        ),
        "ci__tool-images.Dockerfile": (
            f"FROM ghcr.io/gitleaks/gitleaks:{ci_tag}@{DIGEST} AS gitleaks\n"
            f"FROM ghcr.io/aquasecurity/trivy:9.1.0@{DIGEST} AS trivy\n"
        ),
    }


def test_gitleaks_same_major_with_different_minor_passes(tmp_path: Path) -> None:
    # Dependabot updates the two pins in separate weekly pull requests.
    assert check(make_repo(tmp_path, **gitleaks_versions("v8.30.1", "v8.28.0"))) == 0


def test_gitleaks_different_major_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert check(make_repo(tmp_path, **gitleaks_versions("v9.0.0", "v8.30.1"))) == 1
    assert "rule 5" in capsys.readouterr().out


def test_no_pre_commit_config_skips_rule_5(tmp_path: Path) -> None:
    assert check(make_repo(tmp_path)) == 0


def test_pre_commit_config_without_gitleaks_hook_fails(tmp_path: Path) -> None:
    # Fail closed: a missing hook must not look like "versions agree".
    files = gitleaks_versions("v8.30.1", "v8.30.1")
    files[".pre-commit-config.yaml"] = "repos:\n  - repo: local\n    hooks: []\n"
    assert check(make_repo(tmp_path, **files)) == 1


def test_pin_list_without_gitleaks_fails(tmp_path: Path) -> None:
    files = gitleaks_versions("v8.30.1", "v8.30.1")
    files["ci__tool-images.Dockerfile"] = f"FROM ghcr.io/x/trivy:1.0.0@{DIGEST} AS trivy\n"
    assert check(make_repo(tmp_path, **files)) == 1
