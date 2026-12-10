"""Owned fixture server, zero-model smoke and explicitly consented live drafting."""
import argparse
import asyncio
import json
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from core.controlled_evaluation import FIXTURES, LIMITS, manifest, fingerprint, runtime_fingerprint, trial_matrix, read_json, digest


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == '/manifest':
            content, kind = json.dumps({'fingerprint': fingerprint(), 'applications': manifest()['applications']}).encode(), 'application/json'
        else:
            app = next((app for app in manifest()['applications'] if parsed.path == '/' + app['id']), None)
            bug = parse_qs(parsed.query).get('bug', [''])[0]
            if app is None or bug and bug not in app['bugs']: self.send_error(404); return
            content, kind = (FIXTURES / (app['id'] + '.html')).read_bytes(), 'text/html; charset=utf-8'
        self.send_response(200); self.send_header('Content-Type', kind); self.send_header('Cache-Control', 'no-store')
        self.send_header('X-BrowserQA-Fixtures', fingerprint()); self.end_headers(); self.wfile.write(content)

    def do_POST(self): self.send_error(405)
    def do_DELETE(self): self.send_error(405)
    def do_PUT(self): self.send_error(405)


@contextmanager
def environment(values):
    previous = {name: os.environ.get(name) for name in values}
    os.environ.update(values)
    try: yield
    finally:
        for name, value in previous.items():
            if value is None: os.environ.pop(name, None)
            else: os.environ[name] = value


async def smoke():
    from core.agent_browser import BrowserObserver
    server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    origin = f'http://127.0.0.1:{server.server_port}'
    results = []
    try:
        with environment({'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': origin, 'AGENT_ALLOW_LOOPBACK': 'true', 'SCAN_ALLOWED_ORIGINS': origin, 'SCAN_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': origin}):
            for app in manifest()['applications']:
                async with BrowserObserver(origin + '/' + app['id']) as browser:
                    await browser.visit(origin + '/' + app['id']); observed = await browser.observe()
                    initial_actions = browser.attempts
                    started = time.monotonic()
                    await browser.visit(origin + '/' + app['id']); await browser.observe()
                    results.append({'appId': app['id'], 'controls': len(observed['controls']),
                        'observationBytes': len(json.dumps(observed).encode()), 'attemptedActions': browser.attempts,
                        'restorationActions': browser.attempts - initial_actions, 'restorationLatencyMs': round((time.monotonic() - started) * 1000),
                        'restorationKind': 'root_revisit_not_branch_backtracking'})
        return {'synthetic': True, 'modelCalls': 0, 'liveModelTokens': 0, 'generalizationAccuracy': None,
                'fixtureFingerprint': fingerprint(), 'runtimeFingerprint': runtime_fingerprint(), 'applications': results}
    finally: server.shutdown(); server.server_close(); thread.join()


