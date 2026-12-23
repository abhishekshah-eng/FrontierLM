"""YAML → InferenceConfigSpec, with readable error messages."""

from __future__ import annotations

from typing import Any

import yaml
from pydantic import ValidationError as PydanticValidationError

from frontierlm.core.errors import ValidationError
from frontierlm.modules.inference_configs.domain import InferenceConfigSpec

MAX_YAML_BYTES = 64 * 1024


class ConfigError(ValidationError):
    """Invalid config document; ``details['errors']`` lists every problem found."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("Invalid inference config: " + "; ".join(errors), details={"errors": errors})
        self.errors = errors


def _format_pydantic(exc: PydanticValidationError) -> list[str]:
    out = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"])
        msg = e["msg"].removeprefix("Value error, ")
        out.append(f"{loc}: {msg}" if loc else msg)
    return out


def load_yaml(text: str) -> dict[str, Any]:
    if len(text.encode()) > MAX_YAML_BYTES:
        raise ConfigError([f"document is larger than {MAX_YAML_BYTES // 1024} KB"])
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        raise ConfigError([f"YAML syntax error{where}: {getattr(exc, 'problem', exc)}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError(["the document must be a YAML mapping (key: value pairs)"])
    return data


def parse_spec(text: str) -> InferenceConfigSpec:
    data = load_yaml(text)
    try:
        return InferenceConfigSpec.model_validate(data)
    except PydanticValidationError as exc:
        raise ConfigError(_format_pydantic(exc)) from exc


def dump_spec(spec: InferenceConfigSpec) -> str:
    """Canonical YAML rendering (used when a config was created without source text)."""
    return yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
