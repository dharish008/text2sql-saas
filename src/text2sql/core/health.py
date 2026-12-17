"""The health rule: is the app healthy? (data-model.md: DependencyStatus,
DependencyCheck, DependencyProbe, HealthReport.)

Standard library only (import-linter contract 2), so this logic is tested with
no database or web server. Fail closed (Principle II): only "every dependency
was checked and reachable" counts as healthy.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Protocol


class DependencyStatus(StrEnum):
    """The only two answers a dependency check can give.

    StrEnum members are strings, so they appear in JSON as "reachable" and
    "unreachable" with no conversion.
    """

    REACHABLE = "reachable"
    UNREACHABLE = "unreachable"


@dataclass(frozen=True)
class DependencyCheck:
    """The result of checking one dependency.

    Deliberately holds no error text or connection detail: that is how FR-005
    ("no connection details") is met by design.
    """

    name: str
    status: DependencyStatus


class DependencyProbe(Protocol):
    """Anything that can check one dependency.

    A Protocol is an interface defined by shape: any class with a `name` and a
    `check()` method qualifies, without inheriting from this class.
    """

    name: str

    def check(self) -> DependencyStatus:
        """Return the dependency's status. MUST NOT raise: any error -> UNREACHABLE."""
        ...


@dataclass(frozen=True)
class HealthReport:
    """The overall answer. Build it with evaluate(), never by hand."""

    status: Literal["healthy", "unhealthy"]
    checks: dict[str, DependencyCheck]


def evaluate(probes: Iterable[DependencyProbe]) -> HealthReport:
    """Run every probe and build the report (fail closed).

    - A probe that raises, despite its promise not to, counts as UNREACHABLE,
      so a buggy probe gives "unhealthy" instead of crashing /health.
    - The app is healthy only if at least one dependency was checked and every
      one is reachable: "nothing checked" is not "healthy".
    """
    checks: dict[str, DependencyCheck] = {}
    for probe in probes:
        try:
            status = probe.check()
        except Exception:  # fail closed on ANY error; logging details is the probe's job
            status = DependencyStatus.UNREACHABLE
        checks[probe.name] = DependencyCheck(name=probe.name, status=status)

    all_reachable = all(check.status is DependencyStatus.REACHABLE for check in checks.values())
    healthy = bool(checks) and all_reachable
    return HealthReport(status="healthy" if healthy else "unhealthy", checks=checks)
