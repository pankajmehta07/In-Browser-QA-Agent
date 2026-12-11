from backend.import_legacy import aggregate_run_metrics


def test_legacy_run_metrics_include_nested_suite_executions():
    runs = [
        {"result": {"status": "passed", "steps": []}},
        {"result": {"type": "suite", "tests": [
            {"result": {"status": "failed", "steps": []}},
            {"result": {"status": "passed", "steps": [{"wasHealed": True}]}}
        ]}},
    ]
    metrics = aggregate_run_metrics(runs)
    assert metrics == {"totalExecutions": 3, "passedExecutions": 2,
                       "failedExecutions": 1, "flakyExecutions": 0, "healedExecutions": 1}
