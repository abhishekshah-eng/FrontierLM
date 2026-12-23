"""Dataset management: import public benchmarks, version them immutably, store artifacts."""

from __future__ import annotations

import io
import uuid
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import InvalidStateError, NotFoundError
from frontierlm.core.hashing import canonical_json, checksum, sha256_hex
from frontierlm.core.logging import get_logger
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.infra.storage import ObjectStore, get_object_store
from frontierlm.modules.datasets.loaders import get_loader
from frontierlm.modules.datasets.loaders.base import LoadedDataset
from frontierlm.modules.datasets.models import Dataset, DatasetVersion, DatasetVersionStatus
from frontierlm.modules.datasets.repository import DatasetRepository

log = get_logger(__name__)


def content_checksum(loaded: LoadedDataset) -> str:
    """Checksum of the normalized content — identical data ⇒ identical checksum."""
    lines = (canonical_json(s.to_record()) for s in loaded.samples)
    return sha256_hex("\n".join(lines))


def to_parquet(loaded: LoadedDataset) -> bytes:
    records = [s.to_record() for s in loaded.samples]
    table = pa.table(
        {
            "split": [r["split"] for r in records],
            "ordinal": [r["ordinal"] for r in records],
            "external_id": [r["external_id"] for r in records],
            "subset": [r["subset"] for r in records],
            "category": [r["category"] for r in records],
            "input": [canonical_json(r["input"]) for r in records],
            "reference": [canonical_json(r["reference"]) for r in records],
            "metadata": [canonical_json(r["metadata"]) for r in records],
        }
    )
    buf = io.BytesIO()
    pq.write_table(table, buf, compression="zstd")
    return buf.getvalue()


class DatasetService:
    def __init__(self, session: AsyncSession, store: ObjectStore | None = None) -> None:
        self.session = session
        self.repo = DatasetRepository(session)
        self._store = store

    @property
    def store(self) -> ObjectStore:
        if self._store is None:
            self._store = get_object_store()
        return self._store

    # ---- queries -------------------------------------------------------------------------
    async def get_dataset(self, slug: str) -> Dataset:
        ds = await self.repo.get_by_slug(slug)
        if ds is None:
            raise NotFoundError(f"Dataset '{slug}' not found")
        return ds

    async def get_version(self, slug: str, version: int | None = None) -> DatasetVersion:
        ds = await self.get_dataset(slug)
        dv = (
            await self.repo.get_version_by_number(ds.id, version)
            if version is not None
            else await self.repo.latest_ready_version(ds.id)
        )
        if dv is None:
            raise NotFoundError(
                f"Dataset '{slug}' has no {'version ' + str(version) if version else 'ready version'}"
            )
        return dv

    # ---- import --------------------------------------------------------------------------
    async def ensure_dataset(self, loader_slug: str) -> Dataset:
        loader = get_loader(loader_slug)
        ds = await self.repo.get_by_slug(loader.slug)
        if ds is None:
            ds = Dataset(
                slug=loader.slug,
                name=loader.name,
                description=loader.description,
                task_type=loader.task_type,
                modality=loader.modality,
                category=loader.category,
                source=loader.source,
                loader=loader.slug,
            )
            self.session.add(ds)
            await self.session.flush()
        return ds

    async def request_import(self, loader_slug: str, options: dict[str, Any]) -> DatasetVersion:
        """Create an IMPORTING version and hand the heavy lifting to a control worker."""
        ds = await self.ensure_dataset(loader_slug)
        dv = DatasetVersion(
            dataset_id=ds.id,
            version=await self.repo.next_version_number(ds.id),
            status=DatasetVersionStatus.IMPORTING,
            import_options=options,
        )
        self.session.add(dv)
        await self.session.flush()
        await self.session.commit()  # the worker must see the row before the message
        await get_queue(Queue.CONTROL).publish({"type": "import_dataset", "dataset_version_id": str(dv.id)})
        return dv

    async def run_import(self, version_id: uuid.UUID) -> DatasetVersion:
        """Worker side: download, normalize, checksum, store artifact, insert samples."""
        dv = await self.repo.get_version(version_id)
        if dv is None:
            raise NotFoundError(f"Dataset version {version_id} not found")
        if dv.status != DatasetVersionStatus.IMPORTING:
            log.info("dataset.import.skip", version_id=str(version_id), status=dv.status)
            return dv

        ds = dv.dataset
        loader = get_loader(ds.loader)()
        try:
            loaded = await loader.load(dv.import_options or {})
            digest = content_checksum(loaded)

            existing = await self.repo.find_by_checksum(ds.id, digest)
            if existing is not None and existing.id != dv.id:
                # Identical content already imported: reuse it, drop the placeholder.
                log.info("dataset.import.duplicate", existing_version=existing.version)
                await self.session.delete(dv)
                await self.session.flush()
                return existing

            key = f"datasets/{ds.slug}/v{dv.version}/samples.parquet"
            uri = await self.store.put_bytes(key, to_parquet(loaded))
            manifest = {
                "dataset": ds.slug,
                "version": dv.version,
                "source": ds.source,
                "source_revision": loaded.source_revision,
                "checksum": digest,
                "num_samples": len(loaded.samples),
            }
            await self.store.put_bytes(
                f"datasets/{ds.slug}/v{dv.version}/manifest.json",
                canonical_json(manifest).encode(),
                content_type="application/json",
            )

            await self.repo.delete_samples(dv.id)  # idempotent on retry
            await self.repo.insert_samples(
                dv.id, [s.to_record() for s in loaded.samples], task_type=ds.task_type
            )
            dv.task_type = ds.task_type

            splits: dict[str, int] = {}
            for s in loaded.samples:
                splits[s.split] = splits.get(s.split, 0) + 1
            dv.source_revision = loaded.source_revision
            dv.checksum = digest
            dv.storage_uri = uri
            dv.num_samples = len(loaded.samples)
            dv.splits = splits
            dv.subsets = loaded.subsets
            dv.status = DatasetVersionStatus.READY
            dv.error = None
            log.info("dataset.import.ready", dataset=ds.slug, version=dv.version, samples=dv.num_samples)
            return dv
        except Exception as exc:
            log.exception("dataset.import.failed", dataset=ds.slug, version=dv.version)
            await self.session.rollback()
            dv = await self.repo.get_version(version_id)  # type: ignore[assignment]
            if dv is not None:
                dv.status = DatasetVersionStatus.FAILED
                dv.error = f"{type(exc).__name__}: {exc}"[:2000]
                await self.session.commit()
            return dv  # type: ignore[return-value]

    async def assert_ready(self, dv: DatasetVersion) -> None:
        if dv.status != DatasetVersionStatus.READY:
            raise InvalidStateError(f"Dataset version {dv.version} is {dv.status}, not ready")


__all__ = ["DatasetService", "checksum", "content_checksum", "to_parquet"]
