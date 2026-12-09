import asyncio
import io
import os
import unittest
import wave
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient
from tests.ai_fixtures import MemoryAiStore


def audio(seconds=1):
    output = io.BytesIO()
    with wave.open(output, 'wb') as writer:
        writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(16000)
        writer.writeframes(b'\0\0' * int(seconds * 16000))
    return output.getvalue()


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    def service(self, handler, **env):
        from core.ai_service import AiService, AiSettings
        with patch.dict(os.environ, {'GROQ_API_KEY': 'test-only-key', **env}, clear=True):
            settings = AiSettings.from_env()
        self.store = MemoryAiStore()
        return AiService(settings, self.store, transport=httpx.MockTransport(handler))

    async def test_transcript_is_preview_only_redacted_and_not_cached(self):
        from core.voice import transcribe
        calls = []
        async def respond(request):
            calls.append(request)
            return httpx.Response(200, json={'text': 'Test खोजी. password: private'})
        result = await transcribe(self.service(respond), audio())
        self.assertEqual(result['text'], 'Test खोजी. password: [redacted]')
        self.assertTrue(result['reviewRequired'])
        self.assertTrue(result['metadata']['tokensEstimated'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].url.path, '/openai/v1/audio/transcriptions')
        self.assertEqual(self.store.cache, {})
        self.assertEqual(next(iter(self.store.requests.values()))['status'], 'succeeded')

    async def test_invalid_audio_or_daily_limit_never_reach_provider(self):
        from core.voice import transcribe
        from core.ai_service import AiError, AiBudgetError
        calls = []
        async def respond(request): calls.append(request); return httpx.Response(200, json={'text': 'Test search'})
        service = self.service(respond)
        for value in (b'not audio', audio(31), audio()[:-2], b'X' * 1000001):
            with self.assertRaises(AiError): await transcribe(service, value)
        self.assertFalse(calls)
        with self.assertRaises(AiBudgetError):
            await transcribe(self.service(respond, LLM_DAILY_TOKEN_BUDGET='0'), audio())
        self.assertFalse(calls)

    async def test_provider_failure_and_cancellation_are_charged_without_retry(self):
        from core.voice import transcribe
        from core.ai_service import AiError
        calls = []
        async def fail(request): calls.append(request); return httpx.Response(429, headers={'Retry-After': '4'}, json={'error': {'message': 'private'}})
        service = self.service(fail)
        with self.assertRaises(AiError) as error: await transcribe(service, audio())
        self.assertNotIn('private', str(error.exception)); self.assertEqual(len(calls), 1)
        self.assertEqual(next(iter(self.store.requests.values()))['status'], 'failed')
        async def cancel(request): raise asyncio.CancelledError()
        service = self.service(cancel)
        with self.assertRaises(asyncio.CancelledError): await transcribe(service, audio())
        self.assertEqual(next(iter(self.store.requests.values()))['status'], 'cancelled')


class VoiceApiTests(unittest.TestCase):
    def test_upload_is_protected_explicit_bounded_and_disabled_by_default(self):
        from api.main import app
        token = 'voice-operator-' + 'x' * 32
        with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
             patch.dict(os.environ, {'ENABLE_VOICE_INPUT': 'true', 'SESSION_ADMIN_TOKEN': token}), \
             patch('api.routers.voice.transcribe', new_callable=AsyncMock, return_value={'text': 'Check search', 'reviewRequired': True}) as call, TestClient(app) as client:
            headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'audio/wav', 'X-Voice-Consent': 'true'}
            self.assertEqual(client.post('/voice/transcribe', content=audio()).status_code, 401)
            self.assertEqual(client.post('/voice/transcribe', content=audio(), headers={**headers, 'X-Voice-Consent': 'false'}).status_code, 422)
            self.assertEqual(client.post('/voice/transcribe', content=audio(), headers={**headers, 'Content-Type': 'audio/mpeg'}).status_code, 415)
            self.assertEqual(client.post('/voice/transcribe', content=b'x' * 1000001, headers=headers).status_code, 413)
            call.assert_not_awaited()
            with patch('api.routers.voice.get_ai_service'):
                result = client.post('/voice/transcribe', content=audio(), headers=headers)
            self.assertEqual(result.status_code, 200); call.assert_awaited_once()
            self.assertEqual(result.headers['cache-control'], 'no-store')
            with patch.dict(os.environ, {'ENABLE_VOICE_INPUT': 'false'}):
                self.assertEqual(client.post('/voice/transcribe', content=audio(), headers=headers).status_code, 403)
                self.assertFalse(client.get('/voice/configuration', headers=headers).json()['enabled'])
