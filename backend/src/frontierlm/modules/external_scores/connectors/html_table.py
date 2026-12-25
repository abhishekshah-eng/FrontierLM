"""A leaderboard published as an HTML <table> (server-rendered pages only; no JavaScript runs).

Columns are picked by their header text, so a site that adds or reorders columns keeps working.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import ClassVar
from urllib.parse import urljoin

from pydantic import Field

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.connectors.base import (
    Columns,
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
    download,
    first,
    to_date,
    to_float,
)


@dataclass
class Table:
    headers: list[str] = field(default_factory=list)
    rows: list[list[tuple[str, str | None]]] = field(default_factory=list)  # (text, first link)


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[Table] = []
        self._stack: list[Table] = []
        self._row: list[tuple[str, str | None]] | None = None
        self._cell: list[str] | None = None
        self._link: str | None = None
        self._is_header = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._stack.append(Table())
        elif not self._stack:
            return
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell, self._link, self._is_header = [], None, tag == "th"
        elif tag == "a" and self._cell is not None and self._link is None:
            self._link = dict(attrs).get("href")
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if not self._stack:
            return
        table = self._stack[-1]
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append((" ".join("".join(self._cell).split()), self._link))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row and self._is_header and not table.headers:
                table.headers = [t for t, _ in self._row]
            elif self._row:
                table.rows.append(self._row)
            self._row = None
        elif tag == "table":
            self.tables.append(self._stack.pop())

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def parse_tables(html: str) -> list[Table]:
    p = _TableParser()
    p.feed(html)
    for t in p.tables:  # no <th>: use the first row as the header
        if not t.headers and t.rows:
            t.headers = [x for x, _ in t.rows.pop(0)]
    return p.tables


class HtmlTableSettings(ConnectorSettings):
    url: str
    table_with_header: str = Field(..., description="Pick the table whose header has this text")
    columns: Columns
    benchmark: str
    benchmark_name: str | None = None
    unit: str | None = None
    setting: str = ""


class HtmlTableConnector(Connector):
    name: ClassVar[str] = "html_table"
    Settings: ClassVar[type[ConnectorSettings]] = HtmlTableSettings

    async def fetch(self, settings: HtmlTableSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        html = (await download(ctx, settings.url)).decode("utf-8", errors="replace")
        for rec in records_from_html(html, settings):
            yield rec


def records_from_html(html: str, s: HtmlTableSettings) -> list[Record]:
    want = s.table_with_header.lower()
    table = next((t for t in parse_tables(html) if any(want in h.lower() for h in t.headers)), None)
    if table is None:
        raise ValidationError(
            f"no table with a '{s.table_with_header}' column at {s.url} (is the page rendered by JavaScript?)"
        )
    index = {h.strip().lower(): i for i, h in enumerate(table.headers)}
    out: list[Record] = []
    for cells in table.rows:
        row = {h: cells[i][0] for h, i in index.items() if i < len(cells)}
        links = {h: cells[i][1] for h, i in index.items() if i < len(cells)}
        lower = lambda names: [n.lower() for n in names]  # noqa: E731
        key = first(row, lower(s.columns.model_key))
        value = to_float(first(row, lower(s.columns.score)))
        if not key or value is None:
            continue
        link = first(links, lower(s.columns.model_key))
        out.append(
            Record(
                model_key=key,
                model_name=first(row, lower(s.columns.model_name)) or key,
                lab=first(row, lower(s.columns.lab)),
                benchmark_key=s.benchmark,
                benchmark_name=s.benchmark_name,
                value=value,
                unit=s.unit,
                stderr=to_float(first(row, lower(s.columns.stderr))),
                setting=s.setting or (first(row, lower(s.columns.setting)) or ""),
                source_url=urljoin(s.url, link) if link else s.url,
                as_of=to_date(first(row, lower(s.columns.as_of))),
                raw=row,
            )
        )
    return out
