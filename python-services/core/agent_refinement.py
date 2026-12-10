"""Conversation-local draft changes; no browser work or new conversation budget."""

import time
import asyncio
from pydantic import Field, model_validator
from core.agent_contracts import Strict, Draft
from core.agent_evidence import planning_payload
from core.agent_grounding import validate_draft
from core.ai_service import AiError


class RefinementRequest(Strict):
    confirm: bool
    expectedRevision: int = Field(ge=1)
    message: str = Field(min_length=1, max_length=2000)
    allowAI: bool = False
    goal: str | None = Field(default=None, min_length=1, max_length=2000)
    confirmGoalChange: bool = False

    @model_validator(mode='after')
    def consent(self):
        if not self.confirm or not self.allowAI or not self.message.strip():
            raise ValueError('Confirm bounded feedback and provider use.')
        if self.goal is not None and (not self.confirmGoalChange or not self.goal.strip()):
            raise ValueError('A goal change requires separate explicit confirmation.')
        return self


class RefinedDraft(Strict):
    draft: Draft
    summary: str = Field(min_length=1, max_length=800)


def refinement_evidence(graph, case):
    from core.agent_grounding import controls_by_ref
    refs = controls_by_ref(graph)
    if any(refs.get((step['stateId'], step['controlRef']), {}).get('type') == 'password' and step['value']
           for phase in ('setupSteps', 'steps', 'assertions', 'cleanupSteps') for step in case[phase]):
        raise ValueError('Credential steps require secure bindings, not provider refinement of literal values.')
    payload = planning_payload(graph, max_bytes=4500, evidence_ids=set(case['evidence']))
    offered = {(state['id'], control['id']) for state in payload['observations'] for control in state['controls']}
    required = {(step['stateId'], step['controlRef']) for phase in ('setupSteps', 'steps', 'assertions', 'cleanupSteps') for step in case[phase]}
    if not required <= offered:
        raise ValueError('Required draft targets exceed the refinement evidence ceiling; narrow the draft first.')
    return payload


async def _run_refinement(agent):
    data = agent.data
    source_id = data['refineOf']['sessionId']
    if data.get('stage') == 'applied':
        return {'operation': 'draft_refinement', 'session_id': str(agent.job['id']), 'status': 'applied', 'safe_to_retry': False}
    try:
        if time.time() >= agent.row['expires_at'].timestamp(): raise ValueError('Refinement deadline reached.')
        if data.get('refinement') is None:
            evidence = refinement_evidence(data['graph'], data['cases'][0]['draft'])
            offered = {(state['id'], c['id']) for state in evidence['observations'] for c in state['controls']}
            def validate(value):
                case = value['draft']
                errors = validate_draft(case, data['graph'], [{'id': 'user-goal', 'confirmed': True}], allow_hypothesis=True)
                if any((step['stateId'], step['controlRef']) not in offered for phase in ('setupSteps', 'steps', 'assertions', 'cleanupSteps') for step in case[phase]):
                    errors.append('Refinement used targets absent from the supplied evidence.')
                if errors: raise ValueError('Refinement must remain grounded in observed evidence.')
            agent.budget_source = source_id
            result = await agent.model('plan', {'operation': 'refine_draft', 'feedback': data['feedback'],
                'instruction': 'Revise only this selected draft using feedback and saved evidence. Preserve exact observed references; do not claim execution, change authorization, or invent business requirements.',
                'requestedGoal': data.get('requestedGoal'), 'draft': data['cases'][0]['draft'],
                'history': data.get('contextMessages', [])[-4:], 'evidence': evidence}, RefinedDraft, validate=validate)
            data['refinement'] = result
            data['stage'] = 'proposal'
            await agent.save()  # A failed apply never loses the model proposal.
        applied = await agent.store.apply_refinement(agent.job, agent.row['revision'], data['refinement'])
        if applied is None:
            data.update(status='partial', reason='source_revision_changed_review_proposal')
            await agent.save()
            return {'operation': 'draft_refinement', 'session_id': str(agent.job['id']), 'status': 'conflict', 'safe_to_retry': False}
        return {'operation': 'draft_refinement', 'session_id': str(agent.job['id']), 'status': 'applied', 'safe_to_retry': False}
    except AiError as error:
        data.update(status='partial', reason=error.code, retryAt=time.time() + (error.retry_after_seconds or 0))
    except ValueError:
        data.update(status='partial', reason='refinement_evidence_or_input_needs_review')
    await agent.save()
    return {'operation': 'draft_refinement', 'session_id': str(agent.job['id']), 'status': 'partial', 'safe_to_retry': False}


async def run_refinement(agent):
    remaining = agent.row['expires_at'].timestamp() - time.time()
    try:
        async with asyncio.timeout(max(0, remaining)):
            return await _run_refinement(agent)
    except TimeoutError:
        agent.data.update(status='partial', reason='refinement_time_limit')
        await agent.save()
        return {'operation': 'draft_refinement', 'session_id': str(agent.job['id']), 'status': 'partial', 'safe_to_retry': False}
