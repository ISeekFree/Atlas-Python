"""Public FastAPI SDK entry point."""

from __future__ import annotations

from fastapi import Depends, FastAPI, Request

from atlas.common.ctx import WebContext, WebContextHolder
from .middleware import AtlasMiddleware, authorize
from .options import AuthRule, WebOptions


class AtlasWeb:
    def __init__(self, options: WebOptions | None = None):
        self.options = options or WebOptions()

    def install(self, app: FastAPI) -> FastAPI:
        app.state.atlas_web = self
        app.add_middleware(AtlasMiddleware, options=self.options)
        return app

    def context(self, request: Request) -> WebContext:
        value = getattr(request.state, "atlas_context", None) or WebContextHolder.current()
        return value if isinstance(value, WebContext) else WebContext(request=request)

    def require_auth(self, domains: list[str] | tuple[str, ...] = (), perms: list[str] | tuple[str, ...] = ()):
        rule = AuthRule(tuple(domains), tuple(perms))

        async def dependency(request: Request):
            return await authorize(request, self.options, rule)

        return Depends(dependency)

    def resolve_auth_token(self, request: Request):
        from .context import WebRequest
        from atlas.common.ctx import TokenResolver
        return TokenResolver.resolve(WebRequest.from_request(request), self.options.auth.admin_token_headers, self.options.auth.token_headers)


WebSdk = AtlasWeb
SDK = AtlasWeb


def get_context(request: Request) -> WebContext:
    value = getattr(request.state, "atlas_context", None) or WebContextHolder.current()
    return value if isinstance(value, WebContext) else WebContext(request=request)


__all__ = ["AtlasWeb", "WebSdk", "SDK", "get_context"]
