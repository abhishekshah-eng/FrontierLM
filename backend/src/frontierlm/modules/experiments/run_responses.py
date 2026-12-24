"""Model responses of a run, independent of scoring: one row per record with the reference, the raw
response, tokens, latency and cost, plus a usage summary for the whole run."""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Float, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import NotFoundError
from frontierlm.core.time import utcnow
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.experiments.models import Experiment, Run
from frontierlm.modules.inference.media import input_image_refs
from frontierlm.modules.inference.models import InferenceAttempt, InferenceJob, InferenceResult, JobStatus


class ImageRef(BaseModel):
    asset_id: str | None
    sha256: str | None
    mime: str | None
    size: int | None


class ResponseRow(BaseModel):
    job_id: uuid.UUID
    sample_id: uuid.UUID
    ordinal: int
    external_id: str
    split: str
    status: str
    reference: str | None
    response: str | None
    finish_reason: str | None
    input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    latency_ms: int | None
    cost_usd: float | None
    attempts: int
    error_code: str | None
    error_message: str | None
    images: list[ImageRef]
    finished_at: datetime | None


class ResponseDetail(ResponseRow):
    input: dict[str, Any]
    reference_raw: dict[str, Any]
    metadata: dict[str, Any]
    messages: list[dict[str, Any]]
    params: dict[str, Any]
    options: dict[str, Any]
    model_version: str | None
    provider_request_id: str | None
    attempt_log: list[dict[str, Any]]


class RunUsage(BaseModel):
    total: int
    by_status: dict[str, int]
    responses: int
    input_tokens: int
    output_tokens: int
    reasoning_tokens: int
    avg_input_tokens: float | None
    avg_output_tokens: float | None
    avg_reasoning_tokens: float | None
    cost_usd: float | None
    avg_cost_usd: float | None
    projected_cost_usd: float | None  # at the current average, for every record of the run
    latency_avg_ms: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    latency_max_ms: int | None
    duration_s: float | None
    throughput_per_min: float | None
    finish_reasons: dict[str, int]
    errors: dict[str, int]
    price: dict[str, float | None]


def reference_text(reference: dict[str, Any] | None) -> str | None:
    """``{"answer": x}`` → x as text; anything else → compact JSON."""
    if not reference:
        return None
    if set(reference) == {"answer"}:
        v = reference["answer"]
        return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return json.dumps(reference, ensure_ascii=False)


def _images(sample: DatasetSample) -> list[ImageRef]:
    return [
        ImageRef(asset_id=a.get("asset_id"), sha256=a.get("sha256"), mime=a.get("mime"), size=a.get("size"))
        for a in input_image_refs(sample.assets)
    ]


def _row(job: InferenceJob, sample: DatasetSample, res: InferenceResult | None) -> dict[str, Any]:
    return {
        "job_id": job.id,
        "sample_id": sample.id,
        "ordinal": sample.ordinal,
        "external_id": sample.external_id,
        "split": sample.split,
        "status": job.status.value,
        "reference": reference_text(sample.reference),
        "response": res.output_text if res else None,
        "finish_reason": res.finish_reason if res else None,
        "input_tokens": res.input_tokens if res else None,
        "output_tokens": res.output_tokens if res else None,
        "reasoning_tokens": res.reasoning_tokens if res else None,
        "latency_ms": res.latency_ms if res else None,
        "cost_usd": float(res.cost_usd) if res and res.cost_usd is not None else None,
        "attempts": job.attempts,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "images": _images(sample),
        "finished_at": job.finished_at,
    }


async def _run(session: AsyncSession, run_id: uuid.UUID) -> Run:
    run = await session.get(Run, run_id)
    if run is None:
        raise NotFoundError(f"Run {run_id} not found")
    return run


def _base(run_id: uuid.UUID, status: str | None, search: str | None, differs: bool):  # type: ignore[no-untyped-def]
    stmt = (
        select(InferenceJob, DatasetSample, InferenceResult)
        .join(DatasetSample, DatasetSample.id == InferenceJob.sample_id)
        .outerjoin(InferenceResult, InferenceResult.job_id == InferenceJob.id)
        .where(InferenceJob.run_id == run_id)
    )
    if status == "open":
        stmt = stmt.where(InferenceJob.status.in_([JobStatus.PENDING, JobStatus.QUEUED, JobStatus.RUNNING]))
    elif status:
        stmt = stmt.where(InferenceJob.status == JobStatus(status))
    if search:
        like = f"%{search}%"
        stmt = stmt.where(DatasetSample.external_id.ilike(like) | InferenceResult.output_text.ilike(like))
    if differs:
        # Plain text comparison of response vs reference answer (whitespace-trimmed); no scoring.
        ref = DatasetSample.reference["answer"].astext
        stmt = stmt.where(
            InferenceResult.id.is_not(None), func.trim(InferenceResult.output_text) != func.trim(ref)
        )
    return stmt


