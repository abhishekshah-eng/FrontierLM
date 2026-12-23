"""Detecting the datasets inside an archive, and checking every reference against the index.

Detection is a proposal the user reviews; every judgement call is recorded as a flag instead of
being applied silently.

1. Ignore junk (__MACOSX, ._*, .DS_Store…) and unwrap the single folder most ZIPs are wrapped in.
2. Group JSONL files by folder. Each group's *structural root* is its folder, or the parent when the
   folder has a data-like name (data/, manifests/, splits/…).
3. Sample references from each group and resolve them archive-wide. A root grows to also cover
   the folders its references land in — unless that would swallow another group's root (then the
   referenced files stay shared by the collection).
4. Groups with the same root form one dataset. Files in one folder are splits of one dataset when
   their names look like splits (train/val/test…); otherwise each file becomes its own dataset.
5. Files outside every dataset root are shared: any dataset may reference them.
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
    DATA_DIR_NAMES,
    basename,
    common_dir,
    dirname,
    normalize_ref,
    relative_to,
    split_label,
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
SPLIT_TOKENS = {
    "train", "training", "test", "testing", "val", "valid", "validation", "dev", "eval",
    "evaluation", "holdout", "sample", "samples", "calib", "calibration", "heldout", "small", "mini",
}  # fmt: skip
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


def _split_like(path: str) -> bool:
    tokens = set(re.split(r"[^a-z]+", split_label(path)))
    return bool(tokens & SPLIT_TOKENS) or bool(re.search(r"\d{3,}[-_]of[-_]\d{3,}", path))


@dataclass
class _Group:
    dir: str
    files: list[str]
    struct_root: str
    fields: list[dict[str, Any]] = field(default_factory=list)
    asset_dirs: Counter[str] = field(default_factory=Counter)
    pairs: list[tuple[str, str]] = field(default_factory=list)
    root: str = ""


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


def detect(index: FileIndex, local_jsonl: dict[str, Path]) -> dict[str, Any]:
    """Proposed structure: datasets with roots, files (split/subset), asset fields and flags."""
    wrapper = wrapper_root(index)
    flags: list[str] = []
    data_files = sorted(local_jsonl)
    groups: dict[str, _Group] = {}
    for p in data_files:
        d = dirname(p)
        g = groups.get(d)
        if g is None:
            struct = dirname(d) if basename(d).lower() in DATA_DIR_NAMES and under(dirname(d), wrapper) else d
            if not under(struct, wrapper):
                struct = wrapper
            g = groups[d] = _Group(dir=d, files=[], struct_root=struct)
        g.files.append(p)

    # 3. sample references archive-wide (no dataset isolation yet)
    probe = ReferenceResolver(index, scope=None, allow_filename=False)
    for g in groups.values():
        records: list[dict[str, Any]] = []
        for p in g.files[:3]:
            records += sample_records(local_jsonl[p], SAMPLE_RECORDS // min(len(g.files), 3))
        g.fields = detect_fields(records)
        paths = [f["path"] for f in g.fields]
        for rec in records:
            for _, ref, _ in iter_refs(rec, paths):
                r = probe.resolve(ref, g.dir)
                if r.resolved and r.path:
                    g.asset_dirs[dirname(r.path)] += 1
                    if r.status == MatchStatus.SUFFIX_MATCH:
                        norm = normalize_ref(ref).path
                        if norm:
                            g.pairs.append((norm, r.path))

    struct_roots = {g.struct_root for g in groups.values()}
    for g in groups.values():
        g.root = g.struct_root
        if g.asset_dirs:
            grown = common_dir([g.struct_root, *g.asset_dirs])
            others = struct_roots - {g.struct_root}
            if any(under(o, grown) for o in others):
                outside = sorted(d for d in g.asset_dirs if not under(d, g.struct_root))
                owned = [d for d in outside if any(under(d, o) for o in others)]
                flags.append(
                    f"'{g.struct_root or '(archive root)'}' references files outside its own folder ("
                    + ", ".join(outside[:3])
                    + ("" if len(outside) <= 3 else ", …")
                    + "). "
                    + (
                        "Those belong to another dataset, and datasets only resolve their own files: "
                        "pin them manually or move the folder."
                        if owned
                        else "They stay shared by the collection, so this dataset can still use them."
                    )
                )
            elif under(grown, wrapper):
                g.root = grown

    # 4. datasets: same root → one dataset; non-split-like sibling files → one dataset each
    by_root: dict[str, list[_Group]] = defaultdict(list)
    for g in groups.values():
        by_root[g.root].append(g)
    datasets: list[dict[str, Any]] = []
    used_keys: set[str] = set()

    def add(name: str, root: str, files: list[str], gs: list[_Group], shared_root: bool) -> None:
        base = _slug(name)
        key, n = base, 2
        while key in used_keys:
            key, n = f"{base}-{n}", n + 1
        used_keys.add(key)
        field_paths: list[str] = []
        for g in gs:
            for f in g.fields:
                if f["path"] not in field_paths:
                    field_paths.append(f["path"])
        datasets.append(
            {
                "key": key,
                "name": name,
                "root": root,
                "shared_root": shared_root,
                "files": [
                    {
                        "path": p,
                        "split": "test" if len(files) == 1 and not _split_like(p) else split_label(p),
                        "subset": _subset(p, root),
                        "include": True,
                    }
                    for p in files
                ],
                "asset_fields": field_paths,
                "detected_fields": [f for g in gs for f in g.fields],
                "asset_dirs": sorted({d for g in gs for d in g.asset_dirs}),
                "prefix_rules": detect_prefix_rules([pr for g in gs for pr in g.pairs]),
            }
        )

    for root, gs in sorted(by_root.items()):
        files = sorted(p for g in gs for p in g.files)
        root_name = basename(root) or basename(wrapper) or "dataset"
        if len(files) > 1 and not any(_split_like(p) for p in files):
            flags.append(
                f"{len(files)} files in '{root or '(archive root)'}' don't look like splits "
                "(train/val/test…), so each became its own dataset — merge them if they belong together."
            )
            for p in files:
                add(_title(split_label(p)), root, [p], gs, True)
        else:
            if len(files) > 1 and not all(_split_like(p) for p in files):
                flags.append(
                    f"In '{root or '(archive root)'}', "
                    + ", ".join(basename(p) for p in files if not _split_like(p))
                    + " were treated as splits of the same dataset."
                )
            add(_title(root_name), root, files, gs, False)
    roots = sorted({d["root"] for d in datasets})
    for a in roots:
        for b in roots:
            if a != b and under(b, a):
                flags.append(
                    f"Dataset folder '{b}' is inside '{a or '(archive root)'}'; they were kept separate "
                    "and files under it belong to the inner dataset."
                )
    return {"wrapper": wrapper, "datasets": datasets, "flags": flags}


def _subset(path: str, root: str) -> str | None:
    rel_dir = dirname(relative_to(path, root)) if under(path, root) else dirname(path)
    parts = [p for p in rel_dir.split("/") if p and p.lower() not in DATA_DIR_NAMES]
    return "/".join(parts)[:100] or None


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
                files=[CollectionFile(**f) for f in d["files"]],
                asset_fields=d["asset_fields"],
                mapping=mappings.get(d["key"]),
                slug=None,
            )
            for d in detected["datasets"]
        ],
    )


def scope_of(config: CollectionConfig, position: int) -> int:
    """A dataset's own scope number, or SHARED when it shares its root folder with another."""
    d = config.datasets[position]
    same = [i for i, x in enumerate(config.datasets) if x.include and x.root == d.root]
    return position if same == [position] else SHARED


def assign_scopes(index: FileIndex, config: CollectionConfig) -> dict[int, str]:
    """Scope numbers per dataset (position in the config); roots shared by several datasets and
    files outside every root are SHARED. Returns scope → dataset name (for hints)."""
    by_root: dict[str, list[int]] = defaultdict(list)
    for i, d in enumerate(config.datasets):
        if d.include:
            by_root[d.root].append(i)
    roots = [(root, ids[0] if len(ids) == 1 else SHARED) for root, ids in by_root.items()]
    index.assign_scopes(roots, unassigned=SHARED)
    return {i: d.name for i, d in enumerate(config.datasets)}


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
    scope = scope_of(config, position)
    return ReferenceResolver(
        index,
        scope=scope,
        root=d.root,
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
