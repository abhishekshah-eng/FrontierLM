"""Loading configs into Postgres, and pulling a source's scores into the ledger tables."""

from __future__ import annotations

import fnmatch
import hashlib
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import delete, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.config import get_settings
from frontierlm.core.errors import NotFoundError, ValidationError
from frontierlm.core.logging import get_logger
from frontierlm.db.session import session_scope
from frontierlm.infra.queue import Queue, get_queue
from frontierlm.modules.external_scores import keys
from frontierlm.modules.external_scores.config import (
    ConfigError,
    discovered_key,
    humanize,
    parse_catalog,
    parse_source,
)
from frontierlm.modules.external_scores.connectors import CONNECTORS, FetchContext, Record
from frontierlm.modules.external_scores.connectors.base import split_model
from frontierlm.modules.external_scores.labs import LabIndex
from frontierlm.modules.external_scores.matching import auto_match
from frontierlm.modules.external_scores.models import (
    ExternalBenchmark,
    ExternalCategory,
    ExternalLab,
    ExternalModel,
    ExternalScore,
    ExternalSource,
    ExternalSyncRun,
    Provenance,
    SyncStatus,
)

log = get_logger(__name__)

MAX_RECORDS = 500_000
RAW_VALUE_CHARS = 300
STALE_RUN = timedelta(minutes=30)


# ---- configs (YAML → Postgres) ---------------------------------------------------------------
def resolve_external_dir() -> Path | None:
    s = get_settings()
    candidates = []
    if s.inference_configs_dir:
        candidates.append(Path(s.inference_configs_dir).parent / "external")
    candidates += [Path("configs/external"), Path("../configs/external")]
    return next((c for c in candidates if c.is_dir()), None)


@dataclass
class ConfigSyncResult:
    categories: int = 0
    benchmarks_created: int = 0
    benchmarks_updated: int = 0
    benchmarks_merged: int = 0
    sources_created: list[str] = field(default_factory=list)
    sources_updated: list[str] = field(default_factory=list)
    errors: dict[str, list[str]] = field(default_factory=dict)


async def sync_configs(session: AsyncSession, directory: Path) -> ConfigSyncResult:
    result = ConfigSyncResult()
    catalog_file = directory / "catalog.yaml"
    if catalog_file.is_file():
        try:
            await _sync_catalog(session, parse_catalog(catalog_file.read_text("utf-8")), result)
        except ConfigError as exc:
            result.errors[catalog_file.name] = exc.errors
    for f in sorted((directory / "sources").glob("*.y*ml")):
        text = f.read_text("utf-8")
        try:
            spec = parse_source(text)
        except ConfigError as exc:
            result.errors[f.name] = exc.errors
            continue
        await _upsert_source(session, spec, f"repo:configs/external/sources/{f.name}", text, result)
    await session.flush()
    return result


async def _sync_catalog(session: AsyncSession, catalog: Any, result: ConfigSyncResult) -> None:
    keep = set()
    for pos, c in enumerate(catalog.categories):
        keep.add(c.key)
        row = await session.get(ExternalCategory, c.key)
        if row is None:
            session.add(ExternalCategory(key=c.key, label=c.label, position=pos, description=c.description))
        else:
            row.label, row.position, row.description = c.label, pos, c.description
        result.categories += 1
    await session.flush()
    if keep:
        await session.execute(delete(ExternalCategory).where(ExternalCategory.key.not_in(keep)))

    lab_keys = set()
    for lab in catalog.labs:
        lab_keys.add(lab.key)
        lab_row = await session.get(ExternalLab, lab.key)
        if lab_row is None:
            session.add(ExternalLab(**lab.model_dump()))
        else:
            for k, v in lab.model_dump(exclude={"key"}).items():
                setattr(lab_row, k, v)
    if lab_keys:
        await session.execute(delete(ExternalLab).where(ExternalLab.key.not_in(lab_keys)))
    await session.flush()

    for b in catalog.benchmarks:
        bench = await session.scalar(select(ExternalBenchmark).where(ExternalBenchmark.key == b.key))
        fields = {
            "name": b.name,
            "category": b.category,
            "unit": b.unit,
            "lower_is_better": b.lower_is_better,
            "url": b.url,
            "description": b.description,
            "ranking_weight": b.ranking_weight,
        }
        if bench is None:
            bench = ExternalBenchmark(key=b.key, origin="catalog", aliases=b.aliases, **fields)
            session.add(bench)
            result.benchmarks_created += 1
        else:
            if not bench.edited:  # a person's edits in the UI win over the catalog
                for k, v in fields.items():
                    setattr(bench, k, v)
            bench.aliases = sorted(set(bench.aliases or []) | set(b.aliases))
            bench.origin = "catalog"
            result.benchmarks_updated += 1
        await session.flush()
        for alias in b.aliases:
            result.benchmarks_merged += await _merge_discovered(
                session, discovered_key(*alias.split(":", 1)), bench
            )


