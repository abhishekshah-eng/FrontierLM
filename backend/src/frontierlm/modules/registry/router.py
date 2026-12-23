from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.registry.schemas import (
    DeploymentCreate,
    DeploymentOut,
    InferenceConfigCreate,
    InferenceConfigOut,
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


@router.get("/inference-configs", response_model=list[InferenceConfigOut])
async def list_inference_configs(session: AsyncSession = Depends(get_session)):
    return await RegistryService(session).list_inference_configs()


@router.post("/inference-configs", response_model=InferenceConfigOut, status_code=status.HTTP_201_CREATED)
async def create_inference_config(body: InferenceConfigCreate, session: AsyncSession = Depends(get_session)):
    return await RegistryService(session).create_inference_config(body)
