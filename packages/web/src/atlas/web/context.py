"""FastAPI request adapters and the shared Atlas context factory."""

from __future__ import annotations

import ipaddress
import inspect
from dataclasses import dataclass
from urllib.parse import parse_qs

from fastapi import Request

from atlas.common.ctx import AtlasContext, TokenResolver, WebContext, WebContextHolder


def resolve_client_ip(request: Request | None) -> str:
    if request is None:
        return ""
    headers = request.headers
    raw = next(
        (
            headers.get(name)
            for name in ("x-forwarded-for", "x-real-ip", "proxy-client-ip", "wl-proxy-client-ip")
            if headers.get(name)
        ),
        None,
    ) or (request.client.host if request.client else "")
    raw = raw.split(",", 1)[0].strip()
    if raw.startswith("[") and "]" in raw:
        raw = raw[1:].split("]", 1)[0]
    elif raw.count(":") == 1:
        host, port = raw.rsplit(":", 1)
        if port.isdigit():
            raw = host
    try:
        address = ipaddress.ip_address(raw)
        mapped = getattr(address, "ipv4_mapped", None)
        if mapped:
            return str(mapped)
        if address == ipaddress.ip_address("::1"):
            return "127.0.0.1"
    except ValueError:
        pass
    return raw


@dataclass
class WebRequest:
    request: Request | None = None
    _headers: dict[str, str] | None = None
    _query: dict[str, str] | None = None
    remote_address: str = ""
    request_method: str = ""
    request_path: str = ""

    @classmethod
    def from_request(cls, request: Request) -> "WebRequest":
        return cls(
            request=request,
            _headers={key.lower(): value for key, value in request.headers.items()},
            _query={key: values[0] for key, values in parse_qs(request.url.query, keep_blank_values=True).items()},
            remote_address=resolve_client_ip(request),
            request_method=request.method,
            request_path=request.url.path,
        )

    def header(self, name: str) -> str | None:
        return (self._headers or {}).get(name.lower())

    def parameter(self, name: str) -> str | None:
        return (self._query or {}).get(name)

    def remote_ip(self) -> str:
        return self.remote_address

    def method(self) -> str:
        return self.request_method

    def path(self) -> str:
        return self.request_path


class WebContextFactory:
    """Builds transport-neutral context values from an HTTP request."""

    def __init__(self, properties, provider=None, loaders=None, customizers=None):
        self.properties = properties
        self.provider = provider
        self.loaders = list(loaders or [])
        self.customizers = list(customizers or [])

    async def create(self, request: Request) -> WebContext:
        existing = WebContextHolder.current()
        if isinstance(existing, WebContext):
            return existing
        context_request = WebRequest.from_request(request)
        if self.provider is None:
            context = WebContext()
        elif hasattr(self.provider, "create"):
            context = self.provider.create(context_request)
        else:
            context = self.provider(context_request)
        if context is None:
            context = WebContext()
        context.request = request
        context.ip = context_request.remote_ip()
        context.os = request.headers.get("os")
        context.os_version = request.headers.get("osv")
        context.app_version = request.headers.get("av")
        context.app_tag = request.headers.get("appTag")
        context.simply_args = request.url.query
        self._normalize_locale(context, request)
        for loader in self.loaders:
            action = loader.load if hasattr(loader, "load") else loader
            value = action(context, context_request)
            if hasattr(value, "__await__"):
                await value
        for customizer in self.customizers:
            action = customizer.customize if hasattr(customizer, "customize") else customizer
            try:
                arity = len(inspect.signature(action).parameters)
            except (TypeError, ValueError):
                arity = 2
            value = action(context, request, None) if arity >= 3 else action(context, request)
            if hasattr(value, "__await__"):
                await value
        request.state.atlas_context = context
        WebContextHolder.set(context)
        return context

    def resolve_token(self, request: Request):
        return TokenResolver.resolve(
            WebRequest.from_request(request),
            getattr(self.properties.auth, "admin_token_headers", None),
            getattr(self.properties.auth, "token_headers", None),
        )

    @staticmethod
    def _normalize_locale(context: WebContext, request: Request) -> None:
        value = (request.headers.get("accept-language") or "en").split(",", 1)[0].strip()
        parts = value.replace("-", "_").split("_")
        context.language = parts[0].lower() if parts and parts[0] else "en"
        context.area = parts[1].lower() if len(parts) > 1 else ""


__all__ = ["WebRequest", "WebContextFactory", "resolve_client_ip"]
