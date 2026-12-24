"""Executes one inference job end-to-end with leases, rate limiting, retries and auto-pause."""

from __future__ import annotations

import asyncio
import random
import uuid
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import and_, or_, select, update

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ValidationError
from frontierlm.core.logging import bound_context, get_logger
from frontierlm.core.time import utcnow
from frontierlm.db.session import session_scope
from frontierlm.infra import metrics
from frontierlm.infra.rate_limiter import RateLimiter
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.experiments.models import Experiment, Run, RunStatus
from frontierlm.modules.experiments.service import refresh_experiment_status
from frontierlm.modules.inference.adapters import ADAPTERS, InferenceAdapter
from frontierlm.modules.inference.media import load_input_images
from frontierlm.modules.inference.models import InferenceAttempt, InferenceJob, InferenceResult, JobStatus
from frontierlm.modules.inference.orchestrator import try_finalize_run
from frontierlm.modules.inference.types import (
    DeploymentSpec,
    ErrorCode,
    InferenceError,
    InferenceRequest,
    InferenceResponse,
)
from frontierlm.modules.prompts.renderer import render_messages
from frontierlm.modules.registry import credentials

log = get_logger(__name__)


@dataclass
class RunContext:
    """Everything needed to execute a run's jobs, taken from the frozen experiment manifest."""

    run_id: uuid.UUID
    experiment_id: uuid.UUID
    dataset_version_id: uuid.UUID
    system_prompt: str | None
    user_template: str
    num_shots: int
    fewshot_split: str | None
    deployment: DeploymentSpec
    params: dict[str, Any]
    options: dict[str, Any]  # provider_options for this deployment's adapter
    max_attempts: int
    input_price_per_mtok: float | None
    output_price_per_mtok: float | None
    fewshot_pool: dict[str | None, list[dict[str, Any]]] = field(default_factory=dict)

    def cost(self, resp: InferenceResponse) -> Decimal | None:
        if self.input_price_per_mtok is None or self.output_price_per_mtok is None:
            return None
        u = resp.usage
        out_tokens = (u.output_tokens or 0) + (u.reasoning_tokens or 0)  # thinking is billed as output
        usd = (
            (u.input_tokens or 0) * self.input_price_per_mtok + out_tokens * self.output_price_per_mtok
        ) / 1e6
        return Decimal(str(round(usd, 8)))


def backoff_seconds(attempt: int, retry_after: float | None, base: float = 2.0, cap: float = 90.0) -> float:
    """Exponential backoff with jitter, never shorter than the provider's Retry-After."""
    exp = min(cap, base * 2 ** (attempt - 1)) * random.uniform(0.5, 1.0)
    return max(exp, (retry_after or 0.0) + random.uniform(0, 1.0))


