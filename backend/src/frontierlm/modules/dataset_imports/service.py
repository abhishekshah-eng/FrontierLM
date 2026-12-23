"""Import use cases (API side): create, upload, configure, preview, start, cancel, retry."""

from __future__ import annotations

import re
import uuid
from pathlib import PurePosixPath
from typing import Any

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import InvalidStateError, NotFoundError, ValidationError
from frontierlm.core.logging import get_logger
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.infra.storage import ObjectStore, get_object_store
from frontierlm.modules.dataset_imports.domain import (
    DatasetTarget,
    MappingSpec,
    SamplingSpec,
    ValidationPolicy,
)
from frontierlm.modules.dataset_imports.formats.base import DATA_EXTENSIONS, UNSUPPORTED_HINTS
from frontierlm.modules.dataset_imports.models import ACTIVE_STATUSES, DatasetImport, ImportStatus, SourceType
from frontierlm.modules.dataset_imports.normalizer import ISSUE_LABELS, DuplicateTracker, RawRecord, normalize
from frontierlm.modules.dataset_imports.repository import ImportRepository
from frontierlm.modules.dataset_imports.sampling import target_size
from frontierlm.modules.dataset_imports.schemas import ImportCreate
from frontierlm.modules.datasets.models import Dataset, DatasetVersion, DatasetVersionStatus

log = get_logger(__name__)


def _pydantic_errors(exc: PydanticValidationError, prefix: str) -> list[str]:
    out = []
    for e in exc.errors():
        loc = ".".join(str(p) for p in e["loc"])
        out.append(f"{prefix}{'.' + loc if loc else ''}: {e['msg']}")
    return out


GENERIC_STEMS = {
    "test",
    "train",
    "validation",
    "dev",
    "data",
    "dataset",
    "default",
    "main",
    "resolve",
    "datasets",
}


def default_name(raw: str) -> str:
    """Readable default dataset name from a file name or URL."""
    from urllib.parse import urlparse

    path = urlparse(raw).path if "://" in raw else raw
    hf = re.match(r"^/datasets/[^/]+/([^/]+)/", path)
    parts = [p for p in PurePosixPath(path).parts if p != "/"]
    stem = parts[-1] if parts else ""
    for ext in (".gz", *DATA_EXTENSIONS):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    stem = re.sub(r"[-_]?\d{3,}[-_]of[-_]\d{3,}$", "", stem)  # parquet shard suffix
    if hf:
        stem = (
            f"{hf.group(1)} {stem}"
            if stem.lower() not in GENERIC_STEMS - {"test", "train", "validation", "dev"}
            else hf.group(1)
        )
    elif stem.lower() in GENERIC_STEMS:
        parent = next((p for p in reversed(parts[:-1]) if p.lower() not in GENERIC_STEMS), None)
        stem = f"{parent} {stem}" if parent else stem
    words = re.sub(r"[_\-.]+", " ", stem).strip()
    return (words[:1].upper() + words[1:]) if words else "Untitled dataset"


