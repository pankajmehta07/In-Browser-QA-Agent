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
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', target)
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
