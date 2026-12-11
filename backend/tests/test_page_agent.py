import pytest

from backend.page_agent import PageAgentService, _approval_candidates, _validate_case, _instruction, _case_schema, _resolve_fixture_references, _compile_validation
from backend.ai_service import AiRateLimitError, AiSchemaError
from backend.instructions import parse_instruction


class MemoryStore:
    def __init__(self):
        self.records = {}
        self.saved = []
        self.secrets = {}

    async def put_record(self, kind, key, value):
        self.records[(kind, key)] = value
        return value

    async def get_record(self, kind, key):
        return self.records.get((kind, key)) or next((item for item in self.saved if kind == "test" and item["id"] == key), None)

    async def delete_record(self, kind, key):
        return self.records.pop((kind, key), None)

    async def list_records(self, kind, limit):
        return [value for (record_kind, _), value in self.records.items() if record_kind == kind][:limit]

    async def read_secret(self, key):
        return self.secrets.get(key)

    async def save_test(self, value):
        saved = {**value, "id": f"test-{len(self.saved) + 1}", "revision": 1}
        self.saved.append(saved)
        return saved

    async def update_test(self, test_id, changes, expected_revision=None):
        saved = await self.get_record("test", test_id)
        saved.update(changes, revision=saved["revision"] + 1)
        return saved


class FakeAi:
    calls = 0

    async def generate(self, task, payload, schema, **_):
        self.calls += 1
        assert task == "workflow"
        assert "Password value" not in str(payload)
        return {"value": {"summary": "Projects can be created and deleted.", "cases": [
            {"name": "Create project", "category": "Projects", "expected": "Project appears",
             "setupSteps": [], "steps": [{"action": "click", "target": "Create Project"},
             {"action": "check_visible", "target": "Project Name"}], "cleanupSteps": []},
            {"name": "Invented control", "category": "Projects", "expected": "Unknown",
             "setupSteps": [], "steps": [{"action": "click", "target": "Launch rocket"},
             {"action": "check_visible", "target": "Project Name"}], "cleanupSteps": []}
        ]}, "metadata": {"model": "mock", "inputTokens": 100, "outputTokens": 50}}


@pytest.mark.asyncio
async def test_oversized_feature_retries_once_with_smaller_case_request():
    from backend.ai_service import AiRequestTooLargeError
    calls = []
    class SizeLimitedAi:
        async def generate(self, task, payload, schema, **options):
            calls.append((payload, options))
            if len(calls) == 1:
                raise AiRequestTooLargeError("Request too large")
            return {"value": {"cases": [{"name": "One retained case"}]}, "metadata": {}}
    service = PageAgentService(MemoryStore(), SizeLimitedAi())
    session = await service.create("http://127.0.0.1:5173/", "Test Tasks")
    async def cancelled():
        return False
    result = await service._generate_drafts(session, {"feature": {"id": "create"}, "instruction": "Generate three cases",
        "controls": [{"name": "Priority", "options": [{"label": "High", "value": "high"}]}]}, cancelled)
    assert len(calls) == 2
    assert calls[1][1]["output_limit"] < calls[0][1]["output_limit"]
    assert calls[1][0]["controls"] == calls[0][0]["controls"]
    assert calls[1][0]["smallRequest"] is True
    assert result["value"]["cases"]


def test_compact_states_keep_dependencies_without_repeating_entire_forms():
    from backend.page_agent import _compact_observed_states
    states = [{"trigger": "Create Project: Status = Complete", "dialog": "Create Project", "controlName": "Status",
        "option": {"label": "Complete", "value": "Complete"}, "fields": [{"name": "Unchanged"}] * 30,
        "effects": [{"name": "Status", "value": "Complete"}, {"name": "Progress (%)", "disabled": True, "value": "100"}]}]
    compact = _compact_observed_states(states * 5, {"id": "create"})
    assert len(compact) == 1 and "fields" not in compact[0]
    assert compact[0]["effects"] == [{"name": "Progress (%)", "disabled": True, "value": "100"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "cancelled", "waiting_for_user", "completed"])
