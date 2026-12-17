"""The app's generated /openapi.json must match contracts/health-api.openapi.yaml.

API fuzzing (Schemathesis) and the DAST scan (ZAP) read /openapi.json, so every
status code the app can return must be declared there (research R6). This test
compares status codes and response schemas. Response headers (X-Trace-Id,
traceparent) arrive with US4 and are not compared here.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient

from text2sql.api.app import create_app
from text2sql.core.health import DependencyStatus

pytestmark = pytest.mark.unit

CONTRACT = (
    Path(__file__).parents[2]
    / "specs"
    / "001-foundation-devsecops"
    / "contracts"
    / "health-api.openapi.yaml"
)

# Keys that only document a schema; they do not change what is valid.
DOCUMENTATION_KEYS = {"title", "description", "example", "examples"}


class StubProbe:
    """A probe that always answers reachable; this test needs no database."""

    name = "database"

    def check(self) -> DependencyStatus:
        return DependencyStatus.REACHABLE


def normalise(node: Any, document: dict[str, Any]) -> Any:
    """Make two schemas comparable: follow $refs, drop documentation-only keys,
    and sort lists whose order does not matter (required, enum)."""
    if isinstance(node, dict):
        if "$ref" in node:
            # "#/components/schemas/X" -> look up document["components"]["schemas"]["X"]
            target: Any = document
            for part in node["$ref"].removeprefix("#/").split("/"):
                target = target[part]
            return normalise(target, document)
        return {
            # "required" is a list on schemas but `true` on headers: sort only lists.
            key: sorted(value)
            if key in ("required", "enum") and isinstance(value, list)
            else normalise(value, document)
            for key, value in node.items()
            if key not in DOCUMENTATION_KEYS
        }
    if isinstance(node, list):
        return [normalise(item, document) for item in node]
    return node


def responses(document: dict[str, Any], path: str) -> dict[str, Any]:
    """Return {status code: normalised JSON schema} for GET on one path."""
    result: dict[str, Any] = {}
    for code, response in document["paths"][path]["get"]["responses"].items():
        response = normalise(response, document)
        result[code] = response["content"]["application/json"]["schema"]
    return result


@pytest.fixture(scope="module")
def documents() -> tuple[dict[str, Any], dict[str, Any]]:
    contract = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    generated = TestClient(create_app(probe=StubProbe())).get("/openapi.json").json()
    return contract, generated


@pytest.mark.parametrize("path", ["/health", "/health/live"])
def test_status_codes_match_contract(
    documents: tuple[dict[str, Any], dict[str, Any]], path: str
) -> None:
    contract, generated = documents

    assert set(responses(generated, path)) == set(responses(contract, path))


@pytest.mark.parametrize("path", ["/health", "/health/live"])
def test_response_schemas_match_contract(
    documents: tuple[dict[str, Any], dict[str, Any]], path: str
) -> None:
    contract, generated = documents

    assert responses(generated, path) == responses(contract, path)
