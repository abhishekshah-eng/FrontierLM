from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from frontierlm.core.schemas import ORMModel

SLUG = r"^[a-z0-9][a-z0-9\-_.]{1,98}$"


class PromptVersionCreate(BaseModel):
    system_prompt: str | None = None
    user_template: str = Field(..., min_length=1)
    default_num_shots: int = Field(0, ge=0, le=25)
    notes: str = ""


class PromptTemplateCreate(PromptVersionCreate):
    slug: str | None = Field(None, pattern=SLUG, description="Made from the name when left out")
    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    task_type: str = "multiple_choice"
    model_id: uuid.UUID | None = None


class PromptTemplateUpdate(BaseModel):
    """Details that don't change the prompt text (no new version). Omitted fields stay as they are;
    ``model_id: null`` makes the prompt generic."""

    name: str | None = Field(None, min_length=1, max_length=200)
    description: str | None = None
    task_type: str | None = None
    model_id: uuid.UUID | None = None


class PromptVersionOut(ORMModel):
    id: uuid.UUID
    version: int
    system_prompt: str | None
    user_template: str
    default_num_shots: int
    variables: list[str]
    notes: str
    checksum: str
    created_at: datetime
    edited_at: datetime | None = None
    experiments: int = 0  # experiments that ran with this version (then it can't be edited)


class PromptModelOut(ORMModel):
    id: uuid.UUID
    slug: str
    display_name: str
    provider: str


class PromptTemplateOut(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    task_type: str
    created_at: datetime
    updated_at: datetime | None = None
    model: PromptModelOut | None = None
    versions: list[PromptVersionOut] = []


class PromptPreviewRequest(BaseModel):
    prompt_version_id: uuid.UUID
    sample_id: uuid.UUID
    num_shots: int | None = Field(None, ge=0, le=25)
    fewshot_split: str | None = None


class PromptDraftRender(BaseModel):
    """Render unsaved text: the editor's live preview. Without a sample it only checks syntax."""

    system_prompt: str | None = None
    user_template: str = ""
    sample_id: uuid.UUID | None = None
    num_shots: int = Field(0, ge=0, le=25)
    fewshot_split: str | None = None


class ChatMessageOut(BaseModel):
    role: str
    content: str


class PromptPreviewOut(BaseModel):
    messages: list[ChatMessageOut]


class PromptDraftOut(BaseModel):
    variables: list[str]
    error: str | None = None
    messages: list[ChatMessageOut] = []


class PromptFileText(BaseModel):
    name: str
    text: str
    pages: int | None = None
    truncated: bool = False
