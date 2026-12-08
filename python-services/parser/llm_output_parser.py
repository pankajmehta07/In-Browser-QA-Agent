import json
import re

from pydantic import ValidationError

from parser.llm_schema import ACTION_PLAN_ADAPTER, to_parsed_step, validation_error_summary
from parser.models import ParseResult
from utils.logger import log_info, log_success, log_warning, log_error


def parse_llm_output(raw: str) -> ParseResult:
    """
    Parse LLM output into a list of validated ParsedStep objects.

    Handles:
      - Clean JSON array
      - JSON wrapped in markdown fences
      - Single step object not in array
    """
    log_info("Parsing LLM output...")

    cleaned, recovery = _clean_raw_input(raw)

    if not cleaned:
        log_error("Could not extract any JSON from LLM output.")
        return ParseResult(
            success=False,
            steps=[],
            raw_input=raw,
            cleaned_input=None,
            error="Could not extract JSON from input.",
            recovery=recovery,
        )

    # parse JSON
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as error:
        log_error(f"JSON decode failed: {error}")
        return ParseResult(
            success=False,
            steps=[],
            raw_input=raw,
            cleaned_input=cleaned,
            error=f"JSON decode error: {error}",
            recovery=recovery,
        )

    # single dict, not a list
    if isinstance(parsed, dict):
        log_warning("LLM returned a single step object — wrapping in array.")
        parsed = [parsed]
        recovery = recovery or "wrapped_in_array"

    if not isinstance(parsed, list):
        log_error(f"Expected list of steps, got {type(parsed).__name__}.")
        return ParseResult(
            success=False,
            steps=[],
            raw_input=raw,
            cleaned_input=cleaned,
            error=f"Expected list of steps, got {type(parsed).__name__}.",
            recovery=recovery,
        )

    try:
        validated = ACTION_PLAN_ADAPTER.validate_python(parsed)
    except ValidationError as error:
        reason = validation_error_summary(error)
        log_error(f"Action plan rejected: {reason}")
        return ParseResult(
            success=False,
            steps=[],
            raw_input=raw,
            cleaned_input=cleaned,
            error=f"Invalid action plan: {reason}",
            recovery=recovery,
        )

    steps = [to_parsed_step(step) for step in validated]
    log_success(f"Parsed {len(steps)} steps successfully.")
    return ParseResult(
        success=True,
        steps=steps,
        raw_input=raw,
        cleaned_input=cleaned,
        error=None,
        recovery=recovery,
    )


# ── private helpers ────────────────────────────────────────────────────────────

def _clean_raw_input(raw: str) -> tuple[str | None, str | None]:
    """
    Clean raw LLM output and return (cleaned_json_string, recovery_label).

    Recovery labels:
      None              — input was already clean
      markdown_stripped — removed markdown fences
      extracted_from_prose — JSON object or array embedded anywhere in prose
    """
    stripped = raw.strip()

    # already looks like raw JSON
    if stripped.startswith("[") or stripped.startswith("{"):
        return stripped, None

    # markdown fences
    # handles ```json ... ``` and ``` ... ```
    markdown_pattern = re.compile(
        r"```(?:json)?\s*([\s\S]*?)```",
        re.IGNORECASE,
    )
    match = markdown_pattern.search(stripped)

    if match:
        extracted = match.group(1).strip()
        log_warning("Markdown fences detected — stripping them.")
        return extracted, "markdown_stripped"

    # JSON object or array embedded anywhere in prose
    # e.g. "Here is my plan: {...}" or "The steps are: [...]"
    embedded_pattern = re.compile(r"(\{[\s\S]*\}|\[[\s\S]*\])")
    match = embedded_pattern.search(stripped)
    if match:
        extracted = match.group(1).strip()
        log_warning("JSON extracted from prose response.")
        return extracted, "extracted_from_prose"

    return None, None
