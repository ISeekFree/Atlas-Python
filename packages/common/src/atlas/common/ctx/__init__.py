"""Transport-neutral Atlas request context and extension points."""

from __future__ import annotations

import inspect
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Protocol


class WebContextRequest(Protocol):
    def header(self, name: str) -> str | None: ...

    def parameter(self, name: str) -> str | None: ...

    def remote_ip(self) -> str | None: ...

    def method(self) -> str | None: ...

    def path(self) -> str | None: ...


@dataclass
class AtlasContext:
    uid: str | None = None
    ip: str | None = None
    os: str | None = None
    os_version: str | None = None
    language: str | None = None
    area: str | None = None
    domain: str | None = None
    session: str | None = None
    expired_at: datetime | None = None
    app_version: str | None = None
    app_tag: str | None = None
    simply_args: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)

    def is_ios(self) -> bool:
        info = f"{self.os or ''}/{self.os_version or ''}".lower()
        return any(value in info for value in ("iphone", "ipad", "ipod", "ios"))

    def is_android(self) -> bool:
        return "android" in f"{self.os or ''}/{self.os_version or ''}".lower()

    def is_pc(self) -> bool:
        return not self.is_ios() and not self.is_android()

    def get_attribute(self, key: str, expected_type: type[Any] | None = None, default: Any = None) -> Any:
        if expected_type is not None and not isinstance(expected_type, type):
            default, expected_type = expected_type, None
        value = self.attributes.get(key, default)
        if expected_type is not None and not isinstance(value, expected_type):
            return default
        return value

    def set_attribute(self, key: str, value: Any) -> None:
        if not key or not key.strip():
            return
        if value is None:
            self.attributes.pop(key, None)
        else:
            self.attributes[key] = value

    def copy_to(self, target: "AtlasContext") -> "AtlasContext":
        if target is self:
            return target
        for name in (
            "uid", "ip", "os", "os_version", "language", "area", "domain",
            "session", "expired_at", "app_version", "app_tag", "simply_args",
        ):
            setattr(target, name, getattr(self, name))
        target.attributes.update(self.attributes)
        return target


@dataclass
class WebContext(AtlasContext):
    request: Any = field(default=None, repr=False)
    response: Any = field(default=None, repr=False)

    def server_name(self) -> str:
        if self.request is None:
            return ""
        host = self.request.url.hostname or ""
        port = self.request.url.port
        if port and port not in (80, 443):
            return f"{host}:{port}"
        return host

    def copy_to(self, target: "AtlasContext") -> "AtlasContext":
        super().copy_to(target)
        if isinstance(target, WebContext):
            target.request = self.request
            target.response = self.response
        return target


@dataclass
class WebsocketContext(AtlasContext):
    session_id: str | None = None

    ATTRIBUTE = "atlas.websocket.context"

    @classmethod
    def attach(cls, attributes: dict[str, Any] | None, context: AtlasContext | None) -> None:
        if attributes is not None and context is not None:
            attributes[cls.ATTRIBUTE] = context

    @classmethod
    def current(cls, attributes: dict[str, Any] | None) -> AtlasContext | None:
        value = (attributes or {}).get(cls.ATTRIBUTE)
        return value if isinstance(value, AtlasContext) else None

    @classmethod
    async def call_with(cls, attributes: dict[str, Any] | None, action: Callable[[], Any]) -> Any:
        context = cls.current(attributes)
        if context is None:
            result = action()
            return await result if inspect.isawaitable(result) else result
        return await WebContextHolder.call_with(context, action)


class WebContextLoader(Protocol):
    def load(self, context: AtlasContext, request: WebContextRequest) -> Any: ...


class WebContextProvider(Protocol):
    def create(self, request: WebContextRequest) -> WebContext: ...


class WebContextAuthorizer(Protocol):
    def is_permitted(self, context: AtlasContext, permissions: list[str]) -> Any: ...


_current_context: ContextVar[AtlasContext | None] = ContextVar("atlas_context", default=None)


class WebContextHolder:
    @staticmethod
    def current() -> AtlasContext | None:
        return _current_context.get()

    @staticmethod
    def set(context: AtlasContext | None) -> None:
        _current_context.set(context)

    @staticmethod
    def clear() -> None:
        _current_context.set(None)

    @staticmethod
    async def call_with(context: AtlasContext, action: Callable[[], Any]) -> Any:
        token = _current_context.set(context)
        try:
            result = action()
            return await result if inspect.isawaitable(result) else result
        finally:
            _current_context.reset(token)


@dataclass(frozen=True)
class AuthRequired:
    domains: tuple[str, ...] = ()
    perms: tuple[str, ...] = ()


class TokenResolver:
    DEFAULT_TOKEN_HEADERS = ("token", "Authorization", "accessToken")
    DEFAULT_ADMIN_TOKEN_HEADERS = ("adminToken",)

    @dataclass(frozen=True)
    class Token:
        value: str
        admin: bool = False

        @property
        def is_present(self) -> bool:
            return bool(self.value and self.value.strip())

        def isPresent(self) -> bool:
            return self.is_present

    @staticmethod
    def strip_bearer(token: str | None) -> str | None:
        if token is None:
            return None
        value = token.strip()
        return value[7:].strip() if value[:7].lower() == "bearer " else value

    @classmethod
    def resolve(
        cls,
        request: WebContextRequest | None,
        admin_headers: list[str] | tuple[str, ...] | None = None,
        token_headers: list[str] | tuple[str, ...] | None = None,
    ) -> "TokenResolver.Token | None":
        if request is None:
            return None
        for name in admin_headers or cls.DEFAULT_ADMIN_TOKEN_HEADERS:
            value = request.header(name)
            if value and value.strip():
                return cls.Token(cls.strip_bearer(value) or "", True)
        for name in token_headers or cls.DEFAULT_TOKEN_HEADERS:
            value = request.header(name)
            if value and value.strip():
                return cls.Token(cls.strip_bearer(value) or "", False)
        return None