async def test_existing_drafts_can_be_edited_when_generation_is_not_active(status):
    store = MemoryStore()
    service = PageAgentService(store, FakeAi())
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    session.update(status=status, stage="design", error="AI provider quota reached.",
        controls=[{"id": "projects", "name": "Projects", "role": "button"}],
        cases=[{"id": "draft", "name": "Original", "expected": "Projects is visible", "steps": [
            {"action": "check_visible", "target": "Projects"}]}])
    await store.put_record("page_agent", session["id"], session)
    result = await service.edit_case(session["id"], "draft", {"name": "Reviewed draft"})
    assert result["name"] == "Reviewed draft" and result["status"] == "ready"
    saved = await service.get(session["id"])
    assert saved["status"] == status and saved["stage"] == "design"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "running"])
async def test_draft_edits_are_blocked_only_while_generation_is_active(status):
    store = MemoryStore()
    service = PageAgentService(store, FakeAi())
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    session["status"] = status
    with pytest.raises(ValueError, match="still being generated"):
        await service.edit_case(session["id"], "draft", {"name": "Change"})


@pytest.mark.asyncio
async def test_drafting_a_named_page_generates_each_feature_without_mutation_approval():
    store = MemoryStore()
    payloads = []

    class FeatureAi:
        async def generate(self, task, payload, schema, **kwargs):
            payloads.append(payload)
            label = payload["feature"]["label"]
            return {"value": {"summary": label, "cases": [{
                "name": f"{label} case", "category": label, "expected": "Projects is visible",
                "setupSteps": [], "steps": [{"action": "check_visible", "target": "Projects"}],
                "cleanupSteps": []}]}, "metadata": {"model": "mock", "inputTokens": 50, "outputTokens": 20}}

    async def discover(session, approved=None):
        assert approved is None
        return {"url": session["targetUrl"], "title": "Projects", "controls": [
            {"id": "projects", "name": "Projects", "role": "button", "navigation": True},
            {"id": "edit", "name": "Edit Alpha", "role": "button", "record": "Alpha", "risk": "write"}],
            "targetPage": {"name": "Projects", "entryPath": [{"name": "Projects", "role": "button"}]},
            "features": [{"id": "create", "label": "Create", "controlNames": ["Projects"]},
                         {"id": "edit", "label": "Edit", "controlNames": ["Edit Alpha"]}],
            "states": [], "coverage": {"status": "partial"}}

    service = PageAgentService(store, FeatureAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "Go to Projects tab and create all test cases")
    finished = await service.advance(session["id"])
    assert finished["status"] == "completed"
    assert finished["pending"] is None
    assert [item["feature"]["id"] for item in payloads] == ["create", "edit"]
    assert len(finished["cases"]) == 1  # Identical execution plans do not count as distinct coverage.
    assert all(item["setupSteps"][0] == {"action": "click", "target": "Projects"} for item in finished["cases"])
    assert finished["coverage"]["draftedFeatures"] == 2
    assert finished["targetPage"]["name"] == "Projects"


