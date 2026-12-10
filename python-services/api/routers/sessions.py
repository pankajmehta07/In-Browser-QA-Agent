"""Metadata/revocation only; plaintext authentication never crosses this API."""

import os
import secrets
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from core.target_sessions import SessionError, SessionSettings
from stores.session_store import SessionStore


router = APIRouter(prefix="/sessions", tags=["operator target sessions"])


async def operator_gate(request, call_next):
    from core.hosted_identity import hosted_gate, hosted_enabled, IdentityError
    try: hosted = hosted_enabled()
    except IdentityError: return JSONResponse({'errorMessage': 'Invalid hosted identity configuration.'}, status_code=503)
    if hosted:
        return await hosted_gate(request, call_next)
    protected = any(os.getenv(flag, "false").strip().lower() == "true" for flag in ("ENABLE_TARGET_SESSIONS", "ENABLE_BACKGROUND_JOBS", "ENABLE_SITE_ANALYSIS", "ENABLE_PAGE_AGENT", "ENABLE_VOICE_INPUT", "ENABLE_SCHEDULED_SUITES", "ENABLE_RUN_ARTIFACTS", "ENABLE_REVIEWED_IMPORTS"))
    if protected and request.url.path != "/health":
        token = os.getenv("SESSION_ADMIN_TOKEN", "")
        if len(token) < 32:
            return JSONResponse(status_code=503, content={"errorMessage": "Configure a strong SESSION_ADMIN_TOKEN before enabling target sessions or background jobs."})
        supplied = request.headers.get("authorization", "")
        if not secrets.compare_digest(supplied.encode(), ("Bearer " + token).encode()):
            return JSONResponse(status_code=401, headers={"WWW-Authenticate": "Bearer"},
                                content={"errorMessage": "An operator bearer token is required while target sessions or background jobs are enabled."})
    return await call_next(request)


async def session_error_response(request, error):
    return JSONResponse(status_code=409, content={"status": "needs_input", "errorMessage": str(error)})


@router.get("/status")
async def status():
    if os.getenv("ENABLE_TARGET_SESSIONS", "false").strip().lower() != "true":
        return JSONResponse(status_code=403, content={"errorMessage": "Target sessions are disabled."})
    return await SessionStore(SessionSettings.from_env()).status(os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/"))


@router.delete("/{reference}")
async def revoke(reference: UUID):
    store = SessionStore(SessionSettings.from_env())
    return {"revoked": await store.revoke(os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/"), str(reference))}
