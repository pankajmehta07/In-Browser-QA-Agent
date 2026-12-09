"""Minimal reviewed definitions for suite boundary tests."""

from core.saved_plan import PreparedPlan
from parser.test_plan import TestPlan


def prepared_plan(test_id, *, revision=1, configuration=None):
    plan = TestPlan(schema_version=1, steps=[{"action": "check_visible", "target": "Ready"}])
    return PreparedPlan(test_id, revision, {"name": test_id, "instruction": "Check Ready",
        "plan": plan.model_dump(), "configuration": configuration or {}}, plan)
