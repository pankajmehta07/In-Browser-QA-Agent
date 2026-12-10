"""Bounded unauthenticated DOM inspection through a DNS-pinned read-only gateway."""

import asyncio
import hashlib
import ipaddress
import os
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import httpx
from playwright.async_api import async_playwright
from pydantic import BaseModel, ConfigDict, Field


class ScanBlocked(ValueError):
    """Public reason codes only; never contain request data or exception text."""


class ScanOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_pages: int = Field(default=3, ge=1, le=10)
    max_seconds: int = Field(default=60, ge=5, le=180)
    max_requests: int = Field(default=100, ge=1, le=400)
    max_bytes: int = Field(default=8388608, ge=1024, le=33554432)


def url_parts(value):
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or "\\" in value or any(ord(c) < 33 for c in value)
                or "%" in parsed.netloc or len(value) > 2048):
            raise ValueError()
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        host = parsed.hostname.lower().encode("idna").decode()
        authority = f"[{host}]" if ":" in host else host
        if port != (443 if parsed.scheme == "https" else 80):
            authority += f":{port}"
        return parsed, f"{parsed.scheme}://{authority}"
    except (ValueError, TypeError, UnicodeError):
        raise ScanBlocked("malformed_destination") from None


def public_location(value):
    parsed, base = url_parts(value)
    # Queries/fragments can contain tokens; never persist their values.
    return base + (parsed.path or "/")


async def resolve_addresses(host, port):
    records = await asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM)
    return sorted({record[4][0] for record in records})


@dataclass(frozen=True)
class ScanPolicy:
    target: str
    allow_loopback: bool = False

    def __post_init__(self):
        url_parts(self.target)

    @classmethod
    def from_env(cls, target):
        if os.getenv("ENABLE_SITE_ANALYSIS", "false").lower() != "true":
            raise ScanBlocked("site_analysis_disabled")
        _, base = url_parts(target)
        allowed = set()
        for raw in os.getenv("SCAN_ALLOWED_ORIGINS", "").split(","):
            if raw.strip():
                parsed, normalized = url_parts(raw.strip())
                if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                    raise ScanBlocked("invalid_scan_origin_configuration")
                allowed.add(normalized)
        if base not in allowed:
            raise ScanBlocked("scan_origin_not_authorized")
        policy = cls(target, os.getenv("SCAN_ALLOW_LOOPBACK", "false").lower() == "true")
        policy.destination(target, target)
        return policy

    def destination(self, value, base):
        if not isinstance(value, str) or "\\" in value or any(ord(c) < 33 for c in value):
            raise ScanBlocked("malformed_destination")
        absolute = urljoin(base, value)
        parsed, candidate = url_parts(absolute)
        if candidate != url_parts(self.target)[1]:
            raise ScanBlocked("cross_origin_dependency")
        sensitive = unquote(parsed.path + "?" + parsed.query).lower()
        if re.search(r"(?:^|[/_?&=.-])(logout|signout|delete|remove|unsubscribe|checkout|payment)(?:$|[/_?&=.-])", sensitive):
            raise ScanBlocked("unsafe_read_route")
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))

    async def pinned_address(self, value):
        parsed, _ = url_parts(self.destination(value, self.target))
        try:
            answers = await asyncio.wait_for(resolve_addresses(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)), 5)
            addresses = [ipaddress.ip_address(answer) for answer in answers]
        except (OSError, ValueError, TimeoutError):
            raise ScanBlocked("dns_unavailable") from None
        local_name = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        def permitted(address):
            return ((address.is_global and not address.is_multicast and not address.is_reserved)
                    or (self.allow_loopback and local_name and address.is_loopback))
        if not addresses or any(not permitted(address) for address in addresses):
            raise ScanBlocked("private_address")
        return str(addresses[0])


