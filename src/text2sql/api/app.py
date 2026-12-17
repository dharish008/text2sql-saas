"""create_app(): the composition root (research R5).

This is the only place that knows every concrete class. It reads settings,
builds the adapters and hands them to the routes. Uvicorn calls it with
`uvicorn text2sql.api.app:create_app --factory`.
"""

from fastapi import FastAPI

from text2sql.adapters.postgres_probe import PostgresProbe
from text2sql.api.health import health_router
from text2sql.config.settings import load_settings
from text2sql.core.health import DependencyProbe


def create_app(probe: DependencyProbe | None = None) -> FastAPI:
    """Build the FastAPI app.

    Production passes nothing: settings are loaded and a real PostgresProbe is
    built. Tests pass a stub probe instead, so they need no database.
    Nothing here connects to the database: the probe connects lazily on its
    first check, so the app starts even while the database is down.
    """
    if probe is None:
        settings = load_settings()
        probe = PostgresProbe(
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user=settings.db_user,
            # The one place the secret is unwrapped: handed straight to the driver.
            password=settings.db_password.get_secret_value(),
            timeout_seconds=settings.db_probe_timeout_seconds,
        )

    app = FastAPI(title="text2sql API", version="0.1.0")
    app.include_router(health_router(probe))
    return app
