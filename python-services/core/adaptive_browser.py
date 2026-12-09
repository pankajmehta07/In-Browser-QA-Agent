"""Fresh semantic observation and one-use exact-body dispatch over pinned transport."""

import json
import hashlib
import time
from urllib.parse import parse_qsl, urlsplit
import httpx

from core.adaptive_policy import Authorization, action_reason, request_rule
from core.agent_browser import BrowserObserver, INVENTORY, DiscoveryPolicy, StaleControlError
from core.agent_contracts import digest, public_url
from core.site_scan import ScanPolicy, ScanBlocked, PinnedGateway, url_parts

ADAPTIVE_INVENTORY = INVENTORY.replace('name:name(el), unnamed:', '''
    formAction:el.form?.action||'', formMethod:el.form?.method||'',
    searchForm:!!el.closest('form[role=search]')||!!el.form?.querySelector('input[type=search]'),
    containerName:(()=>{const p=el.parentElement?.closest('form,dialog,[role=dialog],[role=region]');return p?(p.getAttribute('aria-label')||p.querySelector('h1,h2,h3,legend')?.textContent||'').trim():''})(),
    description:(el.getAttribute('aria-describedby')||'').split(/\\s+/).map(id=>document.getElementById(id)?.textContent||'').join(' ').trim().slice(0,200),
    name:name(el), unnamed:''')


class ScopedPolicy(ScanPolicy):
    def __init__(self, target, scope):
        base = DiscoveryPolicy.from_env(target)
        super().__init__(target, base.allow_loopback)
        object.__setattr__(self, 'scope', scope)

    def destination(self, value, base):
        from urllib.parse import urljoin
        absolute = urljoin(base, value)
        _, where = url_parts(absolute)
        if where not in self.scope.navigationOrigins + self.scope.apiOrigins:
            raise ScanBlocked('scope_expansion_required')
        return ScanPolicy(where).destination(absolute, base)


class ScopedGateway(PinnedGateway):
    def __init__(self, policy, options, *, client):
        super().__init__(policy, options, client=client)
        self.armed = None
        self.receipts = []
        self.responses = []

    async def exchange(self, url, method, payload=None, cookie=None, raw=None, content_type=None):
        url = self.policy.destination(url, self.policy.target)
        if self.requests >= self.options.max_requests or time.monotonic() >= self.deadline:
            raise ScanBlocked('request_or_time_limit')
        self.requests += 1
        address = await self.policy.pinned_address(url)
        parts, base = url_parts(url)
        headers = {'Host': urlsplit(base).netloc, 'Accept': '*/*', 'User-Agent': 'BrowserQA-Scoped-Testing/1'}
        if method == 'POST': headers['Content-Type'] = content_type
        request = self.client.build_request(method, httpx.URL(url).copy_with(host=address), headers=headers,
            content=raw.encode() if method == 'POST' else None, extensions={'sni_hostname': parts.hostname.encode('idna')})
        request.headers.pop('cookie', None); request.headers.pop('authorization', None)
        if cookie and base == url_parts(self.policy.target)[1]: request.headers['cookie'] = cookie
        response = await self.client.send(request, stream=True, follow_redirects=False)
        self.responses = [*self.responses, {'url': public_url(url), 'method': method, 'status': response.status_code}][-100:]
        try:
            if response.headers.get('content-disposition', '').lower().startswith('attachment'):
                raise ScanBlocked('download_blocked')
            safe = {key: value for key, value in response.headers.items() if key.lower() in {
                'content-type', 'content-security-policy', 'x-content-type-options', 'x-frame-options'}}
            if 300 <= response.status_code < 400 and response.status_code != 304:
                if method == 'POST': raise ScanBlocked('post_redirect_outcome_uncertain')
                safe['location'] = self.policy.destination(response.headers.get('location', ''), url)
                if not response.headers.get('location'): raise ScanBlocked('malformed_redirect')
            chunks = []
            async for chunk in response.aiter_bytes():
                self.bytes += len(chunk)
                if self.bytes > self.options.max_bytes: raise ScanBlocked('byte_limit')
                chunks.append(chunk)
            body = b''.join(chunks)
            if method == 'POST':
                # A response is execution evidence, not proof of fixture ownership.
                self.receipts.append({'endpoint': public_url(url), 'status': response.status_code,
                    'requestDigest': digest(payload), 'responseDigest': hashlib.sha256(body).hexdigest(), 'ownershipEstablished': False})
            return response.status_code, safe, body
        finally:
            await response.aclose()

    async def route(self, route, page):
        request, scope = route.request, self.policy.scope
        try:
            scope.approve(self.policy.target)
            url = self.policy.destination(request.url, self.policy.target)
            allowed = scope.navigationOrigins if request.resource_type == 'document' else scope.navigationOrigins + scope.apiOrigins
            if url_parts(url)[1] not in allowed: raise ScanBlocked('dependency_not_authorized')
            if request.is_navigation_request() and request.frame.page != page: raise ScanBlocked('popup_blocked')
            payload, raw, kind = None, None, None
            if request.method == 'POST':
                if not self.armed or self.armed != public_url(url): raise ScanBlocked('unarmed_post')
                self.armed = None  # Consume before DNS/transport, including failures.
                raw = request.post_data or ''
                if len(raw.encode()) > 16384: raise ScanBlocked('request_body_limit')
                kind = request.headers.get('content-type', '').split(';')[0]
                if kind == 'application/json': payload = json.loads(raw)
                elif kind == 'application/x-www-form-urlencoded':
                    fields = parse_qsl(raw, keep_blank_values=True)
                    if len(dict(fields)) != len(fields): raise ScanBlocked('duplicate_request_fields')
                    payload = dict(fields)
                else: raise ScanBlocked('unsupported_request_body')
                if not (request_rule(scope, url, 'POST', payload) or request_rule(scope, url, 'POST', payload, write=True)):
                    raise ScanBlocked('exact_request_not_authorized')
            elif request.method not in {'GET', 'HEAD'}: raise ScanBlocked('write_method_blocked')
            initial = url
            headers = await request.all_headers()
            cookie = headers.get('cookie') if scope.useSavedSession else None
            for hop in range(11):
                status, safe, body = await self.exchange(url, request.method, payload,
                    cookie if url_parts(url)[1] == url_parts(initial)[1] else None, raw, kind)
                if 'location' not in safe: break
                if hop == 10: raise ScanBlocked('redirect_limit')
                url = safe['location']
                if url_parts(url)[1] not in allowed: raise ScanBlocked('redirect_not_authorized')
            if url != initial:
                if request.resource_type != 'document' or request.frame != page.main_frame:
                    raise ScanBlocked('resource_redirect_unsupported')
                self.document_redirect = url
                await route.fulfill(status=200, content_type='text/html', body='<title>Redirect inspection</title>')
            else:
                await route.fulfill(status=status, headers=safe, body=body)
        except (ScanBlocked, ValueError, TypeError, RecursionError, OverflowError) as error:
            self.record_block(str(error) if isinstance(error, ScanBlocked) else 'invalid_request_body')
            await route.abort('blockedbyclient')
        except (httpx.HTTPError, OSError):
            self.record_block('transport_unavailable'); await route.abort('failed')


