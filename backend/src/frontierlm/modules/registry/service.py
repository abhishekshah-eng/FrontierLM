from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ConflictError, NotFoundError, ValidationError
from frontierlm.core.hashing import checksum
from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.registry.models import Deployment, InferenceConfig, Model
from frontierlm.modules.registry.schemas import (
    DeploymentCreate,
    DeploymentOut,
    GenerationParams,
    InferenceConfigCreate,
    ModelCreate,
    ModelOut,
)


def deployment_out(d: Deployment) -> DeploymentOut:
    out = DeploymentOut.model_validate(d)
    out.credential_configured = (
        d.credential_ref is None or get_settings().resolve_secret(d.credential_ref) is not None
    )
    return out


def model_out(m: Model) -> ModelOut:
    out = ModelOut.model_validate(m, from_attributes=True)
    out.deployments = [deployment_out(d) for d in m.deployments]
    return out


class RegistryService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ---- models ----------------------------------------------------------------------------
    async def list_models(self) -> Sequence[Model]:
        stmt = select(Model).options(selectinload(Model.deployments)).order_by(Model.provider, Model.slug)
        return (await self.session.scalars(stmt)).all()

    async def get_model(self, slug: str) -> Model:
        m = await self.session.scalar(
            select(Model).options(selectinload(Model.deployments)).where(Model.slug == slug)
        )
        if m is None:
            raise NotFoundError(f"Model '{slug}' not found")
        return m

    async def create_model(self, body: ModelCreate) -> Model:
        if await self.session.scalar(select(Model).where(Model.slug == body.slug)):
            raise ConflictError(f"Model '{body.slug}' already exists")
        m = Model(**body.model_dump())
        self.session.add(m)
        await self.session.flush()
        return await self.get_model(m.slug)

    # ---- deployments -----------------------------------------------------------------------
    async def get_deployment(self, deployment_id: uuid.UUID) -> Deployment:
        d = await self.session.scalar(
            select(Deployment).options(selectinload(Deployment.model)).where(Deployment.id == deployment_id)
        )
        if d is None:
            raise NotFoundError(f"Deployment {deployment_id} not found")
        return d

    async def list_deployments(self) -> Sequence[Deployment]:
        return (await self.session.scalars(select(Deployment).order_by(Deployment.name))).all()

    async def create_deployment(self, body: DeploymentCreate) -> Deployment:
        if body.adapter not in ADAPTERS:
            raise ValidationError(f"Unknown adapter '{body.adapter}'", details={"available": list(ADAPTERS)})
        if await self.session.scalar(select(Deployment).where(Deployment.name == body.name)):
            raise ConflictError(f"Deployment '{body.name}' already exists")
        model = await self.get_model(body.model_slug)
        d = Deployment(model_id=model.id, **body.model_dump(exclude={"model_slug"}))
        self.session.add(d)
        await self.session.flush()
        return d

    # ---- inference configs ------------------------------------------------------------------
    async def list_inference_configs(self) -> Sequence[InferenceConfig]:
        return (await self.session.scalars(select(InferenceConfig).order_by(InferenceConfig.name))).all()

    async def get_inference_config(self, config_id: uuid.UUID) -> InferenceConfig:
        c = await self.session.get(InferenceConfig, config_id)
        if c is None:
            raise NotFoundError(f"Inference config {config_id} not found")
        return c

    async def create_inference_config(self, body: InferenceConfigCreate) -> InferenceConfig:
        """Configs are content-addressed: identical params return the existing config."""
        params = GenerationParams.model_validate(body.params).model_dump()
        digest = checksum(params)
        existing = await self.session.scalar(
            select(InferenceConfig).where(InferenceConfig.checksum == digest)
        )
        if existing:
            return existing
        c = InferenceConfig(name=body.name, params=params, checksum=digest, description=body.description)
        self.session.add(c)
        await self.session.flush()
        return c
