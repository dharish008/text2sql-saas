"""PostgresProbe: checks the application database with `SELECT 1` (research R1, R6).

It receives plain connection values from create_app() and never reads settings
itself (import-linter contract 3). check() never raises: any failure is reported
as UNREACHABLE, and the log line names only the error type, because driver
error messages contain the host and port (FR-005).
"""

import logging

from sqlalchemy import URL, create_engine, text

from text2sql.core.health import DependencyStatus

logger = logging.getLogger(__name__)


class PostgresProbe:
    """A DependencyProbe for PostgreSQL (it matches the Protocol by shape)."""

    name = "database"

    def __init__(
        self,
        *,  # keyword-only: callers must write host=..., port=..., so nothing is mixed up
        host: str,
        port: int,
        dbname: str,
        user: str,
        password: str,
        timeout_seconds: int,
    ) -> None:
        # Build the URL from parts, so a full connection string with the password
        # inside never exists as a plain string (research R2).
        url = URL.create(
            "postgresql+psycopg",
            username=user,
            password=password,
            host=host,
            port=port,
            database=dbname,
        )
        # create_engine() does not connect: SQLAlchemy connects lazily on first
        # use, so the app starts even while the database is down (research R6).
        self._engine = create_engine(
            url,
            # Test a pooled connection before reusing it, so a database restart
            # is noticed instead of failing on a dead connection.
            pool_pre_ping=True,
            # libpq's own timeout, in whole seconds (2-10, data-model.md).
            connect_args={"connect_timeout": timeout_seconds},
        )

    def check(self) -> DependencyStatus:
        """Run SELECT 1. Never raises: any error means UNREACHABLE (fail closed)."""
        try:
            with self._engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        except Exception as error:  # fail closed on ANY error
            # Log only the error's type: its message would contain host and port.
            logger.warning("database probe failed: %s", type(error).__name__)
            return DependencyStatus.UNREACHABLE
        return DependencyStatus.REACHABLE
