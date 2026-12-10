"""Short encrypted transactions, isolated from browser/event-loop execution."""

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from core.target_sessions import SessionError, validate_credentials, validate_state
from stores.db import _build_conninfo


class SessionStore:
    def __init__(self, settings):
        self.settings = settings

    async def _query(self, query, parameters, *, one=True):
        # Psycopg's async Windows selector loop cannot also launch Playwright.
        # Keep these bounded, infrequent setup/read transactions in a thread.
        def execute():
            with psycopg.connect(_build_conninfo(), row_factory=dict_row, connect_timeout=5) as connection:
                connection.execute("SET statement_timeout = '5s'")
                cursor = connection.execute(query, parameters)
                return cursor.fetchone() if one else cursor.rowcount
        try:
            return await asyncio.to_thread(execute)
        except Exception:
            raise SessionError("Secure authentication storage is unavailable; no authenticated browser was started.") from None

    async def save(self, kind, target, value):
        origin = self.settings.authorize(target)
        if kind not in {"session", "credential"}:
            raise SessionError("Unsupported authentication record type.")
        value = validate_state(value, origin) if kind == "session" else validate_credentials(value)
        reference = str(uuid.uuid4())
        expires = datetime.now(timezone.utc) + timedelta(seconds=self.settings.ttl)
        token = self.settings.seal(kind, origin, value, expires, reference=reference)
        row = await self._query("""INSERT INTO target_auth_state(id, scope, origin, kind, ciphertext, expires_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT(scope, origin, kind) DO UPDATE SET id=EXCLUDED.id,
                ciphertext=EXCLUDED.ciphertext, expires_at=EXCLUDED.expires_at, created_at=NOW()
            RETURNING id, origin, kind, created_at, expires_at""",
            (reference, self.settings.scope, origin, kind, token, expires))
        return self._metadata(row)

    async def load(self, kind, target, *, reference=None):
        origin = self.settings.authorize(target)
        row = await self._query("""SELECT id, ciphertext, expires_at FROM target_auth_state
            WHERE scope=%s AND origin=%s AND kind=%s AND expires_at>NOW()""",
            (self.settings.scope, origin, kind))
        if row is None or (reference is not None and str(row["id"]) != reference):
            raise SessionError("Saved authentication is missing, expired or revoked. Complete operator session setup.")
        value = self.settings.open(kind, origin, row["ciphertext"], row["expires_at"], reference=str(row["id"]))
        return validate_state(value, origin) if kind == "session" else validate_credentials(value)

    async def status(self, target):
        origin = self.settings.authorize(target)
        row = await self._query("""SELECT id, origin, kind, created_at, expires_at FROM target_auth_state
            WHERE scope=%s AND origin=%s AND kind='session' AND expires_at>NOW()""", (self.settings.scope, origin))
        return {"available": row is not None, "origin": origin, "authenticationVerified": False,
                "session": self._metadata(row) if row else None}

    async def revoke(self, target, reference):
        try:
            reference = str(uuid.UUID(reference))
        except (ValueError, TypeError, AttributeError):
            raise SessionError("Choose a valid authentication reference.") from None
        origin = self.settings.authorize(target)
        count = await self._query("DELETE FROM target_auth_state WHERE scope=%s AND origin=%s AND id=%s",
                                  (self.settings.scope, origin, reference), one=False)
        return count > 0

    @staticmethod
    def _metadata(row):
        return {key: str(row[key]) for key in ("id", "origin", "kind", "created_at", "expires_at")}
