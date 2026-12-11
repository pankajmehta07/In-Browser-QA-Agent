import re
import httpx
from backend.browser_runtime import reuse_browser

from backend.instructions import RECHECKS
from backend.instructions import validate_steps
from backend.ai_parser import infer_steps
from backend.site_analysis import analyze_site
from backend.execution import execute_scenario, execute_suite


def deterministic_conclusion(report):
    issues = report.get("issues", [])
    page_count = len(report.get("pages", []))
    return {
        "source": "checks",
        "overview": f"{len(issues)} finding(s) were observed across {page_count} pages. Review the highest-severity findings first.",
        "priorities": [{"findingId": issue["id"], "impact": issue["title"],
                        "likelyCause": issue.get("rootCause", {}).get("assessment") or "Inspect the cited evidence.",
                        "solution": issue.get("recommendation", "")} for issue in issues[:5]],
        "limitations": report.get("limitations", []),
    }


def recheck_candidates(report):
    seen = set()
    for issue in report.get("issues", []):
        rule, url, location = issue.get("rule"), issue.get("url"), issue.get("location")
        if not rule or not url or not location or (rule not in RECHECKS and not re.fullmatch(r"axe:[a-z0-9-]+", rule)):
            yield None, {"findingId": issue.get("id"), "reason": "This finding needs a site-specific test."}
            continue
        key = (url, rule)
        if key in seen:
            continue
        seen.add(key)
        instruction = f"Check that finding {rule} on {location} is resolved."
        steps = [{"action": "check_finding", "rule": rule, "location": location}]
        yield {
            "name": f'Recheck {issue["title"]} on {location}'[:160], "instruction": instruction,
            "targetUrl": url, "category": issue.get("categoryLabel") or issue.get("category") or "Regression",
            "generationStatus": "ready", "requirementId": issue.get("fingerprint") or issue["id"],
            "sourceScanId": report["scan"]["id"], "findingIds": [issue["id"]],
            "variant": "original", "reruns": 1,
            "plan": {"version": 1, "steps": steps, "instruction": instruction, "variables": [],
                     "prerequisites": [], "status": "ready"},
        }, None


def render_steps(steps):
    phrases = {
        "click": lambda step: f'Click {step["target"]}.',
        "goto": lambda step: f'Go to {step["target"]}.',
        "type": lambda step: f'Type {step["value"]} into {step["target"]}.',
        "check_visible": lambda step: f'Check that {step["target"]} is visible.',
    }
    return "\n".join(phrases.get(step["action"], lambda step: f'{step["action"]}: {step.get("target", step.get("value", ""))}.')(step) for step in steps)


@reuse_browser
async def dispatch_job(kind, input_data, store, *, analyzer=analyze_site,
                       scenario_executor=execute_scenario, suite_executor=execute_suite,
                       workflow_builder=None, ai_service=None, page_agent_service=None):
    if kind == "page_agent":
        if page_agent_service is None:
            raise ValueError("Page Agent is unavailable.")
        return await page_agent_service.advance(input_data["sessionId"])
    if kind == "run":
        if input_data.get("draftRunId"):
            from backend.draft_execution import execute_draft
            return await execute_draft(input_data["draftRunId"], store)
        return await scenario_executor(input_data, store)
    if kind == "suite":
        return await suite_executor(input_data, store)
    if kind == "workflow":
        goal = str(input_data.get("goal") or "").strip()
        target_url = input_data.get("targetUrl")
        if not goal or not target_url:
            raise ValueError("A workflow description and target URL are required.")
        parsed = await (workflow_builder or (lambda goal, url: infer_steps({"instruction": goal, "targetUrl": url})))(goal, target_url)
        steps = validate_steps(parsed["steps"])
        instruction = render_steps(steps)
        has_assertion = any(step["action"].startswith("check_") for step in steps)
        prerequisites = [] if has_assertion else ["Add an assertion describing the expected outcome."]
        plan = {"version": 1, "name": goal[:100], "category": "Workflow", "steps": steps,
                "instruction": instruction, "variables": [], "prerequisites": prerequisites,
                "status": "ready" if not prerequisites else "needs_input"}
        saved = await store.save_test({"name": plan["name"], "instruction": instruction,
                                       "plan": plan, "targetUrl": target_url, "category": "Workflow",
                                       "generationStatus": plan["status"], "variant": "original", "reruns": 1})
        return {"workflows": [plan], "metadata": parsed.get("metadata", {}), "tests": [saved]}
    if kind == "summary":
        report = await store.get_record("scan", input_data["scanId"])
        if not report:
            raise ValueError("Scan not found.")
        report["conclusion"] = await conclude(report, ai_service, input_data)
        await store.put_record("scan", report["scan"]["id"], report)
        return report
    if kind != "scan":
        raise ValueError(f"Python job handler for {kind} is not ready.")
    report = await analyzer(input_data["targetUrl"], mode=input_data.get("mode", "passive"),
                            max_pages=input_data.get("maxPages", 25), max_depth=input_data.get("maxDepth", 3),
                            active_scope=input_data.get("activeScope"))
    report["conclusion"] = await conclude(report, ai_service, input_data)
    report["recheckTestIds"] = []
    report["recheckNotes"] = []
    for candidate, note in recheck_candidates(report):
        if note:
            report["recheckNotes"].append(note)
        else:
            saved = await store.save_test(candidate)
            report["recheckTestIds"].append(saved["id"])
    await store.put_record("scan", report["scan"]["id"], report)
    return report


async def conclude(report, ai_service, input_data):
    if ai_service and input_data.get("generateAi", True):
        try:
            return await ai_service.summarize(report)
        except (ValueError, httpx.HTTPError) as error:
            reason = str(error).lower()
            message = ("AI provider could not be reached or timed out; measured findings remain available." if isinstance(error, httpx.HTTPError) else
                "Configure GROQ_API_KEY and restart the backend to enable AI review; measured findings remain available." if "groq_api_key" in reason else
                "AI budget exhausted; measured findings remain available." if "budget" in reason else
                "AI provider is rate limited; measured findings remain available." if "rate limit" in reason or "quota" in reason else
                "AI context exceeds the provider limit; reduce the scan scope. Measured findings remain available." if "too large" in reason else
                "AI review unavailable or failed evidence validation; measured findings remain available.")
            return {**deterministic_conclusion(report), "aiReviewStatus": "unavailable", "aiReviewReason": message}
    return {**deterministic_conclusion(report), "aiReviewStatus": "disabled"}
