from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from frontierlm.core.errors import ConflictError, NotFoundError
from frontierlm.core.hashing import checksum
from frontierlm.modules.datasets.models import DatasetSample
from frontierlm.modules.prompts.fewshot import FewShotSelector
from frontierlm.modules.prompts.models import PromptTemplate, PromptVersion
from frontierlm.modules.prompts.renderer import ChatMessage, render_messages, template_variables
from frontierlm.modules.prompts.schemas import PromptTemplateCreate, PromptVersionCreate


def prompt_checksum(body: PromptVersionCreate) -> str:
    return checksum(
        {
            "system_prompt": body.system_prompt,
            "user_template": body.user_template,
            "default_num_shots": body.default_num_shots,
        }
    )


class PromptService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self) -> Sequence[PromptTemplate]:
        stmt = (
            select(PromptTemplate)
            .options(selectinload(PromptTemplate.versions))
            .order_by(PromptTemplate.slug)
        )
        return (await self.session.scalars(stmt)).all()

    async def get(self, slug: str) -> PromptTemplate:
        stmt = (
            select(PromptTemplate)
            .options(selectinload(PromptTemplate.versions))
            .where(PromptTemplate.slug == slug)
        )
        tpl = await self.session.scalar(stmt)
        if tpl is None:
            raise NotFoundError(f"Prompt template '{slug}' not found")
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

    async def create_template(self, body: PromptTemplateCreate) -> PromptTemplate:
        if await self.session.scalar(select(PromptTemplate).where(PromptTemplate.slug == body.slug)):
            raise ConflictError(f"Prompt template '{body.slug}' already exists")
        tpl = PromptTemplate(
            slug=body.slug, name=body.name, description=body.description, task_type=body.task_type
        )
        self.session.add(tpl)
        await self.session.flush()
        await self.add_version(tpl, body)
        return await self.get(body.slug)

    async def add_version(self, tpl: PromptTemplate, body: PromptVersionCreate) -> PromptVersion:
        """Create a new immutable version; identical content returns the existing version."""
        digest = prompt_checksum(body)
        existing = await self.session.scalar(
            select(PromptVersion).where(PromptVersion.template_id == tpl.id, PromptVersion.checksum == digest)
        )
        if existing:
            return existing
        variables = sorted(
            set(template_variables(body.user_template)) | set(template_variables(body.system_prompt or ""))
        )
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
        await self.session.flush()
        return pv

    async def preview(
        self,
        version_id: uuid.UUID,
        sample_id: uuid.UUID,
        num_shots: int | None,
        fewshot_split: str | None,
    ) -> list[ChatMessage]:
        pv = await self.get_version(version_id)
        sample = await self.session.get(DatasetSample, sample_id)
        if sample is None:
            raise NotFoundError(f"Sample {sample_id} not found")
        k = pv.default_num_shots if num_shots is None else num_shots
        examples = await FewShotSelector(self.session).select(
            version_id=sample.dataset_version_id,
            sample_id=sample.id,
            subset=sample.subset,
            split=fewshot_split or "dev",
            k=k,
        )
        return render_messages(
            system_prompt=pv.system_prompt,
            user_template=pv.user_template,
            sample_input=sample.input,
            examples=examples,
        )
