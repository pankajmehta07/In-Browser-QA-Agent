"""Immutable intent, fresh DOM binding and fenced per-action adaptive experiments."""

import asyncio
import time
from core.adaptive_browser import AdaptiveBrowser
from core.adaptive_policy import Authorization, bind_intent
from core.agent_contracts import digest, ExplorationLimit
from core.agent_browser import StaleControlError
from core.agent_grounding import ASSERTIONS


async def run_adaptive(agent):
    data = agent.data
    scope = Authorization.model_validate(data['authorization']).approve(agent.job['payload']['target'])
    intent = data['testIntent']
    fingerprint = data['intentDigest']
    if digest(intent) != fingerprint: raise ValueError('The pinned test intent changed.')
    result = {'classification': 'experimental', 'applicationBugConfirmed': False, 'status': 'inconclusive',
              'intentDigest': fingerprint, 'steps': [], 'rebindings': 0, 'network': [], 'blocked': {}}
    data['trialResult'] = result
    browser = None
    try:
        if data.get('journal') and data['journal']['status'] in {'reserved', 'dispatched'}:
            raise ExplorationLimit('uncertain_action_no_replay')
        saved_state = None
        if scope.useSavedSession:
            from core.target_sessions import load_session
            saved_state = await load_session(agent.job['payload']['target'])
        remaining = agent.row['expires_at'].timestamp() - time.time()
        if remaining <= 0: raise ExplorationLimit('time_limit')
        async with asyncio.timeout(remaining):
            await agent.reserve({'action': 'adaptive_initial_navigation', 'intentDigest': fingerprint})
            async with AdaptiveBrowser(agent.job['payload']['target'], authorization=scope.model_dump(),
                options=agent.options, before_dispatch=agent.dispatched, saved_state=saved_state) as browser:
                current = await agent.observed(browser, [])
                data['journal']['status'] = 'completed'; await agent.save()
                failed = False
                for phase in ('setupSteps', 'steps', 'assertions', 'cleanupSteps'):
                    if failed: break
                    for step in intent[phase]:
                        if digest(data['testIntent']) != fingerprint: raise ExplorationLimit('intent_changed')
                        while True:
                            try: control = bind_intent(step['target'], current['controls']); break
                            except ValueError:
                                if result['rebindings'] >= 3: raise ExplorationLimit('runtime_binding_limit')
                                result['rebindings'] += 1
                                await agent.reserve({'action': 'observe_rebinding', 'intentDigest': fingerprint})
                                current = await agent.observed(browser, [])
                                data['journal']['status'] = 'completed'; await agent.save()
                        runtime = {key: step[key] for key in ('action', 'value')}
                        if step.get('outcomeName'):
                            runtime.update(recordOutcomeBinding='explicit_outcome', boundOutcomeName=step['outcomeName'])
                        entry = {'phase': phase, 'action': step['action'], 'target': control['name'],
                                 'expected': step['value'], 'status': 'running', 'stateId': current['id']}
                        result['steps'].append(entry)
                        await agent.reserve({**runtime, 'stateId': current['id'], 'controlRef': control['id'], 'intentDigest': fingerprint})
                        before = current['id']
                        try:
                            await browser.act(runtime, control)
                        except AssertionError:
                            entry.update(status='failed', actual='Observed predicate did not match the immutable expectation.')
                            failed = True
                        else:
                            entry.update(status='passed', actual='Freshly bound permitted step completed.')
                        current = await agent.observed(browser, [])
                        if step['action'] not in ASSERTIONS:
                            data['graph']['edges'].append({'from': before, 'to': current['id'],
                                'action': {**runtime, 'stateId': before, 'controlRef': control['id'], 'intentDigest': fingerprint}})
                        data['journal']['status'] = 'completed'
                        result['network'] = browser.gateway.receipts[-20:]
                        result['blocked'] = dict(browser.gateway.blocked)
                        if result['blocked'].get('post_redirect_outcome_uncertain') or result['blocked'].get('transport_unavailable'):
                            raise ExplorationLimit('request_outcome_uncertain_no_replay')
                        await agent.save()
                        if failed: break
                result['status'] = 'failed' if failed else 'passed'
                data.update(status='completed', reason='adaptive_experiment_finished')
    except (ExplorationLimit, TimeoutError) as error:
        data.update(status='partial', reason=str(error) if isinstance(error, ExplorationLimit) else 'time_limit')
    except (ValueError, StaleControlError):
        data.update(status='partial', reason='runtime_scope_or_identity_changed')
    except asyncio.CancelledError:
        raise
    except Exception:
        data.update(status='partial', reason='runtime_outcome_uncertain_no_replay')
    if browser:
        result['network'] = browser.gateway.receipts[-20:]
        result['blocked'] = dict(browser.gateway.blocked)
        result['connection'] = {'authenticationRequired': any(item['status'] in {401, 403} for item in browser.gateway.responses),
            'responses': browser.gateway.responses[-30:], 'coverage': 'partial'}
        if data['status'] == 'partial' and result['connection']['authenticationRequired']:
            data['reason'] = 'target_authentication_required'
    if result['steps'] and result['steps'][-1]['status'] == 'running':
        result['steps'][-1].update(status='inconclusive', actual='The step did not establish a completed outcome.')
    await agent.save()
    return {'operation': 'adaptive_trial', 'session_id': str(agent.job['id']), 'status': result['status'], 'safe_to_retry': False}
