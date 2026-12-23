from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.db.session import get_session
from frontierlm.modules.prompts.schemas import (
    PromptPreviewOut,
    PromptPreviewRequest,
    PromptTemplateCreate,
    PromptTemplateOut,
    PromptVersionCreate,
    PromptVersionOut,
)
from frontierlm.modules.prompts.service import PromptService

router = APIRouter(prefix="/prompts", tags=["prompts"])


@router.get("", response_model=list[PromptTemplateOut])
async def list_prompts(session: AsyncSession = Depends(get_session)):
    return await PromptService(session).list()


@router.post("", response_model=PromptTemplateOut, status_code=status.HTTP_201_CREATED)
async def create_prompt(body: PromptTemplateCreate, session: AsyncSession = Depends(get_session)):
    return await PromptService(session).create_template(body)


@router.post("/preview", response_model=PromptPreviewOut)
async def preview_prompt(body: PromptPreviewRequest, session: AsyncSession = Depends(get_session)):
    msgs = await PromptService(session).preview(
        body.prompt_version_id, body.sample_id, body.num_shots, body.fewshot_split
    )
    return {"messages": [m.to_dict() for m in msgs]}


@router.get("/{slug}", response_model=PromptTemplateOut)
async def get_prompt(slug: str, session: AsyncSession = Depends(get_session)):
    return await PromptService(session).get(slug)


@router.post("/{slug}/versions", response_model=PromptVersionOut, status_code=status.HTTP_201_CREATED)
async def create_version(slug: str, body: PromptVersionCreate, session: AsyncSession = Depends(get_session)):
    svc = PromptService(session)
    return await svc.add_version(await svc.get(slug), body)
