
"""FastAPI entry point."""
from __future__ import annotations

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.core.service import NexusService


def create_app(service: NexusService | None = None) -> FastAPI:
    app = FastAPI(
        title="NEXUS AI",
        version="1.0.0",
        description=(
            "Autonomous incident reconstruction, causal diagnosis "
            "and advisory-only remediation intelligence."
        ),
    )

    origins = os.getenv(
        "FRONTEND_ORIGIN",
        "http://localhost:3000"
    ).split(",")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[origin.strip() for origin in origins],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.service = service or NexusService()
    app.include_router(router)

    return app


app = create_app()
