"""FrontierLM command-line interface."""

from __future__ import annotations

import asyncio
import json

import typer

from frontierlm.core.logging import configure_logging
from frontierlm.infra.queue import Queue

app = typer.Typer(help="FrontierLM benchmarking platform", no_args_is_help=True)
dataset_app = typer.Typer(help="Dataset management", no_args_is_help=True)
app.add_typer(dataset_app, name="dataset")


@app.command()
def api(host: str = "0.0.0.0", port: int = 8000, reload: bool = False) -> None:
    """Run the REST API server."""
    import uvicorn

    uvicorn.run("frontierlm.main:app", host=host, port=port, reload=reload, log_config=None)


@app.command()
def worker(
    queues: str = typer.Option("control,inference,evaluation", help="Comma-separated queues"),
    concurrency: int | None = typer.Option(None, help="Concurrent jobs (default WORKER_CONCURRENCY)"),
    metrics_port: int | None = typer.Option(None, envvar="WORKER_METRICS_PORT"),
) -> None:
    """Run a queue worker."""
    from frontierlm.workers.runner import run_worker

    run_worker([Queue(q.strip()) for q in queues.split(",") if q.strip()], concurrency, metrics_port)


@app.command()
def seed() -> None:
    """Seed prompts, Gemini models/deployments and default inference configs (idempotent)."""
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