class AdaptiveBrowser(BrowserObserver):
    inventory_script = ADAPTIVE_INVENTORY
    def __init__(self, target, *, authorization, options=None, before_dispatch=None, saved_state=None):
        self.authorization = Authorization.model_validate(authorization).approve(target)
        self.saved_state = saved_state
        super().__init__(target, options=options, before_dispatch=before_dispatch)

    def transport_policy(self): return ScopedPolicy(self.target, self.authorization)

    def transport_gateway(self, policy, limits): return ScopedGateway(policy, limits, client=self.client)

    def context_options(self):
        options = super().context_options()
        if self.saved_state is not None:
            from core.target_sessions import validate_state, canonical_origin
            if not self.authorization.useSavedSession: raise ValueError('Saved authentication is not authorized.')
            options['storage_state'] = validate_state(self.saved_state, canonical_origin(self.target))
        return options

    def frame_allowed(self, frame):
        try: return url_parts(frame.url)[1] in self.authorization.navigationOrigins
        except ValueError: return False

    async def locate(self, control):
        locator, live = await super().locate(control)
        if any(control.get(key) != live.get(key) for key in ('formAction', 'formMethod')):
            raise StaleControlError('Live form permission contract changed before dispatch.')
        return locator, live

    def authorize_step(self, step, live, intent):
        self.authorization.approve(self.target)  # Live operator revocation remains effective.
        reason = action_reason(self.authorization, step, live, self.target)
        if reason != 'allowed': raise ValueError(reason)

    def arm_step(self, step, live):
        if live.get('inForm') and (live.get('submit') and step['action'] == 'click' or step['action'] == 'press' and step['value'] == 'Enter'):
            self.gateway.armed = public_url(live.get('formAction', ''))

    async def act(self, step, control, *, inspection_intent='adaptive'):
        try: return await super().act(step, control, inspection_intent=inspection_intent)
        finally: self.gateway.armed = None

    async def _sample(self):
        observation = await super()._sample()
        observation['observationVersion'] = 4
        permissions = [{key: control.get(key) for key in ('formAction', 'formMethod', 'containerName')} for control in observation['controls']]
        observation['id'] = digest({'format': 'adaptive-observation-v1', 'snapshot': observation['id'],
            'permissions': permissions})[:24]
        observation['structuralKey'] = digest([observation['structuralKey'], permissions])[:24]
        for index, control in enumerate(observation['controls']):
            control['id'] = digest([observation['id'], index])[:24]
            control['observationVersion'] = 4
            for number, option in enumerate(control.get('options', [])):
                option['ref'] = '@option:' + digest([control['id'], number])[:16]
        return observation
