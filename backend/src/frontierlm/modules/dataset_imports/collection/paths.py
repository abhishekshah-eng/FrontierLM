"""Path helpers for archive members and the references that point at them.

Archive paths are stored exactly as they appear in the ZIP (POSIX separators). References found in
records are normalized before matching; the original string is always kept separately.
"""

from __future__ import annotations

import posixpath
import re
import unicodedata
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", ".gitkeep", ".gitattributes"}
JUNK_DIRS = {"__MACOSX", ".git", ".svn", ".ipynb_checkpoints", "__pycache__"}
JSONL_SUFFIXES = (".jsonl", ".ndjson", ".jsonl.gz", ".ndjson.gz")
METADATA_SUFFIXES = (".json", ".yaml", ".yml", ".md", ".txt", ".toml", ".cfg", ".ini")
OTHER_DATA_SUFFIXES = (".csv", ".tsv", ".parquet", ".xlsx", ".csv.gz", ".tsv.gz", ".json.gz")

# Extensions that name the same kind of file; a reference "x.jpeg" never matches "x.png".
_EXT_FAMILY = {"jpeg": "jpg", "jpe": "jpg", "tiff": "tif", "htm": "html", "yml": "yaml", "mpeg": "mpg"}
_DRIVE = re.compile(r"^[A-Za-z]:/")


def is_junk(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    return name in JUNK_NAMES or name.startswith("._") or any(p in JUNK_DIRS for p in parts[:-1])


def role_for(path: str) -> str:
    """data | metadata | data_unsupported | asset | ignored (from the file name only)."""
    if is_junk(path):
        return "ignored"
    lower = path.lower()
    if lower.endswith(JSONL_SUFFIXES):
        return "data"
    if lower.endswith(OTHER_DATA_SUFFIXES):
        return "data_unsupported"
    if lower.endswith(METADATA_SUFFIXES):
        return "metadata"
    return "asset"


def dirname(path: str) -> str:
    return path.rsplit("/", 1)[0] if "/" in path else ""


def basename(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def ext_of(name: str) -> str:
    """Extension family without the dot ('' when there is none)."""
    suffix = PurePosixPath(name.lower()).suffix.lstrip(".")
    return _EXT_FAMILY.get(suffix, suffix)


def rev_key(path: str) -> str:
    """Reversed components with a trailing slash: 'a/b/c.jpg' → 'c.jpg/b/a/'.

    A k-component suffix of a path is then a string prefix of its key, so suffix lookups become
    B-tree range scans, and the trailing slash keeps matches on component boundaries.
    """
    return "/".join(reversed(path.split("/"))) + "/"


def suffix_key(components: list[str]) -> str:
    return "/".join(reversed(components)) + "/"


def under(path: str, root: str) -> bool:
    return root == "" or path == root or path.startswith(root + "/")


def relative_to(path: str, root: str) -> str:
    return path if root == "" else path[len(root) + 1 :]


def common_dir(paths: list[str]) -> str:
    """Deepest folder containing every path ('' = archive root)."""
    if not paths:
        return ""
    split = [p.split("/") for p in paths]
    out: list[str] = []
    for parts in zip(*split, strict=False):
        if all(x == parts[0] for x in parts):
            out.append(parts[0])
        else:
            break
    return "/".join(out)


def _split_name(text: str) -> str:
    name = re.sub(r"[^a-z0-9_.\-]+", "_", text.lower()).strip("_.-")
    return name[:50] or "data"


def split_label(file_path: str) -> str:
    """Split from a data file's name: its name without the extension, lower-cased.

    'manifests/train_sample.jsonl' → 'train_sample'; 'train-00001-of-00004.jsonl' stays
    'train-00001-of-00004'. No names are special; users relabel in the structure step.
    """
    name = basename(file_path)
    for suffix in sorted(JSONL_SUFFIXES, key=len, reverse=True):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)]
            break
    return _split_name(name)


def unique_splits(paths: list[str], root: str = "") -> dict[str, str]:
    """Split per data file: the file name, or, when several files share a name, the file's path
    relative to ``root`` ('a/train.jsonl' → 'a.train') so every file stays its own split."""
    by_name: dict[str, list[str]] = {}
    for p in paths:
        by_name.setdefault(split_label(p), []).append(p)
    out: dict[str, str] = {}
    for name, group in by_name.items():
        for p in group:
            if len(group) == 1:
                out[p] = name
                continue
            rel_dir = dirname(relative_to(p, root) if under(p, root) else p)
            out[p] = _split_name(f"{rel_dir.replace('/', '.')}.{name}" if rel_dir else name)
    # the path-based names can still collide after cleaning (or truncation): number them
    seen: dict[str, int] = {}
    for p in sorted(out):
        s = out[p]
        if s in seen:
            seen[s] += 1
            out[p] = f"{s[:45]}-{seen[s]}"
        else:
            seen[s] = 1
    return out


@dataclass(slots=True, frozen=True)
class NormRef:
    """A reference after normalization. ``path`` is None for inline data or empty strings."""

    raw: str
    path: str | None
    absolute: bool  # started with '/' or a drive letter: never joined to the record's folder
    url: bool  # came from an http(s) URL; only its path part is matched
    inline: bool = False  # data: URI


def normalize_ref(raw: str) -> NormRef:
    """Separators, file:// and drive letters, percent-decoding (once), query/fragment for URLs,
    Unicode NFC, '//' and './' collapsing, and lexical '..' resolution."""
    value = raw.strip()
    if not value:
        return NormRef(raw, None, False, False)
    lower = value[:12].lower()
    if lower.startswith("data:"):
        return NormRef(raw, None, False, False, inline=True)
    url = False
    if lower.startswith(("http://", "https://")):
        parts = urlsplit(value)
        value, url = parts.path, True
    elif lower.startswith("file://"):
        value = urlsplit(value).path
    value = value.replace("\\", "/")
    if "%" in value:
        value = unquote(value)
    value = unicodedata.normalize("NFC", value)
    absolute = value.startswith("/") or bool(_DRIVE.match(value))
    if _DRIVE.match(value):
        value = value[2:]
    value = posixpath.normpath(value) if value not in ("", ".") else ""
    value = value.lstrip("/")
    if value in ("", "."):
        return NormRef(raw, None, absolute, url)
    return NormRef(raw, value, absolute, url)


def join_rel(base_dir: str, rel: str) -> str | None:
    """Lexically join a relative reference to a folder; None if it climbs above the archive root."""
    joined = posixpath.normpath(f"{base_dir}/{rel}" if base_dir else rel)
    if joined.startswith("../") or joined == "..":
        return None
    return joined.lstrip("/")
