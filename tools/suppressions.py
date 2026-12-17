"""The suppression register checker (Principle IX, contracts/suppressions-register.md).

    uv run tools/suppressions.py check            validate the register (rules 1-5)
    uv run tools/suppressions.py pip-audit-args   print --ignore-vuln flags for pip-audit

Standard library only. Every failure names the file or entry and the rule broken;
no secret value is ever printed (gitleaks fingerprints hold only path, rule, line).
"""

import argparse
import io
import re
import sys
import tokenize
import tomllib
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REGISTER = "security/suppressions.toml"  # a string, so messages read the same on every OS
TOOLS = ("gitleaks", "trivy", "pip-audit", "semgrep", "ruff", "zap")
FIELDS = ("id", "tool", "justification", "owner", "expires")
MIN_JUSTIFICATION = 20
MAX_DAYS = 90
SCANNED_FOLDERS = ("src", "tests", "tools")  # where inline comments are looked for

# Global gitleaks fingerprint: file:rule-id:line (a commit-scoped one has 4 parts).
GITLEAKS_GLOBAL = re.compile(r"^[^:]+:[^:]+:\d+$")
NOSEMGREP = re.compile(r"#\s*nosemgrep\b(?::\s*(?P<rules>[\w.\-]+(?:\s*,\s*[\w.\-]+)*))?")
NOQA = re.compile(r"#\s*noqa:\s*(?P<codes>[A-Z]+\d+(?:\s*,\s*[A-Z]+\d+)*)")

# Rule 5: where the two gitleaks versions are written.
PRE_COMMIT = ".pre-commit-config.yaml"
PIN_LIST = "ci/tool-images.Dockerfile"
GITLEAKS_REPO = re.compile(r"repo:\s*https://github\.com/gitleaks/gitleaks\b")
REV = re.compile(r"^\s*rev:\s*['\"]?v?(?P<major>\d+)\.")
GITLEAKS_PIN = re.compile(r"^FROM\s+\S*/gitleaks:v?(?P<major>\d+)\.\S*\s+AS\s+gitleaks\s*$")


@dataclass(frozen=True)
class Entry:
    """One valid register entry (data-model.md SuppressionRecord)."""

    id: str
    tool: str
    expires: date


class Problems(list[str]):
    """Collects every problem, so one run reports them all."""


# --- reading the register -------------------------------------------------------


def load_register(root: Path, problems: Problems) -> list[dict[str, Any]]:
    path = root / REGISTER
    if not path.is_file():
        # Fail closed: a missing register must not look like "nothing suppressed".
        problems.append(f"{REGISTER}: file not found")
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as error:
        problems.append(f"{REGISTER}: not valid TOML ({error})")
        return []
    entries = data.get("suppression", [])
    if not isinstance(entries, list):
        problems.append(f"{REGISTER}: [[suppression]] must be a list of tables")
        return []
    return [item for item in entries if isinstance(item, dict)]  # pyright: ignore[reportUnknownVariableType]


def validate(raw: list[dict[str, Any]], today: date, problems: Problems) -> list[Entry]:
    """Rules 1-3. Returns the entries that are well-formed (even if expired)."""
    entries: list[Entry] = []
    seen: set[tuple[str, str]] = set()
    for number, item in enumerate(raw, start=1):
        where = f"{REGISTER} entry {number} (id {item.get('id', '?')!r})"
        missing = [name for name in FIELDS if name not in item]
        if missing:
            problems.append(f"{where}: missing field(s): {', '.join(missing)} (rule 1)")
            continue
        if item["tool"] not in TOOLS:
            problems.append(f"{where}: unknown tool {item['tool']!r}; use one of {TOOLS} (rule 1)")
        if len(str(item["justification"]).strip()) < MIN_JUSTIFICATION:
            problems.append(
                f"{where}: justification must be at least {MIN_JUSTIFICATION} characters (rule 1)"
            )
        if not str(item["owner"]).strip():
            problems.append(f"{where}: owner must not be empty (rule 1)")
        expires = item["expires"]
        if not isinstance(expires, date):
            problems.append(f"{where}: expires must be a TOML date, without quotes (rule 2)")
            continue
        if expires <= today:
            problems.append(f"{where}: expired on {expires} (rule 2)")
        elif expires > today + timedelta(days=MAX_DAYS):
            problems.append(f"{where}: expires more than {MAX_DAYS} days ahead (rule 2)")
        key = (str(item["tool"]), str(item["id"]))
        if key in seen:
            problems.append(f"{where}: duplicate of an earlier ({key[0]}, {key[1]}) entry (rule 3)")
        seen.add(key)
        entries.append(Entry(id=str(item["id"]), tool=str(item["tool"]), expires=expires))
    return entries


