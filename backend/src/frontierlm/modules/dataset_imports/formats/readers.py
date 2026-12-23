"""Format readers. All are generators of row batches; none loads a whole file into memory
(except JSON objects without a top-level array, which are capped at 256 MB)."""

from __future__ import annotations

import csv
import gzip
import io
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any, cast

from frontierlm.modules.dataset_imports.formats.archive import extract_zip
from frontierlm.modules.dataset_imports.formats.base import (
    DATA_EXTENSIONS,
    DataFile,
    FormatError,
    detect_format,
    split_hint_from_name,
)

UNREADABLE = "__unreadable__"
WRAPPER_KEYS = ("data", "rows", "examples", "items", "records", "samples", "instances", "questions")
MAX_JSON_OBJECT_BYTES = 256 * 1024 * 1024

csv.field_size_limit(min(sys.maxsize, 2**31 - 1))


def _open_text(path: Path) -> IO[str]:
    return io.TextIOWrapper(_open_bytes(path), encoding="utf-8-sig", errors="replace", newline="")


def _open_bytes(path: Path) -> IO[bytes]:
    if path.name.lower().endswith(".gz"):
        return cast(IO[bytes], gzip.open(path, "rb"))
    return cast(IO[bytes], path.open("rb"))


def _batched(rows: Iterator[dict[str, Any]], size: int) -> Iterator[list[dict[str, Any]]]:
    batch: list[dict[str, Any]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _unique_headers(raw: list[Any]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for i, h in enumerate(raw):
        name = str(h).strip() if h not in (None, "") else f"column_{i + 1}"
        if name in seen:
            seen[name] += 1
            name = f"{name}_{seen[name]}"
        else:
            seen[name] = 1
        out.append(name)
    return out


# ---- CSV / TSV ----------------------------------------------------------------------------------
def _csv_rows(f: DataFile) -> Iterator[dict[str, Any]]:
    with _open_text(f.path) as fh:
        if f.format == "tsv":
            delimiter = "\t"
        else:
            sample = fh.read(64 * 1024)
            fh.seek(0)
            try:
                delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
            except csv.Error:
                delimiter = ","
        reader = csv.reader(fh, delimiter=delimiter)
        try:
            header = _unique_headers(next(reader))
        except StopIteration:
            return
        for values in reader:
            if not values or all(v == "" for v in values):
                continue
            if len(values) > len(header):
                yield {UNREADABLE: f"row has {len(values)} columns, header has {len(header)}"}
                continue
            yield {
                h: (values[i] if i < len(values) and values[i] != "" else None) for i, h in enumerate(header)
            }


# ---- JSON / JSONL ----------------------------------------------------------------------------------
def _jsonl_rows(f: DataFile) -> Iterator[dict[str, Any]]:
    with _open_text(f.path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                yield {UNREADABLE: f"invalid JSON: {exc.msg}"}
                continue
            yield obj if isinstance(obj, dict) else {"value": obj}


def _first_char(path: Path) -> str:
    with _open_bytes(path) as fh:
        while chunk := fh.read(4096):
            for b in chunk.decode("utf-8-sig", errors="ignore"):
                if not b.isspace():
                    return b
    return ""


def _json_rows(f: DataFile) -> Iterator[dict[str, Any]]:
    import ijson  # type: ignore[import-untyped]

    first = _first_char(f.path)
    if first == "[":
        with _open_bytes(f.path) as fh:
            for obj in ijson.items(fh, "item", use_float=True):
                yield obj if isinstance(obj, dict) else {"value": obj}
        return
    if first != "{":
        raise FormatError(f"{f.name} is not a JSON array or object")
    # {"data": [...]} style wrappers, streamed when the key is a common one.
    with _open_bytes(f.path) as fh:
        for prefix, event, _ in ijson.parse(fh):
            if event == "start_array" and prefix in WRAPPER_KEYS:
                key = prefix
                break
        else:
            key = None
    if key:
        with _open_bytes(f.path) as fh:
            for obj in ijson.items(fh, f"{key}.item", use_float=True):
                yield obj if isinstance(obj, dict) else {"value": obj}
        return
    if f.size > MAX_JSON_OBJECT_BYTES:
        raise FormatError(f"{f.name}: large JSON must be an array, JSONL, or wrap rows in a 'data' key")
    with _open_text(f.path) as fh:
        doc = json.load(fh)
    lists = [
        v for v in doc.values() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v[:50])
    ]
    if lists:
        yield from max(lists, key=len)
    else:
        yield doc  # a single record


# ---- Parquet ----------------------------------------------------------------------------------
def _parquet_batches(f: DataFile, size: int) -> Iterator[list[dict[str, Any]]]:
    import pyarrow.parquet as pq  # type: ignore[import-untyped]

    try:
        pf = pq.ParquetFile(f.path)
    except Exception as exc:
        raise FormatError(f"{f.name}: unreadable Parquet ({exc})") from exc
    for batch in pf.iter_batches(batch_size=size):
        yield batch.to_pylist()


# ---- Excel ----------------------------------------------------------------------------------
def _xlsx_sheets(path: Path) -> list[str]:
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return [ws.title for ws in wb.worksheets if ws.max_row and ws.max_row > 1]
    finally:
        wb.close()


def _xlsx_rows(f: DataFile) -> Iterator[dict[str, Any]]:
    import openpyxl

    wb = openpyxl.load_workbook(f.path, read_only=True, data_only=True)
    try:
        ws = wb[f.sheet] if f.sheet else wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header: list[str] | None = None
        for values in rows:
            if header is None:
                if values and any(v not in (None, "") for v in values):
                    header = _unique_headers(list(values))
                continue
            if not values or all(v in (None, "") for v in values):
                continue
            yield {h: (values[i] if i < len(values) else None) for i, h in enumerate(header)}
    finally:
        wb.close()


# ---- public API ----------------------------------------------------------------------------------
def iter_batches(f: DataFile, size: int = 1000) -> Iterator[list[dict[str, Any]]]:
    if f.format == "parquet":
        yield from _parquet_batches(f, size)
        return
    rows = {
        "csv": _csv_rows,
        "tsv": _csv_rows,
        "jsonl": _jsonl_rows,
        "json": _json_rows,
        "xlsx": _xlsx_rows,
    }.get(f.format)
    if rows is None:
        raise FormatError(f"no reader for format '{f.format}'")
    yield from _batched(rows(f), size)


def count_rows(f: DataFile) -> int | None:
    """Exact row count when cheap (Parquet metadata) or by a streaming pass (text formats)."""
    if f.format == "parquet":
        import pyarrow.parquet as pq

        return pq.ParquetFile(f.path).metadata.num_rows
    return sum(len(b) for b in iter_batches(f, 5000))


def list_data_files(
    local_files: list[tuple[Path, str]], workdir: Path, max_archive_bytes: int
) -> tuple[list[DataFile], dict[str, Path]]:
    """Expand archives and sheets into data files; everything else is an asset (by relative path)."""
    data: list[DataFile] = []
    assets: dict[str, Path] = {}
    for path, name in local_files:
        fmt = detect_format(path, name)
        if fmt == "zip":
            dest = workdir / f"unzipped-{len(data)}-{path.stem}"
            for member in extract_zip(path, dest, max_archive_bytes):
                rel = member.relative_to(dest).as_posix()
                ext = Path(rel.lower().removesuffix(".gz")).suffix
                if ext in DATA_EXTENSIONS and DATA_EXTENSIONS[ext] != "zip":
                    data.extend(_expand(member, rel))
                else:
                    assets[rel] = member
                    assets.setdefault(Path(rel).name, member)
        else:
            data.extend(_expand(path, name, fmt))
    if not data:
        raise FormatError("no data files found (CSV, TSV, JSON, JSONL, Parquet or XLSX)")
    data.sort(key=lambda d: d.name)
    return data, assets


def _expand(path: Path, name: str, fmt: str | None = None) -> list[DataFile]:
    fmt = fmt or detect_format(path, name)
    size = path.stat().st_size
    if fmt == "xlsx":
        sheets = _xlsx_sheets(path)
        if not sheets:
            return []
        return [
            DataFile(
                path=path,
                name=f"{name}#{s}" if len(sheets) > 1 else name,
                format="xlsx",
                size=size,
                split_hint=split_hint_from_name(s) or split_hint_from_name(name),
                sheet=s,
            )
            for s in sheets
        ]
    return [DataFile(path=path, name=name, format=fmt, size=size, split_hint=split_hint_from_name(name))]
