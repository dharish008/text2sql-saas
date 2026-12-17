"""GET /health and GET /health/live (contracts/health-api.openapi.yaml, research R6).

/health runs the dependency checks and answers 200 (healthy) or 503 (unhealthy).
/health/live only says "the process is up"; Kubernetes uses it, and it never
touches the database.
"""

from typing import Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field

from text2sql.core.health import DependencyProbe, DependencyStatus, evaluate

# --- Response bodies -------------------------------------------------------
# extra="forbid" makes the generated schema say additionalProperties: false,
# matching the contract: no error text, host or other detail can be added.


class DependencyCheckBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: DependencyStatus


class ChecksBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database: DependencyCheckBody


class HealthReportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["healthy", "unhealthy"]
    checks: ChecksBody


class LivenessBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["alive"]


class ErrorBody(BaseModel):
    """The only body a 500 may carry: a generic code and the trace ID (US4 sends it)."""

    model_config = ConfigDict(extra="forbid")
    error: Literal["internal_error"]
    trace_id: str = Field(pattern=r"^[0-9a-f]{32}$")


# Declared on every route, so API fuzzing and DAST know a 500 is a documented answer.
INTERNAL_ERROR: dict[int | str, dict[str, Any]] = {
    500: {"model": ErrorBody, "description": "Unexpected error."}
}


def health_router(probe: DependencyProbe) -> APIRouter:
    """Build the health routes around one probe (chosen by create_app)."""
    router = APIRouter()

    @router.get(
        "/health",
        operation_id="getHealth",
        response_model=HealthReportBody,
        responses={
            503: {"model": HealthReportBody, "description": "A dependency is unreachable."},
            **INTERNAL_ERROR,
        },
    )
    def get_health(response: Response) -> HealthReportBody:
        # A plain `def` (not `async def`): FastAPI runs it in a worker thread, so
        # the blocking database check does not hold up other requests.
        report = evaluate([probe])
        response.status_code = 200 if report.status == "healthy" else 503
        return HealthReportBody(
            status=report.status,
            checks=ChecksBody(
                database=DependencyCheckBody(status=report.checks[probe.name].status)
            ),
        )

    @router.get(
        "/health/live",
        operation_id="getLiveness",
        response_model=LivenessBody,
        responses=INTERNAL_ERROR,
    )
    def get_liveness() -> LivenessBody:
        return LivenessBody(status="alive")

    return router
