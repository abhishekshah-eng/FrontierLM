from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from frontierlm.modules.dataset_imports.formats import DataFile, iter_batches, list_data_files
from frontierlm.modules.dataset_imports.formats.readers import UNREADABLE
from frontierlm.modules.dataset_imports.normalizer import RawRecord


class SourceError(Exception):
    """A source can't be fetched or read. ``retryable`` marks transient failures."""

    def __init__(self, message: str, *, retryable: bool = False, code: str = "source_error") -> None:
        super().__init__(message)
        self.retryable = retryable
        self.code = code


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class Materialized:
    """Source files on local disk, ready to be read."""

    data_files: list[DataFile]
    assets: dict[str, Path] = field(default_factory=dict)  # relative path → local file (from archives)
    revision: str | None = None
    files_meta: list[dict[str, Any]] = field(default_factory=list)  # name, size, sha256

    @classmethod
    def from_local(
        cls, local: list[tuple[Path, str]], workdir: Path, max_archive_bytes: int, **kw: Any
    ) -> Materialized:
        data, assets = list_data_files(local, workdir, max_archive_bytes)
        return cls(data_files=data, assets=assets, **kw)

    async def batches(self, size: int = 1000) -> AsyncIterator[list[RawRecord]]:
        """Raw records from every data file, read in a thread so the event loop stays free."""
        for f in self.data_files:
            it: Iterator[list[dict[str, Any]]] = iter_batches(f, size)
            row = 0
            while True:
                batch = await asyncio.to_thread(next, it, None)
                if batch is None:
                    break
                out: list[RawRecord] = []
                for data in batch:
                    row += 1
                    out.append(RawRecord(data=data, file=f.name, row=row, split_hint=f.split_hint))
                yield out


def is_unreadable(raw: RawRecord) -> str | None:
    return raw.data.get(UNREADABLE) if len(raw.data) == 1 else None
