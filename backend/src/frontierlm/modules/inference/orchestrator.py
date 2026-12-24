"""Inference orchestration: plan jobs for a run, dispatch them, detect completion, recover.

Invariants
- Postgres is the source of truth; Redis messages only carry job IDs (at-least-once delivery).
- Job creation is idempotent through ``job_key`` = hash(run, sample, generation index).
- A run moves RUNNING → EVALUATING exactly once (guarded conditional UPDATE).
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.hashing import sha256_hex
from frontierlm.core.logging import get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.experiments.models import Experiment, Run, RunStatus
from frontierlm.modules.experiments.sampling import select_samples
from frontierlm.modules.experiments.service import refresh_experiment_status
from frontierlm.modules.inference.models import OPEN_JOB_STATUSES, InferenceJob, JobStatus

log = get_logger(__name__)


def job_key(run_id: uuid.UUID, sample_id: uuid.UUID, generation_index: int) -> str:
    return sha256_hex(f"{run_id}:{sample_id}:{generation_index}")


async def plan_run(run_id: uuid.UUID) -> None:
    """Create the run's jobs (idempotent) and dispatch every open job to the inference queue."""
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        if run is None:
            log.warning("planner.run_missing", run_id=str(run_id))
            return
        if run.status not in (RunStatus.PENDING, RunStatus.RUNNING):
            log.info("planner.skip", run_id=str(run_id), status=run.status)
            return
        if run.status == RunStatus.PENDING:
            exp = await session.get(Experiment, run.experiment_id)
            assert exp is not None
            protocol = exp.protocol
            samples = (
                await session.execute(
                    select(
                        DatasetSample.id,
                        DatasetSample.external_id,
                        DatasetSample.subset,
                        DatasetSample.ordinal,
                    ).where(
                        DatasetSample.dataset_version_id == exp.dataset_version_id,
                        DatasetSample.split.in_(protocol.get("splits") or [protocol["split"]]),
                    )
                )
            ).all()
            selected = select_samples(
                samples,
                subsets=protocol.get("subsets"),
                max_per_subset=protocol.get("max_samples_per_subset"),
                max_total=protocol.get("max_samples"),
                seed=protocol.get("sample_seed", 0),
            )
            rows = [
                {
                    "id": uuid.uuid4(),
                    "run_id": run.id,
                    "sample_id": s.id,
                    "generation_index": g,
                    "job_key": job_key(run.id, s.id, g),
                    "status": JobStatus.PENDING.value,
                    "attempts": 0,
                    "trace_id": uuid.uuid4().hex,
                }
                for s in selected
                for g in range(int(protocol.get("generations_per_sample", 1)))
            ]
            for start in range(0, len(rows), 2000):
                await session.execute(
                    pg_insert(InferenceJob.__table__)
                    .values(rows[start : start + 2000])
                    .on_conflict_do_nothing(index_elements=["job_key"])
                )
            if not rows:
                run.status = RunStatus.FAILED
                run.error = "Protocol selected zero samples"
                run.finished_at = utcnow()
                await refresh_experiment_status(session, run.experiment_id)
                return
            run.total_jobs = len(rows)
            run.status = RunStatus.RUNNING
            run.started_at = run.started_at or utcnow()
            log.info("planner.planned", run_id=str(run_id), jobs=len(rows))
    await dispatch_open_jobs(run_id)


async def dispatch_open_jobs(run_id: uuid.UUID, *, stale_after: timedelta | None = None) -> int:
    """Publish open jobs of a RUNNING run. Duplicates are harmless (workers re-check state).

    ``stale_after`` limits re-publication of QUEUED jobs to those queued longer ago than that
    (used by the reconciler so healthy queues are not flooded with duplicates).
    """
    now = utcnow()
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        if run is None or run.status != RunStatus.RUNNING:
            return 0
        conds = [InferenceJob.status == JobStatus.PENDING]
        if stale_after is None:
            conds.append(InferenceJob.status == JobStatus.QUEUED)
        else:
            conds.append(
                and_(InferenceJob.status == JobStatus.QUEUED, InferenceJob.queued_at < now - stale_after)
            )
        conds.append(and_(InferenceJob.status == JobStatus.RUNNING, InferenceJob.lease_expires_at < now))
        job_ids = (
            await session.scalars(
                select(InferenceJob.id)
                .where(InferenceJob.run_id == run_id, or_(*conds))
                .order_by(InferenceJob.created_at)
            )
        ).all()
        if not job_ids:
            return 0
        await session.execute(
            update(InferenceJob)
            .where(
                InferenceJob.id.in_(job_ids), InferenceJob.status.in_([JobStatus.PENDING, JobStatus.QUEUED])
            )
            .values(status=JobStatus.QUEUED, queued_at=now)
        )
    await get_queue(Queue.INFERENCE).publish_many(
        [{"job_id": str(j), "run_id": str(run_id)} for j in job_ids]
    )
    log.info("dispatcher.published", run_id=str(run_id), jobs=len(job_ids))
    return len(job_ids)


async def try_finalize_run(session: AsyncSession, run_id: uuid.UUID) -> bool:
    """If no open jobs remain, move RUNNING → EVALUATING and enqueue scoring. Exactly-once."""
    open_jobs = exists().where(InferenceJob.run_id == run_id, InferenceJob.status.in_(OPEN_JOB_STATUSES))
    result = await session.execute(
        update(Run)
        .where(Run.id == run_id, Run.status == RunStatus.RUNNING, ~open_jobs)
        .values(status=RunStatus.EVALUATING, inference_finished_at=utcnow())
        .returning(Run.id, Run.experiment_id)
    )
    row = result.first()
    if row is None:
        return False
    from frontierlm.modules.evaluation.service import EvaluationService  # avoid import cycle

    await EvaluationService(session).request_evaluation(run_id, commit=True)
    log.info("orchestrator.run_inference_complete", run_id=str(run_id))
    return True


async def reconcile() -> None:
    """Periodic safety net: re-dispatch lost/stale jobs and finalize runs that are done.

    QUEUED jobs are only re-published when the inference stream is empty (messages were lost,
    e.g. Redis restarted without persistence); otherwise they are still waiting in the stream.
    Expired RUNNING leases (crashed worker) are always re-published.
    """
    stats = await get_queue(Queue.INFERENCE).stats()
    stream_empty = stats["length"] == 0
    async with session_scope() as session:
        run_ids = (await session.scalars(select(Run.id).where(Run.status == RunStatus.RUNNING))).all()
        # Runs whose plan message was lost (e.g. the control worker crashed mid-plan).
        stuck_pending = (
            await session.scalars(
                select(Run.id)
                .join(Experiment, Experiment.id == Run.experiment_id)
                .where(
                    Run.status == RunStatus.PENDING,
                    Experiment.started_at.is_not(None),
                    Run.updated_at < utcnow() - timedelta(minutes=5),
                )
            )
        ).all()
    for run_id in stuck_pending:
        await get_queue(Queue.CONTROL).publish({"type": "plan_run", "run_id": str(run_id)})
    for run_id in run_ids:
        await dispatch_open_jobs(run_id, stale_after=None if stream_empty else timedelta(days=365))
        async with session_scope() as session:
            await try_finalize_run(session, run_id)
