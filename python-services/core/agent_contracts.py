"""Version-two agent decisions: model output is data, never executable code."""

import hashlib
import json
from typing import Literal
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field


DEFAULT_MAX_ACTIONS = 60


class ExplorationLimit(ValueError):
    """A bounded exploration stop, not an application/provider failure."""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class AgentOptions(Strict):
    maxPages: int = Field(default=20, ge=1, le=200)
    maxStates: int = Field(default=40, ge=1, le=400)
    maxDepth: int = Field(default=3, ge=0, le=10)
    timeoutSeconds: int = Field(default=300, ge=10, le=1800)
    tokenBudget: int = Field(default=50000, ge=1000, le=500000)
    maxActions: int = Field(default=DEFAULT_MAX_ACTIONS, ge=1, le=400)
    batchSize: int = Field(default=5, ge=1, le=5)
    profile: Literal["planner_critic", "planner_only"] = "planner_critic"
    # rules_first: deterministic read-only inspections first, then at most a few model Explorer calls.
    exploration: Literal["rules_first", "model"] = "rules_first"
    screenshotConsent: bool = False
    readPostPaths: list[str] = Field(default_factory=list, max_length=20)


class Decision(Strict):
    action: Literal["visit", "interact", "ask", "finish"]
    stateId: str
    controlRef: str
    value: str
    question: str
    reason: str
    intent: Literal["navigate", "inspect_form", "inspect_options", "dismiss", "submit", "modify_record", "unknown"] = "unknown"
    inputKind: Literal["clarification", "credentials"] = "clarification"
    interaction: Literal["click", "select", "hover", "press", "type", "clear", "set_range", "check", "uncheck"] = "click"


class Step(Strict):
    stateId: str
    controlRef: str
    action: Literal["click", "type", "clear", "select", "set_range", "check", "uncheck", "press", "hover",
        "check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled",
        "check_disabled", "check_checked", "check_unchecked", "check_valid", "check_invalid"]
    value: str
    recordBinding: str = ""
    recordOutcomeBinding: str = ""


class Binding(Strict):
    name: str
    value: str


class Draft(Strict):
    name: str
    category: str
    expected: str
    expectationSource: Literal["native_constraint", "tester_requirement", "observed", "hypothesis"]
    requirementId: str
    credentialRef: str = ""
    outcomeClass: Literal["navigation_rendering", "native_validation", "field_state", "persistence_mutation", "unspecified"] = "unspecified"
    evidence: list[str]
    prerequisites: list[str]
    testData: list[Binding]
    setupSteps: list[Step]
    steps: list[Step]
    assertions: list[Step]
    cleanupSteps: list[Step]


class Batch(Strict):
    cases: list[Draft] = Field(max_length=5)
    questions: list[str] = Field(max_length=5)
    inputKind: Literal["clarification", "credentials"] = "clarification"
    coverageComplete: bool = True
    remainingObjectives: list[str] = Field(default_factory=list, max_length=20)


class Verdict(Strict):
    caseIndex: int
    decision: Literal["accept", "revise", "needs_input"]
    reasons: list[str]
    evidence: list[str]


class Review(Strict):
    verdicts: list[Verdict] = Field(max_length=5)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def public_url(url):
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc.split("@")[-1], parts.path, "", ""))


def strict_schema(model):
    schema = model.model_json_schema()
    def visit(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                node["additionalProperties"] = False
                node["required"] = list(node.get("properties", {}))
            for value in node.values():
                visit(value)
            node.pop("default", None)
        elif isinstance(node, list):
            for item in node:
                visit(item)
    visit(schema)
    return schema
