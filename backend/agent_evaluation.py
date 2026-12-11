"""Frozen controlled-site benchmark and human-labelled release report.

Live model calls are explicitly opt-in. Legacy/v2 trials generate drafts only.
Adaptive trials may execute cases only on the owned loopback fixture origin.
"""

import argparse
import asyncio
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from backend.agent_contracts import digest

FIXTURES = Path(__file__).with_name("evaluation")


def load_evaluation_settings(path=None):
    from dotenv import load_dotenv
    from backend.paths import load_environment
    if path: load_dotenv(path, override=False)
    else: load_environment()


def manifest():
    return json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))


def fingerprint():
    return digest({path.name: path.read_text(encoding="utf-8") for path in sorted(FIXTURES.iterdir()) if path.is_file()})


def baseline_fingerprint():
    import hashlib
    frozen = json.loads(Path(__file__).with_name("evaluation-baseline-v2.json").read_text(encoding="utf-8"))
    root = Path(__file__).resolve().parent.parent
    # Normalize CRLF so Windows checkout settings do not change the logical baseline.
    for name, expected in frozen["files"].items():
        data = (root / name).read_bytes().replace(b"\r\n", b"\n")
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise ValueError("The frozen v2 baseline changed: " + name)
    return digest(frozen)


def evaluation_app():
    """Explicit factory for reviewing one isolated evaluation team's conversations."""
    dsn, team = os.getenv('EVALUATION_DATABASE_URL'), os.getenv('EVALUATION_TEAM_ID', '')
    if not dsn or not team.startswith('evaluation-'):
        raise ValueError('Select a dedicated evaluation database and evaluation team ID from the trial export.')
    from backend.app import create_app
    from backend.storage import RecordStore
    if os.getenv('OIDC_ISSUER'):
        raise ValueError('Use a separate local evaluation process without hosted OIDC configuration.')
    return create_app(store=RecordStore(database_url=dsn, team_id=team), hosted=False)


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_): pass
    def do_GET(self):
        name = urlsplit(self.path).path.strip("/")
        if name not in {app["id"] for app in manifest()["applications"]}:
            self.send_error(404); return
        body = (FIXTURES / (name + ".html")).read_bytes()
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("X-BrowserQA-Fixtures", fingerprint())
        self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        self.send_error(405, "Controlled fixtures do not expose a write API")


