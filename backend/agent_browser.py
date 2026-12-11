"""Browser-owned references and bounded, same-origin observation for agent v2."""

import asyncio
import time
from urllib.parse import urlsplit, urljoin
from playwright.async_api import expect
from backend.browser_runtime import browser_session

from backend.agent_contracts import digest, public_url
from backend.agent_grounding import redacted, step_errors
from backend.target_policy import assert_target_allowed, assert_public_destination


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
    """An observed control no longer matches the live page. Raised before any interaction is performed."""


def origin(url):
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


class BrowserObserver:
    def __init__(self, target, *, storage_state=None, read_posts=(), readonly=True, headless=True):
        self.target, self.storage_state = target, storage_state
        self.read_posts, self.readonly, self.headless = set(read_posts), readonly, headless
        self.blocked, self.dialogs = [], []
        self.redirect_chains = {}
        self.playwright = self.browser = self.context = None

    async def __aenter__(self):
        await assert_target_allowed(self.target)
        self._browser_session = browser_session(headless=self.headless)
        try:
            self.browser = await self._browser_session.__aenter__()
            self.context = await self.browser.new_context(storage_state=self.storage_state, service_workers="block", accept_downloads=False)
            await self.context.route("**/*", self._guard)
            if hasattr(self.context, "route_web_socket"):
                await self.context.route_web_socket("**/*", lambda socket: socket.close())
            self.page = await self.context.new_page()
            # Context routing only sees the first request of a browser redirect chain.
            # Fetch interception also gates subsequent hops before they reach the wire.
            self.cdp = await self.context.new_cdp_session(self.page)
            self.cdp.on('Fetch.requestPaused', self._redirect_guard)
            await self.cdp.send('Fetch.enable', {'patterns': [{'urlPattern': '*', 'requestStage': 'Request'}]})
            self.page.set_default_timeout(4000)
            async def dismiss(dialog):
                self.dialogs.append({"type": dialog.type, "message": redacted(dialog.message)})
                await dialog.dismiss()
            self.page.on("dialog", dismiss)
            self.page.on("download", lambda download: asyncio.create_task(download.cancel()))
            self.context.on("page", lambda page: asyncio.create_task(page.close()) if page != self.page else None)
            await self.visit(self.target)
            return self
        except BaseException:
            await self.__aexit__(None, None, None)
            raise

    async def __aexit__(self, *_):
        try:
            if self.context:
                await self.context.close()
        finally:
            if getattr(self, '_browser_session', None):
                await self._browser_session.__aexit__(None, None, None)

    async def _guard(self, route):
        request = route.request
        reason = None
        try:
            if urlsplit(request.url).scheme not in {"http", "https"}:
                raise ValueError("unsupported_protocol")
            if urlsplit(request.url).username or urlsplit(request.url).password:
                raise ValueError('credentials_in_destination')
            asset = origin(request.url) != origin(self.target)
            if asset:
                if request.method != "GET" or request.resource_type not in {"stylesheet", "script", "image", "font", "media"}:
                    raise ValueError("cross_origin_blocked")
                await assert_public_destination(request.url)
            if self.readonly and request.method not in {"GET", "HEAD", "OPTIONS"} and not (
                request.method == "POST" and urlsplit(request.url).path in self.read_posts):
                raise ValueError("write_request_blocked")
            import os
            if os.getenv("OIDC_ISSUER") and not asset:
                await assert_public_destination(request.url)
            # Redirects must pass the same policy independently, never follow inside fetch().
            options = {"headers": {key: value for key, value in request.headers.items() if key.lower() not in {"cookie", "authorization", "proxy-authorization", "referer"}}} if asset else {}
            response = await route.fetch(max_redirects=0, timeout=15000, **options)
            headers = getattr(response, "headers", {})
            if "attachment" in headers.get("content-disposition", "").lower():
                raise ValueError("download_blocked")
            if 300 <= response.status < 400 and response.status != 304:
                if request.method not in {"GET", "HEAD"}:
                    raise ValueError("mutation_redirect_blocked")
                previous, hops = getattr(request, 'redirected_from', None), 1
                while previous:
                    hops += 1
                    previous = previous.redirected_from
                if hops > 10: raise ValueError("redirect_hop_limit")
                location = headers.get("location", "")
                if not location or any(ord(c) < 32 for c in location): raise ValueError("malformed_redirect")
                destination = urljoin(request.url, location)
                parts = urlsplit(destination)
                if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
                    raise ValueError("malformed_redirect")
                # Validate before issuing any request to the next destination.
                if origin(destination) != origin(request.url): raise ValueError("cross_origin_redirect_blocked")
                if asset or os.getenv("OIDC_ISSUER"): await assert_public_destination(destination)
                # Fulfill the checked redirect, not its final body: the browser retains
                # the real destination URL and subsequent hops pass the CDP guard.
            await route.fulfill(response=response)
            return
        except Exception as error:
            reason = str(error) if isinstance(error, ValueError) else "request_unavailable"
        self.blocked.append({"url": public_url(request.url), "reason": reason})
        await route.abort()

    async def _redirect_guard(self, event):
        request, identity = event['request'], event['requestId']
        network_id = event.get('networkId')
        previous = self.redirect_chains.get(event.get('redirectedRequestId')) or self.redirect_chains.get(network_id)
        method, url = request['method'], request['url']
        hops = previous['hops'] + 1 if previous else 0
        chain = {'hops': hops, 'method': previous['method'] if previous else method}
        self.redirect_chains[identity] = chain
        if network_id: self.redirect_chains[network_id] = chain
        try:
            # The first request is handled by the context route; later hops are not.
            if previous:
                import os
                parts = urlsplit(url)
                if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password:
                    raise ValueError('malformed_redirect')
                if hops > 10: raise ValueError('redirect_hop_limit')
                if chain['method'] not in {'GET', 'HEAD'} or method not in {'GET', 'HEAD'}:
                    raise ValueError('mutation_redirect_blocked')
                if origin(url) != origin(previous['url']): raise ValueError('cross_origin_redirect_blocked')
                if origin(url) != origin(self.target) or os.getenv('OIDC_ISSUER'):
                    await assert_public_destination(url)
            chain['url'] = url
            options = {'requestId': identity}
            if origin(url) != origin(self.target):
                options['headers'] = [{'name': k, 'value': v} for k, v in request.get('headers', {}).items()
                    if k.lower() not in {'cookie', 'authorization', 'proxy-authorization', 'referer'}]
            await self.cdp.send('Fetch.continueRequest', options)
        except Exception as error:
            self.blocked.append({'url': public_url(url), 'reason': str(error) if isinstance(error, ValueError) else 'request_unavailable'})
            try: await self.cdp.send('Fetch.failRequest', {'requestId': identity, 'errorReason': 'BlockedByClient'})
            except Exception: pass

    async def visit(self, url):
        if origin(url) != origin(self.target):
            raise ValueError("Navigation is outside the approved origin.")
        await self.page.goto(url, wait_until="domcontentloaded", timeout=20000)
        try:
            await self.page.wait_for_load_state("load", timeout=4000)
        except Exception:
            self.blocked.append({"url": public_url(url), "reason": "page_not_fully_loaded"})

    async def _sample(self):
        controls, counts = [], []
        for index, frame in enumerate(self.page.frames):
            if origin(frame.url) != origin(self.target):
                continue
            inventory = await frame.evaluate(INVENTORY)
            counts.append({"frame": index, **inventory["counts"]})
            for raw in inventory["controls"]:
                raw["observationVersion"] = 3
                raw.update(frameUrl=public_url(frame.url), frameRoute=digest(frame.url), frameName=frame.name, mainFrame=index == 0)
                raw["rawName"] = raw["name"]
                raw["rawRecord"] = raw["record"]
                raw["name"] = redacted(raw["name"])
                raw["record"] = redacted(raw["record"])
                raw["options"] = [{**o, "label": redacted(o["label"])} for o in raw["options"]]
                controls.append(raw)
        identity = [{key: c.get(key) for key in ("selector", "frameUrl", "frameName", "name", "role", "type", "required", "disabled", "readonly", "editable", "options", "dialog", "constraints", "checked", "selected", "expanded", "empty", "valid", "inForm", "formSelector", "navigation", "popup", "submit", "download")} for c in controls]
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
                "truncated": any(c["omittedByCap"] for c in counts), "observationMetadata": {"frames": counts}}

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
        fresh = (await frame.evaluate(INVENTORY))["controls"]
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
        if modern and any(matches[0].get(key) != control.get(key) for key in ('inForm', 'submit', 'download', 'formSelector')):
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

    async def act(self, step, control, *, inspection_intent=None):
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
            from backend.agent_inspection import inspection_allowed
            if not self.readonly or not inspection_allowed({**step, "inspectionIntent": inspection_intent}, live, self.target):
                raise ValueError("This interaction requires approval after rechecking the live DOM.")
        errors = step_errors(step, live)
        if errors:
            raise ValueError(" ".join(errors))
        action, value = step["action"], step["value"]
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
