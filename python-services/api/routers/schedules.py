import os
from uuid import UUID
from fastapi import APIRouter, Header, HTTPException
from api.routers.jobs import JobRoute, Confirmation
from core.jobs import JobSettings
from core.schedules import ScheduleRequest, enabled, public_schedule
from stores.schedule_store import ScheduleStore

router = APIRouter(prefix='/schedules', tags=['operator schedules'], route_class=JobRoute)


@router.get('/configuration')
async def configuration():
    return {'enabled': enabled(), 'target': os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')}


@router.get('')
async def listing():
    return [public_schedule(row) for row in await ScheduleStore(JobSettings.from_env()).list()]


@router.post('', status_code=201)
async def create(body: ScheduleRequest,
                 idempotency_key: str = Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_.:-]{1,128}$'),
                 expected_target: str = Header(alias='Expected-Target')):
    if not enabled(): raise HTTPException(403, 'Scheduled suites are disabled.')
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    if expected_target != target: raise HTTPException(409, 'The configured target changed; review before scheduling.')
    return public_schedule(await ScheduleStore(JobSettings.from_env()).create(body, idempotency_key, target))


@router.post('/{identity}/cancel')
async def cancel(identity: UUID, body: Confirmation):
    row = await ScheduleStore(JobSettings.from_env()).cancel(identity)
    if row is None: raise HTTPException(404, 'Schedule not found.')
    return public_schedule(row)
