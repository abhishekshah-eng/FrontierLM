from frontierlm.modules.evaluation.evaluators import get_evaluator
from frontierlm.modules.prompts.renderer import render_messages
from frontierlm.seed import GENERIC_TEMPLATES


def score(name, output, reference, sample_input=None):
    return get_evaluator(name).score(sample_input=sample_input or {}, reference=reference, output=output)


def test_exact_match_uses_final_answer_and_normalizes():
    assert score(
        "exact_match", "Let me think.\nAnswer: The Eiffel Tower.", {"answer": "eiffel tower"}
    ).is_correct
    assert score("exact_match", "Paris", {"answer": "paris"}).is_correct
    assert score("exact_match", "Label: **positive**", {"label": "Positive"}).is_correct
    assert score("exact_match", "Answer: Lyon", {"answer": "Paris", "aliases": ["Lyon"]}).is_correct
    r = score("exact_match", "Answer: London", {"answer": "Paris"})
    assert not r.is_correct and r.valid and r.extracted_answer == "London"
    assert not score("exact_match", "", {"answer": "x"}).valid


def test_numeric_match_compares_numbers():
    assert score("numeric_match", "so 3 + 4 = 7\nAnswer: $1,200.00", {"answer": "1200"}).is_correct
    assert score("numeric_match", "The result is \\boxed{18}.", {"answer": "18"}).is_correct
    assert score("numeric_match", "#### 42", {"answer": "42.0"}).is_correct
    assert not score("numeric_match", "Answer: 41", {"answer": "42"}).is_correct
    assert score("numeric_match", "Answer: x + 1", {"answer": "x + 1"}).is_correct  # symbolic → text
    assert not score("numeric_match", "Answer: 1", {"answer": "x + 1"}).is_correct
    assert score("numeric_match", "Answer: yes", {"answer": "Yes"}).is_correct


def test_generic_templates_render():
    inputs = {
        "multiple_choice": {"question": "2+2?", "choices": ["3", "4"]},
        "short_answer": {"question": "Capital of France?"},
        "math": {"question": "1+1?"},
        "classification": {"text": "great!", "labels": ["pos", "neg"]},
        "generation": {"prompt": "Write a haiku."},
        "multimodal_qa": {"question": "What color?"},
        "chat": {
            "messages": [
                {"role": "user", "content": "<image>Is this POD clean?"},
                {"role": "user", "content": [{"type": "text", "text": "Answer in JSON."}]},
            ]
        },
    }
    for t in GENERIC_TEMPLATES:
        msgs = render_messages(
            system_prompt=t.system_prompt, user_template=t.user_template, sample_input=inputs[t.task_type]
        )
        text = msgs[-1].content if hasattr(msgs[-1], "content") else msgs[-1]["content"]
        assert "{{" not in text and text.strip()
        if t.task_type == "classification":
            assert "pos, neg" in text
        if t.task_type == "multiple_choice":
            assert "B. 4" in text
        if t.task_type == "chat":
            assert text == "<image>Is this POD clean?\n\nAnswer in JSON."
