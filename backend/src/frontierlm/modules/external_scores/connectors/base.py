"""What every connector produces, and helpers shared by the generic connectors.

A connector turns a source's raw data into ``Record`` objects. It knows a *format* (a CSV
archive, a JSON API, a Hugging Face dataset, an HTML table), never a particular benchmark or model:
which columns, fields and files to read comes from the source's YAML config.
"""

from __future__ import annotations

import asyncio
import fnmatch
import re
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.models import Provenance

USER_AGENT = "FrontierLM-benchmark-sync/1.0"
MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024


@dataclass(slots=True)
class Record:
    model_key: str
    model_name: str
    benchmark_key: str  # as the source names it; the sync maps it to a catalog benchmark
    value: float
    lab: str | None = None
    benchmark_name: str | None = None
    unit: str | None = None
    scale: float | str | None = None  # multiplier, "auto", or None (use the source default)
    stderr: float | None = None
    setting: str = ""
    provenance: Provenance | None = None  # None → the source's default
    runner: str | None = None
    source_url: str | None = None
    source_label: str | None = None
    notes: str = ""
    as_of: date | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class FetchContext:
    http: httpx.AsyncClient
    source_slug: str
    api_key: str | None = None
    is_model: Callable[[str], bool] | None = None  # does a name belong to a known lab's model?


class ConnectorSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_pattern: str | None = Field(
        None,
        description="Regex over the source's model name with a 'model' group (and optionally 'setting'), "
        "e.g. '^(?P<model>.+?) \\((?P<setting>FC|Prompt)\\)$' splits 'Gemini-2.5-Flash (FC)'",
    )

    reported_by: str | None = Field(
        None,
        description="A lab (catalog key or name) whose own tables these are: its models' rows are "
        "lab-reported, other labs' rows are 'reported by' it",
    )
    keep_missing: bool = Field(
        False, description="Keep results the source stops showing (model pages drop older models)"
    )
    skip_models: list[str] = Field(
        default_factory=list, description="Globs over model names that aren't models, e.g. 'Human baseline*'"
    )

    @field_validator("model_pattern")
    @classmethod
    def _compiles(cls, v: str | None) -> str | None:
        if v is not None:
            if "(?P<model>" not in v:
                raise ValueError("model_pattern needs a (?P<model>…) group")
            re.compile(v)
        return v


def split_model(rec: Record, pattern: str) -> None:
    """Apply a source's model_pattern: keep the model part, move the rest into the setting."""
    for attr in ("model_key", "model_name"):
        m = re.fullmatch(pattern, getattr(rec, attr).strip())
        if not m:
            continue
        setattr(rec, attr, m.group("model").strip())
        extra = (m.groupdict().get("setting") or "").strip()
        if extra and extra not in rec.setting:
            rec.setting = f"{rec.setting} · {extra}" if rec.setting else extra


class Connector:
    name: ClassVar[str]
    Settings: ClassVar[type[ConnectorSettings]]
    needs_key: ClassVar[bool] = False

    async def fetch(self, settings: Any, ctx: FetchContext) -> AsyncIterator[Record]:
        raise NotImplementedError
        yield  # pragma: no cover


# ---- shared settings blocks ------------------------------------------------------------------
class Columns(BaseModel):
    """Column (or field-path) names to read, in order of preference: the first non-empty wins."""

    model_config = ConfigDict(extra="forbid")

    model_key: list[str] = Field(default_factory=list)
    model_name: list[str] = Field(default_factory=list)
    lab: list[str] = Field(default_factory=list)
    score: list[str] = Field(default_factory=list)
    stderr: list[str] = Field(default_factory=list)
    setting: list[str] = Field(default_factory=list)
    source_url: list[str] = Field(default_factory=list)
    source_label: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    as_of: list[str] = Field(default_factory=list)

    def merged(self, override: Columns | None) -> Columns:
        if override is None:
            return self
        data = self.model_dump()
        data.update({k: v for k, v in override.model_dump().items() if v})
        return Columns.model_validate(data)


class Rule(BaseModel):
    """Per-file / per-benchmark overrides. ``match`` is a glob on the file or benchmark key."""

    model_config = ConfigDict(extra="forbid")

    match: str
    skip: bool = False
    benchmark: str | None = None  # key to use instead of the file / field name
    benchmark_name: str | None = None
    unit: str | None = None
    scale: float | str | None = None
    provenance: Provenance | None = None
    runner: str | None = None
    source_url: str | None = None
    source_label: str | None = None
    columns: Columns | None = None


def matching_rules(rules: list[Rule], name: str) -> list[Rule]:
    return [r for r in rules if fnmatch.fnmatchcase(name, r.match)]


def merge_rules(rules: list[Rule]) -> Rule:
    """Later rules win, field by field (so a specific rule can follow a general one)."""
    out: dict[str, Any] = {"match": "*"}
    cols: Columns | None = None
    for r in rules:
        for k, v in r.model_dump(exclude={"match", "columns"}).items():
            if v not in (None, False) or (k == "skip" and v):
                out[k] = v
        if r.columns:
            cols = r.columns if cols is None else cols.merged(r.columns)
    out["columns"] = cols
    return Rule.model_validate(out)