async def _merge_discovered(session: AsyncSession, key: str, into: ExternalBenchmark) -> int:
    """A benchmark first seen under a source's own key now has a catalog entry: move its scores."""
    old = await session.scalar(select(ExternalBenchmark).where(ExternalBenchmark.key == key))
    if old is None or old.id == into.id:
        return 0
    existing = {
        (s.source_id, s.external_model_id, s.setting)
        for s in (
            await session.scalars(select(ExternalScore).where(ExternalScore.benchmark_id == into.id))
        ).all()
    }
    for s in (await session.scalars(select(ExternalScore).where(ExternalScore.benchmark_id == old.id))).all():
        if (s.source_id, s.external_model_id, s.setting) in existing:
            await session.delete(s)
        else:
            s.benchmark_id = into.id
    await session.flush()
    await session.delete(old)
    await session.flush()
    return 1


async def _upsert_source(
    session: AsyncSession, spec: Any, origin: str, text: str, result: ConfigSyncResult
) -> None:
    checksum = hashlib.sha256(text.encode()).hexdigest()
    row = await session.scalar(select(ExternalSource).where(ExternalSource.slug == spec.slug))
    fields = {
        "name": spec.name,
        "connector": spec.connector,
        "config": spec.config,
        "credential_ref": spec.credential_env,
        "credential_url": spec.credential_url,
        "homepage": spec.homepage,
        "logo": spec.logo,
        "license": spec.license,
        "citation": spec.citation.strip(),
        "description": spec.description.strip(),
        "default_provenance": spec.provenance,
        "runner": spec.runner,
        "origin": origin,
        "checksum": checksum,
    }
    if row is None:
        # enabled / schedule come from the file only once; afterwards they are managed in the UI
        session.add(
            ExternalSource(slug=spec.slug, enabled=spec.enabled, schedule_hours=spec.schedule_hours, **fields)
        )
        result.sources_created.append(spec.slug)
    elif row.checksum != checksum:
        for k, v in fields.items():
            setattr(row, k, v)
        result.sources_updated.append(spec.slug)


# ---- pulling a source ------------------------------------------------------------------------
def _scale_group(records: list[Record], unit: str | None) -> tuple[float, str]:
    """Multiplier and unit for one benchmark's records from one source.

    'auto' turns fractions into percentages when every value lies in [0, 1] and the benchmark is
    (or may be) a percentage; an explicit number always wins.
    """
    explicit = next((r.scale for r in records if r.scale not in (None, "auto")), None)
    if explicit is not None:
        return float(explicit), unit or records[0].unit or "%"
    values = [r.value for r in records]
    fraction = all(0 <= v <= 1 for v in values) and any(v > 0 for v in values)
    chosen = unit or records[0].unit
    if fraction and chosen in (None, "%"):
        return 100.0, "%"
    return 1.0, chosen or ("%" if all(0 <= v <= 100 for v in values) else "score")


def _better(a: float, b: float, lower: bool) -> bool:
    return a < b if lower else a > b


def _clip_raw(raw: dict[str, Any]) -> dict[str, Any]:
    return {k: (v[:RAW_VALUE_CHARS] if isinstance(v, str) else v) for k, v in list(raw.items())[:60]}


