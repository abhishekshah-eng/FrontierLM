"""Finding asset references in JSONL records and rewriting them to portable asset URIs.

Field paths use dots and brackets with ``[*]`` wildcards: ``images``, ``image.path``,
``messages[*].content[*].image_url.url``. A field holding a list of strings means every item is a
reference. Rewritten values are ``asset://sha256/<hex>``: independent of host, bucket and
environment; real URLs are produced when data is read, exported or sent to a model.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any

from frontierlm.modules.dataset_imports.assets import kind_from_name

ASSET_URI_PREFIX = "asset://sha256/"
ASSET_URI = re.compile(r"asset://sha256/([0-9a-f]{64})")
_TOKEN = re.compile(r"([^.\[\]]+)|\[(\*|-?\d+)\]")
MAX_DETECT_DEPTH = 6


def asset_uri(sha256: str) -> str:
    return ASSET_URI_PREFIX + sha256


def parse(path: str) -> list[str | int | None]:
    """'a.b[*].c[0]' → ['a', 'b', None, 'c', 0] (None = every item)."""
    out: list[str | int | None] = []
    for name, idx in _TOKEN.findall(path):
        if idx == "*":
            out.append(None)
        elif idx:
            out.append(int(idx))
        else:
            out.append(name)
    if not out:
        raise ValueError(f"empty field path: {path!r}")
    return out


def _walk(node: Any, parts: list[str | int | None], where: str) -> Iterator[tuple[Any, Any, str]]:
    """(container, key, concrete path) for every location the path reaches."""
    if not parts:
        return
    head, rest = parts[0], parts[1:]
    if head is None:
        if isinstance(node, list):
            for i, item in enumerate(node):
                if rest:
                    yield from _walk(item, rest, f"{where}[{i}]")
                else:
                    yield node, i, f"{where}[{i}]"
        return
    if isinstance(head, int):
        if isinstance(node, list) and -len(node) <= head < len(node):
            i = head % len(node)
            if rest:
                yield from _walk(node[i], rest, f"{where}[{i}]")
            else:
                yield node, i, f"{where}[{i}]"
        return
    if isinstance(node, dict) and head in node:
        here = f"{where}.{head}" if where else head
        if rest:
            yield from _walk(node[head], rest, here)
        else:
            yield node, head, here


def iter_refs(record: dict[str, Any], fields: list[str]) -> Iterator[tuple[str, str, Callable[[str], None]]]:
    """(concrete path, reference string, setter) for every string reference under ``fields``."""
    for f in fields:
        for container, key, where in _walk(record, parse(f), ""):
            value = container[key]
            if isinstance(value, str):
                yield where, value, _setter(container, key)
            elif isinstance(value, list):
                for i, item in enumerate(value):
                    if isinstance(item, str):
                        yield f"{where}[{i}]", item, _setter(value, i)
            elif isinstance(value, dict):  # {"path": ...} / {"src": ...} / {"url": ...}
                for k in ("path", "src", "url", "file", "filename"):
                    if isinstance(value.get(k), str):
                        yield f"{where}.{k}", value[k], _setter(value, k)
                        break


def _setter(container: Any, key: Any) -> Callable[[str], None]:
    def set_(v: str) -> None:
        container[key] = v

    return set_


def looks_like_ref(value: str) -> bool:
    v = value.strip()
    return 0 < len(v) < 2048 and "\n" not in v and kind_from_name(v.split("?")[0].split("#")[0]) is not None


def detect_fields(records: list[dict[str, Any]], min_share: float = 0.5) -> list[dict[str, Any]]:
    """Field paths (with [*] for lists of objects) whose string values look like file references.

    Free text is never scanned: a path qualifies only when its values *are* references.
    """
    seen: Counter[str] = Counter()
    asset_like: Counter[str] = Counter()
    rows_with: Counter[str] = Counter()
    examples: dict[str, str] = {}

    def visit(node: Any, path: str, depth: int, row_hits: set[str]) -> None:
        if depth > MAX_DETECT_DEPTH:
            return
        if isinstance(node, dict):
            for k, v in node.items():
                visit(v, f"{path}.{k}" if path else str(k), depth + 1, row_hits)
        elif isinstance(node, list):
            if node and all(isinstance(x, str) for x in node):
                for x in node:
                    seen[path] += 1
                    if looks_like_ref(x):
                        asset_like[path] += 1
                        row_hits.add(path)
                        examples.setdefault(path, x)
            else:
                for x in node:
                    visit(x, f"{path}[*]", depth + 1, row_hits)
        elif isinstance(node, str) and path:
            seen[path] += 1
            if looks_like_ref(node):
                asset_like[path] += 1
                row_hits.add(path)
                examples.setdefault(path, node)

    for r in records:
        hits: set[str] = set()
        visit(r, "", 0, hits)
        rows_with.update(hits)
    out = []
    for path, n in asset_like.items():
        if n / max(seen[path], 1) >= min_share:
            out.append(
                {
                    "path": path,
                    "values": n,
                    "rows": rows_with[path],
                    "row_share": round(rows_with[path] / max(len(records), 1), 3),
                    "example": examples.get(path),
                }
            )
    return sorted(out, key=lambda f: (-f["rows"], f["path"]))
