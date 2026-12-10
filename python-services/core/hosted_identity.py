"""Optional fixed-team access-token verification; never token-selected storage."""
import asyncio
import hashlib
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
import httpx
import jwt


class IdentityError(ValueError):
    def __init__(self, status=401): self.status = status; super().__init__('Hosted identity is unavailable or not authorized.')


def hosted_enabled():
    value = os.getenv('ENABLE_HOSTED_IDENTITY', 'false').strip().lower()
    if value not in {'true', 'false'}: raise IdentityError(503)
    return value == 'true'


@dataclass(frozen=True)
class HostedSettings:
    issuer: str
    jwks: str
    audience: str
    team: str

    @classmethod
    def from_env(cls):
        values = [os.getenv(name, '') for name in ('OIDC_ISSUER', 'OIDC_JWKS_URL', 'OIDC_AUDIENCE', 'HOSTED_TEAM_ID')]
        issuer, jwks, audience, team = values
        try:
            first, second = urlsplit(issuer), urlsplit(jwks)
            if any(url.scheme != 'https' or not url.hostname or url.username or url.password or url.query or url.fragment for url in (first, second)): raise ValueError()
            if (first.hostname, first.port or 443) != (second.hostname, second.port or 443): raise ValueError()
            if not audience or len(audience) > 200 or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', team): raise ValueError()
            if any(os.getenv(name) != team for name in ('JOB_SCOPE', 'AI_USAGE_SCOPE', 'SESSION_SCOPE')): raise ValueError()
        except ValueError: raise IdentityError(503) from None
        return cls(*values)


class HostedVerifier:
    def __init__(self, settings, transport=None):
        self.settings, self.transport = settings, transport
        self.keys, self.fetched, self.attempted, self.lock = {}, -1000, -1000, asyncio.Lock()

    async def key(self, kid):
        async with self.lock:
            now = time.monotonic()
            if now - self.fetched < 300 and kid in self.keys: return self.keys[kid]
            if now - self.attempted < 30: raise IdentityError(401 if now - self.fetched < 300 else 503)
            self.attempted = now
            try:
                async with httpx.AsyncClient(timeout=5, follow_redirects=False, trust_env=False, transport=self.transport) as client:
                    async with client.stream('GET', self.settings.jwks) as response:
                        if response.status_code != 200: raise ValueError()
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > 65536: raise ValueError()
                import json
                data = json.loads(content)
                if not isinstance(data.get('keys'), list) or len(data['keys']) > 50: raise ValueError()
                keys = {}
                for item in data['keys']:
                    if item.get('kty') != 'RSA' or item.get('use', 'sig') != 'sig' or item.get('alg', 'RS256') != 'RS256': continue
                    identifier = item.get('kid')
                    if not isinstance(identifier, str) or not 1 <= len(identifier) <= 200 or identifier in keys: raise ValueError()
                    key = jwt.PyJWK.from_dict(item, algorithm='RS256').key
                    if key.key_size < 2048: raise ValueError()
                    keys[identifier] = key
                self.keys, self.fetched = keys, now
            except Exception: raise IdentityError(503) from None
            if kid not in self.keys: raise IdentityError()
            return self.keys[kid]

    async def verify(self, token):
        try:
            if not isinstance(token, str) or len(token) > 16384: raise IdentityError()
            header = jwt.get_unverified_header(token)
            if header.get('alg') != 'RS256' or header.get('typ') != 'at+jwt' or header.get('crit') or not isinstance(header.get('kid'), str) or not 1 <= len(header['kid']) <= 200: raise IdentityError()
            key = await self.key(header['kid'])
            claims = jwt.decode(token, key, algorithms=['RS256'], issuer=self.settings.issuer, audience=self.settings.audience,
                options={'require': ['iss', 'aud', 'sub', 'exp', 'iat', 'client_id', 'jti', 'tenant_id', 'roles'], 'strict_aud': True}, leeway=10)
            if claims['tenant_id'] != self.settings.team or type(claims['iat']) is not int or type(claims['exp']) is not int or not 0 < claims['exp'] - claims['iat'] <= 3600: raise IdentityError()
            if not all(isinstance(claims[name], str) and 1 <= len(claims[name]) <= 500 for name in ('sub', 'client_id', 'jti')): raise IdentityError()
            roles = claims['roles']
            if not isinstance(roles, list) or len(roles) > 10 or not all(isinstance(role, str) for role in roles): raise IdentityError()
            role = next((role for role in ('admin', 'executor', 'editor', 'viewer') if role in roles), None)
            if role is None: raise IdentityError(403)
            return {'team': self.settings.team, 'role': role, 'subjectHash': hashlib.sha256((self.settings.issuer + claims['sub']).encode()).hexdigest()[:24]}
        except IdentityError: raise
        except Exception: raise IdentityError() from None


def permitted(role, method, path):
    if role == 'admin': return True
    if path.startswith(('/artifacts', '/imports', '/sessions', '/approvals')) or 'screenshot' in path: return False
    if method == 'GET':
        return path in {'/identity', '/health/db', '/compat/health', '/compat/metrics'} or any(path == root or path.startswith(root + '/') for root in ('/compat/tests', '/compat/runs', '/tests', '/runs', '/jobs', '/page-agent', '/site-analysis', '/schedules'))
    if role == 'editor': return bool(method in {'POST', 'PUT', 'DELETE'} and re.fullmatch(r'/(compat/)?tests(/[a-fA-F0-9-]{36})?', path))
    if role == 'executor':
        return method == 'POST' and (path == '/jobs' or re.fullmatch(r'/jobs/[a-fA-F0-9-]{36}/(cancel|resume)', path) is not None
            or path == '/page-agent' or path.startswith('/site-analysis/') or re.fullmatch(r'/page-agent/[a-fA-F0-9-]{36}/(resume|recover|cases/[^/]+/(trial|adaptive))', path) is not None)
    return False


_verifier = None


def verifier():
    global _verifier
    settings = HostedSettings.from_env()
    if _verifier is None or _verifier.settings != settings: _verifier = HostedVerifier(settings)
    return _verifier


async def require_database_binding(team):
    from stores.db import get_pool
    try:
        pool = await get_pool()
        async with pool.connection() as connection:
            cursor = await connection.execute('SELECT team_id FROM hosted_database_binding WHERE singleton=TRUE')
            row = await cursor.fetchone()
            if row is None or row[0] != team: raise ValueError()
    except Exception: raise IdentityError(503) from None


async def hosted_gate(request, call_next):
    from fastapi.responses import JSONResponse
    if request.url.path == '/health': return await call_next(request)
    try:
        authorization = request.headers.get('authorization', '')
        if not authorization.startswith('Bearer '): raise IdentityError()
        principal = await verifier().verify(authorization[7:])
        await require_database_binding(principal['team'])
        if not permitted(principal['role'], request.method, request.url.path): raise IdentityError(403)
        request.state.identity = principal
    except IdentityError as error:
        return JSONResponse({'errorMessage': str(error)}, status_code=error.status,
            headers={'Cache-Control': 'no-store', 'WWW-Authenticate': 'Bearer'} if error.status == 401 else {'Cache-Control': 'no-store'})
    return await call_next(request)
