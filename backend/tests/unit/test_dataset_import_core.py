import random

import pytest
from pydantic import ValidationError

from frontierlm.modules.dataset_imports.domain import (
    FieldMapping,
    FieldSource,
    MappingSpec,
    SamplingSpec,
    TransformStep,
)
from frontierlm.modules.dataset_imports.normalizer import DuplicateTracker, IssueCode, RawRecord, normalize
from frontierlm.modules.dataset_imports.paths import MISSING, get_path
from frontierlm.modules.dataset_imports.sampling import Candidate, allocate, rank, select


def fm(target, path=None, *, kind="path", transforms=(), **kw):
    src = FieldSource(kind=kind, path=path, **kw) if kind == "path" else FieldSource(kind=kind, **kw)
    return FieldMapping(
        target=target, source=src, transforms=[TransformStep(op=o, args=a) for o, a in transforms]
    )


MCQ = MappingSpec(
    task_type="multiple_choice",
    fields=[
        fm("external_id", "id"),
        fm("input.question", "q", transforms=[("strip", {})]),
        fm("input.choices", kind="combine", paths=["A", "B", "C", "D"]),
        fm("reference.answer", "label"),
        fm("subset", "subject"),
    ],
)


def rec(**data):
    return RawRecord(data=data, file="test.csv", row=1, split_hint="test")


def test_paths():
    r = {"a": {"b": [{"c": 1}, {"c": 2}]}}
    assert get_path(r, "a.b[1].c") == 2
    assert get_path(r, "a.b[5].c") is MISSING
    assert get_path(r, "x") is MISSING


def test_mcq_combine_and_answer_normalization():
    for label, expected in [(2, "C"), ("c", "C"), ("2", "C"), ("Paris", "C")]:
        out, issues = normalize(
            rec(
                id="1",
                q="  Capital? ",
                A="Rome",
                B="Oslo",
                C="Paris",
                D="Bern",
                label=label,
                subject="geo",
                extra=5,
            ),
            MCQ,
        )
        assert issues == [], issues
        assert out.input == {"question": "Capital?", "choices": ["Rome", "Oslo", "Paris", "Bern"]}
        assert out.reference == {"answer": expected, "answer_index": 2}
        assert out.metadata == {"extra": 5}  # unmapped field preserved
        assert out.split == "test" and out.subset == "geo"


def test_mcq_invalid_answer_and_missing_question():
    _, issues = normalize(rec(id="1", q="Q", A="x", B="y", label="Z"), MCQ)
    assert [i.code for i in issues] == [IssueCode.INVALID_VALUE]
    _, issues = normalize(rec(id="1", A="x", B="y", label=0), MCQ)
    assert issues[0].code == IssueCode.MISSING_REQUIRED and issues[0].field == "input.question"


def test_transforms_defaults_and_template():
    spec = MappingSpec(
        task_type="short_answer",
        fields=[
            fm("input.question", kind="template", template="{title}\n\n{body}"),
            fm("reference.answer", "ans", transforms=[("regex_extract", {"pattern": r"####\s*(-?\d+)"})]),
            fm("category", "cat").model_copy(update={"default": "general"}),
        ],
        unmapped="drop",
    )
    out, issues = normalize(rec(title="T", body="B", ans="work... #### 42", junk=1), spec)
    assert issues == []
    assert out.input["question"] == "T\n\nB" and out.reference["answer"] == "42"
    assert out.category == "general" and out.metadata == {}
    _, issues = normalize(rec(title="T", body="B", ans="no answer"), spec)
    assert issues[0].code == IssueCode.TRANSFORM_ERROR


def test_binary_in_text_field_is_rejected():
    spec = MappingSpec(
        task_type="short_answer", fields=[fm("input.question", "img"), fm("reference.answer", "a")]
    )
    _, issues = normalize(rec(img=b"\x89PNG", a="x"), spec)
    assert issues[0].code == IssueCode.INVALID_TYPE


def test_invalid_recipes_are_rejected():
    with pytest.raises(ValidationError):
        fm("answer", "x")  # bad target
    with pytest.raises(ValidationError):
        FieldMapping(
            target="input.q", source=FieldSource(kind="path", path="x"), transforms=[TransformStep(op="eval")]
        )
    with pytest.raises(ValidationError):
        MappingSpec(task_type="math", fields=[fm("input.question", "a"), fm("input.question", "b")])
    with pytest.raises(ValidationError):
        SamplingSpec(enabled=True, size_mode="percent", size=150)


def test_duplicates():
    t = DuplicateTracker()
    a, _ = normalize(rec(id="1", q="Q", A="x", B="y", label=0), MCQ)
    b, _ = normalize(rec(id="1", q="Q2", A="x", B="y", label=0), MCQ)
    c, _ = normalize(rec(id="3", q="Q", A="x", B="y", label=0), MCQ)
    assert t.check(a) is None
    assert t.check(b).code == IssueCode.DUPLICATE_ID
    assert t.check(c).code == IssueCode.DUPLICATE_CONTENT


def _cands(n, seed, strata=("a",)):
    return [
        Candidate(index=i, rank=rank(seed, f"id-{i}"), stratum=(strata[i % len(strata)],)) for i in range(n)
    ]


def test_deterministic_sampling_is_stable_and_order_independent():
    spec = SamplingSpec(enabled=True, size=100, method="deterministic")
    first, _ = select(_cands(1000, 42), spec)
    shuffled = _cands(1000, 42)
    random.Random(7).shuffle(shuffled)
    again, _ = select(shuffled, spec)
    assert first == again and len(first) == 100
    other, _ = select(_cands(1000, 43), spec)
    assert other != first  # a different seed gives a different sample


def test_percent_and_stratified_allocation():
    spec = SamplingSpec(enabled=True, size_mode="percent", size=10, stratify_by=["category"])
    cands = _cands(1000, 1, strata=("x", "y", "y", "y"))  # 25% / 75%
    keep, summary = select(cands, spec)
    assert len(keep) == 100
    assert summary["strata"]["x"]["selected"] == 25 and summary["strata"]["y"]["selected"] == 75
    assert allocate({("a",): 1, ("b",): 1, ("c",): 1}, 2) == {("a",): 1, ("b",): 1, ("c",): 0}
    assert sum(allocate({("a",): 7, ("b",): 5, ("c",): 3}, 10).values()) == 10
