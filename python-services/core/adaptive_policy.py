"""Explicit runtime scope. A workflow profile alone never authorizes a request."""

import json
import re
from typing import Literal
from urllib.parse import urlsplit
from pydantic import Field, JsonValue, field_validator, model_validator

from core.agent_contracts import Strict, digest, public_url
from core.agent_grounding import ASSERTIONS, controls_by_ref, restoration_steps, validate_draft
from core.agent_inspection import inspection_reason
from core.site_scan import url_parts

HIGH_IMPACT = re.compile(r'payment|checkout|purchase|transfer|unsubscribe|logout|signout|delete|remove|publish|message|invite|\bsend\b', re.I)
SECRET = re.compile(r'password|secret|token|authorization|cookie|api.?key', re.I)


def exact_origin(value):
    parts, base = url_parts(value)
    if parts.path not in {'', '/'} or parts.query or parts.fragment:
        raise ValueError('Use an exact HTTP(S) origin.')
    return base


class RequestRule(Strict):
    endpoint: str = Field(max_length=2048)
    payload: dict[str, JsonValue] = Field(max_length=30)
    purpose: Literal['search', 'create']

    @model_validator(mode='after')
    def bounded(self):
        parts, _ = url_parts(self.endpoint)
        if parts.query or parts.fragment or '%' in parts.path or '..' in parts.path or HIGH_IMPACT.search(parts.path):
            raise ValueError('Request rules require a query-free unambiguous low-impact endpoint.')
        encoded = json.dumps(self.payload, ensure_ascii=True, allow_nan=False)
        def sensitive(value, depth=0):
            if depth > 10: return True
            if isinstance(value, dict): return any(SECRET.search(key) or sensitive(item, depth+1) for key, item in value.items())
            if isinstance(value, list): return any(sensitive(item, depth+1) for item in value)
            return isinstance(value, str) and bool(re.search(r'\b(?:gsk_|sk-)[\w-]+|Bearer\s+\S+', value))
        if len(encoded) > 16384 or sensitive(self.payload):
            raise ValueError('Keep exact request payloads bounded and free of credentials.')
        if any(not key or len(key) > 100 for key in self.payload): raise ValueError('Invalid request field.')
        return self


class Authorization(Strict):
    version: Literal[1] = 1
    profile: Literal['browse', 'workflow'] = 'browse'
    navigationOrigins: list[str] = Field(min_length=1, max_length=10)
    apiOrigins: list[str] = Field(default_factory=list, max_length=20)
    readPosts: list[RequestRule] = Field(default_factory=list, max_length=10)
    writes: list[RequestRule] = Field(default_factory=list, max_length=10)
    useSavedSession: bool = False

    @field_validator('navigationOrigins', 'apiOrigins')
    @classmethod
    def origins(cls, values): return list(dict.fromkeys(exact_origin(value) for value in values))

    @model_validator(mode='after')
    def bounded(self):
        if self.profile == 'browse' and self.writes: raise ValueError('Browsing cannot authorize writes.')
        if any(rule.purpose != 'search' for rule in self.readPosts) or any(rule.purpose != 'create' for rule in self.writes):
            raise ValueError('Read and creation rules cannot change purpose.')
        for rule in [*self.readPosts, *self.writes]:
            if url_parts(rule.endpoint)[1] not in self.navigationOrigins + self.apiOrigins:
                raise ValueError('Request endpoints must belong to explicitly declared origins.')
        endpoints = [rule.endpoint for rule in [*self.readPosts, *self.writes]]
        if len(set(endpoints)) != len(endpoints): raise ValueError('Endpoint rules must be unique.')
        return self

    def approve(self, target):
        import os
        from core.agent_browser import DiscoveryPolicy
        DiscoveryPolicy.from_env(target)
        allowed = {exact_origin(value.strip()) for value in os.getenv('AGENT_ALLOWED_ORIGINS', '').split(',') if value.strip()}
        if url_parts(target)[1] not in self.navigationOrigins or not set(self.navigationOrigins + self.apiOrigins) <= allowed:
            raise ValueError('An operator must approve every navigation and API origin.')
        if os.getenv('ENABLE_ADAPTIVE_AGENT', 'false').lower() != 'true':
            raise ValueError('Adaptive testing is disabled.')
        return self


