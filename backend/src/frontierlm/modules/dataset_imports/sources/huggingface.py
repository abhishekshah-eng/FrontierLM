"""Hugging Face Hub datasets via the public REST APIs (no `datasets` library needed).

Previews use the datasets-server first-rows API; full imports stream the Parquet conversion
(refs/convert/parquet). The repository commit SHA is recorded as the source revision.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from frontierlm.core.config import get_settings
from frontierlm.modules.dataset_imports.formats import DataFile
from frontierlm.modules.dataset_imports.sources.base import Materialized, SourceError, sha256_file

DATASETS_SERVER = "https://datasets-server.huggingface.co"


def _headers() -> dict[str, str]:
    token = get_settings().huggingface_token
    h = {"User-Agent": "frontierlm-importer"}
    if token:
        h["Authorization"] = f"Bearer {token.get_secret_value()}"
    return h


async def _get(client: httpx.AsyncClient, url: str, **params: Any) -> Any:
    try:
        res = await client.get(url, params=params, headers=_headers())
    except httpx.HTTPError as exc:
        raise SourceError(f"Hugging Face unreachable: {exc}", retryable=True, code="network_error") from exc
    if res.status_code in (401, 403):
        raise SourceError(
            "dataset is gated or private — set HF_TOKEN and accept its terms on huggingface.co",
            code="hf_auth",
        )
    if res.status_code == 404:
        raise SourceError("dataset, config or split not found on Hugging Face", code="hf_not_found")
    if res.status_code == 429 or res.status_code >= 500:
        raise SourceError(f"Hugging Face returned {res.status_code}", retryable=True, code="hf_unavailable")
    if res.status_code >= 400:
        detail = res.json().get("error") if "json" in res.headers.get("content-type", "") else res.text[:200]
        raise SourceError(f"Hugging Face: {detail}", code="hf_error")
    return res.json()


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(60, connect=15), follow_redirects=True)


async def search(query: str, limit: int = 20) -> list[dict[str, Any]]:
    hub = get_settings().huggingface_endpoint
    async with _client() as client:
        items = await _get(
            client, f"{hub}/api/datasets", search=query, limit=limit, sort="downloads", direction=-1
        )
    return [
        {
            "repo": d["id"],
            "downloads": d.get("downloads", 0),
            "likes": d.get("likes", 0),
            "gated": bool(d.get("gated")),
            "tags": [t for t in d.get("tags", []) if not t.startswith(("region:", "arxiv:"))][:8],
            "last_modified": d.get("lastModified"),
        }
        for d in items
    ]


async def describe(repo: str) -> dict[str, Any]:
    """Configs, splits, row counts, license and the current commit SHA."""
    hub = get_settings().huggingface_endpoint
    async with _client() as client:
        info = await _get(client, f"{hub}/api/datasets/{repo}")
        splits = await _get(client, f"{DATASETS_SERVER}/splits", dataset=repo)
        try:
            size = await _get(client, f"{DATASETS_SERVER}/size", dataset=repo)
        except SourceError:
            size = {}
    rows: dict[tuple[str, str], int] = {
        (s["config"], s["split"]): s.get("num_rows", 0)
        for s in (size.get("size", {}) or {}).get("splits", [])
    }
    configs: dict[str, list[dict[str, Any]]] = {}
    for s in splits.get("splits", []):
        configs.setdefault(s["config"], []).append(
            {"split": s["split"], "num_rows": rows.get((s["config"], s["split"]))}
        )
    card = info.get("cardData") or {}
    return {
        "repo": repo,
        "sha": info.get("sha"),
        "gated": bool(info.get("gated")),
        "license": card.get("license"),
        "description": (card.get("pretty_name") or "") or repo,
        "downloads": info.get("downloads"),
        "configs": [{"name": c, "splits": v} for c, v in configs.items()],
    }


async def first_rows(repo: str, config: str, split: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    async with _client() as client:
        data = await _get(client, f"{DATASETS_SERVER}/first-rows", dataset=repo, config=config, split=split)
    rows = [r["row"] for r in data.get("rows", [])]
    return rows, data.get("features", [])


async def materialize_hf(source: dict[str, Any], workdir: Path) -> Materialized:
    repo, config = source["repo"], source["config"]
    wanted = set(source.get("splits") or [])
    async with _client() as client:
        listing = await _get(client, f"{DATASETS_SERVER}/parquet", dataset=repo, config=config)
        files = [f for f in listing.get("parquet_files", []) if not wanted or f["split"] in wanted]
        if not files:
            raise SourceError("no Parquet files available for this config/split", code="hf_no_parquet")
        data: list[DataFile] = []
        meta: list[dict[str, Any]] = []
        for f in files:
            target = workdir / "raw" / f["split"] / f["filename"]
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                async with client.stream("GET", f["url"], headers=_headers()) as res:
                    if res.status_code >= 400:
                        raise SourceError(
                            f"download of {f['filename']} failed ({res.status_code})",
                            retryable=res.status_code >= 500 or res.status_code == 429,
                        )
                    with target.open("wb") as fh:
                        async for chunk in res.aiter_bytes(1 << 20):
                            fh.write(chunk)
            except httpx.HTTPError as exc:
                raise SourceError(f"download failed: {exc}", retryable=True, code="network_error") from exc
            data.append(
                DataFile(
                    path=target,
                    name=f"{f['split']}/{f['filename']}",
                    format="parquet",
                    size=target.stat().st_size,
                    split_hint=f["split"],
                )
            )
            meta.append(
                {
                    "name": f"{f['split']}/{f['filename']}",
                    "size": f.get("size"),
                    "sha256": sha256_file(target),
                    "url": f["url"],
                }
            )
    return Materialized(data_files=data, revision=source.get("revision"), files_meta=meta)
