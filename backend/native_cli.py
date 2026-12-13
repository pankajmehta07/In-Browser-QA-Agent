"""The native CLI loop in Page Agent, with explicit web review and shared budgets."""
import asyncio
import copy
import importlib
import re
import sys
import uuid
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from backend.agent_contracts import AgentOptions, digest, public_url
from backend.agent_state import AgentState
from backend.target_policy import assert_target_allowed


def now(): return datetime.now(timezone.utc).isoformat()

def failure_details(error, stage):
    # Classify locally; never persist raw provider/browser exceptions or prompts.
    text = str(error).lower()
    code, message, recommendation = "cli_execution_failed", "Native CLI execution failed.", "Review the recorded actions and approved scope before starting another run."
    if stage == "configure":
        code, message, recommendation = "cli_provider_configuration", "The AI provider is not configured.", "Configure the existing AI provider in the API service, then start a new conversation."
    elif "budget" in text and not any(hint in text for hint in ("429", "rate limit", "rate_limit", "ratelimit", "quota")):
        code, message, recommendation = "cli_budget_exhausted", "The CLI resource budget was exhausted.", "Review partial results and the configured session and daily limits."
    elif stage == "launch_browser":
        code, message, recommendation = "cli_browser_unavailable", "The browser runtime could not start.", "Install the Playwright Chromium browser and its system dependencies in the API environment."
    elif stage == "navigate":
        code, message, recommendation = "cli_target_unreachable", "The authorized target could not be opened.", "Check target availability, DNS, network access and origin or redirect restrictions."
    elif stage == "import_runtime":
        code, message, recommendation = "cli_runtime_unavailable", "The native CLI runtime could not be imported.", "Install both backend and python-services dependencies in the API environment."
    elif stage in {"planning", "judging"}:
        code, message, recommendation = "cli_provider_failure", "The AI planning or judging request failed.", "Check provider credentials, model availability, rate limits and service connectivity."
        if any(hint in text for hint in ("401", "invalid api key", "invalid_api_key", "authenticationerror")):
            code, message, recommendation = "cli_provider_authentication", "The AI provider rejected authentication.", "Check the configured provider API key in the API service; do not paste it into the conversation."
        elif any(hint in text for hint in ("429", "rate limit", "rate_limit", "ratelimit")):
            code, message, recommendation = "cli_provider_rate_limit", "The AI provider rate limit was reached.", "Wait for the provider cooldown before starting a new conversation; previous actions will not be replayed."
        elif "quota" in text:
            code, message, recommendation = "cli_provider_quota", "The AI provider quota was reached.", "Review the provider quota and reset time; this is separate from the application token budget."
        elif any(hint in text for hint in ("model_not_found", "model not found", "model does not exist")):
            code, message, recommendation = "cli_provider_model_unavailable", "The configured AI model is unavailable.", "Check the existing model configuration and provider account access."
    elif stage == "incomplete":
        code, message, recommendation = "cli_incomplete", "The CLI stopped without a verified final outcome.", "Review partial evidence; no successful completion has been claimed."
    return {"code": code, "stage": stage, "errorType": type(error).__name__,
            "message": message, "recommendation": recommendation}

def origin(url):
    part = urlsplit(url)
    return part.scheme, part.hostname, part.port or (443 if part.scheme == 'https' else 80)
def native():
    path = str(Path(__file__).resolve().parents[1] / 'python-services')
    if path not in sys.path: sys.path.insert(0, path)
    return importlib.import_module('cli.run'), importlib.import_module('core.browser')
def step_data(step): return asdict(step) if is_dataclass(step) else dict(vars(step))
def safe_step(step):
    value = dict(step)
    if value.get('action') == 'type': value['value'] = '[private input]'
    value.pop('error', None)
    return value
def event(row, kind, text):
    row['events'].append({'id': str(uuid.uuid4()), 'kind': kind, 'text': text, 'createdAt': now()})
    del row['events'][:-200]


class CliBudgetStore:
    def __init__(self, store, session): self.store, self.session = store, session
    async def reserve(self, scope, task, model, tokens, budget):
        reservation = await AgentState(self.store).reserve(self.session, tokens, budget)
        return {**reservation, 'task': task, 'model': model}
    async def settle(self, identity, *, status, input_tokens, output_tokens, charged_tokens, estimated, error_code=None):
        await AgentState(self.store).settle(identity, None if estimated else charged_tokens)
        key = 'cli:' + identity['id']
        if await self.store.get_record('ai_usage', key): return
        await self.store.put_record('ai_usage', key, {'id': key, 'task': identity['task'], 'model': identity['model'],
            'createdAt': now(), 'inputTokens': input_tokens, 'outputTokens': output_tokens,
            'budgetTokens': charged_tokens, 'estimated': estimated, 'status': status})


