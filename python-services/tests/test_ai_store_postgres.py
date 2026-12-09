"""AI accounting integration uses disposable databases, not application records."""

import asyncio
import os
import sys
import unittest
import uuid
from unittest.mock import AsyncMock, patch

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from psycopg_pool import AsyncConnectionPool

from core.ai_service import AiBudgetError, AiStorageError
from stores.ai_store import PostgresAiStore
from stores.migrations import migrate
from core.agent_budget import agent_request


def setUpModule():
    global previous_policy
    if sys.platform == "win32":
        previous_policy = asyncio.get_event_loop_policy()
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


def tearDownModule():
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(previous_policy)


@unittest.skipUnless(os.getenv("MIGRATION_TEST_ADMIN_DSN"), "Requires isolated PostgreSQL admin DSN")
class AiStorePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = "qa_ai_test_" + uuid.uuid4().hex
        self.admin = await psycopg.AsyncConnection.connect(os.environ["MIGRATION_TEST_ADMIN_DSN"], autocommit=True)
        await self.admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        self.addAsyncCleanup(self.drop_database)
        dsn = make_conninfo(os.environ["MIGRATION_TEST_ADMIN_DSN"], dbname=self.database)
        self.connection = await psycopg.AsyncConnection.connect(dsn, autocommit=True)
        self.addAsyncCleanup(self.connection.close)
        await migrate(self.connection, apply=True)
        self.pool = AsyncConnectionPool(dsn, min_size=1, max_size=5, open=False)
        await self.pool.open()
        self.addAsyncCleanup(self.pool.close)
        self.patch = patch("stores.ai_store.get_pool", new_callable=AsyncMock, return_value=self.pool)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.store = PostgresAiStore()

    async def drop_database(self):
        try:
            await self.admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(self.database)))
        finally:
            await self.admin.close()

    async def scalar(self, query, params=None):
        cursor = await self.connection.execute(query, params)
        return (await cursor.fetchone())[0]

    async def test_concurrent_workers_cannot_over_reserve_shared_daily_budget(self):
        results = await asyncio.gather(*[
            self.store.reserve("service", "workflow", "model", 60, 100) for _ in range(10)
        ], return_exceptions=True)
        self.assertEqual(sum(isinstance(value, str) for value in results), 1)
        self.assertEqual(sum(isinstance(value, AiBudgetError) for value in results), 9)
        self.assertEqual(await self.scalar("SELECT budget_tokens FROM ai_daily_usage"), 60)
        self.assertEqual(await self.scalar("SELECT COUNT(*) FROM ai_requests"), 1)

    async def test_voice_and_text_share_the_same_atomic_daily_allowance(self):
        voice = await self.store.reserve('service', 'voice', 'whisper-large-v3-turbo', 2500, 3000)
        with self.assertRaises(AiBudgetError):
            await self.store.reserve('service', 'workflow', 'model', 501, 3000)
        await self.store.settle(voice, status='succeeded', input_tokens=0, output_tokens=0,
                              charged_tokens=2500, estimated=True)
        await self.store.settle(voice, status='succeeded', input_tokens=0, output_tokens=0,
                              charged_tokens=2500, estimated=True)
        self.assertEqual(await self.scalar('SELECT budget_tokens FROM ai_daily_usage'), 2500)
        self.assertEqual(await self.scalar('SELECT COUNT(*) FROM ai_response_cache'), 0)

    async def session_budget(self):
        identity, owner = uuid.uuid4(), uuid.uuid4()
        await self.connection.execute('''INSERT INTO background_jobs(id,scope,idempotency_key,request_hash,kind,payload,
            status,owner_token,lease_until) VALUES (%s,'service','agent-budget',%s,'page_agent','{}','running',%s,NOW()+INTERVAL '60 seconds')''',
            (identity, 'a' * 64, owner))
        await self.connection.execute('''INSERT INTO agent_sessions(scope,id,data,token_limit,expires_at)
            VALUES ('service',%s,'{}',1000,NOW()+INTERVAL '300 seconds')''', (identity,))
        return identity, owner

    async def test_agent_and_daily_reservations_share_atomic_transaction_and_explorer_half(self):
        identity, owner = await self.session_budget()
        context = agent_request.set(('service', identity, owner, 'explore'))
        try:
            reservations = await asyncio.gather(*[self.store.reserve('service', 'parse', 'model', 200, 10000)
                                                  for _ in range(6)], return_exceptions=True)
            accepted = [value for value in reservations if isinstance(value, str)]
            self.assertEqual(len(accepted), 2)
            self.assertEqual(await self.scalar('SELECT budget_tokens FROM ai_daily_usage'), 400)
            self.assertEqual(await self.scalar('SELECT explorer_tokens FROM agent_sessions'), 400)
            await self.store.settle(accepted[0], status='succeeded', input_tokens=4, output_tokens=3, charged_tokens=7, estimated=False)
            await self.store.settle(accepted[0], status='succeeded', input_tokens=4, output_tokens=3, charged_tokens=7, estimated=False)
            self.assertEqual(await self.scalar('SELECT budget_tokens FROM agent_sessions'), 207)
            self.assertEqual(await self.scalar('SELECT budget_tokens FROM ai_daily_usage'), 207)
            agent_request.set(('service', identity, owner, 'plan'))
            with self.assertRaises(AiBudgetError): await self.store.reserve('service', 'workflow', 'model', 800, 10000)
            self.assertEqual(await self.scalar('SELECT budget_tokens FROM ai_daily_usage'), 207)
            self.assertEqual(await self.scalar('SELECT count(*) FROM ai_requests'), 2)
        finally:
            agent_request.reset(context)

    async def test_revoked_agent_worker_cannot_reserve_or_consume_daily_budget(self):
        identity, owner = await self.session_budget()
        await self.connection.execute('UPDATE background_jobs SET cancel_requested=TRUE WHERE id=%s', (identity,))
        token = agent_request.set(('service', identity, owner, 'plan'))
        try:
            with self.assertRaises(AiStorageError): await self.store.reserve('service', 'workflow', 'model', 100, 10000)
        finally:
            agent_request.reset(token)
        self.assertEqual(await self.scalar('SELECT count(*) FROM ai_requests'), 0)
        self.assertEqual(await self.scalar('SELECT count(*) FROM ai_daily_usage'), 0)

    async def test_refinement_uses_original_allowance_even_after_discovery_deadline(self):
        from psycopg.types.json import Jsonb
        source, _ = await self.session_budget()
        child, owner = uuid.uuid4(), uuid.uuid4()
        await self.connection.execute('UPDATE background_jobs SET status=\'completed\',owner_token=NULL WHERE id=%s', (source,))
        await self.connection.execute("UPDATE agent_sessions SET expires_at=NOW()-INTERVAL '1 second' WHERE id=%s", (source,))
        await self.connection.execute('''INSERT INTO background_jobs(id,scope,idempotency_key,request_hash,kind,payload,
            status,owner_token,lease_until) VALUES (%s,'service','refinement-budget',%s,'page_agent','{}','running',%s,NOW()+INTERVAL '60 seconds')''',
            (child, 'b' * 64, owner))
        await self.connection.execute('''INSERT INTO agent_sessions(scope,id,data,token_limit,expires_at)
            VALUES ('service',%s,%s,1000,NOW()+INTERVAL '300 seconds')''',
            (child, Jsonb({'refineOf': {'sessionId': str(source)}})))
        token = agent_request.set(('service', child, owner, 'plan', str(source)))
        try:
            request = await self.store.reserve('service', 'workflow', 'model', 800, 10000)
            with self.assertRaises(AiBudgetError): await self.store.reserve('service', 'workflow', 'model', 300, 10000)
            await self.store.settle(request, status='succeeded', input_tokens=10, output_tokens=20, charged_tokens=30, estimated=False)
        finally: agent_request.reset(token)
        self.assertEqual(await self.scalar('SELECT budget_tokens FROM agent_sessions WHERE id=%s', (source,)), 30)
        self.assertEqual(await self.scalar('SELECT budget_tokens FROM agent_sessions WHERE id=%s', (child,)), 0)
        self.assertEqual(await self.scalar('SELECT budget_tokens FROM ai_daily_usage'), 30)

    async def test_settlement_is_idempotent_and_releases_unused_reservation_once(self):
        identity = await self.store.reserve("service", "workflow", "model", 60, 100)
        async def settle():
            await self.store.settle(identity, status="succeeded", input_tokens=4, output_tokens=3,
                                    charged_tokens=7, estimated=False)
        await asyncio.gather(settle(), settle())
        self.assertEqual(await self.scalar("SELECT budget_tokens FROM ai_daily_usage"), 7)
        self.assertEqual(await self.scalar("SELECT charged_tokens FROM ai_requests"), 7)
        await self.store.reserve("service", "resolver", "another-model", 60, 100)
        usage = await PostgresAiStore().status("service")
        self.assertEqual(usage["budgetTokens"], 67)
        self.assertEqual(usage["reservedTokens"], 60)
        self.assertEqual(usage["requests"], 2)

    async def test_actual_usage_may_exceed_estimate_but_blocks_next_request(self):
        identity = await self.store.reserve("service", "workflow", "model", 60, 100)
        await self.store.settle(identity, status="succeeded", input_tokens=80, output_tokens=40,
                                charged_tokens=120, estimated=False)
        self.assertEqual((await self.store.status("service"))["budgetTokens"], 120)
        with self.assertRaises(AiBudgetError):
            await self.store.reserve("service", "workflow", "model", 1, 100)

    async def test_different_models_share_budget_but_operator_scopes_are_separate(self):
        await self.store.reserve("service", "workflow", "model-a", 60, 100)
        with self.assertRaises(AiBudgetError):
            await self.store.reserve("service", "resolver", "model-b", 60, 100)
        await self.store.reserve("separate-service", "workflow", "model-b", 60, 100)
        self.assertEqual((await self.store.status("separate-service"))["budgetTokens"], 60)

    async def test_late_settlement_uses_original_day_not_todays_budget(self):
        identity = uuid.uuid4()
        await self.connection.execute("""
            INSERT INTO ai_daily_usage VALUES ('service', (NOW() AT TIME ZONE 'UTC')::date - 1, 60)
        """)
        await self.connection.execute("""
            INSERT INTO ai_requests(id, scope, usage_day, task, model, status, reserved_tokens, charged_tokens)
            VALUES (%s, 'service', (NOW() AT TIME ZONE 'UTC')::date - 1, 'workflow', 'model', 'reserved', 60, 60)
        """, (identity,))
        await self.store.settle(str(identity), status="failed", input_tokens=4, output_tokens=3,
                                charged_tokens=7, estimated=False, error_code="ai_invalid_output")
        self.assertEqual(await self.scalar("SELECT budget_tokens FROM ai_daily_usage"), 7)
        self.assertEqual((await self.store.status("service"))["budgetTokens"], 0)

    async def test_cache_survives_new_store_instance_and_respects_scope_and_expiry(self):
        key = "a" * 64
        await self.store.put_cache("service", key, {"ok": True}, {"requestId": "example"}, 60)
        self.assertEqual((await PostgresAiStore().get_cache("service", key))["value"], {"ok": True})
        self.assertIsNone(await self.store.get_cache("other", key))
        await self.connection.execute("UPDATE ai_response_cache SET expires_at = NOW() - INTERVAL '1 second'")
        self.assertIsNone(await self.store.get_cache("service", key))
        await self.store.put_cache("service", "b" * 64, {"ok": True}, {}, 60)
        self.assertEqual(await self.scalar("SELECT COUNT(*) FROM ai_response_cache"), 1)

    async def test_request_insert_failure_rolls_back_budget_and_masks_database_details(self):
        with self.assertRaises(AiStorageError) as error:
            await self.store.reserve("service", "x" * 100, "model", 60, 100)
        self.assertNotIn("INSERT", str(error.exception))
        self.assertEqual(await self.scalar("SELECT COUNT(*) FROM ai_daily_usage"), 0)
        self.assertEqual(await self.scalar("SELECT COUNT(*) FROM ai_requests"), 0)
