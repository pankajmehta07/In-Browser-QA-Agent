import io
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from core.session_setup import capture, main
from core.target_sessions import SessionError


class SessionSetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_credential_reference_fills_locally_then_saves_only_browser_state(self):
        target = "https://staging.example"
        state = {"cookies": [], "origins": []}
        settings = SimpleNamespace(authorize=lambda url: target)
        store = SimpleNamespace(load=AsyncMock(return_value={"username": "demo", "password": "private-password"}),
                                save=AsyncMock(return_value={"id": "opaque-reference"}))
        field = SimpleNamespace(fill=AsyncMock())
        page = SimpleNamespace(url=target, get_by_label=MagicMock(return_value=field),
            get_by_role=MagicMock(return_value=SimpleNamespace(click=AsyncMock())),
            context=SimpleNamespace(storage_state=AsyncMock(return_value=state)))
        with patch("core.session_setup.launch_browser", new_callable=AsyncMock, return_value=SimpleNamespace(page=page)), \
             patch("core.session_setup.navigate_to", new_callable=AsyncMock, return_value=True), \
             patch("core.session_setup.close_browser", new_callable=AsyncMock) as close, patch("builtins.input", return_value=""):
            result = await capture(settings, store, target, credential_reference="credential-id")
        store.load.assert_awaited_once_with("credential", target, reference="credential-id")
        field.fill.assert_any_await("private-password")
        store.save.assert_awaited_once_with("session", target, state)
        close.assert_awaited_once()
        self.assertNotIn("private-password", str(result))

    async def test_foreign_capture_is_refused_and_browser_is_closed(self):
        store = SimpleNamespace(save=AsyncMock())
        with patch("core.session_setup.launch_browser", new_callable=AsyncMock,
                   return_value=SimpleNamespace(page=SimpleNamespace(url="https://foreign.example"))), \
             patch("core.session_setup.navigate_to", new_callable=AsyncMock, return_value=True), \
             patch("core.session_setup.close_browser", new_callable=AsyncMock) as close, patch("builtins.input", return_value=""):
            with self.assertRaises(SessionError):
                await capture(SimpleNamespace(authorize=lambda url: "https://staging.example"), store, "https://staging.example")
        store.save.assert_not_awaited()
        close.assert_awaited_once()


class SetupCommandTests(unittest.TestCase):
    def test_exception_output_never_echoes_a_fill_value_or_database_secret(self):
        stderr = io.StringIO()
        with patch("sys.argv", ["session_setup", "status", "https://staging.example", "--authorized"]), \
             patch("core.session_setup.run", new_callable=AsyncMock, side_effect=RuntimeError("private-password")), redirect_stderr(stderr):
            self.assertEqual(main(), 1)
        self.assertNotIn("private-password", stderr.getvalue())