# --- reading each tool's native ignore mechanism ----------------------------------


def read_lines(path: Path) -> Iterator[tuple[int, str]]:
    """Non-empty, non-comment lines with their line numbers; nothing if no file."""
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if line.strip() and not line.lstrip().startswith("#"):
            yield number, line.strip()


def gitleaks_ids(root: Path, problems: Problems) -> set[str]:
    ids: set[str] = set()
    for number, line in read_lines(root / ".gitleaksignore"):
        if not GITLEAKS_GLOBAL.match(line):
            problems.append(
                f".gitleaksignore:{number}: use a global fingerprint file:rule-id:line, "
                "not a commit-scoped one (rule 4)"
            )
        ids.add(line)
    return ids


def trivy_ids(root: Path) -> dict[str, date | None]:
    """{id: expired_at} from .trivyignore.yaml.

    A small reader for the file's simple, fixed shape (lists of `- id:` items
    with an `expired_at:` date), so no YAML library is needed.
    """
    found: dict[str, date | None] = {}
    current: str | None = None
    for _, line in read_lines(root / ".trivyignore.yaml"):
        if line.startswith("- id:"):
            current = line.removeprefix("- id:").strip().strip("\"'")
            found[current] = None
        elif line.startswith("expired_at:") and current is not None:
            text = line.removeprefix("expired_at:").strip().strip("\"'")
            try:
                found[current] = date.fromisoformat(text)
            except ValueError:
                found[current] = None
    return found


def zap_ids(root: Path) -> set[str]:
    ids: set[str] = set()
    for _, line in read_lines(root / ".zap" / "rules.tsv"):
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip().upper() == "IGNORE":
            ids.add(parts[0].strip())
    return ids


def comments(path: Path) -> Iterator[tuple[int, str]]:
    """Real comments only, found with tokenize: text inside strings is not a comment."""
    source = path.read_text(encoding="utf-8")
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            if token.type == tokenize.COMMENT:
                yield token.start[0], token.string
    except (tokenize.TokenError, SyntaxError):
        return  # unparseable files are ruff's and pyright's problem, not ours


def inline_ids(root: Path, problems: Problems) -> tuple[set[str], set[str]]:
    """({semgrep rule ids}, {ruff S codes}) from inline comments in the scanned folders."""
    semgrep: set[str] = set()
    ruff: set[str] = set()
    for folder in SCANNED_FOLDERS:
        for path in sorted((root / folder).rglob("*.py")):
            where = path.relative_to(root).as_posix()
            for line, text in comments(path):
                for match in NOSEMGREP.finditer(text):
                    if not match["rules"]:
                        problems.append(
                            f"{where}:{line}: bare '# nosemgrep' needs a rule id (rule 4)"
                        )
                    else:
                        semgrep.update(rule.strip() for rule in match["rules"].split(","))
                for match in NOQA.finditer(text):
                    codes = (code.strip() for code in match["codes"].split(","))
                    ruff.update(code for code in codes if re.fullmatch(r"S\d+", code))
    return semgrep, ruff


