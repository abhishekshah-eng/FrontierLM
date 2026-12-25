"""A JSON REST API: a (paged) list of models, each carrying scores in named fields."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.connectors.base import (
    USER_AGENT,
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
    Rule,
    get_path,
    get_with_retry,
    matching_rules,
    merge_rules,
    raise_for_status,
    render,
    to_date,
    to_float,
)
from frontierlm.modules.external_scores.models import Provenance

MAX_PAGES = 200


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    param: str = "page"
    start: int = 1
    has_more: str | None = Field(None, description="Field path that is true while more pages exist")
    max_pages: int = Field(50, ge=1, le=MAX_PAGES)


class ModelFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    name: str | None = None
    lab: str | None = None


class ScoreField(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    benchmark: str | None = None
    benchmark_field: str | None = Field(None, description="Read the benchmark name from this field")


class Feed(BaseModel):
    """One dataset behind the same endpoint and key (e.g. a ``source=`` filter). Fields left out
    are taken from the source's settings; ``query`` is added to the source's query."""

    model_config = ConfigDict(extra="forbid")

    prefix: str = Field(
        "", pattern=r"^[a-z0-9\-_]*$", description="Prepended to benchmark keys: '<prefix>.<key>'"
    )
    query: dict[str, str] = Field(default_factory=dict)
    model: ModelFields | None = None
    scores_object: str | None = None
    scores: list[ScoreField] | None = None
    setting: str | None = None
    as_of: str | None = None
    source_url: str | None = None
    source_label: str | None = None
    provenance: Provenance | None = None
    runner: str | None = None
    rules: list[Rule] = Field(default_factory=list)


class JsonApiSettings(ConnectorSettings):
    url: str
    headers: dict[str, str] = Field(default_factory=dict, description="'{api_key}' is replaced by the key")
    query: dict[str, str] = Field(default_factory=dict)
    pagination: Pagination | None = None
    items: str = Field("data", description="Field path of the list of models")
    model: ModelFields
    scores_object: str | None = Field(None, description="Path of an object whose numeric fields are scores")
    scores: list[ScoreField] = Field(default_factory=list, description="Or: explicit score fields")
    setting: str | None = Field(None, description="Field path giving the run setting, if any")
    as_of: str | None = None
    source_url: str | None = Field(None, description="Template, e.g. 'https://x.ai/models/{slug}'")
    source_label: str | None = None
    rules: list[Rule] = Field(default_factory=list)
    feeds: list[Feed] = Field(default_factory=list, description="Several datasets from one endpoint")

    def for_feed(self, feed: Feed) -> JsonApiSettings:
        """These settings as one feed sees them."""
        update: dict[str, Any] = {"query": {**self.query, **feed.query}, "feeds": []}
        for name in ("model", "scores_object", "scores", "setting", "as_of", "source_url", "source_label"):
            if getattr(feed, name) is not None:
                update[name] = getattr(feed, name)
        defaults = Rule(match="*", provenance=feed.provenance, runner=feed.runner)
        update["rules"] = [defaults, *self.rules, *feed.rules]
        return self.model_copy(update=update)


class JsonApiConnector(Connector):
    name: ClassVar[str] = "json_api"
    Settings: ClassVar[type[ConnectorSettings]] = JsonApiSettings

    async def fetch(self, settings: JsonApiSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        if not settings.feeds:
            async for rec in self._fetch_one(settings, ctx):
                yield rec
            return
        for feed in settings.feeds:
            async for rec in self._fetch_one(settings.for_feed(feed), ctx):
                if feed.prefix:
                    rec.benchmark_key = f"{feed.prefix}.{rec.benchmark_key}"
                yield rec

    async def _fetch_one(self, settings: JsonApiSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        if not settings.scores_object and not settings.scores:
            raise ValidationError("set scores_object or scores")
        headers = {"user-agent": USER_AGENT, "accept": "application/json"}
        for k, v in settings.headers.items():
            if "{api_key}" in v:
                if not ctx.api_key:
                    raise ValidationError("this source needs an API key and none is configured")
                v = v.replace("{api_key}", ctx.api_key)
            headers[k] = v

        pages = settings.pagination
        page = pages.start if pages else None
        for _ in range(pages.max_pages if pages else 1):
            query = dict(settings.query)
            if pages:
                query[pages.param] = str(page)
            r = await get_with_retry(ctx, settings.url, params=query, headers=headers)
            raise_for_status(r, settings.url)
            body = r.json()
            items = get_path(body, settings.items) if settings.items else body
            if not isinstance(items, list):
                raise ValidationError(f"'{settings.items}' is not a list in the response")
            for item in items:
                for rec in records_from_item(item, settings):
                    yield rec
            if not pages or not items or not (pages.has_more and get_path(body, pages.has_more)):
                break
            page = (page or 0) + 1


def records_from_item(item: Any, s: JsonApiSettings) -> list[Record]:
    key = get_path(item, s.model.key)
    if key in (None, ""):
        return []
    fields: list[tuple[str, str]] = []
    for f in s.scores:
        bench = str(get_path(item, f.benchmark_field) or "") if f.benchmark_field else f.benchmark
        if bench:
            fields.append((f.path, bench))
    if s.scores_object:
        obj = get_path(item, s.scores_object)
        if isinstance(obj, dict):
            fields += [(f"{s.scores_object}.{k}", k) for k in obj]
    out: list[Record] = []
    for path, bench in fields:
        value = to_float(get_path(item, path))
        if value is None:
            continue
        rule = merge_rules(matching_rules(s.rules, bench))
        if rule.skip:
            continue
        out.append(
            Record(
                model_key=str(key),
                model_name=str(get_path(item, s.model.name) or key) if s.model.name else str(key),
                lab=str(get_path(item, s.model.lab)) if s.model.lab and get_path(item, s.model.lab) else None,
                benchmark_key=rule.benchmark or bench,
                benchmark_name=rule.benchmark_name,
                value=value,
                unit=rule.unit,
                scale=rule.scale,
                setting=str(get_path(item, s.setting) or "") if s.setting else "",
                provenance=rule.provenance,
                runner=rule.runner,
                source_url=rule.source_url or render(s.source_url, item),
                source_label=rule.source_label or render(s.source_label, item),
                as_of=to_date(get_path(item, s.as_of)) if s.as_of else None,
                raw={"path": path},
            )
        )
    return out