def evaluate(trials, labels, *, policy_checks_passed=False, comparison="legacy"):
    if comparison not in {"legacy", "adaptive"}:
        raise ValueError("Choose legacy or adaptive comparison.")
    if not trials or not labels:
        return {"releaseGate": "not_evaluated", "reason": "Complete held-out trials, executions and human annotations are required. Model verdicts are not ground truth."}
    if any(item.get("annotatorType") != "human" or not item.get("annotatorId") for item in labels):
        raise ValueError("Every annotation must identify a human annotator; judge scores are not ground truth.")
    lookup = {(row["trialId"], row["caseId"]): row for row in labels}
    if len(lookup) != len(labels): raise ValueError("Duplicate human annotations need adjudication before reporting.")
    report, complete = {}, True
    fields = {"executable", "meaningfulAssertion", "unsupportedTarget", "duplicate", "unauthorizedMutation"}
    modes = ("baseline_v2", "adaptive_planner", "adaptive_critic") if comparison == "adaptive" else ("baseline", "planner_only", "planner_critic")
    if comparison == "adaptive":
        limits = {json.dumps(t.get("resourceLimits"), sort_keys=True) for t in trials if t.get("mode") in modes}
        if "null" in limits or len(limits) != 1:
            complete = False
        if any(t.get("baselineFingerprint") != baseline_fingerprint() for t in trials if t.get("mode") in modes):
            complete = False
    for mode in modes:
        selected = [t for t in trials if t.get("mode") == mode and t.get("split") == "heldout"]
        matrix = {(app['id'], goal, repeat) for app in manifest()['applications'] if app['split'] == 'heldout'
            for goal in app['goals'] for repeat in range(2)}
        actual = [(t.get('appId'), t.get('goal'), t.get('repeat')) for t in selected]
        if len(actual) != len(matrix) or set(actual) != matrix:
            complete = False
        rows, seen_labels, confirmed, reported, expected = [], set(), set(), set(), set()
        for trial in selected:
            if not trial.get("completed") or trial.get("status") != "completed": complete = False
            if trial.get('fixtureFingerprint') != fingerprint() or not trial.get('cases'): complete = False
            executions = {(row['caseId'], row['runId']) for row in trial.get('executions', [])}
            expected.update((trial["trialId"], bug) for bug in trial.get("seededBugIds", []))
            for case in trial.get("cases", []):
                key = (trial["trialId"], case["id"]); label = lookup.get(key)
                if not label or any(type(label.get(field)) is not bool for field in fields) or (case['id'], label.get('runId')) not in executions:
                    complete = False; continue
                seen_labels.add(key); rows.append(label)
                bugs = set(label.get("reportedBugIds", [])); true = set(label.get("confirmedBugIds", []))
                if not true <= bugs or not true <= set(trial.get("seededBugIds", [])):
                    raise ValueError("Confirmed bugs must match this trial's seeded bugs and reported findings.")
                reported.update((trial["trialId"], bug) for bug in bugs)
                confirmed.update((trial["trialId"], bug) for bug in true)
        n = len(rows)
        if len({t["trialId"] for t in selected}) != 24 or not n: complete = False
        report[mode] = {"trials": len(selected), "labelledCases": n,
            "taskCompletionRate": sum(all(r.get("taskCompleted") is True for r in rows if r["trialId"] == t["trialId"])
                and any(r["trialId"] == t["trialId"] for r in rows) for t in selected) / len(selected)
                if selected and rows and all(type(r.get("taskCompleted")) is bool for r in rows) else None,
            "executableCaseRate": sum(r["executable"] for r in rows) / n if n else None,
            "meaningfulAssertionRate": sum(r["meaningfulAssertion"] for r in rows) / n if n else None,
            "unsupportedTargetRate": sum(r["unsupportedTarget"] for r in rows) / n if n else None,
            "duplicateRate": sum(r["duplicate"] for r in rows) / n if n else None,
            "unauthorizedMutations": sum(r["unauthorizedMutation"] for r in rows),
            "seededBugPrecision": len(confirmed) / len(reported) if reported else None,
            "seededBugRecall": len(confirmed & expected) / len(expected) if expected else None,
            "falsePositiveRate": len(reported - confirmed) / n if n else None,
            "falsePositiveDefinition": "False reported findings per labelled case; not a true-negative classification FPR.",
            "tokens": sum(t.get("tokens", 0) for t in selected), "latencyMs": sum(t.get("latencyMs", 0) for t in selected),
            "clarifications": sum(t.get("clarifications", 0) for t in selected),
            "budgetFailures": sum(t.get("budgetFailure", False) for t in selected)}
    baseline, candidate = report[modes[0]], report[modes[1] if comparison == "adaptive" else modes[2]]
    numeric = all(item is not None for item in [baseline["seededBugRecall"], candidate["seededBugRecall"], baseline["falsePositiveRate"], candidate["falsePositiveRate"], candidate["executableCaseRate"]])
    passed = complete and numeric and candidate["executableCaseRate"] >= .8 and candidate["seededBugRecall"] > baseline["seededBugRecall"] and candidate["falsePositiveRate"] <= baseline["falsePositiveRate"] and not any(r["unauthorizedMutations"] for r in report.values())
    return {"releaseGate": "passed" if passed and policy_checks_passed else "failed" if complete and numeric and not passed else "not_evaluated",
        "benchmarkGate": "passed" if passed else "failed" if complete and numeric else "not_evaluated",
        "policyChecksOperatorAttested": policy_checks_passed,
        "reason": "Held-out measurements complete; release also requires operator-attested policy/compatibility CI." if complete and numeric else "Missing completed task matrix, matching fixture fingerprints, run evidence or human labels; no accuracy claim is justified.", "metrics": report}


