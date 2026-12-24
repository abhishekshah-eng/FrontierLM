"""Read and edit external scores: the per-model ledger, sources, benchmarks, model links, manual rows."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.errors import NotFoundError, ValidationError
from frontierlm.modules.external_scores import keys
from frontierlm.modules.external_scores.config import discovered_key
from frontierlm.modules.external_scores.labs import LabIndex
from frontierlm.modules.external_scores.matching import ModelIndex
from frontierlm.modules.external_scores.models import (
    VERIFIED,
    ExternalBenchmark,
    ExternalCategory,
    ExternalLab,
    ExternalModel,
    ExternalScore,
    ExternalSource,
    ExternalSyncRun,
    MatchState,
    Provenance,
)
from frontierlm.modules.external_scores.schemas import (
    BenchmarkOut,
    BenchmarkPatch,
    BestRow,
    CategoryOut,
    ExternalModelOut,
    LabOut,
    LedgerGroup,
    LedgerOut,
    LedgerRow,
    LinkBody,
    ManualScoreIn,
    OurModelBrief,
    SourceBrief,
    SourceOut,
    SourcePatch,
    SyncRunOut,
)
from frontierlm.modules.registry.models import Model

MANUAL_SOURCE = "manual"
UNCATEGORIZED = LedgerGroup(key="uncategorized", label="Other benchmarks", rows=[])


def _lab_out(lab: ExternalLab | None) -> LabOut | None:
    return LabOut(key=lab.key, name=lab.name, logo=lab.logo, homepage=lab.homepage) if lab else None


def _brief(s: ExternalSource) -> SourceBrief:
    return SourceBrief(slug=s.slug, name=s.name, logo=s.logo, homepage=s.homepage)


def _bench_out(b: ExternalBenchmark, scores: int = 0) -> BenchmarkOut:
    return BenchmarkOut(
        id=b.id,
        key=b.key,
        name=b.name,
        category=b.category,
        unit=b.unit,
        lower_is_better=b.lower_is_better,
        description=b.description,
        url=b.url,
        ranking_weight=float(b.ranking_weight) if b.ranking_weight is not None else None,
        aliases=list(b.aliases or []),
        origin=b.origin,
        edited=b.edited,
        scores=scores,
    )


def _model_brief(m: Model | None) -> OurModelBrief | None:
    return OurModelBrief(slug=m.slug, display_name=m.display_name, provider=m.provider) if m else None


class ExternalService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---- sources -----------------------------------------------------------------------------
    async def sources(self) -> list[SourceOut]:
        counts = dict(
            (
                await self.session.execute(
                    select(ExternalScore.source_id, func.count()).group_by(ExternalScore.source_id)
                )
            ).all()
        )
        models = {
            sid: (total, linked)
            for sid, total, linked in (
                await self.session.execute(
                    select(
                        ExternalModel.source_id,
                        func.count(),
                        func.count(ExternalModel.model_id),
                    ).group_by(ExternalModel.source_id)
                )
            ).all()
        }
        rows = (await self.session.scalars(select(ExternalSource).order_by(ExternalSource.name))).all()
        out = []
        for s in rows:
            total, linked = models.get(s.id, (0, 0))
            nxt = None
            configured = keys.has_key(s)
            if s.enabled and configured and s.schedule_hours and s.connector != MANUAL_SOURCE:
                nxt = (
                    (s.last_sync_at + timedelta(hours=s.schedule_hours))
                    if s.last_sync_at
                    else datetime.now(UTC)
                )
            out.append(
                SourceOut(
                    id=s.id,
                    slug=s.slug,
                    name=s.name,
                    logo=s.logo,
                    homepage=s.homepage,
                    connector=s.connector,
                    description=s.description,
                    license=s.license,
                    citation=s.citation,
                    runner=s.runner,
                    default_provenance=s.default_provenance,
                    credential_ref=s.credential_ref,
                    credential_configured=configured,
                    credential_url=s.credential_url,
                    needs_key=keys.needs_key(s),
                    key_source=keys.key_source(s),
                    key_hint=await keys.hint(self.session, s),
                    enabled=s.enabled,
                    schedule_hours=s.schedule_hours,
                    origin=s.origin,
                    last_sync_at=s.last_sync_at,
                    last_status=s.last_status,
                    last_error=s.last_error,
                    last_stats=s.last_stats or {},
                    scores=counts.get(s.id, 0),
                    models=total,
                    linked_models=linked,
                    next_sync_at=nxt,
                )
            )
        return out

    async def source(self, slug: str) -> ExternalSource:
        s = await self.session.scalar(select(ExternalSource).where(ExternalSource.slug == slug))
        if s is None:
            raise NotFoundError(f"source '{slug}' not found")
        return s

    async def patch_source(self, slug: str, body: SourcePatch) -> ExternalSource:
        s = await self.source(slug)
        if body.enabled is not None:
            s.enabled = body.enabled
        if body.clear_schedule:
            s.schedule_hours = None
        elif body.schedule_hours is not None:
            s.schedule_hours = body.schedule_hours
        await self.session.flush()
        return s

    async def save_key(self, slug: str, value: str) -> ExternalSource:
        s = await self.source(slug)
        if s.connector == MANUAL_SOURCE:
            raise ValidationError("this source is entered by hand and uses no key")
        await keys.save(self.session, s, value)
        return s

    async def remove_key(self, slug: str) -> None:
        await keys.remove(self.session, await self.source(slug))

    async def runs(self, slug: str, limit: int = 20) -> list[SyncRunOut]:
        s = await self.source(slug)
        rows = (
            await self.session.scalars(
                select(ExternalSyncRun)
                .where(ExternalSyncRun.source_id == s.id)
                .order_by(ExternalSyncRun.created_at.desc())
                .limit(limit)
            )
        ).all()
        return [
            SyncRunOut(
                id=r.id,
                status=r.status,
                trigger=r.trigger,
                created_at=r.created_at,
                started_at=r.started_at,
                finished_at=r.finished_at,
                stats=r.stats or {},
                error=r.error,
            )
            for r in rows
        ]

    # ---- catalog -----------------------------------------------------------------------------
    async def categories(self) -> list[CategoryOut]:
        rows = (
            await self.session.scalars(select(ExternalCategory).order_by(ExternalCategory.position))
        ).all()
        return [CategoryOut(key=c.key, label=c.label, description=c.description) for c in rows]

    async def labs(self) -> list[LabOut]:
        rows = (await self.session.scalars(select(ExternalLab).order_by(ExternalLab.name))).all()
        return [lab for r in rows if (lab := _lab_out(r))]

    async def benchmarks(self, q: str | None = None, category: str | None = None) -> list[BenchmarkOut]:
        counts = dict(
            (
                await self.session.execute(
                    select(ExternalScore.benchmark_id, func.count()).group_by(ExternalScore.benchmark_id)
                )
            ).all()
        )
        stmt = select(ExternalBenchmark).order_by(ExternalBenchmark.name)
        if category == "uncategorized":
            stmt = stmt.where(ExternalBenchmark.category.is_(None))
        elif category:
            stmt = stmt.where(ExternalBenchmark.category == category)
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(ExternalBenchmark.name.ilike(like) | ExternalBenchmark.key.ilike(like))
        return [_bench_out(b, counts.get(b.id, 0)) for b in (await self.session.scalars(stmt)).all()]

    async def patch_benchmark(self, key: str, body: BenchmarkPatch) -> BenchmarkOut:
        b = await self.session.scalar(select(ExternalBenchmark).where(ExternalBenchmark.key == key))
        if b is None:
            raise NotFoundError(f"benchmark '{key}' not found")
        if body.category and not await self.session.get(ExternalCategory, body.category):
            raise ValidationError(f"unknown category '{body.category}'")
        if body.name is not None:
            b.name = body.name.strip()
        if body.clear_category:
            b.category = None
        elif body.category is not None:
            b.category = body.category
        if body.unit is not None:
            b.unit = body.unit.strip()
        if body.lower_is_better is not None:
            b.lower_is_better = body.lower_is_better
        if body.url is not None:
            b.url = body.url.strip() or None
        if body.clear_ranking_weight:
            b.ranking_weight = None
        elif body.ranking_weight is not None:
            b.ranking_weight = body.ranking_weight  # type: ignore[assignment]
        b.edited = True
        await self.session.flush()
        return _bench_out(b)

    # ---- model links -------------------------------------------------------------------------
    async def external_models(
        self,
        state: str | None,
        source: str | None,
        q: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[ExternalModelOut], int]:
        stmt = select(ExternalModel).options(
            selectinload(ExternalModel.source), selectinload(ExternalModel.model)
        )
        index = await ModelIndex.load(self.session)
        if source:
            stmt = stmt.join(ExternalSource).where(ExternalSource.slug == source)
        if q:
            like = f"%{q.strip()}%"
            stmt = stmt.where(ExternalModel.name.ilike(like) | ExternalModel.key.ilike(like))
        if state == "linked":
            stmt = stmt.where(ExternalModel.model_id.is_not(None))
        elif state == "ignored":
            stmt = stmt.where(ExternalModel.match == MatchState.IGNORED)
        elif state in ("unlinked", "suggested"):
            stmt = stmt.where(ExternalModel.model_id.is_(None), ExternalModel.match != MatchState.IGNORED)
        rows = list((await self.session.scalars(stmt.order_by(ExternalModel.name))).all())
        models = {m.id: m for m in (await self.session.scalars(select(Model))).all()}
        suggestion = {
            em.id: models.get(sid)
            for em in rows
            if em.model_id is None and (sid := index.suggest(em.key, em.name))
        }
        if state == "suggested":
            rows = [em for em in rows if suggestion.get(em.id)]
        total = len(rows)
        page = rows[offset : offset + limit]
        counts = dict(
            (
                await self.session.execute(
                    select(ExternalScore.external_model_id, func.count())
                    .where(ExternalScore.external_model_id.in_([em.id for em in page]))
                    .group_by(ExternalScore.external_model_id)
                )
            ).all()
        )
        return [
            ExternalModelOut(
                id=em.id,
                source=_brief(em.source),
                key=em.key,
                name=em.name,
                lab=em.lab,
                match=em.match,
                model=_model_brief(em.model),
                suggestion=_model_brief(suggestion.get(em.id)),
                scores=counts.get(em.id, 0),
            )
            for em in page
        ], total

    async def link(self, external_model_id: uuid.UUID, body: LinkBody) -> None:
        em = await self.session.get(ExternalModel, external_model_id)
        if em is None:
            raise NotFoundError("external model not found")
        if body.ignore:
            em.model_id, em.match = None, MatchState.IGNORED
        elif body.model_slug:
            model = await self.session.scalar(select(Model).where(Model.slug == body.model_slug))
            if model is None:
                raise NotFoundError(f"model '{body.model_slug}' not found")
            em.model_id, em.match = model.id, MatchState.MANUAL
        else:
            em.model_id, em.match = None, MatchState.NONE
        await self.session.flush()

    # ---- the ledger --------------------------------------------------------------------------
    async def ledger(self, slug: str) -> LedgerOut:
        model = await self.session.scalar(select(Model).where(Model.slug == slug))
        if model is None:
            raise NotFoundError(f"model '{slug}' not found")
        labs = await LabIndex.load(self.session)
        scores = (
            await self.session.scalars(
                select(ExternalScore)
                .join(ExternalModel, ExternalModel.id == ExternalScore.external_model_id)
                .where(ExternalModel.model_id == model.id)
                .options(
                    selectinload(ExternalScore.benchmark),
                    selectinload(ExternalScore.source),
                    selectinload(ExternalScore.external_model),
                )
            )
        ).all()
        best = await self._best_verified({s.benchmark_id for s in scores})
        cats = (
            await self.session.scalars(select(ExternalCategory).order_by(ExternalCategory.position))
        ).all()
        groups = {
            c.key: LedgerGroup(key=c.key, label=c.label, description=c.description, rows=[]) for c in cats
        }
        other = UNCATEGORIZED.model_copy(deep=True)
        lab_reported: list[LedgerRow] = []

        for s in scores:
            b = s.benchmark
            top = best.get(b.id)
            gap = None
            if top is not None:
                gap = round((s.value - top.value) if b.lower_is_better else (top.value - s.value), 6)
            weight = float(b.ranking_weight) if b.ranking_weight is not None else None
            runner_lab = (
                labs.find(s.runner) if s.provenance in (Provenance.LAB, Provenance.THIRD_PARTY) else None
            )
            row = LedgerRow(
                id=s.id,
                benchmark=_bench_out(b),
                value=s.value,
                stderr=s.stderr,
                setting=s.setting,
                provenance=s.provenance,
                runner=s.runner,
                runner_lab=_lab_out(runner_lab),
                source=_brief(s.source),
                source_url=s.source_url,
                source_label=s.source_label,
                notes=s.notes,
                as_of=s.as_of,
                external_name=s.external_model.name,
                best=top,
                gap=gap,
                counts=weight is not None and s.provenance in VERIFIED,
                weight=weight,
                editable=s.source.connector == MANUAL_SOURCE,
            )
            if s.provenance == Provenance.LAB:
                lab_reported.append(row)
            else:
                groups.get(b.category or "", other).rows.append(row)

        def order(r: LedgerRow) -> tuple[float, str]:
            return (-(r.weight or 0), r.benchmark.name.lower())

        out_groups = []
        for g in [*groups.values(), other]:
            if g.rows:
                g.rows.sort(key=order)
                out_groups.append(g)
        lab_reported.sort(
            key=lambda r: (-r.value if r.benchmark.unit == "%" else 0, r.benchmark.name.lower())
        )

        source_ids = {s.source_id for s in scores}
        all_sources = [s for s in await self.sources() if s.id in source_ids]
        pending = await self._pending_suggestions(model)
        return LedgerOut(
            model=OurModelBrief(slug=model.slug, display_name=model.display_name, provider=model.provider),
            lab=_lab_out(labs.find(model.provider)),
            results=len(scores),
            benchmarks=len({s.benchmark_id for s in scores}),
            sources=all_sources,
            last_synced_at=max((s.last_sync_at for s in all_sources if s.last_sync_at), default=None),
            groups=out_groups,
            lab_reported=lab_reported,
            pending_suggestions=pending,
        )

    async def _best_verified(self, benchmark_ids: set[uuid.UUID]) -> dict[uuid.UUID, BestRow]:
        if not benchmark_ids:
            return {}
        direction = case(
            (ExternalBenchmark.lower_is_better.is_(True), ExternalScore.value), else_=-ExternalScore.value
        )
        rows = (
            await self.session.execute(
                select(
                    ExternalScore.benchmark_id,
                    ExternalScore.value,
                    ExternalModel.name,
                    Model.slug,
                    Model.display_name,
                    ExternalSource.name,
                )
                .join(ExternalBenchmark, ExternalBenchmark.id == ExternalScore.benchmark_id)
                .join(ExternalModel, ExternalModel.id == ExternalScore.external_model_id)
                .join(ExternalSource, ExternalSource.id == ExternalScore.source_id)
                .outerjoin(Model, Model.id == ExternalModel.model_id)
                .where(ExternalScore.benchmark_id.in_(benchmark_ids), ExternalScore.provenance.in_(VERIFIED))
                .order_by(ExternalScore.benchmark_id, direction)
                .distinct(ExternalScore.benchmark_id)
            )
        ).all()
        return {
            bid: BestRow(value=value, model_name=our_name or ext_name, model_slug=our_slug, source=src)
            for bid, value, ext_name, our_slug, our_name, src in rows
        }

    async def _pending_suggestions(self, model: Model) -> int:
        index = await ModelIndex.load(self.session)
        rows = (
            await self.session.execute(
                select(ExternalModel.key, ExternalModel.name).where(
                    ExternalModel.model_id.is_(None), ExternalModel.match == MatchState.NONE
                )
            )
        ).all()
        return sum(1 for key, name in rows if index.suggest(key, name) == model.id)

    # ---- manual (lab-reported) rows ----------------------------------------------------------
    async def add_manual(self, body: ManualScoreIn) -> uuid.UUID:
        model = await self.session.scalar(select(Model).where(Model.slug == body.model_slug))
        if model is None:
            raise NotFoundError(f"model '{body.model_slug}' not found")
        source = await self.session.scalar(
            select(ExternalSource).where(ExternalSource.connector == MANUAL_SOURCE)
        )
        if source is None:
            raise ValidationError(
                "no source with connector 'manual' is configured (configs/external/sources)"
            )
        bench = await self._manual_benchmark(body, source)

        em = await self.session.scalar(
            select(ExternalModel).where(ExternalModel.source_id == source.id, ExternalModel.key == model.slug)
        )
        if em is None:
            em = ExternalModel(
                source_id=source.id,
                key=model.slug,
                name=model.display_name,
                lab=model.provider,
                model_id=model.id,
                match=MatchState.MANUAL,
            )
            self.session.add(em)
            await self.session.flush()

        labs = await LabIndex.load(self.session)
        lab = labs.find(model.provider)
        runner = (body.runner or "").strip() or (lab.name if lab else model.provider)
        existing = await self.session.scalar(
            select(ExternalScore).where(
                ExternalScore.source_id == source.id,
                ExternalScore.benchmark_id == bench.id,
                ExternalScore.external_model_id == em.id,
                ExternalScore.setting == body.setting.strip(),
            )
        )
        row = existing or ExternalScore(
            source_id=source.id, benchmark_id=bench.id, external_model_id=em.id, setting=body.setting.strip()
        )
        row.value, row.provenance, row.runner = body.value, body.provenance, runner
        row.source_url, row.source_label = str(body.source_url), (body.source_label or None)
        row.as_of, row.notes, row.raw = body.as_of, body.notes.strip(), {"entered": "ui"}
        row.last_seen_at = datetime.now(UTC)
        if existing is None:
            self.session.add(row)
        await self.session.flush()
        return row.id

    async def _manual_benchmark(self, body: ManualScoreIn, source: ExternalSource) -> ExternalBenchmark:
        if body.benchmark_key:
            b = await self.session.scalar(
                select(ExternalBenchmark).where(ExternalBenchmark.key == body.benchmark_key)
            )
            if b is None:
                raise NotFoundError(f"benchmark '{body.benchmark_key}' not found")
            return b
        name = (body.benchmark_name or "").strip()
        if not name:
            raise ValidationError("choose a benchmark or type the name of a new one")
        same = await self.session.scalar(
            select(ExternalBenchmark).where(func.lower(ExternalBenchmark.name) == name.lower())
        )
        if same:
            return same
        if body.category and not await self.session.get(ExternalCategory, body.category):
            raise ValidationError(f"unknown category '{body.category}'")
        b = ExternalBenchmark(
            key=discovered_key(source.slug, name),
            name=name,
            category=body.category,
            unit=body.unit.strip() or "%",
            lower_is_better=body.lower_is_better,
            origin="manual",
            aliases=[],
            edited=True,
        )
        self.session.add(b)
        await self.session.flush()
        return b

    async def delete_manual(self, score_id: uuid.UUID) -> None:
        row = await self.session.get(ExternalScore, score_id, options=[selectinload(ExternalScore.source)])
        if row is None:
            raise NotFoundError("score not found")
        if row.source.connector != MANUAL_SOURCE:
            raise ValidationError(
                "only scores entered by hand can be deleted; synced rows follow their source"
            )
        await self.session.delete(row)
        await self.session.flush()
