import copy
import asyncio
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from unittest.mock import AsyncMock, patch

import httpx

from core.active_probe import ProbeOptions, run_probe
from core.site_scan import ScanBlocked, ScanPolicy


TARGET = "https://staging.example/"
URL = "https://staging.example/search?q=sample"
ENV = {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": TARGET, "ENABLE_ACTIVE_CHECKS": "true",
       "SCAN_PROBE_ENDPOINTS": json.dumps({"https://staging.example/search": ["q"]})}


class ActiveContracts(unittest.TestCase):
    def test_probe_requires_explicit_authorization_and_concrete_query(self):
        valid = {"check": "sql_error_probe", "url": URL, "parameter": "q", "authorized": True}
        self.assertEqual(ProbeOptions.model_validate(valid).parameter, "q")
        for override in [{"authorized": False}, {"authorized": 1}, {"check": "execute_sql"},
                         {"url": URL + "&q=duplicate"}, {"parameter": "password"},
                         {"url": URL + "#fragment"}, {"url": "https://user:pass@staging.example/search?q=x"}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                ProbeOptions.model_validate({**valid, **override})

    def test_operator_must_allow_exact_endpoint_and_parameter_separately(self):
        probe = ProbeOptions(check="sql_error_probe", url=URL, parameter="q", authorized=True)
        with patch.dict(os.environ, ENV):
            self.assertIsInstance(probe.policy(TARGET), ScanPolicy)
            for change in [{"ENABLE_ACTIVE_CHECKS": "false"}, {"SCAN_PROBE_ENDPOINTS": "{}"},
                           {"SCAN_PROBE_ENDPOINTS": json.dumps({"https://staging.example/search": ["other"]})}]:
                with patch.dict(os.environ, change), self.assertRaises(ValueError):
                    probe.policy(TARGET)

    def test_additional_query_parameters_require_operator_permission_too(self):
        probe = ProbeOptions(check="sql_error_probe", url=URL + "&mode=other", parameter="q", authorized=True)
        with patch.dict(os.environ, ENV), self.assertRaises(ValueError):
            probe.policy(TARGET)

    def test_probe_job_cannot_request_execution_credentials_or_provider_access(self):
        from core.jobs import JobRequest
        valid = {"kind": "site_probe", "confirm_page_read": True,
                 "probe": {"check": "sql_error_probe", "url": URL, "parameter": "q", "authorized": True}}
        self.assertEqual(JobRequest.model_validate(valid).kind, "site_probe")
        for override in [{"allow_ai": True}, {"confirm_execution": True}, {"confirm_page_read": False},
                         {"use_saved_session": True}, {"probe": None}, {"scan": {}}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                JobRequest.model_validate({**valid, **override})


class ProbeExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def execute(self, baseline, variant, *, baseline_status=200, variant_status=500):
        received, saved = [], []
        async def respond(request):
            received.append(request)
            quoted = "'" in parse_qs(urlsplit(str(request.url)).query)["q"][0]
            return httpx.Response(variant_status if quoted else baseline_status, text=variant if quoted else baseline,
                                  headers={"content-type": "text/html", "set-cookie": "session=do-not-replay"})
        async def save(report):
            saved.append(copy.deepcopy(report))
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with patch.dict(os.environ, ENV), patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                result = await run_probe(TARGET, ProbeOptions(check="sql_error_probe", url=URL, parameter="q", authorized=True),
                                         save, AsyncMock(), client=client)
        return result, received, saved

    async def test_differential_signal_is_potential_not_confirmed_and_raw_response_is_not_saved(self):
        result, received, saved = await self.execute("Search results", "SQLSTATE[42000] private-database-name")
        self.assertEqual(result["outcome"], "potential_issue")
        self.assertFalse(result["findings"][0]["confirmed_business_bug"])
        self.assertEqual(len(received), 2)
        self.assertTrue(all(request.method == "GET" and "cookie" not in request.headers for request in received))
        self.assertNotIn("private-database-name", str(saved))
        self.assertNotIn("q=sample", str(saved))
        self.assertGreaterEqual(len(saved), 3)

    async def test_baseline_error_or_unavailable_route_is_inconclusive_not_a_vulnerability(self):
        for text, status in [("SQLSTATE[42000] existing", 200), ("Not found", 404)]:
            result, received, _ = await self.execute(text, "SQLSTATE[42000] after", baseline_status=status)
            self.assertEqual(result["outcome"], "inconclusive")
            self.assertEqual(result["findings"], [])
            self.assertEqual(len(received), 1)

    async def test_generic_server_error_is_inconclusive_not_sql_injection(self):
        result, _, _ = await self.execute("Search results", "Temporary service unavailable")
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertEqual(result["findings"], [])

    async def test_no_indicator_is_not_a_security_pass(self):
        result, _, _ = await self.execute("Search results", "No matches", variant_status=200)
        self.assertEqual(result["outcome"], "no_error_indicator")
        self.assertEqual(result["findings"], [])
        self.assertNotIn("passed", str(result))

    async def test_redirect_cannot_expand_the_exact_probe_endpoint_scope(self):
        received = []
        async def respond(request):
            received.append(request)
            return httpx.Response(302, headers={"location": "/not-authorized?q=sample"})
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with patch.dict(os.environ, ENV), patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                result = await run_probe(TARGET, ProbeOptions(check="sql_error_probe", url=URL, parameter="q", authorized=True),
                                         AsyncMock(), AsyncMock(), client=client)
        self.assertEqual(len(received), 1)
        self.assertEqual(result["outcome"], "inconclusive")
        self.assertIn("probe_redirect_scope_expansion", result["diagnostics"])

    async def test_revoked_permission_stops_before_variant_and_keeps_baseline_evidence(self):
        received, snapshots = [], []
        async def respond(request):
            received.append(request)
            return httpx.Response(200, text="Search results")
        async def save(report):
            snapshots.append(copy.deepcopy(report))
            if report["pages"]:
                os.environ["ENABLE_ACTIVE_CHECKS"] = "false"
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            with patch.dict(os.environ, ENV), patch.object(ScanPolicy, "pinned_address", new_callable=AsyncMock, return_value="8.8.8.8"):
                result = await run_probe(TARGET, ProbeOptions(check="sql_error_probe", url=URL, parameter="q", authorized=True),
                                         save, AsyncMock(), client=client)
        self.assertEqual(len(received), 1)
        self.assertIn("active_checks_disabled", result["diagnostics"])
        self.assertEqual(len(snapshots[-1]["pages"]), 1)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.reads.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"SQLSTATE[42000] internal-name" if "'" in parse_qs(urlsplit(self.path).query)["q"][0] else b"Search results")
    def do_POST(self):
        self.server.writes.append(self.path)
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args):
        pass


class LocalProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_loopback_transport_only_dispatches_two_authorized_gets(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.reads, server.writes = [], []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        target = f"http://127.0.0.1:{server.server_port}/"
        try:
            with patch.dict(os.environ, {**ENV, "SCAN_ALLOWED_ORIGINS": target, "SCAN_ALLOW_LOOPBACK": "true",
                "SCAN_PROBE_ENDPOINTS": json.dumps({target + "search": ["q"]})}):
                result = await run_probe(target, ProbeOptions(check="sql_error_probe", url=target + "search?q=sample",
                    parameter="q", authorized=True), AsyncMock(), AsyncMock())
            self.assertEqual(len(server.reads), 2)
            self.assertEqual(server.writes, [])
            self.assertEqual(result["outcome"], "potential_issue")
            self.assertNotIn("internal-name", str(result))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
