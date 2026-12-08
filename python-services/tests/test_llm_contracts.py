import json
import os
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from extractors.accessibility import AccessibilitySnapshot
from parser.llm_client import PROVIDERS
from parser.natural_language import InvalidLlmResponseError, respond_to_instruction, resolve_button_with_llm


class LlmContracts(IsolatedAsyncioTestCase):
    def completion(self, content):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
            usage=None, model="mock-model",
        )

    async def respond(self, call, **kwargs):
        with patch("parser.natural_language.get_provider", return_value=PROVIDERS["groq"]), \
             patch("parser.natural_language.budgeted_completion", call):
            return await respond_to_instruction(
                "Test the current page",
                AccessibilitySnapshot(url="https://example.com/", total_count=0),
                "Demo", "", **kwargs,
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
        call = AsyncMock(return_value=self.completion("not-json"))
        with self.assertRaisesRegex(InvalidLlmResponseError, "invalid JSON"):
            await self.respond(call)
        self.assertEqual(call.await_count, 2)

    async def test_valid_response_variants_preserve_the_api_contract(self):
        payloads = [
            {"kind": "answer", "answer": "Observed answer", "sources": ["https://example.com/"], "steps": []},
            {"kind": "done", "answer": "Observed outcome", "steps": []},
            {"kind": "browse", "answer": None, "steps": [{"action": "goto", "target": "https://example.com/next"}]},
            {"kind": "test", "steps": [
                {"action": "type", "target": "Name", "value": "Ada", "scope": {"role": "form", "name": ""}},
                {"action": "click", "target": "Send"},
                {"action": "wait_for_change", "target": "Submission result", "value": "2.5"},
                {"action": "check_visible", "target": "Success"},
                {"action": "check_contains", "target": "Name", "value": "Ada"},
            ]},
        ]
        for payload in payloads:
            with self.subTest(kind=payload["kind"]):
                call = AsyncMock(return_value=self.completion(f"```json\n{json.dumps(payload)}\n```"))
                result = await self.respond(call)
                self.assertEqual(result.kind, payload["kind"])
                if payload["steps"]:
                    self.assertEqual(json.loads(result.steps_json), payload["steps"])
                else:
                    self.assertEqual(result.answer, payload["answer"])
                    self.assertEqual(result.sources, payload.get("sources", []))
                call.assert_awaited_once()

    async def test_invalid_response_contracts_exhaust_only_one_correction(self):
        payloads = [
            [],
            {"kind": "unknown", "steps": []},
            {"kind": "answer", "answer": "Result", "steps": [{"action": "click", "target": "Send"}]},
            {"kind": "done", "answer": "Result"},
            {"kind": "done", "answer": " ", "steps": []},
            {"kind": "answer", "answer": "Result", "sources": [123], "steps": []},
            {"kind": "test", "steps": []},
            {"kind": "test", "answer": "Contradictory", "steps": [{"action": "click", "target": "Send"}]},
            {"kind": "test", "extra": True, "steps": [{"action": "click", "target": "Send"}]},
            {"kind": "test", "steps": [{"action": "click", "target": "Send"}, {"action": "type", "target": "Name"}]},
            {"kind": "browse", "steps": [{"action": "click", "target": "Next"}]},
            {"kind": "browse", "steps": [{"action": "goto", "target": "Next"}] * 2},
        ]
        for payload in payloads:
            with self.subTest(payload=payload):
                call = AsyncMock(return_value=self.completion(json.dumps(payload)))
                with self.assertRaises(InvalidLlmResponseError):
                    await self.respond(call)
                self.assertEqual(call.await_count, 2)

    async def test_schema_correction_keeps_context_and_reports_field_without_value(self):
        rejected = {"kind": "test", "steps": [
            {"action": "type", "target": "Name", "value": ["do-not-echo-this-value"]},
        ]}
        corrected = {"kind": "test", "steps": [{"action": "type", "target": "Name", "value": "Ada"}]}
        context = {"remaining_actions": 4, "feedback": "Do not resubmit", "actions": [{"action": "click"}]}
        history = [{"role": "assistant", "content": "Previous result"}]
        call = AsyncMock(side_effect=[
            self.completion(json.dumps(rejected)), self.completion(json.dumps(corrected)),
        ])
        result = await self.respond(call, agent_context=context, conversation_history=history)
        self.assertEqual(json.loads(result.steps_json), corrected["steps"])
        self.assertEqual(call.await_count, 2)
        retry_messages = call.await_args_list[1].args[0]
        feedback = retry_messages[-1]["content"].split("Response validation feedback:\n")[1]
        self.assertIn("value", feedback)
        self.assertIn("No browser actions were executed", feedback)
        self.assertNotIn("do-not-echo-this-value", feedback)
        self.assertIn("Do not resubmit", retry_messages[-1]["content"])
        self.assertEqual(retry_messages[1], history[0])
        self.assertEqual(context, {"remaining_actions": 4, "feedback": "Do not resubmit", "actions": [{"action": "click"}]})
        self.assertEqual(len(history), 1)

    async def test_correction_feedback_survives_context_trimming(self):
        call = AsyncMock(side_effect=[
            self.completion('{"kind":"test","steps":[]}'),
            self.completion('{"kind":"done","answer":"Stopped","steps":[]}'),
        ])
        with patch("parser.natural_language.estimate_input_tokens", side_effect=lambda messages:
                   10000 if "oversized feedback" in messages[-1]["content"] else 100):
            result = await self.respond(call, agent_context={
                "feedback": "oversized feedback", "remaining_actions": 0, "final_response_only": True,
            })
        self.assertEqual(result.kind, "done")
        retry_prompt = call.await_args_list[1].args[0][-1]["content"]
        self.assertIn("Response validation feedback:", retry_prompt)
        self.assertIn('"final_response_only":true', retry_prompt)
        self.assertNotIn("oversized feedback", retry_prompt)

    async def test_empty_and_truncated_completions_are_corrected_once(self):
        empty_choices = self.completion("")
        empty_choices.choices = []
        truncated = self.completion('{"kind":"test"')
        truncated.choices[0].finish_reason = "length"
        for rejected in [empty_choices, self.completion(""), truncated]:
            with self.subTest(rejected=rejected):
                call = AsyncMock(side_effect=[
                    rejected, self.completion('{"kind":"done","answer":"Stopped","steps":[]}'),
                ])
                result = await self.respond(call)
                self.assertEqual(result.kind, "done")
                self.assertEqual(call.await_count, 2)

    async def test_transport_failure_does_not_trigger_schema_correction(self):
        call = AsyncMock(side_effect=RuntimeError("Provider unavailable"))
        with self.assertRaisesRegex(RuntimeError, "Provider unavailable"):
            await self.respond(call)
        call.assert_awaited_once()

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
