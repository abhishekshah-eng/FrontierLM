"""Queue workers: Redis Streams consumer loops with bounded concurrency and graceful shutdown.

frontierlm worker --queues inference          # scale horizontally for throughput
frontierlm worker --queues control,evaluation # planning, imports, scoring, reconciliation
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import socket
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from prometheus_client import start_http_server

from frontierlm.core.config import get_settings
from frontierlm.core.logging import configure_logging, get_logger
from frontierlm.db.session import get_engine, session_scope
from frontierlm.infra import metrics
from frontierlm.infra.queue import Message, Queue, StreamQueue, get_queue
from frontierlm.modules.dataset_imports.inspector import inspect_import
from frontierlm.modules.dataset_imports.pipeline import ImportPipeline
from frontierlm.modules.dataset_imports.reconcile import reconcile_imports
from frontierlm.modules.datasets.service import DatasetService
from frontierlm.modules.evaluation.service import run_evaluation
from frontierlm.modules.gpu.installs import run_install
from frontierlm.modules.gpu.model_store import run_download
from frontierlm.modules.gpu.service import run_machine_check
from frontierlm.modules.inference.executor import JobExecutor
from frontierlm.modules.inference.orchestrator import plan_run, reconcile

log = get_logger(__name__)
Handler = Callable[[dict[str, Any]], Awaitable[None]]


class Worker:
    def __init__(self, queues: list[Queue], concurrency: int | None = None) -> None:
        self.settings = get_settings()
        self.queues = queues
        self.concurrency = concurrency or self.settings.worker_concurrency
        self.consumer = f"{socket.gethostname()}-{os.getpid()}"
        self._stop = asyncio.Event()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.provider_timeout_seconds, connect=15.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=50),
        )
        self.executor = JobExecutor(self.consumer, self._http)

    # ---- handlers -----------------------------------------------------------------------
    async def _handle_control(self, payload: dict[str, Any]) -> None:
        kind = payload.get("type")
        if kind == "import_dataset":
            async with session_scope() as session:
                await DatasetService(session).run_import(uuid.UUID(payload["dataset_version_id"]))
        elif kind == "plan_run":
            run_id = uuid.UUID(payload["run_id"])
            self.executor.forget_run(run_id)
            await plan_run(run_id)
        else:
            log.warning("worker.unknown_control_message", payload=payload)

    async def _handle_inference(self, payload: dict[str, Any]) -> None:
        await self.executor.execute(uuid.UUID(payload["job_id"]))

    async def _handle_evaluation(self, payload: dict[str, Any]) -> None:
        await run_evaluation(uuid.UUID(payload["evaluation_run_id"]))

    async def _handle_ingest(self, payload: dict[str, Any]) -> None:
        import_id = uuid.UUID(payload["import_id"])
        if payload.get("type") == "inspect_import":
            await inspect_import(import_id)
        elif payload.get("type") == "run_import":
            await ImportPipeline(import_id, self.consumer).run()
        else:
            log.warning("worker.unknown_ingest_message", payload=payload)

    async def _handle_gpu(self, payload: dict[str, Any]) -> None:
        if payload.get("type") == "machine_check":
            await run_machine_check(uuid.UUID(payload["check_id"]))
        elif payload.get("type") == "install_vllm":
            await run_install(uuid.UUID(payload["install_id"]))
        elif payload.get("type") == "download_model":
            await run_download(uuid.UUID(payload["model_id"]))
        else:
            log.warning("worker.unknown_gpu_message", payload=payload)

    def _handler(self, queue: Queue) -> Handler:
        return {
            Queue.CONTROL: self._handle_control,
            Queue.INFERENCE: self._handle_inference,
            Queue.EVALUATION: self._handle_evaluation,
            Queue.INGEST: self._handle_ingest,
            Queue.GPU: self._handle_gpu,
        }[queue]

    # ---- loops ---------------------------------------------------------------------------
    async def _process(self, q: StreamQueue, handler: Handler, msg: Message, sem: asyncio.Semaphore) -> None:
        gauge = metrics.WORKER_INFLIGHT.labels(q.queue.value)
        gauge.inc()
        try:
            await handler(msg.payload)
        except Exception:
            # State lives in Postgres; the reconciler re-dispatches anything left open.
            log.exception("worker.handler_failed", queue=q.queue.value, payload=msg.payload)
        finally:
            await q.ack(msg.id)
            gauge.dec()
            sem.release()

    async def _consume(self, queue: Queue) -> None:
        q = get_queue(queue)
        handler = self._handler(queue)
        limit = (
            self.concurrency
            if queue == Queue.INFERENCE
            else self.settings.import_concurrency
            if queue == Queue.INGEST
            else max(2, self.concurrency // 4)
        )
        sem = asyncio.Semaphore(limit)
        tasks: set[asyncio.Task[None]] = set()
        last_reclaim = 0.0
        loop = asyncio.get_running_loop()
        log.info("worker.consuming", queue=queue.value, concurrency=limit, consumer=self.consumer)
        while not self._stop.is_set():
            try:
                await sem.acquire()
                sem.release()
                free = max(1, limit - len(tasks))
                msgs: list[Message] = []
                if loop.time() - last_reclaim > 60:
                    msgs = await q.reclaim(self.consumer, self.settings.stream_reclaim_idle_ms, count=free)
                    last_reclaim = loop.time()
                if not msgs:
                    msgs = await q.consume(self.consumer, count=free, block_ms=2000)
                for msg in msgs:
                    await sem.acquire()
                    task = asyncio.create_task(self._process(q, handler, msg, sem))
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
            except asyncio.CancelledError:
                break
            except Exception:
                log.exception("worker.consume_error", queue=queue.value)
                await asyncio.sleep(2)
        if tasks:
            log.info("worker.draining", queue=queue.value, inflight=len(tasks))
            await asyncio.wait(tasks, timeout=30)

    async def _reconcile_loop(self) -> None:
        while not self._stop.is_set():
            if Queue.CONTROL in self.queues:
                try:
                    await reconcile()
                except Exception:
                    log.exception("worker.reconcile_failed")
            if Queue.INGEST in self.queues:
                try:
                    await reconcile_imports()
                except Exception:
                    log.exception("worker.reconcile_imports_failed")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=self.settings.reconcile_interval_seconds)

    async def run(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self._stop.set)
        coros = [self._consume(q) for q in self.queues]
        if Queue.CONTROL in self.queues or Queue.INGEST in self.queues:
            coros.append(self._reconcile_loop())
        try:
            await asyncio.gather(*coros)
        finally:
            await self._http.aclose()
            await get_engine().dispose()
            log.info("worker.stopped")


def run_worker(queues: list[Queue], concurrency: int | None = None, metrics_port: int | None = None) -> None:
    configure_logging()
    if metrics_port:
        start_http_server(metrics_port)
    asyncio.run(Worker(queues, concurrency).run())
