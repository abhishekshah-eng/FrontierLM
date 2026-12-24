"""Worker side of a ZIP collection import. Resumable and idempotent, stage by stage.

    fetching     download the archive; reuse the inspection index (or the last run snapshot)
    resolving    re-check every reference against the user's final plan
    hashing      sha256 + media type of every file, in archive-offset order (sequential reads);
                 index snapshots let a restarted worker continue where it stopped
    uploading    each distinct content once (content-addressed); content already stored is skipped
    collection   the collection row
    datasets     one dataset at a time: references rewritten to asset:// URIs, records normalized
                 and written; the dataset's checkpoint commits with its version (atomic)
    linking      a row per archive file (original path, owning dataset/version, stored asset)
    finalizing   summary and report

A retry skips finished stages and finished datasets; a dataset that was mid-write is rebuilt from
scratch (its unfinished version is deleted first), so no rows are ever duplicated.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import time
import uuid
from collections import Counter
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from frontierlm.core.hashing import canonical_json
from frontierlm.core.logging import get_logger
from frontierlm.db.session import session_scope
from frontierlm.modules.dataset_imports.asset_store import EXT_FOR_MIME, ResolvedAsset
from frontierlm.modules.dataset_imports.assets import kind_from_name, sniff
from frontierlm.modules.dataset_imports.collection import structure as st
from frontierlm.modules.dataset_imports.collection.config import CollectionConfig, CollectionDataset
from frontierlm.modules.dataset_imports.collection.index import FileIndex
from frontierlm.modules.dataset_imports.collection.manifest import write_manifest
from frontierlm.modules.dataset_imports.collection.paths import dirname, relative_to, under
from frontierlm.modules.dataset_imports.collection.prepare import download_work, run_checks, totals, work_key
from frontierlm.modules.dataset_imports.collection.refs import ASSET_URI, asset_uri, iter_refs
from frontierlm.modules.dataset_imports.collection.zipreader import iter_member
from frontierlm.modules.dataset_imports.domain import MappingSpec, SamplingSpec, ValidationPolicy
from frontierlm.modules.dataset_imports.models import DatasetAsset, DatasetImport
from frontierlm.modules.dataset_imports.normalizer import Issue, IssueCode, RawRecord
from frontierlm.modules.dataset_imports.pipeline import ImportFailed, ImportPipeline
from frontierlm.modules.datasets.models import (
    AssetReference,
    Dataset,
    DatasetCollection,
    DatasetFile,
    DatasetVersion,
    DatasetVersionStatus,
)

log = get_logger(__name__)

HASH_BATCH = 500
SNAPSHOT_EVERY_S = 30.0
UPLOAD_CONCURRENCY = 8
IN_MEMORY_LIMIT = 64 * 1024**2
FILE_ROWS_BATCH = 2000
REF_ROWS_BATCH = 1000


def _ref_hash(ref: str, record_dir: str) -> str:
    return hashlib.sha256(f"{record_dir}\x00{ref}".encode()).hexdigest()


class CollectionAssetResolver:
    """Pass-1/2 asset hook: ``asset://sha256/<hex>`` → the already-stored asset."""

    def __init__(self, index: FileIndex) -> None:
        self.index = index

    def resolve(self, ref: dict[str, Any]) -> tuple[ResolvedAsset | None, Issue | None]:
        value = ref.get("value")
        field = f"assets[{ref.get('path')}]"
        if isinstance(value, str):
            m = ASSET_URI.fullmatch(value.strip())
            if m:
                blob = self.index.blob(m.group(1))
                if blob is None:
                    return None, Issue(IssueCode.MISSING_ASSET, "file was not stored", field)
                return ResolvedAsset(
                    kind=blob["kind"] or "file",
                    mime=blob["mime"] or "application/octet-stream",
                    name=None,
                    existing={
                        "asset_id": blob["asset_id"],
                        "sha256": blob["sha256"],
                        "kind": blob["kind"] or "file",
                        "mime": blob["mime"] or "application/octet-stream",
                        "size": blob["size"],
                    },
                ), None
            if value.strip().lower().startswith(("http://", "https://")):
                guess = kind_from_name(value)
                if guess:
                    return ResolvedAsset(kind=guess[0], mime=guess[1], name=None, url=value.strip()), None
        return None, Issue(
            IssueCode.MISSING_ASSET,
            f"reference '{str(value)[:120]}' did not resolve to a file — see the reference report",
            field,
        )