def compare(
    tool: str, source: str, used: set[str], entries: list[Entry], problems: Problems
) -> None:
    """Rule 4, both directions: every ignore is registered and every entry is used."""
    registered = {entry.id for entry in entries if entry.tool == tool}
    for item in sorted(used - registered):
        problems.append(
            f"{source}: {item} is ignored but has no {tool} entry in {REGISTER} (rule 4)"
        )
    for item in sorted(registered - used):
        problems.append(f"{REGISTER}: {tool} entry {item} is not used in {source} (rule 4)")


def gitleaks_majors(root: Path, problems: Problems) -> None:
    """Rule 5: the pre-commit hook and CI must run the same gitleaks MAJOR version.

    Minor and patch may differ for a while (Dependabot bumps each pin in its own
    weekly pull request); a major can change the rules, so it must move together.
    Skipped when there is no pre-commit config.
    """
    config = root / PRE_COMMIT
    if not config.is_file():
        return
    hook: str | None = None
    lines = config.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if GITLEAKS_REPO.search(line):
            # The repo's `rev:` is one of the next few lines of the same entry.
            for following in lines[index + 1 : index + 4]:
                if match := REV.match(following):
                    hook = match["major"]
                    break
    ci: str | None = None
    for _, line in read_lines(root / PIN_LIST):
        if match := GITLEAKS_PIN.match(line):
            ci = match["major"]
    # Fail closed: a version we cannot find must not look like "they agree".
    if hook is None:
        problems.append(f"{PRE_COMMIT}: no pinned gitleaks hook (repo + rev) found (rule 5)")
    if ci is None:
        problems.append(f"{PIN_LIST}: no pinned gitleaks stage found (rule 5)")
    if hook is not None and ci is not None and hook != ci:
        problems.append(
            f"gitleaks major versions differ: {PRE_COMMIT} v{hook}, {PIN_LIST} v{ci}; "
            "update both in the same pull request (rule 5)"
        )


# --- commands -----------------------------------------------------------------------


def check(root: Path, today: date) -> int:
    problems = Problems()
    entries = validate(load_register(root, problems), today, problems)

    compare("gitleaks", ".gitleaksignore", gitleaks_ids(root, problems), entries, problems)
    trivy = trivy_ids(root)
    compare("trivy", ".trivyignore.yaml", set(trivy), entries, problems)
    for entry in entries:
        if entry.tool == "trivy" and entry.id in trivy and trivy[entry.id] != entry.expires:
            problems.append(
                f".trivyignore.yaml: {entry.id} expired_at must equal the register's "
                f"expires {entry.expires} (rule 4)"
            )
    semgrep, ruff = inline_ids(root, problems)
    compare("semgrep", "# nosemgrep comments", semgrep, entries, problems)
    compare("ruff", "# noqa comments", ruff, entries, problems)
    compare("zap", ".zap/rules.tsv", zap_ids(root), entries, problems)
    gitleaks_majors(root, problems)

    for problem in problems:
        print(f"FAIL: {problem}")
    if problems:
        print(f"{len(problems)} problem(s). See CONTRIBUTING.md, 'Suppressing a finding'.")
        return 1
    print(f"OK: {len(entries)} suppression(s), all valid and in step with the tools")
    return 0


def pip_audit_args(root: Path, today: date) -> int:
    """Print --ignore-vuln for each active pip-audit entry: the register is the only
    place pip-audit ignores are written. Expired entries are left out, so the
    vulnerability fails the scan again."""
    problems = Problems()
    entries = validate(load_register(root, problems), today, Problems())
    if problems:  # no register at all: print nothing, ignore nothing
        print("\n".join(problems), file=sys.stderr)
        return 1
    active = [e.id for e in entries if e.tool == "pip-audit" and e.expires > today]
    print(" ".join(f"--ignore-vuln {vuln}" for vuln in active))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/suppressions.py", description=__name__)
    parser.add_argument("command", choices=("check", "pip-audit-args"))
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    today = date.today()
    if args.command == "check":
        return check(args.root, today)
    return pip_audit_args(args.root, today)


if __name__ == "__main__":
    sys.exit(main())
