"""Application settings, read from TEXT2SQL_* environment variables.

See data-model.md "Settings" and research R2. The database password is a
SecretStr, so it prints as ********** everywhere, and errors name the variable
to fix but never contain any value.
"""

from typing import Literal

from pydantic import Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

# Every setting is read from an environment variable with this prefix:
# the field db_port comes from TEXT2SQL_DB_PORT.
ENV_PREFIX = "TEXT2SQL_"


class SettingsError(Exception):
    """Settings are missing or invalid. The message names variables, never values."""


class Settings(BaseSettings):
    """All runtime settings. Load them with load_settings(), not Settings()."""

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        # pydantic normally echoes input values in its errors; that could include
        # the password, so turn it off.
        hide_input_in_errors=True,
        # Settings are loaded once at startup and must not change afterwards.
        frozen=True,
    )

    db_host: str = Field(default="postgres", min_length=1)
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = Field(default="text2sql", min_length=1)
    db_user: str = Field(default="text2sql", min_length=1)
    # Required, with no default. `default=...` (Ellipsis) is pydantic's way of
    # saying "required"; writing it explicitly also tells pyright the value is
    # filled in by pydantic-settings (from the environment), so `Settings()`
    # type-checks without a suppression.
    db_password: SecretStr = Field(default=...)
    # Whole seconds from 2 to 10: libpq's connect_timeout counts whole seconds
    # and treats anything below 2 as 2 (research R1).
    db_probe_timeout_seconds: int = Field(default=2, ge=2, le=10)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    def secret_values(self) -> list[str]:
        """Return the plain text of every secret setting.

        The log redactor (US4) uses these to mask the values if they ever
        appear in a log line. Add any new SecretStr field here.
        """
        return [self.db_password.get_secret_value()]


def load_settings() -> Settings:
    """Load settings from the environment, or raise SettingsError.

    The error lists each problem as "TEXT2SQL_<NAME>: <reason>", built from field
    names only, so no value (and never the password) can appear in it.
    """
    try:
        return Settings()
    except ValidationError as error:
        problems = [
            f"{ENV_PREFIX}{str(problem['loc'][0]).upper()}: {problem['msg']}"
            for problem in error.errors()
        ]
        # `from None` drops pydantic's original error from the traceback, so its
        # details are not printed alongside ours.
        raise SettingsError("Invalid or missing settings: " + "; ".join(problems)) from None
