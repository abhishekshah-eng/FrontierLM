"""Published vLLM versions: Docker Hub tags and PyPI releases."""

from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import quote

import httpx

from frontierlm.modules.gpu.config import AcceleratorInstall, VersionSources
from frontierlm.modules.gpu.parsers import version_tuple

USER_AGENT = "FrontierLM-benchmark-sync/1.0"
_RELEASE = re.compile(r"^\d+(\.\d+)+(\.post\d+)?$")
_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


class NotListed(Exception):
    """The image's registry has no version list we can read; the user types a tag."""


def on_docker_hub(image: str) -> bool:
    first = image.split("/", 1)[0]
    return "/" not in image or not ("." in first or ":" in first or first == "localhost")


def hub_repository(image: str) -> str:
    return image if "/" in image else f"library/{image}"


def _sort(versions: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    versions.sort(key=lambda v: version_tuple(v["version"]), reverse=True)
    return versions[:limit]


async def docker_versions(
    client: httpx.AsyncClient, src: VersionSources, inst: AcceleratorInstall
) -> list[dict[str, Any]]:
    image = inst.docker_image
    if not image or not inst.tag_pattern or not on_docker_hub(image):
        raise NotListed(image or "no image")
    pattern = re.compile(inst.tag_pattern)
    url: str | None = src.dockerhub_tags_url.format(
        repository=quote(hub_repository(image), safe="/"), name=quote(inst.tag_filter)
    )
    found: dict[str, dict[str, Any]] = {}
    for _ in range(5):
        if not url:
            break
        r = await client.get(url, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        data = r.json()
        for t in data.get("results", []):
            m = pattern.match(t.get("name", ""))
            if m and m.group("version") not in found:  # results are newest first
                found[m.group("version")] = {
                    "version": m.group("version"),
                    "tag": t["name"],
                    "published": t.get("last_updated"),
                }
        if len(found) >= src.max_versions:
            break
        url = data.get("next")
    return _sort(list(found.values()), src.max_versions)


async def pypi_versions(client: httpx.AsyncClient, src: VersionSources, package: str) -> list[dict[str, Any]]:
    r = await client.get(src.pypi_url.format(package=quote(package)), headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    versions = []
    for version, files in r.json().get("releases", {}).items():
        if not _RELEASE.match(version) or not files or all(f.get("yanked") for f in files):
            continue
        versions.append(
            {"version": version, "tag": version, "published": files[0].get("upload_time_iso_8601")}
        )
    return _sort(versions, src.max_versions)


async def cached(key: str, ttl: float, fetch: Any) -> list[dict[str, Any]]:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = await fetch()
    _cache[key] = (time.monotonic(), value)
    return value
