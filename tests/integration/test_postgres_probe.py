"""Integration tests for PostgresProbe against a real PostgreSQL (data-model.md
DependencyProbe.check, research R1 and R6).

check() must answer REACHABLE or UNREACHABLE and never raise (fail closed), must
respect the connect timeout, and must never log connection details (FR-005).
"""

import logging
import secrets
import time

import pytest

from tests.integration.conftest import PostgresParts
from text2sql.adapters.postgres_probe import PostgresProbe
from text2sql.core.health import DependencyStatus

pytestmark = pytest.mark.integration

TIMEOUT_SECONDS = 2  # the default of Settings.db_probe_timeout_seconds
# 192.0.2.1 is reserved for documentation (RFC 5737): networks normally drop packets
# to it silently, so a connection attempt hangs until the timeout stops it.
SILENT_HOST = "192.0.2.1"


def probe_for(db: PostgresParts) -> PostgresProbe:
    """Build a probe pointed at the test database."""
    return PostgresProbe(
        host=db.host,
        port=db.port,
        dbname=db.dbname,
        user=db.user,
        password=db.password,
        timeout_seconds=TIMEOUT_SECONDS,
    )


def test_reachable_when_database_is_up(postgres: PostgresParts) -> None:
    probe = probe_for(postgres)

    assert probe.name == "database"
    assert probe.check() == DependencyStatus.REACHABLE


def test_unreachable_after_database_stops(postgres: PostgresParts) -> None:
    probe = probe_for(postgres)
    postgres.stop()

    # Must return an answer, not raise.
    assert probe.check() == DependencyStatus.UNREACHABLE


def test_unreachable_with_wrong_host() -> None:
    # The .invalid domain is reserved and never resolves.
    probe = PostgresProbe(
        host="nonexistent.invalid",
        port=5432,
        dbname="text2sql",
        user="text2sql",
        password=secrets.token_urlsafe(16),  # never checked: the host never resolves
        timeout_seconds=TIMEOUT_SECONDS,
    )

    assert probe.check() == DependencyStatus.UNREACHABLE


def test_stopped_database_answers_within_timeout(postgres: PostgresParts) -> None:
    probe = probe_for(postgres)
    postgres.stop()

    started = time.monotonic()
    probe.check()

    assert time.monotonic() - started < TIMEOUT_SECONDS + 1


def test_silent_host_answers_within_timeout() -> None:
    # A stopped database refuses instantly, so it never exercises the timeout.
    # A silent host does: without connect_timeout this would hang for 20 s or more.
    probe = PostgresProbe(
        host=SILENT_HOST,
        port=5432,
        dbname="text2sql",
        user="text2sql",
        password=secrets.token_urlsafe(16),  # never checked: nothing answers at this host
        timeout_seconds=TIMEOUT_SECONDS,
    )

    started = time.monotonic()
    status = probe.check()

    assert status == DependencyStatus.UNREACHABLE
    assert time.monotonic() - started < TIMEOUT_SECONDS + 1


def test_failure_logs_no_connection_details(
    postgres: PostgresParts, caplog: pytest.LogCaptureFixture
) -> None:
    probe = probe_for(postgres)
    postgres.stop()

    with caplog.at_level(logging.DEBUG):
        probe.check()

    # The failure is logged (observability), but psycopg's error text, which
    # contains host and port, must not be.
    assert caplog.records, "the failure should be logged"
    assert postgres.password not in caplog.text
    assert str(postgres.port) not in caplog.text
