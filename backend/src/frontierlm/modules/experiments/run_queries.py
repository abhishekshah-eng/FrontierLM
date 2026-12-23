"""Read models for run results: the per-sample inspector and run detail."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import NotFoundError
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.evaluation.models import SampleScore, ScoreOutcome
from frontierlm.modules.evaluation.service import EvaluationService
from frontierlm.modules.inference.models import InferenceAttempt, InferenceJob, InferenceResult


class SampleRow(BaseModel):
    job_id: uuid.UUID
    sample_id: uuid.UUID
    external_id: str
    subset: str | None
    category: str | None
    question: str | None
    expected_answer: str | None
    extracted_answer: str | None
    outcome: ScoreOutcome | None
    job_status: str
    output_text: str | None
    finish_reason: str | None
    latency_ms: int | None
    output_tokens: int | None
    error_code: str | None


class SampleDetail(SampleRow):
    input: dict[str, Any]
    reference: dict[str, Any]
    request: dict[str, Any] | None
    raw_response: dict[str, Any] | None
    attempts: list[dict[str, Any]]
    score_details: dict[str, Any] | None


async def list_run_samples(
    session: AsyncSession,
    run_id: uuid.UUID,
    *,
    subset: str | None = None,
    outcome: ScoreOutcome | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[SampleRow], int]:
    latest = await EvaluationService(session).latest_completed(run_id)
    score_join = (SampleScore.job_id == InferenceJob.id) & (
        SampleScore.evaluation_run_id == (latest.id if latest else None)
    )
    conds = [InferenceJob.run_id == run_id]
    if subset:
        conds.append(DatasetSample.subset == subset)
    if outcome:
        conds.append(SampleScore.outcome == outcome)
    if search:
        conds.append(DatasetSample.input["question"].astext.ilike(f"%{search}%"))

    base = (
        select(InferenceJob, DatasetSample, InferenceResult, SampleScore)
        .join(DatasetSample, DatasetSample.id == InferenceJob.sample_id)
        .outerjoin(InferenceResult, InferenceResult.job_id == InferenceJob.id)
        .outerjoin(SampleScore, score_join)
        .where(*conds)
    )
    total = await session.scalar(select(func.count()).select_from(base.subquery()))
    rows = (
        await session.execute(
            base.order_by(DatasetSample.subset, DatasetSample.ordinal, InferenceJob.generation_index)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return [_row(job, sample, result, score) for job, sample, result, score in rows], int(total or 0)


def _row(
    job: InferenceJob, sample: DatasetSample, result: InferenceResult | None, score: SampleScore | None
) -> SampleRow:
    return SampleRow(
        job_id=job.id,
        sample_id=sample.id,
        external_id=sample.external_id,
        subset=sample.subset,
        category=sample.category,
        question=sample.input.get("question"),
        expected_answer=score.expected_answer if score else sample.reference.get("answer"),
        extracted_answer=score.extracted_answer if score else None,
        outcome=score.outcome if score else None,
        job_status=str(job.status),
        output_text=result.output_text if result else None,
        finish_reason=result.finish_reason if result else None,
        latency_ms=result.latency_ms if result else None,
        output_tokens=result.output_tokens if result else None,
        error_code=job.error_code,
    )


async def get_run_sample(session: AsyncSession, run_id: uuid.UUID, job_id: uuid.UUID) -> SampleDetail:
    job = await session.get(InferenceJob, job_id)
    if job is None or job.run_id != run_id:
        raise NotFoundError(f"Job {job_id} not found in run {run_id}")
    sample = await session.get(DatasetSample, job.sample_id)
    assert sample is not None
    result = await session.scalar(select(InferenceResult).where(InferenceResult.job_id == job.id))
    latest = await EvaluationService(session).latest_completed(run_id)
    score = (
        await session.scalar(
            select(SampleScore).where(
                SampleScore.evaluation_run_id == latest.id, SampleScore.job_id == job.id
            )
        )
        if latest
        else None
    )
    attempts = (
        await session.scalars(
            select(InferenceAttempt)
            .where(InferenceAttempt.job_id == job.id)
            .order_by(InferenceAttempt.created_at)
        )
    ).all()
    base = _row(job, sample, result, score)
    return SampleDetail(
        **base.model_dump(),
        input=sample.input,
        reference=sample.reference,
        request=result.request if result else None,
        raw_response=result.raw_response if result else None,
        attempts=[
            {
                "attempt": a.attempt,
                "error_code": a.error_code,
                "error_message": a.error_message,
                "status_code": a.status_code,
                "created_at": a.created_at.isoformat(),
            }
            for a in attempts
        ],
        score_details=score.details if score else None,
    )
