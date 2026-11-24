import json
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from extractors.accessibility import AccessibilitySnapshot
from parser.llm_client import PROVIDERS
from parser.natural_language import respond_to_instruction, resolve_button_with_llm


class LlmContracts(IsolatedAsyncioTestCase):
    def completion(self, content):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
            usage=None, model="mock-model",
        )

    async def test_workflow_response_preserves_api_object_contract_without_network(self):
        payload = {"kind": "test", "answer": None, "steps": [{"action": "click", "target": "Login"}]}
        call = AsyncMock(return_value=self.completion(json.dumps(payload)))
        snapshot = AccessibilitySnapshot(url="http://127.0.0.1:5173/", total_count=0)
        with patch("parser.natural_language.get_provider", return_value=PROVIDERS["groq"]), \
             patch("parser.natural_language.budgeted_completion", call):
            result = await respond_to_instruction("Click Login", snapshot, "Demo", "Login")
        self.assertEqual(result.kind, "test")
        self.assertEqual(json.loads(result.steps_json), payload["steps"])
        call.assert_awaited_once()

    async def test_malformed_provider_output_is_reported(self):
        with patch("parser.natural_language.get_provider", return_value=PROVIDERS["groq"]), \
             patch("parser.natural_language.budgeted_completion", AsyncMock(return_value=self.completion("not-json"))):
            with self.assertRaisesRegex(ValueError, "invalid JSON"):
                await respond_to_instruction("Click Login", AccessibilitySnapshot(url="http://localhost/", total_count=0), "Demo", "")

    async def test_hallucinated_button_is_not_accepted(self):
        with patch("parser.natural_language.get_provider", return_value=PROVIDERS["groq"]), \
             patch("parser.natural_language.budgeted_completion", AsyncMock(return_value=self.completion("Invented Button"))):
            result = await resolve_button_with_llm("Save", ["Create Project", "Cancel"])
        self.assertIsNone(result)

    async def test_missing_key_does_not_construct_a_router(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": "", "GEMINI_API_KEY": "", "NVIDIA_API_KEY": ""}), \
             patch("parser.llm_client._active_provider", "groq"), \
             patch("parser.llm_client.Router") as router:
            with self.assertRaisesRegex(RuntimeError, "GROQ_API_KEY"):
                await resolve_button_with_llm("Save", ["Save"])
        router.assert_not_called()
