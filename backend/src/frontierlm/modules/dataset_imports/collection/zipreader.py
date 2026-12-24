"""Streaming ZIP access: iterate the central directory and read members by offset.

Python's ``zipfile`` loads every entry into memory up front (~0.5 GB at a million files). Here the
central directory is parsed incrementally, so listing costs O(1) memory per entry beyond the batch
the caller keeps, and members are decompressed straight from their offsets — nothing is extracted.
Supports ZIP64, data descriptors, prepended data (self-extracting archives), stored/deflate/bzip2.
"""

from __future__ import annotations

import bz2
import io
import stat
import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

EOCD_SIG = 0x06054B50
EOCD64_SIG = 0x06064B50
EOCD64_LOC_SIG = 0x07064B50
CDH_SIG = 0x02014B50
LFH_SIG = 0x04034B50
STORED, DEFLATED, BZIP2 = 0, 8, 12
SUPPORTED_METHODS = {STORED: "stored", DEFLATED: "deflate", BZIP2: "bzip2"}
CHUNK = 1 << 20


class ZipFormatError(ValueError):
    pass


@dataclass(slots=True)
class ZipEntry:
    name: str  # decoded, '/'-separated, exactly as stored (validated separately)
    offset: int  # local header offset (already corrected for prepended data)
    compressed_size: int
    size: int
    method: int
    flags: int
    crc: int
    external_attr: int

    @property
    def is_dir(self) -> bool:
        return self.name.endswith("/")

    @property
    def is_symlink(self) -> bool:
        return stat.S_ISLNK(self.external_attr >> 16)

    @property
    def encrypted(self) -> bool:
        return bool(self.flags & 0x1)


def _decode_name(raw: bytes, flags: int) -> str:
    if flags & 0x800:
        return raw.decode("utf-8", errors="replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp437")


def _find_eocd(fh: BinaryIO, file_size: int) -> tuple[int, bytes]:
    tail = min(file_size, 22 + 65535)
    fh.seek(file_size - tail)
    data = fh.read(tail)
    pos = data.rfind(struct.pack("<I", EOCD_SIG))
    while pos >= 0:
        if pos + 22 <= len(data):
            comment_len = struct.unpack_from("<H", data, pos + 20)[0]
            if pos + 22 + comment_len <= len(data):
                return file_size - tail + pos, data[pos : pos + 22]
        pos = data.rfind(struct.pack("<I", EOCD_SIG), 0, pos)
    raise ZipFormatError("not a ZIP archive (no end-of-central-directory record)")


def _directory_location(fh: BinaryIO) -> tuple[int, int, int, int]:
    """(central directory start, its size, number of entries, prepended bytes)."""
    fh.seek(0, io.SEEK_END)
    file_size = fh.tell()
    eocd_pos, eocd = _find_eocd(fh, file_size)
    _, _, _, _, total, cd_size, cd_offset, _ = struct.unpack("<IHHHHIIH", eocd)
    if eocd_pos >= 20:
        fh.seek(eocd_pos - 20)
        loc = fh.read(20)
        sig, _, eocd64_offset, _ = struct.unpack("<IIQI", loc)
        if sig == EOCD64_LOC_SIG:
            fh.seek(eocd64_offset)
            rec = fh.read(56)
            if len(rec) == 56 and struct.unpack_from("<I", rec)[0] == EOCD64_SIG:
                (_, _, _, _, _, _, _, total, cd_size, cd_offset) = struct.unpack("<IQHHIIQQQQ", rec)
                end_of_cd = eocd64_offset
            else:
                raise ZipFormatError("corrupt ZIP64 end-of-central-directory record")
        else:
            end_of_cd = eocd_pos
    else:
        end_of_cd = eocd_pos
    prepended = end_of_cd - cd_size - cd_offset  # > 0 for self-extracting archives
    if prepended < 0:
        raise ZipFormatError("corrupt ZIP: central directory offset is past its end")
    return cd_offset + prepended, cd_size, total, prepended


def _zip64_extra(extra: bytes, usize: int, csize: int, offset: int) -> tuple[int, int, int]:
    i = 0
    while i + 4 <= len(extra):
        hid, hlen = struct.unpack_from("<HH", extra, i)
        if hid == 0x0001:
            body = extra[i + 4 : i + 4 + hlen]
            j = 0
            if usize == 0xFFFFFFFF and j + 8 <= len(body):
                usize = struct.unpack_from("<Q", body, j)[0]
                j += 8
            if csize == 0xFFFFFFFF and j + 8 <= len(body):
                csize = struct.unpack_from("<Q", body, j)[0]
                j += 8
            if offset == 0xFFFFFFFF and j + 8 <= len(body):
                offset = struct.unpack_from("<Q", body, j)[0]
            break
        i += 4 + hlen
    return usize, csize, offset


