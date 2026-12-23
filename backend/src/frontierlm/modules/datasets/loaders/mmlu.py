"""MMLU (Hendrycks et al., 2021) — 57 subjects, 4-option multiple choice.

Source: Hugging Face ``cais/mmlu`` (config ``all``), pinned to a git revision for reproducibility.
"""

from __future__ import annotations

import io
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pyarrow.parquet as pq

from frontierlm.core.config import get_settings
from frontierlm.modules.datasets.loaders.base import DatasetLoader, LoadedDataset, NormalizedSample

LETTERS = ("A", "B", "C", "D")
HF_REPO = "cais/mmlu"
SPLITS = ("test", "validation", "dev")

# subject -> (subcategory, category) — from the official MMLU categorisation.
SUBJECTS: dict[str, tuple[str, str]] = {
    "abstract_algebra": ("math", "STEM"),
    "anatomy": ("health", "Other"),
    "astronomy": ("physics", "STEM"),
    "business_ethics": ("business", "Other"),
    "clinical_knowledge": ("health", "Other"),
    "college_biology": ("biology", "STEM"),
    "college_chemistry": ("chemistry", "STEM"),
    "college_computer_science": ("computer science", "STEM"),
    "college_mathematics": ("math", "STEM"),
    "college_medicine": ("health", "Other"),
    "college_physics": ("physics", "STEM"),
    "computer_security": ("computer science", "STEM"),
    "conceptual_physics": ("physics", "STEM"),
    "econometrics": ("economics", "Social Sciences"),
    "electrical_engineering": ("engineering", "STEM"),
    "elementary_mathematics": ("math", "STEM"),
    "formal_logic": ("philosophy", "Humanities"),
    "global_facts": ("other", "Other"),
    "high_school_biology": ("biology", "STEM"),
    "high_school_chemistry": ("chemistry", "STEM"),
    "high_school_computer_science": ("computer science", "STEM"),
    "high_school_european_history": ("history", "Humanities"),
    "high_school_geography": ("geography", "Social Sciences"),
    "high_school_government_and_politics": ("politics", "Social Sciences"),
    "high_school_macroeconomics": ("economics", "Social Sciences"),
    "high_school_mathematics": ("math", "STEM"),
    "high_school_microeconomics": ("economics", "Social Sciences"),
    "high_school_physics": ("physics", "STEM"),
    "high_school_psychology": ("psychology", "Social Sciences"),
    "high_school_statistics": ("math", "STEM"),
    "high_school_us_history": ("history", "Humanities"),
    "high_school_world_history": ("history", "Humanities"),
    "human_aging": ("health", "Other"),
    "human_sexuality": ("culture", "Social Sciences"),
    "international_law": ("law", "Humanities"),
    "jurisprudence": ("law", "Humanities"),
    "logical_fallacies": ("philosophy", "Humanities"),
    "machine_learning": ("computer science", "STEM"),
    "management": ("business", "Other"),
    "marketing": ("business", "Other"),
    "medical_genetics": ("health", "Other"),
    "miscellaneous": ("other", "Other"),
    "moral_disputes": ("philosophy", "Humanities"),
    "moral_scenarios": ("philosophy", "Humanities"),
    "nutrition": ("health", "Other"),
    "philosophy": ("philosophy", "Humanities"),
    "prehistory": ("history", "Humanities"),
    "professional_accounting": ("other", "Other"),
    "professional_law": ("law", "Humanities"),
    "professional_medicine": ("health", "Other"),
    "professional_psychology": ("psychology", "Social Sciences"),
    "public_relations": ("politics", "Social Sciences"),
    "security_studies": ("politics", "Social Sciences"),
    "sociology": ("culture", "Social Sciences"),
    "us_foreign_policy": ("politics", "Social Sciences"),
    "virology": ("health", "Other"),
    "world_religions": ("philosophy", "Humanities"),
}


def subject_display_name(subject: str) -> str:
    return subject.replace("_", " ").title().replace("Us ", "US ")


def normalize_rows(split: str, rows: list[dict[str, Any]]) -> list[NormalizedSample]:
    """Convert raw ``cais/mmlu`` rows (question, subject, choices, answer:int) to samples."""
    samples: list[NormalizedSample] = []
    for ordinal, row in enumerate(rows):
        subject = str(row["subject"])
        choices = [str(c) for c in row["choices"]]
        answer_index = int(row["answer"])
        if len(choices) != len(LETTERS):
            raise ValueError(f"{split}[{ordinal}] has {len(choices)} choices, expected 4")
        if not 0 <= answer_index < len(LETTERS):
            raise ValueError(f"{split}[{ordinal}] has invalid answer index {answer_index}")
        subcategory, category = SUBJECTS.get(subject, ("other", "Other"))
        samples.append(
            NormalizedSample(
                split=split,
                ordinal=ordinal,
                external_id=f"{split}:{ordinal:05d}",
                subset=subject,
                category=category,
                input={
                    "question": str(row["question"]).strip(),
                    "choices": choices,
                    "subject": subject,
                    "subject_name": subject_display_name(subject),
                },
                reference={"answer": LETTERS[answer_index], "answer_index": answer_index},
                metadata={"subcategory": subcategory},
            )
        )
    return samples


class MMLULoader(DatasetLoader):
    slug = "mmlu"
    name = "MMLU"
    description = (
        "Massive Multitask Language Understanding: 57 subjects across STEM, humanities, "
        "social sciences and more, as 4-option multiple-choice questions."
    )
    task_type = "multiple_choice"
    category = "knowledge"
    source = {"type": "huggingface", "repo": HF_REPO, "config": "all", "license": "MIT"}
    default_eval_split = "test"
    default_fewshot_split = "dev"
    default_evaluator = "mcq_letter"

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def load(self, options: dict[str, Any]) -> LoadedDataset:
        hf = get_settings().huggingface_endpoint.rstrip("/")
        splits = options.get("splits") or list(SPLITS)
        async with self._client_ctx() as client:
            revision = options.get("revision") or await self._resolve_revision(client, hf)
            samples: list[NormalizedSample] = []
            for split in splits:
                url = f"{hf}/datasets/{HF_REPO}/resolve/{revision}/all/{split}-00000-of-00001.parquet"
                resp = await client.get(url, follow_redirects=True)
                resp.raise_for_status()
                rows = pq.read_table(io.BytesIO(resp.content)).to_pylist()
                samples.extend(normalize_rows(split, rows))
        subsets = {
            s: {"name": subject_display_name(s), "category": cat, "subcategory": sub}
            for s, (sub, cat) in SUBJECTS.items()
        }
        return LoadedDataset(source_revision=revision, samples=samples, subsets=subsets)

    @asynccontextmanager
    async def _client_ctx(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._client is not None:  # injected (tests) — caller owns its lifecycle
            yield self._client
            return
        async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=15.0)) as client:
            yield client

    @staticmethod
    async def _resolve_revision(client: httpx.AsyncClient, hf: str) -> str:
        resp = await client.get(f"{hf}/api/datasets/{HF_REPO}/revision/main")
        resp.raise_for_status()
        return str(resp.json()["sha"])