class PinnedGateway:
    def __init__(self, policy, options, *, client):
        self.policy, self.options, self.client = policy, options, client
        self.requests = self.bytes = 0
        self.deadline = time.monotonic() + options.max_seconds
        self.blocked = {}
        self.document_redirect = None

    def record_block(self, code):
        self.blocked[code] = self.blocked.get(code, 0) + 1

    async def fetch(self, url, method="GET"):
        if method not in {"GET", "HEAD"}:
            raise ScanBlocked("write_method_blocked")
        initial = url
        for hop in range(11):
            status, headers, body = await self._fetch_one(url, method)
            if "location" not in headers:
                if url != initial:
                    headers["x-browserqa-final-url"] = url
                return status, headers, body
            if hop == 10:
                raise ScanBlocked("redirect_limit")
            url = headers["location"]

    async def _fetch_one(self, url, method):
        url = self.policy.destination(url, self.policy.target)
        if self.requests >= self.options.max_requests:
            raise ScanBlocked("request_limit")
        if time.monotonic() >= self.deadline:
            raise ScanBlocked("time_limit")
        self.requests += 1  # Reserve before DNS/transport, including failed requests.
        address = await self.policy.pinned_address(url)
        parsed, base = url_parts(url)
        pinned = httpx.URL(url).copy_with(host=address)
        headers = {"Host": urlsplit(base).netloc, "User-Agent": "BrowserQA-Passive-Inspection/1", "Accept": "*/*"}
        request = self.client.build_request(method, pinned, headers=headers,
                                            extensions={"sni_hostname": parsed.hostname.encode("idna")})
        request.headers.pop("cookie", None)
        request.headers.pop("authorization", None)
        response = await self.client.send(request, stream=True, follow_redirects=False)
        try:
            if response.headers.get("content-disposition", "").lower().startswith("attachment"):
                raise ScanBlocked("download_blocked")
            safe_headers = {key: value for key, value in response.headers.items() if key.lower() in {
                "content-type", "content-security-policy", "x-content-type-options", "strict-transport-security", "x-frame-options"}}
            if 300 <= response.status_code < 400 and response.status_code != 304:
                location = response.headers.get("location")
                if not location:
                    raise ScanBlocked("malformed_redirect")
                safe_headers["location"] = self.policy.destination(location, url)
            chunks = []
            async for chunk in response.aiter_bytes():
                self.bytes += len(chunk)
                if self.bytes > self.options.max_bytes:
                    raise ScanBlocked("byte_limit")
                chunks.append(chunk)
            return response.status_code, safe_headers, b"".join(chunks)
        finally:
            await response.aclose()

    async def route(self, route, page):
        request = route.request
        try:
            if request.method not in {"GET", "HEAD"}:
                raise ScanBlocked("write_method_blocked")
            if request.is_navigation_request() and request.frame.page != page:
                raise ScanBlocked("popup_blocked")
            previous, hops = request.redirected_from, 0
            while previous is not None:
                hops += 1
                previous = previous.redirected_from
            if hops > 10:
                raise ScanBlocked("redirect_limit")
            status, headers, body = await self.fetch(request.url, request.method)
            destination = headers.pop("x-browserqa-final-url", None)
            if destination:
                if request.resource_type != "document" or request.frame != page.main_frame:
                    raise ScanBlocked("resource_redirect_unsupported")
                # Browser redirect interception is not a per-hop security boundary.
                # Re-navigate explicitly before any redirected document script runs.
                self.document_redirect = destination
                await route.fulfill(status=200, content_type="text/html", body="<!doctype html><title>Redirect inspection</title>")
                return
            await route.fulfill(status=status, headers=headers, body=body)
        except ScanBlocked as error:
            self.record_block(str(error))
            await route.abort("blockedbyclient")
        except (httpx.HTTPError, OSError):
            self.record_block("transport_unavailable")
            await route.abort("failed")


OBSERVE = """() => {
  const visible = el => !!(el.getClientRects().length) && getComputedStyle(el).visibility !== 'hidden';
  const name = el => (el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby') || '').split(/\\s+/).map(id => document.getElementById(id)?.textContent || '').join(' ') || Array.from(el.labels || []).map(l => l.textContent).join(' ') || el.textContent || el.getAttribute('alt') || '').trim();
  const controls = Array.from(document.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[role=button]')).filter(visible);
  const missing = controls.filter(el => !name(el) && !['submit','reset','button'].includes(el.type));
  const unnamedButtons = controls.filter(el => ['submit','reset','button'].includes(el.type) && !name(el) && !el.value);
  return {title: document.title.trim().slice(0,200), lang: document.documentElement.lang,
    missing_names: missing.length + unnamedButtons.length, control_count: controls.length,
    missing_image_alt: document.querySelectorAll('img:not([alt])').length,
    overflow: document.documentElement.scrollWidth > innerWidth + 2,
    links: Array.from(document.querySelectorAll('a[href]:not([download])')).filter(visible).slice(0,200).map(el => el.href),
    omitted_links: Math.max(0,document.querySelectorAll('a[href]').length - 200),
    frames: document.querySelectorAll('iframe,frame').length,
    password_fields: document.querySelectorAll('input[type=password]').length};
}"""


