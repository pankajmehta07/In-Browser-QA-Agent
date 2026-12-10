import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from cryptography.fernet import Fernet
from core import target_sessions as sessions


ORIGIN = "https://staging.example"


def state():
    return {"cookies": [{"name": "login", "value": "private-cookie", "domain": "staging.example",
                         "path": "/", "expires": -1, "httpOnly": True, "secure": True, "sameSite": "Lax"}],
            "origins": [{"origin": ORIGIN, "localStorage": [{"name": "login", "value": "private-local"}]}]}


class TargetSessionTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"ENABLE_TARGET_SESSIONS": "true", "SESSION_SCOPE": "service",
            "SESSION_ENCRYPTION_KEYS": Fernet.generate_key().decode(), "SESSION_ALLOWED_ORIGINS": ORIGIN,
            "SESSION_TTL_SECONDS": "3600"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_default_is_disabled_and_key_is_never_automatically_created(self):
        with patch.dict(os.environ, {"ENABLE_TARGET_SESSIONS": "false"}):
            with self.assertRaises(sessions.SessionError):
                sessions.SessionSettings.from_env()
        with patch.dict(os.environ, {"SESSION_ENCRYPTION_KEYS": ""}):
            with self.assertRaises(sessions.SessionError):
                sessions.SessionSettings.from_env()

    def test_origin_policy_is_exact_and_rejects_credentials_paths_and_insecure_external(self):
        settings = sessions.SessionSettings.from_env()
        self.assertEqual(settings.authorize(ORIGIN + "/projects"), ORIGIN)
        for target in ["https://sub.staging.example/", "https://staging.example:444/", "http://staging.example/",
                       "https://user:secret@staging.example/", "https://staging.example.evil/"]:
            with self.subTest(target=target), self.assertRaises(sessions.SessionError):
                settings.authorize(target)
        with patch.dict(os.environ, {"SESSION_ALLOWED_ORIGINS": ORIGIN + "/projects"}):
            with self.assertRaises(sessions.SessionError):
                sessions.SessionSettings.from_env()

    def test_state_contract_rejects_cross_origin_and_parent_domain_cookies(self):
        self.assertEqual(sessions.validate_state(state(), ORIGIN), state())
        for mutate in [lambda value: value["cookies"][0].update(domain=".staging.example"),
                       lambda value: value["origins"][0].update(origin="https://other.example"),
                       lambda value: value.update(indexedDB=[]),
                       lambda value: value["origins"][0].update(localStorage=[{"name": "x", "value": 1}])]:
            value = state()
            mutate(value)
            with self.assertRaises(sessions.SessionError):
                sessions.validate_state(value, ORIGIN)

    def test_encryption_binds_origin_scope_kind_and_expiry_and_detects_tampering(self):
        settings = sessions.SessionSettings.from_env()
        expiry = datetime.now(timezone.utc) + timedelta(hours=1)
        token = settings.seal("session", ORIGIN, state(), expiry)
        self.assertNotIn("private", token)
        self.assertEqual(settings.open("session", ORIGIN, token, expiry), state())
        for kind, origin, ciphertext, expires in [("credential", ORIGIN, token, expiry),
            ("session", "https://other.example", token, expiry), ("session", ORIGIN, token + "x", expiry),
            ("session", ORIGIN, token, expiry + timedelta(hours=1)),
            ("session", ORIGIN, token, datetime.now(timezone.utc) - timedelta(seconds=1))]:
            with self.subTest(kind=kind, origin=origin), self.assertRaises(sessions.SessionError):
                settings.open(kind, origin, ciphertext, expires)
        with patch.dict(os.environ, {"SESSION_SCOPE": "other"}):
            with self.assertRaises(sessions.SessionError):
                sessions.SessionSettings.from_env().open("session", ORIGIN, token, expiry)

    def test_rotation_accepts_old_key_but_wrong_key_fails_closed(self):
        settings = sessions.SessionSettings.from_env()
        expiry = datetime.now(timezone.utc) + timedelta(hours=1)
        token = settings.seal("session", ORIGIN, state(), expiry)
        with patch.dict(os.environ, {"SESSION_ENCRYPTION_KEYS": Fernet.generate_key().decode() + "," + os.environ["SESSION_ENCRYPTION_KEYS"]}):
            self.assertEqual(sessions.SessionSettings.from_env().open("session", ORIGIN, token, expiry), state())
        with patch.dict(os.environ, {"SESSION_ENCRYPTION_KEYS": Fernet.generate_key().decode()}):
            with self.assertRaises(sessions.SessionError):
                sessions.SessionSettings.from_env().open("session", ORIGIN, token, expiry)

    def test_credentials_are_strict_bounded_and_separate_from_browser_state(self):
        self.assertEqual(sessions.validate_credentials({"username": "demo", "password": "secret"})["username"], "demo")
        for value in [{"username": "demo", "password": ""}, {"username": "demo", "password": "secret", "token": "x"}]:
            with self.assertRaises(sessions.SessionError):
                sessions.validate_credentials(value)
