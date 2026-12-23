"""Dataset loader contract. Each public benchmark gets one loader that normalizes it."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar


@dataclass(slots=True)
class NormalizedSample:
    split: str
    ordinal: int
    external_id: str
    input: dict[str, Any]
    reference: dict[str, Any]
    subset: str | None = None
    category: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        return {
            "split": self.split,
            "ordinal": self.ordinal,
            "external_id": self.external_id,
            "subset": self.subset,
            "category": self.category,
            "input": self.input,
            "reference": self.reference,
            "metadata": self.metadata,
        }


@dataclass(slots=True)
class LoadedDataset:
    source_revision: str
    samples: list[NormalizedSample]
    subsets: dict[str, dict[str, Any]] = field(default_factory=dict)


class DatasetLoader(ABC):
    slug: ClassVar[str]
    name: ClassVar[str]
    description: ClassVar[str]
    task_type: ClassVar[str]
    modality: ClassVar[str] = "text"
    category: ClassVar[str] = "knowledge"
    source: ClassVar[dict[str, Any]] = {}
    default_eval_split: ClassVar[str] = "test"
    default_fewshot_split: ClassVar[str | None] = None
    default_evaluator: ClassVar[str] = "exact_match"

    @abstractmethod
    async def load(self, options: dict[str, Any]) -> LoadedDataset: ...

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "slug": cls.slug,
            "name": cls.name,
            "description": cls.description,
            "task_type": cls.task_type,
            "modality": cls.modality,
            "category": cls.category,
            "source": cls.source,
            "default_eval_split": cls.default_eval_split,
            "default_fewshot_split": cls.default_fewshot_split,
            "default_evaluator": cls.default_evaluator,
        }
