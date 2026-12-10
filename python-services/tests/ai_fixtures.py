"""Isolated AI ledger and provider responses; never contact a live provider."""

import asyncio
import copy
import json
import uuid
from datetime import datetime, timedelta, timezone

import httpx


def completion(value=None, *, content=None, finish_reason="stop", usage=True):
    data = {"id": "test-completion", "object": "chat.completion", "created": 1,
            "model": "test-model", "choices": [{"index": 0,
            "finish_reason": finish_reason,
            "message": {"role": "assistant", "content": content if content is not None else json.dumps(value)}}]}
    if usage:
        data["usage"] = {"prompt_tokens": 4, "completion_tokens": 3, "total_tokens": 7}
    return httpx.Response(200, json=data)


class MemoryAiStore:
    def __init__(self):
        self.now = datetime(2026, 11, 15, 12, tzinfo=timezone.utc)
        self.requests = {}
        self.cache = {}
        self.lock = asyncio.Lock()

    async def reserve(self, scope, task, model, tokens, budget):
        from core.ai_service import AiBudgetError
        async with self.lock:
            used = sum(row["budgetTokens"] for row in self.requests.values()
                       if row["scope"] == scope and row["day"] == self.now.date())
            if tokens > budget - used:
                raise AiBudgetError()
            identity = str(uuid.uuid4())
            self.requests[identity] = {"scope": scope, "day": self.now.date(), "task": task,
                "model": model, "status": "reserved", "reservedTokens": tokens,
                "budgetTokens": tokens, "inputTokens": 0, "outputTokens": 0, "tokensEstimated": True}
            return identity

    async def settle(self, identity, *, status, input_tokens, output_tokens, charged_tokens,
                     estimated, error_code=None):
        async with self.lock:
            row = self.requests[identity]
            if row["status"] != "reserved":
                return
            row.update(status=status, inputTokens=input_tokens, outputTokens=output_tokens,
                       budgetTokens=charged_tokens, tokensEstimated=estimated, errorCode=error_code)

    async def get_cache(self, scope, key):
        row = self.cache.get((scope, key))
        return copy.deepcopy(row) if row and row["expires"] > self.now else None

    async def put_cache(self, scope, key, value, metadata, ttl):
        self.cache[scope, key] = {"value": copy.deepcopy(value), "metadata": copy.deepcopy(metadata),
                                 "expires": self.now + timedelta(seconds=ttl)}

    async def discard_cache(self, scope, key):
        self.cache.pop((scope, key), None)

    async def status(self, scope):
        rows = [row for row in self.requests.values() if row["scope"] == scope and row["day"] == self.now.date()]
        return {"date": self.now.date().isoformat(), "budgetTokens": sum(row["budgetTokens"] for row in rows),
                "reservedTokens": sum(row["budgetTokens"] for row in rows if row["status"] == "reserved"),
                "requests": len(rows), "inputTokens": sum(row["inputTokens"] for row in rows),
                "outputTokens": sum(row["outputTokens"] for row in rows), "groups": []}
