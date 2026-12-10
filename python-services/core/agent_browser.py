"""Browser-owned discovery references. Anonymous read-only transport is fail-closed."""

import asyncio
import os
import time
from types import SimpleNamespace
from urllib.parse import urlsplit, urljoin

import httpx
from playwright.async_api import async_playwright, expect

from core.agent_contracts import AgentOptions, ExplorationLimit, digest, public_url
from core.agent_grounding import redacted, step_errors, ASSERTIONS
from core.site_scan import ScanPolicy, ScanBlocked, PinnedGateway, url_parts

INVENTORY = r"""() => {
  const all = [];
  function walk(root) { for (const el of root.querySelectorAll('*')) { all.push(el); if(el.shadowRoot) walk(el.shadowRoot); } }
  walk(document);
  const dialogs = all.filter(el=>el.matches('dialog[open],[role=dialog][aria-modal=true]') && el.getBoundingClientRect().width);
  const dialog = dialogs.at(-1);
  const labelText = el => { const label=el.labels?.[0]?.cloneNode(true); label?.querySelectorAll('input,select,textarea,button').forEach(child=>child.remove()); return label?.textContent; };
  const name = el => (el.getAttribute('aria-label') || (el.getAttribute('aria-labelledby')||'').split(' ').map(id=>el.getRootNode().getElementById?.(id)?.textContent||'').join(' ').trim() || labelText(el) || el.getAttribute('title') || el.getAttribute('alt') || (el.tagName==='INPUT' && ['submit','reset','button'].includes(el.type) ? el.value : '') || el.getAttribute('placeholder') || el.textContent || '').trim().replace(/\s+/g,' ').slice(0,200);
  const path = el => {
    if(el.id) return '#'+CSS.escape(el.id);
    const parent = el.parentElement;
    if(!parent) { const host=el.getRootNode().host; return host ? path(host)+' '+el.tagName.toLowerCase() : el.tagName.toLowerCase(); }
    const siblings=[...parent.children].filter(e=>e.tagName===el.tagName);
    return path(parent)+' > '+el.tagName.toLowerCase()+':nth-of-type('+(siblings.indexOf(el)+1)+')';
  };
  const interactive = el => el.matches('a[href],button,input:not([type=hidden]),textarea,select,[contenteditable=true],[role=link],[role=textbox],[role=button],[role=tab],[role=combobox],[role=option],[role=checkbox],[role=switch],[role=radio],[role=slider],[role=menuitem],[role=treeitem]');
  const candidates = all.filter(el=>interactive(el)||el.matches('h1,h2,h3,h4,output,p,li,td,th,strong,table,ul,ol,[role=list],[role=table],[role=grid],[role=row],[role=cell],[role=gridcell],[role=columnheader],[role=listitem],[role=status],[role=alert],[onclick]'));
  const visible = candidates.filter(el=>{ const r=el.getBoundingClientRect(); return r.width&&r.height&&getComputedStyle(el).visibility!=='hidden'&&(!dialog||dialog.contains(el)||el.getRootNode().host&&dialog.contains(el.getRootNode().host)); });
  const priority = el => interactive(el) ? (el.required||el.closest('form') ? 0 : 1) : el.matches('table,ul,ol,[role=list],[role=table],[role=grid],[role=status],[role=alert],output') ? 2 : el.matches('h1,h2,h3,h4') ? 3 : 4;
  const ordered = visible.map((el,index)=>({el,index})).sort((a,b)=>priority(a.el)-priority(b.el)||a.index-b.index);
  const controls = ordered.slice(0,200).map(({el})=>({
    name:name(el), unnamed:!name(el), textDerived:!el.getAttribute('aria-label')&&!el.getAttribute('aria-labelledby')&&!labelText(el)&&!el.getAttribute('title'), selector:path(el), testId:el.getAttribute('data-testid')||'', tag:el.tagName.toLowerCase(), rawType:el.type||'', type:el.tagName==='BUTTON'&&!el.form&&el.type==='submit'?'button':el.type||'',
    role:el.getAttribute('role')||({BUTTON:'button',A:'link',SELECT:'combobox',TEXTAREA:'textbox',OUTPUT:'status',P:'paragraph',LI:'listitem',TD:'cell',TH:'columnheader',TABLE:'table',UL:'list',OL:'list',STRONG:'generic',H1:'heading',H2:'heading',H3:'heading',H4:'heading'}[el.tagName])||(['submit','reset','button'].includes(el.type)?'button':({checkbox:'checkbox',radio:'radio',range:'slider',number:'spinbutton'}[el.type]))||(el.isContentEditable||el.tagName==='INPUT'?'textbox':'generic'),
    candidateOnly:!interactive(el)&&el.hasAttribute('onclick'),
    disabled:el.matches(':disabled')||el.getAttribute('aria-disabled')==='true', readonly:!!el.readOnly||el.getAttribute('aria-readonly')==='true', editable:el.isContentEditable,
    required:!!el.required, constraints:Object.fromEntries(['min','max','step','minlength','maxlength','pattern'].filter(k=>el.hasAttribute(k)).map(k=>[k,el.getAttribute(k)])),
    checked:['checkbox','radio'].includes(el.type)?el.checked:null,
    selected:el.getAttribute('aria-selected'), expanded:el.getAttribute('aria-expanded'),
    empty:el.type==='password'?null:('value' in el?el.value==='':null), valid:el.validity?.valid??null,
    options:el.tagName==='SELECT'?[...el.options].slice(0,50).map(o=>({label:o.label,value:o.value,selected:o.selected,disabled:o.disabled||!!o.closest('optgroup[disabled]')})):[],
    omittedOptions:el.tagName==='SELECT'?Math.max(0,el.options.length-50):0,
    href:el.tagName==='A'?el.href:'', download:el.hasAttribute('download'), inForm:!!el.form||!!el.closest('form'), navigation:!!el.closest('nav,[role=navigation],[role=tablist]'),
    formSelector:el.form?path(el.form):el.closest('form')?path(el.closest('form')):'',
    dialog:dialog?name(dialog.querySelector('h1,h2,h3')||dialog):'',
    submit:el.type==='submit'&&!!el.form, popup:el.getAttribute('aria-haspopup')||'',
    record:el.closest('tr,article,li,[role=listitem],[role=row],[data-record-id]')?.querySelector('h2,h3,h4,strong,[data-record-name],[role=rowheader],[role=cell],[role=gridcell],td')?.textContent?.trim().slice(0,120)||''
  }));
  return {controls, counts:{beforeFiltering:candidates.length, afterFiltering:visible.length, retained:controls.length, omittedByCap:Math.max(0,visible.length-controls.length), omittedHidden:candidates.length-visible.length}};
}"""

