import asyncio
import hashlib
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from core.site_scan import ScanBlocked, ScanOptions, ScanPolicy, PinnedGateway, observations_to_findings
from core.jobs import JobRequest, request_hash, submit


TARGET = "https://staging.example/projects"


class ScanContracts(unittest.TestCase):
    def test_scan_requires_explicit_page_read_and_no_execution_or_provider_consent(self):
        valid = {"kind": "site_scan", "confirm_page_read": True, "scan": {"max_pages": 3}}
        self.assertEqual(JobRequest.model_validate(valid).scan.max_pages, 3)
        for change in [{"confirm_page_read": False}, {"allow_ai": True}, {"confirm_execution": True},
                       {"use_saved_session": True}, {"instruction": "submit forms"},
                       {"scan": {"max_pages": 11}}, {"scan": {"max_requests": 401}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                JobRequest.model_validate({**valid, **change})
        with self.assertRaises(ValueError):
            JobRequest.model_validate({"kind": "workflow_preview", "instruction": "Review", "allow_ai": True,
                                        "confirm_page_read": True, "scan": {}})

    def test_old_job_hash_is_unchanged_by_optional_scan_field(self):
        original = {"kind": "workflow_preview", "tests": [], "instruction": "Review", "confirm_execution": False,
                    "confirm_page_read": True, "allow_ai": True, "use_saved_session": False}
        encoded = json.dumps({"version": 1, "request": original, "target": TARGET}, sort_keys=True, separators=(",", ":"))
        self.assertEqual(request_hash(JobRequest.model_validate(original), TARGET), hashlib.sha256(encoded.encode()).hexdigest())

    def test_scan_options_are_bounded_and_strict(self):
        self.assertEqual(ScanOptions().max_pages, 3)
        for value in [{"max_pages": True}, {"max_seconds": 181}, {"max_bytes": 33554433}, {"unknown": True}]:
            with self.assertRaises(ValueError):
                ScanOptions.model_validate(value)

    def test_policy_requires_opt_in_and_exact_origin(self):
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "false"}), self.assertRaises(ScanBlocked):
            ScanPolicy.from_env(TARGET)
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": "https://other.example"}), self.assertRaises(ScanBlocked):
            ScanPolicy.from_env(TARGET)

    def test_destinations_reject_credentials_cross_origin_fragments_and_unsafe_routes(self):
        policy = ScanPolicy(TARGET)
        self.assertEqual(policy.destination("/tasks?q=active#section", TARGET), "https://staging.example/tasks?q=active")
        for value in ["https://user:pass@staging.example/", "https://else.example/", "file:///etc/passwd", "/logout", "/delete?id=1", "https://staging.example:444/"]:
            with self.subTest(value=value), self.assertRaises(ScanBlocked):
                policy.destination(value, TARGET)

    def test_findings_are_observations_not_confirmed_business_bugs(self):
        findings = observations_to_findings({"title": "", "lang": "", "missing_names": 2, "overflow": True}, "/projects", 200)
        self.assertTrue(any(item["rule"] == "missing_accessible_name" for item in findings))
        self.assertTrue(all(item["basis"] == "observed" for item in findings))
        self.assertFalse(any(item.get("confirmed_business_bug") for item in findings))


class ScanNetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_public_private_dns_answers_fail_closed(self):
        policy = ScanPolicy(TARGET)
        with patch("core.site_scan.resolve_addresses", new_callable=AsyncMock, return_value=["8.8.8.8", "127.0.0.1"]):
            with self.assertRaisesRegex(ScanBlocked, "private_address"):
                await policy.pinned_address(TARGET)

    async def test_multicast_and_reserved_addresses_are_not_public_destinations(self):
        for address in ["224.0.0.1", "ff02::1", "0.0.0.0", "::", "169.254.169.254"]:
            with self.subTest(address=address), patch("core.site_scan.resolve_addresses", new_callable=AsyncMock, return_value=[address]):
                with self.assertRaises(ScanBlocked):
                    await ScanPolicy(TARGET).pinned_address(TARGET)

    async def test_private_targets_require_separate_explicit_local_permission(self):
        with patch("core.site_scan.resolve_addresses", new_callable=AsyncMock, return_value=["127.0.0.1"]):
            with self.assertRaises(ScanBlocked):
                await ScanPolicy("http://127.0.0.1:5173/").pinned_address("http://127.0.0.1:5173/")
            self.assertEqual(await ScanPolicy("http://127.0.0.1:5173/", allow_loopback=True).pinned_address("http://127.0.0.1:5173/"), "127.0.0.1")

    async def test_transport_pins_ip_preserves_host_sni_and_never_sends_credentials(self):
        received = []
        async def respond(request):
            received.append(request)
            return httpx.Response(200, headers={"content-type": "text/html", "set-cookie": "secret=value"}, text="ok")
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            gateway = PinnedGateway(ScanPolicy(TARGET), ScanOptions(), client=client)
            with patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                status, headers, body = await gateway.fetch(TARGET)
        self.assertEqual(status, 200)
        self.assertEqual(received[0].url.host, "8.8.8.8")
        self.assertEqual(received[0].headers["host"], "staging.example")
        self.assertEqual(received[0].extensions["sni_hostname"], b"staging.example")
        self.assertNotIn("cookie", received[0].headers)
        self.assertNotIn("authorization", received[0].headers)
        self.assertNotIn("set-cookie", headers)
        self.assertEqual(body, b"ok")

    async def test_redirect_destination_checked_before_browser_follows(self):
        async def respond(request):
            return httpx.Response(302, headers={"location": "http://169.254.169.254/latest"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            gateway = PinnedGateway(ScanPolicy(TARGET), ScanOptions(), client=client)
            with patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                with self.assertRaises(ScanBlocked):
                    await gateway.fetch(TARGET)
        self.assertEqual(gateway.requests, 1)

    async def test_every_redirect_hop_is_pinned_and_response_cookies_are_not_replayed(self):
        received = []
        async def respond(request):
            received.append(request)
            if request.url.path == "/start":
                return httpx.Response(302, headers={"location": "/end", "set-cookie": "auth=never-replay; Path=/"})
            return httpx.Response(200, text="done", headers={"set-cookie": "auth=never-replay; Path=/"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            gateway = PinnedGateway(ScanPolicy(TARGET), ScanOptions(), client=client)
            with patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8") as pin:
                await gateway.fetch("https://staging.example/start")
                await gateway.fetch("https://staging.example/end")
        self.assertEqual(pin.await_count, 3)
        self.assertEqual(len(received), 3)
        self.assertTrue(all("cookie" not in request.headers for request in received))

    async def test_browser_write_is_rejected_before_transport(self):
        route = SimpleNamespace(request=SimpleNamespace(method="POST"), abort=AsyncMock())
        gateway = PinnedGateway(ScanPolicy(TARGET), ScanOptions(), client=None)
        with patch.object(gateway, "fetch", new_callable=AsyncMock) as fetch:
            await gateway.route(route, None)
        fetch.assert_not_awaited()
        self.assertEqual(gateway.blocked, {"write_method_blocked": 1})

    async def test_limits_reserved_before_dispatch_and_decompressed_bytes_bounded(self):
        called = []
        async def respond(request):
            called.append(request)
            return httpx.Response(200, content=b"x" * 1100)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            gateway = PinnedGateway(ScanPolicy(TARGET), ScanOptions(max_requests=1, max_bytes=1024), client=client)
            with patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                with self.assertRaisesRegex(ScanBlocked, "byte_limit"):
                    await gateway.fetch(TARGET)
                with self.assertRaisesRegex(ScanBlocked, "request_limit"):
                    await gateway.fetch(TARGET)
        self.assertEqual(len(called), 1)

    async def test_submission_checks_policy_before_enqueuing_scan(self):
        body = JobRequest.model_validate({"kind": "site_scan", "confirm_page_read": True})
        store = type("Store", (), {"find_key": AsyncMock(return_value=None), "enqueue": AsyncMock()})()
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "false"}), self.assertRaises(ValueError):
            await submit(store, body, "scan-1", TARGET)
        store.enqueue.assert_not_awaited()

    async def test_displayed_scan_origin_cannot_change_before_submission(self):
        body = JobRequest.model_validate({"kind": "site_scan", "confirm_page_read": True, "expected_scan_origin": "https://previous.example"})
        store = type("Store", (), {"find_key": AsyncMock(return_value=None), "enqueue": AsyncMock()})()
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": "https://staging.example"}), self.assertRaises(ValueError):
            await submit(store, body, "reviewed-origin-1", TARGET)
        store.enqueue.assert_not_awaited()
