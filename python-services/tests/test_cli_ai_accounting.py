import asyncio
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from core.ai_service import AiBudgetError
from parser.llm_client import PROVIDERS, budgeted_completion
from tests.ai_fixtures import MemoryAiStore


class CliAccountingTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"GROQ_API_KEY": "test-only-key"}, clear=True))
        self.store = MemoryAiStore()
        self.enterContext(patch("stores.ai_store.PostgresAiStore", return_value=self.store))
        self.response = SimpleNamespace(model="served-model", usage=SimpleNamespace(
            prompt_tokens=4, completion_tokens=3, total_tokens=7), _hidden_params={})
        self.router = SimpleNamespace(acompletion=AsyncMock(return_value=self.response))
        self.enterContext(patch("parser.llm_client._get_router", return_value=(self.router, PROVIDERS["groq"])))
        self.messages = [{"role": "user", "content": "Inspect the observed form"}]

    async def test_native_completion_uses_one_shared_reservation_and_actual_usage(self):
        result = await budgeted_completion(self.messages, max_tokens=20)
        self.assertIs(result, self.response)
        self.assertEqual(len(self.store.requests), 1)
        record = next(iter(self.store.requests.values()))
        self.assertEqual((record["status"], record["budgetTokens"]), ("succeeded", 7))
        self.assertFalse(record["tokensEstimated"])

    async def test_exhausted_shared_budget_prevents_provider_dispatch(self):
        with patch.dict(os.environ, {"LLM_DAILY_TOKEN_BUDGET": "0"}):
            with self.assertRaises(AiBudgetError):
                await budgeted_completion(self.messages, max_tokens=20)
        self.router.acompletion.assert_not_awaited()

    async def test_judge_keeps_no_fallback_and_uses_same_ledger(self):
        await budgeted_completion(self.messages, group="groq-judge", max_tokens=20)
        self.assertTrue(self.router.acompletion.await_args.kwargs["disable_fallbacks"])
        self.assertEqual(len(self.store.requests), 1)
        record = next(iter(self.store.requests.values()))
        self.assertEqual(record["task"], "cli_judge")

    async def test_provider_failure_retains_conservative_charge_without_sensitive_error(self):
        self.router.acompletion.side_effect = RuntimeError("private provider diagnostic")
        with self.assertRaises(RuntimeError):
            await budgeted_completion(self.messages, max_tokens=20)
        self.assertEqual(len(self.store.requests), 1)
        record = next(iter(self.store.requests.values()))
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["budgetTokens"], record["reservedTokens"])
        self.assertNotIn("private", str(record))

    async def test_cancelled_request_is_settled_without_replay(self):
        self.router.acompletion.side_effect = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await budgeted_completion(self.messages, max_tokens=20)
        self.assertEqual(len(self.store.requests), 1)
        self.assertEqual(next(iter(self.store.requests.values()))["status"], "cancelled")
        self.assertEqual(self.router.acompletion.await_count, 1)
