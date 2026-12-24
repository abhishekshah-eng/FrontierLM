"""Detecting the datasets inside an archive, and checking every reference against the index.

Collection → Datasets → Files/Assets. Detection is a deterministic proposal the user reviews:

1. Ignore junk (__MACOSX, ._*, .DS_Store…). The collection root is the single folder the ZIP is
   wrapped in, or the archive root. It is always a dataset (the *root dataset*), even when it
   holds no JSONL files.
2. Every other folder that directly contains JSONL files is a dataset too, at any depth. Its
   parent is the nearest dataset folder above it. Folders without JSONL files are only folders.
   No folder or file names are special.
3. A dataset owns the JSONL files directly in its folder, each a split named after the file
   ('Train Set.jsonl' → 'Train Set'). Other files belong to the nearest dataset folder above them;
   a file never belongs to two datasets.
4. Ownership doesn't limit references: a record may point at any file in the collection, by a
   path relative to its own file, its dataset or the collection root (see the resolver).
5. Sample references to find the fields that hold paths and the prefix rules that map absolute
   paths written on another machine into the archive.
"""

from __future__ import annotations

import gzip
import io
import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any, cast

from frontierlm.modules.dataset_imports.collection.config import (
    CollectionConfig,
    CollectionDataset,
    CollectionFile,
)
from frontierlm.modules.dataset_imports.collection.index import SHARED, FileIndex
from frontierlm.modules.dataset_imports.collection.paths import (
    basename,
    common_dir,
    dirname,
    folder_splits,
    normalize_ref,
    relative_to,
    under,
)
from frontierlm.modules.dataset_imports.collection.refs import detect_fields, iter_refs
from frontierlm.modules.dataset_imports.collection.resolver import (
    MatchStatus,
    ReferenceResolver,
    detect_prefix_rules,
    make_rules,
)

SAMPLE_RECORDS = 200
MAX_ISSUES_PER_DATASET = 500
MAX_PREVIEW_ROWS = 60


def iter_jsonl(path: Path) -> Iterator[tuple[int, dict[str, Any] | None, str | None]]:
    """(line number, record, error) for each non-blank line; never loads the file."""
    raw = cast(IO[bytes], gzip.open(path, "rb") if path.name.endswith(".gz") else path.open("rb"))  # noqa: SIM115
    with io.TextIOWrapper(raw, encoding="utf-8-sig", errors="replace") as fh:
        for n, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                yield n, None, f"invalid JSON: {exc.msg}"
                continue
            yield n, (obj if isinstance(obj, dict) else {"value": obj}), None


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s or "dataset")[:80]


def _title(text: str) -> str:
    words = re.sub(r"[_\-.]+", " ", text).strip()
    return (words[:1].upper() + words[1:]) if words else "Dataset"


def wrapper_root(index: FileIndex) -> str:
    row = index.conn.execute(
        "SELECT min(path), max(path), count(*) FROM entries WHERE role != 'ignored'"
    ).fetchone()
    if not row or not row[2]:
        return ""
    lo, hi, n = row
    root = common_dir([lo, hi])
    if n == 1 or root == lo:  # a single file: its folder
        root = dirname(lo)
    return root


def sample_records(local: Path, limit: int = SAMPLE_RECORDS) -> list[dict[str, Any]]:
    out = []
    for _, rec, _ in iter_jsonl(local):
        if rec is not None:
            out.append(rec)
        if len(out) >= limit:
            break
    return out


def _dataset_key(root: str, collection_root: str, used: set[str]) -> str:
    rel = relative_to(root, collection_root) if root != collection_root else ""
    base = _slug(rel.replace("/", "-")) if rel else _slug(basename(root) or "root")
    key, n = base, 2
    while key in used:
        key, n = f"{base[:76]}-{n}", n + 1
    used.add(key)
    return key


