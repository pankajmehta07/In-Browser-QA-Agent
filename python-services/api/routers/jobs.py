"""Opt-in operator queue API; submission never executes browser actions."""

import os
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, field_validator

from core.jobs import JobRequest, JobError, JobStorageError, JobSettings, public_job, submit
from core.saved_plan import SavedPlanNotFound
from stores.job_store import JobStore
from core.ai_service import AiError
from core.site_scan import ScanBlocked


class JobRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def safe_errors(request):
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(status_code=422, content={"errorMessage": "Review the job request, pinned selections, consent fields, ID and Idempotency-Key."})
            except SavedPlanNotFound:
                return JSONResponse(status_code=404, content={"errorMessage": "Selected test revision was not found."})
            except JobError as error:
                return JSONResponse(status_code=409, content={"errorMessage": str(error)})
            except JobStorageError as error:
                return JSONResponse(status_code=503, content={"errorMessage": str(error)})
            except ScanBlocked as error:
                return JSONResponse(status_code=403, content={"errorMessage": "Website check blocked: " + str(error), "code": str(error)})
            except ValueError:
                return JSONResponse(status_code=409, content={"errorMessage": "Review the pinned plan, variables, target and revision before submitting work."})
            except HTTPException as error:
                return JSONResponse(status_code=error.status_code, content={"errorMessage": error.detail})
            except AiError:
                raise
            except Exception:
                return JSONResponse(status_code=503, content={"errorMessage": "Job operation could not complete. Check job status before retrying."})
        return safe_errors


router = APIRouter(prefix="/jobs", tags=["operator background jobs"], route_class=JobRoute)


def configured_store():
    if os.getenv("ENABLE_BACKGROUND_JOBS", "false").strip().lower() != "true":
        raise HTTPException(status_code=403, detail="Background jobs are disabled.")
    return JobStore(JobSettings.from_env())


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: bool

    @field_validator("confirm")
    @classmethod
    def explicit(cls, value):
        if not value:
            raise ValueError("Explicit confirmation is required")
        return value


class ResumeRequest(Confirmation):
    skip_uncertain: bool = False


def require_job(row):
    if row is None:
        raise HTTPException(status_code=404, detail="Job not found.")
    return row


@router.post("", status_code=202)
async def create(body: JobRequest, response: Response,
                 idempotency_key: str = Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.:-]{1,128}$")):
    row = await submit(configured_store(), body, idempotency_key,
                       os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/"))
    response.headers["Location"] = f"/jobs/{row['id']}"
    return public_job(row, detail=True)


@router.get("")
async def list_jobs(limit: int = Query(default=50, ge=1, le=100)):
    return [public_job(row) for row in await configured_store().list(limit)]


@router.get("/{identity}")
async def detail(identity: UUID):
    return public_job(require_job(await configured_store().get(identity)), detail=True)


@router.post("/{identity}/cancel")
async def cancel(identity: UUID, body: Confirmation):
    return public_job(require_job(await configured_store().cancel(identity)), detail=True)


@router.post("/{identity}/resume", status_code=202)
async def resume(identity: UUID, body: ResumeRequest):
    store = configured_store()
    await store.recover()
    return public_job(require_job(await store.resume(identity, skip_uncertain=body.skip_uncertain)), detail=True)
