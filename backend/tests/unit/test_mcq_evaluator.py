import pytest

from frontierlm.modules.evaluation.evaluators import get_evaluator
from frontierlm.modules.evaluation.evaluators.mcq import extract_choice

CHOICES = ["Paris", "London", "Berlin", "Madrid"]


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("A", "A"),
        ("(B)", "B"),
        ("C.", "C"),
        ("D) Madrid", "D"),
        ("Answer: B", "B"),
        ("The answer is (C).", "C"),
        ("**Answer:** D", "D"),
        ("Let me think. A is wrong, B is wrong.\nFinal answer: C", "C"),
        ("\\boxed{A}", "A"),
        ("<think>maybe B</think>Answer: D", "D"),
        ("Berlin", "C"),
        ("I believe option B is correct", "B"),
        ("", None),
        ("I am not sure.", None),
        ("A or B, it depends", None),  # hedged answers are not credited
    ],
)
def test_extract_choice(output: str, expected: str | None) -> None:
    letter, _ = extract_choice(output, CHOICES)
    assert letter == expected


def test_evaluator_scores_correct_and_invalid() -> None:
    ev = get_evaluator("mcq_letter")
    ok = ev.score(sample_input={"choices": CHOICES}, reference={"answer": "C"}, output="Answer: C")
    assert ok.is_correct and ok.valid and ok.score == 1.0
    bad = ev.score(sample_input={"choices": CHOICES}, reference={"answer": "C"}, output="no idea")
    assert not bad.valid and not bad.is_correct and bad.score == 0.0
