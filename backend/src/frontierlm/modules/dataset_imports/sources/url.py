"""Import from a public URL, with SSRF protection (no private / loopback / link-local targets)."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlparse

import httpx

from frontierlm.modules.dataset_imports.sources.base import Materialized, SourceError, sha256_file


async def assert_public_url(url: str, allow_private: bool = False) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise SourceError("URL must start with http:// or https://", code="invalid_url")
    if allow_private:
        return
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo, parsed.hostname, parsed.port or 443, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror as exc:
        raise SourceError(f"cannot resolve {parsed.hostname}", retryable=True, code="dns_error") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise SourceError("URL points to a private or internal address", code="blocked_url")


def _filename(url: str, response: httpx.Response) -> str:
    cd = response.headers.get("content-disposition", "")
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', cd)
    name = unquote(m.group(1)) if m else unquote(PurePosixPath(urlparse(url).path).name)
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "download"


async def materialize_url(
    url: str, workdir: Path, max_bytes: int, max_archive_bytes: int, allow_private: bool = False
) -> Materialized:
    current = url
    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=15), follow_redirects=False) as client:
        for _ in range(6):
            await assert_public_url(current, allow_private)
            try:
                async with client.stream(
                    "GET", current, headers={"User-Agent": "frontierlm-importer"}
                ) as res:
                    if res.is_redirect:
                        current = urljoin(current, res.headers["location"])
                        continue
                    if res.status_code >= 500 or res.status_code == 429:
                        raise SourceError(
                            f"server returned {res.status_code}", retryable=True, code="http_error"
                        )
                    if res.status_code >= 400:
                        raise SourceError(f"server returned {res.status_code}", code="http_error")
                    declared = int(res.headers.get("content-length") or 0)
                    if declared > max_bytes:
                        raise SourceError(
                            f"file is {declared / 1e9:.1f} GB (limit {max_bytes / 1e9:.1f} GB)",
                            code="too_large",
                        )
                    name = _filename(current, res)
                    target = workdir / "raw" / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    written = 0
                    with target.open("wb") as fh:
                        async for chunk in res.aiter_bytes(1 << 20):
                            written += len(chunk)
                            if written > max_bytes:
                                raise SourceError(
                                    f"download exceeds {max_bytes / 1e9:.1f} GB", code="too_large"
                                )
                            fh.write(chunk)
                    etag = res.headers.get("etag", "").strip('"')
                    break
            except httpx.HTTPError as exc:
                raise SourceError(f"download failed: {exc}", retryable=True, code="network_error") from exc
        else:
            raise SourceError("too many redirects", code="http_error")
    digest = sha256_file(target)
    meta = [{"name": name, "size": written, "sha256": digest, "url": url, "etag": etag or None}]
    return Materialized.from_local(
        [(target, name)], workdir, max_archive_bytes, revision=f"sha256:{digest}", files_meta=meta
    )
