"""FastAPI application entrypoint."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    auth,
    coaching,
    collaboration_graph,
    consents,
    contribution_map,
    dashboard,
    exports,
    findings,
    health,
    pulse,
    qa,
    readiness,
    summary,
    tenants,
    webhooks,
)
from app.core.config import settings

app = FastAPI(
    title=settings.app_name,
    version="0.2.0",
    description="Metadata-only collaboration coach for student software teams.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(tenants.router)
app.include_router(coaching.router)
app.include_router(findings.router)
app.include_router(contribution_map.router)
app.include_router(collaboration_graph.router)
app.include_router(readiness.router)
app.include_router(exports.router)
app.include_router(pulse.router)
app.include_router(qa.router)
app.include_router(consents.router)
app.include_router(dashboard.router)
app.include_router(summary.router)
app.include_router(webhooks.router)
