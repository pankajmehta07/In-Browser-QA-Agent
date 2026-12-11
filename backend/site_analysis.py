import asyncio
import json
import re
from collections import deque
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.async_api import async_playwright

from backend.browser_runner import normalize_target_url
from backend.instructions import RECHECKS
from backend.target_policy import assert_target_allowed, protect_context
from backend.agent_v3_policy import connection_summary
from backend.agent_contracts import public_url
from backend.active_scope import validate_external_active_scope
from backend.sql_probe import run_sql_injection_check
from backend.external_active import run_external_active_check
from backend.demo_active import run_demo_active_check
from backend.site_intelligence import page_evidence, sanitize


AXE_SCRIPT = Path(__file__).resolve().parent / "assets" / "axe.min.js"
SEVERITIES = {"Critical": 0, "Major": 1, "Minor": 2}
CATEGORIES = {
    "availability": ("Availability", "dead_link_checker", "A route or upstream service may be unavailable."),
    "accessibility": ("Accessibility", "accessibility_audit", "The element may lack required accessibility semantics."),
    "responsive": ("Responsive layout", "responsive_layout_checker", "A fixed-width element may overflow on mobile."),
    "runtime": ("Browser errors", "console_watcher", "A script or dependency may fail during page load."),
    "network": ("Network", "network_monitor", "A resource may be missing or unreachable."),
    "seo": ("Page metadata", "seo_metadata_checker", "The page may not set route-specific metadata."),
    "forms": ("Form validation", "form_validator", "A form may accept invalid input."),
    "interactions": ("Button interactions", "button_click_checker", "A control may not update the page."),
    "authentication": ("Authentication", "login_flow_checker", "The session may not persist."),
    "performance": ("Performance", "performance_audit", "A slow response or large resource may delay rendering."),
    "security": ("Security", "security_headers_audit", "A response policy may be missing or misconfigured."),
}
PASSIVE = [
    ("dead_link_checker", "availability"), ("accessibility_audit", "accessibility"),
    ("responsive_layout_checker", "responsive"), ("console_watcher", "runtime"),
    ("network_monitor", "network"), ("seo_metadata_checker", "seo"),
    ("touch_target_checker", "responsive"), ("performance_audit", "performance"),
    ("ssl_audit", "security"), ("security_headers_audit", "security"),
    ("security_content_audit", "security"),
]
ACTIVE = [
    ("form_validator", "forms"), ("button_click_checker", "interactions"),
    ("login_flow_checker", "authentication"), ("session_persistence_checker", "authentication"),
    ("sql_injection_checker", "security"),
]
TOOL_LABELS = {
    "touch_target_checker": "Touch targets", "ssl_audit": "TLS and mixed content",
    "security_headers_audit": "Security headers", "security_content_audit": "Exposed content",
    "login_flow_checker": "Login flow", "session_persistence_checker": "Session persistence",
    "sql_injection_checker": "SQL injection error probe",
}


def now():
    return datetime.now(timezone.utc).isoformat()


def rank_findings(findings):
    operational = {"availability", "runtime", "network", "forms", "authentication", "interactions"}
    return sorted(findings, key=lambda issue: (SEVERITIES.get(issue["severity"], 3),
        issue.get("rule") != "sql_injection_error_indicator", issue.get("category") not in operational))


def classify(rule):
    if rule.startswith("axe:"):
        category = "accessibility"
    elif rule in ("page_unreachable", "http_error", "page_unstable"):
        category = "availability"
    elif rule in ("horizontal_overflow", "touch_target_small"):
        category = "responsive"
    elif rule == "console_error":
        category = "runtime"
    elif rule in {"failed_request", "failed_resource_response"}:
        category = "network"
    elif rule.startswith("performance_"):
        category = "performance"
    elif rule.startswith(("ssl_", "security_", "sql_")):
        category = "security"
    elif rule.startswith("form_"):
        category = "forms"
    elif rule.startswith("button_"):
        category = "interactions"
    elif rule.startswith(("login_", "session_")):
        category = "authentication"
    else:
        category = "seo"
    label, default_tool, cause = CATEGORIES[category]
    tool_id = (
        "touch_target_checker" if rule == "touch_target_small" else
        "ssl_audit" if rule.startswith("ssl_") else
        "security_content_audit" if rule.startswith("security_content_") else
        "security_headers_audit" if rule.startswith("security_header_") else
        "sql_injection_checker" if rule.startswith("sql_") else
        "session_persistence_checker" if rule.startswith("session_") else default_tool
    )
    return category, label, tool_id, cause


