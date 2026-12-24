from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.errors import ValidationError
from frontierlm.db.session import get_session
from frontierlm.modules.prompts.files import MAX_BYTES, extract_text
from frontierlm.modules.prompts.schemas import (
    PromptDraftOut,
    PromptDraftRender,
    PromptFileText,
    PromptPreviewOut,
    PromptPreviewRequest,
    PromptTemplateCreate,
    PromptTemplateOut,
    PromptTemplateUpdate,
    PromptVersionCreate,
    PromptVersionOut,
)
from frontierlm.modules.prompts.service import PromptService

router = APIRouter(prefix="/prompts", tags=["prompts"])


@router.get("", response_model=list[PromptTemplateOut])
async def list_prompts(
    model: str | None = Query(None, description="Model slug, or 'none' for prompts without a model"),
    session: AsyncSession = Depends(get_session),
):
    return await PromptService(session).list_templates(model)


@router.post("", response_model=PromptTemplateOut, status_code=status.HTTP_201_CREATED)
async def create_prompt(body: PromptTemplateCreate, session: AsyncSession = Depends(get_session)):
    return await PromptService(session).create_template(body)


@router.post("/preview", response_model=PromptPreviewOut)
async def preview_prompt(body: PromptPreviewRequest, session: AsyncSession = Depends(get_session)):
    msgs = await PromptService(session).preview(
        body.prompt_version_id, body.sample_id, body.num_shots, body.fewshot_split
    )
    return {"messages": [m.to_dict() for m in msgs]}


@router.post("/render", response_model=PromptDraftOut)
async def render_draft(body: PromptDraftRender, session: AsyncSession = Depends(get_session)):
    """Live preview of unsaved text: variables, syntax errors and (with a sample) the messages."""
    return await PromptService(session).render_draft(body)


@router.post("/extract", response_model=PromptFileText)
async def extract_file(request: Request, name: str = Query(..., max_length=255)):
    """Text from a .txt/.md/.pdf file sent as the raw request body. Nothing is saved."""
    if int(request.headers.get("content-length") or 0) > MAX_BYTES:
        raise ValidationError("the file is larger than 10 MB")
    return extract_text(name, await request.body())


@router.get("/{slug}", response_model=PromptTemplateOut)
async def get_prompt(slug: str, session: AsyncSession = Depends(get_session)):
    return await PromptService(session).get(slug)


@router.patch("/{slug}", response_model=PromptTemplateOut)
async def update_prompt(slug: str, body: PromptTemplateUpdate, session: AsyncSession = Depends(get_session)):
    """Name, description, task type or model; the text is unchanged (no new version)."""
    return await PromptService(session).update_template(slug, body)


@router.post("/{slug}/versions", response_model=PromptVersionOut, status_code=status.HTTP_201_CREATED)
async def create_version(slug: str, body: PromptVersionCreate, session: AsyncSession = Depends(get_session)):
    svc = PromptService(session)
    pv = await svc.add_version(await svc.get(slug), body)
    pv.experiments = getattr(pv, "experiments", 0)  # type: ignore[attr-defined]
    return pv


@router.put("/{slug}/versions/{version}", response_model=PromptVersionOut)
async def edit_version(
    slug: str, version: int, body: PromptVersionCreate, session: AsyncSession = Depends(get_session)
):
    """Overwrite a version in place: only while no experiment has used it."""
    return await PromptService(session).edit_version(slug, version, body)
