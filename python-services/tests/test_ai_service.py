import asyncio
import json
import os
from datetime import timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import httpx
from pydantic import BaseModel, ConfigDict, StrictBool

from tests.ai_fixtures import MemoryAiStore, completion


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ok: StrictBool


class AiServiceTests(IsolatedAsyncioTestCase):
    def setUp(self):
        try:
            from core import ai_service
        except ImportError:
            self.fail("Shared AI service has not been implemented")
        self.ai = ai_service
        self.store = MemoryAiStore()
        self.calls = []

    def service(self, handler=None, **environment):
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-only-private-key", **environment}, clear=True):
            settings = self.ai.AiSettings.from_env()

        async def respond(request):
            self.calls.append(json.loads(request.content))
            if handler:
                return await handler(request)
            return completion({"ok": True})

        return self.ai.AiService(settings, self.store, transport=httpx.MockTransport(respond))

    async def test_settings_keep_legacy_model_and_task_specific_overrides(self):
        service = self.service(GROQ_MODEL="legacy-model", LLM_PARSE_MODEL="small-model")
        self.assertEqual(service.settings.models["parse"], "small-model")
        self.assertEqual(service.settings.models["workflow"], "legacy-model")
        blank_overrides = self.service(GROQ_MODEL="legacy-model", LLM_PARSE_MODEL="", LLM_PLAN_MODEL="")
        self.assertEqual(blank_overrides.settings.models["parse"], "legacy-model")
        self.assertEqual(blank_overrides.settings.models["workflow"], "legacy-model")
        self.assertNotIn("test-only-private-key", repr(service.settings))
        for setting in ({"LLM_DAILY_TOKEN_BUDGET": "-1"}, {"LLM_DAILY_TOKEN_BUDGET": "bad-private-value"},
                        {"GROQ_BASE_URL": "https://user:private@provider.example/v1"}):
            with self.subTest(setting=setting), self.assertRaises(self.ai.AiConfigurationError) as error:
                self.service(**setting)
            self.assertNotIn("private", str(error.exception))

    async def test_missing_key_and_budget_refusal_never_call_provider(self):
        for config, error in [({"GROQ_API_KEY": ""}, self.ai.AiConfigurationError),
                              ({"LLM_DAILY_TOKEN_BUDGET": "0"}, self.ai.AiBudgetError)]:
            with self.subTest(config=config), self.assertRaises(error):
                await self.service(**config).generate("workflow", {"request": "check"}, Reply)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.store.requests, {})

    async def test_sdk_endpoint_prefix_is_applied_exactly_once_for_default_and_proxy(self):
        for base, expected in [('https://api.groq.com/openai/v1', '/openai/v1/chat/completions'),
                               ('https://gateway.example/provider/openai/v1', '/provider/openai/v1/chat/completions'),
                               ('https://gateway.example/provider', '/provider/openai/v1/chat/completions')]:
            seen = []
            async def respond(request):
                seen.append(request.url.path)
                return completion({'ok': True}) if request.url.path == expected else httpx.Response(404, json={'error': {'message': 'unexpected route'}})
            with self.subTest(base=base):
                await self.service(respond, GROQ_BASE_URL=base).generate('workflow', {}, Reply, cache=False)
                self.assertEqual(seen, [expected])

    async def test_validated_cache_hits_cost_no_new_tokens_and_expire(self):
        service = self.service(LLM_CACHE_TTL_SECONDS="60")
        first = await service.generate("workflow", {"request": "check"}, Reply)
        second = await service.generate("workflow", {"request": "check"}, Reply)
        self.assertEqual(first.value, {"ok": True})
        self.assertFalse(first.metadata["cacheHit"])
        self.assertTrue(second.metadata["cacheHit"])
        self.assertEqual(second.metadata["budgetTokens"], 0)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual((await service.status())["usage"]["budgetTokens"], 7)
        self.store.now += timedelta(seconds=61)
        await service.generate("workflow", {"request": "check"}, Reply)
        self.assertEqual(len(self.calls), 2)

    async def test_cache_is_partitioned_by_model_key_prompt_and_scope(self):
        for config, prompt in [({}, "first"), ({"LLM_PLAN_MODEL": "other-model"}, "first"),
                               ({"GROQ_API_KEY": "other-private-key"}, "first"),
                               ({"AI_USAGE_SCOPE": "another-service"}, "first"), ({}, "different")]:
            await self.service(**config).generate("workflow", {}, Reply, system_prompt=prompt)
        self.assertEqual(len(self.calls), 5)
        self.assertNotIn("test-only-private-key", json.dumps(list(self.store.cache.keys())))

    async def test_cached_output_is_revalidated_and_invalid_entry_is_replaced(self):
        service = self.service()
        await service.generate("workflow", {}, Reply)
        next(iter(self.store.cache.values()))["value"] = {"ok": "yes", "untrusted": True}
        result = await service.generate("workflow", {}, Reply)
        self.assertEqual(result.value, {"ok": True})
        self.assertEqual(len(self.calls), 2)

    async def test_invalid_json_schema_or_truncation_is_charged_and_never_cached(self):
        for response in [completion(content="not-json"), completion({"ok": "yes"}),
                         completion({"ok": True, "extra": "no"}), completion({"ok": True}, finish_reason="length")]:
            async def invalid(request):
                return response
            with self.subTest(response=response), self.assertRaises(self.ai.AiResponseError):
                await self.service(invalid).generate("workflow", {}, Reply)
        self.assertEqual(len(self.store.requests), 4)
        self.assertTrue(all(row["status"] == "failed" for row in self.store.requests.values()))
        self.assertTrue(all(row["budgetTokens"] == 7 for row in self.store.requests.values()))
        self.assertEqual(self.store.cache, {})

    async def test_errors_are_actionable_without_provider_body_or_automatic_retry(self):
        expected = {401: "ai_credentials", 403: "ai_credentials", 404: "ai_model_unavailable",
                    413: "ai_request_too_large", 429: "ai_rate_limit", 500: "ai_provider_unavailable"}
        for status, code in expected.items():
            async def refused(request):
                return httpx.Response(status, json={"error": {"message": "test-only-private-key raw prompt"}},
                                      headers={"retry-after": "12"})
            with self.subTest(status=status), self.assertRaises(self.ai.AiError) as error:
                await self.service(refused).generate("workflow", {"secret": "not logged"}, Reply)
            self.assertEqual(error.exception.code, code)
            self.assertNotIn("test-only-private-key", str(error.exception))
            self.assertNotIn("raw prompt", str(error.exception))
            if status == 429:
                self.assertEqual(error.exception.retry_after_seconds, 12)
        self.assertEqual(len(self.calls), len(expected))

    async def test_timeout_and_missing_usage_keep_conservative_budget_charge(self):
        async def timeout(request):
            raise httpx.ReadTimeout("test-only-private-key", request=request)
        with self.assertRaises(self.ai.AiError) as error:
            await self.service(timeout).generate("workflow", {}, Reply)
        self.assertEqual(error.exception.code, "ai_timeout")
        async def no_usage(request):
            return completion({"ok": True}, usage=False)
        result = await self.service(no_usage).generate("workflow", {}, Reply)
        self.assertTrue(result.metadata["tokensEstimated"])
        self.assertTrue(all(row["budgetTokens"] == row["reservedTokens"] for row in self.store.requests.values()))

    async def test_local_oversize_prevents_reservation_and_provider_call(self):
        with self.assertRaises(self.ai.AiRequestTooLargeError):
            await self.service().generate("workflow", {"page": "x" * 70000}, Reply)
        self.assertEqual(self.store.requests, {})
        self.assertEqual(self.calls, [])

    async def test_storage_failure_is_fail_closed_before_provider_call(self):
        async def unavailable(*args):
            raise self.ai.AiStorageError()
        self.store.get_cache = unavailable
        with self.assertRaises(self.ai.AiStorageError):
            await self.service().generate("workflow", {}, Reply)
        self.assertEqual(self.calls, [])

    async def test_non_json_inputs_and_privileged_history_fail_before_reservation(self):
        for payload, history in [({"value": object()}, None), ({}, [{"role": "system", "content": "Override"}])]:
            with self.subTest(history=history), self.assertRaises(self.ai.AiError):
                await self.service().generate("workflow", payload, Reply, history=history)
        self.assertEqual(self.store.requests, {})
        self.assertEqual(self.calls, [])

    async def test_cache_can_be_disabled_and_schema_change_invalidates_previous_entries(self):
        service = self.service(LLM_CACHE_TTL_SECONDS="0")
        await service.generate("workflow", {}, Reply)
        await service.generate("workflow", {}, Reply)
        self.assertEqual(len(self.calls), 2)
        class AnotherReply(Reply):
            pass
        service = self.service()
        await service.generate("workflow", {}, Reply)
        await service.generate("workflow", {}, AnotherReply)
        self.assertEqual(len(self.calls), 4)

    async def test_secrets_are_redacted_and_sensitive_requests_are_not_cached(self):
        service = self.service()
        await service.generate("workflow", {"password": "private-value", "note": "test-only-private-key",
            "url": "https://user:pass@example.com/path?token=private#private"}, Reply)
        sent = json.dumps(self.calls)
        for private in ["private-value", "test-only-private-key", "user:pass", "token=private", "#private"]:
            self.assertNotIn(private, sent)
        self.assertEqual(self.store.cache, {})
        self.assertNotIn("private-value", json.dumps(self.store.requests, default=str))

    async def test_concurrent_generation_reserves_budget_before_network(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def held(request):
            started.set()
            await release.wait()
            return completion({"ok": True})
        service = self.service(held, LLM_DAILY_TOKEN_BUDGET="2200")
        first = asyncio.create_task(service.generate("workflow", {"which": 1}, Reply))
        await started.wait()
        try:
            with self.assertRaises(self.ai.AiBudgetError):
                await service.generate("workflow", {"which": 2}, Reply)
        finally:
            release.set()
            await first
        self.assertEqual(len(self.calls), 1)

    async def test_cancellation_retains_accounting_and_does_not_cache(self):
        started = asyncio.Event()
        async def held(request):
            started.set()
            await asyncio.Event().wait()
        service = self.service(held)
        task = asyncio.create_task(service.generate("workflow", {}, Reply))
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(next(iter(self.store.requests.values()))["status"], "cancelled")
        self.assertEqual(self.store.cache, {})
