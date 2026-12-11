"""DOM-first scoped observation and tools for the opt-in adaptive agent."""

import asyncio
import unicodedata
import time
import uuid
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.async_api import expect

from backend.agent_browser import BrowserObserver, INVENTORY, StaleControlError, origin
from backend.agent_contracts import digest, public_url
from backend.agent_grounding import redacted
from backend.agent_v3_contracts import ControlIntent
from backend.agent_v3_policy import action_reason, request_reason, scope_object, connection_summary
from backend.target_policy import assert_public_destination, assert_target_allowed


# The browser owns selectors. Region requests accept only a persisted control, not model CSS.
V3_INVENTORY = INVENTORY.replace("() => {", "(region) => {", 1).replace(
    "walk(document);", "if(region) all.push(region); walk(region || document);").replace(
    "[role=list],[role=table],[role=grid],[role=row]", "form,[role=search],[role=listbox],[role=region],[role=list],[role=table],[role=grid],[role=row]").replace(
    "TABLE:'table',UL:'list',OL:'list'", "FORM:'form',TABLE:'table',UL:'list',OL:'list'").replace(
    "name:name(el), unnamed:", """description:(el.getAttribute('aria-describedby')||'').split(/\\s+/).map(id=>el.getRootNode().getElementById?.(id)?.textContent||'').join(' ').trim().slice(0,300),
    controlsId:el.getAttribute('aria-controls')||'', busy:el.getAttribute('aria-busy')==='true',
    searchForm:!!el.closest('form[role=search],[role=search]')||!!el.form?.querySelector('input[type=search]'),
    formAction:el.form?.action||'', validationMessage:el.type==='password'?'':el.validationMessage||'',
    containerName:(()=>{const p=el.parentElement?.closest('form,dialog,[role=dialog],[role=search],[role=region],[role=listbox],[role=list],[role=table],table');return p?name(p):''})(),
    containerRole:(()=>{const p=el.parentElement?.closest('form,dialog,[role=dialog],[role=search],[role=region],[role=listbox],[role=list],[role=table],table');return p?(p.getAttribute('role')||({FORM:'form',TABLE:'table',DIALOG:'dialog'}[p.tagName])||''):''})(),
    recordId:el.closest('[data-record-id],tr[id],article[id],[role=row][id]')?.getAttribute('data-record-id')||el.closest('tr[id],article[id],[role=row][id]')?.id||'',
    name:name(el), unnamed:""").replace("checked:['checkbox','radio'].includes(el.type)?el.checked:null",
    "checked:['checkbox','radio'].includes(el.type)?el.checked:el.hasAttribute('aria-checked')?el.getAttribute('aria-checked')==='true':null")