class CollectionPipeline(ImportPipeline):
    def __init__(self, *a: Any, **kw: Any) -> None:
        super().__init__(*a, **kw)
        self.ck: dict[str, Any] = {}
        self._last_snapshot = 0.0

    # ---- checkpoints ----------------------------------------------------------------------------
    async def _save_ck(self, **changes: Any) -> None:
        self.ck.update(changes)
        async with session_scope() as s:
            row = await s.get(DatasetImport, self.import_id)
            if row is not None:
                row.checkpoint = dict(self.ck)

    async def _snapshot(self, index: FileIndex, workdir: Path, force: bool = False) -> None:
        if not force and time.monotonic() - self._last_snapshot < SNAPSHOT_EVERY_S:
            return
        snap = workdir / "index.snapshot.db"
        index.snapshot(snap)  # on the loop thread: SQLite writes are never concurrent
        await self.store.put_file(work_key(self.import_id, "index.run.db"), str(snap))
        self._last_snapshot = time.monotonic()
        if not self.ck.get("run_snapshot"):
            await self._save_ck(run_snapshot=True)

    async def _discard_partial_version(self) -> None:
        """Unfinished versions of this run are removed; finished datasets are kept for the retry."""
        pending = (self.ck or {}).get("pending") or {}
        if not pending:
            return
        async with session_scope() as s:
            for vid in pending.values():
                dv = await s.get(DatasetVersion, uuid.UUID(vid))
                if dv is not None and dv.status != DatasetVersionStatus.READY:
                    await s.delete(dv)
        self.ck["pending"] = {}
        await self._save_ck()

    # ---- run ------------------------------------------------------------------------------------
    async def _execute(self, imp: DatasetImport, workdir: Path) -> None:
        cfg = CollectionConfig.model_validate(imp.collection)
        sampling = SamplingSpec.model_validate(imp.sampling or {})
        policy = ValidationPolicy.model_validate(imp.validation or {})
        seed = self._seed(imp, sampling)
        self.ck = dict(imp.checkpoint or {})
        self.ck.setdefault("datasets", {})
        if self.ck.get("pending"):
            await self._discard_partial_version()

        await self._beat(force=True, stage="fetching")
        archive = next(f for f in imp.files if f.get("status") == "uploaded")
        zip_path = workdir / "archive.zip"
        await self.store.download_file(archive["key"], str(zip_path))
        paths = [f["name"] for f in imp.inspection.get("data_files", [])]
        index, local = await download_work(self.import_id, workdir, self.store, paths)
        if self.ck.get("run_snapshot"):  # hashing/uploading progress from the previous attempt
            index.close()
            await self.store.download_file(
                work_key(self.import_id, "index.run.db"), str(workdir / "index.db")
            )
            index = FileIndex(workdir / "index.db")
        try:
            await self._run(imp, cfg, sampling, policy, seed, index, local, zip_path, workdir)
        finally:
            index.close()

    async def _run(
        self,
        imp: DatasetImport,
        cfg: CollectionConfig,
        sampling: SamplingSpec,
        policy: ValidationPolicy,
        seed: int,
        index: FileIndex,
        local: dict[str, Path],
        zip_path: Path,
        workdir: Path,
    ) -> None:
        await self._beat(force=True, stage="resolving")
        checks = await asyncio.to_thread(run_checks, index, cfg, local)
        scope_names = {i: d.name for i, d in enumerate(cfg.datasets)}

        if not self.ck.get("hashed"):
            await self._hash(index, zip_path, workdir, cfg.include_unreferenced)
            await self._snapshot(index, workdir, force=True)
            await self._save_ck(hashed=True)
        if not self.ck.get("uploaded"):
            await self._upload(index, zip_path, workdir)
            await self._snapshot(index, workdir, force=True)
            await self._save_ck(uploaded=True)
        if not self.ck.get("collection_id"):
            await self._create_collection(imp, cfg, index)

        for pos, d in enumerate(cfg.datasets):
            if d.key in self.ck["datasets"]:
                continue
            if not d.include or not any(f.include for f in d.files):
                if d.is_root:  # the collection's top folder is always a dataset, even without records
                    await self._empty_dataset(cfg, d)
                continue
            await self._beat(force=True, stage=f"dataset {d.name}", dataset=d.key)
            rules = checks[d.key]["prefix_rules"] if d.key in checks else []
            await self._build_dataset(
                imp, cfg, pos, d, sampling, policy, seed, index, local, rules, scope_names, workdir
            )

        if not self.ck.get("linked"):
            await self._link_parents(cfg)
            await asyncio.to_thread(_hash_jsonl, index, local)
            await self._link_files(cfg, index)
            await self._save_ck(linked=True)
        await self._finalize(imp, cfg, index, checks, seed)

    # ---- hashing / uploading --------------------------------------------------------------------
    def _hash_where(self, include_unreferenced: bool) -> str:
        where = "role IN ('asset', 'metadata', 'data_unsupported') AND sha256 IS NULL"
        return where if include_unreferenced else where + " AND ref_count > 0"

    async def _hash(
        self, index: FileIndex, zip_path: Path, workdir: Path, include_unreferenced: bool
    ) -> None:
        where = self._hash_where(include_unreferenced)
        todo = index.count(where)
        done = 0
        await self._beat(force=True, stage="hashing", files_total=todo, files_hashed=0)

        def work(rows: list[dict[str, Any]]) -> list[tuple[str, str, str, int]]:
            out = []
            with zip_path.open("rb") as fh:
                for row in rows:
                    e = index.zip_entry(row)
                    h = hashlib.sha256()
                    head = b""
                    for chunk in iter_member(fh, e):
                        if len(head) < 64:
                            head += chunk[: 64 - len(head)]
                        h.update(chunk)
                    kind, mime = (
                        sniff(head) or kind_from_name(row["name"]) or ("file", "application/octet-stream")
                    )
                    out.append((h.hexdigest(), kind, mime, row["id"]))
            return out

        while True:
            rows = list(index.entries(where, order=f"offset LIMIT {HASH_BATCH}"))
            if not rows:
                break
            results = await asyncio.to_thread(work, rows)
            await asyncio.to_thread(index.set_hashes, results)
            done += len(rows)
            await self._beat(files_hashed=done)
            await self._snapshot(index, workdir)

    async def _upload(self, index: FileIndex, zip_path: Path, workdir: Path) -> None:
        rows = index.conn.execute(
            "SELECT sha256, min(id) FROM entries WHERE sha256 IS NOT NULL"
            " AND sha256 NOT IN (SELECT sha256 FROM blobs) GROUP BY sha256"
        ).fetchall()
        total = len(rows)
        await self._beat(force=True, stage="uploading", blobs_total=total, blobs_uploaded=0, bytes_uploaded=0)
        # Content stored by earlier imports is linked, not uploaded again.
        for i in range(0, len(rows), 1000):
            chunk = [sha for sha, _ in rows[i : i + 1000]]
            async with session_scope() as s:
                found = (
                    await s.execute(
                        select(
                            DatasetAsset.sha256,
                            DatasetAsset.id,
                            DatasetAsset.kind,
                            DatasetAsset.mime,
                            DatasetAsset.size,
                        ).where(DatasetAsset.sha256.in_(chunk))
                    )
                ).all()
            if found:
                index.set_blobs([(a, str(b), c, d, e) for a, b, c, d, e in found])
        pending = index.conn.execute(
            "SELECT sha256, min(id) FROM entries WHERE sha256 IS NOT NULL"
            " AND sha256 NOT IN (SELECT sha256 FROM blobs) GROUP BY sha256 ORDER BY min(offset)"
        ).fetchall()
        sem = asyncio.Semaphore(UPLOAD_CONCURRENCY)
        uploaded = total - len(pending)
        nbytes = 0
        lock = asyncio.Lock()

        new = 0

        async def one(sha: str, entry_id: int) -> None:
            nonlocal uploaded, nbytes, new
            async with sem:
                row = index.get(entry_id)
                assert row is not None
                mime = row["mime"] or "application/octet-stream"
                key = f"assets/{sha[:2]}/{sha}{EXT_FOR_MIME.get(mime, '')}"
                stored_now = not await self.store.exists(key)
                if stored_now:
                    if row["size"] <= IN_MEMORY_LIMIT:
                        data = await asyncio.to_thread(_read_all, zip_path, index, row)
                        await self.store.put_bytes(key, data, content_type=mime)
                    else:
                        tmp = workdir / f"up-{sha}"
                        await asyncio.to_thread(_extract, zip_path, index, row, tmp)
                        try:
                            await self.store.put_file(key, str(tmp), content_type=mime)
                        finally:
                            tmp.unlink(missing_ok=True)
                async with session_scope() as s:
                    await s.execute(
                        pg_insert(DatasetAsset)
                        .values(
                            sha256=sha,
                            kind=row["kind"] or "file",
                            mime=mime,
                            size=row["size"],
                            storage_key=key,
                            original_name=row["path"][:500],
                        )
                        .on_conflict_do_nothing(index_elements=["sha256"])
                    )
                    asset_id = await s.scalar(select(DatasetAsset.id).where(DatasetAsset.sha256 == sha))
                index.set_blobs([(sha, str(asset_id), row["kind"], mime, row["size"])])
                async with lock:
                    uploaded += 1
                    if stored_now:
                        new += 1
                        nbytes += row["size"]
                    await self._beat(blobs_uploaded=uploaded, blobs_new=new, bytes_uploaded=nbytes)
                    await self._snapshot(index, workdir)

        for i in range(0, len(pending), 200):
            await asyncio.gather(*(one(sha, eid) for sha, eid in pending[i : i + 200]))
        await self._beat(force=True, blobs_uploaded=uploaded, blobs_new=new, bytes_uploaded=nbytes)

    # ---- collection + datasets ------------------------------------------------------------------
    async def _create_collection(self, imp: DatasetImport, cfg: CollectionConfig, index: FileIndex) -> None:
        async with session_scope() as s:
            base = cfg.slug or cfg.name
            slug = _slugify(base)
            candidate, n = slug, 1
            while await s.scalar(select(DatasetCollection.id).where(DatasetCollection.slug == candidate)):
                n += 1
                candidate = f"{slug}-{n}"
            archive = imp.inspection.get("archive", {})
            col = DatasetCollection(
                slug=candidate,
                name=cfg.name,
                import_id=self.import_id,
                source={**archive, "wrapper": imp.inspection.get("wrapper", "")},
                summary={},
                root_path=st.collection_root(cfg),
            )
            s.add(col)
            await s.flush()
            row = await s.get(DatasetImport, self.import_id)
            assert row is not None
            row.collection_id = col.id
            cid = str(col.id)
        await self._save_ck(collection_id=cid, collection_slug=candidate)

    async def _new_version(
        self, cfg: CollectionConfig, d: CollectionDataset, spec: MappingSpec
    ) -> tuple[Dataset, DatasetVersion]:
        async with session_scope() as s:
            from frontierlm.modules.dataset_imports.repository import ImportRepository

            repo = ImportRepository(s)
            slug = d.slug or await repo.unique_slug(self._slug_base(cfg, d))
            ds = Dataset(
                slug=slug,
                name=d.name,
                description=d.description,
                task_type=spec.task_type.value,
                modality="text",
                category="custom",
                source=self._source(d),
                loader="custom",
                collection_id=uuid.UUID(self.ck["collection_id"]),
                collection_path=d.root,
                parent_id=self._parent_id(cfg, d),
            )
            s.add(ds)
            await s.flush()
            dv = DatasetVersion(
                dataset_id=ds.id,
                version=1,
                status=DatasetVersionStatus.IMPORTING,
                task_type=spec.task_type.value,
                import_id=self.import_id,
                import_options={"import_id": str(self.import_id)},
            )
            s.add(dv)
            await s.flush()
            pending = dict(self.ck.get("pending") or {})
            pending[d.key] = str(dv.id)
            row = await s.get(DatasetImport, self.import_id)
            assert row is not None
            self.ck["pending"] = pending
            row.checkpoint = dict(self.ck)
            s.expunge_all()
            return ds, dv

    # ---- hierarchy --------------------------------------------------------------------------------
    def _slug_base(self, cfg: CollectionConfig, d: CollectionDataset) -> str:
        """The root dataset takes the collection's slug; the others '<collection>-<folder key>'."""
        col_slug = self.ck["collection_slug"]
        return col_slug if d.is_root or d.key == col_slug else f"{col_slug}-{d.key}"

    def _source(self, d: CollectionDataset) -> dict[str, Any]:
        return {
            "type": "collection",
            "collection": self.ck["collection_slug"],
            "root": d.root,
            "key": d.key,
            "parent": d.parent,
            "is_root": d.is_root,
        }

    def _parent_id(self, cfg: CollectionConfig, d: CollectionDataset) -> uuid.UUID | None:
        """The nearest created dataset above ``d`` (a parent the user excluded is skipped)."""
        by_key = {x.key: x for x in cfg.datasets}
        cur = by_key.get(d.parent) if d.parent else None
        seen: set[str] = set()
        while cur is not None and cur.key not in seen:
            seen.add(cur.key)
            done = self.ck["datasets"].get(cur.key)
            if done and done.get("dataset_id"):
                return uuid.UUID(done["dataset_id"])
            cur = by_key.get(cur.parent) if cur.parent else None
        return None

    async def _empty_dataset(self, cfg: CollectionConfig, d: CollectionDataset) -> None:
        """A dataset without records (the collection's top folder when it has no JSONL files):
        it exists for the hierarchy and owns the files around the nested datasets."""
        async with session_scope() as s:
            from frontierlm.modules.dataset_imports.repository import ImportRepository

            slug = d.slug or await ImportRepository(s).unique_slug(self._slug_base(cfg, d))
            ds = Dataset(
                slug=slug,
                name=d.name,
                description=d.description,
                task_type="none",
                modality="text",
                category="custom",
                source=self._source(d),
                loader="custom",
                collection_id=uuid.UUID(self.ck["collection_id"]),
                collection_path=d.root,
                parent_id=self._parent_id(cfg, d),
            )
            s.add(ds)
            await s.flush()
            dv = DatasetVersion(
                dataset_id=ds.id,
                version=1,
                status=DatasetVersionStatus.READY,
                task_type="none",
                num_samples=0,
                splits={},
                import_id=self.import_id,
                import_options={"import_id": str(self.import_id), "files": [], "empty": True},
            )
            s.add(dv)
            await s.flush()
            datasets = dict(self.ck.get("datasets") or {})
            datasets[d.key] = {
                "dataset_id": str(ds.id),
                "version_id": str(dv.id),
                "report": {"rows_read": 0, "rows_written": 0, "invalid_records": 0, "splits": {}},
            }
            self.ck["datasets"] = datasets
            row = await s.get(DatasetImport, self.import_id)
            assert row is not None
            row.checkpoint = dict(self.ck)

    async def _link_parents(self, cfg: CollectionConfig) -> None:
        """Set every created dataset's parent (also when a parent was created after its child)."""
        async with session_scope() as s:
            for d in cfg.datasets:
                done = self.ck["datasets"].get(d.key)
                if not done or not done.get("dataset_id"):
                    continue
                ds = await s.get(Dataset, uuid.UUID(done["dataset_id"]))
                if ds is not None:
                    ds.parent_id = self._parent_id(cfg, d)

    async def _build_dataset(
        self,
        imp: DatasetImport,
        cfg: CollectionConfig,
        pos: int,
        d: CollectionDataset,
        sampling: SamplingSpec,
        policy: ValidationPolicy,
        seed: int,
        index: FileIndex,
        local: dict[str, Path],
        rules: list[dict[str, Any]],
        scope_names: dict[int, str],
        workdir: Path,
    ) -> None:
        if not d.mapping:
            raise ImportFailed(f"dataset '{d.name}' has no field mapping", "invalid_config")
        spec = MappingSpec.model_validate(d.mapping)
        resolver = st.build_resolver(index, cfg, pos, rules, scope_names)
        out_dir = workdir / "out" / d.key
        out_dir.mkdir(parents=True, exist_ok=True)
        refmap: dict[str, dict[str, Any]] = {}
        processed: dict[str, Path] = {}

        async def records() -> AsyncIterator[list[RawRecord]]:
            for f in d.files:
                if not f.include or f.path not in local:
                    continue
                rec_dir = dirname(f.path)
                target = out_dir / "processed" / (f.path + ("" if f.path.endswith(".gz") else ".gz"))
                target.parent.mkdir(parents=True, exist_ok=True)
                processed[f.path] = target
                it = iter(st.iter_jsonl(local[f.path]))
                with gzip.open(target, "wt", encoding="utf-8") as out:
                    while True:
                        chunk = await asyncio.to_thread(_take, it, 1000)
                        if not chunk:
                            break
                        batch = []
                        for line, rec, err in chunk:
                            if rec is None:
                                out.write("\n")
                                batch.append(
                                    RawRecord(
                                        data={"__unreadable__": err or "unreadable"},
                                        file=f.path,
                                        row=line,
                                        split_hint=f.split,
                                        split_exact=True,
                                    )
                                )
                                continue
                            originals = []
                            for where, ref, set_ in iter_refs(rec, d.asset_fields):
                                r = resolver.resolve(ref, rec_dir)
                                h = _ref_hash(ref, rec_dir)
                                info = refmap.get(h)
                                if info is None:
                                    row = index.get(r.entry_id) if r.entry_id is not None else None
                                    sha = row["sha256"] if row else None
                                    info = refmap[h] = {
                                        "ref_hash": h,
                                        "reference": ref,
                                        "record_dir": rec_dir,
                                        "status": r.status.value,
                                        "method": r.method[:300],
                                        "path": r.path,
                                        "sha256": sha,
                                        "candidates": r.candidates,
                                        "hint": r.hint,
                                        "occurrences": 0,
                                    }
                                info["occurrences"] += 1
                                if info["sha256"]:
                                    set_(asset_uri(info["sha256"]))
                                originals.append(
                                    {
                                        "field": where,
                                        "reference": ref,
                                        "status": info["status"],
                                        "path": info["path"],
                                    }
                                )
                            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                            batch.append(
                                RawRecord(
                                    data=rec,
                                    file=f.path,
                                    row=line,
                                    split_hint=f.split,
                                    split_exact=True,
                                    subset_hint=f.subset,
                                    extra={"original_assets": originals} if originals else None,
                                )
                            )
                        yield batch

        async def after_write(dataset: Dataset, version: DatasetVersion, prefix: str) -> None:
            await self._beat(force=True, stage=f"storing {d.name}")
            for path, local_file in processed.items():
                rel = relative_to(path, d.root) if under(path, d.root) else path
                await self.store.put_file(
                    f"{prefix}/processed/{rel}.gz".replace(".gz.gz", ".gz"), str(local_file)
                )
                await self.store.put_file(f"{prefix}/original/{rel}", str(local[path]))
            blob_ids = {
                r["sha256"]: r["asset_id"]
                for r in _blob_rows(index, {i["sha256"] for i in refmap.values() if i["sha256"]})
            }
            amap = out_dir / "asset_map.jsonl.gz"
            with gzip.open(amap, "wt", encoding="utf-8") as fh:
                for info in refmap.values():
                    fh.write(json.dumps({**info, "asset_id": blob_ids.get(info["sha256"])}) + "\n")
            await self.store.put_file(f"{prefix}/asset_map.jsonl.gz", str(amap))
            rows = [
                {
                    "id": uuid.uuid5(version.id, info["ref_hash"]),
                    "dataset_version_id": version.id,
                    "ref_hash": info["ref_hash"],
                    "reference": info["reference"],
                    "record_dir": info["record_dir"],
                    "status": info["status"],
                    "method": info["method"],
                    "path": info["path"],
                    "sha256": info["sha256"],
                    "asset_id": uuid.UUID(blob_ids[info["sha256"]]) if info["sha256"] in blob_ids else None,
                    "candidates": info["candidates"],
                    "hint": info["hint"],
                    "occurrences": info["occurrences"],
                }
                for info in refmap.values()
            ]
            for i in range(0, len(rows), REF_ROWS_BATCH):
                async with session_scope() as s:
                    await s.execute(
                        pg_insert(AssetReference)
                        .values(rows[i : i + REF_ROWS_BATCH])
                        .on_conflict_do_nothing(index_elements=["dataset_version_id", "ref_hash"])
                    )

        async def on_finalize(s: Any, report: dict[str, Any], version_id: uuid.UUID) -> None:
            statuses = Counter[str]()
            for info in refmap.values():
                statuses[info["status"]] += info["occurrences"]
            report["references"] = {
                "total": sum(statuses.values()),
                "unique": len(refmap),
                "by_status": dict(statuses),
            }
            datasets = dict(self.ck.get("datasets") or {})
            datasets[d.key] = {"version_id": str(version_id), "report": report}
            pending = {k: v for k, v in (self.ck.get("pending") or {}).items() if k != d.key}
            dv = await s.get(DatasetVersion, version_id)
            datasets[d.key]["dataset_id"] = str(dv.dataset_id) if dv else None
            self.ck.update(datasets=datasets, pending=pending)
            row = await s.get(DatasetImport, self.import_id)
            assert row is not None
            row.checkpoint = dict(self.ck)

        await self._build_version(
            spec=spec,
            sampling=sampling,
            policy=policy,
            seed=seed,
            batches=records(),
            resolver=CollectionAssetResolver(index),
            workdir=out_dir,
            create_version=lambda: self._new_version(cfg, d, spec),
            source_info={
                "source_type": "collection",
                "source": {"collection": self.ck["collection_slug"], "dataset": d.key, "root": d.root},
                "source_revision": imp.source_revision,
                "files": [
                    {"path": f.path, "split": f.split, "subset": f.subset} for f in d.files if f.include
                ],
                "resolver": cfg.resolver.model_dump(),
                "prefix_rules": rules if cfg.resolver.auto_prefix else [],
                "pinned": d.manual,
            },
            on_finalize=on_finalize,
            after_write=after_write,
        )

    # ---- files + finalize -----------------------------------------------------------------------
    async def _link_files(self, cfg: CollectionConfig, index: FileIndex) -> None:
        await self._beat(force=True, stage="linking files")
        st.assign_scopes(index, cfg)
        scope_ids: dict[int, tuple[str | None, str | None, str]] = {}
        for pos, d in enumerate(cfg.datasets):
            done = self.ck["datasets"].get(d.key)
            if done and st.scope_of(cfg, pos) == pos:
                scope_ids[pos] = (done.get("dataset_id"), done.get("version_id"), d.root)
        wrapper = ""
        blobs = {sha: aid for sha, aid in index.conn.execute("SELECT sha256, asset_id FROM blobs")}
        cid = uuid.UUID(self.ck["collection_id"])
        buf: list[dict[str, Any]] = []

        async def flush() -> None:
            if buf:
                async with session_scope() as s:
                    await s.execute(
                        pg_insert(DatasetFile)
                        .values(buf)
                        .on_conflict_do_nothing(index_elements=["collection_id", "path"])
                    )
                buf.clear()

        for row in index.entries(order="path"):
            ds_id, dv_id, root = scope_ids.get(row["scope"], (None, None, wrapper))
            rel = relative_to(row["path"], root) if under(row["path"], root) else row["path"]
            buf.append(
                {
                    "id": uuid.uuid5(cid, row["path"]),
                    "collection_id": cid,
                    "dataset_id": uuid.UUID(ds_id) if ds_id else None,
                    "dataset_version_id": uuid.UUID(dv_id) if dv_id else None,
                    "path": row["path"],
                    "rel_path": rel,
                    "dir": dirname(rel),
                    "name": row["name"],
                    "role": row["role"],
                    "note": row["note"],
                    "size": row["size"],
                    "sha256": row["sha256"],
                    "kind": row["kind"],
                    "mime": row["mime"],
                    "asset_id": uuid.UUID(blobs[row["sha256"]]) if row["sha256"] in blobs else None,
                    "ref_count": row["ref_count"],
                }
            )
            if len(buf) >= FILE_ROWS_BATCH:
                await flush()
                await self._beat()
        await flush()

    async def _finalize(
        self, imp: DatasetImport, cfg: CollectionConfig, index: FileIndex, checks: dict[str, Any], seed: int
    ) -> None:
        await self._beat(force=True, stage="finalizing")
        tot = await asyncio.to_thread(totals, index)
        distinct = index.conn.execute("SELECT count(DISTINCT sha256), count(sha256) FROM entries").fetchone()
        tot["stored_blobs"] = distinct[0]
        tot["duplicate_files"] = distinct[1] - distinct[0]
        datasets = []
        for d in cfg.datasets:
            done = self.ck["datasets"].get(d.key)
            if not done:
                continue
            rep = done["report"]
            datasets.append(
                {
                    "key": d.key,
                    "name": d.name,
                    "dataset_id": done.get("dataset_id"),
                    "version_id": done["version_id"],
                    "rows_read": rep.get("rows_read"),
                    "rows_written": rep.get("rows_written"),
                    "invalid_records": rep.get("invalid_records"),
                    "references": rep.get("references"),
                    "splits": rep.get("splits"),
                }
            )
        report = {
            "mode": "collection",
            "collection": self.ck.get("collection_slug"),
            "totals": tot,
            "datasets": datasets,
            "dataset_reports": {k: v["report"] for k, v in self.ck["datasets"].items()},
            "checks": {
                k: {
                    kk: v[kk]
                    for kk in (
                        "records",
                        "references",
                        "unique_references",
                        "by_status",
                        "rows_with_problems",
                    )
                }
                for k, v in checks.items()
            },
            "folders": await asyncio.to_thread(index.folders),
            "rows_written": sum(x.get("rows_written") or 0 for x in datasets),
            "duration_s": round(time.monotonic() - self._t0, 1),
        }
        async with session_scope() as s:
            col = await s.get(DatasetCollection, uuid.UUID(self.ck["collection_id"]))
            if col is not None:
                col.summary = {"totals": tot, "datasets": datasets, "flags": imp.inspection.get("flags", [])}
            row = await s.get(DatasetImport, self.import_id)
            assert row is not None
            if datasets:
                row.dataset_id = uuid.UUID(datasets[0]["dataset_id"]) if datasets[0]["dataset_id"] else None
                row.dataset_version_id = uuid.UUID(datasets[0]["version_id"])
            self._complete(row, report, seed)
        await self.store.put_bytes(
            f"collections/{self.ck['collection_slug']}/report.json",
            canonical_json(report).encode(),
            "application/json",
        )
        await write_manifest(self.store, uuid.UUID(self.ck["collection_id"]))


