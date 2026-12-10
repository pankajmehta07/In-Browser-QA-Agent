"""Pinned unsaved case experiment; no model calls, selector guessing or target writes."""

import asyncio
import time
from core.agent_contracts import ExplorationLimit
from core.agent_drafts import trial_errors, inspection_step
from core.agent_frontier import state_by_id
from core.agent_grounding import ASSERTIONS, controls_by_ref
from core.agent_browser import StaleControlError


async def run_trial(agent):
    data, graph = agent.data, agent.data['graph']
    case = data['cases'][0]['draft']
    result = {'classification': 'experimental', 'applicationBugConfirmed': False, 'steps': [], 'status': 'blocked'}
    data['trialResult'] = result
    try:
        if trial_errors(case, graph, agent.job['payload']['target']):
            raise ExplorationLimit('draft_outside_anonymous_trial_scope')
        remaining = agent.row['expires_at'].timestamp() - time.time()
        if remaining <= 0: raise ExplorationLimit('time_limit')
        refs = controls_by_ref(graph)
        async with asyncio.timeout(remaining):
            await agent.reserve({'action': 'trial_initial_navigation'})
            async with agent.browser_factory(agent.job['payload']['target'], options=agent.options,
                                              before_dispatch=agent.dispatched) as browser:
                current = await agent.observed(browser, [])
                data['journal']['status'] = 'completed'
                await agent.save()
                first = next(step for phase in ('setupSteps', 'steps', 'assertions') for step in case[phase])
                required = state_by_id(graph, first['stateId'])
                if current['structuralKey'] != required['structuralKey']:
                    await agent.restore(browser, required)
                failed = False
                for phase in ('setupSteps', 'steps', 'assertions', 'cleanupSteps'):
                    if failed: break  # Optional cleanup never gets authority to mutate records.
                    for step in case[phase]:
                        current = state_by_id(graph, data['current'])
                        source = state_by_id(graph, step['stateId'])
                        if current['structuralKey'] != source['structuralKey']:
                            raise StaleControlError('Observed structure changed; this trial does not silently replan.')
                        control = refs[(step['stateId'], step['controlRef'])]
                        entry = {'phase': phase, 'action': step['action'], 'target': control['name'],
                                 'expected': step['value'], 'status': 'running'}
                        result['steps'].append(entry)
                        if step['action'] in ASSERTIONS:
                            await agent.reserve(step)
                            data['journal']['status'] = 'checking'
                            await agent.save()
                            try:
                                await browser.act(step, control)
                            except AssertionError:
                                entry.update(status='failed', actual='Observed page did not satisfy the predicate.')
                                failed = True
                            else: entry.update(status='passed', actual='Observed predicate satisfied.')
                            data['journal']['status'] = 'completed'
                        else:
                            permitted = inspection_step(step, control, agent.job['payload']['target'])
                            if await agent.interact(browser, source, permitted) is None:
                                raise ExplorationLimit('live_permission_denied')
                            entry.update(status='passed', actual='Permitted interaction completed and re-observed.')
                        data['cases'][0]['executed'] = True
                        await agent.save()
                        if failed: break
                result['status'] = 'failed' if failed else 'passed'
                data.update(status='completed', reason='experimental_trial_finished')
    except (ExplorationLimit, TimeoutError) as error:
        data.update(status='partial', reason=str(error) if isinstance(error, ExplorationLimit) else 'time_limit')
    except (StaleControlError, ValueError):
        data.update(status='partial', reason='observed_workflow_changed_review_required')
    except asyncio.CancelledError:
        raise
    except Exception:
        data.update(status='partial', reason='trial_outcome_uncertain_review_required')
    if data['status'] != 'completed':
        result['status'] = 'inconclusive'
    await agent.save()
    return {'operation': 'page_agent_trial', 'session_id': str(agent.job['id']),
            'status': result['status'], 'safe_to_retry': False}
