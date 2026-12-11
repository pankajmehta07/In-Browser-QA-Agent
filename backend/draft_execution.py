"""Explicit draft trials, pinned independently of permanent Test Library records."""

import copy
from backend.agent_feedback import feedback_digest
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

from backend.agent_contracts import Draft, digest
from backend.agent_grounding import ASSERTIONS, controls_by_ref, validate_draft, validate_restoration, requires_record_ownership
from backend.agent_state import AgentState


def _authorize_legacy_origin(target_url):
    import os
    parts = urlsplit(target_url)
    demo = parts.hostname in {"localhost", "127.0.0.1"} and parts.port == 5173
    if not demo and f"{parts.scheme}://{parts.netloc}" not in {o.strip() for o in os.getenv("AGENT_ALLOWED_ORIGINS", "").split(",")}:
        raise ValueError("Write execution requires this exact staging origin in AGENT_ALLOWED_ORIGINS.")


class DraftExecutionService:
    def __init__(self, store):
        self.store = store

    async def prepare(self, session_id, case_id, review):
        if not isinstance(review, dict) or review.get("reviewed") is not True:
            raise ValueError("Inspect the draft steps and explicitly choose Run this draft.")
        request_id = review.get("requestId")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
            raise ValueError("A draft execution request identifier is required.")
        async with AgentState(self.store).transaction(session_id) as tx:
            session = await tx.get("page_agent", session_id)
            if not session: raise LookupError("Conversation not found.")
            if session["status"] in {"queued", "running", "waiting_for_provider"}:
                raise ValueError("Stop or finish generation before running a draft.")
            case = next((c for c in session["cases"] if c["id"] == case_id), None)
            if not case: raise LookupError("Draft case not found.")
            if session.get("agentVersion") == 3:
                from backend.agent_v3_contracts import TestIntent, intent_digest
                from backend.agent_v3 import AdaptiveAgent
                intent = TestIntent.model_validate(case["draft"]).model_dump()
                shown = TestIntent.model_validate(review.get("reviewedDraft") or {}).model_dump()
                if intent_digest(intent) != intent_digest(shown):
                    raise ValueError("The draft changed after review.")
                errors = AdaptiveAgent.intent_issues(intent, session)
                if errors:
                    raise ValueError("Resolve execution inputs: " + " ".join(errors))
                snapshot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"draft-v3:{session_id}:{case_id}:{request_id}"))
                plan = {"agentVersion": 3, "targetUrl": session["targetUrl"], "intent": intent,
                    "intentDigest": intent_digest(intent), "authorization": copy.deepcopy(session["authorization"]),
                    "options": copy.deepcopy(session["options"]), "requirements": copy.deepcopy(session["requirements"]),
                    "credentialRef": session.get("credentialRef", ""), "executionMode": "draft",
                    "sourcePageAgentId": session_id, "sourcePageAgentCaseId": case_id}
                plan["digest"] = digest(plan)
                existing = await tx.get("agent_draft_run", snapshot_id)
                if existing and existing["plan"]["digest"] != plan["digest"]:
                    raise ValueError("The reviewed draft changed. Use a new execution request.")
                snapshot = existing or {"id": snapshot_id, "name": intent["name"], "plan": plan,
                    "targetUrl": session["targetUrl"], "useSavedSession": session["useSavedSession"],
                    "sourcePageAgentId": session_id, "sourcePageAgentCaseId": case_id,
                    "createdAt": datetime.now(timezone.utc).isoformat()}
                snapshot.setdefault('feedbackDigest', feedback_digest(case))
                await tx.put("agent_draft_run", snapshot_id, snapshot)
                return snapshot
            if session.get("agentVersion") != 2:
                return await self._prepare_legacy(tx, session, case, review, request_id)
            raw = Draft.model_validate(case["draft"]).model_dump()
            shown = Draft.model_validate(review.get("reviewedDraft") or {}).model_dump()
            if digest(raw) != digest(shown): raise ValueError("The draft changed after review. Reopen Run draft to inspect the current steps.")
            errors = validate_draft(raw, session["graph"], session["requirements"], allow_hypothesis=True)
            if raw.get("credentialRef") and raw["credentialRef"] != session.get("credentialRef"):
                errors.append("Use this conversation's encrypted credential reference.")
            bindings = {item["name"] for item in raw["testData"]} | {"fixture_name"}
            if raw.get("credentialRef"):
                bindings |= {"login_username", "login_password", "login_invalid_username", "login_invalid_password"}
            steps = [step for phase in ("setupSteps", "steps", "assertions", "cleanupSteps") for step in raw[phase]]
            missing = {name for step in steps for name in re.findall(r"\{\{([A-Za-z]\w*)\}\}", step["value"]) if name not in bindings}
            if missing: errors.append("Supply test-data bindings: " + ", ".join(sorted(missing)))
            if errors: raise ValueError("Resolve execution inputs: " + " ".join(errors))
            validate_restoration(raw, session["graph"])
            refs = controls_by_ref(session["graph"])
            if any(requires_record_ownership(s, refs[(s["stateId"], s["controlRef"])], session['targetUrl']) and not s.get("recordBinding")
                   for s in steps if s["action"] not in ASSERTIONS | {"hover"}):
                raise ValueError("Existing-record mutation is blocked. Use an independently created fixture.")
            allow_writes = review.get("allowWrites") is True
            target_origin = f"{urlsplit(session['targetUrl']).scheme}://{urlsplit(session['targetUrl']).netloc}"
            if allow_writes:
                import os
                if target_origin not in {o.strip() for o in os.getenv("AGENT_ALLOWED_ORIGINS", "").split(",")}:
                    raise ValueError("Write execution requires this exact staging origin in AGENT_ALLOWED_ORIGINS.")
            snapshot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"draft:{session_id}:{case_id}:{request_id}"))
            plan = {"agentVersion": 2, "executionMode": "draft", "executionReviewed": True,
                "draftRunId": snapshot_id, "sourcePageAgentId": session_id, "sourcePageAgentCaseId": case_id,
                "targetUrl": session["targetUrl"], "case": raw, "graph": copy.deepcopy(session["graph"]),
                "requirements": copy.deepcopy(session["requirements"]), "allowWrites": allow_writes,
                "readPostPaths": session["options"]["readPostPaths"]}
            plan["digest"] = digest(plan)
            existing = await tx.get("agent_draft_run", snapshot_id)
            if existing:
                if existing["plan"]["digest"] != plan["digest"]: raise ValueError("The reviewed draft changed. Use a new execution request.")
                return existing
            snapshot = {"id": snapshot_id, "name": raw["name"], "targetUrl": session["targetUrl"],
                'feedbackDigest': feedback_digest(case),
                "useSavedSession": session["useSavedSession"], "sourcePageAgentId": session_id,
                "sourcePageAgentCaseId": case_id, "createdAt": datetime.now(timezone.utc).isoformat(), "plan": plan}
            await tx.put("agent_draft_run", snapshot_id, snapshot)
            return snapshot

    async def _prepare_legacy(self, tx, session, case, review, request_id):
        from backend.page_agent import _validate_case, _saved_case_data
        from backend.login_design import login_targets
        shown = review.get("reviewedDraft")
        fields = ("name", "expected", "category", "setupSteps", "steps", "cleanupSteps", "featureId")
        if not isinstance(shown, dict) or digest({k: case.get(k) for k in fields}) != digest({k: shown.get(k) for k in fields}):
            raise ValueError("The draft changed after review. Reopen Run draft to inspect the current steps.")
        checked = _validate_case(case, session.get("controls", []), session.get("states", []), login_targets(session))
        if checked["status"] != "ready":
            raise ValueError("Resolve execution inputs: " + " ".join(checked["reasons"]))
        all_steps = [s for key in ("setupSteps", "steps", "cleanupSteps") for s in checked[key]]
        interaction = any(not s["action"].startswith("check_") and s["action"] not in {"wait_for", "hover"} for s in all_steps)
        if interaction and review.get("allowWrites") is not True:
            raise ValueError("Authorize the reviewed browser interactions before running this legacy draft.")
        if review.get("allowWrites") is True:
            _authorize_legacy_origin(session["targetUrl"])
        snapshot_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"draft:{session['id']}:{case['id']}:{request_id}"))
        test = {**_saved_case_data(session, {**case, **checked}), "id": None, "revision": None, "reruns": 1,
            "sourcePageAgentCaseId": case["id"], "draftRunId": snapshot_id}
        plan = {"agentVersion": 1, "executionMode": "draft", "executionReviewed": True, "test": test,
            "sourcePageAgentId": session["id"], "sourcePageAgentCaseId": case["id"], "allowWrites": review.get("allowWrites") is True}
        plan["digest"] = digest(plan)
        existing = await tx.get("agent_draft_run", snapshot_id)
        if existing:
            if existing["plan"]["digest"] != plan["digest"]: raise ValueError("The reviewed draft changed. Use a new execution request.")
            return existing
        snapshot = {"id": snapshot_id, "name": checked["name"], "sourcePageAgentId": session["id"],
            'feedbackDigest': feedback_digest(case),
            "sourcePageAgentCaseId": case["id"], "createdAt": datetime.now(timezone.utc).isoformat(), "plan": copy.deepcopy(plan)}
        await tx.put("agent_draft_run", snapshot_id, snapshot)
        return snapshot

    async def link_job(self, snapshot, job):
        identity = snapshot["sourcePageAgentId"]
        async with AgentState(self.store).transaction(identity) as tx:
            key = identity + ":" + snapshot["sourcePageAgentCaseId"]
            old = await tx.get("agent_draft_status", key)
            if not old or old["createdAt"] <= snapshot["createdAt"]:
                await tx.put("agent_draft_status", key, {"id": job["id"], "draftRunId": snapshot["id"], "createdAt": snapshot["createdAt"],
                    **({'feedbackDigest': snapshot['feedbackDigest']} if snapshot.get('feedbackDigest') else {})})


