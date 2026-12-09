"""Read persisted scan evidence; submission uses the existing operator job queue."""

import os
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from api.routers.jobs import JobRoute
from core.jobs import JobSettings
from stores.scan_store import ScanStore
from core.site_scan import ScanPolicy, ScanBlocked, public_location
from core.ai_service import get_ai_service
from core.scan_review import review_scan, export_workbook


router = APIRouter(prefix="/site-analysis", tags=["operator site analysis"], route_class=JobRoute)


def configured_store():
    if os.getenv("ENABLE_SITE_ANALYSIS", "false").lower() != "true":
        raise HTTPException(status_code=403, detail="Site Analysis is disabled.")
    return ScanStore(JobSettings.from_env())


@router.get("")
async def list_scans(limit: int = Query(default=50, ge=1, le=100)):
    return await configured_store().list(limit)


@router.get("/configuration")
async def configuration():
    enabled = os.getenv("ENABLE_SITE_ANALYSIS", "false").lower() == "true"
    result = {"enabled": enabled, "ready": False, "target": None,
              "activeEnabled": enabled and os.getenv("ENABLE_ACTIVE_CHECKS", "false").lower() == "true",
              "reviewEnabled": enabled and os.getenv("ENABLE_SCAN_REVIEW", "false").lower() == "true"}
    if enabled:
        try:
            target = os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/")
            ScanPolicy.from_env(target)
            JobSettings.from_env()
            result.update(ready=True, target=public_location(target))
        except (ValueError, ScanBlocked):
            result["reason"] = "Review the configured target, authorized scan origins and worker settings."
    return result


@router.get("/{identity}")
async def detail(identity: UUID):
    row = await configured_store().get(identity)
    if row is None:
        raise HTTPException(status_code=404, detail="Scan evidence is not available yet. Check the job status.")
    return row


@router.get("/{identity}/workbook")
async def workbook(identity: UUID):
    row = await detail(identity)
    return Response(export_workbook(row), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="site-analysis-{identity}.xlsx"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    allowAI: bool
    expectedRevision: int = Field(ge=1)

    @field_validator("allowAI")
    @classmethod
    def explicit(cls, value):
        if value is not True:
            raise ValueError("Explicit provider consent is required")
        return value


@router.post("/{identity}/review")
async def review(identity: UUID, body: ReviewRequest):
    if os.getenv("ENABLE_SCAN_REVIEW", "false").lower() != "true":
        raise HTTPException(status_code=403, detail="Scan model review is disabled.")
    store = configured_store()
    row = await store.get(identity)
    if row is None:
        raise HTTPException(status_code=404, detail="Scan evidence is not available.")
    if row["revision"] != body.expectedRevision or row["report"].get("version") != 1:
        raise HTTPException(status_code=409, detail="Evidence changed or is unsupported. Reload and review before requesting analysis.")
    result = await review_scan(row, get_ai_service())
    if not await store.save_review(identity, body.expectedRevision, result):
        raise HTTPException(status_code=409, detail="Evidence changed during model review. Reload before accepting suggestions.")
    return result
