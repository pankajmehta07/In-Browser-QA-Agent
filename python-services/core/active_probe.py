"""Explicitly authorized differential GET error check; never exploit confirmation."""

import asyncio
import hashlib
import json
import os
import re
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.site_scan import ScanBlocked, ScanOptions, ScanPolicy, PinnedGateway, public_location, url_parts


SQL_ERROR = re.compile(r"SQLSTATE\[[A-Z0-9]+\]|sqlite3?\.(?:OperationalError|DatabaseError)|"
                       r"syntax error at or near|you have an error in your SQL syntax|"
                       r"unclosed quotation mark after the character string", re.I)
SENSITIVE_PARAMETER = re.compile(r"password|passwd|secret|token|session|credential|csrf|authorization|api.?key", re.I)


class ProbeOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    check: Literal["sql_error_probe"]
    url: str = Field(min_length=1, max_length=2048)
    parameter: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    authorized: bool

    @model_validator(mode="after")
    def exact_read(self):
        parsed, _ = url_parts(self.url)
        pairs = parse_qsl(parsed.query, keep_blank_values=True)
        if (self.authorized is not True or parsed.fragment or not 1 <= len(pairs) <= 4
                or len({name for name, _ in pairs}) != len(pairs)
                or sum(name == self.parameter for name, _ in pairs) != 1
                or any(SENSITIVE_PARAMETER.search(name) or len(value) > 80 for name, value in pairs)):
            raise ValueError("Review authorization, one concrete query parameter, and non-sensitive bounded test data")
        return self

    def policy(self, target):
        policy = ScanPolicy.from_env(target)
        policy.destination(self.url, target)
        if os.getenv("ENABLE_ACTIVE_CHECKS", "false").lower() != "true":
            raise ScanBlocked("active_checks_disabled")
        try:
            endpoints = json.loads(os.getenv("SCAN_PROBE_ENDPOINTS", "{}"))
            parameters = endpoints.get(public_location(self.url))
            names = [name for name, _ in parse_qsl(urlsplit(self.url).query, keep_blank_values=True)]
            if not isinstance(parameters, list) or self.parameter not in parameters or any(name not in parameters for name in names):
                raise ValueError()
        except (ValueError, AttributeError, TypeError):
            raise ScanBlocked("probe_endpoint_or_parameter_not_authorized") from None
        return policy

    def variant(self):
        parsed = urlsplit(self.url)
        pairs = [(name, value + "'" if name == self.parameter else value)
                 for name, value in parse_qsl(parsed.query, keep_blank_values=True)]
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(pairs), ""))


class ProbeGateway(PinnedGateway):
    def __init__(self, policy, limits, *, client, probe, target):
        super().__init__(policy, limits, client=client)
        self.probe, self.operator_target = probe, target

    async def _fetch_one(self, url, method):
        self.probe.policy(self.operator_target)
        allowed = [parse_qsl(urlsplit(value).query, keep_blank_values=True) for value in (self.probe.url, self.probe.variant())]
        if public_location(url) != public_location(self.probe.url) or parse_qsl(urlsplit(url).query, keep_blank_values=True) not in allowed:
            raise ScanBlocked("probe_redirect_scope_expansion")
        return await super()._fetch_one(url, method)


async def run_probe(target, options, save_report, progress, *, client=None):
    policy = options.policy(target)
    if client is None:
        async with httpx.AsyncClient(trust_env=False, timeout=10) as owned:
            return await run_probe(target, options, save_report, progress, client=owned)
    gateway = ProbeGateway(policy, ScanOptions(max_pages=1, max_seconds=30, max_requests=22, max_bytes=1048576),
                           client=client, probe=options, target=target)
    location = public_location(options.url)
    report = {"version": 1, "kind": "sql_error_probe", "target": location, "status": "partial", "outcome": "inconclusive",
              "pages": [], "findings": [], "diagnostics": {}, "requests": 0, "bytes": 0,
              "limitations": ["Two authorized GET variants only; no exploitation, timing, authentication or write access.",
                              "An error indicator is a review candidate, not proof of SQL injection; no signal is not a security pass."]}
    await save_report(report)
    try:
        async with asyncio.timeout(30):
            await progress({"stage": "probe_baseline", "location": location})
            baseline_status, _, baseline = await gateway.fetch(options.url)
            report["pages"].append({"location": location, "stage": "baseline", "http_status": baseline_status})
            report.update(requests=gateway.requests, bytes=gateway.bytes)
            await save_report(report)
            if baseline_status < 200 or baseline_status >= 400 or SQL_ERROR.search(baseline.decode("utf-8", errors="replace")):
                report["diagnostics"]["baseline_not_comparable"] = 1
            else:
                options.policy(target)  # Revoked operator scope cannot authorize the next request.
                await progress({"stage": "probe_variant", "location": location})
                variant_status, _, variant = await gateway.fetch(options.variant())
                report["pages"].append({"location": location, "stage": "quote_variant", "http_status": variant_status})
                if SQL_ERROR.search(variant.decode("utf-8", errors="replace")):
                    report["outcome"] = "potential_issue"
                    report["findings"].append({"id": hashlib.sha256((location + "|sql_error_indicator").encode()).hexdigest()[:24],
                        "rule": "sql_error_indicator", "severity": "medium", "title": "SQL error indicator appeared after a quote variant",
                        "location": location, "observed": "The authorized variant produced a database-error pattern absent from the baseline.",
                        "basis": "differential_observation", "confirmed_business_bug": False})
                elif 200 <= variant_status < 400:
                    report["outcome"] = "no_error_indicator"
                else:
                    report["diagnostics"]["variant_not_comparable"] = 1
            report["status"] = "completed"
    except ScanBlocked as error:
        report["diagnostics"][str(error)] = 1
    except (httpx.HTTPError, TimeoutError, OSError):
        report["diagnostics"]["probe_transport_unavailable"] = 1
    report.update(requests=gateway.requests, bytes=gateway.bytes)
    await save_report(report)
    return report