# ---- helpers ------------------------------------------------------------------------------------------
def _hash_jsonl(index: FileIndex, local: dict[str, Path]) -> None:
    """Checksums of the JSONL files (from their local copies; they are stored per dataset, not as
    assets) so the file list and collection.yaml can show them."""
    rows = []
    for path, file in local.items():
        h = hashlib.sha256()
        with file.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        rows.append((h.hexdigest(), path))
    index.conn.execute("BEGIN")
    index.conn.executemany("UPDATE entries SET sha256 = ? WHERE path = ? AND role = 'data'", rows)
    index.conn.execute("COMMIT")


def _slugify(text: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "collection"


def _take(it: Any, n: int) -> list[Any]:
    out = []
    for _ in range(n):
        try:
            out.append(next(it))
        except StopIteration:
            break
    return out


def _read_all(zip_path: Path, index: FileIndex, row: dict[str, Any]) -> bytes:
    with zip_path.open("rb") as fh:
        return b"".join(iter_member(fh, index.zip_entry(row)))


def _extract(zip_path: Path, index: FileIndex, row: dict[str, Any], target: Path) -> None:
    with zip_path.open("rb") as fh, target.open("wb") as out:
        for chunk in iter_member(fh, index.zip_entry(row)):
            out.write(chunk)


def _blob_rows(index: FileIndex, shas: set[str]) -> list[dict[str, Any]]:
    out = []
    for sha in shas:
        b = index.blob(sha)
        if b:
            out.append(b)
    return out