@pytest.mark.asyncio
async def test_agent_pauses_for_exact_record_approval_then_resumes_and_rejects_invented_controls():
    store = MemoryStore()
    ai = FakeAi()
    probes = []

    async def discover(session, approved=None):
        probes.append(approved)
        return {"url": session["targetUrl"], "title": "Projects", "controls": [
            {"id": "create", "role": "button", "name": "Create Project", "record": "", "risk": "safe"},
            {"id": "name", "role": "textbox", "name": "Project Name", "record": "", "risk": "safe"},
            {"id": "delete-1", "role": "button", "name": "Delete", "record": "Apollo", "risk": "write"},
        ], "approvalRequests": [{"id": "delete-1", "name": "Delete", "record": "Apollo"}],
            "states": [], "coverage": {"status": "partial", "skipped": []}}

    service = PageAgentService(store, ai, discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects", authorized=True)
    waiting = await service.advance(session["id"])
    assert waiting["status"] == "waiting_for_user"
    assert waiting["pending"]["kind"] == "permission"
    assert waiting["pending"]["record"] == "Apollo"
    assert waiting["pending"]["action"] == "Delete"
    with pytest.raises(ValueError, match="pending prompt"):
        await service.respond(session["id"], "wrong-id", "approve")
    resumed = await service.respond(session["id"], waiting["pending"]["id"], "deny")
    assert resumed["status"] == "queued"
    finished = await service.advance(session["id"])
    assert finished["status"] == "completed"
    assert probes == [None]
    assert len(finished["cases"]) == 2
    assert finished["cases"][0]["status"] == "ready"
    assert finished["cases"][1]["status"] == "needs_input"
    assert ai.calls == 1
    assert (await service.get(session["id"]))["status"] == "completed"


@pytest.mark.asyncio
async def test_agent_requires_session_when_requested_and_does_not_publish_unready_case():
    store = MemoryStore()
    async def discover(_session, approved=None):
        return {"url": "http://127.0.0.1:5173/projects", "title": "Projects", "controls": [
            {"id": "create", "role": "button", "name": "Create Project", "record": "", "risk": "safe"},
            {"id": "name", "role": "textbox", "name": "Project Name", "record": "", "risk": "safe"}],
            "states": [], "coverage": {"status": "complete", "skipped": []}}
    service = PageAgentService(store, FakeAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects", authorized=True,
                                   use_saved_session=True)
    waiting = await service.advance(session["id"])
    assert waiting["pending"]["kind"] == "question"
    await service.respond(session["id"], waiting["pending"]["id"], "continue without session")
    completed = await service.advance(session["id"])
    assert completed["status"] == "completed"
    with pytest.raises(ValueError, match="not ready"):
        await service.publish(session["id"], completed["cases"][1]["id"])


@pytest.mark.asyncio
async def test_agent_passes_saved_session_to_browser_without_persisting_it():
    store = MemoryStore()
    store.secrets["session:http://127.0.0.1:5173"] = {"cookies": [{"name": "private", "value": "secret-value"}], "origins": []}
    seen = []
    async def discover(session, approved=None):
        seen.append(session.get("_storageState"))
        return {"url": session["targetUrl"], "title": "Projects", "controls": [], "states": [], "coverage": {}}
    service = PageAgentService(store, FakeAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects", use_saved_session=True)
    await service.advance(session["id"])
    assert seen[0]["cookies"][0]["value"] == "secret-value"
    assert "secret-value" not in str(await service.get(session["id"]))


@pytest.mark.asyncio
async def test_agent_asks_for_login_when_requested_page_is_behind_authentication():
    store = MemoryStore()
    ai = FakeAi()
    async def discover(session, approved=None):
        return {"url": "http://127.0.0.1:5173/", "title": "Login", "authRequired": True,
                "controls": [{"id": "login", "role": "button", "name": "Login", "record": "", "risk": "write"}],
                "states": [], "coverage": {"status": "partial", "skipped": []}}
    service = PageAgentService(store, ai, discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects")
    waiting = await service.advance(session["id"])
    assert waiting["status"] == "waiting_for_user"
    assert waiting["pending"]["kind"] == "question"
    assert "login" in waiting["pending"]["text"].lower()
    assert ai.calls == 0


def test_approval_requests_are_goal_related_and_one_per_action_type():
    controls = [
        {"id": "other", "name": "Delete task", "record": "Task A", "risk": "write", "path": [{"name": "Tasks"}]},
        {"id": "one", "name": "Edit Alpha", "record": "Alpha", "risk": "write", "path": [{"name": "Projects"}]},
        {"id": "two", "name": "Edit Beta", "record": "Beta", "risk": "write", "path": [{"name": "Projects"}]},
        {"id": "three", "name": "Delete Alpha", "record": "Alpha", "risk": "write", "path": [{"name": "Projects"}]},
    ]
    assert [item["id"] for item in _approval_candidates(controls, "test Projects page")] == ["one", "three"]


def test_generated_create_case_allows_custom_names_and_cleanup_is_optional():
    controls = [{"name": "Create Project"}, {"name": "Project Name"}, {"name": "Delete Apollo"}]
    raw = {"name": "Create project", "expected": "New project is visible", "setupSteps": [],
           "steps": [{"action": "click", "target": "Create Project"},
                     {"action": "type", "target": "Project Name", "value": "Permanent name"},
                     {"action": "click", "target": "Create Project"},
                     {"action": "check_visible", "target": "Create Project"}], "cleanupSteps": []}
    case = _validate_case(raw, controls)
    assert case["status"] == "ready"
    assert any("duplicate" in warning.lower() for warning in case["warnings"])
    raw["steps"][1]["value"] = "{{fixture_name}}"
    assert _validate_case(raw, controls)["status"] == "ready"
    raw["cleanupSteps"] = [{"action": "click", "target": "Delete {{fixture_name}}"}]
    assert _validate_case(raw, controls)["status"] == "ready"
    raw["cleanupSteps"].append({"action": "check_hidden", "target": "{{fixture_name}}"})
    assert _validate_case(raw, controls)["status"] == "ready"


def test_generated_case_cannot_publish_direct_mutation_of_existing_record():
    controls = [{"name": "Delete Apollo", "record": "Apollo", "risk": "write"}, {"name": "Projects"}]
    raw = {"name": "Delete Apollo", "expected": "Apollo removed", "setupSteps": [],
           "steps": [{"action": "click", "target": "Delete Apollo"},
                     {"action": "check_visible", "target": "Projects"}], "cleanupSteps": []}
    result = _validate_case(raw, controls)
    assert result["status"] == "needs_input"
    assert any("existing record" in reason.lower() for reason in result["reasons"])


@pytest.mark.asyncio
async def test_cancel_during_discovery_does_not_resume_approval_or_ai():
    store = MemoryStore()
    ai = FakeAi()
    service = None
    async def discover(session, approved=None):
        await service.cancel(session["id"])
        assert await session["_shouldCancel"]()
        return {"url": session["targetUrl"], "title": "Projects", "controls": [], "states": [], "coverage": {}}
    service = PageAgentService(store, ai, discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects")
    result = await service.advance(session["id"])
    assert result["status"] == "cancelled"
    assert ai.calls == 0


@pytest.mark.asyncio
async def test_failed_ai_step_can_be_retried_without_repeating_discovery():
    store = MemoryStore()
    class RecoveringAi(FakeAi):
        async def generate(self, *args, **kwargs):
            if not self.calls:
                self.calls += 1
                raise ValueError("AI provider unavailable")
            return await super().generate(*args, **kwargs)
    ai = RecoveringAi()
    calls = []
    async def discover(session, approved=None):
        calls.append(session["id"])
        return {"url": session["targetUrl"], "title": "Projects", "controls": [], "states": [], "coverage": {}}
    service = PageAgentService(store, ai, discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects")
    with pytest.raises(ValueError, match="unavailable"):
        await service.advance(session["id"])
    assert (await service.get(session["id"]))["status"] == "failed"
    await service.retry(session["id"])
    completed = await service.advance(session["id"])
    assert completed["status"] == "completed"
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_provider_rate_limit_resumes_without_repeating_discovery():
    class RateLimitedAi(FakeAi):
        async def generate(self, *args, **kwargs):
            if not self.calls:
                self.calls += 1
                raise AiRateLimitError(0)
            return await super().generate(*args, **kwargs)

    async def discover(session, approved=None):
        return {"url": session["targetUrl"], "title": "Projects", "controls": [], "states": [], "coverage": {}}

    service = PageAgentService(MemoryStore(), RateLimitedAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "test Projects")
    result = await service.advance(session["id"])
    assert result["status"] == "completed"
    assert any("continue automatically" in event["text"] for event in result["events"])


@pytest.mark.asyncio
async def test_one_malformed_provider_case_does_not_discard_valid_cases():
    valid = {"name": "Open Projects", "category": "Overview", "expected": "Projects is visible",
             "objectiveId": "verified_workflow", "priority": "P2", "testType": "Functional",
             "setupSteps": [], "steps": [], "cleanupSteps": [],
             "assertion": {"action": "check_visible", "target": "Projects", "value": ""}}

    class MalformedAi:
        async def generate(self, *args, **kwargs):
            invalid = {**valid, "name": "Unknown target", "assertion": {"action": "check_visible", "target": "Invented", "value": ""}}
            raise AiSchemaError("Review drafts", {"summary": "Two drafts", "cases": [valid, invalid]})

    async def discover(session, approved=None):
        return {"url": session["targetUrl"], "title": "Projects", "controls": [
            {"id": "projects", "name": "Projects", "role": "button"}], "states": [], "coverage": {}}

    service = PageAgentService(MemoryStore(), MalformedAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "test Projects")
    result = await service.advance(session["id"])
    assert result["status"] == "completed"
    assert [case["status"] for case in result["cases"]] == ["ready", "needs_input"]


def test_draft_instruction_text_round_trips_through_test_runner_parser():
    steps = [{"action": "click", "target": "Projects"},
             {"action": "type", "target": "Project Name", "value": "{{fixture_name}}"},
             {"action": "check_visible", "target": "{{fixture_name}}"},
             {"action": "check_invalid", "target": "Project Name"}]
    assert parse_instruction(_instruction(steps)) == steps


def test_llm_schema_constrains_targets_to_observed_names_and_requires_an_assertion():
    schema = _case_schema([{"name": "Projects"}, {"name": "Delete Alpha", "record": "Alpha"}])
    case = schema["properties"]["cases"]["items"]
    assert "assertion" in case["required"]
    targets = case["properties"]["assertion"]["properties"]["target"]["enum"]
    assert "Projects" in targets and "Delete {{fixture_name}}" in targets
    assert 'button[name="Projects"]' not in targets


def test_fixture_cleanup_without_delete_warns_but_is_not_mandatory():
    raw = {"name": "Create", "expected": "Fixture is visible", "steps": [
        {"action": "click", "target": "Create Project"},
        {"action": "type", "target": "Project Name", "value": "{{fixture_name}}"},
        {"action": "click", "target": "Create Project"},
        {"action": "check_visible", "target": "{{fixture_name}}"}],
        "cleanupSteps": [{"action": "check_hidden", "target": "{{fixture_name}}"}]}
    case = _validate_case(raw, [{"name": "Create Project"}, {"name": "Project Name"}])
    assert case["status"] == "ready"
    assert case["warnings"] and "remain" in case["warnings"][0]


@pytest.mark.asyncio
async def test_delete_during_discovery_cannot_recreate_conversation():
    store = MemoryStore()
    async def discover(session, approved=None):
        await service.delete(session["id"])
        return {"url": session["targetUrl"], "controls": [], "states": [], "coverage": {}}
    service = PageAgentService(store, FakeAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    stopped = await service.advance(session["id"])
    assert stopped["status"] == "cancelled"
    assert await store.get_record("page_agent", session["id"]) is None
    await PageAgentService(store, FakeAi())._save(session)
    assert await service.list() == []


@pytest.mark.asyncio
async def test_editing_published_draft_updates_saved_cleanup_steps():
    store = MemoryStore()
    service = PageAgentService(store, FakeAi())
    session = await service.create("http://127.0.0.1:5173/", "Test Projects")
    session.update(status="completed", controls=[{"name": "Projects", "role": "button"}], cases=[{
        "id": "draft", "name": "Projects visible", "category": "Projects", "expected": "Projects visible", "status": "ready",
        "setupSteps": [], "steps": [{"action": "check_visible", "target": "Projects"}],
        "cleanupSteps": [{"action": "press_escape"}]}])
    saved = await service.publish(session["id"], "draft")
    await service.edit_case(session["id"], "draft", {"cleanupSteps": []})
    updated = await store.get_record("test", saved["id"])
    assert updated["plan"]["cleanupSteps"] == []
    assert updated["revision"] == 2


def test_saved_rename_updates_assertion_and_cleanup_fixture_references():
    raw = {"steps": [
        {"action": "type", "target": "Project Name", "value": "{{fixture_name}}-edited"},
        {"action": "click", "target": "Save Project"},
        {"action": "check_visible", "target": "{{fixture_name}}"}],
        "cleanupSteps": [{"action": "click", "target": "Delete {{fixture_name}}"}]}
    resolved = _resolve_fixture_references(raw)
    assert resolved["steps"][-1]["target"] == "{{fixture_name}}-edited"
    assert resolved["cleanupSteps"][0]["target"] == "Delete {{fixture_name}}-edited"
    raw["steps"][1]["target"] = "Cancel"
    assert _resolve_fixture_references(raw)["steps"][-1]["target"] == "{{fixture_name}}"


def test_delete_and_validation_batches_cannot_return_generic_create_actions():
    controls = [{"name": "Create Project", "role": "button"},
                {"name": "Delete Alpha", "record": "Alpha", "role": "button"},
                {"name": "Project Name", "role": "textbox", "dialog": "Create Project"}]
    delete = _case_schema(controls, "delete")["properties"]["cases"]["items"]["properties"]
    assert delete["steps"]["items"]["properties"]["target"]["enum"] == ["Delete {{fixture_name}}", "Delete {{fixture_name}}-edited"]
    assert delete["assertion"]["properties"]["action"]["enum"] == ["check_hidden"]
    validation = _case_schema(controls, "validation")["properties"]["cases"]["items"]["properties"]
    assert "click" not in validation["steps"]["items"]["properties"]["action"]["enum"]


def test_semantic_field_case_compiles_observed_form_navigation_and_assertion():
    fields = [{"id": "name", "name": "Project Name", "role": "textbox", "required": True,
               "path": [{"name": "Projects"}, {"name": "Create Project"}]}]
    case = _compile_validation({"name": "Required name", "fieldId": "name", "operation": "clear", "value": "",
        "assertionFieldId": "name", "assertion": "check_invalid", "expectedValue": "", "expected": "Name is required"}, fields)
    assert case["setupSteps"] == [{"action": "click", "target": "Projects"}, {"action": "click", "target": "Create Project"}]
    assert case["steps"] == [{"action": "clear", "target": "Project Name", "value": ""}]
    assert case["assertion"]["action"] == "check_invalid"
    assert case["cleanupSteps"] == [{"action": "press_escape"}]
    assert not case["_issues"]


@pytest.mark.asyncio
async def test_retry_after_failed_approved_action_rediscovers_and_requests_fresh_approval():
    store = MemoryStore()
    calls = []

    async def discover(session, approved=None):
        calls.append(approved)
        if approved and len(calls) == 2:
            raise ValueError("stale control path")
        return {"url": session["targetUrl"], "title": "Projects", "controls": [
            {"id": "edit", "role": "button", "name": "Edit Alpha", "record": "Alpha",
             "risk": "write", "path": [{"id": "projects", "name": "Projects"}]}],
            "approvalRequests": [{"id": "edit", "name": "Edit Alpha", "record": "Alpha"}],
            "states": [], "coverage": {"status": "partial"}}

    service = PageAgentService(store, FakeAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/projects", "test Projects")
    waiting = await service.advance(session["id"])
    await service.respond(session["id"], waiting["pending"]["id"], "approve")
    with pytest.raises(ValueError, match="stale control path"):
        await service.advance(session["id"])
    await service.retry(session["id"])
    refreshed = await service.advance(session["id"])
    assert refreshed["stage"] == "approve"
    assert refreshed["pending"]["kind"] == "permission"
    assert calls == [None, waiting["controls"][-1], None]


@pytest.mark.asyncio
async def test_unknown_expected_outcome_is_asked_inline_then_resumes():
    store = MemoryStore()
    class UncertainAi:
        async def generate(self, *_args, **_kwargs):
            return {"value": {"summary": "One uncertain result", "cases": [{
                "name": "Open Projects", "category": "Projects", "expected": "", "setupSteps": [],
                "steps": [{"action": "click", "target": "Projects"},
                          {"action": "check_visible", "target": "Projects"}], "cleanupSteps": []}]},
                "metadata": {"model": "mock"}}
    async def discover(session, approved=None):
        return {"url": session["targetUrl"], "title": "Home", "controls": [
            {"id": "projects", "name": "Projects", "role": "button", "risk": "safe"}],
            "states": [], "coverage": {"status": "partial"}}
    service = PageAgentService(store, UncertainAi(), discover=discover)
    session = await service.create("http://127.0.0.1:5173/", "test Projects")
    waiting = await service.advance(session["id"])
    assert waiting["pending"]["caseId"] == waiting["cases"][0]["id"]
    assert waiting["status"] == "waiting_for_user"
    await service.respond(session["id"], waiting["pending"]["id"], "Projects page is visible")
    completed = await service.advance(session["id"])
    assert completed["status"] == "completed"
    assert completed["cases"][0]["status"] == "ready"
