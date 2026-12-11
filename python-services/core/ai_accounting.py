"""Account native provider-router calls without changing role/fallback selection."""

import asyncio
import json
from contextvars import ContextVar

from core.ai_service import AiSettings, AiConfigurationError, AiRequestTooLargeError

ACCOUNTING_STORE = ContextVar('native_cli_accounting_store', default=None)


async def accounted_completion(router, *, provider, group, model, messages, options):
    from stores.ai_store import PostgresAiStore

    settings = AiSettings.from_env()
    output_limit = options.get("max_completion_tokens", options.get("max_tokens", provider.max_output_tokens))
    if type(output_limit) is not int or not 1 <= output_limit <= provider.max_output_tokens:
        raise AiConfigurationError("Use a bounded positive native completion output limit.")
    encoded = json.dumps(messages, ensure_ascii=True, separators=(",", ":")).encode()
    if len(encoded) > settings.max_request_bytes:
        raise AiRequestTooLargeError()
    reserved = len(encoded) + 512 + output_limit
    task = "cli_judge" if group.endswith("-judge") else "cli_proposer" if group.endswith("-proposer") else "cli_completion"
    store = ACCOUNTING_STORE.get() or PostgresAiStore()
    identity = await store.reserve(settings.scope, task, model, reserved, settings.daily_budget)
    call_options = dict(options)
    if not any(key in call_options for key in ("max_tokens", "max_completion_tokens")):
        call_options["max_tokens"] = output_limit
    try:
        response = await router.acompletion(model=group, messages=messages, **call_options)
    except asyncio.CancelledError:
        await asyncio.shield(store.settle(identity, status="cancelled", input_tokens=0, output_tokens=0,
            charged_tokens=reserved, estimated=True, error_code="ai_cancelled"))
        raise
    except Exception:
        await store.settle(identity, status="failed", input_tokens=0, output_tokens=0,
            charged_tokens=reserved, estimated=True, error_code="ai_provider_failed")
        raise
    usage = getattr(response, "usage", None)
    measured = usage is not None and all(type(getattr(usage, key, None)) is int and getattr(usage, key) >= 0
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")) and usage.total_tokens > 0
    input_tokens = usage.prompt_tokens if measured else 0
    output_tokens = usage.completion_tokens if measured else 0
    charge = max(usage.total_tokens, input_tokens + output_tokens) if measured else reserved
    await store.settle(identity, status="succeeded", input_tokens=input_tokens, output_tokens=output_tokens,
        charged_tokens=charge, estimated=not measured)
    return response
