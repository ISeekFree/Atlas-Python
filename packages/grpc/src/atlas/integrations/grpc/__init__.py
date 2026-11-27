"""gRPC client/server contracts shared with Atlas HTTP context loaders."""

from __future__ import annotations

import contextvars
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml

from atlas.common.ctx import AtlasContext, WebContextRequest


METADATA_AUTHORIZATION = "authorization"
METADATA_ACCESS_TOKEN = "accessToken"
METADATA_GRPC_TOKEN = "grpcToken"
METADATA_FORWARDED_FOR = "x-forwarded-for"
METADATA_REAL_IP = "x-real-ip"
GrpcMetadataKeys = type("GrpcMetadataKeys", (), {
    "AUTHORIZATION": METADATA_AUTHORIZATION,
    "ACCESS_TOKEN": METADATA_ACCESS_TOKEN,
    "GRPC_TOKEN": METADATA_GRPC_TOKEN,
    "FORWARDED_FOR": METADATA_FORWARDED_FOR,
    "REAL_IP": METADATA_REAL_IP,
    "X_FORWARDED_FOR": METADATA_FORWARDED_FOR,
    "X_REAL_IP": METADATA_REAL_IP,
})


class GrpcWebContextRequest:
    def __init__(self, metadata: Mapping[str, str | list[str]] | None = None, ip: str = "", method: str = "", path: str = ""):
        self.metadata = metadata or {}
        self.ip, self._method, self._path = ip, method, path

    def header(self, name: str) -> str | None:
        value = self.metadata.get(name.lower(), self.metadata.get(name))
        if isinstance(value, (list, tuple)): return next((item for item in value if str(item).strip()), None)
        return str(value) if value is not None else None
    def parameter(self, name: str) -> str | None: return None
    def remote_ip(self) -> str: return self.ip
    def method(self) -> str: return self._method
    def path(self) -> str: return self._path


_current: contextvars.ContextVar[AtlasContext | None] = contextvars.ContextVar("atlas_grpc_context", default=None)


class GrpcContext:
    @classmethod
    def current(cls) -> AtlasContext | None: return _current.get()
    @classmethod
    def attach(cls, context: AtlasContext, atlas_context: AtlasContext | None = None):
        return _current.set(atlas_context if atlas_context is not None else context)
    @classmethod
    def detach(cls, token): _current.reset(token)


def with_context(context: Any, atlas_context: AtlasContext) -> Any:
    token = _current.set(atlas_context)
    try:
        value = context() if callable(context) else context
        return value
    finally:
        _current.reset(token)


@dataclass
class GrpcServerOptions:
    enabled: bool = True
    host: str = "127.0.0.1"
    port: int = 9090
    reflection_enabled: bool = True
    health_enabled: bool = True

    @property
    def address(self): return f"{self.host}:{self.port}"


@dataclass
class GrpcChannelOptions:
    target: str = ""
    plaintext: bool = True
    max_inbound_message_size: int | None = None
    dial_timeout: float = 0.0


@dataclass
class GrpcClientOptions:
    enabled: bool = True
    channels: dict[str, GrpcChannelOptions] = field(default_factory=dict)
    unary_interceptors: list[Any] = field(default_factory=list)
    stream_interceptors: list[Any] = field(default_factory=list)


@dataclass
class GrpcOptions:
    server: GrpcServerOptions = field(default_factory=GrpcServerOptions)
    client: GrpcClientOptions = field(default_factory=GrpcClientOptions)


def _convert(data: Mapping[str, Any], cls):
    normalized = {str(k).replace("-", "_"): v for k, v in data.items()}
    if cls is GrpcOptions:
        return cls(
            server=_convert(normalized.get("server", {}), GrpcServerOptions),
            client=_convert(normalized.get("client", {}), GrpcClientOptions),
        )
    if cls is GrpcClientOptions:
        normalized["channels"] = {name: _convert(value, GrpcChannelOptions) for name, value in (normalized.get("channels") or {}).items()}
    return cls(**{k: normalized[k] for k in cls.__dataclass_fields__ if k in normalized})


