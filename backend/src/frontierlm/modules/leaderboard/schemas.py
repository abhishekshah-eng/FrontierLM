from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class LeaderboardModel(BaseModel):
    slug: str
    display_name: str
    provider: str
    model_type: str
    context_window: int | None
    input_price_per_mtok: float | None
    output_price_per_mtok: float | None


class Conditions(BaseModel):
    """What the score was measured under. Rows are only strictly comparable if these match."""

    dataset_version: int
    split: str
    prompt: str
    num_shots: int
    sample_scope: str
    evaluator: str
    generation: dict[str, Any]
    key: str


class LeaderboardRow(BaseModel):
    rank: int
    model: LeaderboardModel
    run_id: uuid.UUID
    experiment_id: uuid.UUID
    experiment_name: str
    score: float | None  # 0..100
    ci95: list[float] | None  # 0..100
    macro_score: float | None
    coverage: float
    answered: int
    planned: int
    by_category: dict[str, float | None]
    conditions: Conditions
    comparable: bool
    cost_usd: float | None
    avg_latency_ms: float | None
    evaluated_at: datetime


class BenchmarkInfo(BaseModel):
    slug: str
    name: str
    description: str
    category: str
    task_type: str
    num_models: int
    top_score: float | None
    top_model: str | None


class Leaderboard(BaseModel):
    benchmark: BenchmarkInfo
    rows: list[LeaderboardRow]
    reference_conditions: str | None


class ModelScore(BaseModel):
    benchmark: str
    benchmark_name: str
    category: str
    score: float | None
    ci95: list[float] | None
    coverage: float
    run_id: uuid.UUID
    experiment_name: str
    conditions: Conditions
    evaluated_at: datetime


class Overview(BaseModel):
    models: int
    benchmarks: int
    experiments: int
    evaluated_runs: int
    samples_scored: int
