from __future__ import annotations

from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse

from atlas.auth import JwtCodec
from atlas.common import AtlasException, TokenResolver
from atlas.web import AtlasWeb, WebOptions, get_context


JWT_SECRET = "demo-sdk-dev-only-jwt-secret-change-me-0001"


def _context_loader(codec: JwtCodec):
    def load(context, request):
        token = TokenResolver.resolve(request)
        if token is None or not token.is_present:
            return
        claims = codec.try_verify(token.value)
        if not claims:
            return
        if claims.get("uid") is not None:
            context.uid = str(claims["uid"])
        if claims.get("domain") is not None:
            context.domain = str(claims["domain"])
        if claims.get("session") is not None:
            context.session = str(claims["session"])
        permissions = claims.get("perms", "")
        context.set_attribute("demoPermissions", {part.strip() for part in str(permissions).replace("|", ",").split(",") if part.strip()})
        context.set_attribute("demoAdmin", token.admin or bool(claims.get("admin")))
    return load


def _permission_checker(context, permissions):
    granted = context.get_attribute("demoPermissions", set())
    return all(permission in granted for permission in permissions)


def create_app() -> FastAPI:
    codec = JwtCodec.hmac(JWT_SECRET)
    options = WebOptions(
        context_loaders=[_context_loader(codec)],
        context_customizers=[lambda context, request: context.set_attribute("demoTraceId", request.headers.get("x-trace-id", ""))],
        permission_checker=_permission_checker,
    )
    sdk = AtlasWeb(options)
    app = FastAPI(title="AtlasPY Demo")
    sdk.install(app)

    @app.get("/demo/public")
    def public(context=Depends(get_context)):
        return {"ip": context.ip or "", "traceId": context.get_attribute("demoTraceId", "")}

    @app.get("/demo/me", dependencies=[sdk.require_auth(domains=("app.demo",), perms=("demo:read",))])
    def me(context=Depends(get_context)):
        return {"uid": context.uid, "domain": context.domain}

    @app.get("/demo/stream", dependencies=[sdk.require_auth(domains=("app.demo",))])
    async def stream(context=Depends(get_context)):
        async def events():
            yield f"uid:{context.uid}\n"
            yield f"domain:{context.domain}\n"
        return StreamingResponse(events(), media_type="text/event-stream")

    @app.get("/demo/error")
    def error():
        raise RuntimeError("boom")

    @app.get("/demo/business")
    def business():
        raise AtlasException("business failure")

    @app.get("/demo/business/custom")
    def custom_business():
        raise AtlasException.with_code(-1001, "custom business failure")

    return app


app = create_app()