# ---- value helpers ---------------------------------------------------------------------------
def get_path(obj: Any, path: str) -> Any:
    """'model_creator.name' → obj['model_creator']['name']; missing → None."""
    cur = obj
    for part in path.split("."):
        if isinstance(cur, Mapping):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def first(row: Any, names: list[str]) -> Any:
    for n in names:
        v = get_path(row, n)
        if v not in (None, ""):
            return v
    return None


_NUM = re.compile(r"[-+]?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?|[-+]?\.\d+")


def to_float(v: Any) -> float | None:
    """Numbers, and strings like '62.4%', '1,438', '60.4 fixes'. Booleans are not scores."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int | float):
        return float(v)
    m = _NUM.search(str(v))
    if not m:
        return None
    try:
        return float(m.group().replace(",", ""))
    except ValueError:
        return None


def to_date(v: Any) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for parse in (lambda x: datetime.fromisoformat(x.replace("Z", "+00:00")).date(), date.fromisoformat):
        try:
            return parse(s[:10] if len(s) >= 10 and s[4] == "-" else s)
        except ValueError:
            continue
    return None


def is_url(v: Any) -> bool:
    return isinstance(v, str) and v.strip().lower().startswith(("http://", "https://"))


def split_source(url_value: Any, label_value: Any) -> tuple[str | None, str | None]:
    """Sources put a URL or a name in either column; sort them out."""
    url = url_value.strip() if is_url(url_value) else None
    label = str(label_value).strip() if label_value not in (None, "") else None
    if label and is_url(label):
        url = url or label
        label = None
    return url, label


def render(template: str | None, item: Any) -> str | None:
    """'https://x.ai/models/{slug}' with fields from the item; None if a field is missing."""
    if not template:
        return None
    missing = False

    def sub(m: re.Match[str]) -> str:
        nonlocal missing
        v = get_path(item, m.group(1))
        if v in (None, ""):
            missing = True
            return ""
        return str(v)

    out = re.sub(r"\{([a-zA-Z0-9_.]+)\}", sub, template)
    return None if missing else out


RETRY_STATUS = {429, 500, 502, 503, 504}


async def download(
    ctx: FetchContext, url: str, headers: dict[str, str] | None = None, attempts: int = 4
) -> bytes:
    """GET a file whole, retrying timeouts, dropped connections and 429/5xx with backoff."""
    hdrs = {"user-agent": USER_AGENT, **(headers or {})}
    for attempt in range(attempts):
        last = attempt == attempts - 1
        try:
            async with ctx.http.stream("GET", url, headers=hdrs, follow_redirects=True) as r:
                if r.status_code in RETRY_STATUS and not last:
                    wait = to_float(r.headers.get("retry-after")) or 2**attempt
                    await asyncio.sleep(min(wait, 30))
                    continue
                if r.status_code >= 400:
                    raise ValidationError(f"{url} answered {r.status_code}")
                chunks, size = [], 0
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_DOWNLOAD_BYTES:
                        raise ValidationError(f"{url} is larger than {MAX_DOWNLOAD_BYTES // 2**20} MB")
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.TransportError:  # includes timeouts; the partial body is discarded
            if last:
                raise
            await asyncio.sleep(2**attempt)
    raise AssertionError("unreachable")


def _brief(text: str) -> str:
    """An error body without HTML markup, cut short."""
    plain = " ".join(re.sub(r"<[^>]+>", " ", text).split())
    return plain[:200]


async def get_with_retry(
    ctx: FetchContext,
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    attempts: int = 4,
) -> httpx.Response:
    """GET, retrying timeouts and 429/5xx with exponential backoff (honours Retry-After)."""
    hdrs = {"user-agent": USER_AGENT, **(headers or {})}
    for attempt in range(attempts):
        try:
            r = await ctx.http.get(url, params=params, headers=hdrs, follow_redirects=True)
        except (httpx.TimeoutException, httpx.TransportError):
            if attempt == attempts - 1:
                raise
            await asyncio.sleep(2**attempt)
            continue
        if r.status_code not in RETRY_STATUS or attempt == attempts - 1:
            return r
        wait = to_float(r.headers.get("retry-after")) or 2**attempt
        await asyncio.sleep(min(wait, 30))
    raise AssertionError("unreachable")


def raise_for_status(r: httpx.Response, what: str) -> None:
    if r.status_code in (401, 403):
        raise ValidationError(f"{what}: the API rejected the key ({r.status_code})")
    if r.status_code == 429:
        raise ValidationError(f"{what}: rate limited (429); it will be retried on the next sync")
    if r.status_code >= 400:
        raise ValidationError(f"{what} answered {r.status_code}: {_brief(r.text)}")
