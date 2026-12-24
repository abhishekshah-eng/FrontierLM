"""Disk-backed index of every file in an archive (SQLite, one database per import).

Memory stays bounded at any archive size: rows go in through batched inserts, lookups are B-tree
queries, and SQLite's page cache is capped. Indexes are created after the bulk load.

Lookup keys per file:
    path        exact archive path                   UNIQUE
    name        file name                            (scope, name)
    rev         reversed components + '/'            (scope, rev)  → suffix lookups as range scans
    *_fold      case-folded copies of the above      for case-insensitive mode and hints
``scope`` is the dataset a file belongs to (``-1`` = shared by the collection, ``-2`` = unassigned).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from frontierlm.modules.dataset_imports.collection.paths import (
    basename,
    dirname,
    ext_of,
    rev_key,
    role_for,
)
from frontierlm.modules.dataset_imports.collection.zipreader import (
    SUPPORTED_METHODS,
    ZipEntry,
    iter_entries,
)

SHARED = -1
BATCH = 10_000
MATCHABLE_ROLES = ("asset", "metadata", "data_unsupported")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    dir TEXT NOT NULL,
    name TEXT NOT NULL,
    ext TEXT NOT NULL,
    rev TEXT NOT NULL,
    path_fold TEXT NOT NULL,
    name_fold TEXT NOT NULL,
    rev_fold TEXT NOT NULL,
    size INTEGER NOT NULL,
    csize INTEGER NOT NULL,
    offset INTEGER NOT NULL,
    method INTEGER NOT NULL,
    flags INTEGER NOT NULL,
    crc INTEGER NOT NULL,
    role TEXT NOT NULL,
    note TEXT,
    matchable INTEGER NOT NULL,
    scope INTEGER NOT NULL DEFAULT -1,
    sha256 TEXT,
    kind TEXT,
    mime TEXT,
    ref_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS blobs (
    sha256 TEXT PRIMARY KEY, asset_id TEXT NOT NULL, kind TEXT, mime TEXT, size INTEGER
);
"""
_INDEXES = """
CREATE INDEX IF NOT EXISTS ix_name ON entries(scope, name) WHERE matchable = 1;
CREATE INDEX IF NOT EXISTS ix_rev ON entries(scope, rev) WHERE matchable = 1;
CREATE INDEX IF NOT EXISTS ix_name_fold ON entries(scope, name_fold) WHERE matchable = 1;
CREATE INDEX IF NOT EXISTS ix_rev_fold ON entries(scope, rev_fold) WHERE matchable = 1;
CREATE INDEX IF NOT EXISTS ix_path_fold ON entries(path_fold);
CREATE INDEX IF NOT EXISTS ix_offset ON entries(offset);
CREATE INDEX IF NOT EXISTS ix_dir ON entries(dir);
CREATE INDEX IF NOT EXISTS ix_sha ON entries(sha256);
"""


class IndexError_(ValueError):
    """The archive can't be indexed (too big, corrupt, unsafe)."""


@dataclass(slots=True, frozen=True)
class Hit:
    id: int
    path: str
    scope: int


@dataclass(slots=True)
class BuildStats:
    entries: int = 0
    files: int = 0
    dirs: int = 0
    total_bytes: int = 0
    unsafe: int = 0
    duplicates: int = 0
    symlinks: int = 0
    encrypted: int = 0
    unsupported_method: int = 0
    examples: list[str] | None = None


def _unsafe(name: str) -> bool:
    parts = name.split("/")
    return name.startswith("/") or any(p in ("..", "") for p in parts) or ":" in parts[0]


