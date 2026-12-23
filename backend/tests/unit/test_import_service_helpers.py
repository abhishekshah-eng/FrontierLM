from frontierlm.modules.dataset_imports.domain import MappingSpec
from frontierlm.modules.dataset_imports.inspector import preview_safe
from frontierlm.modules.dataset_imports.normalizer import RawRecord, normalize
from frontierlm.modules.dataset_imports.service import default_name

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40


def test_default_names_are_readable():
    assert default_name("quiz_questions.csv") == "Quiz questions"
    assert default_name("https://x.io/a/my-data.jsonl.gz") == "My data"
    assert default_name("https://x.io/bench/arc/test.csv") == "Arc test"
    url = "https://huggingface.co/datasets/openai/gsm8k/resolve/main/main/test-00000-of-00001.parquet"
    assert default_name(url) == "Gsm8k test"


def test_same_text_with_different_assets_is_not_duplicate_content():
    spec = MappingSpec.model_validate(
        {
            "task_type": "multimodal_qa",
            "fields": [
                {"target": "input.question", "source": {"kind": "path", "path": "q"}},
                {"target": "reference.answer", "source": {"kind": "path", "path": "a"}},
            ],
            "assets": [{"path": "img"}],
        }
    )
    a, _ = normalize(RawRecord({"q": "Color?", "a": "red", "img": "1.png"}, "f", 1), spec)
    b, _ = normalize(RawRecord({"q": "Color?", "a": "red", "img": "2.png"}, "f", 2), spec)
    c, _ = normalize(RawRecord({"q": "Color?", "a": "red", "img": "1.png"}, "f", 3), spec)
    assert a and b and c
    assert a.content_key() != b.content_key()
    assert a.content_key() == c.content_key()


def test_preview_replaces_binary_with_descriptor():
    row = preview_safe(
        {"image": {"bytes": PNG, "path": "x.png"}, "raw": PNG, "q": "hi", "n": [1, {"b": b"\x00"}]}
    )
    assert row["image"] == {"__binary__": len(PNG), "mime": "image/png", "path": "x.png"}
    assert row["raw"]["mime"] == "image/png"
    assert row["q"] == "hi"
    assert row["n"][1]["b"]["__binary__"] == 1