class CliInteraction:
    def __init__(self, agent, session):
        self.agent, self.row = agent, session
        self.approved = []
        self.done = False
        self.stopped = False
        self.private_inputs = set()
    def redact(self, value):
        text = str(value)
        for private in sorted(self.private_inputs, key=len, reverse=True):
            text = text.replace(private, '[private input]')
        return text
    def public(self, value):
        if isinstance(value, dict): return {key: self.public(item) for key, item in value.items()}
        if isinstance(value, list): return [self.public(item) for item in value]
        return self.redact(value) if isinstance(value, str) else value
    async def checkpoint(self):
        current = await self.agent.store.get_record('page_agent', self.row['id'])
        if not current or current['status'] in {'cancelled', 'interrupted'}: raise asyncio.CancelledError()
    async def stage(self, stage):
        await self.checkpoint()
        self.row['stage'] = stage
        await self.agent.save(self.row)
    async def observation(self, url, title, count):
        await self.checkpoint()
        self.row.update(stage='planning', currentUrl=public_url(url), pageTitle=title[:200])
        event(self.row, 'observation', f'Native CLI observed {count} controls on {title[:150] or "the current page"}.')
        await self.agent.save(self.row)
    async def review(self, steps, review):
        await self.checkpoint()
        raw = [step_data(step) for step in steps]
        self.private_inputs.update(str(step['value']) for step in raw if step.get('action') == 'type' and step.get('value'))
        identity = str(uuid.uuid4()); fingerprint = digest(raw)
        future = asyncio.get_running_loop().create_future()
        self.agent.pending[self.row['id']] = (identity, fingerprint, future, review.status)
        self.row.update(status='waiting_for_user', stage='review', pending={
            'id': identity, 'kind': 'cli_review', 'text': 'Review the native CLI plan before execution.',
            'planDigest': fingerprint, 'steps': [self.public(safe_step(step)) for step in raw],
            'review': {'status': review.status, 'reason': self.redact(review.reason)[:1500],
                       'issues': [self.redact(item)[:500] for item in review.issues[:10]]}})
        event(self.row, 'agent', 'The CLI proposer and judge have finished this plan. No plan actions run until you approve.')
        await self.agent.save(self.row)
        self.agent.changed.setdefault(self.row['id'], asyncio.Event()).set()
        try: decision, feedback = await future
        finally: self.agent.pending.pop(self.row['id'], None)
        self.approved = raw if decision == 'approve' else []
        self.stopped = decision == 'stop'
        self.row.update(status='running', pending=None, stage='executing' if self.approved else 'planning')
        await self.agent.save(self.row)
        return decision, feedback
    async def before_action(self, step):
        await self.checkpoint()
        raw = step_data(step)
        navigation = raw['action'] == 'goto' and urlsplit(raw.get('target', '')).scheme in {'http', 'https'}
        if navigation and origin(raw['target']) != origin(self.row['targetUrl']):
            raise ValueError('Navigation leaves the authorized origin.')
        if not self.approved or self.approved.pop(0) != raw:
            raise ValueError('The action differs from the approved plan.')
        if raw['action'] in {'click', 'type', 'press'} and re.search(r'\b(pay|payment|purchase|transfer|send money|publish|send email)\b', raw.get('target', ''), re.I):
            raise ValueError('High-impact operations are not supported in the CLI web mode.')
        if self.row['actionCount'] >= self.row['options']['maxActions']: raise ValueError('CLI action budget reached.')
        self.row['actionCount'] += 1
        self.row.update(stage='executing', pendingAction=self.public(safe_step(raw)))
        self.agent.write_permits[self.row['id']] = not navigation
        await self.agent.save(self.row)
    async def after_action(self, action):
        self.agent.write_permits[self.row['id']] = False
        result = self.public(safe_step(action['result']))
        pending = self.row.get('pendingAction') or {}
        navigation = (pending.get('action') == result['action'] == 'goto'
            and pending.get('target') == result.get('target')
            and urlsplit(result.get('target', '')).scheme in {'http', 'https'})
        if action.get('url_after'):
            self.row['currentUrl'] = public_url(action['url_after'])
        if result['status'] != 'passed' and navigation:
            error = str(action['result'].get('error', '')).lower()
            if 'timeout' in error or 'timed out' in error:
                result.update(failureKind='navigation_timeout', diagnostic='Navigation timed out. The agent can reconsider from fresh page evidence.')
            elif 'err_blocked' in error:
                result.update(failureKind='navigation_blocked', diagnostic='Navigation was blocked. Check origin or redirect restrictions before approving another route.')
            else:
                result.update(failureKind='navigation_failed', diagnostic='Navigation failed. The agent can reconsider another observed route; no submission is replayed.')
        self.row['nativeActions'].append(result)
        event(self.row, 'execution', f'{result["action"]} {result.get("target", "")} : {result["status"]}')
        if result['status'] != 'passed' and not navigation and result['action'] not in {'check_visible', 'check_contains', 'wait_for_change'}:
            self.row['uncertainAction'] = True
            await self.agent.save(self.row)
            raise ValueError('Action completion is uncertain; no automatic replay is permitted.')
        self.row['pendingAction'] = None
        if result['status'] != 'passed' and navigation:
            self.row['stage'] = 'planning'
        await self.agent.save(self.row)
    async def finish(self, response):
        self.done = True
        self.row['summary'] = self.redact(response.answer or 'Native CLI finished.')[:4000]
        self.row['nativeOutcome'] = {'kind': response.kind, 'sources': [public_url(url) for url in response.sources]}


