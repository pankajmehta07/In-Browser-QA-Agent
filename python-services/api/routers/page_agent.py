"""Opt-in single-operator Page Agent sessions, isolated from published tests."""

import os
from uuid import UUID
from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import Field

from api.routers.jobs import JobRoute, Confirmation
from core.agent_browser import DiscoveryPolicy
from core.agent_contracts import Draft, public_url
from core.agent_sessions import CreateSession, initial_session, public_session
from core.jobs import JobSettings, JobConflict
from stores.agent_store import AgentStore
from core.adaptive_policy import Authorization
from core.agent_refinement import RefinementRequest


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
    result['adaptiveEnabled'] = enabled and os.getenv('ENABLE_ADAPTIVE_AGENT', 'false').lower() == 'true'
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


class DraftEdit(Confirmation):
    expectedRevision: int = Field(ge=1)
    draft: Draft


class DraftAction(Confirmation):
    expectedRevision: int = Field(ge=1)


@router.put('/{identity}/cases/{case_id}')
async def edit_case(identity: UUID, case_id: str, body: DraftEdit):
    row = await configured_store().edit_case(identity, case_id, body.expectedRevision, body.draft.model_dump())
    return public_session(row)


@router.post('/{identity}/cases/{case_id}/trial', status_code=202)
async def trial(identity: UUID, case_id: str, body: DraftAction,
                idempotency_key: str = Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_.:-]{1,128}$')):
    store = configured_store()
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    DiscoveryPolicy.from_env(target)
    row = await store.trial(identity, case_id, body.expectedRevision, idempotency_key, target)
    return public_session(row)


@router.get('/{identity}/trials')
async def trials(identity: UUID):
    store = configured_store()
    required(await store.get(identity))
    return [public_session(row, detail=False) for row in await store.trials(identity)]


@router.post('/{identity}/cases/{case_id}/publish')
async def publish(identity: UUID, case_id: str, body: DraftAction):
    store = configured_store()
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    DiscoveryPolicy.from_env(target)
    return await store.publish(identity, case_id, body.expectedRevision, target)


class AdaptiveAction(DraftAction):
    authorization: Authorization


@router.post('/{identity}/cases/{case_id}/adaptive', status_code=202)
async def adaptive(identity: UUID, case_id: str, body: AdaptiveAction,
                   idempotency_key: str = Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_.:-]{1,128}$')):
    store = configured_store()
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    body.authorization.approve(target)
    return public_session(await store.adaptive(identity, case_id, body.expectedRevision, idempotency_key,
                                               target, body.authorization.model_dump()))


@router.post('/{identity}/cases/{case_id}/refine', status_code=202)
async def refine(identity: UUID, case_id: str, body: RefinementRequest,
                 idempotency_key: str = Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_.:-]{1,128}$')):
    store = configured_store()
    target = os.getenv('TARGET_APP_URL', 'http://127.0.0.1:5173/')
    DiscoveryPolicy.from_env(target)
    return public_session(await store.refine(identity, case_id, body, idempotency_key, target))


@router.get('/{identity}/messages')
async def messages(identity: UUID):
    store = configured_store()
    required(await store.get(identity))
    return await store.messages(identity)
