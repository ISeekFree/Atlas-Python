from __future__ import annotations
from dataclasses import dataclass
from atlas.common.web import Response
from ..middleware import AtlasMiddleware
@dataclass(frozen=True)
class ExceptionResponse:
    http_status: int
    code: int
    msg: str
    @classmethod
    def of(cls, *values):
        if len(values) == 2: return cls(200, values[0], values[1])
        return cls(values[0], values[1], values[2])
    def body(self): return Response.failure(self.code, self.msg)
class ExceptionResponseResolver:
    def resolve(self, error, request): raise NotImplementedError
class ApiResponseAdvice:
    @staticmethod
    def wrap(body): return body if isinstance(body, Response) else Response.success(body)
class WebContextArgumentResolver:
    def __init__(self, factory): self.factory = factory
class GlobalExceptionHandler:
    def __init__(self, resolvers=()): self.resolvers = list(resolvers)
__all__ = ['AtlasMiddleware','ExceptionResponse','ExceptionResponseResolver','ApiResponseAdvice','WebContextArgumentResolver','GlobalExceptionHandler']
