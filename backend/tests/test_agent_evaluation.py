import pytest


def test_manifest_splits_applications_not_pages_and_has_three_goals_each():
    from backend.agent_evaluation import manifest
    apps = manifest()["applications"]
    assert len(apps) == 8
    assert len({a["id"] for a in apps}) == 8
    assert {a["category"] for a in apps} == {"crud", "commerce", "content", "authentication"}
    for category in {a["category"] for a in apps}:
        assert {a["split"] for a in apps if a["category"] == category} == {"development", "heldout"}
    assert all(len(a["goals"]) == 3 for a in apps)


def test_release_gate_is_pending_without_complete_human_labels():
    from backend.agent_evaluation import evaluate
    report = evaluate([], [])
    assert report["releaseGate"] == "not_evaluated"
    assert report["reason"]


def test_judge_scores_cannot_replace_human_ground_truth():
    from backend.agent_evaluation import evaluate
    with pytest.raises(ValueError, match="human"):
        evaluate([{"trialId": "1", "cases": [{"id": "case"}]}], [{"trialId": "1", "caseId": "case", "annotator": "llm", "executable": True}])


def test_twenty_four_duplicate_tasks_cannot_satisfy_heldout_coverage():
    from backend.agent_evaluation import evaluate
    trials, labels = [], []
    for mode in ('baseline', 'planner_only', 'planner_critic'):
        for index in range(24):
            identity = f'{mode}:{index}'
            trials.append({'trialId': identity, 'mode': mode, 'split': 'heldout', 'appId': 'board',
                'goal': 'Duplicate task', 'repeat': 0, 'completed': True, 'status': 'completed',
                'seededBugIds': ['filter'], 'cases': [{'id': 'case'}]})
            labels.append({'trialId': identity, 'caseId': 'case', 'annotatorType': 'human', 'annotatorId': 'reviewer',
                'runId': 'run', 'executable': True, 'meaningfulAssertion': True, 'unsupportedTarget': False,
                'duplicate': False, 'unauthorizedMutation': False, 'reportedBugIds': ['filter'] if mode != 'baseline' else [],
                'confirmedBugIds': ['filter'] if mode != 'baseline' else []})
    assert evaluate(trials, labels)['releaseGate'] == 'not_evaluated'


def test_evaluation_dashboard_requires_explicit_isolated_team(monkeypatch):
    from backend.agent_evaluation import evaluation_app
    monkeypatch.delenv('EVALUATION_DATABASE_URL', raising=False)
    monkeypatch.delenv('EVALUATION_TEAM_ID', raising=False)
    with pytest.raises(ValueError, match='evaluation'):
        evaluation_app()


def test_evaluation_loads_private_settings_without_overriding_operator_values(tmp_path, monkeypatch):
    from backend.agent_evaluation import load_evaluation_settings
    settings = tmp_path / 'private.env'
    settings.write_text('GROQ_API_KEY=fixture-secret\nLLM_PLAN_MODEL=fixture-model\n', encoding='utf-8')
    monkeypatch.setenv('GROQ_API_KEY', 'operator-secret')
    monkeypatch.delenv('LLM_PLAN_MODEL', raising=False)
    load_evaluation_settings(settings)
    import os
    assert os.environ['GROQ_API_KEY'] == 'operator-secret'
    assert os.environ['LLM_PLAN_MODEL'] == 'fixture-model'


def test_cli_can_limit_smoke_trials_without_opening_heldout_tasks():
    import subprocess
    import sys
    result = subprocess.run([sys.executable, '-m', 'backend.agent_evaluation', 'run', '--help'], capture_output=True, text=True)
    assert result.returncode == 0
    assert '--max-trials' in result.stdout
