"""Small utility helpers retained for Atlas application compatibility."""
import base64
import hashlib
import time
from typing import Iterable, Any

def md5(value: str | bytes) -> str:
    return hashlib.md5(value.encode() if isinstance(value, str) else value).hexdigest()

def base64_encode(value: str | bytes) -> str:
    return base64.b64encode(value.encode() if isinstance(value, str) else value).decode()

def base64_decode(value: str) -> bytes:
    return base64.b64decode(value)

def sleep_millis(milliseconds: int) -> None:
    time.sleep(milliseconds / 1000)

def is_empty(value: Any) -> bool:
    return value is None or value == '' or (hasattr(value, '__len__') and len(value) == 0)

def is_not_empty(value: Any) -> bool:
    return not is_empty(value)

def collection_or_empty(value: Iterable[Any] | None) -> list[Any]:
    return list(value or [])
