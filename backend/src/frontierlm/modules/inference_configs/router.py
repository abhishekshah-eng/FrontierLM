from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.inference_configs.parser import ConfigError
from frontierlm.modules.inference_configs.schemas import (
    ConfigValidation,
    ConfigYaml,
    InferenceConfigDetail,
    InferenceConfigOut,
)
from frontierlm.modules.inference_configs.service import InferenceConfigService

router = APIRouter(prefix="/inference-configs", tags=["inference-configs"])


def _out(cfg, n: int = 1) -> InferenceConfigOut:
    out = InferenceConfigOut.model_validate(cfg)
    out.num_versions = n
    return out


@router.get("", response_model=list[InferenceConfigOut])
async def list_configs(
    model: str | None = Query(None, description="Model id, e.g. gemini-2.5-flash"),
    provider: str | None = Query(None, description="Provider, e.g. Google"),
    include_legacy: bool = False,
    session: AsyncSession = Depends(get_session),
):
    """Latest version of every config, optionally filtered by model or provider."""
    rows = await InferenceConfigService(session).repo.list_latest(
        model_slug=model, provider=provider, include_legacy=include_legacy
    )
    return [_out(cfg, n) for cfg, n in rows]


@router.post("", response_model=InferenceConfigOut, status_code=status.HTTP_201_CREATED)
async def register_config(body: ConfigYaml, response: Response, session: AsyncSession = Depends(get_session)):
    """Create a config, or a new version of it. Identical content returns the current version (200)."""
    result = await InferenceConfigService(session).register(body.yaml, source="api")
    if not result.created:
        response.status_code = status.HTTP_200_OK
    versions = await InferenceConfigService(session).versions(result.config.config_key)
    return _out(result.config, len(versions))


@router.post("/validate", response_model=ConfigValidation)
async def validate_config(body: ConfigYaml, session: AsyncSession = Depends(get_session)):
    svc = InferenceConfigService(session)
    try:
        v = await svc.validate(body.yaml)
    except ConfigError as exc:
        return ConfigValidation(valid=False, errors=exc.errors)
    latest = await svc.repo.latest(v.spec.id)
    return ConfigValidation(
        valid=True,
        config_key=v.spec.id,
        model=v.spec.model,
        normalized=v.spec.model_dump(mode="json"),
        current_version=latest.version if latest else None,
        changed=latest is None or latest.checksum != v.checksum,
    )


@router.get("/options-schema")
async def options_schema() -> dict:
    """JSON Schema of each adapter's ``provider_options`` block (for editors and the UI)."""
    return {name: adapter.options_model.model_json_schema() for name, adapter in ADAPTERS.items()}


@router.get("/{config_key}", response_model=InferenceConfigDetail)
async def get_config(config_key: str, session: AsyncSession = Depends(get_session)):
    versions = await InferenceConfigService(session).versions(config_key)
    outs = [_out(v, len(versions)) for v in versions]
    return InferenceConfigDetail(latest=outs[0], versions=outs)
