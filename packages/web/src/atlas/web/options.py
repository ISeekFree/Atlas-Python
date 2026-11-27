"""FastAPI SDK options matching Atlas' ``framework.web`` properties."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class ResponseOptions:
    wrap: bool = True
    not_wrap: list[str] = field(default_factory=lambda: ["/actuator", "/metrics", "/healthz"])
    not_wrap_prefixes: list[str] | None = None

    def __post_init__(self):
        if self.not_wrap_prefixes is not None:
            self.not_wrap = self.not_wrap_prefixes


@dataclass
class CorsOptions:
    enabled: bool = True
    allowed_origin_patterns: list[str] = field(default_factory=lambda: ["*"])
    allowed_methods: list[str] = field(default_factory=lambda: ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
    allowed_headers: list[str] = field(default_factory=lambda: ["*"])
    exposed_headers: list[str] = field(default_factory=lambda: ["*"])
    allow_credentials: bool = False
    max_age: int = 1800
    path_pattern: str = "/**"


@dataclass
class AuthOptions:
    enabled: bool = True
    required_by_default: bool = False
    token_headers: list[str] = field(default_factory=lambda: ["token", "Authorization", "accessToken"])
    admin_token_headers: list[str] = field(default_factory=lambda: ["adminToken"])
    excluded_patterns: list[str] = field(default_factory=lambda: ["/favicon.ico", "*.css", "*.js", "*.png", "*.jpg", "*.jpeg"])
    jwt_secret: str | None = None
    jwt_algorithm: str = "HS256"


@dataclass
class WebOptions:
    enabled: bool = True
    response: ResponseOptions = field(default_factory=ResponseOptions)
    cors: CorsOptions = field(default_factory=CorsOptions)
    auth: AuthOptions = field(default_factory=AuthOptions)
    context_provider: Any = None
    context_loaders: list[Any] = field(default_factory=list)
    context_customizers: list[Any] = field(default_factory=list)
    permission_checker: Any = None
    error_resolvers: list[Any] = field(default_factory=list)

    @classmethod
    def from_mapping(cls, data: dict[str, Any]) -> "WebOptions":
        def normalized(value):
            return {str(key).replace("-", "_"): item for key, item in (value or {}).items()}
        raw = normalized(data)
        response = ResponseOptions(**{key: value for key, value in normalized(raw.get("response")).items() if key in {"wrap", "not_wrap", "not_wrap_prefixes"}})
        cors = CorsOptions(**{key: value for key, value in normalized(raw.get("cors")).items() if key in CorsOptions.__dataclass_fields__})
        auth_raw = normalized(raw.get("auth"))
        jwt_raw = normalized(auth_raw.pop("jwt", {}))
        if "secret" in jwt_raw: auth_raw["jwt_secret"] = jwt_raw["secret"]
        if "algorithm" in jwt_raw: auth_raw["jwt_algorithm"] = jwt_raw["algorithm"]
        auth = AuthOptions(**{key: value for key, value in auth_raw.items() if key in AuthOptions.__dataclass_fields__})
        values = {key: value for key, value in raw.items() if key == "enabled"}
        return cls(response=response, cors=cors, auth=auth, **values)


@dataclass(frozen=True)
class AuthRule:
    domains: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()


def domains(*values: str) -> Callable[[AuthRule], AuthRule]:
    return lambda rule: AuthRule(tuple(rule.domains) + values, rule.permissions)


def permissions(*values: str) -> Callable[[AuthRule], AuthRule]:
    return lambda rule: AuthRule(rule.domains, tuple(rule.permissions) + values)


__all__ = ["WebOptions", "ResponseOptions", "CorsOptions", "AuthOptions", "AuthRule", "domains", "permissions"]
