"""Validated job submission. Queuing is not browser execution consent by itself."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.saved_plan import prepare_saved_plan
from core.saved_suite import SuiteSelection
from core.plan_lifecycle import execution_options, origin
from core.site_scan import ScanOptions, ScanPolicy, url_parts
from core.active_probe import ProbeOptions
from core.scan_recheck import RecheckReference, prepare_recheck


class JobError(ValueError):
    pass


class JobConflict(JobError):
    pass


class JobStorageError(RuntimeError):
    pass


@dataclass(frozen=True)
class JobSettings:
    scope: str
    lease_seconds: int = 60
    poll_seconds: int = 2

    @classmethod
    def from_env(cls):
        if os.getenv("ENABLE_BACKGROUND_JOBS", "false").strip().lower() != "true":
            raise JobError("Background jobs are disabled.")
        scope = os.getenv("JOB_SCOPE", "service")
        try:
            lease = int(os.getenv("JOB_LEASE_SECONDS", "60"))
            poll = int(os.getenv("JOB_POLL_SECONDS", "2"))
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", scope) or not 30 <= lease <= 300 or not 1 <= poll <= 30:
                raise ValueError()
        except ValueError:
            raise JobError("Review job scope, lease and polling configuration.") from None
        return cls(scope, lease, poll)


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["run", "suite", "workflow_preview", "site_scan", "site_probe"]
    tests: list[SuiteSelection] = Field(default_factory=list, max_length=10)
    instruction: str | None = Field(default=None, max_length=10000)
    confirm_execution: bool = False
    confirm_page_read: bool = False
    allow_ai: bool = False
    use_saved_session: bool = False
    scan: ScanOptions | None = None
    probe: ProbeOptions | None = None
    expected_scan_origin: str | None = Field(default=None, max_length=2048)
    recheck: RecheckReference | None = None

    @model_validator(mode="after")
    def consistent_request(self):
        if self.recheck is not None and (self.kind != "site_scan" or self.scan is not None):
            raise ValueError("A recheck uses its pinned rule and one-page limits, not arbitrary scan options")
        if self.expected_scan_origin is not None:
            if self.kind not in {"site_scan", "site_probe"} or url_parts(self.expected_scan_origin)[1] != self.expected_scan_origin:
                raise ValueError("Expected scan origin belongs only to scoped analysis operations")
        if self.kind == "site_probe":
            if self.probe is None or self.scan is not None or self.tests or self.confirm_execution or self.allow_ai or self.use_saved_session or self.instruction is not None or not self.confirm_page_read:
                raise ValueError("A probe requires explicit scoped authorization and page-read consent without write or provider access")
        elif self.probe is not None:
            raise ValueError("Probe configuration belongs only to site probes")
        elif self.kind == "site_scan":
            if self.tests or self.confirm_execution or self.allow_ai or self.use_saved_session or self.instruction is not None or not self.confirm_page_read:
                raise ValueError("Passive scan requires page-read consent only; no credentials, provider or write access")
        elif self.scan is not None:
            raise ValueError("Scan options belong only to site scans")
        elif self.kind == "workflow_preview":
            if self.tests or self.confirm_execution or not self.confirm_page_read or not self.allow_ai or not self.instruction or not self.instruction.strip():
                raise ValueError("Workflow preview requires an instruction, page-read and provider consent only")
        elif (not self.confirm_execution or not self.tests or self.instruction is not None or
              self.confirm_page_read or self.allow_ai or self.use_saved_session or
              len({item.test_id for item in self.tests}) != len(self.tests) or
              (self.kind == "run" and len(self.tests) != 1)):
            raise ValueError("Execution requires unique pinned selections and explicit confirmation")
        return self


def request_hash(body, target):
    request = body.model_dump(mode="json")
    if request.get("scan") is None:
        request.pop("scan", None)  # Keep persisted v1 idempotency hashes unchanged.
    if request.get("probe") is None:
        request.pop("probe", None)
    if request.get("expected_scan_origin") is None:
        request.pop("expected_scan_origin", None)
    if request.get("recheck") is None:
        request.pop("recheck", None)
    value = {"version": 1, "request": request, "target": target}
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def submit(store, body, key, target):
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", key):
        raise JobError("Provide a bounded ASCII Idempotency-Key for this exact reviewed request.")
    origin(target)
    if body.expected_scan_origin is not None and body.expected_scan_origin != url_parts(target)[1]:
        raise JobConflict("The authorized target changed. Reload the configuration and review scope before submitting.")
    digest = request_hash(body, target)
    previous = await store.find_key(key)
    if previous:
        if previous["request_hash"] != digest:
            raise JobConflict("This idempotency key belongs to a different request. Review before creating a new job.")
        return previous
    if body.kind == "site_probe":
        body.probe.policy(target)
        units = []
    elif body.kind == "site_scan":
        ScanPolicy.from_env(target)
        units = []
        if body.recheck:
            from stores.scan_store import ScanStore
            source = await ScanStore(store.settings).get(body.recheck.scan_id)
            pinned_recheck = prepare_recheck(source, body.recheck, target)
    elif body.kind == "workflow_preview":
        if os.getenv("ENABLE_INSTRUCTION_PREVIEW", "false").lower() != "true":
            raise JobError("Instruction preview is disabled.")
        units = []
    else:
        if os.getenv("ENABLE_SAVED_PLAN_RUNS", "false").lower() != "true":
            raise JobError("Saved-plan execution is disabled.")
        units = []
        for selected in body.tests:
            definition = await prepare_saved_plan(str(selected.test_id), selected.revision)
            execution_options(definition, target)
            units.append({"test_id": definition.test_id, "revision": definition.revision, "snapshot": definition.snapshot})
    payload = {"version": 1, "target": target, "units": units,
               "instruction": body.instruction, "use_saved_session": body.use_saved_session}
    if body.kind == "site_scan":
        payload["scan"] = (body.scan or ScanOptions()).model_dump()
        if body.recheck:
            payload["recheck"] = pinned_recheck
    if body.kind == "site_probe":
        payload["probe"] = body.probe.model_dump()
    if len(json.dumps(payload, allow_nan=False).encode()) > 1048576:
        raise JobError("Pinned job data exceeds 1 MiB; reduce the suite or test configuration.")
    return await store.enqueue(key, digest, body.kind, payload)


def public_job(row, *, detail=False):
    keys = ("id", "kind", "status", "created_at", "started_at", "finished_at", "cancel_requested", "error_code")
    result = {key: str(row[key]) if key.endswith("_at") and row.get(key) is not None else row.get(key) for key in keys}
    result["id"] = str(result["id"])
    result["checkpoint"] = row.get("checkpoint", {})
    result["safe_to_retry"] = False
    if detail:
        result["result"] = row.get("result")
    return result
