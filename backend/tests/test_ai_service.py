import json

import httpx
import pytest

from backend.ai_service import AiService, AiRateLimitError, AiSchemaError


class Store:
    def __init__(self):
        self.records = {}

    async def get_record(self, kind, key):
        return self.records.get((kind, key))

    async def put_record(self, kind, key, value):
        self.records[(kind, key)] = value

    async def list_records(self, kind, _limit):
        return [value for (record_kind, _), value in self.records.items() if record_kind == kind]


@pytest.mark.asyncio
async def test_oversized_request_reports_size_limit_not_invalid_api_key():
    service = AiService(Store(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(413,
        json={"error": {"message": "Request too large for model: limit 8000 tokens, requested 9500"}})))
    with pytest.raises(ValueError) as failure:
        await service.check()
    assert "too large" in str(failure.value).lower()
    assert "API key" not in str(failure.value)
    assert getattr(failure.value, "status_code", None) == 413


@pytest.mark.asyncio
async def test_rate_limit_exposes_provider_retry_delay_without_losing_its_cause():
    service = AiService(Store(), api_key="test", transport=httpx.MockTransport(
        lambda _: httpx.Response(429, headers={"retry-after": "2"})))
    with pytest.raises(AiRateLimitError) as failure:
        await service.check()
    assert failure.value.retry_after_seconds == 2


@pytest.mark.asyncio
async def test_provider_schema_failure_preserves_json_for_individual_case_review():
    candidate = {"summary": "Review drafts", "cases": [{"name": "One case"}]}
    service = AiService(Store(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(400,
        json={"error": {"message": "JSON validation failed", "failed_generation": json.dumps(candidate)}})))
    with pytest.raises(AiSchemaError) as failure:
        await service.check()
    assert failure.value.candidate == candidate
    assert failure.value.metadata["recovered"] is True


@pytest.mark.asyncio
async def test_ai_status_and_connection_use_provider_and_record_usage():
    seen = []

    def provider(request):
        seen.append(request)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 3}})

    service = AiService(Store(), api_key="test", base_url="https://provider.example",
                        transport=httpx.MockTransport(provider))
    assert (await service.status())["configured"] is True
    assert (await service.check())["value"] == {"ok": True}
    assert len(seen) == 1
    assert (await service.status())["today"][0]["budgetTokens"] == 14


@pytest.mark.asyncio
async def test_provider_resolved_model_is_preserved_for_reproducibility():
    service = AiService(Store(), api_key='test', transport=httpx.MockTransport(lambda _: httpx.Response(200,
        json={'model': 'provider-resolved-model', 'choices': [{'finish_reason': 'stop', 'message': {'content': '{"ok":true}'}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1}})))
    result = await service.check()
    assert result['metadata']['model'] == 'provider-resolved-model'
    assert result['metadata']['requestedModel']


@pytest.mark.asyncio
async def test_voice_transcription_validates_audio_and_returns_text():
    def provider(request):
        assert request.url.path == "/audio/transcriptions"
        return httpx.Response(200, json={"text": "Create a project", "segments": [{"no_speech_prob": 0.01}]})

    service = AiService(Store(), api_key="test", base_url="https://provider.example",
                        transport=httpx.MockTransport(provider))
    with pytest.raises(ValueError, match="two minutes"):
        await service.transcribe(b"hello", "audio/webm", 121)
    assert (await service.transcribe(b"hello", "audio/webm", 3))["text"] == "Create a project"


@pytest.mark.asyncio
async def test_summary_rejects_hallucinated_finding_id():
    def provider(_):
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "overview": "One issue", "priorities": [{"findingId": "invented", "impact": "x", "likelyCause": "x", "solution": "x"}],
            "limitations": []})}}], "usage": {}})

    store = Store()
    service = AiService(store, api_key="test", transport=httpx.MockTransport(provider))
    with pytest.raises(ValueError, match="Unknown finding"):
        await service.summarize({"issues": [{"id": "real", "title": "Missing title"}], "pages": []})
    assert not [key for key in store.records if key[0] == "ai_cache"]
