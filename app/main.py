"""FastAPI entry point:  uvicorn app.main:app --port 8000"""
from __future__ import annotations

from fastapi import FastAPI

from app.api.routes import router
from app.core.service import NexusService


def create_app(service: NexusService | None = None) -> FastAPI:
    app = FastAPI(title="NEXUS AI", version="1.0.0",
                  description="Autonomous incident reconstruction, causal diagnosis and advisory-only remediation intelligence.")
    app.state.service = service or NexusService()
    app.include_router(router)
    return app


app = create_app()
