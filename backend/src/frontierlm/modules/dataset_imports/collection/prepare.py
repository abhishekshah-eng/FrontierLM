"""Inspection for ZIP collections: index → detect datasets → suggest mappings → check references.

Runs on the worker before the user reviews anything. Leaves behind, under ``raw/<import>/work/``:

    index.db         the SQLite file index (with reference counts from the last check)
    jsonl/<path>     the archive's JSONL files, so re-checks never re-read the archive
    entries.json     offsets of the files the review screens show, for thumbnails straight
                     from the uploaded ZIP (HTTP range reads; nothing is extracted)

``recheck`` re-runs only the reference check after the user edits datasets, aliases or pins.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any

from frontierlm.core.logging import get_logger
from frontierlm.infra.storage import ObjectStore
from frontierlm.modules.dataset_imports.collection import manifest
from frontierlm.modules.dataset_imports.collection import structure as st
from frontierlm.modules.dataset_imports.collection.config import CollectionConfig
from frontierlm.modules.dataset_imports.collection.index import FileIndex
from frontierlm.modules.dataset_imports.collection.zipreader import extract_to, iter_entries
from frontierlm.modules.dataset_imports.inspection import describe_schema, suggest_mapping
from frontierlm.modules.dataset_imports.inspector import preview_safe

log = get_logger(__name__)

MAX_ENTRIES = 5_000_000
PREVIEW_ROWS_PER_DATASET = 40
FILES_PER_FOLDER_FOR_REVIEW = 24
MAX_REVIEW_FOLDERS = 500
ID_NAMES = {
    "id",
    "uid",
    "uuid",
    "_id",
    "idx",
    "key",
    "example_id",
    "sample_id",
    "qid",
    "question_id",
    "item_id",
}


def work_key(import_id: uuid.UUID | str, name: str) -> str:
    return f"raw/{import_id}/work/{name}"


def archive_has_jsonl(path: Path) -> bool:
    """Cheap check (central directory only) used to route a ZIP to the collection importer."""
    from frontierlm.modules.dataset_imports.collection.paths import role_for

    return any(not e.is_dir and role_for(e.name) == "data" for e in iter_entries(path))


# ---- mapping suggestion per dataset ---------------------------------------------------------------
def _is_chat(records: list[dict[str, Any]]) -> bool:
    hits = 0
    for r in records:
        m = r.get("messages") or r.get("conversations")
        if isinstance(m, list) and m and all(isinstance(x, dict) and ("role" in x or "from" in x) for x in m):
            hits += 1
    return bool(records) and hits >= len(records) * 0.8


def suggest_for_dataset(
    records: list[dict[str, Any]], splits: list[str], asset_fields: list[str]
) -> tuple[dict[str, Any], list[str], list[dict[str, Any]]]:
    """(mapping, notes, schema) for one dataset's sample records."""
    schema = describe_schema(records)
    notes: list[str] = []
    if _is_chat(records):
        key = "messages" if any("messages" in r for r in records) else "conversations"
        mapping: dict[str, Any] = {
            "task_type": "chat",
            "fields": [
                {
                    "target": "input.messages",
                    "source": {"kind": "path", "path": key},
                    "transforms": [{"op": "drop_final_assistant", "args": {}}],
                    "default": None,
                },
                {
                    "target": "reference.answer",
                    "source": {"kind": "path", "path": key},
                    "transforms": [{"op": "final_assistant_text", "args": {}}],
                    "default": None,
                },
            ],
            "assets": [],
            "unmapped": "metadata",
            "default_split": "test",
        }
        notes.append(
            f"Chat records: '{key}' becomes the conversation and its final assistant message the reference."
        )
    else:
        sug = suggest_mapping(schema, list(splits))
        mapping, notes = sug["mapping"], list(sug["notes"])
    # Splits come from the files in a collection; a split column would silently override them.
    fields = [f for f in mapping["fields"] if f["target"] != "split"]
    ident = next((f for f in fields if f["target"] == "external_id"), None)
    if ident is not None:
        path = ident["source"].get("path") or ""
        values = [str(r.get(path)) for r in records if r.get(path) is not None]
        if path.lower() not in ID_NAMES or len(set(values)) != len(values):
            fields = [f for f in fields if f is not ident]
            notes.append(f"'{path}' repeats or isn't an ID column, so IDs are generated as <split>:<row>.")
    mapping["fields"] = fields
    mapping["assets"] = [
        {"path": f, "kind": "auto", "role": "input", "resolve": "auto"} for f in asset_fields
    ]
    if asset_fields:
        notes.append("Asset references: " + ", ".join(asset_fields) + ".")
    return mapping, notes, schema


