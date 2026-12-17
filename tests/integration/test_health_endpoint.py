"""Integration tests for GET /health and GET /health/live through the real wiring:
environment variables -> Settings -> create_app() -> PostgresProbe -> PostgreSQL.

Covers US1's acceptance scenarios, FR-004, FR-005 (no connection details) and the
spec edge case where the database starts after the API (research R6).
"""

import socket

import pytest
from fastapi.testclient import TestClient

from tests.integration.conftest import PostgresParts
from text2sql.api.app import create_app

pytestmark = pytest.mark.integration

# The exact bodies from contracts/health-api.openapi.yaml. Comparing with == means
# nothing extra (an error message, a host name) can ever slip into a response.
HEALTHY = {"status": "healthy", "checks": {"database": {"status": "reachable"}}}
UNHEALTHY = {"status": "unhealthy", "checks": {"database": {"status": "unreachable"}}}
ALIVE = {"status": "alive"}


def use_database(monkeypatch: pytest.MonkeyPatch, host: str, port: int, password: str) -> None:
    """Point the app's settings at a database, the way Kubernetes does: env vars."""
    monkeypatch.setenv("TEXT2SQL_DB_HOST", host)
    monkeypatch.setenv("TEXT2SQL_DB_PORT", str(port))
    monkeypatch.setenv("TEXT2SQL_DB_NAME", "text2sql")
    monkeypatch.setenv("TEXT2SQL_DB_USER", "text2sql")
    monkeypatch.setenv("TEXT2SQL_DB_PASSWORD", password)


def closed_port() -> int:
    """Return a local port with nothing listening on it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))  # port 0: the operating system picks a free port
        return sock.getsockname()[1]


def test_health_is_200_when_database_is_up(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresParts
) -> None:
    use_database(monkeypatch, postgres.host, postgres.port, postgres.password)

    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == HEALTHY


def test_health_is_503_without_details_after_database_stops(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresParts
) -> None:
    use_database(monkeypatch, postgres.host, postgres.port, postgres.password)

    with TestClient(create_app()) as client:
        postgres.stop()
        response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == UNHEALTHY
    # FR-005, written out so that a failure names exactly what leaked.
    for detail in (postgres.host, str(postgres.port), postgres.user, postgres.password):
        assert detail not in response.text


def test_liveness_is_200_while_database_is_down(
    monkeypatch: pytest.MonkeyPatch, postgres: PostgresParts
) -> None:
    use_database(monkeypatch, postgres.host, postgres.port, postgres.password)

    with TestClient(create_app()) as client:
        postgres.stop()
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == ALIVE


def test_app_starts_when_database_was_never_started(monkeypatch: pytest.MonkeyPatch) -> None:
    # No container at all: the database "starts after the API" (spec edge case).
    use_database(monkeypatch, "127.0.0.1", closed_port(), "unused-placeholder")

    # Entering the `with` block runs the app's startup; it must not need the database.
    with TestClient(create_app()) as client:
        live = client.get("/health/live")
        health = client.get("/health")

    assert live.status_code == 200
    assert live.json() == ALIVE
    assert health.status_code == 503
    assert health.json() == UNHEALTHY
