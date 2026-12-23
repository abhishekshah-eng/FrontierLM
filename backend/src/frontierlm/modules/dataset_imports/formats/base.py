from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

DATA_EXTENSIONS = {
    ".csv": "csv",
    ".tsv": "tsv",
    ".json": "json",
    ".jsonl": "jsonl",
    ".ndjson": "jsonl",
    ".parquet": "parquet",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
    ".zip": "zip",
}
UNSUPPORTED_HINTS = {".xls": "Legacy .xls is not supported — save the sheet as .xlsx or CSV."}

_SPLITS = {
    "train": "train",
    "training": "train",
    "test": "test",
    "testing": "test",
    "validation": "validation",
    "valid": "validation",
    "val": "validation",
    "dev": "dev",
    "eval": "test",
}


class FormatError(ValueError):
    """The file can't be read in the detected format."""


@dataclass(slots=True)
class DataFile:
    path: Path  # local path (worker temp dir)
    name: str  # display name, relative to the upload (e.g. "data/train.csv" or "book.xlsx#Sheet1")
    format: str
    size: int
    split_hint: str | None = None
    sheet: str | None = None


def _ext(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".gz"):
        lower = lower[:-3]
    return Path(lower).suffix


def detect_format(path: Path, name: str | None = None) -> str:
    """Format from extension, confirmed by magic bytes where possible."""
    name = name or path.name
    ext = _ext(name)
    if ext in UNSUPPORTED_HINTS:
        raise FormatError(UNSUPPORTED_HINTS[ext])
    with path.open("rb") as f:
        head = f.read(8)
    if head.startswith(b"PAR1"):
        return "parquet"
    if head.startswith(b"PK\x03\x04"):
        return "xlsx" if ext in (".xlsx", ".xlsm") else "zip"
    if ext in DATA_EXTENSIONS:
        fmt = DATA_EXTENSIONS[ext]
        if fmt in ("parquet", "zip", "xlsx"):
            raise FormatError(f"{name} does not look like a valid {fmt} file")
        return fmt
    raise FormatError(
        f"Unsupported file type '{ext or name}'. Use CSV, TSV, JSON, JSONL, Parquet, XLSX or ZIP."
    )


def split_hint_from_name(name: str) -> str | None:
    """'data/mmlu_test-00000.csv' → 'test'; 'Sheet1' → None."""
    tokens = re.split(r"[^a-z]+", Path(name.split("#")[-1]).stem.lower())
    for t in tokens:
        if t in _SPLITS:
            return _SPLITS[t]
    return None
