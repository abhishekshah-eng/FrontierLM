from frontierlm.modules.dataset_imports.assets import kind_from_name, sniff
from frontierlm.modules.dataset_imports.domain import MappingSpec
from frontierlm.modules.dataset_imports.inspection import describe_schema, suggest_mapping
from frontierlm.modules.dataset_imports.normalizer import RawRecord, normalize


def suggest(rows, hints=(None,)):
    schema = describe_schema(rows)
    s = suggest_mapping(schema, list(hints))
    spec = MappingSpec.model_validate(s["mapping"])  # suggestions are always valid recipes
    return schema, spec, s["notes"]


def targets(spec):
    return {f.target: (f.source.path or f.source.paths, [t.op for t in f.transforms]) for f in spec.fields}


def test_mmlu_shape():
    rows = [
        {"question": f"Q{i}", "subject": "anatomy", "choices": ["a", "b", "c", "d"], "answer": i % 4}
        for i in range(20)
    ]
    schema, spec, _ = suggest(rows, ["test"])
    assert spec.task_type == "multiple_choice"
    t = targets(spec)
    assert t["input.question"][0] == "question" and t["input.choices"][0] == "choices"
    assert t["reference.answer"] == ("answer", []) and t["subset"][0] == "subject"
    by_path = {f["path"]: f for f in schema}
    assert by_path["choices"]["role"] == "choices" and by_path["choices"]["list_length"] == [4, 4]
    out, issues = normalize(RawRecord(rows[3], "f", 1, "test"), spec)
    assert not issues and out.reference["answer"] == "D"


def test_letter_columns_and_one_based_answers():
    rows = [
        {"ID": str(i), "Question": "q", "A": "1", "B": "2", "C": "3", "D": "4", "Answer": str(1 + i % 4)}
        for i in range(12)
    ]
    _, spec, notes = suggest(rows)
    t = targets(spec)
    assert t["input.choices"][0] == ["A", "B", "C", "D"]
    assert t["reference.answer"][1] == ["index_to_letter"] and t["external_id"][0] == "ID"
    out, _ = normalize(RawRecord(rows[0], "f", 1, None), spec)
    assert out.reference["answer"] == "A"
    assert any("1-based" in n for n in notes)


def test_gsm8k_math_extracts_final_answer():
    rows = [{"question": "Tom has 3...", "answer": f"3 + 4 = 7\n#### {i}"} for i in range(5)]
    _, spec, _ = suggest(rows, ["train"])
    assert spec.task_type == "math"
    out, issues = normalize(RawRecord(rows[2], "f", 1, "train"), spec)
    assert not issues and out.reference["answer"] == "2"
    assert "No ID column" in " ".join(suggest(rows)[2])


def test_classification_and_images():
    rows = [{"text": "great movie" * 3, "label": i % 2} for i in range(30)]
    assert suggest(rows)[1].task_type == "classification"
    img = [
        {"image": {"bytes": b"\x89PNG\r\n\x1a\n...", "path": "x.png"}, "question": "What?", "answer": "cat"}
        for _ in range(3)
    ]
    schema, spec, _ = suggest(img)
    assert spec.task_type == "multimodal_qa" and spec.assets[0].path == "image"
    assert {f["path"]: f["role"] for f in schema}["image"] == "asset"


def test_asset_sniffing():
    assert sniff(b"\x89PNG\r\n\x1a\nxxxx") == ("image", "image/png")
    assert sniff(b"%PDF-1.7") == ("pdf", "application/pdf")
    assert sniff(b"RIFF\x00\x00\x00\x00WAVEfmt") == ("audio", "audio/wav")
    assert sniff(b"\x00\x00\x00\x18ftypmp42") == ("video", "video/mp4")
    assert sniff(b"hello") is None
    assert kind_from_name("imgs/a.JPG?x=1") == ("image", "image/jpeg")