async def list_responses(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    status: str | None = None,
    search: str | None = None,
    differs: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    await _run(session, run_id)
    base = _base(run_id, status, search, differs)
    total = await session.scalar(select(func.count()).select_from(base.subquery()))
    rows = (
        await session.execute(
            base.order_by(DatasetSample.split, DatasetSample.ordinal, InferenceJob.generation_index)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [_row(j, s, r) for j, s, r in rows], int(total or 0)


async def iter_responses(session: AsyncSession, run_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every row (for export)."""
    await _run(session, run_id)
    rows = (
        await session.execute(
            _base(run_id, None, None, False).order_by(DatasetSample.split, DatasetSample.ordinal)
        )
    ).all()
    return [_row(j, s, r) for j, s, r in rows]


async def get_response(session: AsyncSession, run_id: uuid.UUID, job_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.execute(
            select(InferenceJob, DatasetSample, InferenceResult)
            .join(DatasetSample, DatasetSample.id == InferenceJob.sample_id)
            .outerjoin(InferenceResult, InferenceResult.job_id == InferenceJob.id)
            .where(InferenceJob.run_id == run_id, InferenceJob.id == job_id)
        )
    ).first()
    if row is None:
        raise NotFoundError(f"Run {run_id} has no job {job_id}")
    job, sample, res = row
    attempts = (
        await session.scalars(
            select(InferenceAttempt)
            .where(InferenceAttempt.job_id == job_id)
            .order_by(InferenceAttempt.attempt)
        )
    ).all()
    req = (res.request if res else None) or {}
    return {
        **_row(job, sample, res),
        "input": sample.input,
        "reference_raw": sample.reference,
        "metadata": sample.metadata_,
        "messages": req.get("messages", []),
        "params": req.get("params", {}),
        "options": req.get("options", {}),
        "model_version": res.model_version if res else None,
        "provider_request_id": res.provider_request_id if res else None,
        "attempt_log": [
            {
                "attempt": a.attempt,
                "error_code": a.error_code,
                "error_message": a.error_message,
                "status_code": a.status_code,
                "latency_ms": a.latency_ms,
                "at": a.created_at,
            }
            for a in attempts
        ],
    }


async def run_usage(session: AsyncSession, run_id: uuid.UUID) -> RunUsage:
    run = await _run(session, run_id)
    by_status = {
        s.value: int(n)
        for s, n in (
            await session.execute(
                select(InferenceJob.status, func.count())
                .where(InferenceJob.run_id == run_id)
                .group_by(InferenceJob.status)
            )
        ).all()
    }
    errors = {
        code: int(n)
        for code, n in (
            await session.execute(
                select(InferenceJob.error_code, func.count())
                .where(InferenceJob.run_id == run_id, InferenceJob.status == JobStatus.FAILED)
                .group_by(InferenceJob.error_code)
            )
        ).all()
        if code
    }
    R = InferenceResult
    agg = (
        await session.execute(
            select(
                func.count(R.id),
                func.coalesce(func.sum(R.input_tokens), 0),
                func.coalesce(func.sum(R.output_tokens), 0),
                func.coalesce(func.sum(R.reasoning_tokens), 0),
                func.sum(R.cost_usd),
                func.avg(R.latency_ms),
                func.percentile_cont(0.5).within_group(cast(R.latency_ms, Float)),
                func.percentile_cont(0.95).within_group(cast(R.latency_ms, Float)),
                func.max(R.latency_ms),
                func.min(R.created_at),
                func.max(R.created_at),
            ).where(R.run_id == run_id)
        )
    ).one()
    n, inp, out, rsn, cost, lat_avg, p50, p95, lat_max, first_at, last_at = agg
    finish = {
        f: int(c)
        for f, c in (
            await session.execute(
                select(R.finish_reason, func.count()).where(R.run_id == run_id).group_by(R.finish_reason)
            )
        ).all()
    }
    total = sum(by_status.values())
    start = run.started_at or first_at
    end = run.inference_finished_at or (
        last_at if by_status.get("succeeded", 0) + by_status.get("failed", 0) == total else utcnow()
    )
    duration = (end - start).total_seconds() if start and end else None
    exp = await session.get(Experiment, run.experiment_id)
    entry = ((exp.manifest if exp else {}) or {}).get("runs", {}).get(str(run_id), {})
    model = entry.get("model", {})

    def avg(v: float) -> float | None:
        return v / n if n else None

    cost_f = float(cost) if cost is not None else None
    return RunUsage(
        total=total,
        by_status=by_status,
        responses=n,
        input_tokens=int(inp),
        output_tokens=int(out),
        reasoning_tokens=int(rsn),
        avg_input_tokens=avg(inp),
        avg_output_tokens=avg(out),
        avg_reasoning_tokens=avg(rsn),
        cost_usd=cost_f,
        avg_cost_usd=cost_f / n if cost_f is not None and n else None,
        projected_cost_usd=cost_f / n * total if cost_f is not None and n else None,
        latency_avg_ms=float(lat_avg) if lat_avg is not None else None,
        latency_p50_ms=float(p50) if p50 is not None else None,
        latency_p95_ms=float(p95) if p95 is not None else None,
        latency_max_ms=lat_max,
        duration_s=duration,
        throughput_per_min=(n / duration * 60) if duration and n else None,
        finish_reasons=finish,
        errors=errors,
        price={
            "input_per_mtok": model.get("input_price_per_mtok"),
            "output_per_mtok": model.get("output_price_per_mtok"),
        },
    )
