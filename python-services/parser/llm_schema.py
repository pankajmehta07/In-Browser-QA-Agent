"""Live LLM response contracts, separate from the versioned saved-plan format."""

import math
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
)

from parser.models import ActionScope, ParsedStep


NonEmptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class ScopeSchema(_StrictModel):
    role: Literal["dialog", "alertdialog", "form"]
    name: Annotated[str, StringConstraints(strip_whitespace=True)]


class _ScopedAction(_StrictModel):
    target: NonEmptyText
    scope: ScopeSchema | None = None


class TargetAction(_ScopedAction):
    action: Literal["goto", "click", "check_visible"]
    value: None = None


class ValueAction(_ScopedAction):
    action: Literal["type", "check_contains"]
    value: NonEmptyText


class WaitAction(_StrictModel):
    action: Literal["wait_for_change"]
    target: NonEmptyText
    value: NonEmptyText | None = None
    scope: None = None

    @field_validator("value")
    @classmethod
    def valid_timeout(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                seconds = float(value)
            except ValueError as error:
                raise ValueError("Wait timeout must be a number of seconds from 1 to 30") from error
            if not math.isfinite(seconds) or not 1 <= seconds <= 30:
                raise ValueError("Wait timeout must be a finite number of seconds from 1 to 30")
        return value


Action = Annotated[TargetAction | ValueAction | WaitAction, Field(discriminator="action")]
ActionPlan = Annotated[list[Action], Field(min_length=1)]
ACTION_PLAN_ADAPTER = TypeAdapter(ActionPlan, config=ConfigDict(strict=True))


class FinalResponse(_StrictModel):
    kind: Literal["answer", "done"]
    answer: NonEmptyText
    sources: list[str] = Field(default_factory=list)
    steps: list[Action] = Field(max_length=0)


class TestResponse(_StrictModel):
    kind: Literal["test"]
    answer: None = None
    steps: ActionPlan


class BrowseResponse(_StrictModel):
    kind: Literal["browse"]
    answer: None = None
    steps: list[TargetAction] = Field(min_length=1, max_length=1)

    @field_validator("steps")
    @classmethod
    def navigation_only(cls, steps: list[TargetAction]) -> list[TargetAction]:
        if steps[0].action != "goto":
            raise ValueError("Browse requires exactly one goto action")
        return steps


Response = Annotated[FinalResponse | TestResponse | BrowseResponse, Field(discriminator="kind")]
RESPONSE_ADAPTER = TypeAdapter(Response)


def to_parsed_step(step: Action) -> ParsedStep:
    scope = ActionScope(role=step.scope.role, name=step.scope.name) if step.scope else None
    return ParsedStep(action=step.action, target=step.target, value=step.value, scope=scope)


def validation_error_summary(error: ValidationError) -> str:
    """Bound correction feedback and omit rejected field values."""
    messages = []
    for issue in error.errors(include_input=False, include_context=False, include_url=False)[:5]:
        path = ".".join(str(part) for part in issue["loc"]) or "response"
        message = issue["msg"]
        if issue["type"] in ("union_tag_invalid", "union_tag_not_found"):
            message = "A supported kind or action discriminator is required"
        messages.append(f"{path}: {message}")
    return "; ".join(messages)[:800]
