"""Whitelisted value transforms. Recipes are data, never code — no user code runs on import."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
MAX_REGEX_INPUT = 20_000


class TransformError(ValueError):
    pass


def _strip(v: Any, _: dict) -> Any:
    if isinstance(v, list):
        return [x.strip() if isinstance(x, str) else x for x in v]
    return v.strip() if isinstance(v, str) else v


def _case(fn: Callable[[str], str]) -> Callable[[Any, dict], Any]:
    def apply(v: Any, _: dict) -> Any:
        if isinstance(v, list):
            return [fn(x) if isinstance(x, str) else x for x in v]
        return fn(v) if isinstance(v, str) else v

    return apply


def _to_int(v: Any, _: dict) -> int:
    try:
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return int(str(v).strip())
    except (TypeError, ValueError) as exc:
        raise TransformError(f"cannot convert {v!r} to integer") from exc


def _to_float(v: Any, _: dict) -> float:
    try:
        return float(str(v).strip().replace(",", ""))
    except (TypeError, ValueError) as exc:
        raise TransformError(f"cannot convert {v!r} to number") from exc


def _to_str(v: Any, _: dict) -> str:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else str(v)


def _index_to_letter(v: Any, args: dict) -> str:
    base = int(args.get("base", 0))
    i = _to_int(v, {}) - base
    if not 0 <= i < len(LETTERS):
        raise TransformError(f"index {v!r} out of range for letters")
    return LETTERS[i]


def _letter_to_index(v: Any, args: dict) -> int:
    s = str(v).strip().upper()
    if len(s) != 1 or s not in LETTERS:
        raise TransformError(f"{v!r} is not a single letter")
    return LETTERS.index(s) + int(args.get("base", 0))


def _split(v: Any, args: dict) -> list[str]:
    sep = args.get("separator", ",")
    if isinstance(v, list):
        return v
    return [p.strip() for p in str(v).split(sep) if p.strip() != ""]


def _join(v: Any, args: dict) -> str:
    sep = args.get("separator", "\n")
    if not isinstance(v, list):
        return _to_str(v, {})
    return sep.join(_to_str(x, {}) for x in v)


def _json_parse(v: Any, _: dict) -> Any:
    if not isinstance(v, str):
        return v
    try:
        return json.loads(v)
    except json.JSONDecodeError as exc:
        raise TransformError(f"invalid JSON: {exc.msg}") from exc


def _regex_extract(v: Any, args: dict) -> str:
    pattern = args.get("pattern")
    if not pattern or len(pattern) > 500:
        raise TransformError("regex_extract needs a pattern (≤500 chars)")
    s = _to_str(v, {})[:MAX_REGEX_INPUT]
    m = re.search(pattern, s, flags=re.DOTALL)
    if not m:
        if "default" in args:
            return args["default"]
        raise TransformError(f"pattern {pattern!r} did not match")
    group = args.get("group", 1 if m.groups() else 0)
    return m.group(group)


def _map_values(v: Any, args: dict) -> Any:
    mapping = args.get("mapping") or {}
    key = _to_str(v, {})
    if key in mapping:
        return mapping[key]
    if args.get("strict"):
        raise TransformError(f"value {v!r} not in mapping")
    return args.get("default", v)


def _replace(v: Any, args: dict) -> Any:
    old, new = str(args.get("old", "")), str(args.get("new", ""))
    if not old:
        return v
    if isinstance(v, list):
        return [x.replace(old, new) if isinstance(x, str) else x for x in v]
    return _to_str(v, {}).replace(old, new)


def _first(v: Any, _: dict) -> Any:
    return v[0] if isinstance(v, list) and v else v


def _drop_empty(v: Any, _: dict) -> Any:
    if isinstance(v, list):
        return [x for x in v if x not in (None, "", [], {})]
    return v


def _prefix(v: Any, args: dict) -> str:
    return f"{args.get('value', '')}{_to_str(v, {})}"


def _is_assistant(m: Any) -> bool:
    return isinstance(m, dict) and str(m.get("role", "")).lower() in ("assistant", "model", "gpt", "bot")


def _drop_final_assistant(v: Any, _: dict) -> Any:
    """Chat messages without the trailing assistant turn (that turn is the reference)."""
    if isinstance(v, list) and v and _is_assistant(v[-1]):
        return v[:-1]
    return v


def _final_assistant_text(v: Any, _: dict) -> Any:
    """Text of the trailing assistant turn ('' when the conversation doesn't end with one)."""
    if not (isinstance(v, list) and v and _is_assistant(v[-1])):
        return None
    content = v[-1].get("content", v[-1].get("value"))
    if isinstance(content, list):  # [{"type": "text", "text": ...}, ...]
        return "".join(c.get("text", "") for c in content if isinstance(c, dict))
    return content


TRANSFORMS: dict[str, Callable[[Any, dict], Any]] = {
    "strip": _strip,
    "lower": _case(str.lower),
    "upper": _case(str.upper),
    "to_int": _to_int,
    "to_float": _to_float,
    "to_str": _to_str,
    "index_to_letter": _index_to_letter,
    "letter_to_index": _letter_to_index,
    "split": _split,
    "join": _join,
    "json_parse": _json_parse,
    "regex_extract": _regex_extract,
    "map_values": _map_values,
    "replace": _replace,
    "first": _first,
    "drop_empty": _drop_empty,
    "prefix": _prefix,
    "drop_final_assistant": _drop_final_assistant,
    "final_assistant_text": _final_assistant_text,
}

TRANSFORM_DOCS: dict[str, str] = {
    "strip": "Trim surrounding whitespace",
    "lower": "Lowercase",
    "upper": "Uppercase",
    "to_int": "Convert to integer",
    "to_float": "Convert to number",
    "to_str": "Convert to text (objects become JSON)",
    "index_to_letter": "0 → A, 1 → B … (args: base)",
    "letter_to_index": "A → 0, B → 1 … (args: base)",
    "split": "Split text into a list (args: separator)",
    "join": "Join a list into text (args: separator)",
    "json_parse": "Parse a JSON string",
    "regex_extract": "Extract with a regular expression (args: pattern, group, default)",
    "map_values": "Map values through a lookup table (args: mapping, default, strict)",
    "replace": "Replace text (args: old, new)",
    "first": "First element of a list",
    "drop_empty": "Remove empty items from a list",
    "prefix": "Prepend text (args: value)",
    "drop_final_assistant": "Chat: remove the trailing assistant message",
    "final_assistant_text": "Chat: text of the trailing assistant message",
}


def apply_transforms(value: Any, steps: list[Any]) -> Any:
    for step in steps:
        fn = TRANSFORMS.get(step.op)
        if fn is None:
            raise TransformError(f"unknown transform '{step.op}'")
        value = fn(value, step.args or {})
    return value
