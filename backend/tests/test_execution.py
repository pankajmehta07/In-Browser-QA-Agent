import pytest
import re

from backend.execution import execute_scenario, execute_suite


class MemoryStore:
    def __init__(self):
        self.test = {"id": "test-1", "name": "Login", "revision": 2, "targetUrl": "http://127.0.0.1:5173/",
                     "instruction": "Click Login.", "variant": "original", "reruns": 1,
                     "plan": {"steps": [{"action": "click", "target": "Login"}], "prerequisites": []}}
        self.saved = []

    async def get_record(self, kind, record_id):
        return self.test if (kind, record_id) == ("test", "test-1") else None

    async def list_records(self, kind, limit):
        return [self.test] if kind == "test" else []

    async def list_test_revisions(self, test_id):
        return [self.test]

    async def save_run(self, result):
        self.saved.append(result)
        return {"id": f"run-{len(self.saved)}"}


@pytest.mark.asyncio
async def test_saved_plan_executes_and_records_run_without_llm():
    store = MemoryStore()

    async def runner(steps, **kwargs):
        assert steps == [{"action": "click", "target": "Login"}]
        assert kwargs["target_url"] == store.test["targetUrl"]
        return {"status": "passed", "durationMs": 45, "steps": []}

    result = await execute_scenario({"testId": "test-1"}, store, runner=runner)
    assert result["savedRunId"] == "run-1"
    assert result["parser"]["source"] == "saved_plan"
    assert result["testRevision"] == 2
    assert store.saved[0]["status"] == "passed"


@pytest.mark.asyncio
async def test_custom_name_saved_plan_passes_collision_guards_to_runner():
    from backend.tests.test_custom_record_names import custom_case, controls
    store = MemoryStore()
    store.test.update(sourcePageAgentId="origin", plan=custom_case())
    original = store.get_record
    async def get_record(kind, record_id):
        return {"controls": controls()} if kind == "page_agent" else await original(kind, record_id)
    store.get_record = get_record
    async def runner(steps, **kwargs):
        assert kwargs["record_guards"] == [{"phase": "test", "index": 2, "name": "Improve UI"}]
        return {"status": "passed", "steps": []}
    result = await execute_scenario({"testId": "test-1"}, store, runner=runner)
    assert result["status"] == "passed"


@pytest.mark.asyncio
async def test_login_credentials_are_bound_at_runtime_and_redacted_from_saved_results():
    store = MemoryStore()
    store.test.update(credentialRef="page-agent-login:session", useSavedSession=False,
                      plan={"steps": [{"action": "type", "target": "Password", "value": "{{login_password}}"}], "prerequisites": []})
    async def read_secret(ref):
        assert ref == "page-agent-login:session"
        return {"login_password": "passed", "login_username": "qa@example.com"}
    store.read_secret = read_secret
    async def runner(steps, **kwargs):
        assert steps[0]["value"] == "passed"
        return {"status": "passed", "generatedSteps": steps, "steps": [{"status": "passed", "name": "Type into Password"}]}
    result = await execute_scenario({"testId": "test-1"}, store, runner=runner)
    assert result["status"] == "passed"
    assert store.saved[0]["generatedSteps"][0]["value"] == "[redacted]"


@pytest.mark.asyncio
async def test_suite_runs_selected_saved_test():
    store = MemoryStore()

    async def runner(*_, **__):
        return {"status": "passed", "durationMs": 10, "steps": []}

    result = await execute_suite({"testIds": ["test-1"]}, store, runner=runner)
    assert result["status"] == "passed"
    assert result["passedCount"] == 1
    assert result["tests"][0]["result"]["savedRunId"] == "run-1"


@pytest.mark.asyncio
async def test_saved_session_is_loaded_for_the_exact_target_origin():
    store = MemoryStore()
    observed = {}
    async def read_secret(key):
        observed["key"] = key
        return {"cookies": [], "origins": []}
    store.read_secret = read_secret

    async def runner(_steps, **kwargs):
        observed.update(kwargs)
        return {"status": "passed", "durationMs": 1, "steps": []}

    await execute_scenario({"testId": "test-1", "useSavedSession": True}, store, runner=runner)
    assert observed["key"] == "session:http://127.0.0.1:5173"
    assert observed["storage_state"] == {"cookies": [], "origins": []}


