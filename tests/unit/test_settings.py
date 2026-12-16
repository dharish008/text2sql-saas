"""Tests for text2sql.config.settings (data-model.md "Settings", research R2).

Settings is where the database password first enters the program, so besides
checking defaults and validation rules, these tests make sure the password can
never leak through repr(), str(), model_dump() or an error message.
"""

import os

import pytest

from text2sql.config.settings import SettingsError, load_settings

# Every test in this file is a fast unit test (no network, no containers).
pytestmark = pytest.mark.unit

# A "canary": a recognisable fake password value. If it ever shows up in output,
# the password has leaked.
CANARY = "canary-value-must-never-leak"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove any real TEXT2SQL_* variables before each test.

    autouse=True runs this for every test automatically, so a variable set on the
    developer's machine can never change a result. monkeypatch restores the
    original environment after each test.
    """
    for name in list(os.environ):
        if name.startswith("TEXT2SQL_"):
            monkeypatch.delenv(name)


@pytest.fixture
def password_set(monkeypatch: pytest.MonkeyPatch) -> None:
    """Set only the one required variable, the password."""
    monkeypatch.setenv("TEXT2SQL_DB_PASSWORD", CANARY)


@pytest.mark.usefixtures("password_set")
def test_defaults_apply_when_only_password_is_set() -> None:
    settings = load_settings()

    assert settings.db_host == "postgres"
    assert settings.db_port == 5432
    assert settings.db_name == "text2sql"
    assert settings.db_user == "text2sql"
    assert settings.db_probe_timeout_seconds == 2
    assert settings.log_level == "INFO"


def test_every_field_loads_from_its_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TEXT2SQL_DB_HOST", "db.internal")
    monkeypatch.setenv("TEXT2SQL_DB_PORT", "6543")
    monkeypatch.setenv("TEXT2SQL_DB_NAME", "appdb")
    monkeypatch.setenv("TEXT2SQL_DB_USER", "appuser")
    monkeypatch.setenv("TEXT2SQL_DB_PASSWORD", CANARY)
    monkeypatch.setenv("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("TEXT2SQL_LOG_LEVEL", "DEBUG")

    settings = load_settings()

    assert settings.db_host == "db.internal"
    # Environment variables are always text; Settings must convert "6543" to an int.
    assert settings.db_port == 6543
    assert settings.db_name == "appdb"
    assert settings.db_user == "appuser"
    assert settings.db_password.get_secret_value() == CANARY
    assert settings.db_probe_timeout_seconds == 5
    assert settings.log_level == "DEBUG"


@pytest.mark.usefixtures("password_set")
@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("TEXT2SQL_DB_PORT", "1"),
        ("TEXT2SQL_DB_PORT", "65535"),
        ("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "2"),
        ("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "10"),
    ],
)
def test_valid_boundaries_are_accepted(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    load_settings()  # must not raise


# Each row is (environment variable, a value that data-model.md's rules forbid).
INVALID_VALUES: list[tuple[str, str]] = [
    # db_port: 1-65535. Test one step outside each end, and text that is not a number.
    ("TEXT2SQL_DB_PORT", "0"),
    ("TEXT2SQL_DB_PORT", "65536"),
    ("TEXT2SQL_DB_PORT", "not-a-port"),
    # db_probe_timeout_seconds: whole number 2-10 (libpq's minimum is 2).
    ("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "1"),
    ("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "11"),
    ("TEXT2SQL_DB_PROBE_TIMEOUT_SECONDS", "2.5"),
    # log_level: exactly one of DEBUG/INFO/WARNING/ERROR (upper case, as data-model.md lists).
    ("TEXT2SQL_LOG_LEVEL", "VERBOSE"),
    ("TEXT2SQL_LOG_LEVEL", "debug"),
    # Text fields must not be empty.
    ("TEXT2SQL_DB_HOST", ""),
    ("TEXT2SQL_DB_NAME", ""),
    ("TEXT2SQL_DB_USER", ""),
]


@pytest.mark.usefixtures("password_set")
@pytest.mark.parametrize(("variable", "value"), INVALID_VALUES)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)

    with pytest.raises(SettingsError) as error:
        load_settings()

    # The error must tell the operator which variable to fix.
    assert variable in str(error.value)


@pytest.mark.usefixtures("password_set")
def test_password_is_never_revealed() -> None:
    settings = load_settings()

    # Every common way of turning the settings into text must hide the password.
    for text in (
        repr(settings),
        str(settings),
        str(settings.model_dump()),
        settings.model_dump_json(),
        str(settings.db_password),
    ):
        assert CANARY not in text


def test_missing_password_names_the_variable() -> None:
    with pytest.raises(SettingsError) as error:
        load_settings()

    assert "TEXT2SQL_DB_PASSWORD" in str(error.value)


def test_errors_never_contain_values(monkeypatch: pytest.MonkeyPatch) -> None:
    # The realistic leak: the error is about the port, but the password is in the input.
    monkeypatch.setenv("TEXT2SQL_DB_PASSWORD", CANARY)
    monkeypatch.setenv("TEXT2SQL_DB_PORT", "not-a-port")

    with pytest.raises(SettingsError) as error:
        load_settings()

    message = str(error.value)
    assert "TEXT2SQL_DB_PORT" in message
    assert CANARY not in message
    assert "not-a-port" not in message


@pytest.mark.usefixtures("password_set")
def test_secret_values_returns_the_plain_password() -> None:
    # The log redactor (US4) needs the real values, so it can mask them in logs.
    assert load_settings().secret_values() == [CANARY]
