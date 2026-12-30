# AtlasPY Architecture

AtlasPY mirrors the Atlas Java modules as Python workspace members while using FastAPI as the web runtime. The root `pyproject.toml` declares `packages/*` as uv workspace members and `uv.lock` is shared by all members.

## Module mapping

`packages/common` contains the transport-neutral context, request view, token resolver, error codes, unified exception, response envelope, and paging DTO. `packages/web` owns the FastAPI middleware that creates a context, invokes application loaders and customizers, enforces optional auth rules, applies the SDK CORS policy, wraps successful responses, and maps failures. `packages/auth` provides only JWT cryptography.

`atlas.integrations.mongo` models Atlas' cluster and datastore registry. A datastore is a global routing key, and each nested datastore selects its own database on the cluster's client. Auto-index inheritance follows the global, cluster, and datastore order. Mongo discriminator markers are disabled globally. The CRUD and in-memory collection boundaries recursively remove `_t` and `className` on writes and reads, so persistence never depends on Python class names and old documents remain readable without type validation. `atlas.integrations.redis` binds the standalone Redis settings under `framework.redis`. `atlas.integrations.grpc` provides metadata keys, a context carrier, a request adapter, named lazy channels, and an optional server lifecycle. Authentication interceptors remain application-owned.

## HTTP flow

`AtlasWeb.install(app)` installs one outer middleware. It handles CORS preflight, builds `WebContext` from headers/query/IP, executes each `WebContextLoader`, runs `WebContextCustomizer` callables, and stores the context on both `request.state` and `WebContextHolder`. `sdk.require_auth(...)` is a FastAPI dependency that validates `uid`, configured domains, and application-provided permissions.

Successful JSON and text responses become `Response.success(value)`. Existing response envelopes and streaming or binary content pass through. `AtlasException` keeps its business code, unknown exceptions use `ErrorCodes.SYSTEM_ERROR`, missing routes use an HTTP 404 with the unified body, and registered error resolvers can return an `ExceptionResponse` or `Response`.

## Configuration

Each optional integration accepts either a complete YAML document containing its `framework.*` namespace or a document rooted at that namespace. `${ENV:default}` values are expanded before parsing. Configuration parsing never requires a live database or cache. Driver connections are created only by `connect` or `new_client`.

