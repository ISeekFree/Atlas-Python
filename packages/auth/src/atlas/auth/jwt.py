"""JWT cryptography. Claim names remain owned by the application loader."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

import jwt

from atlas.common.exception import UnauthorizedException


def strip_bearer(token: str | None) -> str | None:
    if token is None:
        return None
    value = token.strip()
    return value[7:].strip() if value[:7].lower() == "bearer " else value


class JwtCodec:
    """Sign and verify raw claim maps for HMAC, RSA or EC keys."""

    def __init__(self, signing_key: Any = None, verification_key: Any = None, algorithm: str = "HS256"):
        self.signing_key = signing_key
        self.verification_key = verification_key if verification_key is not None else signing_key
        self.algorithm = algorithm.upper()

    @classmethod
    def hmac(cls, key: str | bytes, algorithm: str = "HS256") -> "JwtCodec":
        return cls(key, key, algorithm)

    @classmethod
    def asymmetric(cls, signing_key: Any, verification_key: Any, algorithm: str = "RS256") -> "JwtCodec":
        return cls(signing_key, verification_key, algorithm)

    def encode(self, claims: Mapping[str, Any] | None = None) -> str:
        if self.signing_key is None:
            raise RuntimeError("JWT signing key is not configured")
        return jwt.encode(dict(claims or {}), self.signing_key, algorithm=self.algorithm)

    def verify(self, token: str) -> dict[str, Any]:
        result = self.try_verify(token)
        if result is None:
            raise UnauthorizedException("Invalid or expired token")
        return result

    def try_verify(self, token: str | None) -> dict[str, Any] | None:
        if not token or not token.strip() or self.verification_key is None:
            return None
        try:
            claims = jwt.decode(token.strip(), self.verification_key, algorithms=[self.algorithm])
            return dict(claims)
        except (jwt.PyJWTError, ValueError, TypeError):
            return None


__all__ = ["JwtCodec", "strip_bearer"]