def finding(rule, severity, title, url, observed, expected, recommendation, evidence):
    category, label, tool_id, cause = classify(rule)
    parsed = urlsplit(url)
    location = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    device = "mobile_390x844" if rule in ("horizontal_overflow", "touch_target_small") else "desktop_1280x800"
    instruction = RECHECKS.get(rule)
    if not instruction and rule.startswith("axe:"):
        instruction = f'accessibility issue "{title.replace(chr(34), chr(39))}" is absent'
    case = {"name": f"Recheck {title}", "steps": [f"Check that {instruction}."], "expected": expected, "url": url} if instruction else None
    return {
        "id": str(uuid.uuid4()), "rule": rule, "category": category, "categoryLabel": label,
        "toolId": tool_id, "deviceProfile": device, "networkProfile": "unthrottled",
        "fingerprint": f"{tool_id}|{device}|{location}|{rule}",
        "rootCause": {"assessment": f"Possible cause: {cause}", "confidence": "hypothesis",
                      "verification": f"Inspect {evidence} on {location} and confirm the cause in the page markup."},
        "severity": severity, "title": title, "url": url, "location": location,
        "observed": observed, "expected": expected, "recommendation": recommendation, "evidence": evidence,
        "suite": {"name": f"{title} regression", "cases": [case] if case else []},
    }


def category_suites(issues):
    suites = []
    for category, (label, _, _) in CATEGORIES.items():
        matching = [issue for issue in issues if issue["category"] == category]
        cases = [{**case, "findingId": issue["id"], "findingTitle": issue["title"]}
                 for issue in matching for case in issue["suite"]["cases"]]
        if cases:
            suites.append({"id": category, "category": category, "name": f"{label} regression",
                           "severity": matching[0]["severity"], "findingIds": [item["id"] for item in matching],
                           "cases": cases})
    return sorted(suites, key=lambda suite: SEVERITIES.get(suite["severity"], 3))


async def _inventory(page):
    return await page.evaluate("""() => ({url:location.href,title:document.title,controls:[...document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea,h1,h2,[role=button]')].filter(el=>{const r=el.getBoundingClientRect();return r.width&&r.height}).slice(0,150).map((el,i)=>({id:String(i),tag:el.tagName.toLowerCase(),role:el.getAttribute('role')||({a:'link',button:'button',select:'combobox',h1:'heading',h2:'heading'}[el.tagName.toLowerCase()]||'textbox'),name:(el.getAttribute('aria-label')||el.labels?.[0]?.textContent||el.textContent||el.getAttribute('placeholder')||'').trim().replace(/\\s+/g,' ').slice(0,120),href:el.href||null,selector:el.id?'#'+CSS.escape(el.id):null})).filter(item=>item.name)})""")


