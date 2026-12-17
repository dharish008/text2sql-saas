"""Shared fixtures for integration tests: a real PostgreSQL in a Docker container.

pytest loads this file automatically; any test in tests/integration/ can use the
`postgres` fixture just by naming it as a parameter.
"""

import re
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from testcontainers.community.postgres import PostgresContainer

# The cluster's manifest holds the ONE PostgreSQL pin (research R17). Reading the
# image from it means the tests always use the same version as the kind cluster.
MANIFEST = Path(__file__).parents[2] / "deploy" / "k8s" / "postgres-deployment.yaml"


@dataclass(frozen=True)
class PostgresParts:
    """How to reach the test database, plus a way to stop it mid-test."""

    host: str
    port: int
    dbname: str
    user: str
    password: str
    stop: Callable[[], None]


def postgres_image() -> str:
    """Return the pinned image (e.g. postgres:19-alpine@sha256:...) from the manifest.

    Fails loudly if the line is missing, rather than quietly using another image.
    """
    match = re.search(r"^\s*image:\s*(postgres:\S+)\s*$", MANIFEST.read_text(), re.MULTILINE)
    if match is None:
        raise RuntimeError(f"No 'image: postgres:...' line found in {MANIFEST}")
    return match.group(1)


@pytest.fixture
def postgres() -> Iterator[PostgresParts]:
    """Start a fresh PostgreSQL container for one test, and remove it afterwards.

    Function scope (one container per test) because some tests stop the database;
    a shared container would break every test that runs after them.
    If Docker is not running, this fails the test (fail closed), it never skips.
    """
    # A random password per run: nothing fixed in the code, and tests can check
    # that this exact value never appears in any response.
    password = secrets.token_urlsafe(16)
    container = PostgresContainer(
        postgres_image(),
        username="text2sql",
        password=password,
        dbname="text2sql",
        driver=None,  # we only need the connection parts, not a URL for a driver
    )
    container.start()
    stopped = False

    def stop() -> None:
        # Safe to call twice: a test may stop the database, then cleanup runs too.
        nonlocal stopped
        if not stopped:
            container.stop()
            stopped = True

    try:
        yield PostgresParts(
            host=container.get_container_host_ip(),
            # Docker maps the container's 5432 to a random free port on this machine.
            port=int(container.get_exposed_port(5432)),
            dbname="text2sql",
            user="text2sql",
            password=password,
            stop=stop,
        )
    finally:
        # Runs after the test, even if it failed.
        stop()
