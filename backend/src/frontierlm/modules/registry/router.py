from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.registry import providers
from frontierlm.modules.registry.schemas import (
    DeploymentCreate,
    DeploymentOut,
    ModelCreate,
    ModelOut,
)
from frontierlm.modules.registry.service import RegistryService, deployment_out, model_out

router = APIRouter(tags=["registry"])


@router.get("/models", response_model=list[ModelOut])
async def list_models(session: AsyncSession = Depends(get_session)):
    return [model_out(m) for m in await RegistryService(session).list_models()]


@router.post("/models", response_model=ModelOut, status_code=status.HTTP_201_CREATED)
async def create_model(body: ModelCreate, session: AsyncSession = Depends(get_session)):
    return model_out(await RegistryService(session).create_model(body))


@router.get("/models/{slug}", response_model=ModelOut)
async def get_model(slug: str, session: AsyncSession = Depends(get_session)):
    return model_out(await RegistryService(session).get_model(slug))


@router.get("/deployments", response_model=list[DeploymentOut])
async def list_deployments(session: AsyncSession = Depends(get_session)):
    return [deployment_out(d) for d in await RegistryService(session).list_deployments()]


@router.post("/deployments", response_model=DeploymentOut, status_code=status.HTTP_201_CREATED)
async def create_deployment(body: DeploymentCreate, session: AsyncSession = Depends(get_session)):
    return deployment_out(await RegistryService(session).create_deployment(body))


# ---- provider integrations ("Add model") -------------------------------------------------------
@router.get("/providers")
async def list_providers() -> list[dict[str, Any]]:
    """Providers a model can be added from, with the fields each one needs."""
    return providers.catalog()


@router.post("/providers/test")
async def test_connection(body: providers.Connection) -> dict[str, Any]:
    """Send one tiny request with these (unsaved) settings and report how it went."""
    return await providers.test_connection(body)


@router.post("/providers/models")
async def provider_models(body: providers.Connection) -> list[dict[str, Any]]:
    """Models this API key can use (POST, so the key never appears in a URL)."""
    return await providers.list_models(body)


@router.post("/integrations", response_model=ModelOut, status_code=status.HTTP_201_CREATED)
async def create_integration(body: providers.IntegrationCreate, session: AsyncSession = Depends(get_session)):
    """Save a model with its connection; a typed API key is stored encrypted."""
    model = await providers.create_integration(session, body)
    return model_out(await RegistryService(session).get_model(model.slug))
