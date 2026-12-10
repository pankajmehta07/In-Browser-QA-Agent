import json
import os
import time
import unittest
from unittest.mock import AsyncMock, patch
import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa


class HostedIdentityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        self.jwk.update(kid='one', use='sig', alg='RS256')
        self.environment = {'ENABLE_HOSTED_IDENTITY': 'true', 'OIDC_ISSUER': 'https://identity.example/',
            'OIDC_JWKS_URL': 'https://identity.example/keys', 'OIDC_AUDIENCE': 'browserqa', 'HOSTED_TEAM_ID': 'team-one',
            'JOB_SCOPE': 'team-one', 'AI_USAGE_SCOPE': 'team-one', 'SESSION_SCOPE': 'team-one'}

    def token(self, **changes):
        claims = {'iss': self.environment['OIDC_ISSUER'], 'aud': 'browserqa', 'sub': 'person', 'client_id': 'bff', 'jti': 'unique',
                  'iat': int(time.time()), 'exp': int(time.time()) + 300, 'tenant_id': 'team-one', 'roles': ['viewer'], **changes}
        return jwt.encode(claims, self.key, algorithm='RS256', headers={'kid': 'one', 'typ': 'at+jwt'})

    async def test_signed_access_token_fixed_issuer_audience_team_and_role(self):
        from core.hosted_identity import HostedVerifier, HostedSettings, IdentityError
        calls = []
        async def keys(request): calls.append(request); return httpx.Response(200, json={'keys': [self.jwk]})
        with patch.dict(os.environ, self.environment): settings = HostedSettings.from_env()
        verifier = HostedVerifier(settings, transport=httpx.MockTransport(keys))
        principal = await verifier.verify(self.token())
        self.assertEqual(principal['role'], 'viewer'); self.assertEqual(principal['team'], 'team-one')
        self.assertNotIn('person', str(principal))
        for changes in ({'tenant_id': 'other'}, {'aud': 'other'}, {'iss': 'https://other.example/'}, {'exp': 1}, {'roles': ['unknown']}):
            with self.assertRaises(IdentityError): await verifier.verify(self.token(**changes))
        self.assertEqual(len(calls), 1)
        bad = jwt.encode({'sub': 'person'}, 'test-only-long-hmac-secret' * 3, algorithm='HS256', headers={'kid': 'one', 'typ': 'at+jwt'})
        with self.assertRaises(IdentityError): await verifier.verify(bad)

    async def test_role_policy_denies_execution_for_editors_and_debug_artifacts_for_viewers(self):
        from core.hosted_identity import permitted
        self.assertTrue(permitted('viewer', 'GET', '/compat/tests'))
        self.assertFalse(permitted('viewer', 'GET', '/artifacts/one/trace'))
        self.assertTrue(permitted('editor', 'POST', '/compat/tests'))
        self.assertFalse(permitted('editor', 'POST', '/jobs'))
        self.assertTrue(permitted('executor', 'POST', '/jobs'))
        self.assertFalse(permitted('executor', 'POST', '/imports/one/apply'))
        self.assertTrue(permitted('admin', 'POST', '/imports/one/apply'))

    async def test_unknown_key_refresh_is_bounded_and_redirects_are_not_followed(self):
        from core.hosted_identity import HostedVerifier, HostedSettings, IdentityError
        with patch.dict(os.environ, self.environment): settings = HostedSettings.from_env()
        calls = []
        async def keys(request): calls.append(request); return httpx.Response(302, headers={'Location': 'https://other.example/keys'})
        verifier = HostedVerifier(settings, transport=httpx.MockTransport(keys))
        with self.assertRaises(IdentityError): await verifier.verify(self.token())
        with self.assertRaises(IdentityError): await verifier.verify(self.token())
        self.assertEqual(len(calls), 1)
