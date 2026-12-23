"""Leaderboards and comparisons, computed from the latest completed evaluation per run.

Like BenchLM, we never interpolate missing scores, and we flag rows whose measurement
conditions (prompt, shots, sample scope, generation params) differ from the reference.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import NotFoundError
from frontierlm.core.hashing import checksum
from frontierlm.modules.datasets.models import Dataset
from frontierlm.modules.evaluation.models import EvaluationRun, EvaluationStatus, SampleScore
from frontierlm.modules.experiments.models import Experiment, Run
from frontierlm.modules.leaderboard.schemas import (
    BenchmarkInfo,
    Conditions,
    Leaderboard,
    LeaderboardModel,
    LeaderboardRow,
    ModelScore,
    Overview,
)
from frontierlm.modules.registry.models import Model


def _pct(x: float | None) -> float | None:
    return round(x * 100, 2) if x is not None else None


def conditions_from_manifest(manifest: dict[str, Any], run_id: str) -> Conditions:
    p = manifest["protocol"]
    cfg = manifest["runs"][run_id]["inference_config"]
    params = cfg["params"]
    adapter = manifest["runs"][run_id]["deployment"]["adapter"]
    options = (cfg.get("provider_options") or {}).get(adapter, {})
    scope_parts = []
    if p.get("subsets"):
        scope_parts.append(f"{len(p['subsets'])} subsets")
    if p.get("max_samples_per_subset"):
        scope_parts.append(f"≤{p['max_samples_per_subset']}/subset")
    if p.get("max_samples"):
        scope_parts.append(f"≤{p['max_samples']} total")
    scope = ", ".join(scope_parts) or "full"
    if scope != "full":
        scope += f" (seed {p.get('sample_seed', 0)})"
    generation: dict[str, Any] = {"config": f"{cfg.get('config_key', cfg['name'])}@v{cfg.get('version', 1)}"}
    generation |= {
        k: params.get(k)
        for k in ("temperature", "top_p", "max_output_tokens", "thinking_budget")
        if params.get(k) is not None
    }
    generation |= options
    body = {
        "dataset_version": manifest["dataset"]["version"],
        "split": p["split"],
        "prompt": f"{manifest['prompt']['slug']}@v{manifest['prompt']['version']}",
        "num_shots": p.get("num_shots", 0),
        "sample_scope": scope,
        "evaluator": f"{manifest['evaluator']['name']}@{manifest['evaluator']['version']}",
    }
    # Generation params vary legitimately per model, so they are shown but not part of the key.
    return Conditions(**body, generation=generation, key=checksum(body)[:12])


class LeaderboardService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _latest_evals(self, dataset_id: Any | None = None, model_id: Any | None = None):
        """Latest completed evaluation of each run, joined with run/experiment/model/dataset."""
        latest = (
            select(
                EvaluationRun.id,
                func.row_number()
                .over(partition_by=EvaluationRun.run_id, order_by=EvaluationRun.created_at.desc())
                .label("rn"),
            )
            .where(EvaluationRun.status == EvaluationStatus.COMPLETED)
            .subquery()
        )
        stmt = (
            select(EvaluationRun, Run, Experiment, Model, Dataset)
            .join(latest, (latest.c.id == EvaluationRun.id) & (latest.c.rn == 1))
            .join(Run, Run.id == EvaluationRun.run_id)
            .join(Experiment, Experiment.id == Run.experiment_id)
            .join(Model, Model.id == Run.model_id)
            .join(Dataset, Dataset.slug == Experiment.manifest["dataset"]["slug"].astext)
            .order_by(EvaluationRun.created_at.desc())
        )
        if dataset_id is not None:
            stmt = stmt.where(Dataset.id == dataset_id)
        if model_id is not None:
            stmt = stmt.where(Model.id == model_id)
        return (await self.session.execute(stmt)).all()

    async def leaderboard(self, dataset_slug: str, *, all_runs: bool = False) -> Leaderboard:
        ds = await self.session.scalar(select(Dataset).where(Dataset.slug == dataset_slug))
        if ds is None:
            raise NotFoundError(f"Benchmark '{dataset_slug}' not found")
        rows = await self._latest_evals(dataset_id=ds.id)

        seen: set[Any] = set()
        entries: list[dict[str, Any]] = []
        for ev, run, exp, model, _ in rows:  # newest first → first per model wins
            if not all_runs and model.id in seen:
                continue
            seen.add(model.id)
            m = ev.metrics
            entries.append(
                {
                    "model": LeaderboardModel(
                        slug=model.slug,
                        display_name=model.display_name,
                        provider=model.provider,
                        model_type=str(model.model_type),
                        context_window=model.context_window,
                        input_price_per_mtok=float(model.input_price_per_mtok)
                        if model.input_price_per_mtok
                        else None,
                        output_price_per_mtok=float(model.output_price_per_mtok)
                        if model.output_price_per_mtok
                        else None,
                    ),
                    "run_id": run.id,
                    "experiment_id": exp.id,
                    "experiment_name": exp.name,
                    "score": _pct(m.get("accuracy")),
                    "ci95": [_pct(v) for v in m["ci95"]] if m.get("ci95") else None,
                    "macro_score": _pct(m.get("macro_accuracy")),
                    "coverage": m.get("coverage", 0.0),
                    "answered": m.get("answered", 0),
                    "planned": m.get("planned", 0),
                    "by_category": {
                        k: _pct(v.get("accuracy")) for k, v in (m.get("by_category") or {}).items()
                    },
                    "conditions": conditions_from_manifest(exp.manifest, str(run.id)),
                    "cost_usd": (m.get("usage") or {}).get("cost_usd"),
                    "avg_latency_ms": (m.get("usage") or {}).get("avg_latency_ms"),
                    "evaluated_at": ev.finished_at or ev.created_at,
                }
            )

        reference = Counter(e["conditions"].key for e in entries).most_common(1)
        ref_key = reference[0][0] if reference else None
        entries.sort(key=lambda e: (e["score"] is None, -(e["score"] or 0)))
        out_rows = [
            LeaderboardRow(rank=i + 1, comparable=e["conditions"].key == ref_key, **e)
            for i, e in enumerate(entries)
        ]
        top = out_rows[0] if out_rows else None
        return Leaderboard(
            benchmark=BenchmarkInfo(
                slug=ds.slug,
                name=ds.name,
                description=ds.description,
                category=ds.category,
                task_type=ds.task_type,
                num_models=len({r.model.slug for r in out_rows}),
                top_score=top.score if top else None,
                top_model=top.model.display_name if top else None,
            ),
            rows=out_rows,
            reference_conditions=ref_key,
        )

    async def benchmarks(self) -> list[BenchmarkInfo]:
        out = []
        for ds in (await self.session.scalars(select(Dataset).order_by(Dataset.name))).all():
            board = await self.leaderboard(ds.slug)
            out.append(board.benchmark)
        return out

    async def model_scores(self, model_slug: str) -> list[ModelScore]:
        model = await self.session.scalar(select(Model).where(Model.slug == model_slug))
        if model is None:
            raise NotFoundError(f"Model '{model_slug}' not found")
        rows = await self._latest_evals(model_id=model.id)
        return [
            ModelScore(
                benchmark=ds.slug,
                benchmark_name=ds.name,
                category=ds.category,
                score=_pct(ev.metrics.get("accuracy")),
                ci95=[_pct(v) for v in ev.metrics["ci95"]] if ev.metrics.get("ci95") else None,
                coverage=ev.metrics.get("coverage", 0.0),
                run_id=run.id,
                experiment_name=exp.name,
                conditions=conditions_from_manifest(exp.manifest, str(run.id)),
                evaluated_at=ev.finished_at or ev.created_at,
            )
            for ev, run, exp, _, ds in rows
        ]

    async def overview(self) -> Overview:
        async def count(stmt) -> int:
            return int(await self.session.scalar(stmt) or 0)

        return Overview(
            models=await count(select(func.count()).select_from(Model)),
            benchmarks=await count(select(func.count()).select_from(Dataset)),
            experiments=await count(select(func.count()).select_from(Experiment)),
            evaluated_runs=await count(
                select(func.count(func.distinct(EvaluationRun.run_id))).where(
                    EvaluationRun.status == EvaluationStatus.COMPLETED
                )
            ),
            samples_scored=await count(select(func.count()).select_from(SampleScore)),
        )