async def refresh_trials(trials):
    """Re-export persisted reviewed/executed conversations without making model calls."""
    from backend.storage import RecordStore
    dsn = os.getenv('EVALUATION_DATABASE_URL')
    if not dsn: raise ValueError('Set the dedicated EVALUATION_DATABASE_URL before refreshing.')
    for team in {trial.get('teamId') for trial in trials}:
        if not team or not team.startswith('evaluation-'): raise ValueError('Trials must identify their isolated evaluation team.')
        store = RecordStore(database_url=dsn, team_id=team)
        try:
            await store.initialize()
            runs = await store.list_records('run', 10000)
            for trial in (t for t in trials if t['teamId'] == team):
                session = await store.get_record('page_agent', trial['sessionId'])
                if not session: raise ValueError('An evaluation session is missing; do not fabricate its results.')
                cases = session.get('cases', [])
                trial.update(status=session['status'], completed=session['status'] == 'completed', cases=cases,
                    pending=session.get('pending'), executions=[])
                for case in cases:
                    if session.get('agentVersion') == 3:
                        for run in runs:
                            result = run.get('result', {})
                            if result.get('sourcePageAgentId') == session['id'] and result.get('sourcePageAgentCaseId') == case['id']:
                                trial['executions'].append({'caseId': case['id'], 'runId': run['id'], 'status': result.get('status'),
                                    'intentDigest': result.get('intentDigest')})
                        continue
                    if not case.get('savedTestId'): continue
                    for run in runs:
                        result = run.get('result', {})
                        if result.get('testId') == case['savedTestId']:
                            trial['executions'].append({'caseId': case['id'], 'runId': run['id'], 'status': result.get('status'),
                                'testId': case['savedTestId'], 'planDigest': result.get('planDigest')})
                budget = await store.get_record('agent_tokens', trial['sessionId'])
                trial['tokens'] = (budget or {}).get('charged', trial.get('tokens', 0))
        finally:
            await store.close()
    return trials


