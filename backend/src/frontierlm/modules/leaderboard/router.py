from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.leaderboard.schemas import BenchmarkInfo, Leaderboard, ModelScore, Overview
from frontierlm.modules.leaderboard.service import LeaderboardService

router = APIRouter(tags=["leaderboard"])


@router.get("/overview", response_model=Overview)
async def overview(session: AsyncSession = Depends(get_session)):
    return await LeaderboardService(session).overview()


@router.get("/benchmarks", response_model=list[BenchmarkInfo])
async def benchmarks(session: AsyncSession = Depends(get_session)):
    return await LeaderboardService(session).benchmarks()


@router.get("/leaderboard/{dataset_slug}", response_model=Leaderboard)
async def leaderboard(
    dataset_slug: str, all_runs: bool = False, session: AsyncSession = Depends(get_session)
):
    return await LeaderboardService(session).leaderboard(dataset_slug, all_runs=all_runs)


@router.get("/models/{model_slug}/scores", response_model=list[ModelScore])
async def model_scores(model_slug: str, session: AsyncSession = Depends(get_session)):
    return await LeaderboardService(session).model_scores(model_slug)
