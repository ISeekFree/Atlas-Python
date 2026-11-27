"""Redis properties, client construction and key namespacing."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import yaml


_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*|)(?::([^}]*))?\}")


def _bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.lower() not in {"false", "0", "no", "off"}
    return bool(value)


def _expand(value: str) -> str:
    return _ENV.sub(lambda m: os.environ.get(m.group(1), m.group(2) or "") if m.group(1) else (m.group(2) or ""), value)


def _duration(value: Any, default: float = 0.0) -> float:
    if value is None: return default
    if isinstance(value, (int, float)): return float(value)
    text = str(value).strip().lower()
    match = re.fullmatch(r"(-?[0-9.]+)\s*(ms|s|m|h)?", text)
    if not match: raise ValueError(f"invalid duration: {value}")
    number = float(match.group(1))
    return number / 1000 if match.group(2) == "ms" else number * 60 if match.group(2) == "m" else number * 3600 if match.group(2) == "h" else number


@dataclass
class PoolOptions:
    enabled: bool = True
    max_active: int = 8
    max_idle: int = 8
    min_idle: int = 0
    max_wait: float = -0.001
    time_between_eviction_runs: float = -0.001


@dataclass
class SslOptions:
    enabled: bool = False
    verify_peer: bool = True
    start_tls: bool = False


@dataclass
class RedisOptions:
    enabled: bool = True
    key_prefix: str = ""
    host: str = "127.0.0.1"
    port: int = 6379
    database: int = 0
    username: str | None = None
    password: str | None = None
    client_name: str | None = None
    connect_timeout: float = 10.0
    timeout: float = 5.0
    shutdown_timeout: float = 0.1
    ssl: SslOptions = field(default_factory=SslOptions)
    pool: PoolOptions = field(default_factory=PoolOptions)
    # Compatibility aliases accepted by the Go/Java-style config readers.
    addr: str = ""
    pool_size: int = 0
    min_idle_conns: int = 0
    max_idle_conns: int = 0
    pool_timeout: float = 0.0
    dial_timeout: float = 0.0
    read_timeout: float = 0.0
    write_timeout: float = 0.0

    @property
    def address(self) -> str:
        return self.addr or f"{self.host}:{self.port}"

    def is_enabled(self) -> bool: return _bool(self.enabled, True)


def _options(data: Mapping[str, Any]) -> RedisOptions:
    raw = {str(k).replace("-", "_"): v for k, v in data.items()}
    ssl = {str(k).replace("-", "_"): v for k, v in (raw.get("ssl") or {}).items()}
    pool = {str(k).replace("-", "_"): v for k, v in (raw.get("pool") or {}).items()}
    for target in (raw, ssl, pool):
        for key, value in list(target.items()):
            if key.endswith("timeout") or key in {"max_wait", "time_between_eviction_runs"}:
                target[key] = _duration(value)
    raw["ssl"] = SslOptions(**{k: ssl[k] for k in ("enabled", "verify_peer", "start_tls") if k in ssl})
    raw["pool"] = PoolOptions(**{k: pool[k] for k in ("enabled", "max_active", "max_idle", "min_idle", "max_wait", "time_between_eviction_runs") if k in pool})
    return RedisOptions(**{k: raw[k] for k in RedisOptions.__dataclass_fields__ if k in raw})


def parse_config(data: str | bytes | Mapping[str, Any]) -> RedisOptions:
    document = dict(data) if isinstance(data, Mapping) else yaml.safe_load(_expand(data.decode() if isinstance(data, bytes) else data)) or {}
    if "framework" in document:
        if "redis" not in document["framework"]: raise ValueError("parse redis config: framework.redis section is missing")
        document = document["framework"]["redis"]
    if not isinstance(document, Mapping): raise ValueError("parse redis config: expected a mapping")
    return _options(document)


def load_config(path: str | Path) -> RedisOptions: return parse_config(Path(path).read_text())


class KeyBuilder:
    def __init__(self, prefix: str | RedisOptions = ""):
        self.prefix = (prefix.key_prefix if isinstance(prefix, RedisOptions) else prefix).strip()
    def of(self, key: str) -> str:
        if not self.prefix: return key
        return f"{self.prefix}{key}" if self.prefix.endswith(":") else f"{self.prefix}:{key}"
    build = of
    __call__ = of


class AtlasRedisKey(KeyBuilder):
    def __init__(self, properties: RedisOptions | str = ""):
        super().__init__(properties)


class InMemoryRedis:
    def __init__(self, options: RedisOptions): self.options, self.values = options, {}
    def ping(self): return True
    def set(self, key, value, *args, **kwargs): self.values[key] = value; return True
    def get(self, key): return self.values.get(key)
    def delete(self, *keys):
        count = 0
        for key in keys: count += int(self.values.pop(key, None) is not None)
        return count
    def exists(self, key): return int(key in self.values)
    def close(self): return None


def new_client(options: RedisOptions) -> Any:
    if not options.is_enabled(): raise RuntimeError("redis integration is disabled")
    try:
        import redis
    except ImportError:
        return InMemoryRedis(options)
    kwargs = {
        "host": options.host, "port": options.port, "db": options.database,
        "username": options.username, "password": options.password,
        "socket_connect_timeout": options.dial_timeout or options.connect_timeout,
        "socket_timeout": options.read_timeout or options.timeout,
        "client_name": options.client_name,
        "decode_responses": False,
    }
    if options.ssl.enabled: kwargs.update(ssl=True, ssl_cert_reqs="required" if options.ssl.verify_peer else None)
    return redis.Redis(**kwargs)


def ping(client: Any) -> Any: return client.ping()


NewClient = new_client
LoadConfig = load_config
ParseConfig = parse_config
NewKeyBuilder = KeyBuilder
AtlasRedisProperties = RedisOptions


class AtlasRedisAutoConfiguration:
    @staticmethod
    def client(options: RedisOptions):
        return new_client(options)

__all__ = ["RedisOptions", "AtlasRedisProperties", "PoolOptions", "SslOptions", "KeyBuilder", "AtlasRedisKey", "InMemoryRedis", "new_client", "ping", "load_config", "parse_config", "AtlasRedisAutoConfiguration"]
