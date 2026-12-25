"""Results tables on model pages and model cards: one axis lists benchmarks, the other models.

This is how labs publish (Google's and Anthropic's model pages, the tables in DeepSeek's, Kimi's
and Qwen's Hugging Face cards, OpenAI's simple-evals README). The reader:

* reads HTML tables (expanding rowspan/colspan) and markdown tables;
* keeps each cell's parts apart, so '57.6%' + 'Xhigh effort' is a value and a setting, and
  'Agentic coding' + 'Terminal-Bench 4.1' is a category and a benchmark;
* skips category rows, blanks ('—', 'n/a') and footnote marks;
* keeps only tables where at least ``min_known_models`` headers name a model of a known lab, so
  architecture or sampling-parameter tables are left alone.

Pages come from a list of URLs or from the newest model repos of Hugging Face authors.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.connectors.base import (
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
    download,
    get_with_retry,
    raise_for_status,
    to_date,
)

BLANKS = {"", "-", "—", "–", "n/a", "na", "n.a.", "/", "x", "?", "tbd", "--"}
_FOOTNOTE = re.compile(r"^(?:[*†‡§¶#^]+|\[\^?\w{1,3}\]|\(\w\)|\d{1,2}|[a-z])$")
_VALUE = re.compile(r"^[<>≈~]?\s*(-?\d[\d,]*(?:\.\d+)?)\s*(%|pp|pts?)?(?:\s*[±\u00b1]\s*[\d.]+%?)?$")
MAX_PAGES = 40


@dataclass
class Cell:
    parts: list[str] = field(default_factory=list)
    header: bool = False

    @property
    def text(self) -> str:
        return " ".join(self.parts)


Grid = list[list[Cell]]


def _clean(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").split())


def meaningful(parts: list[str]) -> list[str]:
    """Parts without footnote marks (and without footnote refs glued to the end of a part)."""
    out = []
    for p in parts:
        p = re.sub(r"\s*(?:\[\^?\w{1,3}\]|[*†‡§¶]+)$", "", p).strip()
        if p and not _FOOTNOTE.match(p):
            out.append(p)
    return out


class _GridParser(HTMLParser):
    """HTML tables as grids; nested tables are read separately."""

    BREAKS = {"br", "sup", "sub", "small", "span", "div", "p", "strong", "b", "em", "i", "li", "img"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.grids: list[Grid] = []
        self._tables: list[tuple[list[tuple[list[Cell], bool]], dict[tuple[int, int], Cell]]] = []
        self._row: list[tuple[Cell, int, int]] | None = None
        self._row_hidden = False
        self._cell: Cell | None = None
        self._buf: list[str] = []
        self._span = (1, 1)

    def _flush(self) -> None:
        if self._cell is not None:
            t = _clean("".join(self._buf))
            if t:
                self._cell.parts.append(t)
        self._buf = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "table":
            self._tables.append(([], {}))
        elif not self._tables:
            return
        elif tag == "tr":
            self._row, self._row_hidden = [], a.get("aria-hidden") == "true"
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._buf = Cell(header=tag == "th"), []
            span = lambda k: max(1, min(int(a[k]) if a.get(k, "").isdigit() else 1, 50))  # noqa: E731
            self._span = (span("rowspan"), span("colspan"))
        elif tag in self.BREAKS and self._cell is not None:
            self._flush()
            if tag == "img" and a.get("alt"):
                self._cell.parts.append(_clean(a["alt"]))

    def handle_endtag(self, tag: str) -> None:
        if not self._tables:
            return
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._flush()
            self._row.append((self._cell, *self._span))
            self._cell = None
        elif tag in self.BREAKS and self._cell is not None:
            self._flush()
        elif tag == "tr" and self._row is not None:
            rows, pending = self._tables[-1]
            r = len(rows)
            out: list[Cell] = []
            col = 0
            for cell, rs, cs in self._row:
                while (r, col) in pending:
                    out.append(pending.pop((r, col)))
                    col += 1
                for dc in range(cs):
                    out.append(cell)
                    for dr in range(1, rs):
                        pending[(r + dr, col + dc)] = cell
                col += cs
            while (r, col) in pending:
                out.append(pending.pop((r, col)))
                col += 1
            rows.append((out, self._row_hidden))
            self._row = None
        elif tag == "table":
            rows, _ = self._tables.pop()
            self.grids.append([cells for cells, hidden in rows if cells and not hidden])

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._buf.append(data)


def html_grids(html: str) -> list[Grid]:
    p = _GridParser()
    p.feed(html)
    p.close()
    return p.grids


def _md_cell(raw: str) -> Cell:
    """A markdown cell; inline HTML (<sup>, <br>) splits it into parts."""
    raw = re.sub(r"\*\*|__|`", "", raw.strip())
    raw = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", raw)  # [text](link) → text
    raw = re.sub(r"\[\^(\w+)\]", r"<sup>[^\1]</sup>", raw)  # footnote refs
    parts = [
        _clean(re.sub(r"<[^>]+>", "", p)) for p in re.split(r"<\s*(?:br|/?sup|/?sub|/?small)\s*/?>", raw)
    ]
    return Cell(parts=[p for p in parts if p])


def markdown_grids(text: str) -> list[Grid]:
    """Pipe tables (header, '---' separator, rows) as grids, plus any HTML tables in the text."""
    grids: list[Grid] = []
    lines = text.splitlines()
    i = 0
    sep = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
    while i < len(lines) - 1:
        if "|" in lines[i] and sep.match(lines[i + 1]):
            block = [lines[i]]
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                block.append(lines[j])
                j += 1
            grid: Grid = []
            for n, line in enumerate(block):
                cells = [_md_cell(c) for c in line.strip().strip("|").split("|")]
                for c in cells:
                    c.header = n == 0
                grid.append(cells)
            grids.append(grid)
            i = j
        else:
            i += 1
    return grids + html_grids(text)


@dataclass(frozen=True, slots=True)
class Value:
    number: float
    unit: str | None
    notes: list[str]


def parse_value(cell: Cell) -> Value | None:
    """The cell's first part as a number ('57.6%', '1,438', '83.3'), the rest as notes."""
    parts = cell.parts
    if not parts:
        return None
    head = re.sub(r"\s*(?:\[\^?\w{1,3}\]|[*†‡§¶]+)$", "", parts[0]).strip()
    if head.lower() in BLANKS:
        return None
    m = _VALUE.match(head)
    if not m:
        return None
    unit = "%" if m.group(2) == "%" else None
    return Value(float(m.group(1).replace(",", "")), unit, meaningful(parts[1:]))


