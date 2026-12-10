import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from core.ai_service import AiResult, AiResponseError, AiService, AiSettings
from ai_fixtures import MemoryAiStore, completion
from parser import workflow


def control(name, tag="input", role="textbox", **kwargs):
    return SimpleNamespace(name=name, tag=tag, role=role, visible=True,
                           disabled=False, input_type="text", readonly=False,
                           options=[], minimum=None, maximum=None, **kwargs)


class WorkflowPlanningTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_commands_use_rules_without_provider(self):
        nodes = [control("Email"), control("Login", "button", "button")]
        with patch.object(workflow, "get_ai_service") as provider:
            result = await workflow.plan_workflow('Type "user@example.com" into "Email".\nClick "Login".', nodes, ["Login"], "http://staging.example/login", "Login")
        provider.assert_not_called()
        self.assertEqual(result["parser"]["source"], "rules")
        self.assertEqual(result["status"], "draft")
        self.assertEqual(result["plan"]["schema_version"], 2)

    async def test_compound_human_request_uses_shared_llm_and_preserves_usage(self):
        ai = SimpleNamespace(generate=AsyncMock(return_value=AiResult(
            value={"plan": {"schema_version": 2, "steps": [{"action": "click", "target": "Projects"}]}, "questions": []},
            metadata={"model": "test-model", "inputTokens": 10, "cacheHit": False})))
        with patch.object(workflow, "get_ai_service", return_value=ai):
            result = await workflow.plan_workflow("Go to the Projects tab", [control("Projects", "button", "button")], [], "http://staging.example/", "Dashboard")
        self.assertEqual(result["parser"]["source"], "llm")
        self.assertEqual(result["parser"]["inputTokens"], 10)
        self.assertEqual(ai.generate.await_args.args[0], "workflow")

    async def test_partial_rule_match_is_never_silently_accepted(self):
        ai = SimpleNamespace(generate=AsyncMock(return_value=AiResult(value={"plan": None, "questions": ["Which project?"]}, metadata={})))
        with patch.object(workflow, "get_ai_service", return_value=ai):
            result = await workflow.plan_workflow('Click "Projects".\nThen create a project.', [], [], "http://staging.example/", "Dashboard")
        ai.generate.assert_awaited_once()
        self.assertEqual(result["status"], "needs_input")
        self.assertIsNone(result["plan"])
        self.assertEqual(result["issues"][0]["reason"], "Which project?")

    async def test_select_options_and_wrong_interaction_are_grounded(self):
        node = control("Project Owner", "select", "combobox")
        node.options = [{"label": "Alice Johnson", "value": "alice", "disabled": False}]
        for instruction, ready in [('Select "Alice Johnson" from "Project Owner".', True),
                                   ('Select "Test Owner" from "Project Owner".', False),
                                   ('Type "Alice Johnson" into "Project Owner".', False)]:
            with self.subTest(instruction=instruction):
                result = await workflow.plan_workflow(instruction, [node], [], "http://staging.example/", "Projects")
                self.assertEqual(result["status"], "draft" if ready else "needs_input")
                if not ready:
                    self.assertEqual(result["issues"][0]["options"], ["Alice Johnson"])

    async def test_ambiguous_disabled_readonly_and_unobserved_controls_require_input(self):
        node = control("Name")
        for nodes in [[], [node, node], [SimpleNamespace(**{**vars(node), "disabled": True})],
                      [SimpleNamespace(**{**vars(node), "readonly": True})]]:
            result = await workflow.plan_workflow('Type "Rudra" into "Name".', nodes, [], "http://staging.example/", "Projects")
            self.assertEqual(result["status"], "needs_input")

    async def test_future_states_cannot_be_claimed_as_observed(self):
        result = await workflow.plan_workflow('Click "Projects".\nClick "Create Project".',
            [control("Projects", "button", "button"), control("Create Project", "button", "button")], [], "http://staging.example/", "Dashboard")
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["issues"][0]["step"], 2)
        self.assertIn("state", result["issues"][0]["reason"])

    async def test_legacy_goto_is_heading_assertion_and_range_bounds_checked(self):
        result = await workflow.plan_workflow('Go to "Projects".', [], ["Projects"], "http://staging.example/", "Projects")
        self.assertEqual(result["plan"]["steps"][0]["action"], "goto")
        slider = control("Progress (%)")
        slider.input_type = "range"
        slider.minimum, slider.maximum = "0", "100"
        result = await workflow.plan_workflow('Set "Progress (%)" to "101".', [slider], [], "http://staging.example/", "Projects")
        self.assertEqual(result["status"], "needs_input")

    async def test_observation_never_includes_current_field_values(self):
        node = control("Email")
        node.value = "private@example.com"
        ai = SimpleNamespace(generate=AsyncMock(return_value=AiResult(value={"plan": None, "questions": ["What outcome?"]}, metadata={})))
        with patch.object(workflow, "get_ai_service", return_value=ai):
            await workflow.plan_workflow("Test login", [node], [], "http://staging.example/", "Login")
        self.assertNotIn("private@example.com", str(ai.generate.await_args))
        self.assertIn("untrusted", ai.generate.await_args.kwargs["system_prompt"])

    async def test_dates_and_disabled_options_require_specific_corrections(self):
        node = control("Due date")
        node.input_type, node.minimum, node.maximum = "date", "2026-01-01", "2026-12-31"
        for value, expected in [("2026-04-15", "draft"), ("04/15/2026", "needs_input"),
                                ("2027-01-01", "needs_input")]:
            result = await workflow.plan_workflow(f'Type "{value}" into "Due date".', [node], [], "http://staging.example/", "Tasks")
            self.assertEqual(result["status"], expected)
        owner = control("Owner", "select", "combobox")
        owner.options = [{"label": "Alice", "value": "a", "disabled": True}]
        result = await workflow.plan_workflow('Select "Alice" from "Owner".', [owner], [], "http://staging.example/", "Tasks")
        self.assertEqual(result["status"], "needs_input")

    async def test_credential_values_are_not_returned_even_after_state_changes(self):
        password = control("Password")
        password.input_type = "password"
        result = await workflow.plan_workflow('Click "Login".\nType "private-secret" into "Password".',
            [control("Login", "button", "button"), password], [], "http://staging.example/", "Login")
        self.assertNotIn("private-secret", json.dumps(result))
        self.assertEqual(result["status"], "needs_input")

    async def test_page_observations_have_a_byte_budget(self):
        nodes = []
        for i in range(100):
            node = control(str(i), "select", "combobox")
            node.options = [{"label": "x" * 200, "value": "y" * 200, "disabled": False}] * 100
            nodes.append(node)
        self.assertLessEqual(len(json.dumps(workflow.observations(nodes)).encode()), 20000)

    async def test_actual_shared_service_validates_schema_and_uses_validated_cache(self):
        store = MemoryAiStore()
        calls = []
        def provider(request):
            calls.append(json.loads(request.content))
            return completion({"plan": {"schema_version": 2, "steps": [{"action": "click", "target": "Projects"}]}, "questions": []})
        ai = AiService(AiSettings(api_key="not-a-real-key", models={"workflow": "test-model"}), store,
                       transport=httpx.MockTransport(provider))
        with patch.object(workflow, "get_ai_service", return_value=ai):
            for _ in range(2):
                result = await workflow.plan_workflow("Open the Projects tab please", [control("Projects", "button", "button")], [], "http://staging.example/", "Dashboard")
        self.assertEqual(len(calls), 1)
        self.assertTrue(result["parser"]["cacheHit"])
        self.assertEqual(result["parser"]["source"], "llm")
        with patch.object(workflow, "get_ai_service", return_value=AiService(
                AiSettings(api_key="not-a-real-key", models={"workflow": "test-model"}), MemoryAiStore(),
                transport=httpx.MockTransport(lambda request: completion({"plan": {"schema_version": 2,
                    "steps": [{"action": "execute_code", "target": "page"}]}, "questions": []})))):
            with self.assertRaises(AiResponseError):
                await workflow.plan_workflow("Test page", [], [], "http://staging.example/", "Dashboard")

    async def test_unobserved_ai_target_is_not_silently_repaired_or_ready(self):
        ai = SimpleNamespace(generate=AsyncMock(return_value=AiResult(value={"plan": {"schema_version": 2,
            "steps": [{"action": "click", "target": "Save Project"}]}, "questions": []}, metadata={})))
        with patch.object(workflow, "get_ai_service", return_value=ai):
            result = await workflow.plan_workflow("Create a project", [control("Create Project", "button", "button")], [], "http://staging.example/", "Projects")
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["plan"]["steps"][0]["target"], "Save Project")
