"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from frontierlm import __version__
from frontierlm.api.errors import install_error_handlers
from frontierlm.api.health import router as system_router
from frontierlm.core.config import get_settings
from frontierlm.core.logging import configure_logging, get_logger
from frontierlm.db.session import get_engine
from frontierlm.modules.dataset_imports.router import assets_router
from frontierlm.modules.dataset_imports.router import router as imports_router
from frontierlm.modules.datasets.explorer import collections_router, explorer_router
from frontierlm.modules.datasets.router import router as datasets_router
from frontierlm.modules.evaluation.router import router as evaluation_router
from frontierlm.modules.experiments.router import router as experiments_router
from frontierlm.modules.inference_configs.router import router as inference_configs_router
from frontierlm.modules.leaderboard.router import router as leaderboard_router
from frontierlm.modules.prompts.router import router as prompts_router
from frontierlm.modules.registry.router import router as registry_router

API_PREFIX = "/api/v1"
log = get_logger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    log.info("api.startup", version=__version__)
    yield
    await get_engine().dispose()


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    app = FastAPI(
        title="FrontierLM API",
        version=__version__,
        description="Benchmarking platform for frontier AI models (API and GPU-hosted).",
        lifespan=lifespan,
        docs_url=f"{API_PREFIX}/docs",
        openapi_url=f"{API_PREFIX}/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_error_handlers(app)
    app.include_router(system_router)
    for router in (
        leaderboard_router,  # before registry so /models/{slug}/scores is not shadowed
        explorer_router,
        collections_router,
        datasets_router,
        prompts_router,
        registry_router,
        inference_configs_router,
        imports_router,
        assets_router,
        experiments_router,
        evaluation_router,
    ):
        app.include_router(router, prefix=API_PREFIX)
    return app


app = create_app()
