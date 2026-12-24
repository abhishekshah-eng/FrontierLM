"""Idempotent seed data: MMLU prompts, Gemini models + capabilities, the mock baseline.

Inference configs are NOT seeded here — they live as YAML in ``configs/inference`` and are
loaded with ``frontierlm configs sync``. Prices and free-tier rate limits are defaults at time
of writing — edit them in the registry.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frontierlm.core.logging import get_logger
from frontierlm.modules.prompts.models import PromptTemplate
from frontierlm.modules.prompts.schemas import PromptTemplateCreate
from frontierlm.modules.prompts.service import PromptService
from frontierlm.modules.registry.capabilities import ModelCapabilities
from frontierlm.modules.registry.models import Deployment, Model, ModelType, Pathway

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

# Generic templates for imported (custom) datasets — one per canonical task type. Templates see
# the sample's ``input`` fields at the top level (question, choices, text, prompt, labels…).
GENERIC_TEMPLATES = [
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-mcq-0shot",
        name="Multiple choice (generic)",
        description="Any multiple-choice dataset: question + lettered options; reply 'Answer: X'.",
        task_type="multiple_choice",
        user_template=(
            "{% if input.get('context') %}{{ input.get('context') }}\n\n{% endif %}{{ question }}\n\n"
            + _CHOICES
            + "\n"
            'Answer with only the letter of the correct option, in the format "Answer: X".'
        ),
        notes="Pair with evaluator mcq_letter.",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-short-answer",
        name="Short answer (generic)",
        description="Question → concise answer on a final 'Answer:' line.",
        task_type="short_answer",
        user_template=(
            "{% if input.get('context') %}{{ input.get('context') }}\n\n{% endif %}{{ question }}\n\n"
            'Give a short, direct answer. End with a line of the form "Answer: <answer>".'
        ),
        notes="Pair with evaluator exact_match.",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-math-cot",
        name="Math, step by step (generic)",
        description="Reason step by step, then give the final answer on an 'Answer:' line.",
        task_type="math",
        user_template=(
            "Solve the following problem. Think step by step, then write the final answer on its own line "
            'as "Answer: <number or expression>".\n\n{{ question }}'
        ),
        notes="Pair with evaluator numeric_match (or exact_match for symbolic answers).",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-classification",
        name="Classification (generic)",
        description="Assign one label to a text; uses input.labels when the dataset provides them.",
        task_type="classification",
        user_template=(
            "{{ input.get('instruction') or 'Classify the following text.' }}\n\n"
            "Text: {{ text }}\n\n"
            "{% if input.get('labels') %}Possible labels: {{ input['labels'] | join(', ') }}\n\n{% endif %}"
            'Reply in the format "Label: <label>".'
        ),
        notes="Pair with evaluator exact_match.",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-generation",
        name="Open generation (generic)",
        description="Passes input.prompt through unchanged (no automatic scoring yet).",
        task_type="generation",
        user_template="{{ prompt }}",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-multimodal-qa",
        name="Visual question answering (generic)",
        description="Question about attached media; short answer on an 'Answer:' line.",
        task_type="multimodal_qa",
        user_template=('{{ question }}\n\nAnswer briefly. End with a line of the form "Answer: <answer>".'),
        notes="Media is attached by the executor for models that accept images.",
    ),
    PromptTemplateCreate(
        default_num_shots=0,
        slug="generic-chat",
        name="Chat transcript (generic)",
        description="Replays the conversation's turns (without the final reply) as one prompt.",
        task_type="chat",
        user_template=(
            "{% for m in input.messages %}"
            "{% if m.content is string %}{{ m.content }}"
            "{% else %}{% for c in m.content %}{{ c.get('text', '') }}{% endfor %}{% endif %}"
            "{% if not loop.last %}\n\n{% endif %}"
            "{% endfor %}"
        ),
        notes="Pair with evaluator exact_match; attached images are stored but not yet sent to models.",
    ),
]

GEMINI_MODELS = [
    # slug, display, family, in $/Mtok, out $/Mtok, free-tier RPM, capabilities
    (
        "gemini-2.5-flash",
        "Gemini 2.5 Flash",
        "gemini-2.5",
        "0.30",
        "2.50",
        10,
        ModelCapabilities(
            thinking="optional",
            thinking_control="budget",
            thinking_budget_range=(1, 24576),
            max_output_tokens=65536,
        ),
    ),
    (
        "gemini-2.5-flash-lite",
        "Gemini 2.5 Flash-Lite",
        "gemini-2.5",
        "0.10",
        "0.40",
        15,
        ModelCapabilities(
            thinking="optional",
            thinking_control="budget",
            thinking_budget_range=(512, 24576),
            max_output_tokens=65536,
        ),
    ),
    (
        "gemini-2.5-pro",
        "Gemini 2.5 Pro",
        "gemini-2.5",
        "1.25",
        "10.00",
        5,
        ModelCapabilities(
            thinking="required",
            thinking_control="budget",
            thinking_budget_range=(128, 32768),
            max_output_tokens=65536,
        ),
    ),
]

MOCK_SLUG = "mock-random"


async def _upsert_model(session: AsyncSession, slug: str, **fields) -> Model:
    model = await session.scalar(select(Model).where(Model.slug == slug))
    if model is None:
        model = Model(slug=slug, **fields)
        session.add(model)
        await session.flush()
        log.info("seed.model", slug=slug)
    elif not model.capabilities:  # backfill capabilities on models seeded before they existed
        model.capabilities = fields["capabilities"]
    return model


async def _ensure_deployment(session: AsyncSession, model: Model, name: str, **fields) -> None:
    if not await session.scalar(select(Deployment).where(Deployment.name == name)):
        session.add(Deployment(model_id=model.id, name=name, **fields))


async def seed(session: AsyncSession) -> None:
    prompts = PromptService(session)
    for body in (MMLU_ZERO_SHOT, MMLU_FIVE_SHOT, *GENERIC_TEMPLATES):
        if not await session.scalar(select(PromptTemplate).where(PromptTemplate.slug == body.slug)):
            await prompts.create_template(body)
            log.info("seed.prompt", slug=body.slug)

    for slug, display, family, pin, pout, rpm, caps in GEMINI_MODELS:
        model = await _upsert_model(
            session,
            slug,
            display_name=display,
            provider="Google",
            family=family,
            model_type=ModelType.PROPRIETARY,
            context_window=1_048_576,
            input_price_per_mtok=Decimal(pin),
            output_price_per_mtok=Decimal(pout),
            capabilities=caps.model_dump(mode="json"),
        )
        await _ensure_deployment(
            session,
            model,
            f"{slug} (Gemini API)",
            pathway=Pathway.API,
            adapter="gemini",
            provider_model_id=slug,
            credential_ref="GEMINI_API_KEY",
            rate_limit_rpm=rpm,
            max_concurrency=4,
        )

    # Offline baseline: exercises the whole pipeline with no network calls (~25% on 4-way MCQ).
    mock = await _upsert_model(
        session,
        MOCK_SLUG,
        display_name="Mock (random baseline)",
        provider="FrontierLM",
        family="baseline",
        model_type=ModelType.OPEN_WEIGHT,
        description="Deterministic pseudo-random answers. Use it to test the pipeline without an API key.",
        capabilities=ModelCapabilities().model_dump(mode="json"),
    )
    await _ensure_deployment(
        session,
        mock,
        "mock-random (local)",
        pathway=Pathway.GPU,
        adapter="mock",
        provider_model_id="mock",
        max_concurrency=16,
        settings={"failure_rate": 0.05, "latency_ms": 30},
    )
    await session.flush()
