"""Dot/bracket paths into nested records: ``choices[0].text``, ``meta.source``, ``a.b``."""

from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"([^.\[\]]+)|\[(\*|-?\d+)\]")
WILDCARD = "*"
MISSING: Any = object()


def parse_path(path: str) -> list[str | int]:
    """Tokens; ``[*]`` (every list item) is kept as the string '[*]'."""
    parts: list[str | int] = []
    for name, index in _TOKEN.findall(path):
        if index == WILDCARD:
            parts.append("[*]")
        else:
            parts.append(int(index) if index else name)
    if not parts:
        raise ValueError(f"empty path: {path!r}")
    return parts


def get_path(record: Any, path: str) -> Any:
    """Value at ``path`` or ``MISSING``. Never raises for absent keys / short lists.

    ``[*]`` collects the rest of the path from every list item into a flat list.
    """
    return _get(record, parse_path(path))


def _get(record: Any, parts: list[str | int]) -> Any:
    current = record
    for i, part in enumerate(parts):
        if part == "[*]":
            if not isinstance(current, (list, tuple)):
                return MISSING
            out: list[Any] = []
            for item in current:
                v = _get(item, parts[i + 1 :]) if i + 1 < len(parts) else item
                if v is MISSING:
                    continue
                out.extend(v if isinstance(v, list) and "[*]" in parts[i + 1 :] else [v])
            return out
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
