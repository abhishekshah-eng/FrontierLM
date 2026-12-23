from dataclasses import dataclass

import pytest

from frontierlm.core.errors import ValidationError
from frontierlm.modules.datasets.loaders.mmlu import normalize_rows
from frontierlm.modules.experiments.sampling import select_samples
from frontierlm.modules.prompts.renderer import render_messages
from frontierlm.seed import MMLU_FIVE_SHOT, MMLU_ZERO_SHOT


@dataclass
class S:
    external_id: str
    subset: str | None
    ordinal: int


SAMPLES = [S(f"test:{i:05d}", "a" if i % 2 else "b", i) for i in range(100)]


def test_select_samples_is_deterministic_and_respects_limits() -> None:
    one = select_samples(SAMPLES, subsets=None, max_per_subset=5, max_total=None, seed=1)
    two = select_samples(SAMPLES, subsets=None, max_per_subset=5, max_total=None, seed=1)
    assert [s.external_id for s in one] == [s.external_id for s in two]
    assert len(one) == 10
    other_seed = select_samples(SAMPLES, subsets=None, max_per_subset=5, max_total=None, seed=2)
    assert {s.external_id for s in other_seed} != {s.external_id for s in one}
    only_a = select_samples(SAMPLES, subsets=["a"], max_per_subset=None, max_total=7, seed=0)
    assert len(only_a) == 7 and all(s.subset == "a" for s in only_a)


def test_mmlu_normalization() -> None:
    rows = [{"question": " What? ", "subject": "anatomy", "choices": ["w", "x", "y", "z"], "answer": 2}]
    [s] = normalize_rows("test", rows)
    assert s.external_id == "test:00000"
    assert s.reference == {"answer": "C", "answer_index": 2}
    assert s.category == "Other" and s.input["subject_name"] == "Anatomy"
    with pytest.raises(ValueError):
        normalize_rows("test", [{**rows[0], "choices": ["a", "b"]}])


SAMPLE = {
    "question": "Capital of France?",
    "choices": ["Paris", "Rome", "Oslo", "Bern"],
    "subject_name": "Geography",
}


def test_zero_shot_prompt_renders_choices() -> None:
    [msg] = render_messages(
        system_prompt=MMLU_ZERO_SHOT.system_prompt,
        user_template=MMLU_ZERO_SHOT.user_template,
        sample_input=SAMPLE,
    )
    assert msg.role == "user"
    assert "A. Paris\nB. Rome\nC. Oslo\nD. Bern" in msg.content
    assert msg.content.endswith('"Answer: X".')


def test_five_shot_prompt_includes_examples() -> None:
    examples = [{"input": {**SAMPLE, "question": f"Q{i}"}, "reference": {"answer": "A"}} for i in range(5)]
    system, user = render_messages(
        system_prompt=MMLU_FIVE_SHOT.system_prompt,
        user_template=MMLU_FIVE_SHOT.user_template,
        sample_input=SAMPLE,
        examples=examples,
    )
    assert system.role == "system"
    assert user.content.count("Answer: A") == 5
    assert user.content.endswith("Answer:")


def test_render_rejects_unknown_variables() -> None:
    with pytest.raises(ValidationError):
        render_messages(system_prompt=None, user_template="{{ nope }}", sample_input=SAMPLE)
