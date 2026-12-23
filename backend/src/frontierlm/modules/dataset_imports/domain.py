"""Canonical sample format, mapping recipe, sampling and validation settings (pure, no I/O)."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from frontierlm.modules.dataset_imports.transforms import TRANSFORMS

NORMALIZER_VERSION = "1.0.0"


class TaskType(StrEnum):
    MULTIPLE_CHOICE = "multiple_choice"
    SHORT_ANSWER = "short_answer"
    MATH = "math"
    CLASSIFICATION = "classification"
    GENERATION = "generation"
    MULTIMODAL_QA = "multimodal_qa"
    CHAT = "chat"


class TaskSpec(BaseModel):
    label: str
    description: str
    required_input: list[str]
    required_reference: list[str]
    requires_assets: bool = False
    default_evaluator: str | None


TASKS: dict[TaskType, TaskSpec] = {
    TaskType.MULTIPLE_CHOICE: TaskSpec(
        label="Multiple choice",
        description="A question with lettered options; the reference is the correct letter.",
        required_input=["question", "choices"],
        required_reference=["answer"],
        default_evaluator="mcq_letter",
    ),
    TaskType.SHORT_ANSWER: TaskSpec(
        label="Short answer",
        description="Free-text question with a short reference answer.",
        required_input=["question"],
        required_reference=["answer"],
        default_evaluator="exact_match",
    ),
    TaskType.MATH: TaskSpec(
        label="Math",
        description="Word or competition problem with a final numeric/expression answer.",
        required_input=["question"],
        required_reference=["answer"],
        default_evaluator="numeric_match",
    ),
    TaskType.CLASSIFICATION: TaskSpec(
        label="Classification",
        description="Text to classify into one of a set of labels.",
        required_input=["text"],
        required_reference=["label"],
        default_evaluator="exact_match",
    ),
    TaskType.GENERATION: TaskSpec(
        label="Open generation",
        description="Open-ended prompt; reference optional (judge-based scoring later).",
        required_input=["prompt"],
        required_reference=[],
        default_evaluator=None,
    ),
    TaskType.MULTIMODAL_QA: TaskSpec(
        label="Multimodal QA",
        description="Question about attached image / audio / video / PDF assets.",
        required_input=["question"],
        required_reference=["answer"],
        requires_assets=True,
        default_evaluator="exact_match",
    ),
    TaskType.CHAT: TaskSpec(
        label="Chat / messages",
        description="A conversation (role + content messages); the reference is the expected reply.",
        required_input=["messages"],
        required_reference=[],
        default_evaluator="exact_match",
    ),
}

SCALAR_TARGETS = ("external_id", "split", "subset", "category")
_TARGET = re.compile(
    r"^(external_id|split|subset|category|(input|reference|metadata)\.[A-Za-z_][A-Za-z0-9_]{0,63})$"
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TransformStep(_Strict):
    op: str
    args: dict[str, Any] = Field(default_factory=dict)

    @field_validator("op")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in TRANSFORMS:
            raise ValueError(f"unknown transform '{v}'")
        return v


class FieldSource(_Strict):
    """Where a target value comes from."""

    kind: Literal["path", "combine", "constant", "template"] = "path"
    path: str | None = None  # kind=path
    paths: list[str] = Field(default_factory=list)  # kind=combine → list of values
    template: str | None = None  # kind=template, e.g. "{title}\n\n{body}"
    value: Any = None  # kind=constant

    @model_validator(mode="after")
    def _complete(self) -> FieldSource:
        if self.kind == "path" and not self.path:
            raise ValueError("path source needs 'path'")
        if self.kind == "combine" and len(self.paths) < 1:
            raise ValueError("combine source needs at least one path")
        if self.kind == "template" and not self.template:
            raise ValueError("template source needs 'template'")
        return self

    def referenced_paths(self) -> list[str]:
        if self.kind == "path" and self.path:
            return [self.path]
        if self.kind == "combine":
            return list(self.paths)
        if self.kind == "template" and self.template:
            return re.findall(r"\{([^{}]+)\}", self.template)
        return []


class FieldMapping(_Strict):
    target: str
    source: FieldSource
    transforms: list[TransformStep] = Field(default_factory=list)
    default: Any = None

    @field_validator("target")
    @classmethod
    def _valid_target(cls, v: str) -> str:
        if not _TARGET.match(v):
            raise ValueError(
                f"invalid target '{v}': use external_id, split, subset, category, input.<key>, "
                "reference.<key> or metadata.<key>"
            )
        return v


class AssetMapping(_Strict):
    """A field that holds (or points to) a media file."""

    path: str
    kind: Literal["image", "audio", "video", "pdf", "auto"] = "auto"
    role: str = "input"
    resolve: Literal["auto", "bytes", "archive_path", "url"] = "auto"


class MappingSpec(_Strict):
    task_type: TaskType
    fields: list[FieldMapping]
    assets: list[AssetMapping] = Field(default_factory=list)
    unmapped: Literal["metadata", "drop"] = "metadata"
    default_split: str = "test"

    @model_validator(mode="after")
    def _unique_targets(self) -> MappingSpec:
        seen: set[str] = set()
        for f in self.fields:
            if f.target in seen:
                raise ValueError(f"target '{f.target}' is mapped twice")
            seen.add(f.target)
        return self

    def referenced_roots(self) -> set[str]:
        from frontierlm.modules.dataset_imports.paths import root_key

        roots = {root_key(p) for f in self.fields for p in f.source.referenced_paths()}
        roots |= {root_key(a.path) for a in self.assets}
        return roots


class SamplingSpec(_Strict):
    enabled: bool = False
    size_mode: Literal["count", "percent"] = "count"
    size: float = 1000
    method: Literal["deterministic", "random"] = "deterministic"
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    stratify_by: list[Literal["split", "category", "subset"]] = Field(default_factory=list)
    splits: list[str] | None = None  # restrict to these splits before sampling

    @model_validator(mode="after")
    def _size(self) -> SamplingSpec:
        if self.enabled:
            if self.size_mode == "percent" and not 0 < self.size <= 100:
                raise ValueError("percent must be in (0, 100]")
            if self.size_mode == "count" and (self.size < 1 or self.size != int(self.size)):
                raise ValueError("count must be a positive whole number")
        return self


DETERMINISTIC_DEFAULT_SEED = 42


class ValidationPolicy(_Strict):
    on_invalid: Literal["skip", "fail"] = "skip"
    max_invalid_percent: float = Field(10.0, ge=0, le=100)
    dedupe: Literal["skip_duplicates", "keep", "fail"] = "skip_duplicates"


class DatasetTarget(_Strict):
    """Where the result goes: a new dataset, or a new version of an existing custom dataset."""

    name: str | None = Field(None, max_length=200)
    slug: str | None = Field(None, max_length=100, pattern=r"^[a-z0-9][a-z0-9-]*$")
    existing_slug: str | None = None
    description: str = ""
    category: str = "custom"
