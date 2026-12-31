"""
Main entry point for Bank Statement Table Extraction & Banking Analytics API.
Built for the Bank Muscat BRD Series with FastAPI, scikit-learn, and Hugging Face Transformers.
"""

import json
import logging
import os
import time
from collections import deque
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.types import Scope, Receive, Send
from app.api.endpoints import router as api_router

logger = logging.getLogger("bank_extractor.api")
_LATENCY_SAMPLES: deque[float] = deque(maxlen=500)


def _compute_p95(samples: deque[float]) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = max(0, int(len(ordered) * 0.95) - 1)
    return round(ordered[idx], 2)

app = FastAPI(
    title="Bank Statement Table Extraction API",
    description=(
        "Production-grade document extraction service for bank statements. "
        "Compliant with Bank Muscat BRD series requirements: supports 3-decimal OMR currencies, "
        "bilingual headers, multi-line narration parsing, accounting balance checks, "
        "and scikit-learn / Hugging Face Transformers for layout & NLP categorization."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    redirect_slashes=False
)


class PrefixRewriteMiddleware:
    """
    Middleware to normalize Vercel serverless rewritten paths.
    Rewrites paths like '/api/index/docs' -> '/docs' and '/api/index/health' -> '/health'
    so that built-in FastAPI routes (/docs, /openapi.json, /redoc) and application routes
    match seamlessly without 404s.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/api/index"):
                scope["path"] = path[len("/api/index"):] or "/"
        await self.app(scope, receive, send)


app.add_middleware(PrefixRewriteMiddleware)

app.add_middleware(GZipMiddleware, minimum_size=500)

# Enable CORS for banking analytics frontend clients
raw_origins = os.getenv("ALLOWED_ORIGINS", "*")
allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
if not allowed_origins:
    allowed_origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=("*" not in allowed_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def observability_and_security_headers(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    _LATENCY_SAMPLES.append(duration_ms)

    response.headers["X-Process-Time-Ms"] = str(duration_ms)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    if request.url.path != "/health":
        logger.info(
            json.dumps({
                "service": "bank-statement-api",
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "duration_ms": duration_ms,
            })
        )
    return response


@app.get("/metrics", tags=["System"])
def api_metrics():
    """Return lightweight rolling latency telemetry including p95 API latency."""
    return {
        "service": "bank-statement-api",
        "sample_count": len(_LATENCY_SAMPLES),
        "p95_latency_ms": _compute_p95(_LATENCY_SAMPLES),
        "avg_latency_ms": round(sum(_LATENCY_SAMPLES) / len(_LATENCY_SAMPLES), 2) if _LATENCY_SAMPLES else 0.0,
    }

# Include API endpoints at root and subpath prefixes for flexible deployment routing
app.include_router(api_router)
app.include_router(api_router, prefix="/api")
app.include_router(api_router, prefix="/api/index")


@app.get("/", tags=["System"])
@app.get("/api", tags=["System"])
@app.get("/api/", tags=["System"])
@app.get("/api/index", tags=["System"])
@app.get("/api/index/", tags=["System"])
def root():
    return {
        "message": "Bank Statement Table Extraction Service is Running",
        "documentation": "/docs",
        "health": "/health",
        "endpoints": {
            "extract": "POST /extract",
            "categorize": "POST /categorize",
            "profiles": "GET /profiles"
        }
    }


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("APP_PORT", 8000))
    host = os.getenv("APP_HOST", "0.0.0.0")
    uvicorn.run("app.main:app", host=host, port=port, reload=True)
