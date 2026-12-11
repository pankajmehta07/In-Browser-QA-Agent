"""Opt-in adaptive contracts. Existing v2 schemas and saved digests are unchanged."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from backend.agent_contracts import AgentOptions, Binding, Strict, digest


def exact_origin(value):
    parts = urlsplit(value)
    _ = parts.port
    if (parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password
            or parts.path not in {"", "/"} or parts.query or parts.fragment):
        raise ValueError("Supply an exact HTTP(S) origin without credentials or a path.")
    return f"{parts.scheme}://{parts.netloc}".rstrip("/")


class AuthorizationScope(Strict):
    version: Literal[1] = 1
    profile: Literal["browse", "workflow"] = "browse"
    navigationOrigins: list[str] = Field(default_factory=list, max_length=10)
    apiOrigins: list[str] = Field(default_factory=list, max_length=20)
    readPostEndpoints: list[str] = Field(default_factory=list, max_length=20)
    permittedActions: list[Literal["browse", "search", "submit", "fixture", "authenticate"]] = Field(default_factory=list)
    credentialRef: str = ""
    disposableRecordsOnly: Literal[True] = True

    @field_validator("navigationOrigins", "apiOrigins")
    @classmethod
    def origins(cls, values):
        return list(dict.fromkeys(exact_origin(v) for v in values))

    @model_validator(mode="after")
    def permissions(self):
        allowed = {"browse", "search"} if self.profile == "browse" else {"browse", "search", "submit", "fixture", "authenticate"}
        if not self.permittedActions:
            self.permittedActions = sorted(allowed)
        if not set(self.permittedActions) <= allowed:
            raise ValueError("Browsing authorization cannot grant write actions.")
        for endpoint in self.readPostEndpoints:
            parts = urlsplit(endpoint)
            if (parts.query or parts.fragment or parts.username or parts.password or not parts.path
                    or exact_origin(f"{parts.scheme}://{parts.netloc}") not in self.navigationOrigins + self.apiOrigins):
                raise ValueError("Read-only POST exceptions require an exact approved origin and path.")
        return self


class AdaptiveOptions(AgentOptions):
    profile: Literal["planner_critic", "planner_only"] = "planner_only"
    authorization: AuthorizationScope = Field(default_factory=AuthorizationScope)
    autoRun: bool = True
    maxReplans: int = Field(default=3, ge=0, le=3)


class ControlIntent(Strict):
    name: str = Field(default="", max_length=200)
    role: str = Field(default="", max_length=40)
    containerName: str = Field(default="", max_length=200)
    containerRole: str = Field(default="", max_length=40)


class IntentStep(Strict):
    action: Literal["click", "type", "clear", "select", "set_range", "check", "uncheck", "press", "hover", "scroll",
        "check_visible", "check_hidden", "check_text", "check_contains", "check_value", "check_enabled", "check_disabled",
        "check_checked", "check_unchecked", "check_valid", "check_invalid", "check_url", "check_title", "check_count"]
    target: ControlIntent = Field(default_factory=ControlIntent)
    value: str = Field(default="", max_length=2000)
    recordBinding: str = ""

    @model_validator(mode="after")
    def discriminating(self):
        if self.action not in {"check_url", "check_title"} and not self.target.name:
            raise ValueError("A control intent requires an exact semantic name.")
        if self.action in {"check_contains", "check_url", "check_title"} and not self.value.strip():
            raise ValueError("An outcome predicate cannot be empty.")
        if self.action == "check_count" and (not self.value.isdigit() or int(self.value) > 10000):
            raise ValueError("Count assertions require an integer between zero and 10000.")
        return self


class TestIntent(Strict):
    __test__ = False
    name: str = Field(min_length=1, max_length=200)
    expected: str = Field(min_length=1, max_length=2000)
    category: str = Field(default="Workflow", max_length=100)
    expectationSource: Literal["native_constraint", "tester_requirement", "observed", "hypothesis"] = "hypothesis"
    requirementId: str = ""
    objectives: list[str] = Field(default_factory=list, max_length=20)
    prerequisites: list[str] = Field(default_factory=list, max_length=10)
    testData: list[Binding] = Field(default_factory=list, max_length=20)
    setupSteps: list[IntentStep] = Field(default_factory=list, max_length=20)
    steps: list[IntentStep] = Field(default_factory=list, max_length=40)
    assertions: list[IntentStep] = Field(min_length=1, max_length=15)
    cleanupSteps: list[IntentStep] = Field(default_factory=list, max_length=15)

    @model_validator(mode="after")
    def assertions_only(self):
        if any(not s.action.startswith("check_") for s in self.assertions):
            raise ValueError("Outcome predicates cannot interact with the application.")
        if self.expectationSource == "native_constraint" and any(s.action not in {"check_valid", "check_invalid"} for s in self.assertions):
            raise ValueError("Native-constraint outcomes must use native validity assertions.")
        names = [b.name for b in self.testData]
        if len(set(names)) != len(names) or any(b.value == "{{" + b.name + "}}" for b in self.testData):
            raise ValueError("Bindings require unique names and concrete values.")
        import re
        if any(re.search(r"password|secret|token|api.?key", b.name, re.I) for b in self.testData):
            raise ValueError("Credentials require encrypted references, not test data.")
        return self


class ExplorationAction(Strict):
    stateId: str = ""
    controlRef: str
    action: Literal["click", "select", "press", "hover", "type", "clear", "scroll"]
    value: str = ""
    reason: str = ""


class Proposal(Strict):
    objectives: list[str] = Field(default_factory=list, max_length=20)
    cases: list[TestIntent] = Field(default_factory=list, max_length=5)
    explore: ExplorationAction | None = None
    inspectRegion: str = ""
    complete: bool = False
    question: str = ""
    inputKind: Literal["clarification", "credentials"] = "clarification"


class RuntimeBinding(Strict):
    controlRef: str
    reason: str


class DraftRefinement(Strict):
    draft: TestIntent
    summary: str = Field(min_length=1, max_length=800)


def intent_digest(case):
    return digest(case.model_dump() if isinstance(case, TestIntent) else TestIntent.model_validate(case).model_dump())