class JobExecutor:
    def __init__(self, worker_id: str, http: httpx.AsyncClient, limiter: RateLimiter | None = None) -> None:
        self.worker_id = worker_id
        self.http = http
        self.limiter = limiter or RateLimiter()
        self.settings = get_settings()
        self._contexts: dict[uuid.UUID, RunContext] = {}
        self._adapters: dict[str, InferenceAdapter] = {}
        self._secrets: dict[str, str | None] = {}  # stored credentials (cred:<id>), decrypted
        self._semaphores: dict[str, asyncio.Semaphore] = {}

    # ---- context & adapters -------------------------------------------------------------
    async def _context(self, run_id: uuid.UUID) -> RunContext:
        if run_id in self._contexts:
            return self._contexts[run_id]
        async with session_scope() as session:
            run = await session.get(Run, run_id)
            assert run is not None
            exp = await session.get(Experiment, run.experiment_id)
            assert exp is not None
        manifest = exp.manifest
        entry = manifest["runs"][str(run_id)]
        dep = entry["deployment"]
        ctx = RunContext(
            run_id=run_id,
            experiment_id=exp.id,
            dataset_version_id=exp.dataset_version_id,
            system_prompt=manifest["prompt"]["system_prompt"],
            user_template=manifest["prompt"]["user_template"],
            num_shots=int(manifest["protocol"].get("num_shots", 0)),
            fewshot_split=manifest["protocol"].get("fewshot_split"),
            deployment=DeploymentSpec(
                id=dep["id"],
                adapter=dep["adapter"],
                provider_model_id=dep["provider_model_id"],
                endpoint_url=dep.get("endpoint_url"),
                credential_ref=dep.get("credential_ref"),
                rate_limit_rpm=dep.get("rate_limit_rpm"),
                max_concurrency=int(dep.get("max_concurrency") or 4),
                settings=dep.get("settings") or {},
            ),
            params=entry["inference_config"]["params"],
            options=(entry["inference_config"].get("provider_options") or {}).get(dep["adapter"], {}),
            max_attempts=int(manifest["protocol"].get("max_attempts", self.settings.job_max_attempts)),
            input_price_per_mtok=entry["model"].get("input_price_per_mtok"),
            output_price_per_mtok=entry["model"].get("output_price_per_mtok"),
        )
        ref = ctx.deployment.credential_ref
        if ref and credentials.is_stored(ref) and ref not in self._secrets:
            async with session_scope() as session:
                self._secrets[ref] = await credentials.resolve(session, ref)
        self._contexts[run_id] = ctx
        return ctx

    def _adapter(self, spec: DeploymentSpec) -> InferenceAdapter:
        if spec.id not in self._adapters:
            cls = ADAPTERS.get(spec.adapter)
            if cls is None:
                raise InferenceError(ErrorCode.CONFIG_ERROR, f"Unknown adapter '{spec.adapter}'")
            ref = spec.credential_ref
            api_key = (
                self._secrets.get(ref)
                if ref and credentials.is_stored(ref)
                else self.settings.resolve_secret(ref)
            )
            self._adapters[spec.id] = cls(spec, api_key=api_key, http=self.http)
            self._semaphores[spec.id] = asyncio.Semaphore(spec.max_concurrency)
        return self._adapters[spec.id]

    def forget_run(self, run_id: uuid.UUID) -> None:
        """Drop cached context/adapters, e.g. after a pause so a fixed credential is re-read."""
        ctx = self._contexts.pop(run_id, None)
        if ctx:
            self._adapters.pop(ctx.deployment.id, None)
            self._secrets.pop(ctx.deployment.credential_ref or "", None)

    async def _examples(self, ctx: RunContext, sample: DatasetSample) -> list[dict[str, Any]]:
        if ctx.num_shots <= 0 or not ctx.fewshot_split:
            return []
        if sample.subset not in ctx.fewshot_pool:
            async with session_scope() as session:
                rows = (
                    await session.scalars(
                        select(DatasetSample)
                        .where(
                            DatasetSample.dataset_version_id == ctx.dataset_version_id,
                            DatasetSample.split == ctx.fewshot_split,
                            DatasetSample.subset == sample.subset,
                        )
                        .order_by(DatasetSample.ordinal)
                        .limit(ctx.num_shots + 1)
                    )
                ).all()
            ctx.fewshot_pool[sample.subset] = [
                {"id": r.id, "input": r.input, "reference": r.reference, "external_id": r.external_id}
                for r in rows
            ]
        pool = [e for e in ctx.fewshot_pool[sample.subset] if e["id"] != sample.id]
        return [{k: v for k, v in e.items() if k != "id"} for e in pool[: ctx.num_shots]]

    # ---- state transitions ---------------------------------------------------------------
    async def _claim(self, job_id: uuid.UUID) -> InferenceJob | None:
        now = utcnow()
        async with session_scope() as session:
            job = await session.get(InferenceJob, job_id)
            if job is None:
                return None
            run_status = await session.scalar(select(Run.status).where(Run.id == job.run_id))
            if run_status != RunStatus.RUNNING:
                return None  # paused/cancelled: leave QUEUED, resume re-dispatches
            claimed = await session.scalar(
                update(InferenceJob)
                .where(
                    InferenceJob.id == job_id,
                    or_(
                        InferenceJob.status.in_([JobStatus.PENDING, JobStatus.QUEUED]),
                        and_(InferenceJob.status == JobStatus.RUNNING, InferenceJob.lease_expires_at < now),
                    ),
                )
                .values(
                    status=JobStatus.RUNNING,
                    worker_id=self.worker_id,
                    lease_expires_at=now + timedelta(seconds=self.settings.job_lease_seconds),
                    started_at=now,
                )
                .returning(InferenceJob)
            )
            return claimed

    async def _record_attempt(self, job: InferenceJob, attempt: int, err: InferenceError) -> None:
        async with session_scope() as session:
            session.add(
                InferenceAttempt(
                    job_id=job.id,
                    run_id=job.run_id,
                    attempt=attempt,
                    error_code=err.code.value,
                    error_message=err.message[:4000],
                    status_code=err.status_code,
                    trace_id=job.trace_id,
                )
            )
            await session.execute(
                update(InferenceJob)
                .where(InferenceJob.id == job.id)
                .values(
                    attempts=attempt,
                    error_code=err.code.value,
                    error_message=err.message[:4000],
                    lease_expires_at=utcnow() + timedelta(seconds=self.settings.job_lease_seconds),
                )
            )

    async def _fail(self, job: InferenceJob, err: InferenceError, attempt: int) -> None:
        async with session_scope() as session:
            await session.execute(
                update(InferenceJob)
                .where(InferenceJob.id == job.id, InferenceJob.status == JobStatus.RUNNING)
                .values(
                    status=JobStatus.FAILED,
                    attempts=attempt,
                    error_code=err.code.value,
                    error_message=err.message[:4000],
                    finished_at=utcnow(),
                    lease_expires_at=None,
                )
            )

    async def _requeue_and_pause(self, job: InferenceJob, err: InferenceError) -> None:
        reason = f"{err.code.value}: {err.message}"[:2000]
        async with session_scope() as session:
            await session.execute(
                update(InferenceJob)
                .where(InferenceJob.id == job.id)
                .values(status=JobStatus.QUEUED, lease_expires_at=None, attempts=job.attempts)
            )
            paused = await session.scalar(
                update(Run)
                .where(Run.id == job.run_id, Run.status == RunStatus.RUNNING)
                .values(status=RunStatus.PAUSED, paused_reason=reason)
                .returning(Run.experiment_id)
            )
            if paused is not None:
                await refresh_experiment_status(session, paused)
                metrics.RUNS_PAUSED.labels(err.code.value).inc()
                log.error("run.auto_paused", run_id=str(job.run_id), code=err.code.value, reason=reason)
        self.forget_run(job.run_id)

    async def _succeed(
        self,
        job: InferenceJob,
        ctx: RunContext,
        request: InferenceRequest,
        resp: InferenceResponse,
        attempt: int,
    ) -> None:
        async with session_scope() as session:
            session.add(
                InferenceResult(
                    job_id=job.id,
                    run_id=job.run_id,
                    sample_id=job.sample_id,
                    generation_index=job.generation_index,
                    request={
                        "messages": request.messages,
                        "params": request.params,
                        "options": request.options,
                        "images": [img.ref() for img in request.images],
                    },
                    output_text=resp.text,
                    finish_reason=resp.finish_reason.value,
                    input_tokens=resp.usage.input_tokens,
                    output_tokens=resp.usage.output_tokens,
                    reasoning_tokens=resp.usage.reasoning_tokens,
                    latency_ms=resp.latency_ms,
                    cost_usd=ctx.cost(resp),
                    provider_request_id=resp.provider_request_id,
                    model_version=resp.model_version,
                    raw_response=resp.raw,
                )
            )
            await session.execute(
                update(InferenceJob)
                .where(InferenceJob.id == job.id)
                .values(
                    status=JobStatus.SUCCEEDED,
                    attempts=attempt,
                    finished_at=utcnow(),
                    lease_expires_at=None,
                    error_code=None,
                    error_message=None,
                )
            )

    # ---- main entry point ----------------------------------------------------------------
    async def execute(self, job_id: uuid.UUID) -> None:
        job = await self._claim(job_id)
        if job is None:
            return
        with bound_context(job_id=str(job.id), run_id=str(job.run_id), trace_id=job.trace_id):
            await self._execute_claimed(job)
            async with session_scope() as session:
                await try_finalize_run(session, job.run_id)

    async def _execute_claimed(self, job: InferenceJob) -> None:
        ctx = await self._context(job.run_id)
        adapter_name = ctx.deployment.adapter
        attempt = job.attempts
        try:
            async with session_scope() as session:
                sample = await session.get(DatasetSample, job.sample_id)
                assert sample is not None
                images = await load_input_images(session, sample.assets)
            if images and not ADAPTERS[adapter_name].supports_images:
                raise InferenceError(
                    ErrorCode.CONFIG_ERROR,
                    f"the {adapter_name} adapter can't send images yet; this dataset's records have images",
                )
            messages = render_messages(
                system_prompt=ctx.system_prompt,
                user_template=ctx.user_template,
                sample_input=sample.input,
                examples=await self._examples(ctx, sample),
            )
            request = InferenceRequest(
                messages=[m.to_dict() for m in messages],
                params=ctx.params,
                options=ctx.options,
                trace_id=job.trace_id,
                images=images,
            )
            adapter = self._adapter(ctx.deployment)
        except ValidationError as exc:
            err = InferenceError(ErrorCode.PROMPT_RENDER_FAILED, exc.message)
            await self._record_attempt(job, attempt + 1, err)
            await self._fail(job, err, attempt + 1)
            metrics.JOBS_TOTAL.labels(adapter_name, "failed").inc()
            return
        except InferenceError as err:  # e.g. missing credential → pause the whole run
            await self._record_attempt(job, attempt + 1, err)
            await self._requeue_and_pause(job, err)
            return

        while True:
            attempt += 1
            try:
                await self.limiter.acquire(ctx.deployment.id, ctx.deployment.rate_limit_rpm)
                async with self._semaphores[ctx.deployment.id]:
                    with metrics.PROVIDER_LATENCY.labels(adapter_name).time():
                        resp = await adapter.generate(request)
            except InferenceError as err:
                metrics.PROVIDER_ERRORS.labels(adapter_name, err.code.value).inc()
                await self._record_attempt(job, attempt, err)
                log.warning(
                    "job.attempt_failed", attempt=attempt, code=err.code.value, error=err.message[:300]
                )
                if err.run_fatal:
                    await self._requeue_and_pause(job, err)
                    return
                if err.retryable and attempt < ctx.max_attempts:
                    await asyncio.sleep(backoff_seconds(attempt, err.retry_after))
                    continue
                await self._fail(job, err, attempt)
                metrics.JOBS_TOTAL.labels(adapter_name, "failed").inc()
                return
            except Exception as exc:  # bug or unexpected payload — fail the job, never loop forever
                err = InferenceError(ErrorCode.UNKNOWN, f"{type(exc).__name__}: {exc}")
                log.exception("job.unexpected_error")
                await self._record_attempt(job, attempt, err)
                await self._fail(job, err, attempt)
                metrics.JOBS_TOTAL.labels(adapter_name, "failed").inc()
                return

            await self._succeed(job, ctx, request, resp, attempt)
            metrics.JOBS_TOTAL.labels(adapter_name, "succeeded").inc()
            metrics.TOKENS.labels(adapter_name, "input").inc(resp.usage.input_tokens or 0)
            metrics.TOKENS.labels(adapter_name, "output").inc(resp.usage.output_tokens or 0)
            metrics.TOKENS.labels(adapter_name, "reasoning").inc(resp.usage.reasoning_tokens or 0)
            log.info(
                "job.succeeded", attempt=attempt, latency_ms=resp.latency_ms, finish=resp.finish_reason.value
            )
            return