class NativeCliAgent:
    def __init__(self, store, ai):
        self.store, self.ai = store, ai
        self.tasks, self.pending, self.changed, self.write_permits = {}, {}, {}, {}
        self.capacity = asyncio.Semaphore(2)
    async def save(self, row):
        current = await self.store.get_record('page_agent', row['id'])
        if not current or current['status'] == 'cancelled': raise asyncio.CancelledError()
        row['updatedAt'] = now()
        await self.store.put_record('page_agent', row['id'], copy.deepcopy(row))
    async def create(self, target, goal, authorized, use_saved_session, options):
        target = await assert_target_allowed(target)
        if not authorized: raise ValueError('Explicit authorization of the target website is required for CLI execution.')
        if use_saved_session: raise ValueError('Use existing Page Agent modes for saved credentials; CLI web mode starts an anonymous browser.')
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 1500: raise ValueError('Describe the goal in 1-1500 characters.')
        settings = AgentOptions.model_validate(options or {}).model_dump()
        settings['maxActions'] = min(30, settings['maxActions'])
        row = {'id': str(uuid.uuid4()), 'targetUrl': target, 'goal': goal.strip(), 'agentVersion': 4,
            'agentMode': 'native_cli', 'status': 'queued', 'stage': 'observe', 'createdAt': now(), 'updatedAt': now(),
            'events': [], 'cases': [], 'controls': [], 'states': [], 'coverage': {'status': 'partial'},
            'pending': None, 'pendingAction': None, 'nativeActions': [], 'actionCount': 0, 'options': settings,
            'useSavedSession': False}
        event(row, 'user', goal.strip())
        from backend.job_scopes import origin_scope
        row['executionScopes'] = [origin_scope(target)]
        event(row, 'agent', 'Native CLI mode uses the existing proposer, stronger judge and fresh-page execution loop. Every interaction plan requires approval.')
        await self.store.put_record('page_agent', row['id'], row)
        return row
    async def get(self, identity):
        row = await self.store.get_record('page_agent', identity)
        if row and row['status'] in {'running', 'waiting_for_user'} and identity not in self.tasks:
            row.update(status='interrupted', pending=None, error='The CLI browser runtime was lost. Its actions will not be replayed; inspect the website before starting a new conversation.')
            await self.store.put_record('page_agent', identity, row)
        return row
    async def advance(self, identity):
        row = await self.store.get_record('page_agent', identity)
        if not row: raise LookupError('Conversation not found.')
        if identity in self.tasks: return row
        if row['status'] != 'queued': return await self.get(identity)
        if len(self.tasks) >= 8: raise ValueError('Too many active CLI conversations. Finish or cancel an existing conversation.')
        self.changed[identity] = asyncio.Event()
        self.tasks[identity] = asyncio.create_task(self.run(row))
        await self.changed[identity].wait()
        return await self.store.get_record('page_agent', identity)
    async def respond(self, identity, prompt_id, answer):
        entry = self.pending.get(identity)
        if not entry or entry[0] != prompt_id: raise ValueError('The CLI prompt changed or its browser runtime is unavailable. Do not replay it.')
        if entry[2].done(): raise ValueError('The CLI prompt already changed.')
        if not isinstance(answer, dict) or answer.get('planDigest') != entry[1]: raise ValueError('The CLI plan changed; reload it before approval.')
        decision = answer.get('decision')
        if decision not in {'approve', 'stop', 'revise'}: raise ValueError('Choose approve, stop or revise.')
        if decision == 'approve' and entry[3] == 'rejected' and answer.get('overrideRejected') is not True:
            raise ValueError('Explicitly acknowledge the judge rejection before overriding it.')
        feedback = str(answer.get('feedback', '')).strip()
        if decision == 'revise' and not 1 <= len(feedback) <= 1500: raise ValueError('Provide revision feedback in 1-1500 characters.')
        row = await self.store.get_record('page_agent', identity)
        if not row or row['status'] != 'waiting_for_user': raise ValueError('The CLI prompt already changed.')
        row.update(status='running', pending=None, stage='executing' if decision == 'approve' else 'planning')
        await self.save(row)
        entry[2].set_result((decision, feedback))
        return row
    async def cancel(self, identity):
        task = self.tasks.get(identity)
        if task:
            task.cancel(); await asyncio.gather(task, return_exceptions=True)
        row = await self.store.get_record('page_agent', identity)
        if row:
            row.update(status='interrupted' if row.get('pendingAction') else 'cancelled', pending=None)
            await self.store.put_record('page_agent', identity, row)
        return row
    async def shutdown(self):
        await asyncio.gather(*(self.cancel(identity) for identity in list(self.tasks)))
    async def run(self, row):
        identity = row['id']; hook = CliInteraction(self, row)
        try:
            async with self.capacity:
                await asyncio.wait_for(self.execute(row, hook), timeout=row['options']['timeoutSeconds'])
            if hook.stopped:
                row.update(status='cancelled', pending=None)
            elif hook.done:
                row.update(status='completed', stage='done', pending=None)
            else:
                row['stage'] = 'incomplete'
                raise ValueError('No verified final outcome.')
        except asyncio.CancelledError:
            row.update(status='interrupted' if row.get('pendingAction') else 'cancelled', pending=None)
        except Exception as error:
            failure = failure_details(error, row['stage'])
            row.update(status='interrupted' if row.get('pendingAction') else 'failed', pending=None,
                nativeFailure=failure, error=failure['message'])
            if row.get('pendingAction'):
                row['uncertainAction'] = True
        finally:
            row['updatedAt'] = now()
            if await self.store.get_record('page_agent', identity): await self.store.put_record('page_agent', identity, copy.deepcopy(row))
            self.pending.pop(identity, None); self.write_permits.pop(identity, None)
            self.changed[identity].set(); self.tasks.pop(identity, None)
    async def execute(self, row, hook):
        row['stage'] = 'configure'
        if not getattr(self.ai, 'api_key', ''): raise ValueError('Configure the existing AI provider before using CLI mode.')
        row['stage'] = 'import_runtime'
        module, browser = native()
        from core.ai_accounting import ACCOUNTING_STORE
        from utils.logger import LOG_REDACTOR
        accounting = ACCOUNTING_STORE.set(CliBudgetStore(self.store, row))
        logging = LOG_REDACTOR.set(lambda _message: 'Native CLI event (details available in the authorized conversation).')
        session = None
        try:
            # Reuse native origin/redirect/WebSocket/service-worker protections,
            # but start with empty storage rather than any saved credentials.
            row['stage'] = 'launch_browser'
            parts = urlsplit(row['targetUrl'])
            session = await browser.launch_browser(headless=True,
                allowed_origin=f'{parts.scheme}://{parts.netloc}')
            async def guard(route):
                request = route.request
                try:
                    if origin(request.url) != origin(row['targetUrl']): raise ValueError('origin_not_authorized')
                    await assert_target_allowed(request.url)
                    if request.method not in {'GET', 'HEAD', 'OPTIONS'} and not self.write_permits.get(row['id']): raise ValueError('write_not_approved')
                    await route.fallback()
                except Exception:
                    blocked = row.setdefault('blockedRequests', [])
                    if len(blocked) < 100: blocked.append({'method': request.method, 'url': public_url(request.url), 'reason': 'Request outside the active approved scope.'})
                    await route.abort()
            await session.page.context.route('**/*', guard)
            async def cancel_download(download): await download.cancel()
            session.page.on('download', cancel_download)
            row.update(status='running', stage='navigate')
            await self.save(row)
            row['actionCount'] += 1
            row['pendingAction'] = {'action': 'goto', 'target': public_url(row['targetUrl'])}
            await self.save(row)
            if not await browser.navigate_to(session.page, row['targetUrl'], raise_errors=True): raise ValueError('Target could not be opened.')
            row['pendingAction'] = None
            await self.save(row)
            await module.process_natural_language_instruction(session, row['goal'], False,
                conversation_history=[], session_state={}, interaction=hook)
        finally:
            self.write_permits[row['id']] = False
            try:
                if session: await browser.close_browser(session)
            finally:
                ACCOUNTING_STORE.reset(accounting); LOG_REDACTOR.reset(logging)