def detect(index: FileIndex, local_jsonl: dict[str, Path]) -> dict[str, Any]:
    """Proposed structure: the root dataset plus one dataset per folder holding JSONL files."""
    root = wrapper_root(index)
    by_dir: dict[str, list[str]] = defaultdict(list)
    for p in sorted(local_jsonl):
        by_dir[dirname(p)].append(p)
    # every dataset folder, parents before children (sorted by depth, then path)
    folders = sorted({root, *by_dir}, key=lambda d: (d.count("/") + (1 if d else 0), d))
    folders = [d for d in folders if d == root or under(d, root)]
    used: set[str] = set()
    keys = {d: _dataset_key(d, root, used) for d in folders}

    def parent_of(folder: str) -> str | None:
        if folder == root:
            return None
        cur = dirname(folder)
        while True:
            if cur in keys and (cur == root or under(cur, root)):
                return keys[cur]
            if cur == root or not cur:
                return keys[root]
            cur = dirname(cur)

    probe = ReferenceResolver(index, scope=None, root=root, allow_filename=False)
    datasets: list[dict[str, Any]] = []
    for folder in folders:
        files = by_dir.get(folder, [])
        records: list[dict[str, Any]] = []
        per_file = max(SAMPLE_RECORDS // max(min(len(files), 10), 1), 20)
        for p in files[:10]:
            records += sample_records(local_jsonl[p], per_file)
        fields = detect_fields(records)
        paths = [f["path"] for f in fields]
        asset_dirs: Counter[str] = Counter()
        pairs: list[tuple[str, str]] = []
        for p in files[:10]:
            for rec in sample_records(local_jsonl[p], per_file):
                for _, ref, _ in iter_refs(rec, paths):
                    r = probe.resolve(ref, dirname(p))
                    if r.resolved and r.path:
                        asset_dirs[dirname(r.path)] += 1
                        if r.status == MatchStatus.SUFFIX_MATCH:
                            norm = normalize_ref(ref).path
                            if norm:
                                pairs.append((norm, r.path))
        splits = folder_splits(files)
        name = basename(folder) or "dataset"
        datasets.append(
            {
                "key": keys[folder],
                "name": _title(name),
                "root": folder,
                "parent": parent_of(folder),
                "is_root": folder == root,
                "files": [{"path": p, "split": splits[p], "subset": None, "include": True} for p in files],
                "asset_fields": paths,
                "detected_fields": fields,
                "asset_dirs": sorted(asset_dirs),
                "prefix_rules": detect_prefix_rules(pairs),
            }
        )
    flags: list[str] = []
    outside = sorted(p for p in local_jsonl if not under(p, root) and dirname(p) != root)
    if outside:
        flags.append(f"{len(outside)} JSONL files are outside the collection folder and were skipped.")
    if not by_dir.get(root):
        flags.append(
            f"The top folder '{root or '(archive root)'}' has no JSONL files: its dataset holds "
            "only the files around the nested datasets."
        )
    return {"wrapper": root, "datasets": datasets, "flags": flags}


def default_config(
    name: str, detected: dict[str, Any], mappings: dict[str, dict[str, Any] | None]
) -> CollectionConfig:
    return CollectionConfig(
        name=name,
        slug=None,
        datasets=[
            CollectionDataset(
                key=d["key"],
                name=d["name"],
                root=d["root"],
                parent=d["parent"],
                is_root=d["is_root"],
                include=d.get("include", True),
                files=[CollectionFile(**f) for f in d["files"]],
                asset_fields=d["asset_fields"],
                mapping=mappings.get(d["key"]),
                slug=None,
            )
            for d in detected["datasets"]
        ],
    )


def scope_of(config: CollectionConfig, position: int) -> int:
    """A dataset's own scope number (files it owns), or SHARED when its folder is shared by
    several datasets (only in plans made before one-dataset-per-folder detection)."""
    d = config.datasets[position]
    built = config.built()
    same = [i for i, x in enumerate(config.datasets) if x in built and x.root == d.root]
    return position if same == [position] else SHARED


def assign_scopes(index: FileIndex, config: CollectionConfig) -> dict[int, str]:
    """Ownership: every file goes to the deepest dataset folder that contains it (one owner per
    file, never its ancestors too). Folders shared by several datasets and files outside every
    dataset folder are SHARED. Returns scope → dataset name."""
    built = config.built()
    by_root: dict[str, list[int]] = defaultdict(list)
    for i, d in enumerate(config.datasets):
        if d in built:
            by_root[d.root].append(i)
    roots = [(root, ids[0] if len(ids) == 1 else SHARED) for root, ids in by_root.items()]
    index.assign_scopes(roots, unassigned=SHARED)
    return {i: d.name for i, d in enumerate(config.datasets)}


def collection_root(config: CollectionConfig) -> str:
    root = next((d.root for d in config.datasets if d.is_root), None)
    return root if root is not None else common_dir([d.root for d in config.datasets] or [""])


@dataclass
class DatasetCheck:
    key: str
    records: int = 0
    unreadable: int = 0
    references: int = 0
    unique_references: int = 0
    rows_with_problems: int = 0
    by_status: Counter[str] = field(default_factory=Counter)
    issues: list[dict[str, Any]] = field(default_factory=list)
    preview: list[dict[str, Any]] = field(default_factory=list)
    files: dict[str, int] = field(default_factory=dict)
    splits: Counter[str] = field(default_factory=Counter)
    prefix_rules: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "records": self.records,
            "unreadable": self.unreadable,
            "references": self.references,
            "unique_references": self.unique_references,
            "rows_with_problems": self.rows_with_problems,
            "by_status": dict(self.by_status),
            "issues": self.issues,
            "preview": self.preview,
            "files": self.files,
            "splits": dict(self.splits),
            "prefix_rules": self.prefix_rules,
        }


