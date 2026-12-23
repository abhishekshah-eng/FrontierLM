"""Dot/bracket paths into nested records: ``choices[0].text``, ``meta.source``, ``a.b``."""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"([^.\[\]]+)|\[(\d+)\]")
MISSING: Any = object()


def parse_path(path: str) -> list[str | int]:
    parts: list[str | int] = []
    for name, index in _TOKEN.findall(path):
        parts.append(int(index) if index else name)
    if not parts:
        raise ValueError(f"empty path: {path!r}")
    return parts


def get_path(record: Any, path: str) -> Any:
    """Value at ``path`` or ``MISSING``. Never raises for absent keys / short lists."""
    current = record
    for part in parse_path(path):
        if isinstance(part, int):
            if isinstance(current, (list, tuple)) and -len(current) <= part < len(current):
                current = current[part]
            else:
                return MISSING
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return MISSING
    return current


def root_key(path: str) -> str:
    first = parse_path(path)[0]
    return str(first)