def observations_to_findings(observation, location, status, *, recheckable=False, snapshot_key=None):
    rules = []
    if status >= 400:
        rules.append(("http_error", "high", f"Main document returned HTTP {status}", "The inspected document returned an HTTP error."))
    if not observation.get("title"):
        rules.append(("missing_title", "low", "Page has no document title", "The observed document title was empty."))
    if not observation.get("lang"):
        rules.append(("missing_language", "medium", "Document language is unspecified", "The document element had no language value."))
    if observation.get("missing_names"):
        rules.append(("missing_accessible_name", "medium", "Interactive controls may lack accessible names",
                      f"{observation['missing_names']} visible controls lacked a name in the bounded DOM-name check. Confirm with a full accessibility audit."))
    if observation.get("missing_image_alt"):
        rules.append(("missing_image_alt", "medium", "Images have no alt attribute", f"{observation['missing_image_alt']} images lacked an alt attribute."))
    if observation.get("overflow"):
        rules.append(("horizontal_overflow", "medium", "Document exceeds viewport width", "Observed document width exceeded viewport width by more than two pixels."))
    return [{"id": hashlib.sha256(f"{snapshot_key or location}|{rule}".encode()).hexdigest()[:24], "rule": rule,
             "severity": severity, "title": title, "observed": evidence, "location": location,
             "basis": "observed", "confirmed_business_bug": False, "recheckable": recheckable} for rule, severity, title, evidence in rules]


async def run_scan(target, options, save_report, progress):
    policy = ScanPolicy.from_env(target)
    report = {"version": 1, "observation_format": 2, "target": public_location(target), "status": "partial", "pages": [], "findings": [],
              "limitations": ["Unauthenticated GET-only observation; no submissions or business-rule verification.",
                              "DOM name hints are not a full accessibility conformance audit.",
                              "Cross-origin dependencies, nested frame contents, closed shadow DOM and hash-only routes are not inspected."],
              "diagnostics": {}, "requests": 0, "bytes": 0}
    await save_report(report)
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        gateway = PinnedGateway(policy, options, client=client)
        queue, seen = [policy.destination(target, target)], set()
        try:
            async with asyncio.timeout(options.max_seconds):
                async with async_playwright() as playwright:
                    browser = await playwright.chromium.launch(headless=True)
                    try:
                        context = await browser.new_context(service_workers="block", accept_downloads=False, viewport={"width": 1280, "height": 800})
                        page = await context.new_page()
                        await context.route("**/*", lambda route: gateway.route(route, page))
                        async def close_socket(socket_route):
                            gateway.record_block("websocket_blocked")
                            await socket_route.close()
                        await context.route_web_socket("**/*", close_socket)
                        page.on("pageerror", lambda error: gateway.record_block("script_error_observed"))
                        while queue and len(report["pages"]) < options.max_pages:
                            url = queue.pop(0)
                            if url in seen:
                                continue
                            seen.add(url)
                            await progress({"stage": "inspecting", "pages": len(report["pages"]), "location": public_location(url)})
                            try:
                                destination = url
                                for _ in range(11):
                                    gateway.document_redirect = None
                                    response = await page.goto(destination, wait_until="domcontentloaded", timeout=15000)
                                    if gateway.document_redirect is None:
                                        break
                                    destination = gateway.document_redirect
                                else:
                                    gateway.record_block("redirect_limit")
                                    raise ScanBlocked("redirect_limit")
                                await page.wait_for_timeout(200)
                                observation = await page.evaluate(OBSERVE)
                                location = public_location(page.url)
                                # Never store page text, field values, link queries or raw exception messages.
                                report["pages"].append({"location": location, "http_status": response.status if response else None,
                                    "control_count": observation["control_count"], "frames": observation["frames"],
                                    "omitted_links": observation["omitted_links"], "authentication_hint": observation["password_fields"] > 0,
                                    "readiness": "domcontentloaded_sample", "viewport": "1280x800"})
                                exact_url = not urlsplit(page.url).query and not urlsplit(page.url).fragment
                                snapshot_key = hashlib.sha256(page.url.encode()).hexdigest()
                                report["findings"].extend(observations_to_findings(observation, location, response.status if response else 0,
                                    recheckable=exact_url, snapshot_key=snapshot_key))
                                for link in observation["links"]:
                                    try:
                                        destination = policy.destination(link, page.url)
                                        if destination not in seen and destination not in queue and len(queue) < 200:
                                            queue.append(destination)
                                    except ScanBlocked:
                                        pass
                            except asyncio.CancelledError:
                                raise
                            except Exception:
                                # Failure to observe is not an application defect.
                                report["pages"].append({"location": public_location(url), "status": "unobserved", "reason": "navigation_or_observation_unavailable"})
                            report.update(requests=gateway.requests, bytes=gateway.bytes, diagnostics=dict(gateway.blocked))
                            await save_report(report)
                            if any(code in gateway.blocked for code in ("request_limit", "byte_limit", "time_limit")):
                                break
                        if not queue and not gateway.blocked and all(page.get("status") != "unobserved" for page in report["pages"]):
                            report["status"] = "completed"
                    finally:
                        await browser.close()
        except TimeoutError:
            gateway.record_block("time_limit")
        report.update(requests=gateway.requests, bytes=gateway.bytes, diagnostics=dict(gateway.blocked))
        await save_report(report)
    return report
