# Copyright (c) 2026 Utsav.
# Licensed under the PolyForm Noncommercial License 1.0.0 or the PolyForm Free Trial License 1.0.0.
# See LICENSE. Commercial use beyond the free trial needs a separate licence from Utsav.

"""
ChronoScope AI — FastAPI Application
The main ASGI application entry point.
"""
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from src.chronoscope.api.globe_routes import globe_router
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from src.chronoscope.api.routes import router
from src.chronoscope.api.causal_routes import causal_router
from src.chronoscope.api.dashboard_routes import dashboard_router

app = FastAPI(
    title="ChronoScope AI",
    description=(
        "Telemetry replay, audit trail and rule-based anomaly flags. "
        "Real spacecraft data. Deterministic replay. "
        "Hash-chained audit log (HMAC-signed when CHRONOSCOPE_AUDIT_KEY is set). "
        "Every flag carries a written reason. "
        "Endpoints under /api/v1 need an X-API-Key from CHRONOSCOPE_API_KEYS."
    ),
    version="1.0.0",
    contact={
        "name": "ChronoScope",
        "url": "https://github.com/PELEDIYAS369/ChronoScope",
        "email": "chronoscope.ai@gmail.com",
    },
)

# Cross-origin browser access is off unless CHRONOSCOPE_CORS_ORIGINS lists origins
# (comma-separated). The dashboard pages are served from this server and need none.
# A wildcard here would let any web page a user opens call the unauthenticated
# dashboard endpoints and read their replies.
CORS_ORIGINS_ENV = "CHRONOSCOPE_CORS_ORIGINS"
_cors_origins = [o.strip() for o in os.environ.get(CORS_ORIGINS_ENV, "").split(",") if o.strip() and o.strip() != "*"]
if _cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["X-API-Key", "Content-Type"],
    )

app.include_router(router, prefix="/api/v1")
app.include_router(causal_router, prefix="/api/v1")
app.include_router(dashboard_router)
app.include_router(globe_router)


@app.get("/", tags=["Root"])
async def root():
    return {
        "product": "ChronoScope AI",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/api/v1/health",
        "dashboard": "/dashboard",
        "globe": "/globe",

    }