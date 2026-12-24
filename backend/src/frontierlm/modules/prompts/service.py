from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.errors import ConflictError, NotFoundError, ValidationError
from frontierlm.core.hashing import checksum
from frontierlm.core.time import utcnow
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.experiments.models import Experiment
from frontierlm.modules.prompts.fewshot import FewShotSelector
from frontierlm.modules.prompts.models import PromptTemplate, PromptVersion
from frontierlm.modules.prompts.renderer import ChatMessage, render_messages, template_variables
from frontierlm.modules.prompts.schemas import (
    PromptDraftRender,
    PromptTemplateCreate,
    PromptTemplateUpdate,
    PromptVersionCreate,
)
from frontierlm.modules.registry.models import Model


def prompt_checksum(body: PromptVersionCreate) -> str:
    return checksum(
        {
            "system_prompt": body.system_prompt,
            "user_template": body.user_template,
            "default_num_shots": body.default_num_shots,
        }
    )


def _variables(body: PromptVersionCreate) -> list[str]:
    return sorted(
        set(template_variables(body.user_template)) | set(template_variables(body.system_prompt or ""))
    )


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9\-_.]+", "-", text.lower()).strip("-_.")
    return (s or "prompt")[:90]


class PromptService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _query(self):  # type: ignore[no-untyped-def]
        return select(PromptTemplate).options(
            selectinload(PromptTemplate.versions), selectinload(PromptTemplate.model)
        )

    async def _with_usage(self, templates: Sequence[PromptTemplate]) -> Sequence[PromptTemplate]:
        """Attach ``experiments`` (how many experiments used each version) for the API."""
        ids = [v.id for t in templates for v in t.versions]
        counts: dict[uuid.UUID, int] = {}
        if ids:
            rows = await self.session.execute(
                select(Experiment.prompt_version_id, func.count())
                .where(Experiment.prompt_version_id.in_(ids))
                .group_by(Experiment.prompt_version_id)
            )
            counts = {vid: n for vid, n in rows.all()}
        for t in templates:
            for v in t.versions:
                v.experiments = counts.get(v.id, 0)  # type: ignore[attr-defined]
        return templates

    async def list_templates(self, model: str | None = None) -> Sequence[PromptTemplate]:
        stmt = self._query().order_by(PromptTemplate.name)
        if model == "none":
            stmt = stmt.where(PromptTemplate.model_id.is_(None))
        elif model:
            stmt = stmt.join(Model, PromptTemplate.model_id == Model.id).where(Model.slug == model)
        return await self._with_usage((await self.session.scalars(stmt)).all())

    async def get(self, slug: str) -> PromptTemplate:
        tpl = await self.session.scalar(self._query().where(PromptTemplate.slug == slug))
        if tpl is None:
            raise NotFoundError(f"Prompt template '{slug}' not found")
        await self._with_usage([tpl])
        return tpl

    async def get_version(self, version_id: uuid.UUID) -> PromptVersion:
        pv = await self.session.scalar(
            select(PromptVersion)
            .options(selectinload(PromptVersion.template))
            .where(PromptVersion.id == version_id)
        )
        if pv is None:
            raise NotFoundError(f"Prompt version {version_id} not found")
        return pv

    async def _check_model(self, model_id: uuid.UUID | None) -> None:
        if model_id and not await self.session.get(Model, model_id):
            raise ValidationError("that model doesn't exist")

    async def _free_slug(self, base: str) -> str:
        slug, n = base, 2
        while await self.session.scalar(select(PromptTemplate.id).where(PromptTemplate.slug == slug)):
            slug, n = f"{base}-{n}", n + 1
        return slug

    async def create_template(self, body: PromptTemplateCreate) -> PromptTemplate:
        await self._check_model(body.model_id)
        if body.slug:
            if await self.session.scalar(select(PromptTemplate).where(PromptTemplate.slug == body.slug)):
                raise ConflictError(f"Prompt template '{body.slug}' already exists")
            slug = body.slug
        else:
            slug = await self._free_slug(slugify(body.name))
        _variables(body)  # syntax errors before anything is written
        tpl = PromptTemplate(
            slug=slug,
            name=body.name.strip(),
            description=body.description,
            task_type=body.task_type,
            model_id=body.model_id,
        )
        self.session.add(tpl)
        await self.session.flush()
        await self.add_version(tpl, body)
        self.session.expire(tpl)
        return await self.get(slug)

    async def update_template(self, slug: str, body: PromptTemplateUpdate) -> PromptTemplate:
        tpl = await self.get(slug)
        fields = body.model_dump(exclude_unset=True)
        if "model_id" in fields:
            await self._check_model(body.model_id)
        for key, value in fields.items():
            if key == "name" and value is not None:
                value = value.strip()
            if value is not None or key == "model_id":
                setattr(tpl, key, value)
        await self.session.flush()
        self.session.expire(tpl)
        return await self.get(slug)

    async def add_version(self, tpl: PromptTemplate, body: PromptVersionCreate) -> PromptVersion:
        """Create a new version; identical content returns the existing version."""
        digest = prompt_checksum(body)
        existing = await self.session.scalar(
            select(PromptVersion).where(PromptVersion.template_id == tpl.id, PromptVersion.checksum == digest)
        )
        if existing:
            return existing
        variables = _variables(body)
        current = await self.session.scalar(
            select(func.max(PromptVersion.version)).where(PromptVersion.template_id == tpl.id)
        )
        pv = PromptVersion(
            template_id=tpl.id,
            version=int(current or 0) + 1,
            system_prompt=body.system_prompt,
            user_template=body.user_template,
            default_num_shots=body.default_num_shots,
            variables=variables,
            notes=body.notes,
            checksum=digest,
        )
        self.session.add(pv)
        tpl.updated_at = utcnow()
        await self.session.flush()
        return pv

    async def edit_version(self, slug: str, version: int, body: PromptVersionCreate) -> PromptVersion:
        """Overwrite a version in place, allowed only while no experiment has used it."""
        tpl = await self.get(slug)
        pv = next((v for v in tpl.versions if v.version == version), None)
        if pv is None:
            raise NotFoundError(f"{slug} has no version {version}")
        used = getattr(pv, "experiments", 0)
        if used:
            raise ConflictError(
                f"v{version} was used by {used} experiment{'s' if used != 1 else ''}, so it can't change; "
                "save as a new version instead"
            )
        digest = prompt_checksum(body)
        clash = next((v for v in tpl.versions if v.checksum == digest and v.id != pv.id), None)
        if clash:
            raise ConflictError(f"v{clash.version} already has exactly this text")
        pv.variables = _variables(body)
        pv.system_prompt = body.system_prompt
        pv.user_template = body.user_template
        pv.default_num_shots = body.default_num_shots
        pv.notes = body.notes
        pv.checksum = digest
        pv.edited_at = utcnow()
        tpl.updated_at = utcnow()
        await self.session.flush()
        pv.experiments = 0  # type: ignore[attr-defined]
        return pv

    async def _render(
        self, system_prompt: str | None, user_template: str, sample_id: uuid.UUID, k: int, split: str | None
    ) -> list[ChatMessage]:
        sample = await self.session.get(DatasetSample, sample_id)
        if sample is None:
            raise NotFoundError(f"Sample {sample_id} not found")
        examples = await FewShotSelector(self.session).select(
            version_id=sample.dataset_version_id,
            sample_id=sample.id,
            subset=sample.subset,
            split=split or "dev",
            k=k,
        )
        return render_messages(
            system_prompt=system_prompt,
            user_template=user_template,
            sample_input=sample.input,
            examples=examples,
        )

    async def preview(
        self,
        version_id: uuid.UUID,
        sample_id: uuid.UUID,
        num_shots: int | None,
        fewshot_split: str | None,
    ) -> list[ChatMessage]:
        pv = await self.get_version(version_id)
        k = pv.default_num_shots if num_shots is None else num_shots
        return await self._render(pv.system_prompt, pv.user_template, sample_id, k, fewshot_split)

    async def render_draft(self, body: PromptDraftRender) -> dict[str, Any]:
        """Variables and (with a sample) the rendered messages of unsaved text. Errors come back
        as data so the editor can show them while typing."""
        try:
            variables = sorted(
                set(template_variables(body.user_template))
                | set(template_variables(body.system_prompt or ""))
            )
        except ValidationError as exc:
            return {"variables": [], "error": exc.message}
        if not body.sample_id or not body.user_template.strip():
            return {"variables": variables}
        try:
            msgs = await self._render(
                body.system_prompt, body.user_template, body.sample_id, body.num_shots, body.fewshot_split
            )
        except ValidationError as exc:
            return {"variables": variables, "error": exc.message}
        return {"variables": variables, "messages": [m.to_dict() for m in msgs]}
