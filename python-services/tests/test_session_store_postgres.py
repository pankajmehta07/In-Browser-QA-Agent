"""Isolated PostgreSQL authentication rows; never an application database."""
import asyncio
import os
import unittest
import uuid
from unittest.mock import patch

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
from cryptography.fernet import Fernet

from core.target_sessions import SessionError, SessionSettings
from stores.session_store import SessionStore
from stores.migrations import migrate
from test_target_sessions import state, ORIGIN


@unittest.skipUnless(os.getenv("MIGRATION_TEST_ADMIN_DSN"), "Requires isolated PostgreSQL DSN")
class SessionStoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = "qa_session_test_" + uuid.uuid4().hex
        self.dsn = make_conninfo(os.environ["MIGRATION_TEST_ADMIN_DSN"], dbname=self.database)
        def create():
            with psycopg.connect(os.environ["MIGRATION_TEST_ADMIN_DSN"], autocommit=True) as connection:
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        await asyncio.to_thread(create)
        self.addAsyncCleanup(self.drop)
        # Migrate in a thread-owned selector loop; the test loop remains usable by browsers.
        def migration():
            async def apply():
                async with await psycopg.AsyncConnection.connect(self.dsn, autocommit=True) as connection:
                    await migrate(connection, apply=True)
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(apply())
        await asyncio.to_thread(migration)
        self.env = patch.dict(os.environ, {"ENABLE_TARGET_SESSIONS": "true", "SESSION_SCOPE": "service",
            "SESSION_ENCRYPTION_KEYS": Fernet.generate_key().decode(), "SESSION_ALLOWED_ORIGINS": ORIGIN,
            "SESSION_TTL_SECONDS": "3600"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.patch = patch("stores.session_store._build_conninfo", return_value=self.dsn)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.settings = SessionSettings.from_env()
        self.store = SessionStore(self.settings)

    async def drop(self):
        def remove():
            with psycopg.connect(os.environ["MIGRATION_TEST_ADMIN_DSN"], autocommit=True) as connection:
                connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(self.database)))
        await asyncio.to_thread(remove)

    async def query(self, query):
        def execute():
            with psycopg.connect(self.dsn) as connection:
                cursor = connection.execute(query)
                return cursor.fetchall() if cursor.description else []
        return await asyncio.to_thread(execute)

    async def test_ciphertext_only_persists_and_status_never_returns_secrets(self):
        metadata = await self.store.save("session", ORIGIN, state())
        self.assertEqual(await SessionStore(self.settings).load("session", ORIGIN), state())
        rows = await self.query("SELECT * FROM target_auth_state")
        self.assertNotIn("private", str(rows))
        status = await self.store.status(ORIGIN)
        self.assertEqual(status["session"]["id"], metadata["id"])
        self.assertFalse(status["authenticationVerified"])
        self.assertNotIn("ciphertext", str(status))

    async def test_credential_reference_is_explicit_and_replacement_revokes_old_reference(self):
        old = await self.store.save("credential", ORIGIN, {"username": "demo", "password": "private-pass"})
        self.assertEqual((await self.store.load("credential", ORIGIN, reference=old["id"]))["password"], "private-pass")
        await self.store.save("credential", ORIGIN, {"username": "demo", "password": "replacement"})
        with self.assertRaises(SessionError):
            await self.store.load("credential", ORIGIN, reference=old["id"])
        self.assertFalse((await self.store.status(ORIGIN))["available"])

    async def test_expiry_revocation_scope_and_origin_are_fail_closed(self):
        saved = await self.store.save("session", ORIGIN, state())
        with patch.dict(os.environ, {"SESSION_SCOPE": "other"}):
            with self.assertRaises(SessionError):
                await SessionStore(SessionSettings.from_env()).load("session", ORIGIN)
        self.assertTrue(await self.store.revoke(ORIGIN, saved["id"]))
        self.assertFalse(await self.store.revoke(ORIGIN, saved["id"]))
        with self.assertRaises(SessionError):
            await self.store.load("session", ORIGIN)
        await self.store.save("session", ORIGIN, state())
        await self.query("UPDATE target_auth_state SET created_at=NOW()-INTERVAL '2 days', expires_at=NOW()-INTERVAL '1 day'")
        self.assertFalse((await self.store.status(ORIGIN))["available"])
        with self.assertRaises(SessionError):
            await self.store.load("session", ORIGIN)

    async def test_database_tampering_or_unavailability_is_not_plaintext_fallback(self):
        await self.store.save("session", ORIGIN, state())
        await self.query("UPDATE target_auth_state SET ciphertext='tampered'")
        with self.assertRaises(SessionError):
            await self.store.load("session", ORIGIN)
        await self.query("DROP TABLE target_auth_state")
        with self.assertRaises(SessionError) as error:
            await self.store.load("session", ORIGIN)
        self.assertNotIn("SELECT", str(error.exception))