class FileIndex:
    def __init__(self, db_path: Path | str) -> None:
        self.path = Path(db_path)
        self.conn = sqlite3.connect(str(self.path), isolation_level=None, check_same_thread=False)
        self.conn.execute("PRAGMA cache_size = -65536")  # 64 MB page cache, whatever the size
        self.conn.execute("PRAGMA temp_store = FILE")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(_SCHEMA)

    def close(self) -> None:
        self.conn.close()

    # ---- build ----------------------------------------------------------------------------------
    @classmethod
    def build(
        cls, db_path: Path | str, zip_path: Path | str, *, max_total_bytes: int, max_entries: int
    ) -> tuple[FileIndex, BuildStats]:
        idx = cls(db_path)
        stats = BuildStats(examples=[])
        c = idx.conn
        c.execute("PRAGMA synchronous = OFF")
        c.execute("BEGIN")
        buf: list[tuple[Any, ...]] = []

        def flush() -> None:
            before = c.total_changes
            c.executemany(
                "INSERT OR IGNORE INTO entries (path, dir, name, ext, rev, path_fold, name_fold, rev_fold,"
                " size, csize, offset, method, flags, crc, role, note, matchable)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                buf,
            )
            stats.duplicates += len(buf) - (c.total_changes - before)
            buf.clear()

        for e in iter_entries(zip_path):
            stats.entries += 1
            if stats.entries > max_entries:
                raise IndexError_(f"archive has more than {max_entries:,} entries")
            if e.is_dir:
                stats.dirs += 1
                continue
            if _unsafe(e.name):
                stats.unsafe += 1
                if len(stats.examples or []) < 5:
                    (stats.examples or []).append(e.name)
                continue
            stats.files += 1
            stats.total_bytes += e.size
            if stats.total_bytes > max_total_bytes:
                raise IndexError_(
                    f"archive expands to more than {max_total_bytes / 1e9:.1f} GB (the configured limit)"
                )
            role, note = role_for(e.name), None
            if e.is_symlink:
                role, note = "ignored", "symlink"
                stats.symlinks += 1
            elif e.encrypted:
                role, note = "ignored", "encrypted"
                stats.encrypted += 1
            elif e.method not in SUPPORTED_METHODS:
                role, note = "ignored", f"compression method {e.method}"
                stats.unsupported_method += 1
            elif e.size > 50_000_000 and e.compressed_size and e.size / e.compressed_size > 250:
                raise IndexError_(f"suspicious compression ratio for {e.name}")
            buf.append(_row(e, role, note))
            if len(buf) >= BATCH:
                flush()
        if buf:
            flush()
        c.execute("COMMIT")
        c.executescript(_INDEXES)
        c.execute("ANALYZE")
        c.execute("PRAGMA synchronous = NORMAL")
        return idx, stats

    # ---- meta -----------------------------------------------------------------------------------
    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    # ---- lookups --------------------------------------------------------------------------------
    @staticmethod
    def _scope_sql(scopes: tuple[int, ...] | None) -> tuple[str, list[Any]]:
        if scopes is None:
            return "", []
        return f" AND scope IN ({','.join('?' * len(scopes))})", list(scopes)

    def exact(self, path: str, scopes: tuple[int, ...] | None, fold: bool = False) -> list[Hit]:
        col = "path_fold" if fold else "path"
        sql, args = self._scope_sql(scopes)
        rows = self.conn.execute(
            f"SELECT id, path, scope FROM entries WHERE {col} = ? AND matchable = 1{sql} LIMIT 11",
            [path.casefold() if fold else path, *args],
        ).fetchall()
        return [Hit(*r) for r in rows]

    def by_name(
        self, name: str, scopes: tuple[int, ...] | None, fold: bool = False, limit: int = 11
    ) -> list[Hit]:
        col = "name_fold" if fold else "name"
        sql, args = self._scope_sql(scopes)
        rows = self.conn.execute(
            f"SELECT id, path, scope FROM entries WHERE {col} = ? AND matchable = 1{sql} LIMIT ?",
            [name.casefold() if fold else name, *args, limit],
        ).fetchall()
        return [Hit(*r) for r in rows]

    def by_suffix(
        self, key: str, scopes: tuple[int, ...] | None, fold: bool = False, limit: int = 11
    ) -> list[Hit]:
        """Files whose path ends with the components in ``key`` (a ``suffix_key``)."""
        col = "rev_fold" if fold else "rev"
        key = key.casefold() if fold else key
        upper = key[:-1] + "0"  # key ends with '/', and '0' is the next code point
        sql, args = self._scope_sql(scopes)
        rows = self.conn.execute(
            f"SELECT id, path, scope FROM entries WHERE {col} >= ? AND {col} < ? AND matchable = 1{sql}"
            " LIMIT ?",
            [key, upper, *args, limit],
        ).fetchall()
        return [Hit(*r) for r in rows]

    def get(self, entry_id: int) -> dict[str, Any] | None:
        cur = self.conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,))
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row, strict=True)) if row else None

    def by_path(self, path: str) -> dict[str, Any] | None:
        cur = self.conn.execute("SELECT * FROM entries WHERE path = ?", (path,))
        row = cur.fetchone()
        return dict(zip([d[0] for d in cur.description], row, strict=True)) if row else None

    # ---- iteration / bulk updates ------------------------------------------------------------------
    def paths(self, role: str | None = None) -> Iterator[str]:
        sql = "SELECT path FROM entries" + (" WHERE role = ?" if role else "") + " ORDER BY path"
        for (p,) in self.conn.execute(sql, (role,) if role else ()):
            yield p

    def entries(
        self, where: str = "1=1", args: Iterable[Any] = (), order: str = "offset"
    ) -> Iterator[dict[str, Any]]:
        cur = self.conn.execute(f"SELECT * FROM entries WHERE {where} ORDER BY {order}", list(args))
        cols = [d[0] for d in cur.description]
        for row in cur:
            yield dict(zip(cols, row, strict=True))

    def zip_entry(self, row: dict[str, Any]) -> ZipEntry:
        return ZipEntry(
            name=row["path"],
            offset=row["offset"],
            compressed_size=row["csize"],
            size=row["size"],
            method=row["method"],
            flags=row["flags"],
            crc=row["crc"],
            external_attr=0,
        )

    def count(self, where: str = "1=1", args: Iterable[Any] = ()) -> int:
        return int(self.conn.execute(f"SELECT count(*) FROM entries WHERE {where}", list(args)).fetchone()[0])

    def assign_scopes(self, roots: list[tuple[str, int]], unassigned: int) -> None:
        """Every file goes to the deepest dataset root that contains it; others get ``unassigned``."""
        c = self.conn
        c.execute("BEGIN")
        c.execute("UPDATE entries SET scope = ?", (unassigned,))
        for root, scope in sorted(roots, key=lambda r: r[0].count("/") + (1 if r[0] else 0)):
            if root == "":
                c.execute("UPDATE entries SET scope = ?", (scope,))
            else:
                c.execute(
                    "UPDATE entries SET scope = ? WHERE substr(path, 1, ?) = ?",
                    (scope, len(root) + 1, root + "/"),
                )
        c.execute("COMMIT")

    def set_scope_for(self, paths: Iterable[str], scope: int) -> None:
        self.conn.execute("BEGIN")
        self.conn.executemany("UPDATE entries SET scope = ? WHERE path = ?", [(scope, p) for p in paths])
        self.conn.execute("COMMIT")

    def reset_ref_counts(self) -> None:
        self.conn.execute("UPDATE entries SET ref_count = 0")

    def add_ref_counts(self, counts: dict[int, int]) -> None:
        self.conn.execute("BEGIN")
        self.conn.executemany(
            "UPDATE entries SET ref_count = ref_count + ? WHERE id = ?", [(n, i) for i, n in counts.items()]
        )
        self.conn.execute("COMMIT")

    def set_hashes(self, rows: list[tuple[str, str, str, int]]) -> None:
        """(sha256, kind, mime, id) batches."""
        self.conn.execute("BEGIN")
        self.conn.executemany("UPDATE entries SET sha256 = ?, kind = ?, mime = ? WHERE id = ?", rows)
        self.conn.execute("COMMIT")

    def set_blobs(self, rows: list[tuple[str, str, str | None, str | None, int]]) -> None:
        self.conn.execute("BEGIN")
        self.conn.executemany(
            "INSERT OR REPLACE INTO blobs (sha256, asset_id, kind, mime, size) VALUES (?,?,?,?,?)", rows
        )
        self.conn.execute("COMMIT")

    def blob(self, sha: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT sha256, asset_id, kind, mime, size FROM blobs WHERE sha256 = ?", (sha,)
        ).fetchone()
        return dict(zip(("sha256", "asset_id", "kind", "mime", "size"), row, strict=True)) if row else None

    def folders(self, max_depth: int = 4, limit: int = 2000) -> list[dict[str, Any]]:
        """Per-folder counts (truncated at ``max_depth`` levels) for the structure view."""
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for d, role, n, size, refd in self.conn.execute(
            "SELECT dir, role, count(*), sum(size), sum(ref_count > 0) FROM entries GROUP BY dir, role"
        ):
            key_dir = "/".join(d.split("/")[:max_depth]) if d else ""
            slot = out.setdefault(
                (key_dir, role), {"dir": key_dir, "role": role, "files": 0, "bytes": 0, "referenced": 0}
            )
            slot["files"] += n
            slot["bytes"] += size or 0
            slot["referenced"] += refd or 0
        rows = sorted(out.values(), key=lambda r: (r["dir"], r["role"]))
        return rows[:limit]

    def listing(
        self,
        folder: str,
        *,
        q: str | None = None,
        role: str | None = None,
        referenced: bool | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, Any]:
        """One folder of the archive as uploaded: its files (paged) and its immediate sub-folders
        with recursive counts. With ``q``, files whose path contains it, in every folder."""
        where, args = ["role != 'ignored'"], []
        if q:
            where.append("instr(path_fold, ?) > 0")
            args.append(q.casefold())
        else:
            where.append("dir = ?")
            args.append(folder)
        if role:
            where.append("role = ?")
            args.append(role)
        if referenced is not None:
            where.append("ref_count > 0" if referenced else "ref_count = 0")
        sql = " AND ".join(where)
        total = self.conn.execute(f"SELECT count(*) FROM entries WHERE {sql}", args).fetchone()[0]
        items = list(self.entries(sql, args, order=f"path LIMIT {int(limit)} OFFSET {int(offset)}"))
        prefix = folder + "/" if folder else ""
        children: dict[str, list[int]] = {}
        totals = {"files": 0, "bytes": 0, "referenced": 0, "data": 0}
        for d, n, size, refd, data in self.conn.execute(
            "SELECT dir, count(*), coalesce(sum(size), 0), sum(ref_count > 0), sum(role = 'data') "
            "FROM entries WHERE role != 'ignored' GROUP BY dir"
        ):
            totals["files"] += n
            totals["bytes"] += size
            totals["referenced"] += refd
            totals["data"] += data
            if q or d == folder or not d.startswith(prefix):
                continue
            child = prefix + d[len(prefix) :].split("/", 1)[0]
            acc = children.setdefault(child, [0, 0, 0, 0])
            acc[0] += n
            acc[1] += size
            acc[2] += refd
            acc[3] += data
        folders = [
            {
                "dir": k,
                "name": k.rsplit("/", 1)[-1],
                "files": v[0],
                "bytes": v[1],
                "referenced": v[2],
                "data": v[3],
            }
            for k, v in sorted(children.items())
        ]
        return {"items": items, "total": total, "folders": folders, "totals": totals}

    def snapshot(self, target: Path) -> None:
        """Consistent copy of the database (for checkpoints and re-checks)."""
        target.unlink(missing_ok=True)
        dest = sqlite3.connect(str(target))
        with dest:
            self.conn.backup(dest)
        dest.close()


def _row(e: ZipEntry, role: str, note: str | None) -> tuple[Any, ...]:
    name = basename(e.name)
    rk = rev_key(e.name)
    return (
        e.name,
        dirname(e.name),
        name,
        ext_of(name),
        rk,
        e.name.casefold(),
        name.casefold(),
        rk.casefold(),
        e.size,
        e.compressed_size,
        e.offset,
        e.method,
        e.flags,
        e.crc,
        role,
        note,
        1 if role in MATCHABLE_ROLES else 0,
    )
