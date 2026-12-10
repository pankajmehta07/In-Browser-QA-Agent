import pytest

from backend.ai_parser import parse_with_fallback


@pytest.mark.asyncio
async def test_rule_parser_does_not_call_llm():
    async def forbidden(*_):
        raise AssertionError("LLM must not be called for known instructions")

    parsed = await parse_with_fallback("Click Login.", target_url="http://127.0.0.1:5173/", infer=forbidden)
    assert parsed["metadata"]["source"] == "rule_based"
    assert parsed["steps"] == [{"action": "click", "target": "Login"}]


@pytest.mark.asyncio
async def test_human_request_uses_llm_and_keeps_credentials_out_of_prompt():
    seen = []

    async def infer(prompt):
        seen.append(prompt)
        return {"steps": [
            {"action": "type", "target": "Email", "value": "{{private_0}}"},
            {"action": "type", "target": "Password", "value": "{{private_1}}"},
            {"action": "click", "target": "Login"},
            {"action": "click", "target": "Projects"},
            {"action": "click", "target": "Create Project"},
            {"action": "type", "target": "Project Name", "value": "Rudra"},
            {"action": "click", "target": "Create Project"},
            {"action": "check_visible", "target": "Rudra"},
        ], "metadata": {"model": "fake", "inputTokens": 10, "outputTokens": 20}}

    parsed = await parse_with_fallback(
        "Log in using email: user@example.com and password: password123. Create a project named Rudra.",
        target_url="http://127.0.0.1:5173/", infer=infer,
    )
    assert "user@example.com" not in str(seen)
    assert "password123" not in str(seen)
    assert parsed["steps"][0]["value"] == "user@example.com"
    assert parsed["steps"][1]["value"] == "password123"
    assert parsed["metadata"]["source"] == "llm"


@pytest.mark.asyncio
async def test_llm_cannot_invent_unsafe_navigation():
    async def infer(_):
        return {"steps": [{"action": "navigate", "target": "https://evil.example/"}], "metadata": {}}

    with pytest.raises(ValueError, match="authorized website"):
        await parse_with_fallback("Visit the dashboard then run a check", target_url="https://example.com/", infer=infer)


@pytest.mark.asyncio
async def test_llm_goto_url_uses_navigation_action():
    async def infer(_):
        return {"steps": [{"action": "goto", "target": "http://127.0.0.1:5173/"}], "metadata": {}}

    parsed = await parse_with_fallback("Visit the starting website", target_url="http://127.0.0.1:5173/", infer=infer)
    assert parsed["steps"] == [{"action": "navigate", "target": "http://127.0.0.1:5173/"}]


@pytest.mark.asyncio
async def test_llm_goto_url_cannot_bypass_authorized_website_check():
    async def infer(_):
        return {"steps": [{"action": "goto", "target": "https://evil.example/"}], "metadata": {}}

    with pytest.raises(ValueError, match="authorized website"):
        await parse_with_fallback("Visit the starting website", target_url="https://example.com/", infer=infer)