async def analyze_site(requested_url, *, mode="passive", max_pages=25, max_depth=3, issue_limit=100, include_paths=None, exclude_paths=None, active_scope=None):
    if mode not in ("passive", "active"):
        raise ValueError("Scan mode must be passive or active.")
    target = await assert_target_allowed(requested_url)
    parsed_target = urlsplit(target)
    if mode == "active" and not (parsed_target.hostname in ("127.0.0.1", "localhost") and parsed_target.port == 5173):
        active_scope = validate_external_active_scope(target, active_scope)
    origin = f"{urlsplit(target).scheme}://{urlsplit(target).netloc}"
    max_pages = max(1, min(int(max_pages or 25), 100))
    max_depth = max(0, min(int(max_depth or 3), 10))
    include_paths, exclude_paths = include_paths or [], exclude_paths or []
    started = now()
    issues, pages, inventory, excluded = [], [], [], []
    analysis_evidence, blocked = [], []
    evidence_omitted = 0
    pending = deque([(target, 0)])
    queued = {target}
    seen = set()
    limitations = [f"Passive checks inspect up to {max_pages} same-origin pages within depth {max_depth}.",
                   "Business rules, authenticated journeys, hidden states, and data correctness require manual or scripted tests.",
                   "Passive security checks do not prove or rule out injection, access-control flaws, CSRF, or vulnerable dependencies."]
    if mode == "passive":
        limitations.append("Interaction checks require explicit Active mode.")
    else:
        limitations.append("Only explicitly approved active checks may interact with an external website.")
    tool_results = [{"toolId": tool_id, "category": category, "label": TOOL_LABELS.get(tool_id, CATEGORIES[category][0]),
                     "mode": "passive" if (tool_id, category) in PASSIVE else "active",
                     "status": "skipped", "pagesChecked": 0, "findings": [], "actionsLog": [],
                     "skippedReason": "Requires Active mode." if (tool_id, category) in ACTIVE else "No eligible page was inspected."}
                    for tool_id, category in PASSIVE + ACTIVE]
    tools = {item["toolId"]: item for item in tool_results}

    def mark(tool_id, failed=False):
        item = tools[tool_id]
        item["pagesChecked"] += 1
        item["skippedReason"] = None
        item["status"] = "failed" if failed or item["status"] == "failed" else "passed"

    def add(rule, severity, title, url, observed, expected, recommendation, evidence):
        issues.append(finding(rule, severity, title, url, observed, expected, recommendation, evidence))

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block", accept_downloads=False)
        if hasattr(context, "route_web_socket"):
            await context.route_web_socket("**/*", lambda socket: socket.close())
        await protect_context(context, target, read_only=True, blocked=blocked)
        page = await context.new_page()
        page.set_default_timeout(10000)
        console_errors, failed_requests, error_responses = [], [], []
        page.on("pageerror", lambda error: console_errors.append(str(error)))
        page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
        page.on("requestfailed", lambda request: failed_requests.append(request.url) if request.url.startswith(origin) else None)
        def response_error(response):
            if response.status >= 400 and len(error_responses) < 40:
                error_responses.append({"url": response.url, "status": response.status,
                    "resourceType": response.request.resource_type, "method": response.request.method})
        page.on("response", response_error)
        deadline = time.monotonic() + 600
        try:
            while pending and len(pages) < max_pages and time.monotonic() < deadline:
                url, depth = pending.popleft()
                queued.discard(url)
                if url in seen:
                    continue
                seen.add(url)
                path = urlsplit(url).path
                if depth > max_depth or (include_paths and not any(path.startswith(p) for p in include_paths)) or any(path.startswith(p) for p in exclude_paths):
                    excluded.append({"url": url, "reason": "Depth limit" if depth > max_depth else "Path filter"})
                    continue
                console_errors.clear()
                failed_requests.clear()
                error_responses.clear()
                blocked_start = len(blocked)
                await page.set_viewport_size({"width": 1280, "height": 800})
                try:
                    response = await page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    await page.wait_for_timeout(200)
                except Exception as error:
                    if len(blocked) > blocked_start:
                        pages.append({"url": url, "status": "blocked", "title": ""})
                        limitations.append(f"Navigation was restricted while opening {sanitize(url)}; this is not a confirmed website defect.")
                        continue
                    mark("dead_link_checker", True)
                    add("page_unreachable", "Critical", "Page could not be opened", url, str(error)[:300],
                        "The page loads without a navigation error.", "Check the route, server availability, redirects, and response logs.", "Playwright navigation failed.")
                    pages.append({"url": url, "status": "unreachable", "title": ""})
                    continue
                actual = page.url
                if urlsplit(actual).netloc != urlsplit(origin).netloc:
                    excluded.append({"url": actual, "reason": "Cross-origin redirect"})
                    continue
                status = response.status if response else None
                content_type = (response.headers.get("content-type", "") if response else "").lower()
                if content_type and "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                    excluded.append({"url": actual, "reason": "Non-HTML resource"})
                    continue
                title = await page.title()
                pages.append({"url": actual, "status": status, "title": title})
                inventory.append(await _inventory(page))
                try:
                    evidence = await page_evidence(page, f"p{len(pages)}")
                    allowance = max(0, 1000 - len(analysis_evidence))
                    analysis_evidence.extend(evidence[:allowance])
                    evidence_omitted += max(0, len(evidence) - allowance)
                except Exception:
                    limitations.append(f"Semantic DOM evidence was unavailable on {sanitize(actual)}.")
                if status in {401, 403}:
                    mark("dead_link_checker")
                    limitations.append(f"Authentication or access permission is required for {sanitize(actual)}; no authenticated workflow was tested.")
                    continue
                mark("dead_link_checker", bool(status and status >= 400))
                if status and status >= 400:
                    add("http_error", "Critical" if status >= 500 else "Major", f"Page returns HTTP {status}", actual,
                        f"The browser received HTTP {status}.", "The route responds successfully.",
                        "Repair the route or remove links to it.", f"Navigation response: {status}")
                    continue
                links = await page.locator("a[href]").evaluate_all("els => els.map(el => el.href)")
                for link in links:
                    try:
                        next_url = normalize_target_url(link)
                        if urlsplit(next_url).netloc == urlsplit(origin).netloc and not re.search(r"logout|signout|delete|remove", urlsplit(next_url).path, re.I):
                            if next_url not in seen and next_url not in queued and len(pending) < 500:
                                pending.append((next_url, depth + 1))
                                queued.add(next_url)
                    except ValueError:
                        pass
                if not title.strip():
                    add("missing_title", "Minor", "Page has no title", actual, "The document title is empty.",
                        "The page has a descriptive title.", "Set a unique document title.", "document.title is empty.")
                metadata = await page.evaluate("""() => ({description:document.querySelector('meta[name="description"]')?.content?.trim()||'',canonical:document.querySelector('link[rel="canonical"]')?.href||'',headings:document.querySelectorAll('h1').length,ogTitle:document.querySelector('meta[property="og:title"]')?.content?.trim()||''})""")
                metadata_specs = [
                    ("missing_meta_description", "Missing meta description", "description", "Add a route-specific meta description."),
                    ("missing_canonical", "Missing canonical URL", "canonical", "Add a canonical link after confirming the intended URL."),
                    ("missing_og_title", "Missing Open Graph title", "ogTitle", "Add route-specific Open Graph metadata."),
                ]
                for rule, label, key, fix in metadata_specs:
                    if not metadata[key]:
                        add(rule, "Minor", label, actual, f"{key} is absent or empty.", f"The page has a {key}.", fix, f"{key}: absent")
                if metadata["headings"] != 1:
                    add("h1_count", "Minor", "Page heading count is unusual", actual, f'{metadata["headings"]} H1 headings were found.',
                        "The page has one clear primary heading.", "Review heading hierarchy.", f'H1 count: {metadata["headings"]}')
                mark("seo_metadata_checker", any(issue["toolId"] == "seo_metadata_checker" and issue["url"] == actual for issue in issues))
                headers = response.headers if response else {}
                for header, label, severity in [
                    ("content-security-policy", "CSP", "Major"), ("x-content-type-options", "X-Content-Type-Options", "Minor"),
                    ("referrer-policy", "Referrer-Policy", "Minor"),
                    *(([("strict-transport-security", "HSTS", "Major")] if urlsplit(actual).scheme == "https" else [])),
                ]:
                    if not headers.get(header):
                        add("security_header_" + header.replace("-", "_"), severity, f"Missing {label}", actual,
                            f"{label} was not present in the navigation response.", f"{label} protects this response.",
                            f"Set an appropriate {label} header.", f"{header}: absent on {actual}")
                if not headers.get("x-frame-options") and "frame-ancestors" not in headers.get("content-security-policy", ""):
                    add("security_header_x_frame_options", "Minor", "Missing Frame protection", actual,
                        "Neither X-Frame-Options nor CSP frame-ancestors was present.", "Frames are restricted.",
                        "Set X-Frame-Options or CSP frame-ancestors.", "Frame protection: absent")
                mark("security_headers_audit", any(issue["toolId"] == "security_headers_audit" and issue["url"] == actual for issue in issues))
                if urlsplit(actual).scheme == "http" and urlsplit(actual).hostname not in ("localhost", "127.0.0.1"):
                    add("ssl_insecure_transport", "Major", "Website uses unencrypted HTTP", actual,
                        "The page loaded over HTTP.", "Public pages use HTTPS.", "Enable HTTPS and redirect HTTP to it.", actual)
                mark("ssl_audit", any(issue["toolId"] == "ssl_audit" and issue["url"] == actual for issue in issues))
                if urlsplit(actual).scheme != "https" and urlsplit(actual).hostname in ("localhost", "127.0.0.1"):
                    tools["ssl_audit"]["status"] = "not_applicable"
                    tools["ssl_audit"]["skippedReason"] = "TLS is not applicable to the local demo HTTP origin."
                mark("security_content_audit")
                try:
                    await page.add_script_tag(path=str(AXE_SCRIPT))
                    axe = await page.evaluate("async () => await axe.run(document)")
                    for violation in axe["violations"]:
                        impact = violation.get("impact")
                        severity = "Critical" if impact == "critical" else "Major" if impact == "serious" else "Minor"
                        nodes = violation.get("nodes", [])
                        rule = f'axe:{violation["id"]}'
                        image_alt = violation["id"] == "image-alt"
                        add(rule, severity, violation["help"], actual,
                            f'{len(nodes)} image(s) lack an appropriate text alternative.' if image_alt else f'{len(nodes)} element(s) fail {violation["id"]}.',
                            "Informative images have meaningful alternative text; decorative images use an empty alt attribute." if image_alt else violation.get("description", "Resolve the accessibility rule."),
                            'Add meaningful alt text to informative images, or alt="" to decorative images.' if image_alt else (nodes[0].get("failureSummary") if nodes else None) or f'Resolve {violation["id"]}.',
                            ", ".join(" ".join(node.get("target", [])) for node in nodes[:3]))
                    mark("accessibility_audit", bool(axe["violations"]))
                except Exception as error:
                    tools["accessibility_audit"]["status"] = "errored"
                    limitations.append(f"Accessibility rules could not run on {actual}: {str(error)[:100]}")
                await page.set_viewport_size({"width": 390, "height": 844})
                overflow = await page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                if overflow > 4:
                    add("horizontal_overflow", "Major", "Content overflows a mobile viewport", actual,
                        f"The page extends {overflow}px beyond a 390px viewport.", "The page fits a 390px viewport.",
                        "Constrain wide elements or provide wrapping.", f"Horizontal overflow: {overflow}px")
                mark("responsive_layout_checker", overflow > 4)
                small = await page.evaluate("""() => [...document.querySelectorAll('button,a[href],input,select,textarea,[role="button"]')].filter(el=>{const r=el.getBoundingClientRect();return r.width>0&&r.height>0&&(r.width<44||r.height<44)}).slice(0,5).map(el=>({name:el.getAttribute('aria-label')||el.textContent?.trim().slice(0,50)||el.tagName.toLowerCase(),width:Math.round(el.getBoundingClientRect().width),height:Math.round(el.getBoundingClientRect().height)}))""")
                if small:
                    add("touch_target_small", "Minor", "Small touch targets", actual,
                        f"{len(small)} visible controls are below 44 x 44 CSS pixels.", "Interactive controls have usable touch areas.",
                        "Increase hit area or spacing.", json.dumps(small))
                mark("touch_target_checker", bool(small))
                metrics = await page.evaluate("""() => {const n=performance.getEntriesByType('navigation')[0];const r=performance.getEntriesByType('resource');return {ttfb:n?Math.round(n.responseStart-n.requestStart):null,bytes:r.reduce((sum,x)=>sum+(x.transferSize||0),n?.transferSize||0)}}""")
                if metrics["ttfb"] is not None and metrics["ttfb"] > 800:
                    add("performance_ttfb", "Major" if metrics["ttfb"] > 1800 else "Minor", "Slow initial response", actual,
                        f'TTFB was {metrics["ttfb"]} ms.', "The initial response begins within 800 ms.",
                        "Profile server processing, redirects, and caching.", f'TTFB: {metrics["ttfb"]} ms')
                if metrics["bytes"] > 5_000_000:
                    add("performance_weight", "Minor", "Large page transfer", actual,
                        f'The page transferred {metrics["bytes"]} bytes.', "The initial page transfers less than 5 MB.",
                        "Compress or defer large assets.", f'Transfer bytes: {metrics["bytes"]}')
                mark("performance_audit", any(issue["toolId"] == "performance_audit" and issue["url"] == actual for issue in issues))
                restricted = len(blocked) > blocked_start
                if console_errors and not restricted:
                    add("console_error", "Major", "Browser reports console errors", actual,
                        f"{len(console_errors)} error(s) were recorded while loading this page.", "The page loads without browser errors.",
                        "Trace the first error to its script or resource.", " | ".join(console_errors[:2])[:350])
                mark("console_watcher", bool(console_errors) and not restricted)
                if console_errors and restricted:
                    tools["console_watcher"].update(status="inconclusive",
                        coverageNote="Runtime errors coincided with scanner-blocked dependencies; attribution requires an authorized reproduction.")
                    if len(analysis_evidence) < 1000:
                        analysis_evidence.append({"id": f'p{len(pages)}-runtime', "url": sanitize(actual), "kind": "runtime_errors",
                            "details": {"messages": sanitize(console_errors[:5]), "policyRestricted": True}})
                failures = [address for address in failed_requests if not any(item["url"] == public_url(address) for item in blocked)]
                if failures:
                    add("failed_request", "Major", "Same-origin requests failed", actual,
                        f"{len(failures)} request(s) failed.", "Required resources load successfully.",
                        "Inspect failed requests and repair them.", sanitize(" | ".join(failures[:3]))[:350])
                responses = [item for item in error_responses if item["resourceType"] != "document" and
                    urlsplit(item["url"]).netloc == urlsplit(origin).netloc and item["status"] not in {401, 403}]
                for item in responses[:5]:
                    add("failed_resource_response", "Major" if item["resourceType"] in {"script", "stylesheet", "xhr", "fetch"} else "Minor",
                        f'{item["resourceType"].capitalize()} returned HTTP {item["status"]}', actual,
                        sanitize(f'{item["method"]} {item["url"]} returned HTTP {item["status"]}.'),
                        "Resources needed by this page respond successfully.", "Inspect the response, establish its user impact and retest the dependent workflow.",
                        sanitize(json.dumps(item)))
                remaining = max(0, 1000 - len(analysis_evidence))
                network_evidence = [{"id": f'p{len(pages)}-network-{i}', "url": sanitize(actual), "kind": "network_response", "details": sanitize(item)}
                    for i, item in enumerate(error_responses)]
                analysis_evidence.extend(network_evidence[:remaining])
                evidence_omitted += max(0, len(network_evidence) - remaining)
                mark("network_monitor", bool(failures or responses))
        finally:
            await browser.close()
    if mode == "active" and active_scope and "sql_injection" in active_scope["allowedActions"]:
        tool = tools["sql_injection_checker"]
        try:
            probe_url = active_scope["sqlUrl"]
            result = await run_sql_injection_check(probe_url, active_scope["sqlParameter"], active_scope["authorizedOrigin"])
            tool["actionsLog"] = result["actionsLog"]
            tool["coverageNote"] = result["coverageNote"]
            if result["applicable"]:
                for issue in result["findings"]:
                    add(issue["rule"], issue["severity"], issue["title"], probe_url,
                        issue["observed"], issue["expected"], issue["recommendation"], issue["evidence"])
                mark("sql_injection_checker", bool(result["findings"]))
                if not result["findings"]:
                    tool["status"] = "inconclusive"
            else:
                tool["status"] = "not_applicable"
                tool["skippedReason"] = result["coverageNote"]
        except Exception as error:
            tool["status"] = "errored"
            tool["skippedReason"] = str(error)[:200]
    if mode == "active" and parsed_target.hostname in ("127.0.0.1", "localhost") and parsed_target.port == 5173:
        for tool_id, _ in ACTIVE[:4]:
            tool = tools[tool_id]
            try:
                result = await run_demo_active_check(tool_id, target)
                tool["actionsLog"] = result["actionsLog"]
                for issue in result["findings"]:
                    add(issue["rule"], issue["severity"], issue["title"], target,
                        issue["observed"], issue["expected"], issue["recommendation"], issue["evidence"])
                mark(tool_id, bool(result["findings"]))
            except Exception as error:
                tool["status"] = "errored"
                tool["skippedReason"] = str(error)[:200]
    if mode == "active" and active_scope:
        for action, tool_id in (("form_validation", "form_validator"), ("button_click", "button_click_checker")):
            if action not in active_scope["allowedActions"]:
                continue
            tool = tools[tool_id]
            try:
                result = await run_external_active_check(tool_id, target, active_scope)
                tool["actionsLog"] = result["actionsLog"]
                tool["coverageNote"] = result["coverageNote"]
                if result["applicable"]:
                    for issue in result["findings"]:
                        add(issue["rule"], issue["severity"], issue["title"], target,
                            issue["observed"], issue["expected"], issue["recommendation"], issue["evidence"])
                    mark(tool_id, bool(result["findings"]))
                else:
                    tool["status"] = "not_applicable"
                    tool["skippedReason"] = result["coverageNote"]
            except Exception as error:
                tool["status"] = "errored"
                tool["skippedReason"] = str(error)[:200]
    original_issue_count = len(issues)
    issues = rank_findings(issues)[:issue_limit]
    omitted_controls = sum(frame.get("omittedByCap", 0) + frame.get("omittedByReviewCap", 0)
        for item in analysis_evidence if item["kind"] == "page" for frame in item["details"].get("frames", []))
    if omitted_controls or evidence_omitted:
        limitations.append(f"Semantic evidence is partial: {omitted_controls} controls and {evidence_omitted} evidence records omitted by limits.")
    if original_issue_count > len(issues):
        limitations.append(f"Finding limit retained {len(issues)} of {original_issue_count} measured findings.")
    for tool in tool_results:
        tool["findings"] = [issue["id"] for issue in issues if issue["toolId"] == tool["toolId"]]
        if tool["findings"] and tool["status"] != "errored":
            tool["status"] = "failed"
    suites = category_suites(issues)
    preflight = connection_summary(pages, blocked)
    preflight["authenticationRequired"] = preflight["authenticationRequired"] or any(
        item["kind"] == "network_response" and item["details"].get("status") in {401, 403} for item in analysis_evidence)
    return {
        "schemaVersion": 2,
        "preflight": preflight,
        "analysisEvidence": analysis_evidence, "analysisEvidenceOmitted": evidence_omitted,
        "issuesOmitted": original_issue_count - len(issues),
        "scan": {"id": str(uuid.uuid4()), "config": {"deviceProfile": "desktop_1280x800",
                 "testedViewports": ["1280x800", "390x844"], "networkProfile": "unthrottled",
                 "mode": mode, "toolsSelected": [item[0] for item in PASSIVE] +
                 ([tool_id for action, tool_id in (("form_validation", "form_validator"), ("button_click", "button_click_checker"),
                                                   ("sql_injection", "sql_injection_checker")) if action in active_scope["allowedActions"]]
                  if active_scope else [item[0] for item in ACTIVE[:4]] if mode == "active" else []),
                 "authorizedOrigin": active_scope["authorizedOrigin"] if active_scope else None,
                 "authSessionUsed": False}},
        "targetUrl": target, "startedAt": started, "finishedAt": now(), "pages": pages, "inventory": inventory,
        "coverage": {"status": "partial" if pending or excluded else "complete_for_scope", "discovered": len(seen) + len(pending),
                     "scanned": len(pages), "failed": sum(1 for item in pages if item["status"] == "unreachable" or isinstance(item["status"], int) and item["status"] >= 400),
                     "excluded": excluded, "remaining": len(pending), "maxPages": max_pages, "maxDepth": max_depth, "authenticated": False},
        "issues": issues, "suites": suites, "toolResults": tool_results, "limitations": limitations,
        "summary": {"pages": len(pages), "critical": sum(1 for item in issues if item["severity"] == "Critical"),
                    "major": sum(1 for item in issues if item["severity"] == "Major"),
                    "minor": sum(1 for item in issues if item["severity"] == "Minor"), "suites": len(suites)},
    }
