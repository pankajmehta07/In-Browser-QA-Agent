"""Versioned storage contract; execution is integrated separately."""

from typing import Literal
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from parser.test_configuration import TestConfiguration


LEGACY_ACTIONS = {"goto", "type", "click", "check_visible", "check_contains"}
GLOBAL_ACTIONS = {"press_escape", "check_url", "check_page_title"}


class PlanStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal[
        "goto", "navigate", "type", "clear", "click", "double_click", "confirm_click",
        "select", "set_range", "check", "uncheck", "press", "press_escape", "hover", "wait_for",
        "check_visible", "check_hidden", "check_contains", "check_text", "check_value",
        "check_enabled", "check_disabled", "check_checked", "check_unchecked",
        "check_valid", "check_invalid", "check_url", "check_page_title",
    ]
    target: str = Field(default="", max_length=2000)
    value: str | None = Field(default=None, max_length=10000)

    @model_validator(mode="after")
    def required_value(self):
        if self.action not in GLOBAL_ACTIONS and not self.target.strip():
            raise ValueError("Target must not be blank")
        if self.action in {"type", "check_contains", "select", "set_range", "press",
                           "check_text", "check_value", "confirm_click", "check_url", "check_page_title"} and self.value is None:
            raise ValueError("This action requires a value")
        if self.action == "navigate":
            TestConfiguration(target_url=self.target)
        if self.action == "set_range":
            try:
                valid = Decimal(self.value).is_finite()
            except InvalidOperation:
                valid = False
            if not valid:
                raise ValueError("Range value must be a finite number")
        if self.action in {"check_url", "check_page_title", "press", "confirm_click"} and not self.value.strip():
            raise ValueError("This action requires a nonblank value")
        return self


class TestPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1, 2]
    setup: list[PlanStep] = Field(default_factory=list, max_length=100)
    steps: list[PlanStep] = Field(min_length=1, max_length=200)
    cleanup: list[PlanStep] = Field(default_factory=list, max_length=100)

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value

    @model_validator(mode="after")
    def preserve_legacy_contract(self):
        if self.schema_version == 1 and any(
            step.action not in LEGACY_ACTIONS for step in [*self.setup, *self.steps, *self.cleanup]
        ):
            raise ValueError("These control actions require schema_version 2")
        return self
