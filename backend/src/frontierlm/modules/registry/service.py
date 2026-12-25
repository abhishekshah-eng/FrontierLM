from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.config import get_settings
from frontierlm.core.errors import ConflictError, NotFoundError, ValidationError
from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.registry import credentials
from frontierlm.modules.registry.models import Deployment, Model
from frontierlm.modules.registry.schemas import (
    DeploymentCreate,
    DeploymentOut,
    ModelCreate,
    ModelOut,
)


def deployment_out(d: Deployment) -> DeploymentOut:
    out = DeploymentOut.model_validate(d)
    env_value = (
        None if credentials.is_stored(d.credential_ref) else get_settings().resolve_secret(d.credential_ref)
    )
    out.credential_configured = (
        d.credential_ref is None or credentials.is_stored(d.credential_ref) or env_value is not None
    )
    out.credential_hint = _credential_hint(d, env_value)
    return out


def _credential_hint(d: Deployment, env_value: str | None) -> str | None:
    """The masked ending of the key in use: the one recorded when a stored key was saved, or
    one made from the env var's value. Only ever the last few characters."""
    if credentials.is_stored(d.credential_ref):
        hint = (d.settings or {}).get("key_hint")
        return hint if isinstance(hint, str) and not hint.startswith("env ") else "••••"
    return credentials.hint(env_value) if env_value else None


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

    async def get_model_by_id(self, model_id: uuid.UUID) -> Model:
        m = await self.session.get(Model, model_id)
        if m is None:
            raise NotFoundError(f"Model {model_id} not found")
        return m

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
        m = Model(**body.model_dump(exclude={"capabilities"}), capabilities=body.capabilities.model_dump())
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
