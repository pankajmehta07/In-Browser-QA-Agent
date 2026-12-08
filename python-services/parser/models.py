from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class ActionScope:
    """Optional exact container scope; an empty name selects an unnamed container."""
    role: Literal["dialog", "alertdialog", "form"]
    name: str


@dataclass
class ParsedStep:
    action: str           # goto | type | click | check_visible | check_contains | wait_for_change
    target: str
    value: str | None = None   # type/check_contains value, or wait_for_change seconds
    scope: ActionScope | None = None


@dataclass
class ParseResult:
    success: bool
    steps: list[ParsedStep]
    raw_input: str
    cleaned_input: str | None  # what we actually parsed
    error: str | None = None
    recovery: str | None = None  # which recovery path was used
    # none | markdown_stripped | wrapped_in_array


@dataclass
class StepExecutionResult:
    step_number: int
    action: str
    target: str
    value: str | None

    status: str          # passed | failed
    duration_ms: int
    error: str | None = None

    # for click steps
    selector_used: str | None = None
    was_healed: bool = False
    old_selector: str | None = None
    new_selector: str | None = None
    resolution_strategy: str | None = None
    confidence: float | None = None
    scope: ActionScope | None = None


@dataclass
class RunResult:
    status: str                    # passed | failed
    total_steps: int
    passed_steps: int
    failed_steps: int
    duration_ms: int
    steps: list[StepExecutionResult] = field(default_factory=list)


@dataclass(frozen=True)
class PlanReview:
    """Judge outcome for a proposed plan; "unavailable" leaves semantic validation to the user."""
    status: Literal["approved", "rejected", "unavailable"]
    reason: str
    issues: tuple[str, ...] = ()
    judge: str | None = None  # label of the judging model, when one was available
