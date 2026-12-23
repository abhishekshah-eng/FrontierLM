"""Worker side of an import: stream → normalize → validate → sample → write → finalize.

Pass 1 streams every source record through the recipe; valid records go to a local spool file
and only (rank, stratum) keys stay in memory. Sampling picks spool positions. Pass 2 writes only
the selected records — DB rows in chunks, Parquet shards and content-addressed assets — while
computing the version checksum. The version becomes READY (immutable) only at the very end.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import shutil
import time
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]
from sqlalchemy import Table, delete, func, insert, select

from frontierlm.core.config import get_settings
from frontierlm.core.hashing import canonical_json
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.infra.storage import ObjectStore, get_object_store
from frontierlm.modules.dataset_imports.asset_store import AssetResolver, AssetWriter
from frontierlm.modules.dataset_imports.domain import (
    NORMALIZER_VERSION,
    DatasetTarget,
    MappingSpec,
    SamplingSpec,
    ValidationPolicy,
)
from frontierlm.modules.dataset_imports.models import DatasetImport, ImportStatus, SourceType
from frontierlm.modules.dataset_imports.normalizer import (
    DuplicateTracker,
    Issue,
    IssueCode,
    NormalizedRecord,
    normalize,
)
from frontierlm.modules.dataset_imports.report import IssueCollector
from frontierlm.modules.dataset_imports.repository import ImportRepository
from frontierlm.modules.dataset_imports.sampling import Candidate, rank, resolve_seed
from frontierlm.modules.dataset_imports.sampling import select as select_sample
from frontierlm.modules.dataset_imports.sources.base import Materialized, SourceError, is_unreadable
from frontierlm.modules.dataset_imports.sources.dataset_version import version_batches
from frontierlm.modules.dataset_imports.sources.huggingface import materialize_hf
from frontierlm.modules.dataset_imports.sources.upload import materialize_upload
from frontierlm.modules.datasets.models import Dataset, DatasetSample, DatasetVersion, DatasetVersionStatus

log = get_logger(__name__)

DB_CHUNK = 1000
SHARD_ROWS = 50_000
PROGRESS_EVERY_S = 1.0


class ImportCancelled(Exception):
    pass


class ImportFailed(Exception):
    def __init__(self, message: str, code: str, report: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.report = report or {}


def sample_uuid(version_id: uuid.UUID, external_id: str) -> uuid.UUID:
    return uuid.uuid5(version_id, external_id)


class ImportPipeline:
    def __init__(self, import_id: uuid.UUID, owner: str, store: ObjectStore | None = None) -> None:
        self.import_id = import_id
        self.owner = owner
        self.settings = get_settings()
        self.store = store or get_object_store()
        self.progress: dict[str, Any] = {}
        self._last_beat = 0.0
        self._t0 = time.monotonic()

    # ---- bookkeeping -----------------------------------------------------------------------
    async def _beat(self, force: bool = False, **progress: Any) -> None:
        self.progress.update(progress)
        now = time.monotonic()
        if not force and now - self._last_beat < PROGRESS_EVERY_S:
            return
        self._last_beat = now
        elapsed = max(now - self._t0, 1e-6)
        self.progress["elapsed_s"] = round(elapsed, 1)
        if self.progress.get("rows_read"):
            self.progress["rows_per_s"] = round(self.progress["rows_read"] / elapsed)
        async with session_scope() as s:
            cancelled = await ImportRepository(s).heartbeat(
                self.import_id, self.owner, self.settings.import_lease_seconds, dict(self.progress)
            )
        if cancelled:
            raise ImportCancelled()

    # ---- entry point -----------------------------------------------------------------------
    async def run(self) -> None:
        async with session_scope() as s:
            imp = await ImportRepository(s).claim(
                self.import_id, self.owner, self.settings.import_lease_seconds
            )
        if imp is None:
            log.info("import.skip_not_claimable", import_id=str(self.import_id))
            return
        workdir = Path(self.settings.import_workdir) / str(self.import_id)
        shutil.rmtree(workdir, ignore_errors=True)
        workdir.mkdir(parents=True, exist_ok=True)
        log.info("import.start", import_id=str(self.import_id), attempt=imp.attempts)
        try:
            await self._execute(imp, workdir)
        except ImportCancelled:
            await self._finish_unsuccessful(ImportStatus.CANCELLED, "Cancelled by user", "cancelled")
        except ImportFailed as exc:
            await self._finish_unsuccessful(ImportStatus.FAILED, str(exc), exc.code, exc.report)
        except SourceError as exc:
            await self._retry_or_fail(imp, str(exc), exc.code, exc.retryable)
        except Exception as exc:
            log.exception("import.crashed", import_id=str(self.import_id))
            await self._retry_or_fail(imp, f"{type(exc).__name__}: {exc}", "internal_error", retryable=True)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def _retry_or_fail(self, imp: DatasetImport, message: str, code: str, retryable: bool) -> None:
        if retryable and imp.attempts < self.settings.import_max_attempts:
            delay = min(2**imp.attempts, 30)
            log.warning("import.retry", import_id=str(self.import_id), attempt=imp.attempts, error=message)
            await self._discard_partial_version()
            async with session_scope() as s:
                row = await s.get(DatasetImport, self.import_id)
                if row:
                    row.status = ImportStatus.QUEUED
                    row.lease_owner = None
                    row.error, row.error_code = f"Attempt {imp.attempts} failed: {message} — retrying", code
            await asyncio.sleep(delay)
            await get_queue(Queue.INGEST).publish({"type": "run_import", "import_id": str(self.import_id)})
            return
        await self._finish_unsuccessful(ImportStatus.FAILED, message, code)

    async def _discard_partial_version(self) -> None:
        async with session_scope() as s:
            imp = await s.get(DatasetImport, self.import_id)
            if imp and imp.dataset_version_id:
                dv = await s.get(DatasetVersion, imp.dataset_version_id)
                if dv and dv.status != DatasetVersionStatus.READY:
                    await s.delete(dv)
                    imp.dataset_version_id = None

    async def _finish_unsuccessful(
        self, status: ImportStatus, message: str, code: str, report: dict[str, Any] | None = None
    ) -> None:
        await self._discard_partial_version()
        async with session_scope() as s:
            imp = await s.get(DatasetImport, self.import_id)
            if imp is None:
                return
            imp.status = status
            imp.error, imp.error_code = message[:4000], code
            imp.finished_at = utcnow()
            imp.lease_owner = None
            imp.progress = {**self.progress, "stage": status.value}
            if report:
                imp.report = report
        log.info("import.finished", import_id=str(self.import_id), status=status.value, code=code)

    # ---- the work ----------------------------------------------------------------------------
    def _seed(self, imp: DatasetImport, sampling: SamplingSpec) -> int:
        seed = imp.sampling.get("seed_used") if imp.sampling else None
        return int(seed) if seed is not None else resolve_seed(sampling)

    async def _execute(self, imp: DatasetImport, workdir: Path) -> None:
        spec = MappingSpec.model_validate(imp.mapping)
        sampling = SamplingSpec.model_validate(imp.sampling or {})
        policy = ValidationPolicy.model_validate(imp.validation or {})
        target = DatasetTarget.model_validate(imp.target or {})
        seed = self._seed(imp, sampling)
        await self._beat(force=True, stage="fetching", rows_read=0, rows_valid=0, rows_invalid=0)

        # 1. Source
        materialized: Materialized | None = None
        if imp.source_type in (SourceType.UPLOAD, SourceType.URL):
            materialized = await materialize_upload(
                imp.files, self.store, workdir, self.settings.import_max_archive_bytes
            )
            batches = materialized.batches()
        elif imp.source_type == SourceType.HUGGINGFACE:
            materialized = await materialize_hf({**imp.source, "revision": imp.source_revision}, workdir)
            batches = materialized.batches()
        elif imp.source_type == SourceType.DATASET_VERSION:
            batches = version_batches(uuid.UUID(imp.source["version_id"]))
        else:
            raise ImportFailed(f"unknown source type {imp.source_type}", "invalid_source")
        resolver = AssetResolver(
            materialized.assets if materialized else {}, self.settings.import_max_asset_bytes
        )

        async def finalize(s: Any, report: dict[str, Any], version_id: uuid.UUID) -> None:
            imp_row = await s.get(DatasetImport, self.import_id)
            assert imp_row is not None
            imp_row.dataset_version_id = version_id
            self._complete(imp_row, report, seed)

        await self._build_version(
            spec=spec,
            sampling=sampling,
            policy=policy,
            seed=seed,
            batches=batches,
            resolver=resolver,
            workdir=workdir,
            create_version=lambda: self._create_version(imp, spec, target),
            source_info={
                "source_type": imp.source_type.value,
                "source": imp.source,
                "source_revision": materialized.revision if materialized else imp.source_revision,
                "files": materialized.files_meta if materialized else [],
            },
            on_finalize=finalize,
        )

    def _complete(self, imp_row: DatasetImport, report: dict[str, Any], seed: int) -> None:
        imp_row.status = ImportStatus.COMPLETED
        imp_row.report = report
        imp_row.finished_at = utcnow()
        imp_row.lease_owner = None
        imp_row.error = imp_row.error_code = None
        imp_row.sampling = {**(imp_row.sampling or {}), "seed_used": seed}
        imp_row.progress = {**self.progress, "stage": "completed", "rows_written": report.get("rows_written")}
        log.info("import.completed", import_id=str(self.import_id))

    async def _build_version(
        self,
        *,
        spec: MappingSpec,
        sampling: SamplingSpec,
        policy: ValidationPolicy,
        seed: int,
        batches: Any,
        resolver: Any,
        workdir: Path,
        create_version: Callable[[], Awaitable[tuple[Dataset, DatasetVersion]]],
        source_info: dict[str, Any],
        on_finalize: Callable[[Any, dict[str, Any], uuid.UUID], Awaitable[None]],
        after_write: Callable[[Dataset, DatasetVersion, str], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Pass 1 (normalize/validate/spool) → sampling → version → pass 2 (write) → finalize.

        ``on_finalize`` runs inside the transaction that makes the version READY, so the caller's
        own bookkeeping (import row, collection checkpoint) commits atomically with it.
        """
        # 2. Pass 1 — normalize, validate, spool
        spool_path = workdir / "spool.jsonl"
        issues = IssueCollector()
        dups = DuplicateTracker()
        candidates: list[Candidate] = []
        split_rows: Counter[str] = Counter()
        read = valid = skipped_split = duplicates_skipped = 0
        allowed_splits = set(sampling.splits or [])
        await self._beat(force=True, stage="validating")
        with spool_path.open("w", encoding="utf-8") as spool:
            async for batch in batches:
                for raw in batch:
                    read += 1
                    if reason := is_unreadable(raw):
                        issues.add([Issue(IssueCode.UNREADABLE_RECORD, reason)], raw.file, raw.row)
                        continue
                    rec, problems = normalize(raw, spec)
                    if rec is not None and raw.extra:
                        rec.metadata = {**rec.metadata, **raw.extra}
                    if rec is not None:
                        split_rows[rec.split] += 1
                        if rec.external_id is None:
                            rec.external_id = f"{rec.split}:{split_rows[rec.split]:06d}"
                        problems += self._check_assets(rec, resolver)
                    if rec is None or problems:
                        issues.add(problems, raw.file, raw.row)
                        if policy.on_invalid == "fail":
                            raise ImportFailed(
                                f"{raw.file} row {raw.row}: {problems[0].message}",
                                "validation_failed",
                                self._report(issues, read, valid),
                            )
                        continue
                    if allowed_splits and rec.split not in allowed_splits:
                        skipped_split += 1
                        continue
                    dup = dups.check(rec)
                    if dup is not None:
                        if dup.code == IssueCode.DUPLICATE_ID or policy.dedupe == "fail":
                            issues.add([dup], raw.file, raw.row)
                            if policy.dedupe == "fail" or policy.on_invalid == "fail":
                                raise ImportFailed(
                                    f"{raw.file} row {raw.row}: {dup.message}",
                                    "duplicates_found",
                                    self._report(issues, read, valid),
                                )
                            continue
                        if policy.dedupe == "skip_duplicates":
                            duplicates_skipped += 1
                            continue
                    stratum = tuple(str(getattr(rec, k) or "—") for k in sampling.stratify_by)
                    candidates.append(
                        Candidate(index=valid, rank=rank(seed, rec.external_id or ""), stratum=stratum)
                    )
                    spool.write(json.dumps(rec.to_spool(), ensure_ascii=False, default=str) + "\n")
                    valid += 1
                await self._beat(
                    rows_read=read,
                    rows_valid=valid,
                    rows_invalid=issues.invalid_records,
                    duplicates_skipped=duplicates_skipped,
                )

        invalid_pct = 100 * issues.invalid_records / read if read else 0.0
        if valid == 0:
            raise ImportFailed(
                "no valid records — check the field mapping",
                "no_valid_records",
                self._report(issues, read, valid),
            )
        if invalid_pct > policy.max_invalid_percent:
            raise ImportFailed(
                f"{invalid_pct:.1f}% of records are invalid (limit {policy.max_invalid_percent:g}%)",
                "too_many_invalid",
                self._report(issues, read, valid),
            )

        # 3. Sampling
        await self._beat(
            force=True,
            stage="sampling",
            rows_read=read,
            rows_valid=valid,
            rows_invalid=issues.invalid_records,
        )
        if sampling.enabled:
            keep, sample_summary = await asyncio.to_thread(select_sample, candidates, sampling)
        else:
            keep, sample_summary = None, {"population": valid, "selected": valid}
        selected_count = len(keep) if keep is not None else valid
        del candidates

        # 4. Dataset + version
        dataset, version = await create_version()
        await self._beat(force=True, stage="writing", rows_selected=selected_count, rows_written=0)

        # 5. Pass 2 — write selected records
        writer = AssetWriter(self.store)
        digest = hashlib.sha256()
        splits: Counter[str] = Counter()
        subsets: dict[str, dict[str, Any]] = {}
        ordinals: Counter[str] = Counter()
        kinds: set[str] = set()
        selected_ids: list[str] = []
        db_buf: list[dict[str, Any]] = []
        shard_buf: list[dict[str, Any]] = []
        shard_no = 0
        prefix = f"datasets/{dataset.slug}/v{version.version}"

        async def flush_db() -> None:
            if db_buf:
                async with session_scope() as s:
                    await s.execute(insert(cast(Table, DatasetSample.__table__)), db_buf)
                db_buf.clear()

        async def flush_shard() -> None:
            nonlocal shard_no
            if not shard_buf:
                return
            path = workdir / f"samples-{shard_no:05d}.parquet"
            table = pa.table({k: [r[k] for r in shard_buf] for k in shard_buf[0]})
            await asyncio.to_thread(pq.write_table, table, path, compression="zstd")
            await self.store.put_file(f"{prefix}/samples-{shard_no:05d}.parquet", str(path))
            path.unlink(missing_ok=True)
            shard_no += 1
            shard_buf.clear()

        written = 0
        with spool_path.open(encoding="utf-8") as spool:
            for index, line in enumerate(spool):
                if keep is not None and index not in keep:
                    continue
                r = json.loads(line)
                assets = []
                for ref in r["asset_refs"]:
                    resolved, problem = resolver.resolve(ref)
                    if resolved is None:  # validated in pass 1; files can't vanish mid-import
                        raise ImportFailed(problem.message if problem else "asset vanished", "asset_error")
                    assets.append(await writer.store_asset(resolved, ref.get("role", "input")))
                    kinds.add(resolved.kind)
                split = r["split"]
                ordinal = ordinals[split]
                ordinals[split] += 1
                record = {
                    "external_id": r["external_id"],
                    "split": split,
                    "subset": r["subset"],
                    "category": r["category"],
                    "input": r["input"],
                    "reference": r["reference"],
                    "metadata": r["metadata"],
                    "assets": [
                        {k: a.get(k) for k in ("sha256", "kind", "mime", "role", "url")} for a in assets
                    ],
                }
                digest.update(canonical_json(record).encode())
                digest.update(b"\n")
                db_buf.append(
                    {
                        "id": sample_uuid(version.id, r["external_id"]),
                        "dataset_version_id": version.id,
                        "split": split,
                        "ordinal": ordinal,
                        "external_id": r["external_id"],
                        "subset": r["subset"],
                        "category": r["category"],
                        "input": r["input"],
                        "reference": r["reference"],
                        "metadata": r["metadata"],
                        "task_type": spec.task_type.value,
                        "assets": assets,
                        "source_file": r.get("file") or None,
                        "source_line": r.get("row") or None,
                    }
                )
                shard_buf.append(
                    {
                        "sample_id": str(sample_uuid(version.id, r["external_id"])),
                        "external_id": r["external_id"],
                        "split": split,
                        "ordinal": ordinal,
                        "subset": r["subset"],
                        "category": r["category"],
                        "task_type": spec.task_type.value,
                        "input": canonical_json(r["input"]),
                        "reference": canonical_json(r["reference"]),
                        "metadata": canonical_json(r["metadata"]),
                        "assets": canonical_json(assets),
                    }
                )
                splits[split] += 1
                if r["subset"]:
                    subsets.setdefault(r["subset"], {"category": r["category"], "count": 0})["count"] += 1
                if keep is not None:
                    selected_ids.append(r["external_id"])
                written += 1
                if len(db_buf) >= DB_CHUNK:
                    await flush_db()
                    await self._beat(rows_written=written)
                if len(shard_buf) >= SHARD_ROWS:
                    await flush_shard()
        await flush_db()
        await flush_shard()
        if after_write is not None:
            await after_write(dataset, version, prefix)

        # 6. Finalize
        await self._beat(force=True, stage="finalizing", rows_written=written)
        checksum = digest.hexdigest()
        report = self._report(issues, read, valid)
        report |= {
            "rows_written": written,
            "skipped_by_split": skipped_split,
            "duplicates_skipped": duplicates_skipped,
            "sampling": {**sampling.model_dump(), "seed_used": seed, **sample_summary}
            if sampling.enabled
            else {"enabled": False},
            "splits": dict(splits),
            "assets_bytes_written": writer.bytes_written,
            "duration_s": round(time.monotonic() - self._t0, 1),
        }
        provenance: dict[str, Any] = {
            "import_id": str(self.import_id),
            "normalizer_version": NORMALIZER_VERSION,
            **source_info,
            "mapping": spec.model_dump(),
            "sampling": {**sampling.model_dump(), "seed_used": seed},
            "validation_policy": policy.model_dump(),
            "checksum": checksum,
            "num_samples": written,
        }
        await self.store.put_bytes(
            f"{prefix}/manifest.json", canonical_json(provenance).encode(), "application/json"
        )
        await self.store.put_bytes(
            f"{prefix}/import_report.json", canonical_json(report).encode(), "application/json"
        )
        if selected_ids:
            await self.store.put_bytes(
                f"{prefix}/selected_ids.txt.gz",
                gzip.compress("\n".join(selected_ids).encode()),
                "application/gzip",
            )
            provenance["selected_ids_uri"] = self.store.uri(f"{prefix}/selected_ids.txt.gz")

        modality = "text" if not kinds else (next(iter(kinds)) if len(kinds) == 1 else "multimodal")
        async with session_scope() as s:
            existing = await s.scalar(
                select(DatasetVersion).where(
                    DatasetVersion.dataset_id == dataset.id, DatasetVersion.checksum == checksum
                )
            )
            final_id = version.id
            if existing is not None:
                await s.execute(delete(DatasetVersion).where(DatasetVersion.id == version.id))
                final_id = existing.id
                report["identical_to_version"] = existing.version
            else:
                dv = await s.get(DatasetVersion, version.id)
                assert dv is not None
                dv.status = DatasetVersionStatus.READY
                dv.checksum = checksum
                dv.storage_uri = self.store.uri(prefix)
                dv.num_samples = written
                dv.splits = dict(splits)
                dv.subsets = subsets
                dv.source_revision = (source_info.get("source_revision") or "")[:100] or None
                dv.import_options = provenance
                ds = await s.get(Dataset, dataset.id)
                if ds is not None:
                    ds.modality = modality
                    ds.task_type = spec.task_type.value
            await on_finalize(s, report, final_id)
        log.info(
            "import.version_built",
            import_id=str(self.import_id),
            dataset=dataset.slug,
            version=version.version,
            samples=written,
        )
        return {"dataset_id": dataset.id, "version_id": final_id, "report": report, "written": written}

    def _check_assets(self, rec: NormalizedRecord, resolver: AssetResolver) -> list[Issue]:
        problems = []
        for ref in rec.asset_refs:
            _, problem = resolver.resolve(ref)
            if problem:
                problems.append(problem)
        return problems

    def _report(self, issues: IssueCollector, read: int, valid: int) -> dict[str, Any]:
        return {"rows_read": read, "rows_valid": valid, **issues.summary()}

    async def _create_version(
        self, imp: DatasetImport, spec: MappingSpec, target: DatasetTarget
    ) -> tuple[Dataset, DatasetVersion]:
        async with session_scope() as s:
            repo = ImportRepository(s)
            imp_row = await s.get(DatasetImport, self.import_id)
            assert imp_row is not None
            if imp_row.dataset_version_id:  # retry: start the version over
                await s.execute(
                    delete(DatasetSample).where(
                        DatasetSample.dataset_version_id == imp_row.dataset_version_id
                    )
                )
                dv = await s.get(DatasetVersion, imp_row.dataset_version_id)
                ds = await s.get(Dataset, dv.dataset_id) if dv else None
                if dv and ds:
                    return ds, dv
            if target.existing_slug:
                ds = await s.scalar(select(Dataset).where(Dataset.slug == target.existing_slug))
                if ds is None:
                    raise ImportFailed(
                        f"dataset '{target.existing_slug}' no longer exists", "dataset_missing"
                    )
            else:
                name = target.name or imp.name
                ds = Dataset(
                    slug=target.slug or await repo.unique_slug(name),
                    name=name,
                    description=target.description,
                    task_type=spec.task_type.value,
                    modality="text",
                    category=target.category,
                    source={
                        "type": imp.source_type.value,
                        **{k: v for k, v in imp.source.items() if k != "token"},
                    },
                    loader="custom",
                )
                s.add(ds)
                await s.flush()
            number = (
                int(
                    await s.scalar(
                        select(func.max(DatasetVersion.version)).where(DatasetVersion.dataset_id == ds.id)
                    )
                    or 0
                )
                + 1
            )
            parent = (
                uuid.UUID(imp.source["version_id"]) if imp.source_type == SourceType.DATASET_VERSION else None
            )
            dv = DatasetVersion(
                dataset_id=ds.id,
                version=number,
                status=DatasetVersionStatus.IMPORTING,
                task_type=spec.task_type.value,
                import_id=self.import_id,
                parent_version_id=parent,
                import_options={"import_id": str(self.import_id)},
            )
            s.add(dv)
            await s.flush()
            imp_row.dataset_id = ds.id
            imp_row.dataset_version_id = dv.id
            return ds, dv
