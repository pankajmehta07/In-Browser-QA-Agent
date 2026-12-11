"""Atomic leases and conservative token reservations using existing record storage."""

import asyncio
import copy
import time
import uuid
import weakref
from contextlib import asynccontextmanager
from datetime import datetime, timezone

_locks = weakref.WeakKeyDictionary()


class Transaction:
    def __init__(self, store, connection=None):
        self.store, self.connection = store, connection

    async def get(self, kind, key):
        if self.connection:
            value = await self.connection.fetchval("SELECT data FROM records WHERE team_id=$1 AND kind=$2 AND id=$3",
                self.store.team_id, kind, key)
            return (await self.store._hydrate_records([self.store._decode(value)], self.connection))[0] if value else None
        return copy.deepcopy(await self.store.get_record(kind, key))

    async def session_status(self, identity):
        if self.connection:
            row = await self.connection.fetchrow("SELECT data->>'status' AS status FROM records WHERE team_id=$1 AND kind='page_agent' AND id=$2",
                self.store.team_id, identity)
            return dict(row) if row else None
        return await self.get('page_agent', identity)

    async def put(self, kind, key, value):
        if self.connection:
            await self.store._put(self.connection, kind, key, value)
        else:
            await self.store.put_record(kind, key, copy.deepcopy(value))

    async def clock(self):
        return float(await self.connection.fetchval("SELECT extract(epoch FROM clock_timestamp())")) if self.connection else time.time()


class AgentState:
    def __init__(self, store): self.store = store

    @asynccontextmanager
    async def transaction(self, key):
        if hasattr(self.store, "_pool"):
            pool = await self.store._pool()
            async with pool.acquire() as connection:
                async with connection.transaction():
                    await connection.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"{self.store.team_id}:agent:{key}")
                    yield Transaction(self.store, connection)
        else:
            lock = _locks.setdefault(self.store, {}).setdefault(key, asyncio.Lock())
            async with lock:
                yield Transaction(self.store)

    async def claim(self, identity):
        async with self.transaction(identity) as tx:
            current, lease = await tx.session_status(identity), await tx.get("agent_lease", identity)
            clock = await tx.clock()
            if not current or current["status"] == "cancelled" or lease and lease["until"] > clock:
                return None
            owner = str(uuid.uuid4())
            await tx.put("agent_lease", identity, {"owner": owner, "until": clock + 90})
            return owner

    async def save(self, session, owner):
        identity = session["id"]
        async with self.transaction(identity) as tx:
            current, lease = await tx.session_status(identity), await tx.get("agent_lease", identity)
            if not current or current["status"] == "cancelled" or not lease or lease["owner"] != owner or lease["until"] <= await tx.clock():
                raise asyncio.CancelledError("Session cancelled, deleted or lease lost")
            await tx.put("page_agent", identity, session)

    async def renew(self, identity, owner, release=False):
        async with self.transaction(identity) as tx:
            lease = await tx.get("agent_lease", identity)
            clock = await tx.clock()
            if not lease or lease["owner"] != owner or lease["until"] <= clock:
                return False
            lease["until"] = clock if release else clock + 90
            await tx.put("agent_lease", identity, lease)
            return True

    async def reserve(self, session, amount, daily_limit):
        from backend.agent_contracts import ExplorationLimit
        day = datetime.now(timezone.utc).date().isoformat()
        async with self.transaction("ai-budget") as tx:
            daily = await tx.get("agent_budget", day)
            if daily is None:
                if tx.connection:
                    previous = await tx.connection.fetchval("SELECT COALESCE(sum((data->>'budgetTokens')::bigint),0) FROM records WHERE team_id=$1 AND kind='ai_usage' AND data->>'createdAt' LIKE $2", self.store.team_id, day + "%")
                else:
                    previous = sum(row.get("budgetTokens", 0) for row in await self.store.list_records("ai_usage", 100000) if row.get("createdAt", "").startswith(day))
                daily = {"charged": int(previous)}
            usage = await tx.get("agent_tokens", session["id"]) or {"charged": 0}
            role_key = session["id"] + ":explore" if session.get("_budgetRole") == "explore" else None
            role_usage = None
            if role_key:
                old = sum(0 if u.get("cacheHit") else (u.get("inputTokens", 0) + u.get("outputTokens", 0)) or u.get("reservedTokens", 0)
                          for u in session.get("usage", []) if u.get("role") == "explore")
                role_usage = await tx.get("agent_role_tokens", role_key) or {"charged": old}
                if role_usage["charged"] + amount > session["options"]["tokenBudget"] // 2:
                    raise ExplorationLimit("explore_token_limit")
                role_usage["charged"] += amount
                role_usage["pending"] = role_usage.get("pending", 0) + amount
            if daily["charged"] + amount > daily_limit:
                raise ValueError("Application daily token budget reached (including reservations). Saved evidence remains available; Retry cannot raise this limit.")
            if usage["charged"] + amount > session["options"]["tokenBudget"]:
                raise ValueError("Agent session token budget reached (including reservations). Saved evidence remains available; Retry cannot raise this limit.")
            if role_key:
                await tx.put("agent_role_tokens", role_key, role_usage)
            daily["charged"] += amount; usage["charged"] += amount
            for record in (daily, usage):
                record["pending"] = record.get("pending", 0) + amount
            await tx.put("agent_budget", day, daily)
            await tx.put("agent_tokens", session["id"], usage)
            reservation = {"id": str(uuid.uuid4()), "day": day, "session": session["id"], "reserved": amount, "status": "pending"}
            if role_key: reservation["roleKey"] = role_key
            await tx.put("agent_reservation", reservation["id"], reservation)
        return reservation

    async def settle(self, reservation, actual):
        async with self.transaction("ai-budget") as tx:
            current = await tx.get("agent_reservation", reservation["id"])
            if not current or current["status"] != "pending":
                return
            records = [("agent_budget", reservation["day"]), ("agent_tokens", reservation["session"])]
            if current.get("roleKey"): records.append(("agent_role_tokens", current["roleKey"]))
            for kind, key in records:
                record = await tx.get(kind, key)
                record["pending"] = max(0, record.get("pending", 0) - reservation["reserved"])
                if actual is None:
                    record["uncertain"] = record.get("uncertain", 0) + reservation["reserved"]
                else:
                    record["charged"] += actual - reservation["reserved"]
                    record["actual"] = record.get("actual", 0) + actual
                await tx.put(kind, key, record)
            await tx.put("agent_reservation", reservation["id"], {**current,
                "status": "uncertain" if actual is None else "settled", "actual": actual})