async def execute_draft(snapshot_id, store):
    from backend.agent_runner import execute_grounded
    snapshot = await store.get_record("agent_draft_run", snapshot_id)
    if not snapshot: raise ValueError("Draft execution snapshot is unavailable.")
    if snapshot["plan"].get("agentVersion") == 3:
        from backend.agent_v3 import execute_adaptive
        if not await store.get_record("page_agent", snapshot["sourcePageAgentId"]):
            raise ValueError("The source conversation was deleted. Draft execution stopped.")
        return await execute_adaptive(snapshot, {"executionId": snapshot_id}, store)
    if snapshot["plan"].get("agentVersion") == 1:
        from backend.execution import execute_scenario
        from backend.browser_runner import run_structured_test
        plan = snapshot["plan"]
        if not plan.get("executionReviewed") or digest({k: v for k, v in plan.items() if k != "digest"}) != plan.get("digest"):
            raise ValueError("The reviewed draft snapshot is invalid.")
        if not await store.get_record("page_agent", snapshot["sourcePageAgentId"]):
            raise ValueError("The source conversation was deleted. Draft execution stopped.")
        if plan.get("allowWrites"): _authorize_legacy_origin(plan["test"]["targetUrl"])
        return await execute_scenario({}, store, reviewed_test=copy.deepcopy(plan["test"]), runner=run_structured_test)
    return await execute_grounded(snapshot, {"reruns": 1}, store)
