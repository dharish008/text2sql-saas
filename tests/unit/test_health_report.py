"""Tests for the core health rule (data-model.md: DependencyStatus, DependencyCheck,
DependencyProbe, HealthReport).

The rule: the app is "healthy" only if every dependency is reachable. Fail closed
(Principle II): nothing checked, or a check that crashed, never counts as healthy.
"""

import dataclasses

import pytest

from text2sql.core.health import DependencyCheck, DependencyStatus, evaluate

pytestmark = pytest.mark.unit


class StubProbe:
    """A fake dependency with a fixed answer, or an error to raise.

    It does not inherit from DependencyProbe: having a `name` and a `check()`
    method is enough to satisfy the Protocol (structural typing).
    """

    def __init__(self, name: str, answer: DependencyStatus | Exception) -> None:
        self.name = name
        self._answer = answer

    def check(self) -> DependencyStatus:
        if isinstance(self._answer, Exception):
            raise self._answer
        return self._answer


REACHABLE = DependencyStatus.REACHABLE
UNREACHABLE = DependencyStatus.UNREACHABLE


def test_all_reachable_is_healthy() -> None:
    report = evaluate([StubProbe("database", REACHABLE), StubProbe("cache", REACHABLE)])

    assert report.status == "healthy"
    assert report.checks == {
        "database": DependencyCheck(name="database", status=REACHABLE),
        "cache": DependencyCheck(name="cache", status=REACHABLE),
    }


def test_one_unreachable_is_unhealthy() -> None:
    report = evaluate([StubProbe("database", UNREACHABLE), StubProbe("cache", REACHABLE)])

    assert report.status == "unhealthy"
    assert report.checks["database"].status == UNREACHABLE


def test_no_probes_is_unhealthy() -> None:
    # Fail closed: "nothing was checked" is not "everything is fine".
    report = evaluate([])

    assert report.status == "unhealthy"
    assert report.checks == {}


def test_probe_that_raises_counts_as_unreachable() -> None:
    # Probes promise never to raise; if one breaks that promise, evaluate() must
    # still fail closed instead of crashing /health.
    report = evaluate([StubProbe("database", RuntimeError("boom"))])

    assert report.status == "unhealthy"
    assert report.checks["database"].status == UNREACHABLE


def test_dependency_status_has_exactly_two_values() -> None:
    assert {status.value for status in DependencyStatus} == {"reachable", "unreachable"}


def test_results_cannot_be_changed() -> None:
    # The status is derived by evaluate(), never set by hand afterwards.
    # These lines deliberately break the rule to prove it is enforced at run time;
    # pyright already rejects them, which is why each names the error it expects.
    report = evaluate([StubProbe("database", UNREACHABLE)])

    with pytest.raises(dataclasses.FrozenInstanceError):
        report.status = "healthy"  # pyright: ignore[reportAttributeAccessIssue]
    with pytest.raises(dataclasses.FrozenInstanceError):
        report.checks["database"].status = REACHABLE  # pyright: ignore[reportAttributeAccessIssue]
