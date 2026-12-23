"""Idempotent seed data: MMLU prompts, Gemini models/deployments, default inference configs.

Prices and free-tier rate limits are defaults at time of writing — edit them in the registry.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.logging import get_logger
from frontierlm.modules.prompts.models import PromptTemplate
from frontierlm.modules.prompts.schemas import PromptTemplateCreate
from frontierlm.modules.prompts.service import PromptService
from frontierlm.modules.registry.models import Deployment, Model, ModelType, Pathway
from frontierlm.modules.registry.schemas import GenerationParams, InferenceConfigCreate
from frontierlm.modules.registry.service import RegistryService

log = get_logger(__name__)

_CHOICES = "{% for choice in choices %}{{ letters[loop.index0] }}. {{ choice }}\n{% endfor %}"

MMLU_ZERO_SHOT = PromptTemplateCreate(
    slug="mmlu-0shot",
    name="MMLU zero-shot (instruction)",
    description="Instruction-style zero-shot prompt; the model must reply with 'Answer: <letter>'.",
    task_type="multiple_choice",
    system_prompt=None,
    user_template=(
        "The following is a multiple choice question about {{ subject_name }}.\n\n"
        "{{ question }}\n\n" + _CHOICES + "\n"
        'Answer with only the letter of the correct option, in the format "Answer: X".'
    ),
    default_num_shots=0,
    notes="Default MMLU prompt for chat models.",
)

MMLU_FIVE_SHOT = PromptTemplateCreate(
    slug="mmlu-5shot",
    name="MMLU 5-shot (original format)",
    description="Original Hendrycks et al. format with 5 dev-set exemplars from the same subject.",
    task_type="multiple_choice",
    system_prompt="Answer each question with the letter of the correct option only.",
    user_template=(
        "The following are multiple choice questions (with answers) about {{ subject_name }}.\n\n"
        "{% for ex in examples %}{{ ex.input.question }}\n"
        "{% for choice in ex.input.choices %}{{ letters[loop.index0] }}. {{ choice }}\n{% endfor %}"
        "Answer: {{ ex.reference.answer }}\n\n{% endfor %}"
        "{{ question }}\n" + _CHOICES + "Answer:"
    ),
    default_num_shots=5,
    notes="Use with protocol num_shots=5, fewshot_split=dev.",
)

GEMINI_MODELS = [
    # slug, display, family, in $/Mtok, out $/Mtok, free-tier RPM
    ("gemini-2.5-flash", "Gemini 2.5 Flash", "gemini-2.5", "0.30", "2.50", 10),
    ("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite", "gemini-2.5", "0.10", "0.40", 15),
    ("gemini-2.5-pro", "Gemini 2.5 Pro", "gemini-2.5", "1.25", "10.00", 5),
]

CONFIGS = [
    InferenceConfigCreate(
        name="greedy · no thinking · 256 tok",
        params=GenerationParams(temperature=0.0, max_output_tokens=256, thinking_budget=0),
        description="Deterministic, thinking disabled. Fast and cheap; good default for MCQ.",
    ),
    InferenceConfigCreate(
        name="greedy · thinking 1k · 2048 tok",
        params=GenerationParams(temperature=0.0, max_output_tokens=2048, thinking_budget=1024),
        description="Deterministic with a 1k-token reasoning budget (required for Pro models).",
    ),
]


async def seed(session: AsyncSession) -> None:
    prompts = PromptService(session)
    for body in (MMLU_ZERO_SHOT, MMLU_FIVE_SHOT):
        if not await session.scalar(select(PromptTemplate).where(PromptTemplate.slug == body.slug)):
            await prompts.create_template(body)
            log.info("seed.prompt", slug=body.slug)

    for slug, display, family, pin, pout, rpm in GEMINI_MODELS:
        model = await session.scalar(select(Model).where(Model.slug == slug))
        if model is None:
            model = Model(
                slug=slug,
                display_name=display,
                provider="Google",
                family=family,
                model_type=ModelType.PROPRIETARY,
                context_window=1_048_576,
                input_price_per_mtok=Decimal(pin),
                output_price_per_mtok=Decimal(pout),
            )
            session.add(model)
            await session.flush()
            log.info("seed.model", slug=slug)
        name = f"{slug} (Gemini API)"
        if not await session.scalar(select(Deployment).where(Deployment.name == name)):
            session.add(
                Deployment(
                    model_id=model.id,
                    name=name,
                    pathway=Pathway.API,
                    adapter="gemini",
                    provider_model_id=slug,
                    credential_ref="GEMINI_API_KEY",
                    rate_limit_rpm=rpm,
                    max_concurrency=4,
                )
            )

    registry = RegistryService(session)
    for cfg in CONFIGS:
        await registry.create_inference_config(cfg)
    await session.flush()
