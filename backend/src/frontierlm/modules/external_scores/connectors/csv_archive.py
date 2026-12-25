"""CSV files, alone or inside a ZIP: one benchmark per file (or per configured column)."""

from __future__ import annotations

import csv
import fnmatch
import io
import zipfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field

from frontierlm.core.errors import ValidationError
from frontierlm.modules.external_scores.connectors.base import (
    Columns,
    Connector,
    ConnectorSettings,
    FetchContext,
    Record,
    Rule,
    download,
    first,
    matching_rules,
    merge_rules,
    split_source,
    to_date,
    to_float,
)

MAX_FILES = 2000


class Manifest(BaseModel):
    """A file in the archive that describes the others (which column is the score, its scale…)."""

    model_config = ConfigDict(extra="forbid")

    file: str
    file_column: str
    score_column: str
    name_column: str | None = None
    scale_column: str | None = Field(None, description="score × scale = fraction of the maximum")


class ModelDirectory(BaseModel):
    """A file in the archive that names the models (id → display name, developer)."""

    model_config = ConfigDict(extra="forbid")

    file: str
    key_column: str
    name_column: str
    lab_column: str | None = None


class WideScore(BaseModel):
    """One of several score columns in each row (a 'wide' table: one row per model)."""

    model_config = ConfigDict(extra="forbid")

    column: str
    benchmark: str


@dataclass(frozen=True, slots=True)
class FileInfo:
    score_column: str | None
    name: str | None
    scale: float | None


class CsvArchiveSettings(ConnectorSettings):
    url: str
    include: list[str] = Field(default_factory=lambda: ["*.csv"])
    exclude: list[str] = Field(default_factory=list)
    columns: Columns
    rules: list[Rule] = Field(default_factory=list)
    benchmark_key: str = Field("{stem}", description="'{stem}' = the file name without .csv")
    manifest: Manifest | None = None
    models: ModelDirectory | None = None
    scores: list[WideScore] = Field(default_factory=list, description="Wide tables: score columns per row")


class CsvArchiveConnector(Connector):
    name: ClassVar[str] = "csv_archive"
    Settings: ClassVar[type[ConnectorSettings]] = CsvArchiveSettings

    async def fetch(self, settings: CsvArchiveSettings, ctx: FetchContext) -> AsyncIterator[Record]:
        data = await download(ctx, settings.url)
        files = _files(data, settings.url)
        info = _manifest(files, settings.manifest) if settings.manifest else {}
        names = _model_directory(files, settings.models) if settings.models else {}
        for path, text in files:
            name = PurePosixPath(path).name
            if not any(fnmatch.fnmatchcase(name, p) for p in settings.include):
                continue
            if any(fnmatch.fnmatchcase(name, p) for p in settings.exclude):
                continue
            rule = merge_rules(matching_rules(settings.rules, name))
            if rule.skip:
                continue
            stem = PurePosixPath(name).stem
            key = rule.benchmark or settings.benchmark_key.replace("{stem}", stem)
            cols = settings.columns.merged(rule.columns)
            meta = info.get(name)
            if meta and not (rule.columns and rule.columns.score):
                if meta.score_column:
                    cols = cols.model_copy(update={"score": [meta.score_column, *cols.score]})
                update: dict[str, object] = {}
                if meta.name and not rule.benchmark_name:
                    update["benchmark_name"] = meta.name
                if meta.scale is not None and rule.scale is None:
                    update["scale"], update["unit"] = meta.scale * 100, rule.unit or "%"
                rule = rule.model_copy(update=update)
            if settings.scores:
                recs = [
                    rec
                    for w in settings.scores
                    for rec in parse_csv(
                        text,
                        cols.model_copy(update={"score": [w.column]}),
                        merge_rules([rule, *matching_rules(settings.rules, w.benchmark)]),
                        w.benchmark,
                        name,
                    )
                ]
            else:
                recs = parse_csv(text, cols, rule, key, name)
            for rec in recs:
                if rec.model_key in names:
                    display, lab = names[rec.model_key]
                    if rec.model_name == rec.model_key and display:
                        rec.model_name = display
                    rec.lab = rec.lab or lab
                yield rec


def _manifest(files: list[tuple[str, str]], m: Manifest) -> dict[str, FileInfo]:
    text = next((t for p, t in files if PurePosixPath(p).name == m.file), None)
    if text is None:
        return {}
    out: dict[str, FileInfo] = {}
    for row in csv.DictReader(io.StringIO(text)):
        target = (row.get(m.file_column) or "").strip()
        if not target:
            continue
        out[PurePosixPath(target).name] = FileInfo(
            score_column=(row.get(m.score_column) or "").strip() or None,
            name=(row.get(m.name_column) or "").strip() or None if m.name_column else None,
            scale=to_float(row.get(m.scale_column)) if m.scale_column else None,
        )
    return out


def _model_directory(files: list[tuple[str, str]], m: ModelDirectory) -> dict[str, tuple[str, str | None]]:
    text = next((t for p, t in files if PurePosixPath(p).name == m.file), None)
    if text is None:
        return {}
    out: dict[str, tuple[str, str | None]] = {}
    for row in csv.DictReader(io.StringIO(text)):
        key = (row.get(m.key_column) or "").strip()
        if key:
            lab = (row.get(m.lab_column) or "").strip() or None if m.lab_column else None
            out[key] = ((row.get(m.name_column) or "").strip(), lab)
    return out


def _files(data: bytes, url: str) -> list[tuple[str, str]]:
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".csv")]
            if len(infos) > MAX_FILES:
                raise ValidationError(f"archive has more than {MAX_FILES} CSV files")
            return [(i.filename, z.read(i).decode("utf-8-sig", errors="replace")) for i in infos]
    return [(PurePosixPath(url.split("?")[0]).name or "data.csv", data.decode("utf-8-sig", errors="replace"))]


def parse_csv(text: str, cols: Columns, rule: Rule, benchmark_key: str, file_name: str) -> list[Record]:
    out: list[Record] = []
    for row in csv.DictReader(io.StringIO(text)):
        key = first(row, cols.model_key)
        value = to_float(first(row, cols.score))
        if not key or value is None:
            continue
        url, label = split_source(first(row, cols.source_url), first(row, cols.source_label))
        out.append(
            Record(
                model_key=str(key).strip(),
                model_name=str(first(row, cols.model_name) or key).strip(),
                lab=(str(first(row, cols.lab)).strip() or None) if first(row, cols.lab) else None,
                benchmark_key=benchmark_key,
                benchmark_name=rule.benchmark_name,
                value=value,
                unit=rule.unit,
                scale=rule.scale,
                stderr=to_float(first(row, cols.stderr)),
                setting=str(first(row, cols.setting) or "").strip(),
                provenance=rule.provenance,
                runner=rule.runner,
                source_url=rule.source_url or url,
                source_label=rule.source_label or label,
                notes=str(first(row, cols.notes) or "").strip(),
                as_of=to_date(first(row, cols.as_of)),
                raw={"file": file_name, **{k: v for k, v in row.items() if k and v not in (None, "")}},
            )
        )
    return out