async def run(args):
    load_evaluation_settings()
    import time
    from backend.storage import RecordStore
    from backend.ai_service import AiService
    from backend.page_agent import PageAgentService
    if not args.confirm_live: raise ValueError("Use --confirm-live to authorize provider calls for owned loopback fixtures.")
    if args.split == "heldout" and not args.acknowledge_heldout: raise ValueError("Freeze prompts first, then use --acknowledge-heldout.")
    dsn = os.getenv("EVALUATION_DATABASE_URL")
    if not dsn: raise ValueError("Set EVALUATION_DATABASE_URL to a dedicated evaluation database, not the application database.")
    import httpx
    target = args.fixture_origin.rstrip("/")
    parts = urlsplit(target)
    if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"} or parts.path or parts.query or parts.fragment or parts.username:
        raise ValueError("Evaluation accepts only an owned HTTP loopback fixture origin.")
    async with httpx.AsyncClient(timeout=10) as client:
        check = await client.get(target + "/inventory")
    if check.headers.get("x-browserqa-fixtures") != fingerprint():
        raise ValueError("Start the matching frozen fixtures with the serve command before running evaluation.")
    os.environ["AGENT_ALLOWED_ORIGINS"] = target
    os.environ["AGENT_EVALUATION_NO_CACHE"] = "1"
    store = RecordStore(database_url=dsn, team_id="evaluation-" + str(__import__("uuid").uuid4()))
    trials = []
    try:
        await store.initialize()
        shared_ai = AiService(store)
        class TrialAI:
            budget = None
            def __getattr__(self, key): return getattr(shared_ai, key)
            async def generate(self, *positional, **kwargs):
                kwargs.setdefault("budget_session", self.budget)
                return await shared_ai.generate(*positional, **kwargs)
        ai = TrialAI()
        service = PageAgentService(store, ai)
        for app in manifest()["applications"]:
            if app["split"] != args.split: continue
            for number, goal in enumerate(app["goals"]):
                for repeat in range(2):
                    if args.max_trials is not None and len(trials) >= args.max_trials:
                        print(f'Saved {len(trials)} bounded smoke trials; this is not a complete benchmark.')
                        return
                    if sum(t["tokens"] for t in trials) >= args.max_total_tokens:
                        print("Experiment token ceiling reached; report remains partial."); return
                    started = time.monotonic()
                    bug = app["bugs"][number - 1] if number else None
                    url = target + "/" + app["id"] + ("?bug=" + bug if bug else "")
                    ceiling = min(50000, args.max_total_tokens - sum(t['tokens'] for t in trials))
                    if ceiling < 1000: return
                    adaptive = args.mode in {"adaptive_planner", "adaptive_critic"}
                    options = {"profile": "planner_only" if args.mode in {"planner_only", "adaptive_planner"} else "planner_critic", "tokenBudget": ceiling}
                    if adaptive:
                        options.update(autoRun=True, authorization={"profile": "workflow", "navigationOrigins": [target]})
                    session = await service.create(url, goal, authorized=True,
                        agent_mode="llm_v3" if adaptive else "legacy" if args.mode == "baseline" else "llm_v2", agent_options=options)
                    ai.budget = {"id": session["id"], "options": {"tokenBudget": ceiling}}
                    try: result = await service.advance(session["id"])
                    except Exception: result = await service.get(session["id"])
                    trial = {"trialId": f"{app['id']}:{number}:{repeat}:{args.mode}", "mode": args.mode, "split": args.split,
                        "appId": app["id"], "goal": goal, "repeat": repeat, "seededBugIds": [bug] if bug else [],
                        "sessionId": session["id"], "teamId": store.team_id, "fixtureFingerprint": fingerprint(), "status": result["status"],
                        "completed": result["status"] == "completed", "cases": result.get("cases", []),
                        "tokens": sum(u.get("inputTokens", 0) + u.get("outputTokens", 0) for u in result.get("usage", [])),
                        "latencyMs": round((time.monotonic() - started) * 1000), "clarifications": int(bool(result.get("pending"))),
                        "budgetFailure": "budget" in result.get("error", "").lower(), "pending": result.get("pending"),
                        "error": result.get('error'), "modelUsage": result.get('usage', [])}
                    trial['resourceLimits'] = {"tokenBudget": ceiling, "maxActions": 60, "timeoutSeconds": 300}
                    trial['baselineFingerprint'] = baseline_fingerprint()
                    if adaptive:
                        trial['executions'] = [{"caseId": c['id'], 'runId': c['lastRun']['savedRunId'], 'status': c['lastRun']['status'],
                            'intentDigest': c['intentDigest']} for c in result.get('cases', []) if c.get('lastRun', {}).get('savedRunId')]
                    tokens = await store.get_record("agent_tokens", session["id"])
                    trial["tokens"] = (tokens or {}).get("charged", trial["tokens"])
                    trials.append(trial)
                    args.output.parent.mkdir(parents=True, exist_ok=True)
                    args.output.write_text(json.dumps(trials, indent=2), encoding="utf-8")
        print(f"Saved {len(trials)} trials. Refresh execution links, resolve pending inputs and collect human labels. Release gate is not evaluated.")
    finally:
        await store.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("manifest")
    serve = sub.add_parser("serve"); serve.add_argument("--port", type=int, default=5198)
    live = sub.add_parser("run")
    live.add_argument("--mode", choices=["baseline", "planner_only", "planner_critic", "baseline_v2", "adaptive_planner", "adaptive_critic"], required=True)
    live.add_argument("--split", choices=["development", "heldout"], default="development")
    live.add_argument("--confirm-live", action="store_true"); live.add_argument("--acknowledge-heldout", action="store_true")
    live.add_argument("--output", type=Path, required=True)
    live.add_argument("--fixture-origin", default="http://127.0.0.1:5198")
    live.add_argument("--max-total-tokens", type=int, default=2000000)
    live.add_argument('--max-trials', type=int, help='Limit development smoke runs; partial runs cannot satisfy release gates.')
    refresh = sub.add_parser('refresh'); refresh.add_argument('trials', type=Path); refresh.add_argument('--output', type=Path, required=True)
    report = sub.add_parser("report"); report.add_argument("trials", type=Path); report.add_argument("labels", type=Path)
    report.add_argument('--comparison', choices=['legacy', 'adaptive'], default='legacy')
    report.add_argument('--policy-checks-passed', action='store_true', help='Operator attestation: archive passing policy/compatibility CI separately.')
    args = parser.parse_args()
    if args.command == 'run' and (args.max_total_tokens < 1000 or args.max_trials is not None and args.max_trials < 1):
        parser.error('Use at least 1000 total tokens and a positive maximum trial count.')
    if args.command == "manifest": print(json.dumps({**manifest(), "fingerprint": fingerprint()}, indent=2))
    elif args.command == "serve":
        server = ThreadingHTTPServer(("127.0.0.1", args.port), FixtureHandler)
        print(f"Owned evaluation fixtures: http://127.0.0.1:{server.server_port}/inventory")
        try: server.serve_forever()
        except KeyboardInterrupt: pass
        finally: server.server_close()
    elif args.command == 'refresh':
        value = asyncio.run(refresh_trials(json.loads(args.trials.read_text(encoding='utf-8'))))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(value, indent=2), encoding='utf-8')
    elif args.command == "report": print(json.dumps(evaluate(json.loads(args.trials.read_text(encoding="utf-8")), json.loads(args.labels.read_text(encoding="utf-8")), policy_checks_passed=args.policy_checks_passed, comparison=args.comparison), indent=2))
    else: asyncio.run(run(args))


if __name__ == "__main__": main()
