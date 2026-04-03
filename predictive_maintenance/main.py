import uvicorn
import logging
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from .core.legacy import load_environment, validate_gemini_key
from .api.routes import upload, doe, twin, industrial, copilot, compare, agent, analytics, common
from .api.routes import script as script_routes
from .api.routes import reports as reports_routes
from .api.routes import enterprise as enterprise_routes
from .api.routes import live_monitoring as live_monitoring_routes
from .knowledge_twin.api.routes import router as knowledge_router

logger = logging.getLogger(__name__)
load_environment()

def _get_allowed_origins() -> list[str]:
    """Read ALLOWED_ORIGINS from env; fall back to localhost dev ports only."""
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    if raw:
        return [o.strip() for o in raw.split(",") if o.strip()]
    return [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://localhost:8080",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "http://127.0.0.1:8080",
    ]

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        validate_gemini_key()
    except Exception as e:
        logger.error(str(e))
    logger.info("Starting Refactored Predictive Maintenance API")
    yield
    logger.info("Shutting down")

app = FastAPI(title="Predictive Maintenance API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_get_allowed_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload.router)
app.include_router(doe.router)
app.include_router(twin.router)
app.include_router(industrial.router)
app.include_router(live_monitoring_routes.router)
app.include_router(copilot.router)
app.include_router(compare.router)
app.include_router(agent.router)
app.include_router(analytics.router)
app.include_router(common.router)
# [BE1 #8] Extracted sub-routers from common.py
app.include_router(script_routes.router)
app.include_router(reports_routes.router)
app.include_router(enterprise_routes.router)
app.include_router(knowledge_router)

if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
