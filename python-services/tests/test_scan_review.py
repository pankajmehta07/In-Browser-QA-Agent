import io
import unittest
import zipfile
import os
import httpx
from xml.etree import ElementTree as ET
from unittest.mock import AsyncMock, patch

from core.scan_review import ReviewReply, review_scan, export_workbook


def evidence(findings=True):
    return {"revision": 2, "report": {"version": 1, "status": "partial", "target": "https://staging.example/",
        "pages": [{"location": "https://staging.example/", "http_status": 200}], "limitations": ["Partial DOM coverage"],
        "diagnostics": {"cross_origin_dependency": 1}, "findings": [{"id": "observed-1", "severity": "medium",
        "rule": "missing_accessible_name", "title": "Unnamed controls", "observed": "2 visible controls lacked names",
        "location": "https://staging.example/", "basis": "observed"}] if findings else []}}


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_review_cites_only_existing_evidence_and_uses_shared_budgeted_summary_task(self):
        value = {"summary": "Review names before broader testing.", "priorities": [{"finding_id": "observed-1",
                 "rationale": "Unclear controls can obstruct keyboard users.", "next_check": "Confirm accessible names with the native audit."}]}
        async def generate(task, payload, schema, **kwargs):
            self.assertEqual(task, "summary")
            self.assertEqual(payload["revision"], 2)
            self.assertIn("fingerprint", payload)
            self.assertLessEqual(kwargs["output_limit"], 700)
            kwargs["validate"](value)
            return type("Result", (), {"value": value, "metadata": {"budgetTokens": 100}})()
        service = type("Service", (), {"generate": AsyncMock(side_effect=generate)})()
        result = await review_scan(evidence(), service)
        self.assertEqual(result["review"]["priorities"][0]["finding_id"], "observed-1")
        self.assertEqual(result["classification"], "advisory")

    async def test_unknown_or_duplicate_citations_cannot_be_accepted(self):
        for ids in [["fabricated"], ["observed-1", "observed-1"]]:
            async def generate(task, payload, schema, **kwargs):
                value = {"summary": "Suggestion", "priorities": [{"finding_id": item, "rationale": "Reason", "next_check": "Check"} for item in ids]}
                kwargs["validate"](value)
            service = type("Service", (), {"generate": AsyncMock(side_effect=generate)})()
            with self.assertRaises(ValueError):
                await review_scan(evidence(), service)

    async def test_empty_evidence_uses_no_provider_call_and_makes_no_coverage_claim(self):
        service = type("Service", (), {"generate": AsyncMock()})()
        result = await review_scan(evidence(False), service)
        service.generate.assert_not_awaited()
        self.assertEqual(result["review"]["priorities"], [])
        self.assertEqual(result["metadata"]["budgetTokens"], 0)

    async def test_review_payload_excludes_unneeded_private_report_fields(self):
        row = evidence()
        row["report"]["private_body"] = "do-not-send-secret"
        async def generate(task, payload, schema, **kwargs):
            self.assertNotIn("do-not-send-secret", str(payload))
            return type("Result", (), {"value": {"summary": "Advisory", "priorities": []}, "metadata": {}})()
        await review_scan(row, type("Service", (), {"generate": AsyncMock(side_effect=generate)})())


class WorkbookTests(unittest.TestCase):
    def test_workbook_contains_evidence_limits_and_no_executable_formulas_or_external_links(self):
        row = evidence()
        row["report"]["findings"][0]["title"] = '=HYPERLINK("https://else.example","not executable")'
        data = export_workbook(row)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn("[Content_Types].xml", archive.namelist())
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            self.assertEqual([item.attrib["name"] for item in workbook.findall("{*}sheets/{*}sheet")], ["Findings", "Pages", "Limitations"])
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(sheet.findall(".//{*}f"), [])
            self.assertIn("HYPERLINK", str(archive.read("xl/worksheets/sheet1.xml")))
            self.assertFalse(any("externalLink" in name for name in archive.namelist()))


class SharedReviewServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_actual_shared_service_caches_by_revision_and_enforces_known_citations(self):
        from core.ai_service import AiService, AiSettings, AiResponseError
        from tests.ai_fixtures import MemoryAiStore, completion
        calls = []
        async def respond(request):
            calls.append(request)
            return completion({"summary": "Check the named control evidence.", "priorities": [{"finding_id": "observed-1", "rationale": "Name missing", "next_check": "Run the native audit"}]})
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-only-review-key"}, clear=True):
            settings = AiSettings.from_env()
        service = AiService(settings, MemoryAiStore(), transport=httpx.MockTransport(respond))
        row = evidence()
        first = await review_scan(row, service)
        second = await review_scan(row, service)
        self.assertFalse(first["metadata"]["cacheHit"])
        self.assertTrue(second["metadata"]["cacheHit"])
        self.assertEqual(second["metadata"]["budgetTokens"], 0)
        row["revision"] += 1
        await review_scan(row, service)
        self.assertEqual(len(calls), 2)
        async def fabricated(request):
            return completion({"summary": "Untrusted suggestion", "priorities": [{"finding_id": "invented", "rationale": "Reason", "next_check": "Check"}]})
        invalid = AiService(settings, MemoryAiStore(), transport=httpx.MockTransport(fabricated))
        with self.assertRaises(AiResponseError):
            await review_scan(row, invalid)

    async def test_daily_budget_zero_blocks_review_before_http_dispatch(self):
        from core.ai_service import AiService, AiSettings, AiBudgetError
        from tests.ai_fixtures import MemoryAiStore
        calls = []
        async def respond(request):
            calls.append(request)
            self.fail("No provider request is authorized with an exhausted budget")
        with patch.dict(os.environ, {"GROQ_API_KEY": "test-only-review-key", "LLM_DAILY_TOKEN_BUDGET": "0"}, clear=True):
            settings = AiSettings.from_env()
        service = AiService(settings, MemoryAiStore(), transport=httpx.MockTransport(respond))
        with self.assertRaises(AiBudgetError):
            await review_scan(evidence(), service)
        self.assertEqual(calls, [])