class StaleControlError(ValueError):
    """Live identity changed before any interaction was dispatched."""


def origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


class DiscoveryPolicy(ScanPolicy):
    @classmethod
    def from_env(cls, target):
        if os.getenv("ENABLE_PAGE_AGENT", "false").lower() != "true":
            raise ScanBlocked("page_agent_disabled")
        allowed = []
        for value in os.getenv("AGENT_ALLOWED_ORIGINS", "").split(","):
            if not value.strip(): continue
            parsed, base = url_parts(value.strip())
            if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
                raise ScanBlocked("invalid_agent_origin_configuration")
            allowed.append(base)
        if url_parts(target)[1] not in allowed:
            raise ScanBlocked("agent_origin_not_authorized")
        result = cls(target, os.getenv("AGENT_ALLOW_LOOPBACK", "false").lower() == "true")
        result.destination(target, target)
        return result

    def destination(self, value, base):
        safe = super().destination(value, base)
        fragment = urlsplit(urljoin(base, value)).fragment
        return safe + ("#" + fragment if fragment else "")


class BrowserObserver:
    inventory_script = INVENTORY
    def __init__(self, target, *, options=None, storage_state=None, read_posts=(), readonly=True, headless=True, before_dispatch=None):
        if storage_state is not None or read_posts or not readonly:
            raise ValueError("Discovery uses anonymous GET-only inspection; authenticated workflows require separate authorization.")
        self.target, self.readonly, self.headless = target, True, headless
        self.options = options or AgentOptions()
        if self.options.readPostPaths:
            raise ValueError("POST dependencies require separate authorization.")
        self.attempts = 0
        self.before_dispatch = before_dispatch
        self.blocked, self.dialogs = [], []
        self.playwright = self.browser = self.context = self.client = None

    async def __aenter__(self):
        policy = self.transport_policy()
        self.client = httpx.AsyncClient(trust_env=False, timeout=10)
        limits = SimpleNamespace(max_seconds=self.options.timeoutSeconds, max_requests=400, max_bytes=33554432)
        self.gateway = self.transport_gateway(policy, limits)
        self.playwright = await async_playwright().start()
        try:
            self.browser = await self.playwright.chromium.launch(headless=self.headless)
            self.context = await self.browser.new_context(**self.context_options())
            self.page = await self.context.new_page()
            await self.context.route("**/*", self._guard)
            await self.context.route_web_socket("**/*", lambda socket: socket.close())
            self.page.set_default_timeout(4000)
            async def dismiss(dialog):
                self.dialogs.append({"type": dialog.type, "message": redacted(dialog.message)})
                await dialog.dismiss()
            self.page.on("dialog", dismiss)
            self.page.on("download", lambda download: asyncio.create_task(download.cancel()))
            self.context.on("page", lambda page: asyncio.create_task(page.close()) if page != self.page else None)
            await self._navigate(self.target)
            return self
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    def transport_policy(self): return DiscoveryPolicy.from_env(self.target)

    def transport_gateway(self, policy, limits): return PinnedGateway(policy, limits, client=self.client)

    def context_options(self): return {'service_workers': 'block', 'accept_downloads': False}

    def frame_allowed(self, frame): return origin(frame.url) == origin(self.target)

    def authorize_step(self, step, live, intent):
        from core.agent_inspection import inspection_allowed
        if not self.readonly or not inspection_allowed({**step, 'inspectionIntent': intent}, live, self.target):
            raise ValueError('This interaction requires approval after rechecking the live DOM.')

    def arm_step(self, step, live): pass

    async def __aexit__(self, *_):
        try:
            if self.browser: await self.browser.close()
        finally:
            try:
                if self.playwright: await self.playwright.stop()
            finally:
                if self.client: await self.client.aclose()

    async def _guard(self, route):
        before = dict(self.gateway.blocked)
        await self.gateway.route(route, self.page)
        for code, count in self.gateway.blocked.items():
            if count > before.get(code, 0) and len(self.blocked) < 200:
                self.blocked.append({"url": public_url(route.request.url), "reason": code})

    def _reserve(self):
        if self.attempts >= self.options.maxActions:
            raise ExplorationLimit("action_limit")
        self.attempts += 1

    async def _navigate(self, url):
        self.gateway.policy.destination(url, self.target)
        if self.before_dispatch: await self.before_dispatch()
        for _ in range(11):
            self.gateway.document_redirect = None
            await self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
            if self.gateway.document_redirect is None: return
            url = self.gateway.document_redirect
        raise ScanBlocked("redirect_limit")

    async def visit(self, url):
        self._reserve()
        await self._navigate(url)

    async def act(self, step, control, *, inspection_intent=None):
        if step["action"] not in ASSERTIONS:
            self._reserve()
            if inspection_intent is None:
                raise ValueError("An observed inspection intent is required before interaction.")
        return await self._perform(step, control, inspection_intent=inspection_intent)

    async def _sample(self):
        controls, counts = [], []
        for index, frame in enumerate(self.page.frames):
            if not self.frame_allowed(frame):
                continue
            inventory = await frame.evaluate(self.inventory_script)
            counts.append({"frame": index, **inventory["counts"],
                           'omittedOptions': sum(control.get('omittedOptions', 0) for control in inventory['controls'])})
            for raw in inventory["controls"]:
                raw["observationVersion"] = 3
                raw.update(frameUrl=public_url(frame.url), frameRoute=digest(frame.url), frameName=frame.name, mainFrame=index == 0)
                raw["rawName"] = raw["name"]
                raw["rawRecord"] = raw["record"]
                raw["name"] = redacted(raw["name"])
                raw["record"] = redacted(raw["record"])
                raw["options"] = [{**o, "label": redacted(o["label"])} for o in raw["options"]]
                controls.append(raw)
        identity = [{key: c.get(key) for key in ("selector", "frameRoute", "frameUrl", "frameName", "name", "role", "type", "required", "disabled", "readonly", "editable", "options", "dialog", "constraints", "checked", "selected", "expanded", "empty", "valid", "inForm", "formSelector", "navigation", "popup", "submit", "download", "href")} for c in controls]
        structural = []
        for control, item in zip(controls, identity):
            entry = dict(item)
            if control["role"] in {"paragraph", "status"} or control['role'] in {'list', 'table', 'grid'} and control.get('textDerived'):
                entry.pop("name", None)
            else:
                entry['semanticNameHash'] = digest(control['rawName'])
            structural.append(entry)
        structural_key = digest({"version": 3, "url": self.page.url, "controls": structural})[:24]
        state_id = digest({"version": 3, "url": self.page.url, "controls": identity,
            'semanticNames': [digest([c['rawName'], c['rawRecord']]) for c in controls]})[:24]
        for index, control in enumerate(controls):
            control["id"] = digest([state_id, index, identity[index]])[:24]
            for number, option in enumerate(control["options"]):
                option["ref"] = "@option:" + digest([control["id"], number])[:16]
        return {"id": state_id, "structuralKey": structural_key, "observationVersion": 3,
                "url": public_url(self.page.url), "navigationUrl": self.page.url,
                "title": redacted(await self.page.title()), "controls": controls,
                "truncated": any(c["omittedByCap"] or c['omittedOptions'] for c in counts), "observationMetadata": {"frames": counts}}

    async def observe(self):
        deadline = time.monotonic() + 2
        previous = await self._sample()
        while time.monotonic() < deadline:
            await asyncio.sleep(min(.2, max(0, deadline - time.monotonic())))
            current = await self._sample()
            if current["structuralKey"] == previous["structuralKey"]:
                current["observationMetadata"]["settled"] = True
                return current
            previous = current
        previous["observationMetadata"]["settled"] = False
        return previous

    def frame(self, control):
        frames = [self.page.main_frame] if control.get("mainFrame") else [frame for frame in self.page.frames
            if frame != self.page.main_frame and public_url(frame.url) == control["frameUrl"] and frame.name == control["frameName"]]
        if len(frames) != 1:
            raise StaleControlError("Observed frame is no longer unique.")
        return frames[0]

    async def record_exists(self, name):
        return any([await frame.get_by_text(name, exact=True).count() for frame in self.page.frames
            if origin(frame.url) == origin(self.target)])

    async def locate(self, control):
        frame = self.frame(control)
        if control.get('observationVersion', 2) >= 3 and control.get('frameRoute') != digest(frame.url):
            raise StaleControlError('The observed frame route changed; re-observe before acting.')
        # Browser-derived selectors never come from the model. Recheck semantic identity.
        fresh = (await frame.evaluate(self.inventory_script))["controls"]
        modern = control.get("observationVersion", 2) >= 3
        semantic = [item for item in fresh if item["name"] == control["rawName"] and item["role"] == control["role"]]
        if control.get("boundRecord"):
            matches = [item for item in semantic if item.get('record') == control['boundRecord']]
        elif modern and control.get("testId"):
            matches = [item for item in fresh if item.get("testId") == control["testId"]]
        elif modern and control.get("rawName") and len(semantic) == 1:
            matches = semantic
        else:
            matches = [item for item in fresh if item["selector"] == control["selector"]]
        keys = ('role', 'tag', 'type') if modern and control.get('role') in {'list', 'table', 'grid'} and control.get('textDerived') else ('name', 'role', 'tag', 'type')
        if len(matches) != 1 or any(matches[0].get('rawType' if key == 'type' and not modern else key) != control.get("rawName" if key == "name" else key) for key in keys):
            raise StaleControlError("The observed control changed. Re-observe and recheck approval before acting.")
        if modern and any(matches[0].get(key) != control.get(key) for key in ('inForm', 'submit', 'download', 'formSelector', 'href')):
            raise StaleControlError('The observed control permission contract changed; re-observe and recheck approval.')
        if modern and matches[0].get('record', '') != control.get('boundRecord', control.get('rawRecord', '')):
            raise StaleControlError('The observed record context changed; re-observe before acting.')
        locator = frame.locator(matches[0]['selector'])
        if modern:
            candidates = []
            if control.get('testId'): candidates.append(frame.get_by_test_id(control['testId']))
            if control.get('rawName') and control.get('role') not in {'list', 'table', 'grid', 'generic', 'paragraph', 'cell', 'columnheader'}:
                candidates.extend([frame.get_by_label(control['rawName'], exact=True),
                    frame.get_by_role(control['role'], name=control['rawName'], exact=True)])
            if await locator.count() != 1: raise StaleControlError('Observed control is no longer unique.')
            observed = await locator.element_handle()
            try:
                for candidate in candidates:
                    if await candidate.count() == 1 and await candidate.evaluate('(el, observed)=>el===observed', observed):
                        locator = candidate
                        break
            finally:
                if observed: await observed.dispose()
        if await locator.count() != 1:
            raise StaleControlError("Observed control is no longer unique.")
        return locator, matches[0]

    async def _perform(self, step, control, *, inspection_intent=None):
        if step.get('recordOutcomeBinding'):
            if step['action'] not in {'check_visible', 'check_hidden'} or control.get('role') not in {'list', 'table', 'grid'}:
                raise ValueError('Record outcomes require an observed list/table and exact visibility or absence assertion.')
            name = step.get('boundOutcomeName', '')
            if not name.strip(): raise ValueError('Supply a concrete record outcome name.')
            container, _ = await self.locate(control)
            records = container.get_by_text(name, exact=True)
            if await records.count() > 1: raise ValueError('Record outcome is not unique within the observed container.')
            if step['action'] == 'check_visible': await expect(records).to_be_visible()
            else: await expect(records).to_have_count(0)
            return
        if step["action"] == "select" and step["value"].startswith("@option:"):
            option = next((o for o in control["options"] if o.get("ref") == step["value"]), None)
            if not option: raise ValueError("Selected option reference is not observed.")
            step = {**step, "value": option["value"]}
        if step["action"] == "check_hidden":
            frame = self.frame(control)
            if control.get('boundRecord'):
                matches = [item for item in (await frame.evaluate(INVENTORY))["controls"] if item['name'] == control['rawName'] and item['role'] == control['role']]
                if not matches: return
                if len(matches) != 1: raise ValueError('Hidden assertion target is not unique.')
                locator = frame.locator(matches[0]['selector'])
            else:
                locator = frame.locator(control['selector'])
            if await locator.count() > 1: raise ValueError("Hidden assertion target is not unique.")
            await expect(locator).to_be_hidden()
            return
        locator, live = await self.locate(control)
        if inspection_intent is not None:
            self.authorize_step(step, live, inspection_intent)
        errors = step_errors(step, live)
        if errors:
            raise ValueError(" ".join(errors))
        action, value = step["action"], step["value"]
        if action not in ASSERTIONS and self.before_dispatch: await self.before_dispatch()
        if action not in ASSERTIONS: self.arm_step(step, live)
        if action == "click": await locator.click()
        elif action == "type": await locator.fill(value)
        elif action == "clear": await locator.fill("")
        elif action == "select":
            option = next(o for o in live["options"] if value in (o["value"], o["label"]))
            await locator.select_option(value=option["value"])
        elif action == "set_range":
            from decimal import Decimal
            minimum = Decimal(live["constraints"].get("min", "0")); increment = Decimal(live["constraints"].get("step", "1"))
            count = int((Decimal(value) - minimum) / increment)
            if count > 1000: raise ValueError("Range requires too many keyboard steps.")
            await locator.press("Home")
            for _ in range(count): await locator.press("ArrowRight")
        elif action == "check": await locator.check()
        elif action == "uncheck": await locator.uncheck()
        elif action == "press": await locator.press(value)
        elif action == "hover": await locator.hover()
        elif action == "check_visible": await expect(locator).to_be_visible()
        elif action == "check_hidden": await expect(locator).to_be_hidden()
        elif action == "check_text": await expect(locator).to_have_text(value)
        elif action == "check_contains": await expect(locator).to_contain_text(value)
        elif action == "check_value": await expect(locator).to_have_value(value)
        elif action == "check_enabled": await expect(locator).to_be_enabled()
        elif action == "check_disabled": await expect(locator).to_be_disabled()
        elif action == "check_checked": await expect(locator).to_be_checked()
        elif action == "check_unchecked": await expect(locator).not_to_be_checked()
        elif action in {"check_valid", "check_invalid"}:
            valid = await locator.evaluate("el=>el.checkValidity()")
            if valid != (action == "check_valid"): raise AssertionError("Native validity did not match the expected outcome.")
        else: raise ValueError("Unsupported grounded action.")