@pytest.mark.asyncio
async def test_published_case_retains_its_saved_session_requirement():
    store = MemoryStore()
    store.test["useSavedSession"] = True

    async def read_secret(key):
        return {"cookies": [], "origins": []}
    store.read_secret = read_secret

    async def runner(_steps, **kwargs):
        assert kwargs["use_saved_session"] is True
        assert kwargs["storage_state"] == {"cookies": [], "origins": []}
        return {"status": "passed", "steps": []}

    result = await execute_scenario({"testId": "test-1"}, store, runner=runner)
    assert result["status"] == "passed"


@pytest.mark.asyncio
async def test_saved_signed_out_test_is_not_overridden_by_suite_session_setting():
    store = MemoryStore()
    store.test["useSavedSession"] = False
    async def read_secret(_key):
        pytest.fail("A signed-out test must not load saved credentials")
    store.read_secret = read_secret
    async def runner(_steps, **kwargs):
        assert kwargs["use_saved_session"] is False
        assert "storage_state" not in kwargs
        return {"status": "passed", "steps": []}
    result = await execute_scenario({"testId": "test-1", "useSavedSession": True}, store, runner=runner)
    assert result["status"] == "passed"


@pytest.mark.asyncio
async def test_saved_session_request_fails_when_no_session_exists():
    store = MemoryStore()
    async def read_secret(_key):
        return None
    store.read_secret = read_secret
    with pytest.raises(ValueError, match="Set up a saved session"):
        await execute_scenario({"testId": "test-1", "useSavedSession": True}, store)


@pytest.mark.asyncio
async def test_saved_agent_plan_passes_setup_and_cleanup_to_runner():
    store = MemoryStore()
    store.test["plan"].update({"version": 2,
        "setupSteps": [{"action": "click", "target": "Create Project"}],
        "cleanupSteps": [{"action": "click", "target": "Delete Project"}]})
    observed = {}
    async def runner(steps, **kwargs):
        observed.update(kwargs)
        return {"status": "passed", "durationMs": 1, "steps": []}
    await execute_scenario({"testId": "test-1"}, store, runner=runner)
    assert observed["setup_steps"] == store.test["plan"]["setupSteps"]
    assert observed["cleanup_steps"] == store.test["plan"]["cleanupSteps"]


@pytest.mark.asyncio
async def test_agent_fixture_name_is_unique_for_each_execution_and_shared_with_cleanup():
    store = MemoryStore()
    store.test["sourcePageAgentId"] = "agent-1"
    store.test["plan"].update({"version": 2,
        "steps": [{"action": "type", "target": "Project Name", "value": "{{fixture_name}}"}],
        "cleanupSteps": [{"action": "click", "target": "Delete {{fixture_name}}"}]})
    observed = []
    async def runner(steps, **kwargs):
        observed.append((steps, kwargs["cleanup_steps"]))
        return {"status": "passed", "durationMs": 1, "steps": []}
    await execute_scenario({"testId": "test-1", "reruns": 2}, store, runner=runner)
    first, second = observed
    assert first[0][0]["value"] != second[0][0]["value"]
    for steps, cleanup in observed:
        name = steps[0]["value"]
        assert re.fullmatch(r"QA-Agent-[0-9a-f]{12}", name)
        assert cleanup[0]["target"] == f"Delete {name}"


@pytest.mark.asyncio
async def test_saved_agent_plan_rechecks_observed_control_types_before_execution():
    store = MemoryStore()
    store.test["sourcePageAgentId"] = "agent-1"
    store.test["plan"]["steps"] = [{"action": "type", "target": "Project Owner", "value": "Test Owner"}]
    original_get = store.get_record
    async def get_record(kind, record_id):
        if kind == "page_agent":
            return {"controls": [{"id": "owner", "tag": "select", "role": "combobox", "name": "Project Owner",
                "options": [{"label": "Neev Badu", "value": "neev"}]}]}
        return await original_get(kind, record_id)
    store.get_record = get_record
    async def runner(*args, **kwargs):
        pytest.fail("Invalid test must be blocked before browser actions")
    with pytest.raises(ValueError, match="Project Owner.*dropdown"):
        await execute_scenario({"testId": "test-1"}, store, runner=runner)
