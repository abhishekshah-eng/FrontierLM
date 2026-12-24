"""FrontierLM command-line interface."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer

from frontierlm.core.logging import configure_logging
from frontierlm.infra.queue import Queue

app = typer.Typer(help="FrontierLM benchmarking platform", no_args_is_help=True)
dataset_app = typer.Typer(help="Dataset management", no_args_is_help=True)
app.add_typer(dataset_app, name="dataset")
configs_app = typer.Typer(help="YAML inference configs (<model-id>--<variant>.yaml)", no_args_is_help=True)
app.add_typer(configs_app, name="configs")
external_app = typer.Typer(help="Results published by others (configs/external)", no_args_is_help=True)
app.add_typer(external_app, name="external")


def _read_configs(directory: Path) -> list[tuple[str, str]]:
    files = sorted([*directory.glob("*.yaml"), *directory.glob("*.yml")])
    return [(f.name, f.read_text(encoding="utf-8")) for f in files]


def _configs_dir(path: str | None) -> Path:
    from frontierlm.core.config import get_settings

    resolved = path or get_settings().resolve_configs_dir()
    if not resolved or not Path(resolved).is_dir():
        raise typer.BadParameter(f"config directory not found: {resolved or 'configs/inference'}")
    return Path(resolved)


@configs_app.command("validate")
def configs_validate(path: str | None = typer.Argument(None, help="Directory of YAML configs")) -> None:
    """Offline checks (schema, naming convention, provider options). Used in CI."""
    from frontierlm.modules.inference_configs.parser import ConfigError, parse_spec
    from frontierlm.modules.inference_configs.service import validate_file_name
    from frontierlm.modules.inference_configs.validation import validate_provider_options

    documents = _read_configs(_configs_dir(path))
    failed = 0
    for file_name, text in documents:
        try:
            spec = parse_spec(text)
            _, errors = validate_provider_options(spec)
            errors += validate_file_name(file_name, spec)
        except ConfigError as exc:
            errors = exc.errors
        if errors:
            failed += 1
            typer.secho(f"✗ {file_name}", fg="red")
            for e in errors:
                typer.echo(f"    {e}")
        else:
            typer.secho(f"✓ {file_name}", fg="green")
    typer.echo(f"{len(documents) - failed}/{len(documents)} valid")
    raise typer.Exit(1 if failed else 0)


@configs_app.command("sync")
def configs_sync(
    path: str | None = typer.Argument(None, help="Directory of YAML configs"),
    strict: bool = typer.Option(False, help="Exit non-zero if any file is invalid"),
) -> None:
    """Load YAML configs into Postgres. Changed files become a new version; unchanged are skipped."""
    from frontierlm.db.session import session_scope
    from frontierlm.modules.inference_configs.service import InferenceConfigService

    documents = _read_configs(_configs_dir(path))

    async def _run() -> list:
        async with session_scope() as session:
            return await InferenceConfigService(session).sync_documents(documents)

    configure_logging()
    items = asyncio.run(_run())
    for item in items:
        if item.status == "error":
            typer.secho(f"✗ {item.file}", fg="red")
            for e in item.errors or []:
                typer.echo(f"    {e}")
        else:
            mark = "+" if item.status == "created" else "="
            typer.secho(
                f"{mark} {item.config_key} v{item.version} ({item.status})",
                fg="green" if mark == "+" else None,
            )
    errors = sum(1 for i in items if i.status == "error")
    created = sum(1 for i in items if i.status == "created")
    typer.echo(f"{len(items)} files · {created} new versions · {errors} errors")
    if strict and errors:
        raise typer.Exit(1)


def _external_dir(path: str | None) -> Path:
    from frontierlm.modules.external_scores.sync import resolve_external_dir

    resolved = Path(path) if path else resolve_external_dir()
    if not resolved or not resolved.is_dir():
        raise typer.BadParameter(f"directory not found: {resolved or 'configs/external'}")
    return resolved


@external_app.command("validate")
def external_validate(path: str | None = typer.Argument(None, help="configs/external directory")) -> None:
    """Offline checks of catalog.yaml and sources/*.yaml. Used in CI."""
    from frontierlm.modules.external_scores.config import ConfigError, parse_catalog, parse_source

    directory = _external_dir(path)
    files = [directory / "catalog.yaml", *sorted((directory / "sources").glob("*.y*ml"))]
    failed = 0
    for f in files:
        if not f.is_file():
            continue
        try:
            (parse_catalog if f.name == "catalog.yaml" else parse_source)(f.read_text("utf-8"))
            typer.secho(f"✓ {f.name}", fg="green")
        except ConfigError as exc:
            failed += 1
            typer.secho(f"✗ {f.name}", fg="red")
            for e in exc.errors:
                typer.echo(f"    {e}")
    raise typer.Exit(1 if failed else 0)


@external_app.command("load")
def external_load(
    path: str | None = typer.Argument(None, help="configs/external directory"),
    strict: bool = typer.Option(False, help="Exit non-zero if any file is invalid"),
) -> None:
    """Load the catalog and source configs into Postgres (idempotent)."""
    from frontierlm.db.session import session_scope
    from frontierlm.modules.external_scores.sync import sync_configs

    directory = _external_dir(path)

    async def _run():  # type: ignore[no-untyped-def]
        async with session_scope() as session:
            return await sync_configs(session, directory)

    configure_logging()
    res = asyncio.run(_run())
    typer.echo(
        f"{res.categories} categories · {res.benchmarks_created} new / {res.benchmarks_updated} updated "
        f"benchmarks · {res.benchmarks_merged} merged · sources +{len(res.sources_created)} "
        f"~{len(res.sources_updated)}"
    )
    for name, errors in res.errors.items():
        typer.secho(f"✗ {name}", fg="red")
        for e in errors:
            typer.echo(f"    {e}")
    if strict and res.errors:
        raise typer.Exit(1)


@external_app.command("sync")
def external_sync(slug: str = typer.Argument(..., help="Source slug, or all")) -> None:
    """Fetch a source now, in this process (no worker needed)."""
    from sqlalchemy import select

    from frontierlm.db.session import session_scope
    from frontierlm.modules.external_scores.models import ExternalSource, ExternalSyncRun
    from frontierlm.modules.external_scores.sync import get_source, queue_sync, run_sync

    async def _run() -> list[ExternalSyncRun]:
        async with session_scope() as session:
            if slug == "all":
                sources = (
                    await session.scalars(
                        select(ExternalSource).where(
                            ExternalSource.enabled.is_(True), ExternalSource.connector != "manual"
                        )
                    )
                ).all()
            else:
                sources = [await get_source(session, slug)]
            ids = [(await queue_sync(session, s, "cli")).id for s in sources]
        for rid in ids:
            await run_sync(rid)
        async with session_scope() as session:
            return [r for rid in ids if (r := await session.get(ExternalSyncRun, rid))]

    configure_logging()
    for run in asyncio.run(_run()):
        ok = run.status == "succeeded"
        typer.secho(f"{'✓' if ok else '✗'} {run.source_id} {run.status}", fg="green" if ok else "red")
        typer.echo(f"    {run.error}" if run.error else f"    {run.stats}")


@app.command()
def api(host: str = "0.0.0.0", port: int = 8000, reload: bool = False) -> None:
    """Run the REST API server."""
    import uvicorn

    uvicorn.run("frontierlm.main:app", host=host, port=port, reload=reload, log_config=None)


@app.command()
def worker(
    queues: str = typer.Option("control,inference,evaluation,ingest", help="Comma-separated queues"),
    concurrency: int | None = typer.Option(None, help="Concurrent jobs (default WORKER_CONCURRENCY)"),
    metrics_port: int | None = typer.Option(None, envvar="WORKER_METRICS_PORT"),
) -> None:
    """Run a queue worker."""
    from frontierlm.workers.runner import run_worker

    run_worker([Queue(q.strip()) for q in queues.split(",") if q.strip()], concurrency, metrics_port)


@app.command()
def seed() -> None:
    """Seed prompts, Gemini models/deployments and the mock baseline (idempotent)."""
    from frontierlm.db.session import session_scope
    from frontierlm.seed import seed as run_seed

    async def _run() -> None:
        async with session_scope() as session:
            await run_seed(session)

    configure_logging()
    asyncio.run(_run())
    typer.echo("Seed complete.")


@dataset_app.command("import")
def dataset_import(
    loader: str = typer.Argument(..., help="Loader slug, e.g. mmlu"),
    revision: str | None = typer.Option(None, help="Pin a source revision (git sha)"),
) -> None:
    """Import a public dataset synchronously (no worker needed)."""
    from frontierlm.db.session import session_scope
    from frontierlm.modules.datasets.models import DatasetVersion
    from frontierlm.modules.datasets.service import DatasetService

    async def _run() -> None:
        options = {"revision": revision} if revision else {}
        async with session_scope() as session:
            svc = DatasetService(session)
            ds = await svc.ensure_dataset(loader)
            dv = DatasetVersion(
                dataset_id=ds.id, version=await svc.repo.next_version_number(ds.id), import_options=options
            )
            session.add(dv)
            await session.flush()
            version_id = dv.id
        async with session_scope() as session:
            result = await DatasetService(session).run_import(version_id)
            typer.echo(
                json.dumps(
                    {
                        "dataset": loader,
                        "version": result.version,
                        "status": str(result.status),
                        "samples": result.num_samples,
                        "splits": result.splits,
                        "checksum": result.checksum,
                        "error": result.error,
                    },
                    indent=2,
                )
            )

    configure_logging()
    asyncio.run(_run())


if __name__ == "__main__":
    app()
