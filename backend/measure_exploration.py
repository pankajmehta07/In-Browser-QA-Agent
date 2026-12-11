"""Synthetic exploration accounting; never calls a model or external website.

Run: python -m backend.measure_exploration
These scripted graphs measure bookkeeping, not held-out generalization accuracy.
"""
import asyncio
import json
from unittest.mock import patch

from backend.tests.support_agent_exploration import Harness, Site, decide, offered, skipped_reasons


def policy():
    tried = set()
    def choose(payload, schema, ai):
        for state_id, control in offered(payload):
            key = state_id, control['id']
            if control.get('role') not in {'link', 'button'} or key in tried or control['name'] == 'Close': continue
            tried.add(key)
            intent = 'inspect_form' if control['name'].startswith('Add') else 'navigate'
            return decide('interact', state_id, control['id'], intent=intent)
        return decide('finish')
    return choose


async def measure(label, site, **options):
    harness = Harness(site=site, explorer=policy())
    with patch.dict('os.environ', {'AGENT_EVALUATION_NO_CACHE': '1'}):
        session = await harness.run(**options)
    calls = harness.ai.explore_calls()
    return {'measurement': 'synthetic_scripted_policy', 'scenario': label, 'status': session['status'],
        'explorerRequests': len(calls), 'payloadBytes': sum(c['bytes'] for c in calls),
        'attemptedInteractions': session.get('actionCount', 0),
        'restorationInteractions': session.get('actionCount', 0) - len(session['graph'].get('attempts', [])),
        'rootRevisits': sum(entry[0] == 'visit' for entry in harness.logs()),
        'states': sorted(s['id'] for s in session['graph']['states']),
        'formsInspected': sum(s['id'].startswith('add_') for s in session['graph']['states']),
        'stopReasons': skipped_reasons(session), 'liveModelTokens': None, 'generalizationAccuracy': None}


async def main():
    for label, site, depth in [('two forms', Site.standard(), 2), ('deeper branches', Site.standard(), 3), ('three branches', Site.hub(), 1)]:
        print(json.dumps(await measure(label, site, maxDepth=depth)))


if __name__ == '__main__':
    asyncio.run(main())
