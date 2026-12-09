"""Operator-only encrypted target state. Never return its contents over HTTP."""

import base64
import binascii
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.plan_lifecycle import ExecutionPreflightError
from parser.test_configuration import TestConfiguration


class SessionError(ExecutionPreflightError):
    pass


def canonical_origin(url):
    try:
        TestConfiguration(target_url=url)
        parsed = urlsplit(url)
        host = parsed.hostname.lower()
        if parsed.scheme == "http" and host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError()
        host = f"[{host}]" if ":" in host else host
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        suffix = "" if port == (443 if parsed.scheme == "https" else 80) else f":{port}"
        return f"{parsed.scheme}://{host}{suffix}"
    except (ValueError, AttributeError):
        raise SessionError("Target sessions require an authorized HTTPS origin (HTTP is limited to loopback).") from None


@dataclass(frozen=True)
class SessionSettings:
    cipher: MultiFernet = field(repr=False)
    allowed_origins: frozenset[str]
    scope: str
    ttl: int

    @classmethod
    def from_env(cls):
        if os.getenv("ENABLE_TARGET_SESSIONS", "false").strip().lower() != "true":
            raise SessionError("Target sessions are disabled. Ask the operator to configure secure session setup.")
        try:
            keys = os.getenv("SESSION_ENCRYPTION_KEYS", "").split(",")
            if not 1 <= len(keys) <= 5 or any(not key.strip() for key in keys):
                raise ValueError()
            cipher = MultiFernet([Fernet(key.strip().encode()) for key in keys])
            scope = os.getenv("SESSION_SCOPE", "service")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", scope):
                raise ValueError()
            raw_origins = os.getenv("SESSION_ALLOWED_ORIGINS", "").split(",")
            allowed = set()
            for value in raw_origins:
                parsed = urlsplit(value.strip())
                if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                    raise ValueError()
                allowed.add(canonical_origin(value.strip()))
            ttl = int(os.getenv("SESSION_TTL_SECONDS", "3600"))
            if not allowed or not 60 <= ttl <= 86400:
                raise ValueError()
            return cls(cipher, frozenset(allowed), scope, ttl)
        except (ValueError, TypeError):
            raise SessionError("Review session encryption keys, exact allowed origins, scope and TTL configuration.") from None

    def authorize(self, target):
        origin = canonical_origin(target)
        if origin not in self.allowed_origins:
            raise SessionError("This target origin is not explicitly authorized for saved authentication.")
        return origin

    def seal(self, kind, origin, payload, expiry, *, reference=None):
        self.authorize(origin)
        envelope = {"scope": self.scope, "origin": origin, "kind": kind,
                    "reference": reference, "expires": expiry.astimezone(timezone.utc).isoformat(), "data": payload}
        return self.cipher.encrypt(json.dumps(envelope, allow_nan=False).encode()).decode()

    def open(self, kind, origin, token, expiry, *, reference=None):
        self.authorize(origin)
        try:
            if expiry.tzinfo is None or expiry <= datetime.now(timezone.utc):
                raise ValueError()
            decoded = base64.b64decode(token, altchars=b"-_", validate=True)
            if base64.urlsafe_b64encode(decoded).decode() != token:
                raise ValueError()
            # A hard maximum also limits retained legacy tokens after key rotation.
            value = json.loads(self.cipher.decrypt(token.encode(), ttl=86400))
            expected = {"scope": self.scope, "origin": origin, "kind": kind,
                        "reference": reference, "expires": expiry.astimezone(timezone.utc).isoformat()}
            if {key: value.get(key) for key in expected} != expected:
                raise ValueError()
            return value["data"]
        except (InvalidToken, ValueError, TypeError, KeyError, AttributeError, binascii.Error):
            raise SessionError("Saved authentication is expired, unavailable or cannot be decrypted. Set it up again.") from None


class StrictData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Cookie(StrictData):
    name: str = Field(min_length=1, max_length=1024)
    value: str = Field(max_length=16384)
    domain: str = Field(min_length=1, max_length=253)
    path: str = Field(min_length=1, max_length=2048)
    expires: float
    httpOnly: bool
    secure: bool
    sameSite: str


class StorageEntry(StrictData):
    name: str = Field(max_length=1024)
    value: str = Field(max_length=16384)


class OriginStorage(StrictData):
    origin: str
    localStorage: list[StorageEntry] = Field(max_length=200)


class BrowserState(StrictData):
    cookies: list[Cookie] = Field(max_length=500)
    origins: list[OriginStorage] = Field(max_length=1)


class Credentials(StrictData):
    username: str = Field(min_length=1, max_length=1000)
    password: str = Field(min_length=1, max_length=4096)


def validate_credentials(value):
    try:
        return Credentials.model_validate(value).model_dump()
    except (ValueError, TypeError):
        raise SessionError("Provide nonempty bounded username/password fields through the operator setup command.") from None


def validate_state(value, origin):
    try:
        if len(json.dumps(value, allow_nan=False).encode()) > 262144:
            raise ValueError()
        state = BrowserState.model_validate(value)
        host = urlsplit(origin).hostname
        if any(cookie.domain != host or not cookie.path.startswith("/")
               or cookie.sameSite not in {"Strict", "Lax", "None"} or cookie.expires < -1
               for cookie in state.cookies):
            raise ValueError()
        if any(item.origin != origin for item in state.origins):
            raise ValueError()
        return state.model_dump()
    except (ValidationError, ValueError, TypeError):
        raise SessionError("Browser state must be bounded and restricted to this exact origin; parent-domain and foreign state are refused.") from None


async def load_session(target):
    from stores.session_store import SessionStore
    settings = SessionSettings.from_env()
    origin = settings.authorize(target)
    value = await SessionStore(settings).load("session", origin)
    return validate_state(value, origin)