def parse_config(data: str | bytes | Mapping[str, Any]) -> GrpcOptions:
    raw = data.decode() if isinstance(data, bytes) else data
    if isinstance(data, Mapping):
        document = dict(data)
    else:
        document = yaml.safe_load(re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*|)(?::([^}]*))?\}", lambda m: os.environ.get(m.group(1), m.group(2) or "") if m.group(1) else (m.group(2) or ""), raw)) or {}
    if "framework" in document:
        if "grpc" not in document["framework"]: raise ValueError("parse grpc config: framework.grpc section is missing")
        document = document["framework"]["grpc"]
    return _convert(document, GrpcOptions)


def load_config(path: str | Path) -> GrpcOptions: return parse_config(Path(path).read_text())


class ChannelFactory:
    def __init__(self, options: GrpcClientOptions): self.options, self.channels = options, {}
    def channel(self, name: str):
        if name in self.channels: return self.channels[name]
        config = self.options.channels.get(name)
        if config is None or not config.target: raise KeyError(f"missing framework.grpc.client.channels.{name}.target")
        try:
            import grpc
        except ImportError:
            channel = _UnavailableChannel(config.target)
        else:
            channel = grpc.insecure_channel(config.target) if config.plaintext else grpc.secure_channel(config.target, grpc.ssl_channel_credentials())
        self.channels[name] = channel
        return channel
    def close(self):
        for channel in self.channels.values():
            if hasattr(channel, "close"): channel.close()
        self.channels.clear()


class _UnavailableChannel:
    def __init__(self, target): self.target = target
    def unary_unary(self, *args, **kwargs): raise RuntimeError("grpcio is required for gRPC calls")
    def close(self): return None


class GrpcServerLifecycle:
    def __init__(self, options: GrpcServerOptions | None = None, services: list[Any] | None = None): self.options, self.services, self.server = options or GrpcServerOptions(), services or [], None
    def start(self):
        try: import grpc
        except ImportError: raise RuntimeError("grpcio is required for gRPC server")
        from concurrent.futures import ThreadPoolExecutor
        self.server = grpc.server(ThreadPoolExecutor(max_workers=10))
        for service in self.services:
            if hasattr(service, "add_to_server"): service.add_to_server(self.server)
        self.server.add_insecure_port(self.options.address)
        self.server.start()
        return self.server
    def stop(self, grace: float = 0):
        if self.server is not None: return self.server.stop(grace)
        return None
    def is_running(self): return self.server is not None


AtlasGrpcServerProperties = GrpcServerOptions
AtlasGrpcClientProperties = GrpcClientOptions
AtlasGrpcServerAutoConfiguration = GrpcServerLifecycle
AtlasGrpcClientAutoConfiguration = ChannelFactory if "ChannelFactory" in globals() else object


def GrpcService(cls=None, *, interceptors=()):
    def decorate(value):
        value.__atlas_grpc_service__ = True
        value.__atlas_grpc_interceptors__ = tuple(interceptors)
        return value
    return decorate(cls) if cls is not None else decorate


def GrpcClient(name: str):
    def decorate(value):
        value.__atlas_grpc_client__ = name
        return value
    return decorate


NewChannelFactory = ChannelFactory
LoadConfig = load_config
ParseConfig = parse_config

__all__ = ["GrpcContext", "GrpcWebContextRequest", "GrpcMetadataKeys", "GrpcServerOptions", "GrpcClientOptions", "GrpcChannelOptions", "GrpcOptions", "ChannelFactory", "NewChannelFactory", "GrpcServerLifecycle", "GrpcService", "GrpcClient", "AtlasGrpcServerProperties", "AtlasGrpcClientProperties", "AtlasGrpcServerAutoConfiguration", "AtlasGrpcClientAutoConfiguration", "parse_config", "load_config"]