# ---- the check ------------------------------------------------------------------------------------
def run_checks(index: FileIndex, config: CollectionConfig, local: dict[str, Path]) -> dict[str, Any]:
    index.reset_ref_counts()
    names = st.assign_scopes(index, config)
    checks: dict[str, Any] = {}
    for i, d in enumerate(config.datasets):
        if not d.include or not any(f.include for f in d.files):
            continue
        rules = st.auto_rules_for(index, config, i, local)
        checks[d.key] = st.check_dataset(index, config, i, local, rules, names).to_dict()
    return checks


def totals(index: FileIndex) -> dict[str, Any]:
    c = index.conn
    by_role = {
        r: (n, s or 0) for r, n, s in c.execute("SELECT role, count(*), sum(size) FROM entries GROUP BY role")
    }
    assets = by_role.get("asset", (0, 0))
    referenced = index.count("ref_count > 0")
    return {
        "files": sum(n for n, _ in by_role.values()),
        "bytes": sum(s for _, s in by_role.values()),
        "by_role": {r: {"files": n, "bytes": s} for r, (n, s) in by_role.items()},
        "assets": assets[0],
        "asset_bytes": assets[1],
        "referenced": referenced,
        "unreferenced_assets": index.count("role = 'asset' AND ref_count = 0"),
        "jsonl_files": by_role.get("data", (0, 0))[0],
    }


