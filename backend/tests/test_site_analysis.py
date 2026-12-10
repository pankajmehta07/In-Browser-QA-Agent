from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from backend.site_analysis import analyze_site, rank_findings


@pytest.fixture
def site():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/broken-app.js":
                self.send_response(503)
                self.send_header("Content-Type", "text/javascript")
                self.end_headers()
                return
            if self.path == "/semantic":
                body = """<html lang='en'><title>Catalog</title><h1>Catalog search</h1>
                    <form aria-label='Search catalog'><label>Search<input type='search' required></label><button>Search</button></form>
                    <input type='password' value='private-value'>
                    <script src='/broken-app.js'></script><script>fetch('/query',{method:'POST'})</script></html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body.encode())
                return
            body = ("<html lang='en'><title>Test</title><h1>Welcome</h1>"
                    "<a href='/other'>Other</a><img src='/logo.png'></html>") if self.path == "/" else (
                    "<html lang='en'><title>Other</title><h1>Other</h1></html>")
            encoded = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.asyncio
async def test_scan_reports_findings_on_actual_page_with_dashboard_contract(site):
    report = await analyze_site(site, max_pages=2)
    assert report["schemaVersion"] == 2
    assert report["scan"]["id"]
    assert report["coverage"]["scanned"] == 2
    assert report["pages"][0]["url"] == site
    image_issue = next(issue for issue in report["issues"] if issue["rule"] == "axe:image-alt")
    assert image_issue["url"] == site
    assert image_issue["location"] == "/"
    assert image_issue["suite"]["cases"][0]["steps"] == ["Check that every image has alternative text."]
    assert any(check["toolId"] == "accessibility_audit" and check["status"] == "failed" for check in report["toolResults"])


def test_priority_ranking_is_stable():
    issues = [{"severity": "Minor", "rule": "a"}, {"severity": "Critical", "rule": "b"},
              {"severity": "Major", "rule": "c"}]
    assert [issue["rule"] for issue in rank_findings(issues)] == ["b", "c", "a"]


@pytest.mark.asyncio
async def test_external_active_scan_rejects_missing_scope_before_navigation():
    with pytest.raises(ValueError, match="exact website origin"):
        await analyze_site("https://example.com/", mode="active")


@pytest.mark.asyncio
async def test_approved_sql_probe_is_attributed_to_the_exact_url(site, monkeypatch):
    calls = []

    async def probe(sql_url, parameter, origin):
        calls.append((sql_url, parameter, origin))
        return {"findings": [{"rule": "sql_injection_error_indicator", "severity": "Major",
                              "title": "Potential SQL injection error on a GET parameter",
                              "observed": "Quote-only error", "expected": "No database error",
                              "recommendation": "Use parameters", "evidence": "Quote-only signature"}],
                "actionsLog": [{"action": "GET", "target": "/search"}], "applicable": True,
                "coverageNote": "One approved parameter checked."}

    monkeypatch.setattr("backend.site_analysis.run_sql_injection_check", probe, raising=False)
    scope = {"authorized": True, "approved": True, "authorizedOrigin": site[:-1],
             "allowedActions": ["sql_injection"], "sqlUrl": site + "search?q=one", "sqlParameter": "q"}
    report = await analyze_site(site, mode="active", max_pages=1, active_scope=scope)
    assert calls == [(site + "search?q=one", "q", site[:-1])]
    issue = next(item for item in report["issues"] if item["rule"] == "sql_injection_error_indicator")
    assert issue["url"] == site + "search?q=one"
    tool = next(item for item in report["toolResults"] if item["toolId"] == "sql_injection_checker")
    assert tool["status"] == "failed"
    assert tool["pagesChecked"] == 1


@pytest.mark.asyncio
async def test_approved_form_inspection_is_reported_as_not_applicable_when_no_form_exists(site):
    scope = {"authorized": True, "approved": True, "authorizedOrigin": site[:-1],
             "allowedActions": ["form_validation"]}
    report = await analyze_site(site, mode="active", max_pages=1, active_scope=scope)
    tool = next(item for item in report["toolResults"] if item["toolId"] == "form_validator")
    assert tool["status"] == "not_applicable"
    assert "No required form controls" in tool["coverageNote"]


@pytest.mark.asyncio
async def test_scan_captures_semantic_contracts_real_http_errors_and_policy_blocks_separately(site):
    import json
    report = await analyze_site(site + "semantic", max_pages=1)
    assert report["analysisEvidence"]
    assert "private-value" not in json.dumps(report["analysisEvidence"])
    assert any(e["kind"] == "form" for e in report["analysisEvidence"])
    failure = next(i for i in report["issues"] if i["rule"] == "failed_resource_response")
    assert "503" in failure["observed"]
    assert report["preflight"]["blockedDependencies"]
    assert not any(i["rule"] == "failed_request" and "/query" in i["evidence"] for i in report["issues"])
    assert not any(i["rule"] == "console_error" for i in report["issues"])
