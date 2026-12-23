from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from frontierlm.core.schemas import ORMModel


class PromptVersionCreate(BaseModel):
    system_prompt: str | None = None
    user_template: str = Field(..., min_length=1)
    default_num_shots: int = Field(0, ge=0, le=25)
    notes: str = ""


class PromptTemplateCreate(PromptVersionCreate):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9\-_.]{1,98}$")
    name: str
    description: str = ""
    task_type: str = "multiple_choice"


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


class PromptTemplateOut(ORMModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    task_type: str
    created_at: datetime
    versions: list[PromptVersionOut] = []


class PromptPreviewRequest(BaseModel):
    prompt_version_id: uuid.UUID
    sample_id: uuid.UUID
    num_shots: int | None = Field(None, ge=0, le=25)
    fewshot_split: str | None = None


class ChatMessageOut(BaseModel):
    role: str
    content: str


class PromptPreviewOut(BaseModel):
    messages: list[ChatMessageOut]