def request_rule(scope, url, method, payload, *, write=False):
    if method != 'POST': return None
    rules = scope.writes if write else scope.readPosts
    return next((rule for rule in rules if url == rule.endpoint and digest(payload) == digest(rule.payload)), None)


def action_reason(scope, step, control, target):
    action = step['action']
    if control.get('type') in {'password', 'file', 'reset'}: return 'sensitive_control'
    if action in ASSERTIONS: return 'allowed'
    if control.get('disabled') or control.get('readonly'): return 'control_unavailable'
    if control.get('unnamed') or control.get('candidateOnly'): return 'ambiguous_control'
    if control.get('record') and not (control.get('tag') == 'a' and action == 'click'): return 'existing_record_protected'
    if HIGH_IMPACT.search(control.get('name', '')): return 'high_impact_control'
    if action == 'click' and control.get('tag') == 'a':
        try:
            if url_parts(control['href'])[1] not in scope.navigationOrigins: return 'origin_not_authorized'
        except ValueError: return 'malformed_destination'
    if action in {'type', 'clear', 'select', 'check', 'uncheck', 'set_range'} and not control.get('submit'):
        return 'allowed'
    if control.get('inForm') and (control.get('submit') and action == 'click' or action == 'press' and step['value'] == 'Enter'):
        endpoint = control.get('formAction', '')
        method = control.get('formMethod', '').lower()
        if method == 'get' and control.get('searchForm'): return 'allowed'
        if method == 'post' and any(rule.endpoint == endpoint for rule in [*scope.readPosts, *scope.writes]): return 'allowed'
        return 'form_request_not_authorized'
    for intent in ('navigate', 'inspect_form', 'inspect_options', 'dismiss'):
        if inspection_reason({**step, 'inspectionIntent': intent}, control, target) == 'allowed': return 'allowed'
    return 'action_not_authorized'


def bind_intent(intent, controls):
    choices = [control for control in controls if control.get('rawName', control.get('name')) == intent['name']
        and (not intent.get('role') or control['role'] == intent['role'])
        and (not intent.get('container') or intent['container'] == control.get('containerName', control.get('dialog', '')))]
    if len(choices) != 1: raise ValueError('Intent requires an exact unique freshly observed semantic control.')
    return choices[0]


def intent_from_draft(case, graph):
    errors = validate_draft(case, graph, [{'id': 'user-goal', 'confirmed': True}], allow_hypothesis=True)
    if errors or case.get('credentialRef'): raise ValueError('Resolve draft errors and credential prerequisites first.')
    refs = controls_by_ref(graph)
    bindings = {entry['name']: entry['value'] for entry in case['testData']}
    def convert(step):
        control = refs[(step['stateId'], step['controlRef'])]
        if step.get('recordBinding'): raise ValueError('Record edits and cleanup require proven fixture ownership; this version does not grant it.')
        name = control.get('rawName', control['name'])
        if name != control['name'] or control.get('record') and step['action'] not in ASSERTIONS:
            raise ValueError('Redacted targets and existing-record interactions cannot be rebound.')
        outcome_name = ''
        if step.get('recordOutcomeBinding'):
            outcome_name = bindings.get(step['recordOutcomeBinding'], '')
            if not outcome_name or '{{' in outcome_name: raise ValueError('A future outcome requires a concrete exact record name.')
        value = step['value']
        if step['action'] == 'select' and value.startswith('@option:'):
            options = [o for o in control.get('options', []) if o.get('ref') == value]
            if len(options) != 1: raise ValueError('Option is no longer observed.')
            value = options[0]['label']
        if '{{' in value: raise ValueError('Supply concrete non-secret data before authorizing the trial.')
        return {'action': step['action'], 'value': value, 'outcomeName': outcome_name,
            'target': {'name': name, 'role': control['role'], 'container': control.get('containerName', '')}}
    return {'format': 'test-intent-v1', 'name': case['name'], 'expected': case['expected'],
        'expectationSource': case['expectationSource'],
        'setupSteps': [convert(step) for step in [*restoration_steps(case, graph), *case['setupSteps']]],
        **{phase: [convert(step) for step in case[phase]] for phase in ('steps', 'assertions', 'cleanupSteps')}}