def build_resolver(
    index: FileIndex,
    config: CollectionConfig,
    position: int,
    auto_rules: list[dict[str, Any]],
    scope_names: dict[int, str],
) -> ReferenceResolver:
    d = config.datasets[position]
    rs = config.resolver
    # one asset namespace: any dataset may use any file in the collection (ownership is only
    # about which dataset a file is listed under)
    return ReferenceResolver(
        index,
        scope=None,
        root=d.root,
        collection_root=collection_root(config),
        rules=make_rules([a.model_dump() for a in rs.aliases], auto_rules if rs.auto_prefix else []),
        manual=d.manual,
        case_sensitive=rs.case_sensitive,
        allow_filename=rs.allow_filename,
        scope_names=scope_names,
    )


def check_dataset(
    index: FileIndex,
    config: CollectionConfig,
    position: int,
    local_jsonl: dict[str, Path],
    auto_rules: list[dict[str, Any]],
    scope_names: dict[int, str],
) -> DatasetCheck:
    """Resolve every reference of one dataset; collect counts, problems and a preview.

    Streams the files; per-file references are memoized by the resolver, and per-file reference
    counts are flushed to the index in batches so memory stays bounded.
    """
    d = config.datasets[position]
    resolver = build_resolver(index, config, position, auto_rules, scope_names)
    out = DatasetCheck(key=d.key, prefix_rules=auto_rules if config.resolver.auto_prefix else [])
    unique: set[tuple[str, str]] = set()
    counts: Counter[int] = Counter()
    issue_keys: set[str] = set()
    for f in d.files:
        if not f.include:
            continue
        local = local_jsonl.get(f.path)
        if local is None:
            continue
        rec_dir = dirname(f.path)
        n_file = 0
        for line, rec, _err in iter_jsonl(local):
            if rec is None:
                out.unreadable += 1
                continue
            out.records += 1
            n_file += 1
            out.splits[f.split] += 1
            row_refs = []
            bad = False
            for where, ref, _ in iter_refs(rec, d.asset_fields):
                out.references += 1
                if len(unique) < 2_000_000:
                    unique.add((ref, rec_dir))
                r = resolver.resolve(ref, rec_dir)
                out.by_status[r.status.value] += 1
                if r.entry_id is not None:
                    counts[r.entry_id] += 1
                if not r.resolved and r.status not in (MatchStatus.EXTERNAL_URL, MatchStatus.INLINE):
                    bad = True
                    if ref not in issue_keys and len(out.issues) < MAX_ISSUES_PER_DATASET:
                        issue_keys.add(ref)
                        out.issues.append(
                            {"reference": ref, "file": f.path, "line": line, "field": where, **r.to_dict()}
                        )
                row_refs.append({"field": where, "reference": ref, **r.to_dict()})
            out.rows_with_problems += bad
            if len(out.preview) < MAX_PREVIEW_ROWS and (n_file <= 6 or bad):
                out.preview.append({"file": f.path, "line": line, "split": f.split, "refs": row_refs})
            if len(counts) >= 50_000:
                index.add_ref_counts(dict(counts))
                counts.clear()
        out.files[f.path] = n_file
    if counts:
        index.add_ref_counts(dict(counts))
    out.unique_references = len(unique)
    return out


def auto_rules_for(
    index: FileIndex, config: CollectionConfig, position: int, local_jsonl: dict[str, Path]
) -> list[dict[str, Any]]:
    """Prefix rules from a sample of this dataset's references (fuzzy matches only)."""
    d = config.datasets[position]
    probe = build_resolver(index, config, position, [], {})
    pairs: list[tuple[str, str]] = []
    for f in d.files:
        if not f.include or f.path not in local_jsonl:
            continue
        for rec in sample_records(local_jsonl[f.path], 300):
            for _, ref, _ in iter_refs(rec, d.asset_fields):
                r = probe.resolve(ref, dirname(f.path))
                if r.status == MatchStatus.SUFFIX_MATCH and r.path:
                    norm = normalize_ref(ref).path
                    if norm:
                        pairs.append((norm, r.path))
        if len(pairs) > 2000:
            break
    return detect_prefix_rules(pairs)