def iter_entries(path: Path | str) -> Iterator[ZipEntry]:
    """Every central-directory entry, in directory order, streamed."""
    with open(path, "rb") as raw:
        cd_start, cd_size, total, prepended = _directory_location(raw)
        raw.seek(cd_start)
        fh = io.BufferedReader(raw, buffer_size=CHUNK)  # type: ignore[arg-type]
        read = 0
        count = 0
        while read < cd_size:
            head = fh.read(46)
            if len(head) < 46 or struct.unpack_from("<I", head)[0] != CDH_SIG:
                if count == total:
                    break
                raise ZipFormatError(f"corrupt central directory at entry {count}")
            (_, _, _, flags, method, _, _, crc, csize, usize, nlen, elen, clen, _, _, ext_attr, offset) = (
                struct.unpack("<IHHHHHHIIIHHHHHII", head)
            )
            name_b = fh.read(nlen)
            extra = fh.read(elen)
            fh.read(clen)
            read += 46 + nlen + elen + clen
            usize, csize, offset = _zip64_extra(extra, usize, csize, offset)
            count += 1
            yield ZipEntry(
                name=_decode_name(name_b, flags).replace("\\", "/"),
                offset=offset + prepended,
                compressed_size=csize,
                size=usize,
                method=method,
                flags=flags,
                crc=crc,
                external_attr=ext_attr,
            )


def _data_start(fh: BinaryIO, entry: ZipEntry) -> int:
    fh.seek(entry.offset)
    head = fh.read(30)
    if len(head) < 30 or struct.unpack_from("<I", head)[0] != LFH_SIG:
        raise ZipFormatError(f"{entry.name}: bad local header")
    nlen, elen = struct.unpack_from("<HH", head, 26)
    return entry.offset + 30 + nlen + elen


def iter_member(
    fh: BinaryIO, entry: ZipEntry, chunk: int = CHUNK, limit: int | None = None
) -> Iterator[bytes]:
    """Decompressed bytes of one member, in chunks, with a size guard and CRC-32 check.

    ``limit`` stops early (e.g. to sniff the first bytes) and skips the CRC check.
    """
    if entry.encrypted:
        raise ZipFormatError(f"{entry.name} is encrypted")
    if entry.method not in SUPPORTED_METHODS:
        raise ZipFormatError(f"{entry.name}: unsupported compression method {entry.method}")
    fh.seek(_data_start(fh, entry))
    remaining = entry.compressed_size
    produced = 0
    crc = 0
    dec: Any
    if entry.method == STORED:
        dec = None
    elif entry.method == DEFLATED:
        dec = zlib.decompressobj(-15)
    else:
        dec = bz2.BZ2Decompressor()
    while remaining > 0:
        data = fh.read(min(chunk, remaining))
        if not data:
            raise ZipFormatError(f"{entry.name}: archive is truncated")
        remaining -= len(data)
        out = data if dec is None else dec.decompress(data)
        if not out:
            continue
        produced += len(out)
        if produced > entry.size:  # the directory lied — zip-bomb guard
            raise ZipFormatError(f"{entry.name} is larger than declared")
        if limit is not None and produced >= limit:
            yield out[: len(out) - (produced - limit)]
            return
        crc = zlib.crc32(out, crc)
        yield out
    if entry.method == DEFLATED and dec is not None:
        tail = dec.flush()
        if tail:
            produced += len(tail)
            if produced > entry.size:
                raise ZipFormatError(f"{entry.name} is larger than declared")
            crc = zlib.crc32(tail, crc)
            yield tail
    if limit is None and (produced != entry.size or crc != entry.crc):
        raise ZipFormatError(f"{entry.name}: corrupt data (size or CRC mismatch)")


def read_head(fh: BinaryIO, entry: ZipEntry, n: int = 64) -> bytes:
    return b"".join(iter_member(fh, entry, chunk=max(n, 4096), limit=n))


def extract_to(fh: BinaryIO, entry: ZipEntry, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as out:
        for part in iter_member(fh, entry):
            out.write(part)


def decompress_bytes(data: bytes, entry: ZipEntry, max_bytes: int) -> bytes:
    """Decompress one member's raw bytes (fetched by range read), with size and CRC checks."""
    if entry.encrypted or entry.method not in SUPPORTED_METHODS:
        raise ZipFormatError(f"{entry.name}: can't be read")
    if entry.size > max_bytes:
        raise ZipFormatError(f"{entry.name} is too large to preview")
    if entry.method == STORED:
        out = data
    elif entry.method == DEFLATED:
        d = zlib.decompressobj(-15)
        out = d.decompress(data, max_bytes + 1) + d.flush()
    else:
        out = bz2.BZ2Decompressor().decompress(data, max_bytes + 1)
    if len(out) != entry.size or zlib.crc32(out) != entry.crc:
        raise ZipFormatError(f"{entry.name}: corrupt data")
    return out
