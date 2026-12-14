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

from pydantic import ValidationError

from backend.agent_contracts import AgentOptions, digest, public_url
from backend.agent_state import AgentState
from backend.target_policy import assert_target_allowed


MAX_RECOVERY_ATTEMPTS = 3


class CliActionUncertain(ValueError):
    pass


class CliRecoveryExhausted(RuntimeError):
    pass


class CliBrowserUnavailable(RuntimeError):
    pass


class CliActionLimitReached(ValueError):
    pass


def now(): return datetime.now(timezone.utc).isoformat()

def failure_details(error, stage):
    # Classify locally; never persist raw provider/browser exceptions or prompts.
    text = str(error).lower()
    code, message, recommendation = "cli_execution_failed", "Native CLI execution failed.", "Review the recorded actions and approved scope before starting another run."
    if isinstance(error, CliActionUncertain):
        code, message, recommendation = "cli_action_uncertain", "Action completion is uncertain.", "Inspect the website and reconcile the recorded action before starting another run. It will not be replayed automatically."
    elif isinstance(error, CliRecoveryExhausted):
        code, message, recommendation = "cli_recovery_exhausted", "The CLI recovery limit was reached.", "Review the failed actions and page state. No remaining steps from the failed plan were executed."
    elif isinstance(error, CliBrowserUnavailable):
        code, message, recommendation = "cli_browser_disconnected", "The CLI browser or page became unavailable.", "Inspect any previous interactions before starting a new conversation. The browser will not be restarted or its actions replayed automatically."
    elif isinstance(error, CliActionLimitReached):
        code, message, recommendation = "cli_action_limit", "The CLI action limit was reached.", "Review partial results and split the task or adjust maxActions within the CLI ceiling. Increasing the token budget does not raise the action limit."
    elif isinstance(error, TimeoutError):
        code, message, recommendation = "cli_execution_timeout", "The CLI execution timed out.", "Review the timeout and last recorded action. The overall session timeout includes plan approval waits; uncertain interactions will not be replayed."
    elif stage == "configure":
        code, message, recommendation = "cli_provider_configuration", "The AI provider is not configured.", "Configure the existing AI provider in the API service, then start a new conversation."
    elif type(error).__name__ != "InvalidLlmResponseError" and "budget" in text and not any(hint in text for hint in ("429", "rate limit", "rate_limit", "ratelimit", "quota")):
        code, message, recommendation = "cli_budget_exhausted", "The CLI resource budget was exhausted.", "Review partial results and the configured session and daily limits."
    elif stage == "launch_browser":
        code, message, recommendation = "cli_browser_unavailable", "The browser runtime could not start.", "Install the Playwright Chromium browser and its system dependencies in the API environment."
    elif stage == "navigate":
        code, message, recommendation = "cli_target_unreachable", "The authorized target could not be opened.", "Check target availability, DNS, network access and origin or redirect restrictions."
    elif stage == "import_runtime":
        code, message, recommendation = "cli_runtime_unavailable", "The native CLI runtime could not be imported.", "Install both backend and python-services dependencies in the API environment."
    elif stage in {"planning", "judging"}:
        code, message, recommendation = "cli_provider_failure", "The AI planning or judging request failed.", "Check provider credentials, model availability, rate limits and service connectivity."
        if type(error).__name__ == "InvalidLlmResponseError":
            code, message, recommendation = "cli_llm_invalid_response", "The AI returned an unusable planning response.", "The generated response was rejected, not a browser action. Review the response diagnostics; increasing the session token budget does not correct invalid output."
            if "returned no completion choices" in text:
                code, message = "cli_llm_no_choices", "The AI returned no completion choices."
            elif "returned empty content" in text:
                code, message = "cli_llm_empty_content", "The AI returned no usable text."
                recommendation = "Check model support for visible JSON output and reasoning-token usage. No actions from the empty response were executed."
            elif "response was truncated" in text:
                code, message = "cli_llm_truncated", "The AI response reached its per-response output limit."
                recommendation = "Use shorter plans or review the model's completion and reasoning-token allowance. The session budget is a separate limit."
            elif "returned invalid json" in text:
                code, message = "cli_llm_invalid_json", "The AI response was not valid JSON."
                recommendation = "The model must return one complete JSON object, not prose or incomplete JSON. Repeated invalid output should be addressed in model or structured-output configuration, not by replaying actions."
            elif "response schema validation failed" in text:
                code, message = "cli_llm_invalid_schema", "The AI response did not match the supported action or response format."
                recommendation = "Check model adherence to supported action names, required fields and value types. Unsupported actions are not executed; do not loosen validation to accept them."
            elif "final summary must have kind" in text:
                code, message = "cli_llm_invalid_summary", "The AI returned an invalid final summary."
                recommendation = "A final response must use answer or done with an empty steps list. No additional actions are permitted after the execution budget is reached."
        elif any(hint in text for hint in ("401", "invalid api key", "invalid_api_key", "authenticationerror")):
            code, message, recommendation = "cli_provider_authentication", "The AI provider rejected authentication.", "Check the configured provider API key in the API service; do not paste it into the conversation."
        elif any(hint in text for hint in ("429", "rate limit", "rate_limit", "ratelimit")):
            code, message, recommendation = "cli_provider_rate_limit", "The AI provider rate limit was reached.", "Wait for the provider cooldown before starting a new conversation; previous actions will not be replayed."
        elif "quota" in text:
            code, message, recommendation = "cli_provider_quota", "The AI provider quota was reached.", "Review the provider quota and reset time; this is separate from the application token budget."
        elif any(hint in text for hint in ("model_not_found", "model not found", "model does not exist")):
            code, message, recommendation = "cli_provider_model_unavailable", "The configured AI model is unavailable.", "Check the existing model configuration and provider account access."
    elif stage == "incomplete":
        code, message, recommendation = "cli_incomplete", "The CLI stopped without a verified final outcome.", "Review partial evidence; no successful completion has been claimed."
    failure: dict[str, object] = {"code": code, "stage": stage, "errorType": type(error).__name__,
                                  "message": message, "recommendation": recommendation}
    if code == "cli_llm_invalid_schema" and isinstance(error.__cause__, ValidationError):
        fields = {'answer', 'done', 'test', 'browse', 'kind', 'steps', 'sources',
                  'action', 'target', 'value', 'scope', 'role', 'name', 'goto',
                  'click', 'type', 'check_visible', 'check_contains', 'wait_for_change'}
        failure['responseIssues'] = [
            {'field': '.'.join(str(part) if isinstance(part, int) or part in fields else '[unrecognized field]'
                              for part in issue['loc']),
             'code': issue['type']}
            for issue in error.__cause__.errors(include_input=False, include_context=False, include_url=False)[:5]
        ]
    return failure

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
        self.approved_input_refs = []
        self.live_inputs = {}
        self.done = False
        self.stopped = False
        self.private_inputs = set()
        self.execution_state = None
        self.page = None
        self.browser_lost = False
    def bind_page(self, page):
        self.page = page
        page.on('crash', self.on_browser_lost)
        page.on('close', self.on_browser_lost)
        browser = getattr(page.context, 'browser', None)
        if browser is not None:
            browser.on('disconnected', self.on_browser_lost)
    def on_browser_lost(self, *_):
        self.browser_lost = True
        pending = self.agent.pending.get(self.row['id'])
        if pending and not pending[2].done():
            pending[2].set_exception(CliBrowserUnavailable())
    def ensure_browser(self):
        if self.page is None:
            return
        browser = self.page.context.browser
        if self.browser_lost or self.page.is_closed() or (browser is not None and not browser.is_connected()):
            raise CliBrowserUnavailable()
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
        self.ensure_browser()
    async def stage(self, stage):
        await self.checkpoint()
        self.row['stage'] = stage
        await self.agent.save(self.row)
    async def observation(self, url, title, count):
        await self.checkpoint()
        self.row.update(stage='planning', currentUrl=public_url(url), pageTitle=title[:200])
        event(self.row, 'observation', f'Native CLI observed {count} controls on {title[:150] or "the current page"}.')
        await self.agent.save(self.row)
    async def sensitive_input(self, step):
        if self.page is None:
            return True
        from playwright.async_api import Error as PlaywrightError
        from core.resolver import resolve_scope
        try:
            root = await resolve_scope(self.page, getattr(step, 'scope', None))
            field = root.get_by_label(step.target)
            if await field.count() != 1:
                event(self.row, 'diagnostic', 'An input could not be uniquely inspected. Its value will remain masked until explicitly revealed.')
                return True
            return await field.evaluate("""element => {
                const hints = [element.type, element.autocomplete, element.name, element.id,
                    element.getAttribute("aria-label"),
                    ...[...element.labels || []].map(label => label.textContent)].join(" ");
                return element.type === "password" ||
                    /password|passcode|secret|token|api[-_ ]?key|cc-(number|csc)/i.test(hints) ||
                    /\\b(pass|pin|otp|cvv|cvc|ssn)\\b/i.test(hints);
            }""")
        except (PlaywrightError, ValueError):
            event(self.row, 'diagnostic', 'Input sensitivity inspection failed. Its value will remain masked until explicitly revealed.')
            return True
    async def review(self, steps, review):
        await self.checkpoint()
        raw = [step_data(step) for step in steps]
        self.private_inputs.update(str(step['value']) for step in raw if step.get('action') == 'type' and step.get('value'))
        display_steps, input_refs = [], []
        for step, data in zip(steps, raw):
            display = self.public(safe_step(data))
            reference = None
            if data['action'] == 'type':
                reference = str(uuid.uuid4())
                self.live_inputs[reference] = {
                    'value': data.get('value', ''), 'sensitive': await self.sensitive_input(step),
                }
                display['inputRef'] = reference
            display_steps.append(display)
            input_refs.append(reference)
        identity = str(uuid.uuid4()); fingerprint = digest(raw)
        future = asyncio.get_running_loop().create_future()
        self.agent.pending[self.row['id']] = (identity, fingerprint, future, review.status)
        self.row.update(status='waiting_for_user', stage='review', pending={
            'id': identity, 'kind': 'cli_review', 'sessionId': self.row['id'], 'text': 'Review the native CLI plan before execution.',
            'planDigest': fingerprint, 'steps': display_steps,
            'review': {'status': review.status, 'reason': self.redact(review.reason)[:1500],
                       'issues': [self.redact(item)[:500] for item in review.issues[:10]]}})
        if self.row.get('nativeRecovery'):
            self.row['nativeRecovery']['status'] = 'awaiting_approval'
        event(self.row, 'agent', 'The CLI proposer and judge have finished this plan. No plan actions run until you approve.')
        await self.agent.save(self.row)
        self.agent.changed.setdefault(self.row['id'], asyncio.Event()).set()
        try: decision, feedback = await future
        finally: self.agent.pending.pop(self.row['id'], None)
        self.approved = raw if decision == 'approve' else []
        self.approved_input_refs = input_refs if self.approved else []
        if not self.approved:
            for reference in input_refs:
                self.live_inputs.pop(reference, None)
        self.stopped = decision == 'stop'
        self.row.update(status='running', pending=None, stage='executing' if self.approved else 'planning')
        await self.agent.save(self.row)
        return decision, feedback
    async def before_action(self, step):
        await self.checkpoint()
        self.execution_state = None
        raw = step_data(step)
        navigation = raw['action'] == 'goto' and urlsplit(raw.get('target', '')).scheme in {'http', 'https'}
        if navigation and origin(raw['target']) != origin(self.row['targetUrl']):
            raise ValueError('Navigation leaves the authorized origin.')
        if not self.approved or self.approved.pop(0) != raw:
            raise ValueError('The action differs from the approved plan.')
        reference = self.approved_input_refs.pop(0) if self.approved_input_refs else None
        if raw['action'] in {'click', 'type', 'press'} and re.search(r'\b(pay|payment|purchase|transfer|send money|publish|send email)\b', raw.get('target', ''), re.I):
            raise ValueError('High-impact operations are not supported in the CLI web mode.')
        if self.row['actionCount'] >= self.row['options']['maxActions']: raise CliActionLimitReached('CLI action budget reached.')
        self.row['actionCount'] += 1
        self.row.update(stage='executing', pendingAction=self.public(safe_step(raw)))
        if reference is not None:
            self.row['pendingAction']['inputRef'] = reference
        if self.row.get('nativeRecovery'):
            self.row['nativeRecovery']['status'] = 'executing'
        self.agent.write_permits[self.row['id']] = not navigation
        await self.agent.save(self.row)
    async def execute_step(self, page, step, attempted_clicks):
        from parser.step_runner import ACTION_EXECUTION_STATE, ActionExecutionState, run_steps
        self.execution_state = ActionExecutionState()
        token = ACTION_EXECUTION_STATE.set(self.execution_state)
        try:
            return await run_steps(page, [step], allow_llm_fallback=False, attempted_clicks=attempted_clicks)
        finally:
            ACTION_EXECUTION_STATE.reset(token)
    async def recover(self, message):
        self.approved = []
        self.approved_input_refs = []
        self.row.update(pendingAction=None, stage='planning')
        recovery = self.row.setdefault('nativeRecovery', {
            'attempts': 0, 'limit': MAX_RECOVERY_ATTEMPTS,
        })
        if recovery['attempts'] >= MAX_RECOVERY_ATTEMPTS:
            recovery.update(status='exhausted', message='Recovery stopped after three attempts. Review the failed actions.')
            event(self.row, 'recovery', recovery['message'])
            await self.agent.save(self.row)
            raise CliRecoveryExhausted()
        recovery.update(attempts=recovery['attempts'] + 1, status='replanning', message=message)
        event(self.row, 'recovery', f'Recovery {recovery["attempts"]}/{MAX_RECOVERY_ATTEMPTS}: {message}')
        await self.agent.save(self.row)
    async def observation_failed(self):
        self.ensure_browser()
        await self.recover('Page evidence could not be read. Retrying observation before proposing another plan.')
    async def invalid_response(self, error):
        failure = failure_details(error, self.row['stage'])
        failures = self.row.setdefault('nativeResponseFailures', [])
        failures.append(failure)
        del failures[:-4]
        event(self.row, 'diagnostic', f'{failure["code"]}: {failure["message"]}')
        await self.agent.save(self.row)
    async def action_blocked(self):
        await self.after_action({'result': {
            **(self.row.get('pendingAction') or {}), 'status': 'failed',
        }})
    async def after_action(self, action):
        self.agent.write_permits[self.row['id']] = False
        result = self.public(safe_step(action['result']))
        pending = self.row.get('pendingAction') or {}
        if pending.get('inputRef') and pending.get('action') == result['action'] == 'type' and pending.get('target') == result.get('target'):
            result['inputRef'] = pending['inputRef']
        navigation = (pending.get('action') == result['action'] == 'goto'
            and pending.get('target') == result.get('target')
            and urlsplit(result.get('target', '')).scheme in {'http', 'https'})
        if action.get('url_after'):
            self.row['currentUrl'] = public_url(action['url_after'])
        execution = self.execution_state
        if execution is not None:
            result['dispatchStarted'] = execution.dispatch_started
            if execution.error_type:
                result['errorType'] = execution.error_type
        read_only = navigation or result['action'] in {'check_visible', 'check_contains', 'wait_for_change'}
        pre_dispatch = execution is not None and not execution.dispatch_started
        if result['status'] != 'passed' and navigation:
            error = str(action['result'].get('error', '')).lower()
            if 'timeout' in error or 'timed out' in error:
                result.update(failureKind='navigation_timeout', diagnostic='Navigation timed out. The agent can reconsider from fresh page evidence.')
            elif 'err_blocked' in error:
                result.update(failureKind='navigation_blocked', diagnostic='Navigation was blocked. Check origin or redirect restrictions before approving another route.')
            else:
                result.update(failureKind='navigation_failed', diagnostic='Navigation failed. The agent can reconsider another observed route; no submission is replayed.')
        elif result['status'] != 'passed':
            if read_only:
                result.update(failureKind='observation_failed', diagnostic='The check or wait failed. The agent will re-observe before proposing another plan.')
            elif pre_dispatch:
                result.update(failureKind='action_not_dispatched', diagnostic='The interaction did not start. Remaining plan steps were discarded; a new plan requires approval.')
            else:
                result.update(failureKind='action_uncertain', diagnostic='The interaction may have started. Execution stopped without automatically repeating it.')
        self.row['nativeActions'].append(result)
        event(self.row, 'execution', f'{result["action"]} {result.get("target", "")} : {result["status"]}')
        try:
            self.ensure_browser()
        except CliBrowserUnavailable:
            result.update(failureKind='browser_disconnected', diagnostic='The browser or page became unavailable. No automatic restart or replay will occur.')
            if read_only or pre_dispatch:
                self.row['pendingAction'] = None
            raise
        if result['status'] != 'passed' and not read_only and not pre_dispatch:
            self.row['uncertainAction'] = True
            await self.agent.save(self.row)
            raise CliActionUncertain('Action completion is uncertain; no automatic replay is permitted.')
        self.row['pendingAction'] = None
        if result['status'] != 'passed':
            await self.recover(result['diagnostic'])
        else:
            if self.row.get('nativeRecovery'):
                self.row['nativeRecovery']['status'] = 'resumed'
            await self.agent.save(self.row)
    async def finish(self, response):
        self.done = True
        if self.row.get('nativeRecovery'):
            self.row['nativeRecovery']['status'] = 'finished'
        self.row['summary'] = self.redact(response.answer or 'Native CLI finished.')[:4000]
        self.row['nativeOutcome'] = {'kind': response.kind, 'sources': [public_url(url) for url in response.sources]}


