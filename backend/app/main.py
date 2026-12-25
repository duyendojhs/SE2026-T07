"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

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
    simulator,
    summary,
    tenants,
    webhooks,
)
from app.core.config import Settings, settings
from app.db import engine
from app.demo.seed import seed_demo_workspace

_CORS_ALLOW_HEADERS = ["Content-Type", "Authorization", "X-Requested-With", "Accept"]


def create_app(app_settings: Settings = settings) -> FastAPI:
    is_prod = app_settings.is_production
    if is_prod and app_settings.demo_mode:
        raise RuntimeError("DEMO_MODE cannot be enabled when APP_ENV=production")

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if app_settings.demo_mode:
            with Session(engine) as session:
                seed_demo_workspace(session)
        yield

    application = FastAPI(
        title=app_settings.app_name,
        version="0.2.0",
        description="Metadata-only collaboration coach for student software teams.",
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
        openapi_url=None if is_prod else "/openapi.json",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=_CORS_ALLOW_HEADERS,
    )

    @application.middleware("http")
    async def add_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if is_prod:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(tenants.router)
    application.include_router(coaching.router)
    application.include_router(findings.router)
    application.include_router(contribution_map.router)
    application.include_router(collaboration_graph.router)
    application.include_router(readiness.router)
    application.include_router(simulator.router)
    application.include_router(exports.router)
    application.include_router(pulse.router)
    application.include_router(qa.router)
    application.include_router(consents.router)
    application.include_router(dashboard.router)
    application.include_router(summary.router)
    application.include_router(webhooks.router)
    return application


app = create_app()