_QUALIFIER = re.compile(r"\s+((?:w/o?|with|without|no)\.?\s+(?:tools?|python|search|code|sub))$", re.I)


def split_benchmark(label: str) -> tuple[str, list[str]]:
    """'GPQA Diamond (Pass@1)' → 'GPQA Diamond', ['Pass@1']; 'HLE w/ tools' → 'HLE', ['w/ tools'].
    What a run measured or how it was run is a setting, so publishers' names line up."""
    notes: list[str] = []
    while True:
        m = re.search(r"\s*\(([^()]+)\)$", label) or _QUALIFIER.search(label)
        if not m or not label[: m.start()].strip():
            break
        notes.insert(0, m.group(1).strip())
        label = label[: m.start()].strip()
    return label, notes


def _setting(parts: list[str]) -> str:
    return " · ".join(p.strip("() ") for p in parts if p.strip("() "))


class Page(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    link: str | None = Field(None, description="Page to link to, if not the URL read (e.g. a raw README)")
    as_of: date | None = None


class HuggingFaceAuthors(BaseModel):
    """The newest model cards of these Hugging Face authors."""

    model_config = ConfigDict(extra="forbid")

    authors: list[str]
    include: list[str] = Field(default_factory=lambda: ["*"], description="Globs on the repo name")
    exclude: list[str] = Field(default_factory=list)
    limit: int = Field(10, ge=1, le=MAX_PAGES, description="Newest N repos per author")


class ModelPrefix(BaseModel):
    """Pages that drop the family name ('Opus 5.6' on Anthropic's page): add it back."""

    model_config = ConfigDict(extra="forbid")

    match: list[str] = Field(description="Globs (any case) on the header text")
    prefix: str


class MatrixSettings(ConnectorSettings):
    pages: list[Page] = Field(default_factory=list)
    huggingface: HuggingFaceAuthors | None = None
    format: Literal["auto", "html", "markdown"] = "auto"
    orientation: Literal["benchmarks_in_rows", "models_in_rows"] = "benchmarks_in_rows"
    min_known_models: int = Field(2, ge=1, description="Read a table only if this many headers name a model")
    benchmark_column: int | None = Field(None, description="Label column with the benchmark; default: auto")
    setting_columns: list[int] | None = Field(None, description="Label columns that qualify the run")
    exclude_benchmarks: list[str] = Field(default_factory=list, description="Globs on benchmark names")
    model_prefixes: list[ModelPrefix] = Field(default_factory=list)
    source_label: str | None = None


class MatrixConnector(Connector):
    name: ClassVar[str] = "matrix"
    Settings: ClassVar[type[ConnectorSettings]] = MatrixSettings

    async def fetch(self, settings: MatrixSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        pages = list(settings.pages)
        if settings.huggingface:
            pages += await _hf_pages(settings.huggingface, ctx)
        if not pages:
            raise ValidationError("set pages or huggingface")
        is_model = ctx.is_model or (lambda _name: True)
        for page in pages[:MAX_PAGES]:
            text = (await download(ctx, page.url)).decode("utf-8", errors="replace")
            md = settings.format == "markdown" or (
                settings.format == "auto" and page.url.split("?")[0].endswith(".md")
            )
            for grid in markdown_grids(text) if md else html_grids(text):
                for rec in records_from_grid(grid, settings, page, is_model):
                    yield rec


async def _hf_pages(hf: HuggingFaceAuthors, ctx: FetchContext) -> list[Page]:
    pages: list[Page] = []
    for author in hf.authors:
        url = "https://huggingface.co/api/models"
        params = {"author": author, "sort": "createdAt", "direction": "-1", "limit": str(hf.limit * 4)}
        r = await get_with_retry(ctx, url, params=params)
        raise_for_status(r, url)
        picked = 0
        for m in r.json():
            repo = str(m.get("id", ""))
            name = repo.split("/")[-1]
            if not any(fnmatch.fnmatchcase(name, p) for p in hf.include):
                continue
            if any(fnmatch.fnmatchcase(name, p) for p in hf.exclude):
                continue
            pages.append(
                Page(
                    url=f"https://huggingface.co/{repo}/raw/main/README.md",
                    link=f"https://huggingface.co/{repo}",
                    as_of=to_date(m.get("createdAt")),
                )
            )
            picked += 1
            if picked >= hf.limit:
                break
    return pages


def _transpose(grid: Grid) -> Grid:
    width = max(len(r) for r in grid)
    return [[r[c] if c < len(r) else Cell() for r in grid] for c in range(width)]


def records_from_grid(
    grid: Grid, s: MatrixSettings, page: Page, is_model: Callable[[str], bool]
) -> list[Record]:
    if len(grid) < 2:
        return []
    if s.orientation == "models_in_rows":
        grid = _transpose(grid)
    header, body = grid[0], grid[1:]
    width = max(len(r) for r in grid)

    def is_label(col: int) -> bool:
        cells = [r[col] for r in body if col < len(r) and r[col].parts]
        return bool(cells) and sum(parse_value(c) is not None for c in cells) / len(cells) < 0.5

    # leading columns of (mostly) text label the row; the rest are models (an empty column, like
    # a model-family heading, is not a label)
    labels = 0
    while labels < width and is_label(labels):
        labels += 1
    models: dict[int, tuple[str, str]] = {}
    for col in range(labels, width):
        parts = meaningful(header[col].parts) if col < len(header) else []
        if not parts:
            continue
        name = parts[0]
        for mp in s.model_prefixes:
            if any(fnmatch.fnmatchcase(name.lower(), g.lower()) for g in mp.match):
                name = mp.prefix + name
                break
        if is_model(name):
            models[col] = (name, _setting(parts[1:]))
    if labels == 0 or len(models) < s.min_known_models:
        return []

    names = [h.text.lower() for h in header[:labels]]
    bench_col = s.benchmark_column
    if bench_col is None:
        bench_col = next((i for i, n in enumerate(names) if "benchmark" in n or "eval" in n), labels - 1)
    setting_cols = s.setting_columns
    if setting_cols is None:
        setting_cols = [
            i
            for i, n in enumerate(names)
            if i != bench_col and any(w in n for w in ("note", "setting", "mode", "prompt"))
        ]
    if bench_col >= labels:
        return []

    # 'Category / Benchmark' labels: a row with only the category doesn't name its benchmark
    counts = sorted(
        len(meaningful(r[bench_col].parts)) for r in body if bench_col < len(r) and r[bench_col].parts
    )
    typical = counts[len(counts) // 2] if counts else 1

    out: list[Record] = []
    for row in body:
        if bench_col >= len(row):
            continue
        bench_parts = meaningful(row[bench_col].parts)
        if not bench_parts or len(bench_parts) < min(typical, 2):
            continue
        trailing: list[str] = []  # 'DROP' + '(F1, 3-shot)': the bracketed part qualifies the run
        while len(bench_parts) > 1 and re.fullmatch(r"\(.*\)", bench_parts[-1]):
            trailing.insert(0, bench_parts.pop())
        # 'Category / Benchmark' tables name the benchmark in part <typical>; parts past it
        # ('Claw-Eval' + 'Avg') qualify the run
        at = min(max(typical, 1), len(bench_parts)) - 1
        trailing = bench_parts[at + 1 :] + trailing
        bench, more = split_benchmark(bench_parts[at])
        trailing = more + trailing
        label = " ".join(bench_parts).lower()
        if any(
            fnmatch.fnmatchcase(t, p.lower()) for t in (label, bench.lower()) for p in s.exclude_benchmarks
        ):
            continue
        qualifiers = [
            p for c in setting_cols if c < len(row) and c != bench_col for p in meaningful(row[c].parts)
        ] + trailing
        for col, (model, model_setting) in models.items():
            if col >= len(row) or row[col] is row[bench_col]:
                continue  # a category row spanning the table
            v = parse_value(row[col])
            if v is None:
                continue
            setting = " · ".join(x for x in (_setting(qualifiers), model_setting, _setting(v.notes)) if x)
            out.append(
                Record(
                    model_key=model,
                    model_name=model,
                    benchmark_key=bench,
                    benchmark_name=bench,
                    value=v.number,
                    unit=v.unit,
                    setting=setting,
                    source_url=page.link or page.url,
                    source_label=s.source_label,
                    as_of=page.as_of,
                    raw={
                        "row": [c.text for c in row][:12],
                        "column": header[col].text if col < len(header) else "",
                    },
                )
            )
    return out
