"""YAML documents that drive external scores.

* ``configs/external/sources/<slug>.yaml`` — one per source: how to reach it (connector + its
  settings), who runs its numbers, licence and citation, schedule.
* ``configs/external/catalog.yaml`` — categories and canonical benchmarks (name, category, unit,
  direction) plus the source keys that mean the same benchmark (aliases).

Both are parsed here into pydantic models; connector settings are validated by the connector.
"""

from __future__ import annotations

import re
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import ValidationError as PydanticValidationError

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.models import Provenance

SLUG = r"^[a-z0-9][a-z0-9\-]{0,98}$"
KEY = r"^[a-z0-9][a-z0-9\-_.:]{0,148}$"
MAX_YAML_BYTES = 256 * 1024


class ConfigError(ValidationError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors), details={"errors": errors})
        self.errors = errors


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceSpec(_Strict):
    slug: str = Field(pattern=SLUG)
    name: str = Field(min_length=1, max_length=200)
    connector: str
    description: str = ""
    homepage: str | None = None
    logo: str | None = Field(None, description="Official logo: a path the web app serves, e.g. /logos/x.svg")
    license: str | None = None
    citation: str = ""
    runner: str | None = Field(None, description="Who runs the numbers, e.g. 'Epoch AI'")
    provenance: Provenance = Provenance.INDEPENDENT
    credential_env: str | None = Field(
        None, pattern=r"^[A-Z][A-Z0-9_]*$", description="The source needs a key: the env var that may hold it"
    )
    credential_url: str | None = Field(None, description="Where to get a key")
    enabled: bool = True
    schedule_hours: int | None = Field(24, ge=1, le=24 * 30)
    config: dict[str, Any] = Field(default_factory=dict)


class CategorySpec(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,49}$")
    label: str
    description: str = ""


class LabSpec(_Strict):
    key: str = Field(pattern=r"^[a-z][a-z0-9_\-]{0,49}$")
    name: str
    aliases: list[str] = Field(default_factory=list, description="Names sources use, e.g. 'Google DeepMind'")
    domains: list[str] = Field(default_factory=list, description="Official domains, e.g. 'deepmind.google'")
    model_patterns: list[str] = Field(
        default_factory=list, description="Globs (any case) on model names, e.g. 'gemini*': whose model it is"
    )
    logo: str | None = None
    homepage: str | None = None


class BenchmarkSpec(_Strict):
    key: str = Field(pattern=KEY)
    name: str
    category: str | None = None
    unit: str = "%"
    lower_is_better: bool = False
    url: str | None = None
    description: str = ""
    ranking_weight: float | None = Field(None, ge=0, le=1)
    aliases: list[str] = Field(default_factory=list, description="'<source slug>:<key at that source>'")

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, v: list[str]) -> list[str]:
        bad = [a for a in v if ":" not in a]
        if bad:
            raise ValueError(f"aliases must look like '<source slug>:<key>': {', '.join(bad)}")
        return v


class CatalogSpec(_Strict):
    categories: list[CategorySpec] = Field(default_factory=list)
    labs: list[LabSpec] = Field(default_factory=list)
    benchmarks: list[BenchmarkSpec] = Field(default_factory=list)

    def check(self) -> list[str]:
        errors: list[str] = []
        cats = {c.key for c in self.categories}
        seen_keys: set[str] = set()
        seen_alias: dict[str, str] = {}
        for b in self.benchmarks:
            if b.key in seen_keys:
                errors.append(f"benchmark '{b.key}' is listed twice")
            seen_keys.add(b.key)
            if b.category and b.category not in cats:
                errors.append(f"benchmark '{b.key}': unknown category '{b.category}'")
            for a in b.aliases:
                if a in seen_alias:
                    errors.append(f"alias '{a}' is used by both '{seen_alias[a]}' and '{b.key}'")
                seen_alias[a] = b.key
        return errors


def _pydantic_errors(exc: PydanticValidationError) -> list[str]:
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
        raise ConfigError([f"not valid YAML{where}"]) from exc
    if not isinstance(data, dict):
        raise ConfigError(["the document must be a mapping"])
    return data


def parse_source(text: str) -> SourceSpec:
    from frontierlm.modules.external_scores.connectors import CONNECTORS

    try:
        spec = SourceSpec.model_validate(load_yaml(text))
    except PydanticValidationError as exc:
        raise ConfigError(_pydantic_errors(exc)) from exc
    connector = CONNECTORS.get(spec.connector)
    if connector is None:
        raise ConfigError([f"connector: unknown '{spec.connector}' (known: {', '.join(sorted(CONNECTORS))})"])
    try:
        connector.Settings.model_validate(spec.config)
    except PydanticValidationError as exc:
        raise ConfigError([f"config.{m}" for m in _pydantic_errors(exc)]) from exc
    return spec


def parse_catalog(text: str) -> CatalogSpec:
    try:
        spec = CatalogSpec.model_validate(load_yaml(text))
    except PydanticValidationError as exc:
        raise ConfigError(_pydantic_errors(exc)) from exc
    if errors := spec.check():
        raise ConfigError(errors)
    return spec


def discovered_key(source_slug: str, key: str) -> str:
    """Benchmark key for a benchmark the catalog doesn't know yet: '<source>:<their key>'."""
    clean = re.sub(r"[^a-z0-9\-_.]+", "-", key.lower()).strip("-._") or "benchmark"
    return f"{source_slug}:{clean}"[:150]


def humanize(key: str) -> str:
    """'frontiermath_tier_4' → 'Frontiermath Tier 4' (only for benchmarks not in the catalog)."""
    words = re.split(r"[_\-\s]+", key.strip())
    return " ".join(w if any(c.isupper() for c in w) else w.capitalize() for w in words if w) or key
