from __future__ import annotations

import csv
import io
import json
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Path, Query, Response, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.schemas import Page
from frontierlm.db.session import get_session
from frontierlm.modules.evaluation.models import ScoreOutcome
from frontierlm.modules.evaluation.schemas import EvaluationRunOut
from frontierlm.modules.evaluation.service import EvaluationService
from frontierlm.modules.experiments.run_queries import (
    SampleDetail,
    SampleRow,
    get_run_sample,
    list_run_samples,
)
from frontierlm.modules.experiments.run_responses import (
    ResponseDetail,
    ResponseRow,
    RunUsage,
    get_response,
    iter_responses,
    list_responses,
    run_usage,
)
from frontierlm.modules.experiments.schemas import (
    ExperimentCreate,
    ExperimentOut,
    ExperimentProgress,
    ExperimentSummary,
    RunOut,
)
from frontierlm.modules.experiments.service import ExperimentService

router = APIRouter(tags=["experiments"])


@router.get("/experiments", response_model=list[ExperimentSummary])
async def list_experiments(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    return await ExperimentService(session).list(limit, offset)


@router.post("/experiments", response_model=ExperimentOut, status_code=status.HTTP_201_CREATED)
async def create_experiment(body: ExperimentCreate, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).create(body)


@router.get("/experiments/{experiment_id}", response_model=ExperimentOut)
async def get_experiment(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).get(experiment_id)


@router.get("/experiments/{experiment_id}/progress", response_model=ExperimentProgress)
async def experiment_progress(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).progress(experiment_id)


@router.post("/experiments/{experiment_id}/start", response_model=ExperimentOut)
async def start_experiment(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).start(experiment_id)


@router.post("/experiments/{experiment_id}/pause", response_model=ExperimentOut)
async def pause_experiment(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).pause(experiment_id)


@router.post("/experiments/{experiment_id}/resume", response_model=ExperimentOut)
async def resume_experiment(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).resume(experiment_id)


@router.post("/experiments/{experiment_id}/cancel", response_model=ExperimentOut)
async def cancel_experiment(experiment_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await ExperimentService(session).cancel(experiment_id)


class RunDetail(BaseModel):
    run: RunOut
    manifest_entry: dict[str, Any]
    experiment_name: str
    dataset: dict[str, Any]
    prompt: dict[str, Any]
    protocol: dict[str, Any]
    evaluation: EvaluationRunOut | None


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    run = await ExperimentService(session).get_run(run_id)
    manifest = run.experiment.manifest
    latest = await EvaluationService(session).latest_completed(run_id)
    return RunDetail(
        run=RunOut.model_validate(run),
        manifest_entry=manifest["runs"].get(str(run_id), {}),
        experiment_name=run.experiment.name,
        dataset=manifest["dataset"],
        prompt={k: v for k, v in manifest["prompt"].items()},
        protocol=manifest["protocol"],
        evaluation=EvaluationRunOut.model_validate(latest) if latest else None,
    )


@router.get("/runs/{run_id}/samples", response_model=Page[SampleRow])
async def run_samples(
    run_id: uuid.UUID,
    subset: str | None = None,
    outcome: ScoreOutcome | None = None,
    search: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await list_run_samples(
        session, run_id, subset=subset, outcome=outcome, search=search, limit=limit, offset=offset
    )
    return Page[SampleRow](items=rows, total=total, limit=limit, offset=offset)


@router.get("/runs/{run_id}/samples/{job_id}", response_model=SampleDetail)
async def run_sample(run_id: uuid.UUID, job_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await get_run_sample(session, run_id, job_id)


# ---- responses (raw model outputs, no scoring) ------------------------------------------------------
RESPONSE_STATUS = r"^(open|pending|queued|running|succeeded|failed|cancelled)$"


@router.get("/runs/{run_id}/responses", response_model=Page[ResponseRow])
async def run_responses(
    run_id: uuid.UUID,
    status_: str | None = Query(None, alias="status", pattern=RESPONSE_STATUS),
    search: str | None = Query(None, max_length=200),
    differs: bool = Query(False, description="Only responses whose text differs from the reference"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    rows, total = await list_responses(
        session, run_id, status=status_, search=search, differs=differs, limit=limit, offset=offset
    )
    return Page[ResponseRow](items=rows, total=total, limit=limit, offset=offset)


@router.get("/runs/{run_id}/responses/{job_id}", response_model=ResponseDetail)
async def run_response(run_id: uuid.UUID, job_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await get_response(session, run_id, job_id)


@router.get("/runs/{run_id}/usage", response_model=RunUsage)
async def get_run_usage(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    """Tokens, cost, latency, throughput and errors of the run so far."""
    return await run_usage(session, run_id)


EXPORT_COLUMNS = [
    "external_id", "split", "status", "reference", "response", "finish_reason", "input_tokens",
    "output_tokens", "reasoning_tokens", "latency_ms", "cost_usd", "attempts", "error_code", "error_message",
]  # fmt: skip


@router.get("/runs/{run_id}/responses.{fmt}")
async def export_responses(
    run_id: uuid.UUID,
    fmt: str = Path(..., pattern=r"^(csv|jsonl)$"),
    session: AsyncSession = Depends(get_session),
) -> Response:
    rows = await iter_responses(session, run_id)
    if fmt == "jsonl":
        body = "".join(json.dumps({k: r[k] for k in EXPORT_COLUMNS}, ensure_ascii=False) + "\n" for r in rows)
        media = "application/x-ndjson"
    else:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=EXPORT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        body, media = buf.getvalue(), "text/csv"
    name = f"run-{str(run_id)[:8]}-responses.{fmt}"
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
