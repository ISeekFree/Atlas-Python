# AtlasPY

AtlasPY is a reusable FastAPI SDK that follows the structure and runtime contracts of the Atlas Spring Boot library in `../Atlas`. The repository is an uv workspace monorepo.

The SDK keeps the same module boundaries.

```text
atlaspy/
├── pyproject.toml
├── uv.lock
├── packages/
│   ├── common/   ├── auth/    ├── web/
│   ├── mongo/    ├── redis/   ├── grpc/
│   ├── starter/  ├── bom/     └── demo/
├── tests/
└── test.sh
```

| Package | Responsibility |
| --- | --- |
| `packages/common` | `AtlasContext`, JWT-independent auth contracts, `AtlasException`, `Response`, and `Paged` |
| `packages/web` | FastAPI context creation, response wrapping, unified errors, CORS, and auth extension points |
| `packages/auth` | JWT signing and verification only |
| `packages/mongo` | Multi-cluster and named-datastore configuration, routing, indexes, and CRUD |
| `packages/redis` | `framework.redis` properties, client construction, and key prefixes |
| `packages/grpc` | Shared gRPC metadata/context contracts, named channels, and server lifecycle |
| `packages/starter` | Convenience distribution aggregating the SDK members |
| `packages/bom` | Dependency alignment package |
| `packages/demo` | Runnable application and end-to-end validation |

## Quick start

```bash
uv sync
uv run uvicorn demo.app:app --reload
```

A normal handler returns its business value and AtlasPY wraps it as `{code: 0, msg: "success", data: ...}`. A handler can return `Response.success(...)` directly, and `AtlasException` produces the same failure envelope. Response wrapping skips streaming responses, binary responses, already-wrapped values, and configured `framework.web.response.not-wrap` prefixes.

```python
from fastapi import Depends, FastAPI
from atlas.web import AtlasWeb, get_context

app = FastAPI()
sdk = AtlasWeb()
sdk.install(app)

@app.get("/me", dependencies=[sdk.require_auth(domains=("app.demo",), perms=("demo:read",))])
def me(context=Depends(get_context)):
    return {"uid": context.uid}
```

The SDK never interprets business JWT claim names. Register a context loader that verifies a token with `JwtCodec` and maps the application's claims onto `WebContext`. The same loader contract is available to HTTP, WebSocket, and gRPC adapters.

## Optional integrations

MongoDB reads `framework.mongo`, supports the Java-compatible nested `clusters.<cluster>.datastores` layout, keeps datastore names globally unique, and provides a memory backend for local tests. Mongo discriminator fields are disabled globally by default. The Atlas CRUD layer never writes `_t` or `className`, and ignores those legacy fields when reading. Redis reads `framework.redis` and exposes `KeyBuilder`. gRPC reads `framework.grpc`, creates named client channels lazily, and supplies `GrpcContext` plus `GrpcWebContextRequest`. Optional drivers are loaded only when an integration is constructed.

## Verification

```bash
./test.sh
# or directly
uv run pytest -q
```

