"""Hugging Face models: look up a repo at a revision, choose the files vLLM needs, search."""

from __future__ import annotations

import re
from fnmatch import fnmatch
from typing import Any
from urllib.parse import quote

import httpx

from frontierlm.core.errors import ValidationError
from frontierlm.modules.gpu.config import ModelsSettings

USER_AGENT = "FrontierLM-benchmark-sync/1.0"
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*$")
_REVISION = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/]{0,99}$")
_FILE = re.compile(r"^[A-Za-z0-9_.\-/ +=@,]+$")
_SAFETENSORS = "*.safetensors"


def validate_repo(repo_id: str) -> str:
    repo_id = repo_id.strip().strip("/")
    if repo_id.startswith(("https://", "http://")):
        repo_id = "/".join(repo_id.split("/")[3:5])
    if not _REPO.match(repo_id) or ".." in repo_id:
        raise ValidationError("enter a repo like Qwen/Qwen2.5-7B-Instruct")
    return repo_id


def validate_revision(revision: str) -> str:
    revision = revision.strip() or "main"
    if not _REVISION.match(revision) or ".." in revision:
        raise ValidationError("a revision is a branch, tag or commit")
    return revision


def _matches(name: str, patterns: list[str]) -> bool:
    base = name.rsplit("/", 1)[-1]
    return any(fnmatch(name, p) or fnmatch(base, p) for p in patterns)


def select_files(
    siblings: list[dict[str, Any]], ms: ModelsSettings
) -> tuple[list[dict[str, Any]], str, list[str]]:
    """Files to download, the weight format, and warnings."""
    files = []
    for s in siblings:
        name = s.get("rfilename", "")
        if not name or not _FILE.match(name) or ".." in name.split("/") or name.startswith("/"):
            continue
        if _matches(name, ms.exclude) or not (
            _matches(name, ms.include) or _matches(name, ms.weight_patterns)
        ):
            continue
        lfs = s.get("lfs") or {}
        files.append(
            {"name": name, "size": s.get("size") or lfs.get("size") or 0, "sha256": lfs.get("sha256")}
        )
    weights = [f for f in files if _matches(f["name"], ms.weight_patterns)]
    if ms.prefer_safetensors and any(_matches(f["name"], [_SAFETENSORS]) for f in weights):
        drop = {f["name"] for f in weights if not _matches(f["name"], [_SAFETENSORS])}
        files = [f for f in files if f["name"] not in drop]
        weights = [f for f in weights if f["name"] not in drop]
    fmt = (
        "safetensors"
        if any(_matches(f["name"], [_SAFETENSORS]) for f in weights)
        else weights[0]["name"].rsplit(".", 1)[-1]
        if weights
        else "none"
    )
    warnings = []
    if not weights:
        excluded = [
            s.get("rfilename", "") for s in siblings if _matches(s.get("rfilename", ""), ms.weight_patterns)
        ]
        warnings.append(
            "No weights vLLM can load here"
            + (
                f" (only {', '.join(sorted({n.rsplit('.', 1)[-1] for n in excluded}))} files)"
                if excluded
                else ""
            )
            + ": pick a repo with safetensors weights."
        )
    if not any(f["name"] == "config.json" for f in files):
        warnings.append("No config.json: vLLM needs it to load the model.")
    return files, fmt, warnings


def _headers(token: str | None) -> dict[str, str]:
    h = {"User-Agent": USER_AGENT}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


async def lookup(
    client: httpx.AsyncClient, ms: ModelsSettings, repo_id: str, revision: str, token: str | None
) -> dict[str, Any]:
    repo_id, revision = validate_repo(repo_id), validate_revision(revision)
    hub = ms.huggingface_endpoint.rstrip("/")
    r = await client.get(
        f"{hub}/api/models/{repo_id}/revision/{quote(revision, safe='')}",
        params={"blobs": "true"},
        headers=_headers(token),
    )
    if r.status_code in (401, 403):
        raise ValidationError(
            f"{repo_id} is private or needs access: add a Hugging Face token that can read it"
        )
    if r.status_code == 404:
        raise ValidationError(f"{repo_id} at {revision} wasn't found on Hugging Face")
    r.raise_for_status()
    data = r.json()
    sha = data.get("sha") or revision
    files, fmt, warnings = select_files(data.get("siblings") or [], ms)

    config, access = None, True
    c = await client.get(
        f"{hub}/{repo_id}/resolve/{sha}/config.json", headers=_headers(token), follow_redirects=True
    )
    if c.status_code in (401, 403):
        access = False
        warnings.insert(
            0, "This model is gated: accept its terms on Hugging Face and add a token with access."
        )
    elif c.is_success:
        try:
            config = c.json()
        except ValueError:
            config = None
    card = data.get("cardData") or {}
    return {
        "repo_id": repo_id,
        "revision": revision,
        "sha": sha,
        "gated": data.get("gated") or False,
        "access": access,
        "private": bool(data.get("private")),
        "license": card.get("license")
        or next((t[8:] for t in data.get("tags", []) if t.startswith("license:")), None),
        "pipeline_tag": data.get("pipeline_tag"),
        "architectures": (config or {}).get("architectures")
        or (data.get("config") or {}).get("architectures")
        or [],
        "parameters": (data.get("safetensors") or {}).get("total"),
        "files": files,
        "total_bytes": sum(f["size"] for f in files),
        "weight_format": fmt,
        "warnings": warnings,
        "config": config,
        "last_modified": data.get("lastModified"),
    }


async def search(
    client: httpx.AsyncClient, ms: ModelsSettings, query: str, token: str | None
) -> list[dict[str, Any]]:
    query = query.strip()
    if len(query) < 2:
        return []
    r = await client.get(
        f"{ms.huggingface_endpoint.rstrip('/')}/api/models",
        params={"search": query, "sort": "downloads", "limit": ms.search_limit},
        headers=_headers(token),
    )
    r.raise_for_status()
    return [
        {"repo_id": m["id"], "downloads": m.get("downloads"), "pipeline_tag": m.get("pipeline_tag")}
        for m in r.json()
        if isinstance(m, dict) and m.get("id")
    ]


async def whoami(client: httpx.AsyncClient, ms: ModelsSettings, token: str) -> str:
    r = await client.get(f"{ms.huggingface_endpoint.rstrip('/')}/api/whoami-v2", headers=_headers(token))
    if r.status_code in (401, 403):
        raise ValidationError("Hugging Face didn't accept that token")
    r.raise_for_status()
    return str(r.json().get("name") or "")
