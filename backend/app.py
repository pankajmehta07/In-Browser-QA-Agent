import asyncio
import json
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from backend.paths import ROOT, load_environment, artifact_paths
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from backend.storage import RecordStore
from backend.browser_runner import normalize_target_url
from backend.instructions import parse_instruction, validate_steps
from backend.ai_parser import parse_with_fallback
from backend.jobs import JobService
from backend.job_dispatch import dispatch_job
from backend.authorization import can_access, create_oidc_client, resolve_member
from backend.schedules import ScheduleService
from backend.site_analysis import analyze_site
from backend.execution import execute_scenario, execute_suite, explain_failure
from backend.active_scope import validate_external_active_scope
from backend.ai_service import AiService
from backend.page_agent import PageAgentService
from backend.workbook_import import parse_workbook


load_environment(ROOT)
LOCAL_ORIGIN = re.compile(r"^http://(?:127\.0\.0\.1|localhost):\d+$")
DEMO_URL = "http://127.0.0.1:5173/"


def create_app(*, upstream_url=None, transport=None, start_worker=None, store=None, hosted=None, jobs=None, ai_service=None, page_agent_service=None):
    if hosted is None:
        hosted = bool(os.getenv("OIDC_ISSUER"))
    store = store or RecordStore()
    ai_service = ai_service or AiService(store)
    page_agent_service = page_agent_service or PageAgentService(store, ai_service)
    jobs = jobs or JobService(store, lambda kind, input_data: dispatch_job(kind, input_data, store,
                                                                          ai_service=ai_service, page_agent_service=page_agent_service))
    schedules = ScheduleService(store, jobs)
    if hosted:
        required = ("APP_ORIGIN", "API_BASE_URL", "OIDC_ISSUER", "OIDC_CLIENT_ID",
                    "OIDC_CLIENT_SECRET", "OIDC_SESSION_SECRET", "OIDC_OWNER_EMAIL", "ENCRYPTION_KEY")
        missing = [key for key in required if not os.getenv(key)]
        if missing:
            raise RuntimeError("Hosted mode requires: " + ", ".join(missing))
        identity_client = create_oidc_client(os.environ["OIDC_ISSUER"], os.environ["OIDC_CLIENT_ID"],
                                             os.environ["OIDC_CLIENT_SECRET"])
    else:
        identity_client = None

    @asynccontextmanager
    async def lifespan(app):
        job_task = None
        execution_task = None
        maintenance_task = None
        generation_task = None
        schedule_task = None
        stopping = asyncio.Event()
        await store.initialize()
        if isinstance(store, RecordStore):
            try:
                await store.acquire_runtime()
                await store.recover_interrupted_jobs()
            except BaseException:
                await store.close()
                raise
        if isinstance(ai_service, AiService):
            await ai_service.open()
        async def process_schedules():
            while True:
                await schedules.tick()
                await asyncio.sleep(60)

        async def maintain_caches():
            while not stopping.is_set():
                try:
                    await store.prune_caches()
                except Exception as error:
                    import logging
                    logging.getLogger(__name__).warning('Cache maintenance deferred (%s)', type(error).__name__)
                try:
                    await asyncio.wait_for(stopping.wait(), timeout=60)
                except TimeoutError:
                    pass

        if isinstance(store, RecordStore):
            job_task = asyncio.create_task(jobs.serve(stopping, kinds=JobService.EXECUTION_KINDS))
            execution_task = asyncio.create_task(jobs.serve(stopping, kinds=JobService.EXECUTION_KINDS, resume_agents=False))
            generation_task = asyncio.create_task(jobs.serve(stopping, kinds=JobService.GENERATION_KINDS, resume_agents=False))
            schedule_task = asyncio.create_task(process_schedules())
            maintenance_task = asyncio.create_task(maintain_caches())
        try:
            yield
        finally:
            stopping.set()
            if hasattr(page_agent_service, "shutdown"):
                await page_agent_service.shutdown()
            for task in (job_task, execution_task, generation_task, schedule_task, maintenance_task):
                if task:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
            if isinstance(ai_service, AiService):
                await ai_service.close()
            if isinstance(store, RecordStore):
                await store.close()

    app = FastAPI(
        title="BrowserQA API", lifespan=lifespan,
        docs_url=None if hosted else "/docs", redoc_url=None,
        openapi_url=None if hosted else "/openapi.json",
    )

    @app.exception_handler(json.JSONDecodeError)
    async def invalid_json(_request: Request, _error: json.JSONDecodeError):
        return JSONResponse({"status": "failed", "code": "INVALID_JSON",
                             "errorMessage": "Request body must contain valid JSON."}, status_code=400)

    @app.exception_handler(404)
    async def missing_route(request: Request, _error):
        return JSONResponse({"status": "failed", "code": "ENDPOINT_NOT_FOUND",
                             "errorMessage": "API endpoint not found",
                             "details": {"method": request.method, "path": request.url.path}}, status_code=404)

    @app.middleware("http")
    async def check_origin(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and not (origin == os.getenv("APP_ORIGIN") if hosted else LOCAL_ORIGIN.fullmatch(origin)):
            return JSONResponse(
                {"status": "failed", "code": "ORIGIN_NOT_ALLOWED", "errorMessage": "This API is available only to a local dashboard."},
                status_code=403,
            )
        if origin and request.method == "OPTIONS" and request.headers.get("access-control-request-method"):
            response = Response(status_code=200)
            response.headers["access-control-allow-methods"] = "GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS"
            response.headers["access-control-allow-headers"] = request.headers.get("access-control-request-headers", "content-type")
        else:
            response = await call_next(request)
        if origin:
            response.headers["access-control-allow-origin"] = origin
            response.headers["access-control-allow-credentials"] = "true"
            response.headers["vary"] = "Origin"
        return response

    @app.middleware("http")
    async def authorize(request: Request, call_next):
        if not hosted:
            request.state.member = {"role": "owner", "email": "Local workspace"}
            return await call_next(request)
        if request.url.path in ("/health", "/login", "/callback", "/logout", "/session"):
            return await call_next(request)
        identity = request.session.get("identity")
        if not identity:
            return JSONResponse({"errorMessage": "Sign in to BrowserQA."}, status_code=401)
        member = await resolve_member(store, identity, os.environ["OIDC_OWNER_EMAIL"])
        if not member:
            return JSONResponse({"errorMessage": "This account has no workspace membership."}, status_code=403)
        if not can_access(member["role"], request.method, request.url.path):
            return JSONResponse({"errorMessage": "Your role cannot perform this action."}, status_code=403)
        request.state.member = member
        return await call_next(request)

    @app.get("/session")
    async def session(request: Request):
        if not hosted:
            return {"role": "owner", "email": "Local workspace", "hosted": False}
        identity = request.session.get("identity")
        if not identity:
            return JSONResponse({"errorMessage": "Sign in to BrowserQA.", "loginUrl": "/login"}, status_code=401)
        member = await resolve_member(store, identity, os.environ["OIDC_OWNER_EMAIL"])
        return {**member, "hosted": True} if member else JSONResponse(
            {"errorMessage": "Ask the workspace owner to invite this verified email address."}, status_code=403)

    @app.get("/login")
    async def login(request: Request):
        if not hosted:
            return JSONResponse({"errorMessage": "Login is available only in hosted mode."}, status_code=404)
        return await identity_client.authorize_redirect(request, os.environ["API_BASE_URL"].rstrip("/") + "/callback")

    @app.get("/callback")
    async def callback(request: Request):
        if not hosted:
            return JSONResponse({"errorMessage": "Login is available only in hosted mode."}, status_code=404)
        token = await identity_client.authorize_access_token(request)
        user = dict(token.get("userinfo") or {})
        identity = {key: user.get(key) for key in ("sub", "email", "email_verified")}
        member = await resolve_member(store, identity, os.environ["OIDC_OWNER_EMAIL"])
        if not member:
            request.session.clear()
            return JSONResponse({"errorMessage": "Verified workspace membership required."}, status_code=403)
        request.session["identity"] = identity
        return RedirectResponse(os.environ["APP_ORIGIN"], status_code=303)

    @app.get("/logout")
    async def logout(request: Request):
        if hosted:
            request.session.clear()
            return RedirectResponse(os.environ["APP_ORIGIN"], status_code=303)
        return RedirectResponse("/", status_code=303)

    @app.get("/health")
    async def health():
        return {"ok": True, "service": "in-browser-qa-agent-server"}

    @app.get("/auth-session")
    async def auth_session(request: Request):
        try:
            target = normalize_target_url(request.query_params.get("targetUrl"))
        except ValueError as error:
            return api_error("REQUEST_FAILED", str(error))
        from urllib.parse import urlsplit
        parts = urlsplit(target)
        origin = f"{parts.scheme}://{parts.netloc}"
        state = await store.read_secret(f"session:{origin}") if hasattr(store, "read_secret") else None
        return {"available": bool(state), "origin": origin}

    @app.post("/run-hardcoded-test")
    async def hardcoded_test():
        return await execute_scenario({"targetUrl": "http://127.0.0.1:5173/", "instruction":
            "Go to Login.\nType user@example.com into Email.\nType password123 into Password.\nClick Login.\nCheck that Dashboard is visible."}, store)

    @app.get("/ai/status")
    async def ai_status():
        return await ai_service.status()

    @app.post("/ai/check")
    async def ai_check():
        try:
            return await ai_service.check()
        except ValueError as error:
            return api_error("AI_PROVIDER_ERROR", str(error), 503)

    @app.post("/voice/transcribe")
    async def transcribe_voice(request: Request):
        form = await request.form()
        audio = form.get("audio")
        if not audio or not hasattr(audio, "read"):
            return api_error("INVALID_AUDIO", "Upload a supported audio recording.")
        try:
            duration = float(form.get("duration") or 0)
            content = await audio.read(10 * 1024 * 1024 + 1)
            return await ai_service.transcribe(content, audio.content_type or "", duration)
        except (ValueError, TypeError) as error:
            return api_error("INVALID_AUDIO", str(error))

    @app.get("/qa-imports")
    async def list_imports():
        return {item["kind"]: item for item in await store.list_records("qa_import", 100)}

    @app.post("/qa-imports/{kind}", status_code=201)
    async def import_workbook(kind: str, request: Request):
        content = await request.body()
        try:
            imported = await asyncio.to_thread(parse_workbook, content, kind, request.query_params.get("fileName", ""))
        except ValueError as error:
            return api_error("INVALID_WORKBOOK", str(error))
        await store.put_record("qa_import", kind, imported)
        return {"kind": kind, "fileName": imported["fileName"], "count": len(imported["records"])}

    async def read_artifact(artifact_type: str, file_name: str):
        extensions = {"screenshots": ".png", "traces": ".zip", "visual": ".png"}
        suffix = extensions.get(artifact_type)
        if not suffix or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,180}", file_name) or not file_name.endswith(suffix):
            return api_error("NOT_FOUND", "Artifact not found.", 404)
        for path in artifact_paths(artifact_type, file_name, ROOT):
            if path.is_file():
                return FileResponse(path)
        return api_error("NOT_FOUND", "Artifact not found.", 404)

    @app.get("/screenshots/{file_name}")
    async def read_screenshot(file_name: str):
        return await read_artifact("screenshots", file_name)

    @app.get("/traces/{file_name}")
    async def read_trace(file_name: str):
        return await read_artifact("traces", file_name)

    @app.get("/visual/{file_name}")
    async def read_visual(file_name: str):
        return await read_artifact("visual", file_name)

    @app.post("/analyze-site")
    async def direct_scan(request: Request):
        data = await request.json()
        try:
            target = normalize_target_url(data.get("targetUrl"))
            mode = data.get("mode", "passive")
            if mode not in ("passive", "active"):
                return api_error("INVALID_SCAN_MODE", "mode must be passive or active")
            return await analyze_site(target, mode=mode, active_scope=data.get("activeScope"))
        except ValueError as error:
            return api_error("INVALID_ACTIVE_SCOPE" if mode == "active" else "REQUEST_FAILED", str(error))

    @app.post("/run-instruction")
    async def direct_run(request: Request):
        data = await request.json()
        if not isinstance(data, dict):
            return api_error("INVALID_JSON", "Request body must contain valid JSON.")
        if not isinstance(data.get("instruction"), str) or not data["instruction"].strip():
            return api_error("INSTRUCTION_REQUIRED", "instruction is required", field="instruction")
        try:
            return await execute_scenario({"targetUrl": DEMO_URL, **data}, store)
        except ValueError as error:
            if "Visual checks require" in str(error):
                return api_error("INVALID_VISUAL_TEST", str(error))
            if "saved session" in str(error).lower():
                return api_error("AUTH_SESSION_NOT_FOUND", str(error))
            if "website URL" in str(error):
                return api_error("INVALID_TARGET_URL", str(error), field="targetUrl")
            if "Unsupported instruction line" in str(error):
                return api_error("UNSUPPORTED_INSTRUCTION", str(error))
            return api_error("REQUEST_FAILED", str(error))

    @app.post("/run-test-suite")
    async def direct_suite(request: Request):
        try:
            return await execute_suite(await request.json(), store)
        except ValueError as error:
            return api_error("REQUEST_FAILED", str(error))

    @app.post("/jobs", status_code=202)
    async def enqueue_job(request: Request):
        data = await request.json()
        if not isinstance(data, dict):
            return api_error("REQUEST_FAILED", "Job request must be an object.")
        try:
            kind, input_data = data.get("kind"), data.get("input", {})
            if kind in ("scan", "workflow") and isinstance(input_data, dict):
                input_data = {**input_data, "targetUrl": normalize_target_url(input_data.get("targetUrl"))}
            if kind == "scan" and input_data.get("mode") == "active" and not input_data["targetUrl"].startswith(("http://127.0.0.1:5173/", "http://localhost:5173/")):
                validate_external_active_scope(input_data["targetUrl"], input_data.get("activeScope"))
            return await jobs.enqueue(kind, input_data, data.get("requestKey"))
        except ValueError as error:
            return api_error("REQUEST_FAILED", str(error))

    @app.get("/jobs/{job_id}")
    async def get_job(job_id: str, request: Request):
        record = await jobs.get(job_id)
        return record if record else api_error("NOT_FOUND", "Record not found.", 404)

    @app.delete("/jobs/{job_id}")
    async def cancel_job(job_id: str, request: Request):
        try:
            return await jobs.cancel(job_id)
        except ValueError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.get("/schedules")
    async def list_schedules():
        return await schedules.list()

    @app.post("/schedules", status_code=201)
    async def create_schedule(request: Request):
        try:
            return await schedules.create(await request.json())
        except ValueError as error:
            return api_error("REQUEST_FAILED", str(error))

    @app.patch("/schedules/{schedule_id}")
    async def change_schedule(schedule_id: str, request: Request):
        try:
            return await schedules.set_enabled(schedule_id, (await request.json()).get("enabled"))
        except ValueError as error:
            return api_error("REQUEST_FAILED", str(error))
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.delete("/schedules/{schedule_id}", status_code=204)
    async def remove_schedule(schedule_id: str):
        try:
            await schedules.delete(schedule_id)
            return Response(status_code=204)
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.get("/scans")
    async def scans(request: Request):
        reports = await store.list_records("scan", 100)
        return [
            {"id": report["scan"]["id"], "targetUrl": report.get("targetUrl"), "startedAt": report.get("startedAt"), "summary": report.get("summary")}
            for report in reports
        ]

    @app.get("/scans/{scan_id}")
    async def scan(scan_id: str, request: Request):
        report = await store.get_record("scan", scan_id)
        if report is None:
            return JSONResponse({"code": "NOT_FOUND", "errorMessage": "Record not found."}, status_code=404)
        return report

    @app.get("/runs")
    async def runs(request: Request):
        if 'pageSize' in request.query_params and hasattr(store, 'page_records'):
            return await collection_page(request, 'run')
        return await store.list_records("run", 1000)

    @app.get("/runs/{run_id}")
    async def run(run_id: str, request: Request):
        item = await store.get_record('run', run_id)
        return item if item is not None else api_error("RUN_NOT_FOUND", "Run not found", 404, runId=run_id)

    @app.post("/runs/{run_id}/explain")
    async def explain_run(run_id: str):
        saved = await store.get_record("run", run_id)
        if saved is None:
            return api_error("NOT_FOUND", "Run not found.", 404)
        result = saved.get("result") or {}
        if result.get("status") != "failed":
            return api_error("REQUEST_FAILED", "Choose a failed run to explain.")
        return result.get("rootCause") or explain_failure(result)

    @app.get("/run-metrics")
    async def run_metrics(request: Request):
        return await store.run_metrics()

    @app.get("/tests")
    async def tests(request: Request):
        if request.query_params.get('catalog') == 'true' and hasattr(store, 'test_catalog'):
            items = await store.test_catalog()
            return {'items': items, 'total': len(items)}
        if 'pageSize' in request.query_params and hasattr(store, 'page_records'):
            return await collection_page(request, 'test')
        return await store.list_records("test", 1000)

    async def collection_page(request, kind):
        try:
            query = request.query_params
            return await store.page_records(kind, limit=int(query.get('pageSize', '30')), cursor=query.get('cursor', ''),
                search=query.get('q', '').strip(), status=query.get('status', ''), category=query.get('category', ''))
        except ValueError as error:
            return api_error('INVALID_PAGE', str(error))

    @app.get("/tests/{test_id}/revisions")
    async def test_revisions(test_id: str, request: Request):
        return await store.list_test_revisions(test_id)

    def api_error(code, message, status=400, **details):
        return JSONResponse({"status": "failed", "code": code, "errorMessage": message,
                             **({"details": details, **details} if details else {})}, status_code=status)

    @app.get("/agent/sessions")
    async def agent_sessions():
        return await page_agent_service.list()

    @app.post("/agent/sessions", status_code=201)
    async def create_agent_session(request: Request):
        data = await request.json()
        try:
            session = await page_agent_service.create(data.get("targetUrl"), data.get("goal"),
                authorized=data.get("authorized") is True, use_saved_session=data.get("useSavedSession") is True,
                **({"agent_mode": data["agentMode"], "agent_options": data.get("agentOptions")} if "agentMode" in data else {}))
            job = await jobs.enqueue("page_agent", {"sessionId": session["id"]})
            return {**session, "jobId": job["id"]}
        except ValueError as error:
            return api_error("PAGE_AGENT_INPUT", str(error))

    @app.get("/agent/sessions/{session_id}")
    async def agent_session(session_id: str):
        try:
            return await page_agent_service.get(session_id)
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.post("/agent/sessions/{session_id}/respond")
    async def respond_agent(session_id: str, request: Request):
        data = await request.json()
        try:
            session = await page_agent_service.respond(session_id, data.get("promptId"), data.get("answer"))
            job = await jobs.enqueue("page_agent", {"sessionId": session_id})
            return {**session, "jobId": job["id"]}
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("STALE_AGENT_PROMPT", str(error), 409)

    @app.post("/agent/sessions/{session_id}/cli-inputs/{input_id}")
    async def cli_input_value(session_id: str, input_id: str, request: Request):
        data = await request.json()
        if not isinstance(data, dict) or type(data.get('revealSensitive', False)) is not bool:
            return api_error("INVALID_CLI_INPUT_REQUEST", "revealSensitive must be a boolean.")
        try:
            value = await page_agent_service.native_agent().input_value(
                session_id, input_id, data.get('revealSensitive', False))
            response = JSONResponse(value)
        except LookupError as error:
            response = api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            response = api_error("CLI_INPUT_UNAVAILABLE", str(error), 410)
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.delete("/agent/sessions/{session_id}")
    async def delete_agent_session(session_id: str):
        try:
            return await page_agent_service.delete(session_id)
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.put("/agent/sessions/{session_id}/cases/{case_id}")
    async def edit_agent_case(session_id: str, case_id: str, request: Request):
        try:
            return await page_agent_service.edit_case(session_id, case_id, await request.json())
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("INVALID_AGENT_CASE", str(error))

    @app.post("/agent/sessions/{session_id}/cases/{case_id}/refine", status_code=202)
    async def refine_agent_case(session_id: str, case_id: str, request: Request):
        data = await request.json()
        try:
            session = await page_agent_service.refine_case(session_id, case_id, data.get("feedback"), data.get("intentDigest"))
            job = await jobs.enqueue("page_agent", {"sessionId": session_id}, "refine:" + session["draftRefinement"]["id"])
            return {**session, "jobId": job["id"]}
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("INVALID_DRAFT_FEEDBACK", str(error), 409)

    @app.post("/agent/sessions/{session_id}/cases/{case_id}/run-draft", status_code=202)
    async def run_agent_draft(session_id: str, case_id: str, request: Request):
        from backend.draft_execution import DraftExecutionService
        try:
            service = DraftExecutionService(store)
            snapshot = await service.prepare(session_id, case_id, await request.json())
            job = await jobs.enqueue("run", {"draftRunId": snapshot["id"]}, "draft-run:" + snapshot["id"])
            await service.link_job(snapshot, job)
            return {**job, "draftRunId": snapshot["id"]}
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("INVALID_DRAFT_EXECUTION", str(error))

    @app.post("/agent/sessions/{session_id}/cases/{case_id}/publish")
    async def publish_agent_case(session_id: str, case_id: str, request: Request):
        try:
            if await request.body():
                return await page_agent_service.publish(session_id, case_id, review=await request.json())
            return await page_agent_service.publish(session_id, case_id)
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("INVALID_AGENT_CASE", str(error))

    @app.post("/agent/sessions/{session_id}/cancel")
    async def cancel_agent_session(session_id: str):
        try:
            return await page_agent_service.cancel(session_id)
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)

    @app.post("/agent/sessions/{session_id}/acknowledge-scope")
    async def acknowledge_agent_scope(session_id: str, request: Request):
        try:
            native = getattr(page_agent_service, '_native_cli', None)
            if native is not None and session_id in native.tasks:
                raise ValueError('Stop the active CLI runtime before acknowledging inspection.')
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError('Send an inspection acknowledgement object.')
            from backend.job_scopes import acknowledge_scope
            return await acknowledge_scope(store, session_id, body.get('expectedUpdatedAt'), body.get('inspected'))
        except LookupError as error:
            return api_error('NOT_FOUND', str(error), 404)
        except ValueError as error:
            return api_error('INVALID_SCOPE_ACKNOWLEDGEMENT', str(error))

    @app.post("/agent/sessions/{session_id}/retry")
    async def retry_agent_session(session_id: str):
        try:
            session = await page_agent_service.retry(session_id)
            job = await jobs.enqueue("page_agent", {"sessionId": session_id})
            return {**session, "jobId": job["id"]}
        except LookupError as error:
            return api_error("NOT_FOUND", str(error), 404)
        except ValueError as error:
            return api_error("INVALID_AGENT_STATE", str(error), 409)

    @app.get("/approvals")
    async def approvals(request: Request):
        return await store.list_records("approval", 1000)

    @app.post("/approvals")
    async def save_approval(request: Request):
        data = await request.json()
        if not isinstance(data, dict) or not all(data.get(key) for key in ("runId", "stepName", "decision")):
            return api_error("APPROVAL_FIELDS_REQUIRED", "runId, stepName, and decision are required",
                             fields=["runId", "stepName", "decision"])
        if data["decision"] not in ("approved", "rejected"):
            return api_error("INVALID_APPROVAL_DECISION", 'decision must be either "approved" or "rejected"',
                             field="decision", allowedValues=["approved", "rejected"])
        fields = ("runId", "stepName", "oldSelector", "newSelector", "oldTarget", "newTarget",
                  "decision", "confidence", "strategy")
        saved = {key: data[key] for key in fields if key in data}
        saved.update(id=str(uuid.uuid4()), savedAt=datetime.now(timezone.utc).isoformat())
        return await store.put_record("approval", saved["id"], saved)

    @app.get("/members")
    async def members(request: Request):
        return await store.list_members()

    @app.post("/members", status_code=201)
    async def add_member(request: Request):
        data = await request.json()
        email = str(data.get("email") or "").strip().lower() if isinstance(data, dict) else ""
        role = data.get("role") if isinstance(data, dict) else None
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or role not in ("tester", "viewer"):
            return api_error("REQUEST_FAILED", "Enter an email and choose Tester or Viewer.")
        return await store.upsert_member(email, role)

    @app.delete("/members/{subject}")
    async def remove_member(subject: str, request: Request):
        if not await store.delete_member(subject):
            return api_error("REQUEST_FAILED", "Record not found.", 404)
        return {"removed": subject}

    async def test_payload(request, existing=None):
        data = await request.json()
        name, instruction = data.get("name"), data.get("instruction")
        if not isinstance(name, str) or not name.strip() or not isinstance(instruction, str) or not instruction.strip():
            return api_error("TEST_FIELDS_REQUIRED", "name and instruction are required")
        try:
            target_url = normalize_target_url(data.get("targetUrl") or DEMO_URL)
            if existing and existing.get("instruction") == instruction and existing.get("targetUrl") == target_url and existing.get("plan"):
                steps = existing.get("plan", {}).get("steps")
                source = existing.get("plan", {}).get("source", "saved_plan")
            else:
                try:
                    steps = parse_instruction(instruction)
                    source = "rule_based"
                except ValueError:
                    parsed = await parse_with_fallback(instruction, target_url=target_url)
                    steps = validate_steps(parsed["steps"])
                    source = parsed["metadata"]["source"]
        except ValueError as error:
            return api_error("UNSUPPORTED_INSTRUCTION", str(error))
        duplicate = next((test for test in await store.list_records("test", 1000)
                          if test.get("id") != (existing or {}).get("id") and test["name"].strip().lower() == name.strip().lower()), None)
        if duplicate:
            return api_error("TEST_NAME_CONFLICT", "A saved test with this name already exists.", 409,
                             testId=duplicate["id"], name=duplicate["name"])
        return {
            "name": name.strip(), "instruction": instruction, "targetUrl": target_url,
            "variant": data.get("variant", "original"), "reruns": data.get("reruns", 1),
            "requirementId": str(data.get("requirementId", "")).strip()[:100], "visual": data.get("visual") is True,
            "plan": {"steps": steps, "prerequisites": [], "variables": [], "instruction": instruction, "source": source},
            "generationStatus": "ready" if not existing or existing.get("instruction") != instruction else existing.get("generationStatus", "ready"),
        }

    @app.post("/tests")
    async def create_test(request: Request):
        data = await test_payload(request)
        return data if isinstance(data, JSONResponse) else await store.save_test(data)

    @app.post("/tests/bulk-delete")
    async def bulk_delete_tests(request: Request):
        data = await request.json()
        test_ids = data.get("testIds") if isinstance(data, dict) else None
        if (not isinstance(test_ids, list) or not test_ids or len(test_ids) > 5000 or
                any(not isinstance(test_id, str) or not test_id or len(test_id) > 200 for test_id in test_ids) or
                len(set(test_ids)) != len(test_ids)):
            return api_error("INVALID_TEST_SELECTION", "Select between 1 and 5000 distinct saved tests to delete.")
        deleted_ids = await store.delete_tests(test_ids)
        for test_id in deleted_ids:
            for variant in ("original", "changed", "flaky"):
                for suffix in ("-baseline.png", ".json"):
                    for path in artifact_paths('visual', f'{test_id}-{variant}{suffix}', ROOT):
                        path.unlink(missing_ok=True)
        return {"status": "passed", "deletedIds": deleted_ids, "deletedCount": len(deleted_ids)}

    @app.put("/tests/{test_id}")
    async def edit_test(test_id: str, request: Request):
        existing = await store.get_record("test", test_id)
        if not existing:
            return api_error("TEST_NOT_FOUND", "Test not found", 404, testId=test_id)
        data = await test_payload(request, existing)
        if isinstance(data, JSONResponse):
            return data
        expected = (await request.json()).get("expectedRevision")
        try:
            saved = await store.update_test(test_id, data, expected_revision=expected)
        except ValueError as error:
            if str(error) == "REVISION_CONFLICT":
                return api_error("REVISION_CONFLICT", "This test changed since you opened it. Reload the latest revision before saving.", 409)
            raise
        if (existing.get("instruction") != data["instruction"] or existing.get("targetUrl") != data["targetUrl"]
                or existing.get("variant") != data["variant"] or existing.get("visual") != data["visual"]):
            for variant in {existing.get("variant", "original"), data["variant"]}:
                for name in (f"{test_id}-{variant}-baseline.png", f"{test_id}-{variant}.json"):
                    for path in artifact_paths('visual', name, ROOT):
                        path.unlink(missing_ok=True)
        return saved

    @app.delete("/tests/{test_id}/visual-baseline")
    async def delete_baseline(test_id: str, request: Request):
        test = await store.get_record("test", test_id)
        if not test:
            return api_error("TEST_NOT_FOUND", "Test not found", 404, testId=test_id)
        variant = request.query_params.get("variant", test.get("variant", "original"))
        try:
            uuid.UUID(test_id)
        except ValueError:
            return api_error("INVALID_VISUAL_KEY", "Invalid visual baseline key.")
        if variant not in ("original", "changed", "flaky"):
            return api_error("INVALID_VISUAL_KEY", "Invalid visual baseline key.")
        for name in (f"{test_id}-{variant}-baseline.png", f"{test_id}-{variant}.json"):
            for path in artifact_paths('visual', name, ROOT):
                path.unlink(missing_ok=True)
        return {"status": "passed"}

    @app.post("/tests/{test_id}/duplicate", status_code=201)
    async def duplicate_test(test_id: str, request: Request):
        original = await store.get_record("test", test_id)
        if not original:
            return api_error("NOT_FOUND", "Record not found.", 404)
        return await store.save_test({**original, "name": f'{original["name"]} (copy)'})

    @app.delete("/tests/{test_id}")
    async def remove_test(test_id: str, request: Request):
        if not await store.delete_record("test", test_id):
            return api_error("TEST_NOT_FOUND", "Test not found", 404, testId=test_id)
        return {"status": "passed", "deletedId": test_id}

    if hosted:
        app.add_middleware(SessionMiddleware, secret_key=os.environ["OIDC_SESSION_SECRET"],
                           https_only=True, same_site="lax")
    return app


app = create_app()