def review_entries(index: FileIndex, checks: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Offsets for every file the review screens may show as a thumbnail."""
    wanted: set[str] = set()
    for chk in checks.values():
        for row in chk["preview"]:
            for r in row["refs"]:
                if r.get("path"):
                    wanted.add(r["path"])
                wanted.update(r.get("candidates") or [])
        for iss in chk["issues"]:
            wanted.update(iss.get("candidates") or [])
    dirs = [
        r
        for (r,) in index.conn.execute(
            "SELECT DISTINCT dir FROM entries ORDER BY dir LIMIT ?", (MAX_REVIEW_FOLDERS,)
        )
    ]
    for d in dirs:
        for row in index.entries(
            "dir = ? AND role != 'ignored'", (d,), order=f"path LIMIT {FILES_PER_FOLDER_FOR_REVIEW}"
        ):
            wanted.add(row["path"])
    out: dict[str, dict[str, Any]] = {}
    for p in wanted:
        row = index.by_path(p)
        if row:
            out[p] = {k: row[k] for k in ("offset", "csize", "size", "method", "flags", "crc")}
    return out


def _sample_rows(
    cfg_dataset: Any, local: dict[str, Path]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    files = [f for f in cfg_dataset.files if f.include and f.path in local]
    per_file = max(PREVIEW_ROWS_PER_DATASET // max(len(files), 1), 5)
    records: list[dict[str, Any]] = []
    preview: list[dict[str, Any]] = []
    for f in files:
        taken = 0
        for _, rec, _ in st.iter_jsonl(local[f.path]):
            if rec is None:
                continue
            if taken < 500 // max(len(files), 1) + 1:
                records.append(rec)
            if taken < per_file:
                preview.append({"file": f.path, "split_hint": f.split, "row": preview_safe(rec)})
            taken += 1
            if taken >= max(per_file, 500 // max(len(files), 1) + 1):
                break
    return records, preview


def _read_member(local_zip: Path, idx: FileIndex, row: dict[str, Any]) -> str:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp, local_zip.open("rb") as fh:
        target = Path(tmp) / "member"
        extract_to(fh, idx.zip_entry(row), target)
        return target.read_text(encoding="utf-8", errors="replace")


# ---- entry points ---------------------------------------------------------------------------------
async def inspect_collection(
    import_id: uuid.UUID,
    archive: dict[str, Any],
    name: str,
    local_zip: Path,
    workdir: Path,
    store: ObjectStore,
    max_bytes: int,
) -> dict[str, Any]:
    """Returns the import fields to set (inspection, collection, source_revision)."""

    def build() -> tuple[FileIndex, Any, dict[str, Path]]:
        workdir.mkdir(parents=True, exist_ok=True)
        idx, stats = FileIndex.build(
            workdir / "index.db", local_zip, max_total_bytes=max_bytes, max_entries=MAX_ENTRIES
        )
        local: dict[str, Path] = {}
        with local_zip.open("rb") as fh:
            for row in idx.entries("role = 'data'"):
                target = workdir / "jsonl" / row["path"]
                extract_to(fh, idx.zip_entry(row), target)
                local[row["path"]] = target
        return idx, stats, local

    idx, stats, local = await asyncio.to_thread(build)
    try:
        detected = await asyncio.to_thread(st.detect, idx, local)
        own = idx.by_path("/".join(p for p in (detected["wrapper"], manifest.FILE_NAME) if p))
        if own and own["size"] <= 5 * 1024**2:  # a collection.yaml exported earlier: reuse its names
            text = await asyncio.to_thread(_read_member, local_zip, idx, own)
            detected["flags"] += manifest.apply_manifest(text, detected)
        cfg = st.default_config(name, detected, {})
        per_dataset: dict[str, Any] = {}
        for d in cfg.datasets:
            if not d.files:  # a folder-only root dataset: no records, nothing to map
                per_dataset[d.key] = {"schema": [], "preview_rows": [], "notes": []}
                continue
            records, preview = await asyncio.to_thread(_sample_rows, d, local)
            mapping, notes, schema = suggest_for_dataset(records, [f.split for f in d.files], d.asset_fields)
            d.mapping = mapping
            per_dataset[d.key] = {"schema": schema, "preview_rows": preview, "notes": notes}
        checks = await asyncio.to_thread(run_checks, idx, cfg, local)
        for key, chk in checks.items():
            per_dataset[key]["total_rows"] = chk["records"]
        inspection = await _finish(import_id, idx, local, workdir, store, checks)
        first = next((d for d in cfg.datasets if d.files), None)
        inspection |= {
            "mode": "collection",
            "archive": {"name": archive["name"], "size": archive["size"], "sha256": archive.get("sha256")},
            "wrapper": detected["wrapper"],
            "flags": detected["flags"],
            "detected": {
                d["key"]: {k: d[k] for k in ("detected_fields", "asset_dirs", "prefix_rules")}
                for d in detected["datasets"]
            },
            "datasets": per_dataset,
            "index_stats": {
                "entries": stats.entries,
                "unsafe": stats.unsafe,
                "unsafe_examples": stats.examples,
                "duplicate_names": stats.duplicates,
                "symlinks": stats.symlinks,
                "encrypted": stats.encrypted,
                "unsupported_method": stats.unsupported_method,
            },
            # the generic preview/schema fields stay populated for the first dataset
            "schema": per_dataset[first.key]["schema"] if first else [],
            "preview_rows": per_dataset[first.key]["preview_rows"] if first else [],
            "data_files": [
                {"name": p, "format": "jsonl", "size": None, "split_hint": None, "rows": None}
                for p in sorted(local)
            ],
            "total_rows": sum(c["records"] for c in checks.values()),
        }
        return {
            "inspection": inspection,
            "collection": cfg.model_dump(),
            "source_revision": "sha256:" + (archive.get("sha256") or "")[:16],
        }
    finally:
        idx.close()


async def _finish(
    import_id: uuid.UUID,
    idx: FileIndex,
    local: dict[str, Path],
    workdir: Path,
    store: ObjectStore,
    checks: dict[str, Any],
) -> dict[str, Any]:
    entries = await asyncio.to_thread(review_entries, idx, checks)
    folders = await asyncio.to_thread(idx.folders)
    tot = await asyncio.to_thread(totals, idx)
    snap = workdir / "index.snapshot.db"
    await asyncio.to_thread(idx.snapshot, snap)
    await store.put_file(work_key(import_id, "index.db"), str(snap))
    await store.put_bytes(
        work_key(import_id, "entries.json"), json.dumps(entries).encode(), "application/json"
    )
    for path, file in local.items():
        await store.put_file(work_key(import_id, f"jsonl/{path}"), str(file))
    return {"checks": checks, "folders": folders, "totals": tot}


async def download_work(
    import_id: uuid.UUID, workdir: Path, store: ObjectStore, data_paths: list[str]
) -> tuple[FileIndex, dict[str, Path]]:
    db = workdir / "index.db"
    await store.download_file(work_key(import_id, "index.db"), str(db))
    local: dict[str, Path] = {}
    for p in data_paths:
        target = workdir / "jsonl" / p
        target.parent.mkdir(parents=True, exist_ok=True)
        await store.download_file(work_key(import_id, f"jsonl/{p}"), str(target))
        local[p] = target
    return FileIndex(db), local


async def recheck(
    import_id: uuid.UUID,
    inspection: dict[str, Any],
    config: CollectionConfig,
    workdir: Path,
    store: ObjectStore,
) -> dict[str, Any]:
    """Re-run the reference check with the user's current plan; returns the updated inspection."""
    paths = [f["name"] for f in inspection.get("data_files", [])]
    idx, local = await download_work(import_id, workdir, store, paths)
    try:
        checks = await asyncio.to_thread(run_checks, idx, config, local)
        out = dict(inspection)
        out |= await _finish(import_id, idx, local, workdir, store, checks)
        for key, chk in checks.items():
            if key in out.get("datasets", {}):
                out["datasets"][key]["total_rows"] = chk["records"]
        # datasets the user split off or created need sample rows for their mapping step
        for d in config.datasets:
            if d.key not in out.setdefault("datasets", {}) and d.files:
                records, preview = await asyncio.to_thread(_sample_rows, d, local)
                mapping, notes, schema = suggest_for_dataset(
                    records, [f.split for f in d.files], d.asset_fields
                )
                out["datasets"][d.key] = {
                    "schema": schema,
                    "preview_rows": preview,
                    "notes": notes,
                    "suggested_mapping": mapping,
                    "total_rows": checks.get(d.key, {}).get("records"),
                }
        out["total_rows"] = sum(c["records"] for c in checks.values())
        return out
    finally:
        idx.close()
