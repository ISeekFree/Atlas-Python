"""Atlas exceptions shared by HTTP, gRPC and persistence integrations."""

from __future__ import annotations

from ..web import ErrorCodes, Response


class AtlasException(Exception):
    DEFAULT_CODE = ErrorCodes.SYSTEM_ERROR

    def __init__(self, message: str | int, code: int | str = DEFAULT_CODE, cause: Exception | None = None):
        # Accept both Python's ``AtlasException("message", code=...)`` and
        # Atlas' Java constructor order ``AtlasException(code, "message")``.
        if isinstance(message, int):
            actual_code, actual_message = message, str(code)
        else:
            actual_code, actual_message = (code if isinstance(code, int) else self.DEFAULT_CODE), message
            if not isinstance(code, int) and cause is None and isinstance(code, Exception):
                cause, actual_code = code, self.DEFAULT_CODE
        super().__init__(actual_message)
        self.code = actual_code
        self.cause = cause
        if cause is not None:
            self.__cause__ = cause

    @classmethod
    def with_code(cls, code: int, message: str, cause: Exception | None = None) -> "AtlasException":
        return cls(message, code=code, cause=cause)

    def response(self) -> Response[None]:
        return Response.failure(self.code, str(self) or "Internal server error")


class UnauthorizedException(AtlasException):
    def __init__(self, message: str = "Unauthorized"):
        super().__init__(message or "Unauthorized", code=ErrorCodes.UNAUTHORIZED)


def unauthorized(message: str = "Unauthorized") -> UnauthorizedException:
    return UnauthorizedException(message)

