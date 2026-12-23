from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.evaluation.evaluators import EVALUATORS
from frontierlm.modules.evaluation.schemas import EvaluationRequest, EvaluationRunOut, EvaluatorOut
from frontierlm.modules.evaluation.service import EvaluationService

router = APIRouter(tags=["evaluation"])


@router.get("/evaluators", response_model=list[EvaluatorOut])
async def list_evaluators():
    return [e.describe() for e in EVALUATORS.values()]


@router.get("/runs/{run_id}/evaluations", response_model=list[EvaluationRunOut])
async def list_evaluations(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)):
    return await EvaluationService(session).list_for_run(run_id)


@router.post(
    "/runs/{run_id}/evaluations", response_model=EvaluationRunOut, status_code=status.HTTP_202_ACCEPTED
)
async def rescore_run(
    run_id: uuid.UUID, body: EvaluationRequest, session: AsyncSession = Depends(get_session)
):
    """Re-score stored outputs (e.g. with a newer evaluator) without re-running inference."""
    return await EvaluationService(session).request_evaluation(run_id, body.evaluator, body.config)
