import json
import copy

import pytest

from backend.ai_service import AiService
from backend.tests.test_ai_service import Store


def report():
    return {"issues": [{"id": "failure", "rule": "failed_resource_response", "severity": "Major", "title": "Search API unavailable",
        "url": "https://site.test/", "observed": "GET /api/search returned HTTP 503", "evidence": "HTTP 503", "recommendation": "Repair the service"}],
        "analysisEvidence": [{"id": "page", "url": "https://site.test/", "kind": "page", "details": {"title": "Catalog"}},
            {"id": "form", "url": "https://site.test/", "kind": "form", "details": {"name": "Catalog search"}}],
        "coverage": {"scanned": 1}, "limitations": ["No submissions performed."]}


class ReviewingAI(AiService):
    def __init__(self, value=None):
        super().__init__(Store(), api_key="fake")
        self.payload = None
        self.value = value or {"overview": "Search needs attention.", "priorities": [{"findingId": "failure",
            "impact": "Catalog search depends on an unavailable API.", "likelyCause": "Service unavailable; cause unverified.", "solution": "Inspect the cited response and retest search."}],
            "concerns": [{"title": "Search outcome not verified", "evidenceIds": ["form"],
                "impact": "Users may be unable to find items.", "verification": "With authorization, search for a known item and verify results."}],
            "limitations": ["Only observed page states reviewed."]}

    async def generate(self, task, payload, schema, **kwargs):
        self.payload = payload
        assert task == "summary"
        candidate = copy.deepcopy(self.value)
        for item in candidate["priorities"]:
            if item["findingId"] == "failure":
                item["findingId"] = payload["findings"][0]["id"]
        value = kwargs["validate"](candidate)
        return {"value": value, "metadata": {"model": "mock", "inputTokens": 10, "outputTokens": 10}}


@pytest.mark.asyncio
async def test_review_uses_page_evidence_and_keeps_new_concerns_unverified():
    service = ReviewingAI()
    result = await service.summarize(report())
    assert service.payload["evidence"]
    assert result["reviewVersion"] == 1
    assert result["concerns"][0]["status"] == "needs_verification"
    assert result["concerns"][0]["evidence"][0]["kind"] == "form"
    assert result["priorities"][0]["findingId"] == "failure"


@pytest.mark.asyncio
async def test_review_rejects_invented_or_duplicate_evidence_and_findings():
    service = ReviewingAI()
    service.value["concerns"][0]["evidenceIds"] = ["invented"]
    with pytest.raises(ValueError, match="evidence"):
        await service.summarize(report())
    service.value["concerns"][0]["evidenceIds"] = ["form"]
    service.value["priorities"] *= 2
    with pytest.raises(ValueError, match="Duplicate"):
        await service.summarize(report())


def test_context_budget_is_bounded_redacted_and_omissions_are_reported():
    from backend.site_intelligence import review_payload, sanitize
    assert "[malformed-url]" in sanitize("Invalid text https://[ from a page")
    data = report()
    data["analysisEvidence"] = [{"id": str(i), "url": "https://site.test/path?token=private", "kind": "page",
        "details": {"text": "email user@example.com token=private " + "x" * 3000}} for i in range(200)]
    payload = review_payload(data)
    encoded = json.dumps(payload, ensure_ascii=False).encode()
    assert len(encoded) <= 18000
    assert b"user@example.com" not in encoded and b"token=private" not in encoded
    assert payload["omittedEvidence"] > 0


def test_repeated_rule_noise_is_grouped_before_spending_model_context():
    from backend.site_intelligence import review_payload
    data = report()
    data["issues"] = [{**data["issues"][0], "id": str(i), "url": f"https://site.test/{i}"} for i in range(30)]
    payload = review_payload(data)
    assert len(payload["findings"]) == 1
    assert payload["findings"][0]["occurrences"] == 30
    assert payload["groupedFindings"] == 29


def test_measured_runtime_blockers_rank_before_same_severity_header_polish():
    from backend.site_analysis import rank_findings
    header = {"rule": "security_header_content_security_policy", "category": "security", "severity": "Major"}
    resource = {"rule": "failed_resource_response", "category": "network", "severity": "Major"}
    assert rank_findings([header, resource]) == [resource, header]


@pytest.mark.asyncio
async def test_policy_failures_do_not_become_confirmed_application_findings():
    from backend.job_dispatch import conclude
    class Unavailable:
        async def summarize(self, _):
            raise ValueError("Daily AI budget reached.")
    result = await conclude(report(), Unavailable(), {})
    assert result["source"] == "checks"
    assert result["aiReviewStatus"] == "unavailable"
    assert "budget" in result["aiReviewReason"].lower()


@pytest.mark.asyncio
async def test_equivalent_scans_have_stable_model_references_but_current_report_links():
    service = ReviewingAI()
    first = await service.summarize(report())
    offered = copy.deepcopy(service.payload)
    second_report = report()
    second_report["issues"][0]["id"] = "different-scan-uuid"
    second = await service.summarize(second_report)
    assert service.payload == offered
    assert first["priorities"][0]["findingId"] == "failure"
    assert second["priorities"][0]["findingId"] == "different-scan-uuid"


@pytest.mark.asyncio
async def test_provider_timeout_retains_measured_findings_summary():
    import httpx
    from backend.job_dispatch import conclude
    class Unavailable:
        async def summarize(self, _):
            raise httpx.ReadTimeout("provider timeout")
    result = await conclude(report(), Unavailable(), {})
    assert result["source"] == "checks"
    assert result["aiReviewStatus"] == "unavailable"


@pytest.mark.asyncio
async def test_actual_shared_cache_reuses_equivalent_scan_evidence_without_second_request():
    import httpx
    calls = []
    def provider(request):
        calls.append(request)
        payload = json.loads(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "overview": "Search needs attention", "priorities": [{"findingId": payload["findings"][0]["id"],
                "impact": "Search may be unavailable", "likelyCause": "Unverified service failure", "solution": "Retest search"}],
            "concerns": [], "limitations": ["Only observed states checked"]})}}], "usage": {"prompt_tokens": 100, "completion_tokens": 50}})
    service = AiService(Store(), api_key="test", transport=httpx.MockTransport(provider))
    await service.summarize(report())
    changed = report()
    changed["issues"][0]["id"] = "new-report-id"
    result = await service.summarize(changed)
    assert len(calls) == 1
    assert result["metadata"]["cacheHit"] is True
    assert result["priorities"][0]["findingId"] == "new-report-id"
