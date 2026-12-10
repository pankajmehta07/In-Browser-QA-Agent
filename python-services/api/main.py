from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.routers import health, tests, runs, approvals, instructions, audit, compat, ai, sessions, jobs, site_analysis, page_agent, voice, schedules, artifacts, imports, identity
from core.ai_service import AiError
from core.target_sessions import SessionError
from stores.db import get_pool, close_pool
from utils.logger import log_info, log_success


@asynccontextmanager
async def lifespan(app: FastAPI):
    # startup
    log_info("Starting API...")
    await get_pool()
    log_success("API ready.")
    yield
    # shutdown
    log_info("Shutting down API...")
    await close_pool()
    log_info("Shutdown complete.")


app = FastAPI(
    title="QA Agent",
    description="Playwright automation and accessibility audit API.",
    version="1.0.0",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(tests.router)
app.include_router(runs.router)
app.include_router(approvals.router)
app.include_router(instructions.router)
app.include_router(audit.router)
app.include_router(compat.router)
app.include_router(ai.router)
app.include_router(sessions.router)
app.include_router(jobs.router)
app.include_router(site_analysis.router)
app.include_router(page_agent.router)
app.include_router(voice.router)
app.include_router(schedules.router)
app.include_router(artifacts.router)
app.include_router(imports.router)
app.include_router(identity.router)
app.middleware("http")(sessions.operator_gate)
app.add_exception_handler(AiError, ai.ai_error_response)
app.add_exception_handler(SessionError, sessions.session_error_response)
