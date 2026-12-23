from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from frontierlm.core.errors import DomainError
from frontierlm.core.logging import get_logger

log = get_logger(__name__)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        log.exception("api.unhandled_error", path=request.url.path)
        return JSONResponse(
            status_code=500, content={"error": {"code": "internal_error", "message": "Internal server error"}}
        )
