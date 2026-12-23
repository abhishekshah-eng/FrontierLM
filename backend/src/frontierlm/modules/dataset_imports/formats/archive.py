"""Safe ZIP extraction: no path traversal, no symlinks, bounded size (zip-bomb protection)."""

from __future__ import annotations

import stat
import zipfile
from pathlib import Path, PurePosixPath

from frontierlm.modules.dataset_imports.formats.base import FormatError

MAX_MEMBERS = 200_000
MAX_RATIO = 250  # uncompressed / compressed, for members over 50 MB


def _safe_name(name: str) -> PurePosixPath | None:
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or any(part in ("..", "") for part in p.parts):
        return None
    if p.parts and (p.parts[0] == "__MACOSX" or any(part.startswith(".") for part in p.parts)):
        return None
    return p


def extract_zip(path: Path, dest: Path, max_total_bytes: int) -> list[Path]:
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise FormatError(f"{path.name} is not a valid ZIP archive") from exc
    with zf:
        members = [m for m in zf.infolist() if not m.is_dir()]
        if len(members) > MAX_MEMBERS:
            raise FormatError(f"archive has {len(members):,} files (limit {MAX_MEMBERS:,})")
        total = sum(m.file_size for m in members)
        if total > max_total_bytes:
            raise FormatError(
                f"archive expands to {total / 1e9:.1f} GB (limit {max_total_bytes / 1e9:.1f} GB)"
            )
        out: list[Path] = []
        root = dest.resolve()
        for m in members:
            rel = _safe_name(m.filename)
            if rel is None:
                continue
            if stat.S_ISLNK(m.external_attr >> 16):
                continue
            if m.file_size > 50_000_000 and m.compress_size and m.file_size / m.compress_size > MAX_RATIO:
                raise FormatError(f"suspicious compression ratio for {m.filename}")
            target = (root / rel).resolve()
            if not str(target).startswith(str(root)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(m) as src, target.open("wb") as dst:
                written = 0
                while chunk := src.read(1 << 20):
                    written += len(chunk)
                    if written > m.file_size + 1024:  # header lied about the size
                        raise FormatError(f"{m.filename} is larger than declared")
                    dst.write(chunk)
            out.append(target)
        return out
