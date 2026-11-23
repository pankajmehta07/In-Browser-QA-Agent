"""Configuration survives API readback without changing legacy execution."""

from contextlib import ExitStack
from datetime import datetime, timezone
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.main import app
from api.dashboard_dto import test_dto as to_test_dto
from api.routers.tests import CreateTestRequest


ID = "00000000-0000-0000-0000-000000000001"
CONFIGURATION = {
    "target_url": "http://127.0.0.1:5173/",
    "use_saved_session": True,
    "category": "Projects",
    "requirement_id": "QA-124",
    "expected_outcome": "The named project appears in the list.",
    "variables": {"project_name": "Rudra"},
    "generation_metadata": {"provider": "groq", "status": "ready"},
    "source_metadata": {"page_agent_id": "conversation-1", "case_id": "create-project"},
}


def saved_row(configuration=None):
    now = datetime(2026, 11, 13, tzinfo=timezone.utc)
    return {"id": ID, "name": "Create project", "instruction": "Check Projects",
            "variant": "original", "reruns": 1, "revision": 1, "plan": None,
            "created_at": now, "updated_at": now, "configuration": configuration or {}}


class ConfigurationContractTests(TestCase):
    def test_native_create_accepts_full_configuration(self):
        body = CreateTestRequest(name="Project", instruction="Check Projects", configuration=CONFIGURATION)
        self.assertEqual(body.model_dump()["configuration"], CONFIGURATION)

    def test_unsafe_targets_and_invalid_types_are_rejected(self):
        for configuration in (
            {"target_url": "file:///etc/passwd"},
            {"target_url": "https://user:secret@example.com"},
            {"use_saved_session": "yes"},
            {"variables": {"project": {"nested": "not a string"}}},
            {"unknown_setting": True},
            None,
        ):
            with self.subTest(configuration=configuration), self.assertRaises(ValidationError):
                CreateTestRequest(name="Project", instruction="Check Projects", configuration=configuration)

    def test_dto_returns_configuration_without_mutating_storage(self):
        row = saved_row(CONFIGURATION.copy())
        result = to_test_dto(row)
        self.assertEqual(result["configuration"], CONFIGURATION)
        result["configuration"]["variables"]["project_name"] = "Changed"
        self.assertEqual(row["configuration"]["variables"]["project_name"], "Rudra")


class ConfigurationApiTests(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        self.client = stack.enter_context(TestClient(app))

    def test_native_create_forwards_configuration(self):
        with patch("api.routers.tests.save_test", new_callable=AsyncMock,
                   return_value=saved_row(CONFIGURATION)) as save:
            response = self.client.post("/tests", json={"name": "Project", "instruction": "Check Projects",
                                                       "configuration": CONFIGURATION})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(save.await_args.args[0]["configuration"], CONFIGURATION)

    def test_compat_create_returns_full_configuration(self):
        with patch("api.routers.compat.save_test", new_callable=AsyncMock,
                   return_value=saved_row(CONFIGURATION)) as save:
            response = self.client.post("/compat/tests", json={"name": "Project", "instruction": "Check Projects",
                                                              "configuration": CONFIGURATION})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["configuration"], CONFIGURATION)
        self.assertEqual(save.await_args.args[0]["configuration"], CONFIGURATION)

    def test_edit_omitting_configuration_does_not_reset_it(self):
        with patch("api.routers.compat.update_test", new_callable=AsyncMock,
                   return_value=saved_row(CONFIGURATION)) as update:
            response = self.client.put(f"/compat/tests/{ID}", json={"name": "Project",
                "instruction": "Check Projects", "variant": "original", "reruns": 1, "expectedRevision": 1})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("configuration", update.await_args.args[1])
        self.assertEqual(response.json()["configuration"], CONFIGURATION)

    def test_configuration_patch_forwards_only_explicit_nested_fields(self):
        for route, revision in (("/tests", "expected_revision"), ("/compat/tests", "expectedRevision")):
            with self.subTest(route=route), patch(
                f"api.routers.{'tests' if route == '/tests' else 'compat'}.update_test",
                new_callable=AsyncMock, return_value=saved_row(CONFIGURATION),
            ) as update:
                response = self.client.put(f"{route}/{ID}", json={"name": "Project",
                    "instruction": "Check Projects", "variant": "original", "reruns": 1,
                    revision: 1, "configuration": {"category": "Regression"}})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(update.await_args.args[1]["configuration"], {"category": "Regression"})

    def test_invalid_configuration_does_not_reach_store(self):
        with patch("api.routers.compat.save_test", new_callable=AsyncMock) as save:
            response = self.client.post("/compat/tests", json={"name": "Project", "instruction": "Check Projects",
                "configuration": {"target_url": "javascript:alert(1)"}})
        self.assertEqual(response.status_code, 422)
        save.assert_not_awaited()