async def _alias_map(session: AsyncSession) -> dict[str, ExternalBenchmark]:
    out: dict[str, ExternalBenchmark] = {}
    for b in (await session.scalars(select(ExternalBenchmark))).all():
        out[b.key] = b
        for a in b.aliases or []:
            out[a] = b
    for b in (await session.scalars(select(ExternalBenchmark))).all():
        out.setdefault(name_key(b.name), b)
    return out


def name_key(name: str) -> str:
    """'Terminal-Bench 4.1' and 'Terminal Bench 4.1' are one benchmark, whoever published it."""
    return "name:" + re.sub(r"[^a-z0-9.]+", "", name.lower().replace("τ", "tau"))


async def run_sync(run_id: uuid.UUID, http: httpx.AsyncClient | None = None) -> None:
    """Execute one queued sync run (worker entry point). Safe to call twice: a finished run is skipped."""
    async with session_scope() as session:
        run = await session.get(ExternalSyncRun, run_id, with_for_update=True)
        if run is None or run.status in (SyncStatus.SUCCEEDED, SyncStatus.FAILED):
            return
        source = await session.get(ExternalSource, run.source_id)
        if source is None:
            return
        run.status, run.started_at = SyncStatus.RUNNING, datetime.now(UTC)
        source.last_status = SyncStatus.RUNNING
    own = http is None
    client = http or httpx.AsyncClient(timeout=httpx.Timeout(120, connect=30), follow_redirects=True)
    try:
        stats = await _pull(run_id, client)
    except Exception as exc:  # recorded on the run and the source; never crashes the worker
        message = _failure_message(exc)
        log.warning("external.sync_failed", run_id=str(run_id), error=message[:500])
        async with session_scope() as session:
            run = await session.get(ExternalSyncRun, run_id)
            if run:
                run.status, run.error, run.finished_at = SyncStatus.FAILED, message[:2000], datetime.now(UTC)
                source = await session.get(ExternalSource, run.source_id)
                if source:
                    source.last_status, source.last_error = SyncStatus.FAILED, message[:2000]
                    source.last_sync_at = run.finished_at
        return
    finally:
        if own:
            await client.aclose()
    log.info(
        "external.sync_done", run_id=str(run_id), **{k: v for k, v in stats.items() if isinstance(v, int)}
    )


def _failure_message(exc: Exception) -> str:
    """What went wrong, in words a person can act on."""
    if isinstance(exc, ValidationError | ConfigError):
        return str(exc)
    if isinstance(exc, httpx.TransportError):
        try:
            host = exc.request.url.host
        except RuntimeError:
            host = "the source"
        why = (
            "the connection timed out" if isinstance(exc, httpx.TimeoutException) else "the connection failed"
        )
        detail = f" ({exc})" if str(exc) else ""
        return (
            f"couldn't reach {host}: {why} after several tries{detail}; it will be retried on the next sync"
        )
    return f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__


async def _pull(run_id: uuid.UUID, http: httpx.AsyncClient) -> dict[str, Any]:
    async with session_scope() as session:
        run = await session.get(ExternalSyncRun, run_id)
        assert run is not None
        source = await session.get(ExternalSource, run.source_id)
        assert source is not None
        connector_cls = CONNECTORS.get(source.connector)
        if connector_cls is None:
            raise ValidationError(f"unknown connector '{source.connector}'")
        settings = connector_cls.Settings.model_validate(source.config)
        api_key = await keys.api_key(session, source)
        if source.credential_ref and not api_key:
            raise ValidationError(
                f"{source.name} needs an API key: add one on the Benchmark sources page "
                f"(or set {source.credential_ref} in .env)"
            )
        labs = await LabIndex.load(session)
        ctx = FetchContext(
            http=http,
            source_slug=source.slug,
            api_key=api_key,
            is_model=lambda name: labs.of_model(name) is not None,
        )

        records: list[Record] = []
        async for rec in connector_cls().fetch(settings, ctx):
            if settings.model_pattern:
                split_model(rec, settings.model_pattern)
            if any(fnmatch.fnmatchcase(rec.model_name, p) for p in settings.skip_models):
                continue
            if not rec.lab and (lab := labs.of_model(rec.model_name)):
                rec.lab = lab.name
            if settings.reported_by:
                labs.credit(rec, settings.reported_by)
            records.append(rec)
            if len(records) > MAX_RECORDS:
                raise ValidationError(f"more than {MAX_RECORDS:,} results; narrow the source config")

        started = run.started_at or datetime.now(UTC)
        stats = await _store(session, source, records, started, keep_missing=settings.keep_missing)
        stats["linked_models"] = await auto_match(session, source.id)
        run.status, run.finished_at, run.stats = SyncStatus.SUCCEEDED, datetime.now(UTC), stats
        source.last_status, source.last_error = SyncStatus.SUCCEEDED, None
        source.last_sync_at, source.last_stats = run.finished_at, stats
        return stats


