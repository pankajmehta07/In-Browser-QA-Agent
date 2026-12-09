import asyncio
import json
import os
from uuid import UUID
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictBool
from api.routers.jobs import JobRoute
from core.run_artifacts import ArtifactError, read_artifact, comparable, compare_png
from stores.run_store import get_run_by_id

router = APIRouter(prefix='/artifacts', tags=['private run evidence'], route_class=JobRoute)


async def result(identity):
    if os.getenv('ENABLE_RUN_ARTIFACTS', 'false').lower() != 'true': raise HTTPException(403, 'Run artifacts are disabled.')
    row = await get_run_by_id(str(identity))
    if row is None: raise HTTPException(404, 'Run artifact is unavailable.')
    value = row.get('result_json', {})
    return json.loads(value) if isinstance(value, str) else value


async def content(value, kind):
    try: return await asyncio.to_thread(read_artifact, value.get('artifacts', {}).get(kind), os.getenv('RUN_ARTIFACT_ROOT', ''))
    except ArtifactError: raise HTTPException(404, 'Run artifact is unavailable or changed.') from None


@router.get('/{identity}/{kind}')
async def download(identity: UUID, kind: str):
    if kind not in {'trace', 'final'}: raise HTTPException(404, 'Unknown artifact.')
    data = await content(await result(identity), kind)
    trace = kind == 'trace'
    return Response(data, media_type='application/zip' if trace else 'image/png', headers={
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; sandbox",
        'Content-Disposition': f'attachment; filename="run-{identity}.zip"' if trace else f'inline; filename="run-{identity}.png"'})


class Comparison(BaseModel):
    model_config = ConfigDict(extra='forbid')
    baselineRunId: UUID
    currentRunId: UUID
    confirm: StrictBool


@router.post('/compare')
async def compare(body: Comparison):
    if not body.confirm: raise HTTPException(422, 'Confirm the selected reference and current run.')
    first, second = await result(body.baselineRunId), await result(body.currentRunId)
    try:
        comparable(first, second)
        report = await asyncio.to_thread(compare_png, await content(first, 'final'), await content(second, 'final'))
    except ArtifactError as error: raise HTTPException(422, str(error)) from None
    return {**report, 'baselineRunId': str(body.baselineRunId), 'currentRunId': str(body.currentRunId)}
