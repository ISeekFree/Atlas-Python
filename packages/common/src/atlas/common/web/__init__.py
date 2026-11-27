"""Shared HTTP contracts used by every AtlasPY transport."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, model_serializer


T = TypeVar("T")


class ErrorCodes:
    """Framework error codes. Applications can use any additional code."""

    SUCCESS = 0
    SYSTEM_ERROR = -90
    UNAUTHORIZED = -94


class Response(BaseModel, Generic[T]):
    """The stable ``{code,msg,data}`` envelope.

    ``data`` is omitted for failures and whenever it is ``None``. This mirrors
    Atlas' Jackson ``NON_NULL`` response contract.
    """

    model_config = ConfigDict(exclude_none=True)

    code: int
    msg: str
    data: T | None = Field(default=None)

    @model_serializer(mode="wrap")
    def _serialize_without_nulls(self, serializer):
        return {key: value for key, value in serializer(self).items() if value is not None}

    @classmethod
    def success(cls, data: T) -> "Response[T]":
        return cls(code=ErrorCodes.SUCCESS, msg="success", data=data)

    @classmethod
    def failure(cls, code: int, msg: str) -> "Response[None]":
        return cls(code=code, msg=msg)

    @property
    def is_success(self) -> bool:
        return self.code == ErrorCodes.SUCCESS


class Paged(BaseModel, Generic[T]):
    total: int
    items: list[T]

    @classmethod
    def of(cls, total: int, items: list[T]) -> "Paged[T]":
        return cls(total=total, items=items)