async def _store(
    session: AsyncSession,
    source: ExternalSource,
    records: list[Record],
    started: datetime,
    *,
    keep_missing: bool = False,
) -> dict[str, Any]:
    aliases = await _alias_map(session)
    labs = await LabIndex.load(session)
    for r in records:
        if r.provenance != Provenance.THIRD_PARTY:  # a lab's chart of another lab's model stays so
            labs.classify(r)
    by_bench: dict[str, list[Record]] = defaultdict(list)
    for r in records:
        by_bench[r.benchmark_key].append(r)

    new_benchmarks = 0
    bench_ids: dict[str, uuid.UUID] = {}
    lower: dict[str, bool] = {}
    for key, recs in by_bench.items():
        bench = (
            aliases.get(f"{source.slug}:{key}")
            or aliases.get(discovered_key(source.slug, key))
            or aliases.get(name_key(next((r.benchmark_name for r in recs if r.benchmark_name), None) or key))
        )
        mult, unit = _scale_group(recs, bench.unit if bench else None)
        if bench is None:
            bench = ExternalBenchmark(
                key=discovered_key(source.slug, key),
                name=next((r.benchmark_name for r in recs if r.benchmark_name), None) or humanize(key),
                unit=unit,
                origin="discovered",
                aliases=[f"{source.slug}:{key}"],
            )
            session.add(bench)
            await session.flush()
            aliases[bench.key] = bench
            new_benchmarks += 1
        for r in recs:
            r.value = round(r.value * mult, 6)
            if r.stderr is not None:
                r.stderr = round(r.stderr * mult, 6)
        bench_ids[key] = bench.id
        lower[key] = bench.lower_is_better

    # models
    now = datetime.now(UTC)
    model_rows: dict[str, Record] = {}
    for r in records:
        model_rows.setdefault(r.model_key, r)
    for chunk in _chunks(list(model_rows.values()), 1000):
        stmt = insert(ExternalModel).values(
            [
                {
                    "id": uuid.uuid4(),
                    "source_id": source.id,
                    "key": r.model_key[:300],
                    "name": r.model_name[:300],
                    "lab": (r.lab or None) and r.lab[:200],
                    "last_seen_at": now,
                }
                for r in chunk
            ]
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["source_id", "key"],
                set_={
                    "name": stmt.excluded.name,
                    "lab": stmt.excluded.lab,
                    "last_seen_at": now,
                    "updated_at": now,
                },
            )
        )
    model_ids = dict(
        (
            await session.execute(
                select(ExternalModel.key, ExternalModel.id).where(ExternalModel.source_id == source.id)
            )
        ).all()
    )

    # scores: one per (benchmark, model, setting); duplicates keep the better value
    best: dict[tuple[uuid.UUID, uuid.UUID, str], Record] = {}
    for r in records:
        k = (bench_ids[r.benchmark_key], model_ids[r.model_key[:300]], r.setting[:300])
        if k not in best or _better(r.value, best[k].value, lower[r.benchmark_key]):
            best[k] = r
    for chunk in _chunks(list(best.items()), 1000):
        stmt = insert(ExternalScore).values(
            [
                {
                    "id": uuid.uuid4(),
                    "source_id": source.id,
                    "benchmark_id": b,
                    "external_model_id": m,
                    "setting": s,
                    "value": r.value,
                    "stderr": r.stderr,
                    "provenance": (r.provenance or source.default_provenance).value,
                    "runner": r.runner if r.runner is not None else source.runner,
                    "source_url": _clip(r.source_url or source.homepage, 1000),
                    "source_label": r.source_label and r.source_label[:300],
                    "notes": r.notes[:2000],
                    "as_of": r.as_of,
                    "raw": _clip_raw(r.raw),
                    "last_seen_at": now,
                }
                for (b, m, s), r in chunk
            ]
        )
        cols = (
            "value",
            "stderr",
            "provenance",
            "runner",
            "source_url",
            "source_label",
            "notes",
            "as_of",
            "raw",
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["source_id", "benchmark_id", "external_model_id", "setting"],
                set_={**{c: getattr(stmt.excluded, c) for c in cols}, "last_seen_at": now, "updated_at": now},
            )
        )
    # rows the source no longer publishes are removed (the source is the record of truth),
    # unless it only shows its latest (a lab's model page): then older rows stay, dated
    removed = None
    if not keep_missing:
        removed = await session.execute(
            delete(ExternalScore).where(
                ExternalScore.source_id == source.id,
                or_(ExternalScore.last_seen_at.is_(None), ExternalScore.last_seen_at < started),
            )
        )
    await session.flush()
    return {
        "records": len(records),
        "scores": len(best),
        "benchmarks": len(by_bench),
        "new_benchmarks": new_benchmarks,
        "models": len(model_rows),
        "removed": (getattr(removed, "rowcount", 0) or 0) if removed is not None else 0,
    }


