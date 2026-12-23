"""Use cases: validate, register (new version if changed), sync a directory of YAML files."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import NotFoundError
from frontierlm.core.logging import get_logger
from frontierlm.modules.inference_configs.domain import InferenceConfigSpec
from frontierlm.modules.inference_configs.models import InferenceConfig
from frontierlm.modules.inference_configs.parser import ConfigError, parse_spec
from frontierlm.modules.inference_configs.repository import InferenceConfigRepository
from frontierlm.modules.inference_configs.validation import (
    validate_against_capabilities,
    validate_provider_options,
)
from frontierlm.modules.registry.capabilities import ModelCapabilities
from frontierlm.modules.registry.models import Model

log = get_logger(__name__)


@dataclass(slots=True)
class ValidatedConfig:
    spec: InferenceConfigSpec
    model: Model
    checksum: str


@dataclass(slots=True)
class RegisterResult:
    config: InferenceConfig
    created: bool  # False → content identical to the latest version


@dataclass(slots=True)
class SyncItem:
    file: str
    config_key: str | None
    status: str  # created | unchanged | error
    version: int | None = None
    errors: list[str] | None = None


def validate_file_name(file_name: str, spec: InferenceConfigSpec) -> list[str]:
    stem = file_name.rsplit(".", 1)[0]
    if stem != spec.id:
        return [f"file name '{file_name}' must be '{spec.id}.yaml' (the config id)"]
    return []


class InferenceConfigService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = InferenceConfigRepository(session)

    # ---- queries ----------------------------------------------------------------------------
    async def get(self, config_id: uuid.UUID) -> InferenceConfig:
        cfg = await self.repo.get(config_id)
        if cfg is None:
            raise NotFoundError(f"Inference config {config_id} not found")
        return cfg

    async def versions(self, config_key: str) -> list[InferenceConfig]:
        rows = list(await self.repo.versions(config_key))
        if not rows:
            raise NotFoundError(f"Inference config '{config_key}' not found")
        return rows

    # ---- validation -------------------------------------------------------------------------
    async def validate(self, yaml_text: str) -> ValidatedConfig:
        spec = parse_spec(yaml_text)
        spec, errors = validate_provider_options(spec)
        model = await self.session.scalar(select(Model).where(Model.slug == spec.model))
        if model is None:
            errors.append(f"model: '{spec.model}' is not in the model registry")
        else:
            caps = ModelCapabilities.model_validate(model.capabilities or {})
            if not errors:
                errors += validate_against_capabilities(spec, caps)
        if errors:
            raise ConfigError(errors)
        assert model is not None
        return ValidatedConfig(spec=spec, model=model, checksum=spec.content_checksum())

    # ---- commands ---------------------------------------------------------------------------
    async def register(self, yaml_text: str, *, source: str = "api") -> RegisterResult:
        """Store the config; identical content is a no-op, changed content becomes version N+1."""
        validated = await self.validate(yaml_text)
        spec = validated.spec
        latest = await self.repo.latest(spec.id)
        if latest is not None and latest.checksum == validated.checksum:
            return RegisterResult(config=latest, created=False)
        cfg = InferenceConfig(
            config_key=spec.id,
            model_id=validated.model.id,
            version=(latest.version + 1) if latest else 1,
            name=spec.name,
            description=spec.description,
            tags=spec.tags,
            params=spec.generation.model_dump(mode="json"),
            provider_options=spec.provider_options,
            yaml_source=yaml_text,
            source=source,
            checksum=validated.checksum,
        )
        self.session.add(cfg)
        await self.session.flush()
        log.info("inference_config.registered", config_key=spec.id, version=cfg.version, source=source)
        return RegisterResult(config=await self.get(cfg.id), created=True)

    async def sync_documents(self, documents: list[tuple[str, str]]) -> list[SyncItem]:
        """Register ``(file_name, yaml_text)`` documents. Errors are reported per file."""
        items: list[SyncItem] = []
        for file_name, text in documents:
            try:
                spec = parse_spec(text)
                name_errors = validate_file_name(file_name, spec)
                if name_errors:
                    raise ConfigError(name_errors)
                async with self.session.begin_nested():  # one bad file must not roll back the others
                    result = await self.register(text, source=f"repo:{file_name}")
                items.append(
                    SyncItem(
                        file=file_name,
                        config_key=spec.id,
                        status="created" if result.created else "unchanged",
                        version=result.config.version,
                    )
                )
            except ConfigError as exc:
                items.append(SyncItem(file=file_name, config_key=None, status="error", errors=exc.errors))
        return items
