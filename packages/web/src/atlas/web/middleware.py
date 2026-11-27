"""The FastAPI middleware implementing Atlas response, context and CORS rules."""

from __future__ import annotations

import inspect
import json
from fnmatch import fnmatch
from typing import Any

from fastapi import HTTPException, Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse, Response as StarletteResponse, StreamingResponse

from atlas.common.ctx import AtlasContext, WebContextHolder
from atlas.common.exception import AtlasException, UnauthorizedException
from atlas.common.web import ErrorCodes, Response
from .context import WebContextFactory
from .options import AuthRule, WebOptions


def _enabled(value: bool) -> bool:
    return bool(value)


def _path_excluded(path: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if not pattern:
            continue
        if pattern.endswith("/**") and path.startswith(pattern[:-2]):
            return True
        if pattern.endswith("*") and path.startswith(pattern[:-1]):
            return True
        if pattern.startswith("*.") and fnmatch(path, pattern):
            return True
        if path == pattern:
            return True
    return False


def _origin_allowed(origin: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if pattern == "*" or pattern == origin:
            return True
        if pattern.startswith("*.") and origin.split("://")[-1].endswith(pattern[1:]):
            return True
    return False


def _already_response(body: bytes) -> bool:
    try:
        value = json.loads(body)
    except (TypeError, ValueError):
        return False
    return isinstance(value, dict) and "code" in value and ("msg" in value or "data" in value)


def _response_data(body: bytes, content_type: str) -> Any:
    if "json" in content_type:
        try:
            return json.loads(body)
        except (TypeError, ValueError):
            pass
    return body.decode("utf-8", errors="replace")


class AtlasMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, options: WebOptions):
        super().__init__(app)
        self.options = options
        self.factory = WebContextFactory(options, options.context_provider, options.context_loaders, options.context_customizers)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> StarletteResponse:
        if not self.options.enabled:
            return await call_next(request)
        origin = request.headers.get("origin", "")
        if self.options.cors.enabled and request.method == "OPTIONS":
            response = StarletteResponse(status_code=204)
            self._cors(response, origin, request)
            return response
        context = None
        try:
            context = await self.factory.create(request)
            if (
                self.options.auth.enabled
                and self.options.auth.required_by_default
                and request.method != "OPTIONS"
                and not _path_excluded(request.url.path, self.options.auth.excluded_patterns)
                and not (context.uid or "").strip()
            ):
                response = self._failure(UnauthorizedException("Unauthorized"))
            else:
                response = await call_next(request)
        except HTTPException as error:
            if error.status_code == 404:
                response = JSONResponse(Response.failure(404, "Not found").model_dump(exclude_none=True), status_code=404)
            else:
                response = JSONResponse(Response.failure(error.status_code, str(error.detail)).model_dump(exclude_none=True), status_code=error.status_code)
        except AtlasException as error:
            response = self._failure(error)
        except Exception as error:
            response = await self._resolve_error(request, error)
        finally:
            WebContextHolder.clear()
        response = await self._wrap(request, response)
        if self.options.cors.enabled:
            self._cors(response, origin, request)
        return response

    def _failure(self, error: AtlasException) -> JSONResponse:
        return JSONResponse(error.response().model_dump(exclude_none=True), status_code=200)

    async def _resolve_error(self, request: Request, error: Exception) -> JSONResponse:
        from .mvc import ExceptionResponse
        for resolver in self.options.error_resolvers:
            action = resolver.resolve if hasattr(resolver, "resolve") else resolver
            result = action(error, request)
            if inspect.isawaitable(result):
                result = await result
            if result is not None:
                if isinstance(result, ExceptionResponse):
                    return JSONResponse(result.body().model_dump(exclude_none=True), status_code=result.http_status)
                if isinstance(result, Response):
                    return JSONResponse(result.model_dump(exclude_none=True), status_code=200)
                if isinstance(result, tuple) and len(result) == 2:
                    status, envelope = result
                    return JSONResponse(envelope.model_dump(exclude_none=True), status_code=status)
        message = str(error) or "Internal server error"
        return JSONResponse(Response.failure(ErrorCodes.SYSTEM_ERROR, message).model_dump(exclude_none=True), status_code=200)

    async def _wrap(self, request: Request, response: StarletteResponse) -> StarletteResponse:
        if not self.options.response.wrap or isinstance(response, StreamingResponse):
            return response
        if response.status_code == 404:
            return JSONResponse(Response.failure(404, "Not found").model_dump(exclude_none=True), status_code=404)
        if response.status_code < 200 or response.status_code >= 300:
            return response
        if _path_excluded(request.url.path, self.options.response.not_wrap):
            return response
        content_type = response.headers.get("content-type", "")
        if "text/event-stream" in content_type or "octet-stream" in content_type:
            return response
        if hasattr(response, "body_iterator"):
            body = b"".join([chunk async for chunk in response.body_iterator])
        else:
            body = response.body or b""
        if not body or _already_response(body):
            return StarletteResponse(body, status_code=response.status_code, headers=dict(response.headers), media_type=content_type or None)
        wrapped = Response.success(_response_data(body, content_type))
        headers = dict(response.headers)
        headers.pop("content-length", None)
        headers["content-type"] = "application/json"
        return JSONResponse(wrapped.model_dump(exclude_none=True), status_code=response.status_code, headers=headers)

    @staticmethod
    def _cors(response: StarletteResponse, origin: str, request: Request) -> None:
        options = request.app.state.atlas_web.options.cors if hasattr(request.app.state, "atlas_web") else None
        if options is None or not origin or not _origin_allowed(origin, options.allowed_origin_patterns):
            return
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = ", ".join(options.allowed_methods)
        requested = request.headers.get("access-control-request-headers", "")
        response.headers["Access-Control-Allow-Headers"] = requested if "*" in options.allowed_headers and requested else ", ".join(options.allowed_headers)
        response.headers["Access-Control-Expose-Headers"] = ", ".join(options.exposed_headers)
        if options.allow_credentials:
            response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Max-Age"] = str(options.max_age)


async def authorize(request: Request, options: WebOptions, rule: AuthRule) -> AtlasContext:
    context = getattr(request.state, "atlas_context", None) or WebContextHolder.current()
    if context is None or not (context.uid or "").strip():
        raise UnauthorizedException("Unauthorized")
    if rule.domains and context.domain not in rule.domains:
        raise UnauthorizedException("Invalid domain visit")
    if rule.permissions:
        checker = options.permission_checker
        allowed = False
        if checker is not None:
            action = checker.is_permitted if hasattr(checker, "is_permitted") else checker
            allowed = action(context, list(rule.permissions))
            if inspect.isawaitable(allowed):
                allowed = await allowed
        if not allowed:
            raise UnauthorizedException("No permission")
    return context

