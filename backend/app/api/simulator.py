"""Authenticated tenant-scoped simulator API; synthetic mode only until gates pass."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import select

from app.api.deps import DbSession
from app.auth.dependencies import require_role, require_session, require_tenant
from app.auth.session import SessionData
from app.models import Repository, Tenant
from app.simulator.service import run_backtest, run_synthetic_scenario

router = APIRouter(prefix="/api/v1/tenants/{slug}/simulator", tags=["simulator"])


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repository_id: uuid.UUID
    calibration_mode: Literal["synthetic", "historical"] = "synthetic"
    seed: int = Field(ge=0, le=2**31 - 1)
    replications: int = Field(default=100, ge=10, le=500)
    weeks: int = Field(default=8, ge=2, le=12)


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fixture_id: Literal["synthetic-known-outcomes-v1"]
    seed: int = Field(ge=0, le=2**31 - 1)
    replications: int = Field(default=100, ge=10, le=500)


def _tenant_id(session: DbSession, slug: str) -> uuid.UUID:
    tenant = session.exec(select(Tenant).where(Tenant.slug == slug)).first()
    if tenant is None:
        raise HTTPException(status_code=404, detail="tenant not found")
    return tenant.id


def _simulator_access(request: Request, slug: str) -> SessionData:
    current = require_tenant(slug, require_session(request))
    return require_role(current, "owner", "member")


@router.post("/scenario-runs")
def scenario_run(
    body: ScenarioRequest,
    session: DbSession,
    slug: str,
    current: Annotated[SessionData, Depends(_simulator_access)],
) -> dict[str, object]:
    tenant_id = _tenant_id(session, slug)
    repo = session.exec(
        select(Repository).where(
            Repository.id == body.repository_id, Repository.tenant_id == tenant_id
        )
    ).first()
    if repo is None:
        raise HTTPException(status_code=404, detail="repository not found")
    if body.calibration_mode == "historical":
        return {
            "status": "unavailable",
            "reason": "chronology_not_approved",
            "message": "Historical calibration is unavailable until the D-16 and ADR-007 decisions are approved.",
            "synthetic_backtest_available": True,
            "limitations": ["No historical window or review-ready proxy has been approved."],
            "disclosures": {
                "hypothetical_not_prediction": True,
                "method_c_v3_empirical_coverage": 0.829,
                "predictive_coverage_research_gate_passed": False,
            },
        }
    try:
        return run_synthetic_scenario(
            seed=body.seed, replications=body.replications, weeks=body.weeks
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/backtests")
def synthetic_backtest(
    body: BacktestRequest,
    session: DbSession,
    slug: str,
    current: Annotated[SessionData, Depends(_simulator_access)],
) -> dict[str, object]:
    _tenant_id(session, slug)
    try:
        return run_backtest(seed=body.seed, replications=body.replications)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
