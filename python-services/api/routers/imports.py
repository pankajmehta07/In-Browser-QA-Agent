import asyncio
import os
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from api.routers.jobs import JobRoute
from core.jobs import JobSettings
from core.reviewed_imports import decode_preview
from stores.reviewed_import_store import ReviewedImportStore

router = APIRouter(prefix='/imports', tags=['reviewed definitions'], route_class=JobRoute)


def enabled(): return os.getenv('ENABLE_REVIEWED_IMPORTS', 'false').lower() == 'true'


def store():
    if not enabled(): raise HTTPException(403, 'Reviewed imports are disabled.')
    return ReviewedImportStore(JobSettings.from_env())


class Upload(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    format: Literal['legacy', 'xlsx']
    source: str = Field(min_length=1, max_length=2800000)
    sourceTeam: str = Field(default='local', pattern=r'^[A-Za-z0-9_-]{1,80}$')


class Apply(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    confirm: StrictBool
    digest: str = Field(pattern=r'^[a-f0-9]{64}$')
    selected: list[int] = Field(min_length=1, max_length=100)


@router.get('/configuration')
async def configuration(): return {'enabled': enabled()}


@router.post('/preview')
async def preview_upload(body: Upload):
    repository = store()
    try: report = await asyncio.to_thread(decode_preview, body.source, body.format, body.sourceTeam)
    except Exception: raise HTTPException(422, 'Export is invalid, oversized, contains active content, or uses an unsupported schema.') from None
    staged = await repository.stage(report)
    return {'id': str(staged['id']), 'digest': report['digest'], 'expiresAt': staged['expires_at'].isoformat(), 'counts': report['counts'],
            'candidates': [{'index': index, 'sourceId': candidate['id'], 'definition': candidate['definition'],
                            'sourceRevision': candidate['sourceRevision'], 'archivedRevisions': len(candidate['history'])} for index, candidate in enumerate(report['candidates'])]}


@router.post('/{identity}/apply')
async def apply(identity: UUID, body: Apply):
    if not body.confirm: raise HTTPException(422, 'Confirm the selected definitions and archive semantics.')
    return {'items': await store().apply(identity, body.digest, body.selected), 'executed': False}
