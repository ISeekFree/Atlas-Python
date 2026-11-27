from __future__ import annotations

import unittest

import httpx

from atlas.auth import JwtCodec
from atlas.common import AtlasException, Response
from atlas.web import AtlasWeb, WebOptions, get_context
from demo.app import JWT_SECRET, app as demo_app


class AtlasWebE2ETest(unittest.IsolatedAsyncioTestCase):
    async def request(self, app, method: str, path: str, **kwargs):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            return await client.request(method, path, **kwargs)

    async def test_demo_public_and_context_customizer(self):
        response = await self.request(demo_app, "GET", "/demo/public", headers={"x-trace-id": "trace-1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"code": 0, "msg": "success", "data": {"ip": "127.0.0.1", "traceId": "trace-1"}})

    async def test_auth_domain_and_permission(self):
        missing = await self.request(demo_app, "GET", "/demo/me")
        self.assertEqual(missing.json()["code"], -94)
        token = JwtCodec.hmac(JWT_SECRET).encode({"uid": "u1", "domain": "app.demo", "perms": "demo:read"})
        authorized = await self.request(demo_app, "GET", "/demo/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(authorized.json(), {"code": 0, "msg": "success", "data": {"uid": "u1", "domain": "app.demo"}})

    async def test_exception_envelopes_and_not_found(self):
        business = await self.request(demo_app, "GET", "/demo/business")
        self.assertEqual(business.json(), {"code": -90, "msg": "business failure"})
        custom = await self.request(demo_app, "GET", "/demo/business/custom")
        self.assertEqual(custom.json(), {"code": -1001, "msg": "custom business failure"})
        missing = await self.request(demo_app, "GET", "/does-not-exist")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json(), {"code": 404, "msg": "Not found"})

    async def test_authenticated_stream_is_not_wrapped(self):
        token = JwtCodec.hmac(JWT_SECRET).encode({"uid": "u1", "domain": "app.demo"})
        response = await self.request(demo_app, "GET", "/demo/stream", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("uid:u1", response.text)
        self.assertIn("domain:app.demo", response.text)
        self.assertIn("text/event-stream", response.headers.get("content-type", ""))

    async def test_cors_preflight(self):
        response = await self.request(
            demo_app,
            "OPTIONS",
            "/demo/public",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Headers": "authorization"},
        )
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")
        self.assertEqual(response.headers["access-control-allow-headers"], "authorization")


class AtlasContractTest(unittest.TestCase):
    def test_response_omits_null_data(self):
        self.assertEqual(Response.failure(-7, "bad").model_dump(exclude_none=True), {"code": -7, "msg": "bad"})

    def test_jwt_rejects_expired(self):
        codec = JwtCodec.hmac("atlas-test-secret-0000000000000000")
        token = codec.encode({"uid": "u1", "exp": 1})
        self.assertIsNone(codec.try_verify(token))