async def live(origin, records, limit, allow_ai, collect_only):
    if not allow_ai and not collect_only: raise ValueError('Live drafting requires --allow-live-ai; it can consume the existing provider allowance.')
    import httpx
    from core.agent_sessions import CreateSession, initial_session
    from core.jobs import JobSettings
    from core.job_worker import Worker
    from stores.agent_store import AgentStore
    from stores.job_store import JobStore
    from stores.db import close_pool
    if os.getenv('ENABLE_HOSTED_IDENTITY', 'false').lower() != 'false' or not os.getenv('DB_NAME', '').startswith('qa_eval_') or not os.getenv('JOB_SCOPE', '').startswith('evaluation_'):
        raise ValueError('Use a separate qa_eval_ database and evaluation_ scope, never a hosted or application database.')
    parsed = urlsplit(origin)
    if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port or parsed.path not in {'', '/'} or parsed.query or parsed.fragment or parsed.username:
        raise ValueError('Use the explicitly started owned loopback fixture server.')
    async with httpx.AsyncClient(timeout=5, trust_env=False, follow_redirects=False) as client:
        response = await client.get(origin.rstrip('/') + '/manifest')
        if response.status_code != 200 or response.json().get('fingerprint') != fingerprint(): raise ValueError('Fixture server does not match the frozen manifest.')
    jobs = JobStore(JobSettings.from_env()); store = AgentStore(jobs.settings)
    def confirm(connection):
        row = connection.execute('SELECT current_database() AS name').fetchone()
        if row['name'] != os.environ['DB_NAME'] or connection.execute('SELECT 1 FROM hosted_database_binding LIMIT 1').fetchone(): raise ValueError('Evaluation database confirmation failed.')
        if connection.execute('SELECT 1 FROM tests UNION ALL SELECT 1 FROM runs LIMIT 1').fetchone(): raise ValueError('Evaluation database contains application definitions/history.')
    await jobs._transaction(confirm)
    runtime, fixture = runtime_fingerprint(), fingerprint()
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=FIXTURES.parents[1], text=True).strip()
    dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=FIXTURES.parents[1], text=True).strip())
    rows = {row['trialId']: row for row in records}
    expected = trial_matrix()
    if any(identity not in {row['trialId'] for row in expected} for identity in rows): raise ValueError('Unknown trial IDs.')
    try:
        with environment({'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': origin, 'AGENT_ALLOW_LOOPBACK': 'true', 'SCAN_ALLOWED_ORIGINS': origin, 'SCAN_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': origin}):
            admitted = 0
            for item in expected:
                row = rows.get(item['trialId'])
                target = origin.rstrip('/') + '/' + item['appId'] + ('' if item['variant'] == 'clean' else '?bug=' + item['variant'])
                os.environ['TARGET_APP_URL'] = target
                if row is None:
                    if collect_only or admitted >= limit: continue
                    if await jobs._transaction(lambda connection: connection.execute("SELECT 1 FROM background_jobs WHERE scope=%s AND status IN ('queued','running','cancelling') LIMIT 1", (jobs.settings.scope,)).fetchone()):
                        raise ValueError('Finish/review existing evaluation work before admitting another trial.')
                    body = CreateSession(goal=item['goal'], mode='legacy' if item['mode'] == 'baseline' else 'llm', confirmPageRead=True,
                        allowAI=item['mode'] != 'baseline', options={**LIMITS, 'profile': 'planner_only' if item['mode'] != 'planner_critic' else 'planner_critic'})
                    session = await store.create('evaluation:' + item['trialId'], initial_session(body, target), target)
                    await Worker(jobs).run_once(); admitted += 1
                    row = {**item, 'sessionId': str(session['id']), 'evaluationScope': jobs.settings.scope}
                    rows[item['trialId']] = row
                if row.get('evaluationScope') != jobs.settings.scope: raise ValueError('Select the original evaluation scope for collection.')
                source = await store.get(row['sessionId'])
                if source is None or source['data']['goal'] != item['goal']: raise ValueError('Evaluation session is unavailable or changed.')
                cases = source['data']['cases']; executions = []
                children = await store.trials(source['id'])
                job = await jobs.get(source['id'])
                latency = (job['finished_at'] - job['started_at']).total_seconds() * 1000 if job.get('finished_at') and job.get('started_at') else 0
                for case in cases:
                    candidates = [trial for trial in children if trial['data']['trialOf']['caseId'] == case['id']
                        and trial['data']['trialOf']['revision'] == source['revision'] and digest(trial['data']['cases'][0]['draft']) == digest(case['draft'])]
                    chosen = candidates[-1] if candidates else None
                    if chosen:
                        child_job = await jobs.get(chosen['id'])
                        if child_job.get('started_at') and child_job.get('finished_at'): latency += (child_job['finished_at'] - child_job['started_at']).total_seconds() * 1000
                    executions.append({'caseId': case['id'], 'runId': str(chosen['id']) if chosen else None,
                        'status': (chosen['data'].get('trialResult') or {}).get('status', 'not_run') if chosen else 'not_run',
                        'actions': chosen['data']['actionCount'] if chosen else 0})
                usage = source['data']['usage']
                row.update(synthetic=False, fixtureFingerprint=fixture, runtimeFingerprint=runtime, resourceLimits=LIMITS,
                    commit=commit, dirty=dirty, status=source['data']['status'], budgetTokens=source['budget_tokens'],
                    inputTokens=sum(value.get('inputTokens', 0) for value in usage), outputTokens=sum(value.get('outputTokens', 0) for value in usage),
                    tokensEstimated=any(value.get('tokensEstimated', False) for value in usage),
                    modelCalls=sum(not value.get('cacheHit', False) for value in usage), latencyMs=latency,
                    discoveryActions=source['data']['actionCount'], actions=source['data']['actionCount'] + sum(value['actions'] for value in executions),
                    cases=[{'id': case['id'], 'draft': case['draft']} for case in cases], executions=executions)
                if source['data']['status'] != 'completed': break  # Preserve partial stage; never replay an uncertain action.
        return list(rows.values())
    finally: await close_pool()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['serve', 'smoke', 'draft', 'collect'])
    parser.add_argument('--port', type=int, default=5189); parser.add_argument('--origin', default='http://127.0.0.1:5189')
    parser.add_argument('--allow-live-ai', action='store_true'); parser.add_argument('--limit', type=int, choices=range(1, 6), default=1)
    parser.add_argument('--trials')
    args = parser.parse_args()
    if args.operation == 'serve':
        server = ThreadingHTTPServer(('127.0.0.1', args.port), FixtureHandler)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close()
        return 0
    try:
        from contextlib import redirect_stdout
        import sys
        with redirect_stdout(sys.stderr):
            result = asyncio.run(smoke()) if args.operation == 'smoke' else asyncio.run(live(args.origin,
                read_json(args.trials) if args.trials else [], args.limit, args.allow_live_ai, args.operation == 'collect'))
        print(json.dumps(result, indent=2, allow_nan=False)); return 0
    except Exception:
        print('Evaluation stopped; verify dedicated database, scope, frozen fixtures, consent and saved session status before retrying.'); return 1


if __name__ == '__main__': raise SystemExit(main())
