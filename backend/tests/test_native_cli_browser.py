"""Real Chromium and the native CLI loop; only proposer/judge responses are fixtures."""
import asyncio
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from backend.tests.test_page_agent import MemoryStore


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv('QA_RUN_CLI_BROWSER') != '1', reason='Explicit local Chromium verification')
async def test_real_cli_loop_waits_for_review_then_observes_and_executes(monkeypatch):
    from backend.native_cli import NativeCliAgent, native
    module, _ = native()
    from parser.natural_language import InstructionResponse
    from parser.models import PlanReview
    class Handler(BaseHTTPRequestHandler):
        posts = 0
        def do_POST(self):
            Handler.posts += 1
            self.send_response(204); self.end_headers()
        def do_GET(self):
            body = b'<title>Local CLI fixture</title><button onclick="this.nextElementSibling.hidden=false">Reveal result</button><h1 hidden>Result ready</h1><script>fetch("/forbidden",{method:"POST"}).catch(()=>{})</script>'
            self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers(); self.wfile.write(body)
        def log_message(self, *_args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    target = f'http://127.0.0.1:{server.server_port}'
    monkeypatch.delenv('AGENT_ALLOWED_ORIGINS', raising=False)
    monkeypatch.delenv('OIDC_ISSUER', raising=False)
    monkeypatch.setenv('AGENT_ALLOW_LOOPBACK', 'true')
    model = AsyncMock(side_effect=[(InstructionResponse(kind='test', steps_json='[{"action":"click","target":"Reveal result"},{"action":"check_visible","target":"Result ready"}]'), {}),
        (InstructionResponse(kind='done', answer='Result ready was observed.'), {})])
    monkeypatch.setattr(module, 'respond_to_instruction', model)
    monkeypatch.setattr(module, 'judge_plan', AsyncMock(return_value=PlanReview(status='approved', reason='Observed local controls')))
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key='fixture-not-a-provider-key'))
    row = await agent.create(target, 'Reveal and verify the result', True, False, {'timeoutSeconds': 60})
    try:
        pending = await agent.advance(row['id'])
        assert pending['status'] == 'waiting_for_user', pending
        assert not pending['nativeActions']
        assert Handler.posts == 0
        assert pending['blockedRequests'][0]['method'] == 'POST'
        prompt = pending['pending']
        task = agent.tasks[row['id']]
        await agent.respond(row['id'], prompt['id'], {'decision': 'approve', 'planDigest': prompt['planDigest']})
        await asyncio.wait_for(task, 40)
        final = await agent.get(row['id'])
        assert final['status'] == 'completed', final
        assert [a['status'] for a in final['nativeActions']] == ['passed', 'passed']
        assert final['actionCount'] == 3
        assert model.await_count == 2
        assert Handler.posts == 0
    finally:
        await agent.shutdown()
        await asyncio.to_thread(server.shutdown)
        server.server_close(); thread.join(timeout=2)


@pytest.mark.asyncio
@pytest.mark.skipif(os.getenv('QA_RUN_CLI_BROWSER') != '1', reason='Explicit local Chromium verification')
async def test_cli_replans_failed_get_without_replaying_or_losing_plan_approval(monkeypatch):
    from backend.native_cli import NativeCliAgent, native
    module, _ = native()
    from parser.natural_language import InstructionResponse
    from parser.models import PlanReview
    class Handler(BaseHTTPRequestHandler):
        posts = 0
        def do_POST(self):
            Handler.posts += 1
            self.send_response(204); self.end_headers()
        def do_GET(self):
            if self.path == '/unavailable':
                self.connection.shutdown(2); self.connection.close(); return
            body = (b'<title>Navigation fixture</title><a href="/unavailable">Unavailable route</a>'
                b'<a href="/working">Working route</a><h1>Result ready</h1>')
            self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers(); self.wfile.write(body)
        def log_message(self, *_args): pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    target = f'http://127.0.0.1:{server.server_port}'
    monkeypatch.delenv('AGENT_ALLOWED_ORIGINS', raising=False)
    monkeypatch.delenv('OIDC_ISSUER', raising=False)
    monkeypatch.setenv('AGENT_ALLOW_LOOPBACK', 'true')
    model = AsyncMock(side_effect=[
        (InstructionResponse(kind='test', steps_json='[{"action":"goto","target":"'+target+'/unavailable"}]'), {}),
        (InstructionResponse(kind='test', steps_json='[{"action":"goto","target":"'+target+'/working"}]'), {}),
        (InstructionResponse(kind='test', steps_json='[{"action":"check_visible","target":"Result ready"}]'), {}),
        (InstructionResponse(kind='done', answer='Recovered through the observed working route.'), {})])
    monkeypatch.setattr(module, 'respond_to_instruction', model)
    monkeypatch.setattr(module, 'judge_plan', AsyncMock(return_value=PlanReview(status='approved', reason='Observed route')))
    agent = NativeCliAgent(MemoryStore(), SimpleNamespace(api_key='fixture-not-a-provider-key'))
    row = await agent.create(target, 'Verify a working route', True, False, {'timeoutSeconds': 60})
    try:
        first = await agent.advance(row['id']); prompt = first['pending']; task = agent.tasks[row['id']]
        await agent.respond(row['id'], prompt['id'], {'decision': 'approve', 'planDigest': prompt['planDigest']})
        async def next_review(previous_id):
            while not task.done():
                current = await agent.store.get_record('page_agent', row['id'])
                if current.get('pending') and current['pending']['id'] != previous_id: return current
                await asyncio.sleep(.01)
            raise AssertionError(await agent.get(row['id']))
        second = await asyncio.wait_for(next_review(prompt['id']), 20)
        assert not second.get('uncertainAction') and second['pendingAction'] is None
        assert len(second['nativeActions']) == 1 and second['nativeActions'][0]['status'] == 'failed'
        assert second['nativeActions'][0]['diagnostic']
        next_prompt = second['pending']
        await agent.respond(row['id'], next_prompt['id'], {'decision': 'approve', 'planDigest': next_prompt['planDigest']})
        third = await asyncio.wait_for(next_review(next_prompt['id']), 20)
        assert [a['status'] for a in third['nativeActions']] == ['failed', 'passed']
        final_prompt = third['pending']
        await agent.respond(row['id'], final_prompt['id'], {'decision': 'approve', 'planDigest': final_prompt['planDigest']})
        await asyncio.wait_for(task, 20)
        final = await agent.get(row['id'])
        assert final['status'] == 'completed', final
        assert [a['status'] for a in final['nativeActions']] == ['failed', 'passed', 'passed']
        assert final['actionCount'] == 4 and model.await_count == 4 and Handler.posts == 0
    finally:
        await agent.shutdown()
        await asyncio.to_thread(server.shutdown)
        server.server_close(); thread.join(timeout=2)
