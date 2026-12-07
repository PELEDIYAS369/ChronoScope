# Copyright (c) 2026 Utsav Sojitra. All rights reserved.
# ChronoScope AI — Proprietary and Confidential
# Unauthorized use, copying, or distribution is strictly prohibited.

"""
ChronoScope AI — FastAPI Application
The main ASGI application entry point.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from src.chronoscope.api.globe_routes import globe_router
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from src.chronoscope.api.routes import router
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")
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