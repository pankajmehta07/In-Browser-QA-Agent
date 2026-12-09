"""Operator opt-in AI diagnostics. No settings writes and no automatic provider calls."""

import os

from fastapi import APIRouter, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from core.ai_service import AiError, get_ai_service


async def ai_error_response(request, error: AiError):
    headers = {"Retry-After": str(error.retry_after_seconds)} if error.retry_after_seconds is not None else {}
    return JSONResponse(status_code=error.status_code, headers=headers,
                        content={"status": "failed", "errorMessage": str(error), "ai": error.public()})


class AiRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def safe_validation(request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"status": "failed",
                    "errorMessage": "Send only explicit allowAI: true consent. Credentials belong in the service environment, not this request."})
        return safe_validation


router = APIRouter(prefix="/ai", tags=["AI diagnostics"], route_class=AiRoute)


def enabled():
    if os.getenv("ENABLE_AI_DIAGNOSTICS", "false").lower() != "true":
        raise HTTPException(status_code=403, detail="AI diagnostics are disabled by the operator")


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowAI: StrictBool

    @field_validator("allowAI")
    @classmethod
    def consent(cls, value):
        if not value:
            raise ValueError("Explicit provider consent is required")
        return value


class CheckReply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: StrictBool


@router.get("/status")
async def status():
    enabled()
    return await get_ai_service().status()


@router.post("/check")
async def check(body: CheckRequest):
    enabled()
    def confirmed(value):
        if value["ok"] is not True:
            raise ValueError("Provider did not confirm connection")
    result = await get_ai_service().generate("connection", {"request": "Return ok true."},
        CheckReply, output_limit=100, cache=False, validate=confirmed)
    return {"value": result.value, "metadata": result.metadata}
