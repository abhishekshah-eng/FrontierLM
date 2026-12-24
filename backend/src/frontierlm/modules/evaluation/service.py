"""Scores stored inference results. Independent from inference → re-runnable at any time."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import InvalidStateError, NotFoundError
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.evaluation.evaluators import get_evaluator
from frontierlm.modules.evaluation.metrics import ScoredItem, compute_metrics
from frontierlm.modules.evaluation.models import EvaluationRun, EvaluationStatus, SampleScore, ScoreOutcome
from frontierlm.modules.experiments.models import Experiment, Run, RunStatus
from frontierlm.modules.experiments.service import refresh_experiment_status
from frontierlm.modules.inference.models import InferenceJob, InferenceResult, JobStatus

log = get_logger(__name__)



ANSWER_CHARS = 200  # sample_scores.extracted_answer / expected_answer column size


def _clip(text: str | None) -> str | None:
    """Long answers (e.g. JSON objects) are shortened for the score row; the full text stays on the result."""
    if text is None or len(text) <= ANSWER_CHARS:
        return text
    return text[: ANSWER_CHARS - 1] + "…"

class EvaluationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list_for_run(self, run_id: uuid.UUID) -> list[EvaluationRun]:
        rows = await self.session.scalars(
            select(EvaluationRun)
            .where(EvaluationRun.run_id == run_id)
            .order_by(EvaluationRun.created_at.desc())
        )
        return list(rows.all())

    async def latest_completed(self, run_id: uuid.UUID) -> EvaluationRun | None:
        return await self.session.scalar(
            select(EvaluationRun)
            .where(EvaluationRun.run_id == run_id, EvaluationRun.status == EvaluationStatus.COMPLETED)
            .order_by(EvaluationRun.created_at.desc())
            .limit(1)
        )

    async def request_evaluation(
        self,
        run_id: uuid.UUID,
        evaluator: str | None = None,
        config: dict[str, Any] | None = None,
        *,
        commit: bool = True,
    ) -> EvaluationRun:
        run = await self.session.get(Run, run_id)
        if run is None:
            raise NotFoundError(f"Run {run_id} not found")
        if run.status not in (RunStatus.EVALUATING, RunStatus.COMPLETED):
            raise InvalidStateError(f"Run is {run.status}; it can be scored once inference has finished")
        exp = await self.session.get(Experiment, run.experiment_id)
        assert exp is not None
        ev = get_evaluator(evaluator or exp.manifest["evaluator"]["name"], config)
        eval_run = EvaluationRun(
            run_id=run_id, evaluator=ev.name, evaluator_version=ev.version, config=ev.config
        )
        self.session.add(eval_run)
        await self.session.flush()
        if commit:
            await self.session.commit()
        await get_queue(Queue.EVALUATION).publish({"evaluation_run_id": str(eval_run.id)})
        return eval_run


async def run_evaluation(evaluation_run_id: uuid.UUID) -> None:
    """Worker entry point. Idempotent: re-running replaces this evaluation's scores."""
    async with session_scope() as session:
        eval_run = await session.get(EvaluationRun, evaluation_run_id)
        if eval_run is None or eval_run.status == EvaluationStatus.COMPLETED:
            return
        eval_run.status = EvaluationStatus.RUNNING
        run_id = eval_run.run_id

    try:
        async with session_scope() as session:
            eval_run = await session.get(EvaluationRun, evaluation_run_id)
            assert eval_run is not None
            evaluator = get_evaluator(eval_run.evaluator, eval_run.config)
            rows = (
                await session.execute(
                    select(
                        InferenceJob.id.label("job_id"),
                        InferenceJob.status,
                        InferenceResult.id.label("result_id"),
                        InferenceResult.output_text,
                        DatasetSample.id.label("sample_id"),
                        DatasetSample.subset,
                        DatasetSample.category,
                        DatasetSample.input,
                        DatasetSample.reference,
                    )
                    .join(DatasetSample, DatasetSample.id == InferenceJob.sample_id)
                    .outerjoin(InferenceResult, InferenceResult.job_id == InferenceJob.id)
                    .where(InferenceJob.run_id == run_id, InferenceJob.status != JobStatus.CANCELLED)
                )
            ).all()

            await session.execute(
                delete(SampleScore).where(SampleScore.evaluation_run_id == evaluation_run_id)
            )
            items: list[ScoredItem] = []
            records: list[dict[str, Any]] = []
            for r in rows:
                answered = r.result_id is not None
                if answered:
                    res = evaluator.score(sample_input=r.input, reference=r.reference, output=r.output_text)
                    outcome = (
                        ScoreOutcome.CORRECT
                        if res.is_correct
                        else (ScoreOutcome.INCORRECT if res.valid else ScoreOutcome.INVALID)
                    )
                    score, correct, valid = res.score, res.is_correct, res.valid
                    extracted, expected, details = res.extracted_answer, res.expected_answer, res.details
                else:
                    outcome, score, correct, valid = ScoreOutcome.INFERENCE_FAILED, 0.0, False, False
                    extracted, expected = None, str(r.reference.get("answer")) if r.reference else None
                    details = {"job_status": str(r.status)}
                items.append(
                    ScoredItem(r.subset, r.category, answered=answered, valid=valid, correct=correct)
                )
                records.append(
                    {
                        "id": uuid.uuid4(),
                        "evaluation_run_id": evaluation_run_id,
                        "job_id": r.job_id,
                        "result_id": r.result_id,
                        "sample_id": r.sample_id,
                        "subset": r.subset,
                        "category": r.category,
                        "outcome": outcome.value,
                        "score": score,
                        "is_correct": correct,
                        "extracted_answer": _clip(extracted),
                        "expected_answer": _clip(expected),
                        "details": details,
                    }
                )
            for start in range(0, len(records), 2000):
                await session.execute(insert(SampleScore.__table__), records[start : start + 2000])

            metrics = compute_metrics(items)
            metrics["usage"] = await _usage(session, run_id)
            eval_run.metrics = metrics
            eval_run.status = EvaluationStatus.COMPLETED
            eval_run.finished_at = utcnow()
            eval_run.error = None

            run = await session.get(Run, run_id)
            assert run is not None
            if run.status == RunStatus.EVALUATING:
                run.status = RunStatus.COMPLETED
                run.finished_at = utcnow()
            await refresh_experiment_status(session, run.experiment_id)
            log.info(
                "evaluation.completed",
                evaluation_run_id=str(evaluation_run_id),
                accuracy=metrics.get("accuracy"),
                answered=metrics.get("answered"),
            )
    except Exception as exc:
        log.exception("evaluation.failed", evaluation_run_id=str(evaluation_run_id))
        async with session_scope() as session:
            eval_run = await session.get(EvaluationRun, evaluation_run_id)
            if eval_run is not None:
                eval_run.status = EvaluationStatus.FAILED
                eval_run.error = f"{type(exc).__name__}: {exc}"[:2000]
            run = await session.get(Run, run_id)
            if run is not None and run.status == RunStatus.EVALUATING:
                run.status = RunStatus.FAILED
                run.error = f"Evaluation failed: {exc}"[:2000]
                run.finished_at = utcnow()
                await refresh_experiment_status(session, run.experiment_id)


async def _usage(session: AsyncSession, run_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await session.execute(
            select(
                func.count().label("n"),
                func.coalesce(func.sum(InferenceResult.input_tokens), 0).label("inp"),
                func.coalesce(func.sum(InferenceResult.output_tokens), 0).label("out"),
                func.coalesce(func.sum(InferenceResult.reasoning_tokens), 0).label("rsn"),
                func.sum(InferenceResult.cost_usd).label("cost"),
                func.avg(InferenceResult.latency_ms).label("avg"),
                func.percentile_cont(0.5).within_group(InferenceResult.latency_ms).label("p50"),
                func.percentile_cont(0.95).within_group(InferenceResult.latency_ms).label("p95"),
            ).where(InferenceResult.run_id == run_id)
        )
    ).one()
    return {
        "results": int(row.n),
        "input_tokens": int(row.inp),
        "output_tokens": int(row.out),
        "reasoning_tokens": int(row.rsn),
        "cost_usd": float(row.cost) if row.cost is not None else None,
        "avg_latency_ms": float(row.avg) if row.avg is not None else None,
        "p50_latency_ms": float(row.p50) if row.p50 is not None else None,
        "p95_latency_ms": float(row.p95) if row.p95 is not None else None,
    }
