import pytest

from backend.sql_probe import run_sql_injection_check


@pytest.mark.asyncio
async def test_quote_only_database_error_is_reported_as_potential():
    calls = []

    async def request(url):
        calls.append(url)
        return {"status": 500, "body": "PostgreSQL syntax error"} if "%27" in url else {"status": 200, "body": "results"}

    result = await run_sql_injection_check("https://example.com/search?q=alpha", "q", "https://example.com", requester=request)
    assert len(calls) == 3
    assert result["findings"][0]["rule"] == "sql_injection_error_indicator"
    assert "potential" in result["findings"][0]["title"].lower()
    assert "PostgreSQL" not in str(result)


@pytest.mark.asyncio
async def test_existing_error_or_redirect_does_not_become_finding():
    async def already_broken(_):
        return {"status": 200, "body": "SQL syntax error"}

    result = await run_sql_injection_check("https://example.com/search?q=alpha", "q", "https://example.com", requester=already_broken)
    assert result["findings"] == []

    calls = []

    async def redirect(url):
        calls.append(url)
        return {"status": 302, "body": ""}

    result = await run_sql_injection_check("https://example.com/search?q=alpha", "q", "https://example.com", requester=redirect)
    assert len(calls) == 1
    assert result["applicable"] is False