class AdaptiveBrowser(BrowserObserver):
    def __init__(self, target, *, authorization, storage_state=None, headless=True, bootstrap=True):
        self.authorization = scope_object(authorization)
        self.bootstrap = bootstrap
        self.region_control = None
        self.telemetry, self.redirects = [], []
        self.owned = set()
        self.tracing_active = False
        self.trace_sensitive = False
        super().__init__(target, storage_state=storage_state, headless=headless,
                         readonly=self.authorization.profile != "workflow")

    async def __aenter__(self):
        await super().__aenter__()
        self.page.on("console", lambda message: self.telemetry.append({"kind": "console", "level": message.type,
            "message": redacted(message.text)}) if message.type in {"warning", "error"} else None)
        self.page.on("pageerror", lambda error: self.telemetry.append({"kind": "pageerror", "message": redacted(str(error))}))
        await self.context.tracing.start(screenshots=False, snapshots=True, sources=False)
        self.tracing_active = True
        return self

    async def visit(self, url):
        if request_reason(self.authorization, url, "GET", "document") != "allowed":
            raise ValueError("Navigation is outside the authorized scope.")
        await assert_target_allowed(url)
        if self.bootstrap:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=20000)

    async def _guard(self, route):
        request = route.request
        reason = request_reason(self.authorization, request.url, request.method, request.resource_type)
        try:
            if reason not in {"allowed", "public_asset"}:
                raise ValueError(reason)
            import os
            if reason == "public_asset" or os.getenv("OIDC_ISSUER"):
                await assert_public_destination(request.url)
            headers = {k: v for k, v in request.headers.items() if k.lower() not in {"cookie", "authorization", "referer", "proxy-authorization"}} if reason == "public_asset" else request.headers
            response = await route.fetch(max_redirects=0, timeout=15000, headers=headers)
            if "attachment" in response.headers.get("content-disposition", "").lower():
                raise ValueError("download_not_authorized")
            if 300 <= response.status < 400 and response.status != 304:
                if request.method not in {"GET", "HEAD"}:
                    raise ValueError("mutation_redirect_blocked")
                location = response.headers.get("location", "")
                if not location or any(ord(c) < 32 for c in location):
                    raise ValueError("malformed_redirect")
                destination = urljoin(request.url, location)
                if request_reason(self.authorization, destination, request.method, request.resource_type) not in {"allowed", "public_asset"}:
                    raise ValueError("redirect_not_authorized")
                self.redirects.append({"from": public_url(request.url), "to": public_url(destination)})
            if request.resource_type in {"xhr", "fetch", "document"}:
                self.telemetry.append({"kind": "response", "url": public_url(request.url), "method": request.method, "status": response.status})
            await route.fulfill(response=response)
        except Exception as error:
            self.blocked.append({"url": public_url(request.url), "reason": str(error) if isinstance(error, ValueError) else "dependency_unavailable"})
            await route.abort()

    async def _redirect_guard(self, event):
        request, identity = event["request"], event["requestId"]
        network_id = event.get("networkId")
        previous = self.redirect_chains.get(event.get("redirectedRequestId")) or self.redirect_chains.get(network_id)
        chain = {"hops": previous["hops"] + 1 if previous else 0, "method": previous["method"] if previous else request["method"]}
        self.redirect_chains[identity] = chain
        if network_id:
            self.redirect_chains[network_id] = chain
        try:
            kind = event.get("resourceType", "fetch").lower()
            if previous:
                if chain["hops"] > 10:
                    raise ValueError("redirect_hop_limit")
                if chain["method"] not in {"GET", "HEAD"} or request["method"] not in {"GET", "HEAD"}:
                    raise ValueError("mutation_redirect_blocked")
                reason = request_reason(self.authorization, request["url"], request["method"], kind)
                if reason not in {"allowed", "public_asset"}:
                    raise ValueError(reason)
                import os
                if os.getenv("OIDC_ISSUER") or reason == "public_asset":
                    await assert_public_destination(request["url"])
            options = {"requestId": identity}
            if request_reason(self.authorization, request["url"], request["method"], kind) == "public_asset":
                options["headers"] = [{"name": k, "value": v} for k, v in request.get("headers", {}).items()
                    if k.lower() not in {"cookie", "authorization", "referer", "proxy-authorization"}]
            await self.cdp.send("Fetch.continueRequest", options)
        except Exception as error:
            self.blocked.append({"url": public_url(request["url"]), "reason": str(error) if isinstance(error, ValueError) else "redirect_unavailable"})
            await self.cdp.send("Fetch.failRequest", {"requestId": identity, "errorReason": "BlockedByClient"})

    async def _sample(self):
        controls, frames = [], []
        for index, frame in enumerate(self.page.frames):
            if f"{urlsplit(frame.url).scheme}://{urlsplit(frame.url).netloc}" not in self.authorization.navigationOrigins:
                if frame != self.page.main_frame or frame.url != "about:blank":
                    continue
            region = None
            if self.region_control and self.region_control.get("frameName") == frame.name:
                region = await frame.locator(self.region_control["selector"]).element_handle()
            try:
                inventory = await frame.evaluate(V3_INVENTORY, region)
            finally:
                if region:
                    await region.dispose()
            frames.append({"frame": index, **inventory["counts"]})
            for item in inventory["controls"]:
                item.update(observationVersion=4, frameUrl=public_url(frame.url), frameRoute=digest(frame.url),
                    frameName=frame.name, mainFrame=frame == self.page.main_frame,
                    rawName=item["name"], rawRecord=item["record"])
                for key in ("name", "record", "description", "validationMessage", "containerName"):
                    item[key] = redacted(item[key])
                controls.append(item)
        identity = [{k: c.get(k) for k in ("selector", "frameRoute", "role", "name", "rawName", "tag", "type", "disabled", "readonly", "required", "constraints", "options", "expanded", "checked", "selected", "empty", "valid", "submit", "formSelector", "containerName")} for c in controls]
        state_id = digest({"url": self.page.url, "region": self.region_control, "controls": identity})[:24]
        structural = [{k: v for k, v in entry.items() if k not in {"name", "rawName"} or entry["role"] not in {"paragraph", "status", "alert"}} for entry in identity]
        structural_key = digest({"url": self.page.url, "region": (self.region_control or {}).get("selector"), "controls": structural})[:24]
        for index, c in enumerate(controls):
            c["id"] = digest([state_id, index])[:24]
            for number, option in enumerate(c["options"]):
                option["ref"] = "@option:" + digest([c["id"], number])[:16]
        return {"id": state_id, "structuralKey": structural_key, "observationVersion": 4,
            "url": public_url(self.page.url), "navigationUrl": self.page.url, "title": redacted(await self.page.title()),
            "controls": controls, "truncated": any(f["omittedByCap"] for f in frames), "observationMetadata": {"frames": frames}}

    async def inspect_region(self, control):
        await self.locate(control)
        self.region_control = control
        try:
            return await self.observe()
        finally:
            self.region_control = None

    async def locate(self, control):
        frame = self.page.main_frame if control.get("mainFrame") else self.frame(control)
        if control.get("frameRoute") != digest(frame.url):
            raise StaleControlError("The observed route changed.")
        locator = frame.locator(control["selector"])
        if await locator.count() != 1:
            raise StaleControlError("Observed control is no longer unique.")
        handle = await locator.element_handle()
        try:
            live = (await frame.evaluate(V3_INVENTORY, handle))["controls"]
        finally:
            if handle:
                await handle.dispose()
        candidates = [c for c in live if c["selector"] == control["selector"]]
        keys = ("role", "tag", "type", "inForm", "submit", "formSelector", "record")
        if (len(candidates) != 1 or candidates[0]["name"] != control["rawName"]
                or any(candidates[0].get(k) != control.get("rawRecord" if k == "record" else k) for k in keys)):
            raise StaleControlError("Live semantic identity or permission contract changed.")
        return locator, {**candidates[0], **{k: control.get(k) for k in ("frameName", "frameUrl", "mainFrame")}}

    async def resolve_intent(self, target, observation):
        target = target if isinstance(target, ControlIntent) else ControlIntent.model_validate(target)
        matches = [c for c in observation["controls"] if c["name"] == target.name and (not target.role or c["role"] == target.role)
            and (not target.containerName or c.get("containerName") == target.containerName)
            and (not target.containerRole or c.get("containerRole") == target.containerRole)]
        if not matches:
            def normalized(value): return ' '.join(unicodedata.normalize('NFC', value or '').casefold().split())
            matches = [c for c in observation['controls'] if normalized(c['name']) == normalized(target.name)
                and (not target.role or c['role'] == target.role)
                and (not target.containerName or normalized(c.get('containerName')) == normalized(target.containerName))
                and (not target.containerRole or c.get('containerRole') == target.containerRole)]
        if len(matches) != 1:
            raise StaleControlError("Intent does not identify one currently observed control.")
        await self.locate(matches[0])
        return matches[0]

    async def act(self, step, control, **_):
        locator, live = await self.locate(control)
        reason = action_reason(self.authorization, step["action"], live, step.get("value", ""), self.owned)
        if reason != "allowed":
            raise ValueError(reason)
        action, value = step["action"], step.get("value", "")
        if action == "scroll":
            if value not in {"down", "up"}:
                raise ValueError("Scroll supports only bounded up/down movements.")
            await locator.evaluate("(el, distance) => el.scrollBy(0, distance)", 500 if value == "down" else -500)
        elif action == "select" and live["tag"] != "select":
            await locator.click()
            fresh = await self.observe()
            options = [c for c in fresh["controls"] if c["role"] == "option" and c["name"] == value]
            if len(options) != 1:
                raise ValueError("Custom opener was dispatched but its option is unavailable; inspect the uncertain outcome.")
            await self.act({"action": "click", "value": ""}, options[0])
        elif action in {"check", "uncheck"} and live["tag"] != "input":
            desired = action == "check"
            if live.get("role") not in {"checkbox", "switch", "radio"}:
                raise ValueError("Unsupported checked-state control.")
            if await locator.get_attribute("aria-checked") != str(desired).lower():
                await locator.click()
            await expect(locator).to_have_attribute("aria-checked", str(desired).lower())
        elif action in {"check_checked", "check_unchecked"} and live["tag"] != "input":
            await expect(locator).to_have_attribute("aria-checked", "true" if action == "check_checked" else "false")
        elif action == "check_count":
            if live["role"] == "list":
                records = locator.locator(":scope > li, :scope > [role=listitem]")
            elif live["role"] in {"grid", "table"}:
                records = locator.locator("tbody > tr, :scope > [role=row]")
            else:
                raise ValueError("Count predicates require an observed list, table or grid.")
            await expect(records).to_have_count(int(value))
        else:
            # Reuse existing control-type and value validation after live scope authorization.
            await super().act(step, control)

    def preflight(self):
        return connection_summary(self.telemetry, self.blocked, self.redirects)

    async def finish_evidence(self):
        if not self.tracing_active:
            return {"traceUnavailable": "sensitive_execution" if self.trace_sensitive else "trace_not_active"}
        directory = Path(__file__).resolve().parent.parent / "server" / "data" / "traces"
        directory.mkdir(parents=True, exist_ok=True)
        name = "agent-v3-" + uuid.uuid4().hex + ".zip"
        await self.context.tracing.stop(path=str(directory / name))
        self.tracing_active = False
        return {"trace": {"urlPath": "/traces/" + name}, "diagnostics": self.telemetry[-100:], "preflight": self.preflight()}

    async def begin_case(self, sensitive=False):
        if sensitive:
            self.trace_sensitive = True
            if self.tracing_active:
                await self.context.tracing.stop()
                self.tracing_active = False
        elif not self.tracing_active and not self.trace_sensitive:
            await self.context.tracing.start(screenshots=False, snapshots=True, sources=False)
            self.tracing_active = True

    async def assert_absent(self, target, observation):
        target = ControlIntent.model_validate(target)
        root = self.page
        if target.containerName:
            regions = [c for c in observation["controls"] if c["name"] == target.containerName and c["role"] == target.containerRole]
            if len(regions) != 1:
                raise StaleControlError("Absence predicates require an observed unique container.")
            root, _ = await self.locate(regions[0])
        locator = root.get_by_role(target.role, name=target.name, exact=True) if target.role else root.get_by_text(target.name, exact=True)
        if await locator.count() > 1:
            raise StaleControlError("Hidden predicate is ambiguous.")
        await expect(locator).to_be_hidden()
