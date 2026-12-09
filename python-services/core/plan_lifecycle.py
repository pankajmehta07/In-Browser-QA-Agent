"""Preflight and bind reviewed plans without opening browsers or changing records."""

import os
import re
import uuid
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import ValidationError

from parser.test_configuration import TestConfiguration
from parser.test_plan import TestPlan


PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]{0,99})\s*\}\}")


class ExecutionPreflightError(ValueError):
    """Known validation failure before any browser activity."""


def origin(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ExecutionPreflightError("The configured target must be an HTTP(S) URL without credentials")
    return parsed.scheme, parsed.hostname.lower(), parsed.port or (443 if parsed.scheme == "https" else 80)


def bind_plan(plan, variables, *, preview=False):
    values = dict(variables)
    fields = [value for step in [*plan.setup, *plan.steps, *plan.cleanup]
              for value in (step.target, step.value) if isinstance(value, str)]
    names = {match[1] for value in fields for match in PLACEHOLDER.finditer(value)}
    if "fixture_name" in names and "fixture_name" not in values:
        values["fixture_name"] = "QA-Agent-" + ("0" * 12 if preview else uuid.uuid4().hex[:12])
    missing = names - values.keys()
    if missing:
        raise ExecutionPreflightError("Supply values for test variables: " + ", ".join(sorted(missing)))
    data = plan.model_dump()
    for phase in ("setup", "steps", "cleanup"):
        for step in data[phase]:
            for field in ("target", "value"):
                if isinstance(step[field], str):
                    bound = PLACEHOLDER.sub(lambda match: values[match[1]], step[field])
                    if "{{" in bound or "}}" in bound:
                        raise ExecutionPreflightError("Resolve malformed or nested placeholders before execution")
                    step[field] = bound
    try:
        bound = TestPlan.model_validate(data)
    except ValidationError as exc:
        raise ExecutionPreflightError("Bound variables do not satisfy the reviewed action contract") from exc
    return bound, {name: values[name] for name in sorted(names)}


def plan_settings(snapshot, plan):
    count = snapshot.get("reruns", 1)
    if type(count) is not int or not 1 <= count <= 5:
        raise ExecutionPreflightError("Choose between one and five explicit repeat runs")
    if snapshot.get("variant", "original") not in {"original", "changed", "flaky"}:
        raise ExecutionPreflightError("Unsupported demo variant")
    try:
        config = TestConfiguration.model_validate(snapshot.get("configuration", {}))
    except ValidationError as exc:
        raise ExecutionPreflightError("Review the saved test configuration before execution") from exc
    if config.use_saved_session:
        raise ExecutionPreflightError("Saved-session execution requires the secure session integration; no browser was started")
    bind_plan(plan, config.variables, preview=True)
    return config


@dataclass(frozen=True)
class ExecutionOptions:
    target_url: str
    expected_origin: tuple
    headless: bool
    slow_mo: int
    count: int
    configuration: TestConfiguration


def execution_options(prepared, approved_url):
    config = plan_settings(prepared.snapshot, prepared.plan)
    try:
        TestConfiguration(target_url=approved_url)
    except ValidationError as exc:
        raise ExecutionPreflightError("Review the operator-configured HTTP(S) target URL") from exc
    expected_origin = origin(approved_url)
    target = config.target_url or approved_url
    if origin(target) != expected_origin:
        raise ExecutionPreflightError("The saved target must remain within the operator-configured origin")
    variant = prepared.snapshot.get("variant", "original")
    if variant != "original":
        parsed = urlsplit(target)
        if expected_origin[1] not in {"127.0.0.1", "localhost"} or expected_origin[2] != 5173:
            raise ExecutionPreflightError("Changed/flaky variants are restricted to the local demo on port 5173")
        query = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key != "variant"]
        target = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode([*query, ("variant", variant)]), parsed.fragment))
    headless = os.getenv("QA_HEADLESS", "true").strip().lower()
    slow_mo = os.getenv("QA_SLOW_MO", "0").strip()
    if headless not in {"true", "false"} or not slow_mo.isdecimal() or len(slow_mo) > 4 or not 0 <= int(slow_mo) <= 2000:
        raise ExecutionPreflightError("Set QA_HEADLESS to true/false and QA_SLOW_MO to an integer from 0 to 2000")
    return ExecutionOptions(target, expected_origin, headless == "true", int(slow_mo), prepared.snapshot.get("reruns", 1), config)
