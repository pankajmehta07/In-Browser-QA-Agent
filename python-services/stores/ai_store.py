"""Atomic AI budget reservations and expiring validated responses in shared PostgreSQL."""

import uuid
from functools import wraps

from psycopg.types.json import Jsonb

from core.ai_service import AiError, AiBudgetError, AiStorageError
from stores.db import get_pool


def storage_errors(function):
    @wraps(function)
    async def guarded(*args, **kwargs):
        try:
            return await function(*args, **kwargs)
        except AiError:
            raise
        except Exception:
            raise AiStorageError() from None
    return guarded


class PostgresAiStore:
    @storage_errors
    async def reserve(self, scope, task, model, tokens, budget):
        if tokens <= 0 or tokens > budget:
            raise AiBudgetError()
        identity = uuid.uuid4()
        pool = await get_pool()
        async with pool.connection() as connection, connection.transaction():
            cursor = await connection.execute("""
                INSERT INTO ai_daily_usage(scope, usage_day, budget_tokens)
                VALUES (%s, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date, %s)
                ON CONFLICT (scope, usage_day) DO UPDATE
                SET budget_tokens = ai_daily_usage.budget_tokens + EXCLUDED.budget_tokens
                WHERE ai_daily_usage.budget_tokens + EXCLUDED.budget_tokens <= %s
                RETURNING usage_day
            """, (scope, tokens, budget))
            row = await cursor.fetchone()
            if row is None:
                raise AiBudgetError()
            await connection.execute("""
                INSERT INTO ai_requests(id, scope, usage_day, task, model, status, reserved_tokens, charged_tokens)
                VALUES (%s, %s, %s, %s, %s, 'reserved', %s, %s)
            """, (identity, scope, row[0], task, model, tokens, tokens))
            from core.agent_budget import reserve_session
            await reserve_session(connection, identity, tokens)
        return str(identity)

    @storage_errors
    async def settle(self, identity, *, status, input_tokens, output_tokens, charged_tokens, estimated, error_code=None):
        pool = await get_pool()
        async with pool.connection() as connection, connection.transaction():
            cursor = await connection.execute(
                "SELECT scope, usage_day, reserved_tokens, status FROM ai_requests WHERE id = %s FOR UPDATE", (identity,))
            row = await cursor.fetchone()
            if row is None:
                raise AiStorageError()
            if row[3] != "reserved":
                return
            await connection.execute("""
                UPDATE ai_daily_usage SET budget_tokens = budget_tokens + %s
                WHERE scope = %s AND usage_day = %s
            """, (charged_tokens - row[2], row[0], row[1]))
            from core.agent_budget import settle_session
            await settle_session(connection, identity, charged_tokens - row[2])
            await connection.execute("""
                UPDATE ai_requests SET status = %s, input_tokens = %s, output_tokens = %s,
                    charged_tokens = %s, tokens_estimated = %s, error_code = %s, finished_at = NOW()
                WHERE id = %s
            """, (status, input_tokens, output_tokens, charged_tokens, estimated, error_code, identity))

    @storage_errors
    async def get_cache(self, scope, key):
        pool = await get_pool()
        async with pool.connection() as connection:
            cursor = await connection.execute("""
                SELECT value, metadata FROM ai_response_cache
                WHERE scope = %s AND cache_key = %s AND expires_at > NOW()
            """, (scope, key))
            row = await cursor.fetchone()
        return {"value": row[0], "metadata": row[1]} if row else None

    @storage_errors
    async def discard_cache(self, scope, key):
        pool = await get_pool()
        async with pool.connection() as connection:
            await connection.execute("DELETE FROM ai_response_cache WHERE scope = %s AND cache_key = %s", (scope, key))

    @storage_errors
    async def put_cache(self, scope, key, value, metadata, ttl):
        pool = await get_pool()
        async with pool.connection() as connection, connection.transaction():
            await connection.execute("""
                DELETE FROM ai_response_cache WHERE scope = %s AND cache_key IN (
                    SELECT cache_key FROM ai_response_cache WHERE scope = %s AND expires_at <= NOW() LIMIT 200)
            """, (scope, scope))
            await connection.execute("""
                INSERT INTO ai_response_cache(scope, cache_key, value, metadata, expires_at)
                VALUES (%s, %s, %s, %s, NOW() + %s * INTERVAL '1 second')
                ON CONFLICT (scope, cache_key) DO UPDATE
                SET value = EXCLUDED.value, metadata = EXCLUDED.metadata, expires_at = EXCLUDED.expires_at
            """, (scope, key, Jsonb(value), Jsonb(metadata), ttl))

    @storage_errors
    async def status(self, scope):
        pool = await get_pool()
        async with pool.connection() as connection:
            cursor = await connection.execute("""
                SELECT task, model, status, COUNT(*), SUM(charged_tokens), SUM(input_tokens), SUM(output_tokens),
                       (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date::text
                FROM ai_requests WHERE scope = %s AND usage_day = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date
                GROUP BY task, model, status
            """, (scope,))
            rows = await cursor.fetchall()
            if rows:
                day = rows[0][7]
            else:
                cursor = await connection.execute("SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date::text")
                day = (await cursor.fetchone())[0]
        groups = [{"task": row[0], "model": row[1], "status": row[2], "requests": row[3],
                   "budgetTokens": row[4], "inputTokens": row[5], "outputTokens": row[6]} for row in rows]
        return {"date": day, "groups": groups, "requests": sum(row["requests"] for row in groups),
                "budgetTokens": sum(row["budgetTokens"] for row in groups),
                "reservedTokens": sum(row["budgetTokens"] for row in groups if row["status"] == "reserved"),
                "inputTokens": sum(row["inputTokens"] for row in groups),
                "outputTokens": sum(row["outputTokens"] for row in groups)}