def _clip(text: str | None, n: int) -> str | None:
    return text[:n] if text else None


def _chunks(items: list[Any], n: int) -> list[list[Any]]:
    return [items[i : i + n] for i in range(0, len(items), n)]


# ---- scheduling ------------------------------------------------------------------------------
async def queue_sync(session: AsyncSession, source: ExternalSource, trigger: str) -> ExternalSyncRun:
    if source.connector == "manual":
        raise ValidationError("this source holds scores entered by hand; there is nothing to fetch")
    active = await session.scalar(
        select(ExternalSyncRun).where(
            ExternalSyncRun.source_id == source.id,
            ExternalSyncRun.status.in_([SyncStatus.QUEUED, SyncStatus.RUNNING]),
            ExternalSyncRun.created_at > datetime.now(UTC) - STALE_RUN,
        )
    )
    if active:
        return active
    run = ExternalSyncRun(source_id=source.id, trigger=trigger)
    session.add(run)
    source.last_status = SyncStatus.QUEUED
    await session.flush()
    return run


async def dispatch(run_id: uuid.UUID) -> None:
    await get_queue(Queue.CONTROL).publish({"type": "sync_external_source", "run_id": str(run_id)})


async def schedule_due() -> int:
    """Queue every enabled source whose schedule has come round (called by the control worker)."""
    now = datetime.now(UTC)
    queued: list[uuid.UUID] = []
    async with session_scope() as session:
        sources = (
            await session.scalars(
                select(ExternalSource).where(
                    ExternalSource.enabled.is_(True),
                    ExternalSource.schedule_hours.is_not(None),
                    ExternalSource.connector != "manual",
                )
            )
        ).all()
        for s in sources:
            assert s.schedule_hours is not None
            if s.last_sync_at and s.last_sync_at > now - timedelta(hours=s.schedule_hours):
                continue
            if not keys.has_key(s):
                continue  # waits for its key; the UI says so
            run = await queue_sync(session, s, "schedule")
            if run.status == SyncStatus.QUEUED:
                queued.append(run.id)
        # runs left behind by a crashed worker
        await session.execute(
            update(ExternalSyncRun)
            .where(
                ExternalSyncRun.status.in_([SyncStatus.QUEUED, SyncStatus.RUNNING]),
                ExternalSyncRun.created_at < now - STALE_RUN,
            )
            .values(status=SyncStatus.FAILED, error="did not finish (worker stopped?)", finished_at=now)
        )
    for rid in queued:
        await dispatch(rid)
    return len(queued)


async def get_source(session: AsyncSession, slug: str) -> ExternalSource:
    s = await session.scalar(select(ExternalSource).where(ExternalSource.slug == slug))
    if s is None:
        raise NotFoundError(f"source '{slug}' not found")
    return s


__all__ = ["dispatch", "get_source", "queue_sync", "run_sync", "schedule_due", "sync_configs"]