class ImportService:
    def __init__(self, session: AsyncSession, store: ObjectStore | None = None) -> None:
        self.session = session
        self.repo = ImportRepository(session)
        self._store = store
        self.settings = get_settings()

    @property
    def store(self) -> ObjectStore:
        if self._store is None:
            self._store = get_object_store()
        return self._store

    async def get(self, import_id: uuid.UUID) -> DatasetImport:
        imp = await self.repo.get(import_id)
        if imp is None:
            raise NotFoundError(f"Import {import_id} not found")
        return imp

    async def _publish(self, kind: str, imp: DatasetImport) -> None:
        await self.session.commit()  # the worker must see the row first
        await self.session.refresh(imp)  # reload server-generated columns (updated_at)
        await get_queue(Queue.INGEST).publish({"type": kind, "import_id": str(imp.id)})

    # ---- create -----------------------------------------------------------------------------
    async def create(self, body: ImportCreate) -> DatasetImport:
        src = body.source
        if src.type == "upload":
            imp = DatasetImport(
                name=src.name or "Uploaded dataset",
                status=ImportStatus.UPLOADING,
                source_type=SourceType.UPLOAD,
                source={},
            )
        elif src.type == "url":
            imp = DatasetImport(
                name=src.name or default_name(str(src.url)),
                status=ImportStatus.INSPECTING,
                source_type=SourceType.URL,
                source={"url": str(src.url)},
            )
        elif src.type == "huggingface":
            imp = DatasetImport(
                name=src.name or src.repo.split("/")[-1],
                status=ImportStatus.INSPECTING,
                source_type=SourceType.HUGGINGFACE,
                source={"repo": src.repo, "config": src.config, "splits": src.splits},
            )
        else:
            ds = await self.session.scalar(select(Dataset).where(Dataset.slug == src.dataset_slug))
            dv = (
                await self.session.scalar(
                    select(DatasetVersion).where(
                        DatasetVersion.dataset_id == ds.id, DatasetVersion.version == src.version
                    )
                )
                if ds
                else None
            )
            if ds is None or dv is None:
                raise NotFoundError(f"{src.dataset_slug} v{src.version} not found")
            if dv.status != DatasetVersionStatus.READY:
                raise InvalidStateError(f"{src.dataset_slug} v{src.version} is not ready")
            imp = DatasetImport(
                name=src.name or f"{ds.name} (sample)",
                status=ImportStatus.INSPECTING,
                source_type=SourceType.DATASET_VERSION,
                source={
                    "version_id": str(dv.id),
                    "dataset_slug": ds.slug,
                    "version": dv.version,
                    "checksum": dv.checksum,
                },
            )
        imp.sampling = {"enabled": src.type == "dataset_version"}
        imp.validation = ValidationPolicy.model_validate({}).model_dump()
        imp.target = {"name": imp.name}
        if body.target:
            errors = self._validate_config(None, None, None, body.target)
            if errors:
                raise ValidationError("Invalid target", details={"errors": errors})
            existing = body.target.get("existing_slug")
            if existing and not await self.session.scalar(select(Dataset.id).where(Dataset.slug == existing)):
                raise NotFoundError(f"Dataset '{existing}' not found")
            imp.target = {**imp.target, **body.target}
        self.session.add(imp)
        await self.session.flush()
        if imp.status == ImportStatus.INSPECTING:
            await self._publish("inspect_import", imp)
        return imp

    # ---- uploads ----------------------------------------------------------------------------
    def _file(self, imp: DatasetImport, file_id: str) -> dict[str, Any]:
        f = next((f for f in imp.files if f["file_id"] == file_id), None)
        if f is None:
            raise NotFoundError(f"file {file_id} not found in this import")
        return f

    def _require(self, imp: DatasetImport, *statuses: ImportStatus) -> None:
        if imp.status not in statuses:
            raise InvalidStateError(
                f"Import is {imp.status}; this needs {' or '.join(s.value for s in statuses)}"
            )

    async def add_file(
        self, import_id: uuid.UUID, name: str, size: int, content_type: str | None
    ) -> dict[str, Any]:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.UPLOADING)
        lower = name.lower().removesuffix(".gz")
        ext = PurePosixPath(lower).suffix
        if ext in UNSUPPORTED_HINTS:
            raise ValidationError(UNSUPPORTED_HINTS[ext])
        if ext not in DATA_EXTENSIONS:
            raise ValidationError(
                f"Unsupported file type '{ext or name}'. Use CSV, TSV, JSON, JSONL, Parquet, XLSX or ZIP."
            )
        if size > self.settings.import_max_file_bytes:
            raise ValidationError(
                f"File is {size / 1e9:.2f} GB; limit {self.settings.import_max_file_bytes / 1e9:.1f} GB"
            )
        if len(imp.files) >= 50:
            raise ValidationError("At most 50 files per import — put more in a ZIP")
        file_id = uuid.uuid4().hex[:12]
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", PurePosixPath(name).name)
        key = f"raw/{imp.id}/{file_id}/{safe}"
        upload_id = await self.store.create_multipart(key, content_type or "application/octet-stream")
        part = self.settings.import_part_bytes
        entry = {
            "file_id": file_id,
            "name": PurePosixPath(name).name,
            "size": size,
            "key": key,
            "upload_id": upload_id,
            "part_size": part,
            "parts_total": max(1, -(-size // part)),
            "status": "uploading",
        }
        imp.files = [*imp.files, entry]
        if imp.name == "Uploaded dataset":
            imp.name = default_name(name)
            imp.target = {**imp.target, "name": imp.name}
        return entry

    async def upload_part(self, import_id: uuid.UUID, file_id: str, part: int, data: bytes) -> None:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.UPLOADING)
        f = self._file(imp, file_id)
        if f["status"] != "uploading":
            raise InvalidStateError("file is not being uploaded")
        if not 1 <= part <= f["parts_total"]:
            raise ValidationError(f"part must be between 1 and {f['parts_total']}")
        expected = (
            f["part_size"] if part < f["parts_total"] else f["size"] - f["part_size"] * (f["parts_total"] - 1)
        )
        if len(data) != expected:
            raise ValidationError(f"part {part} must be {expected} bytes, got {len(data)}")
        await self.store.upload_part(f["key"], f["upload_id"], part, data)

    async def complete_file(self, import_id: uuid.UUID, file_id: str) -> dict[str, Any]:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.UPLOADING)
        f = self._file(imp, file_id)
        try:
            await self.store.complete_multipart(f["key"], f["upload_id"])
        except Exception as exc:
            raise ValidationError(f"upload incomplete: {exc}") from exc
        head = await self.store.head(f["key"])
        if head is None or int(head.get("ContentLength", -1)) != f["size"]:
            raise ValidationError("stored file size does not match — please upload again")
        f = {**f, "status": "uploaded"}
        imp.files = [f if x["file_id"] == file_id else x for x in imp.files]
        return f

    async def remove_file(self, import_id: uuid.UUID, file_id: str) -> None:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.UPLOADING)
        f = self._file(imp, file_id)
        if f["status"] == "uploading":
            await self.store.abort_multipart(f["key"], f["upload_id"])
        else:
            await self.store.delete_prefix(f["key"])
        imp.files = [x for x in imp.files if x["file_id"] != file_id]

    async def finish_upload(self, import_id: uuid.UUID) -> DatasetImport:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.UPLOADING)
        if not any(f["status"] == "uploaded" for f in imp.files):
            raise ValidationError("Upload at least one file first")
        if any(f["status"] != "uploaded" for f in imp.files):
            raise ValidationError("Some files are still uploading")
        imp.status = ImportStatus.INSPECTING
        await self._publish("inspect_import", imp)
        return imp

    # ---- configure ----------------------------------------------------------------------------
    def _validate_config(
        self, mapping: dict | None, sampling: dict | None, validation: dict | None, target: dict | None
    ) -> list[str]:
        errors: list[str] = []
        for model, value, label in (
            (MappingSpec, mapping, "mapping"),
            (SamplingSpec, sampling, "sampling"),
            (ValidationPolicy, validation, "validation"),
            (DatasetTarget, target, "target"),
        ):
            if value is None:
                continue
            try:
                model.model_validate(
                    {k: v for k, v in value.items() if k != "seed_used"} if label == "sampling" else value
                )
            except PydanticValidationError as exc:
                errors += _pydantic_errors(exc, label)
        return errors

    async def configure(
        self,
        import_id: uuid.UUID,
        mapping: dict | None,
        sampling: dict | None,
        validation: dict | None,
        target: dict | None,
    ) -> DatasetImport:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.CONFIGURING, ImportStatus.FAILED, ImportStatus.CANCELLED)
        errors = self._validate_config(mapping, sampling, validation, target)
        if errors:
            raise ValidationError("Invalid import configuration", details={"errors": errors})
        if mapping is not None:
            imp.mapping = mapping
        if sampling is not None:
            imp.sampling = {k: v for k, v in sampling.items() if k != "seed_used"}
        if validation is not None:
            imp.validation = validation
        if target is not None:
            imp.target = target
        return imp

    async def preview(self, import_id: uuid.UUID, mapping: dict[str, Any] | None) -> dict[str, Any]:
        imp = await self.get(import_id)
        if not imp.inspection:
            raise InvalidStateError("The source has not been inspected yet")
        try:
            spec = MappingSpec.model_validate(mapping if mapping is not None else imp.mapping)
        except PydanticValidationError as exc:
            return {
                "rows": 0,
                "valid": 0,
                "invalid": 0,
                "issues": [],
                "samples": [],
                "splits": {},
                "mapping_errors": _pydantic_errors(exc, "mapping"),
            }
        dups = DuplicateTracker()
        samples: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        splits: dict[str, int] = {}
        valid = 0
        for i, p in enumerate(imp.inspection.get("preview_rows", [])):
            raw = RawRecord(data=p["row"], file=p["file"], row=i + 1, split_hint=p.get("split_hint"))
            rec, issues = normalize(raw, spec)
            if rec is not None:
                rec.external_id = rec.external_id or f"{rec.split}:{i + 1:06d}"
                dup = dups.check(rec)
                if dup:
                    issues = [*issues, dup]
            for iss in issues:
                counts[iss.code] = counts.get(iss.code, 0) + 1
            ok = rec is not None and not issues
            valid += ok
            if rec is not None:
                splits[rec.split] = splits.get(rec.split, 0) + 1
            samples.append(
                {
                    "file": p["file"],
                    "row": i + 1,
                    "valid": ok,
                    "issues": [
                        {
                            "code": x.code,
                            "label": ISSUE_LABELS.get(x.code, x.code),
                            "field": x.field,
                            "message": x.message,
                        }
                        for x in issues
                    ],
                    "sample": None
                    if rec is None
                    else {
                        "external_id": rec.external_id,
                        "split": rec.split,
                        "subset": rec.subset,
                        "category": rec.category,
                        "task_type": spec.task_type.value,
                        "input": rec.input,
                        "reference": rec.reference,
                        "metadata": rec.metadata,
                        "assets": [
                            {"path": a["path"], "kind": a["kind"], "role": a["role"]} for a in rec.asset_refs
                        ],
                    },
                }
            )
        n = len(samples)
        return {
            "rows": n,
            "valid": valid,
            "invalid": n - valid,
            "issues": [
                {"code": c, "label": ISSUE_LABELS.get(c, c), "count": k}
                for c, k in sorted(counts.items(), key=lambda x: -x[1])
            ],
            "samples": samples,
            "splits": splits,
        }

    def estimate(self, imp: DatasetImport, sampling: dict[str, Any]) -> dict[str, Any]:
        total = imp.inspection.get("total_rows")
        spec = SamplingSpec.model_validate({k: v for k, v in sampling.items() if k != "seed_used"})
        if not spec.enabled:
            return {"population": total, "selected": total}
        return {"population": total, "selected": target_size(spec, total) if total else None}

    async def start(
        self,
        import_id: uuid.UUID,
        mapping: dict | None,
        sampling: dict | None,
        validation: dict | None,
        target: dict | None,
    ) -> DatasetImport:
        imp = await self.configure(import_id, mapping, sampling, validation, target)
        errors = self._validate_config(imp.mapping or None, imp.sampling, imp.validation, imp.target)
        if not imp.mapping:
            errors.append("mapping: required")
        if errors:
            raise ValidationError("Invalid import configuration", details={"errors": errors})
        tgt = DatasetTarget.model_validate(imp.target)
        if tgt.existing_slug:
            if not await self.session.scalar(select(Dataset.id).where(Dataset.slug == tgt.existing_slug)):
                raise ValidationError(f"Dataset '{tgt.existing_slug}' does not exist")
        elif tgt.slug and await self.session.scalar(select(Dataset.id).where(Dataset.slug == tgt.slug)):
            raise ValidationError(f"The id '{tgt.slug}' is taken — choose another or import as a new version")
        if not tgt.name and not tgt.existing_slug:
            imp.target = {**imp.target, "name": imp.name}
        imp.status = ImportStatus.QUEUED
        imp.attempts = 0
        imp.cancel_requested = False
        imp.progress = {"stage": "queued"}
        imp.report = {}
        imp.error = imp.error_code = None
        await self._publish("run_import", imp)
        return imp

    async def retry(self, import_id: uuid.UUID) -> DatasetImport:
        imp = await self.get(import_id)
        self._require(imp, ImportStatus.FAILED, ImportStatus.CANCELLED)
        if not imp.inspection:  # failed during inspection → inspect again
            imp.status = ImportStatus.INSPECTING
            imp.error = imp.error_code = None
            await self._publish("inspect_import", imp)
            return imp
        return await self.start(import_id, None, None, None, None)

    async def cancel(self, import_id: uuid.UUID) -> DatasetImport:
        imp = await self.get(import_id)
        if imp.status in (ImportStatus.COMPLETED, ImportStatus.CANCELLED):
            raise InvalidStateError(f"Import is already {imp.status}")
        if imp.status == ImportStatus.PROCESSING:
            imp.cancel_requested = True  # the worker stops at its next checkpoint
        else:
            imp.status = ImportStatus.CANCELLED
            imp.error, imp.error_code = "Cancelled by user", "cancelled"
            for f in imp.files:
                if f.get("status") == "uploading":
                    await self.store.abort_multipart(f["key"], f["upload_id"])
        return imp

    async def delete(self, import_id: uuid.UUID) -> None:
        imp = await self.get(import_id)
        if imp.status in ACTIVE_STATUSES:
            raise InvalidStateError("Cancel the import before deleting it")
        if imp.status == ImportStatus.COMPLETED:
            raise InvalidStateError("Completed imports are kept for provenance")
        await self.store.delete_prefix(f"raw/{imp.id}/")
        await self.session.delete(imp)
