"""Opt-in single-operator Page Agent sessions, isolated from published tests."""

import os
from uuid import UUID
from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict

from api.routers.jobs import JobRoute, Confirmation
from core.agent_browser import DiscoveryPolicy
from core.agent_contracts import public_url
from core.agent_sessions import CreateSession, initial_session, public_session
from core.jobs import JobSettings, JobConflict
from stores.agent_store import AgentStore


router = APIRouter(prefix='/page-agent', tags=['operator page agent'], route_class=JobRoute)


def configured_store():
    if os.getenv('ENABLE_PAGE_AGENT', 'false').lower() != 'true':
        raise HTTPException(status_code=403, detail='Page Agent is disabled.')
    return AgentStore(JobSettings.from_env())


def required(row):
    if not row: raise HTTPException(status_code=404, detail='Page Agent session not found.')
    return row


@router.get('/configuration')
async def configuration():
    enabled = os.getenv('ENABLE_PAGE_AGENT', 'false').lower() == 'true'
    result = {'enabled': enabled, 'ready': False, 'target': None, 'profile': 'anonymous_read_only'}
    if enabled:
        try:
            target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
            DiscoveryPolicy.from_env(target)
            JobSettings.from_env()
            result.update(ready=True, target=public_url(target))
        except ValueError:
            result['reason'] = 'Review authorized origins, literal-loopback permission and worker configuration.'
    return result


@router.post('', status_code=202)
async def create(body: CreateSession, response: Response,
                 idempotency_key: str = Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_.:-]{1,128}$'),
                 expected_target: str = Header(alias='Expected-Target')):
    store = configured_store()
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    DiscoveryPolicy.from_env(target)
    if expected_target != public_url(target): raise JobConflict('Target changed; reload configuration and confirm scope.')
    row = await store.create(idempotency_key, initial_session(body, target), target)
    response.headers['Location'] = f"/page-agent/{row['id']}"
    return public_session(row)


@router.get('')
async def list_sessions(limit: int = Query(default=50, ge=1, le=100)):
    return [public_session(row, detail=False) for row in await configured_store().list(limit)]


@router.get('/{identity}')
async def detail(identity: UUID):
    return public_session(required(await configured_store().get(identity)))


@router.post('/{identity}/cancel')
async def cancel(identity: UUID, body: Confirmation):
    store = configured_store()
    required(await store.get(identity))
    # Inherited queue cancellation, not a deletion of observations or drafts.
    from stores.job_store import JobStore
    await JobStore.cancel(store, identity)
    return public_session(required(await store.get(identity)))


class ContinueRequest(Confirmation):
    acknowledgeUncertain: bool = False


@router.post('/{identity}/resume', status_code=202)
async def resume(identity: UUID, body: ContinueRequest):
    store = configured_store()
    await store.recover()
    return public_session(required(await store.resume(identity, acknowledge=body.acknowledgeUncertain)))
