"""Versioned anonymous discovery sessions; public data never contains private locators."""

from typing import Literal
from pydantic import Field, model_validator

from core.agent_contracts import AgentOptions, Strict, public_url
from core.agent_grounding import redacted


class CreateSession(Strict):
    goal: str = Field(min_length=1, max_length=2000)
    mode: Literal['legacy', 'llm'] = 'legacy'
    confirmPageRead: bool
    allowAI: bool = False
    options: AgentOptions = Field(default_factory=AgentOptions)

    @model_validator(mode='after')
    def consent(self):
        if not self.goal.strip() or not self.confirmPageRead or self.allowAI != (self.mode == 'llm'):
            raise ValueError('Confirm page reading and provider use separately for the selected mode.')
        if self.options.readPostPaths or self.options.screenshotConsent:
            raise ValueError('This version supports anonymous GET-only DOM evidence, not POST or image transmission.')
        return self


def initial_session(body, target):
    return {'format': 'agent-session-v1', 'request': body.model_dump(), 'target': public_url(target),
        'goal': redacted(body.goal), 'mode': body.mode, 'options': body.options.model_dump(),
        'stage': 'explore', 'status': 'queued', 'reason': None, 'current': None,
        'actionCount': 0, 'corrections': 0, 'correctionPending': False, 'staleRecoveries': 0,
        'modelExplorations': 0, 'acknowledgedActions': 0, 'journal': None, 'resumes': 0,
        'graph': {'states': [], 'edges': [], 'attempts': [], 'skipped': []},
        'cases': [], 'questions': [], 'usage': [], 'events': []}


def public_session(row, *, detail=True):
    data = row['data']
    result = {'id': str(row['id']), 'revision': row['revision'], 'jobStatus': row['job_status'],
        'goal': data['goal'], 'mode': data['mode'], 'stage': data['stage'], 'status': data['status'],
        'reason': data['reason'], 'actionCount': data['actionCount'], 'options': data['options'],
        'budgetTokens': row['budget_tokens'], 'explorerTokens': row['explorer_tokens'],
        'target': data['target'], 'caseCount': len(data['cases']), 'safeToReplay': False}
    result.update(operation=data.get('operation', 'discovery'), trialOf=data.get('trialOf'), trialResult=data.get('trialResult'))
    result.update(refineOf=data.get('refineOf'), refinement=data.get('refinement'))
    if detail:
        result.update(cases=data['cases'], questions=data['questions'], usage=data['usage'],
            evidenceDiagnostics=data.get('evidenceDiagnostics', []),
            authorization=data.get('authorization'), intentDigest=data.get('intentDigest'),
            events=data['events'], journal=({'status': data['journal']['status']} if data['journal'] else None),
            states=[{'id': state['id'], 'url': state['url'], 'title': state.get('title', ''),
                     'controlCount': len(state['controls']), 'metadata': state.get('observationMetadata', {})}
                    for state in data['graph']['states']],
            transitions=[{'from': edge['from'], 'to': edge['to']} for edge in data['graph']['edges']])
    return result
