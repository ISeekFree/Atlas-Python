from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping

import yaml

from .options import WebOptions


_ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*|)(?::([^}]*))?\}")


def parse_config(data: str | bytes | Mapping[str, Any]) -> WebOptions:
    if isinstance(data, Mapping):
        document = dict(data)
    else:
        raw = data.decode() if isinstance(data, bytes) else data
        raw = _ENV.sub(lambda match: os.environ.get(match.group(1), match.group(2) or "") if match.group(1) else (match.group(2) or ""), raw)
        document = yaml.safe_load(raw) or {}
    if "framework" in document:
        if "web" not in document["framework"]:
            raise ValueError("parse web config: framework.web section is missing")
        document = document["framework"]["web"]
    return WebOptions.from_mapping(document)


def load_config(path: str | Path) -> WebOptions:
    return parse_config(Path(path).read_text())


LoadConfig = load_config
ParseConfig = parse_config

