"""Read persisted scan evidence; submission uses the existing operator job queue."""

import os
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query

from api.routers.jobs import JobRoute
from core.jobs import JobSettings
from stores.scan_store import ScanStore


router = APIRouter(prefix="/site-analysis", tags=["operator site analysis"], route_class=JobRoute)


def configured_store():
    if os.getenv("ENABLE_SITE_ANALYSIS", "false").lower() != "true":
        raise HTTPException(status_code=403, detail="Site Analysis is disabled.")
    return ScanStore(JobSettings.from_env())


@router.get("")
async def list_scans(limit: int = Query(default=50, ge=1, le=100)):
    return await configured_store().list(limit)


@router.get("/{identity}")
async def detail(identity: UUID):
    row = await configured_store().get(identity)
    if row is None:
        raise HTTPException(status_code=404, detail="Scan evidence is not available yet. Check the job status.")
    return row