class NativeCliAgent:
    def __init__(self, store, ai):
        self.store, self.ai = store, ai
        self.tasks, self.pending, self.changed, self.write_permits = {}, {}, {}, {}
        self.interactions = {}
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
        settings = AgentOptions.model_validate({'tokenBudget': 500000, **(options or {})}).model_dump()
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
    async def input_value(self, identity, reference, reveal_sensitive=False):
        row = await self.store.get_record('page_agent', identity)
        if not row or row.get('agentMode') != 'native_cli':
            raise LookupError('CLI conversation not found.')
        hook = self.interactions.get(identity)
        if hook is None or row['status'] not in {'running', 'waiting_for_user'}:
            raise ValueError('Live input values are no longer available. Saved conversation history remains redacted.')
        entry = hook.live_inputs.get(reference)
        if entry is None:
            raise LookupError('This input is no longer available for the current CLI plan.')
        result: dict[str, object] = {'sensitive': entry['sensitive']}
        if not entry['sensitive'] or reveal_sensitive:
            result['value'] = entry['value']
        return result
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
        self.interactions[identity] = hook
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
            row.update(status='interrupted' if row.get('pendingAction') or isinstance(error, CliBrowserUnavailable) else 'failed', pending=None,
                nativeFailure=failure, error=failure['message'])
            if row.get('pendingAction'):
                row['uncertainAction'] = True
        finally:
            hook.live_inputs.clear()
            self.interactions.pop(identity, None)
            if row.get('nativeRecovery') and row['status'] in {'cancelled', 'interrupted', 'failed'} and row['nativeRecovery']['status'] != 'exhausted':
                row['nativeRecovery']['status'] = 'stopped'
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
            hook.bind_page(session.page)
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
