"""Images reach Gemini/Vertex as inline base64 parts placed before the instruction text."""

from __future__ import annotations

import base64

from frontierlm.modules.inference.adapters import ADAPTERS
from frontierlm.modules.inference.adapters.gemini import build_payload
from frontierlm.modules.inference.media import input_image_refs
from frontierlm.modules.inference.types import ImageInput, InferenceRequest

JPEG = b"\xff\xd8\xff\xe0fake-jpeg"


def _request(images: list[ImageInput]) -> InferenceRequest:
    return InferenceRequest(
        messages=[
            {"role": "system", "content": "You audit PODs."},
            {"role": "user", "content": "Example?"},
            {"role": "assistant", "content": "{}"},
            {"role": "user", "content": "Audit the attached image."},
        ],
        params={"temperature": 0},
        images=images,
    )


def test_image_goes_first_in_the_last_user_turn() -> None:
    img = ImageInput(mime="image/jpeg", data=JPEG, sha256="ab" * 32, asset_id="a1")
    payload = build_payload(_request([img]))
    first, _, last = payload["contents"]
    assert first["parts"] == [{"text": "Example?"}]  # few-shot turns stay text-only
    assert last["parts"][0] == {
        "inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(JPEG).decode()}
    }
    assert last["parts"][1] == {"text": "Audit the attached image."}
    assert payload["systemInstruction"] == {"parts": [{"text": "You audit PODs."}]}


def test_no_images_keeps_the_text_only_payload() -> None:
    payload = build_payload(_request([]))
    assert payload["contents"][-1]["parts"] == [{"text": "Audit the attached image."}]


def test_stored_reference_has_no_image_bytes() -> None:
    ref = ImageInput(mime="image/png", data=b"12345", sha256="cd" * 32, asset_id="a2").ref()
    assert ref == {"asset_id": "a2", "sha256": "cd" * 32, "mime": "image/png", "bytes": 5}


def test_only_input_images_are_sent() -> None:
    assets = [
        {"kind": "image", "role": "input", "sha256": "1"},
        {"kind": "image", "role": "reference", "sha256": "2"},
        {"kind": "audio", "role": "input", "sha256": "3"},
        {"kind": "auto", "mime": "image/webp", "sha256": "4"},
    ]
    assert [a["sha256"] for a in input_image_refs(assets)] == ["1", "4"]


def test_which_adapters_send_images() -> None:
    assert {name for name, cls in ADAPTERS.items() if cls.supports_images} == {"gemini", "vertex_ai", "mock"}


def test_long_answers_fit_the_score_columns() -> None:
    from frontierlm.modules.evaluation.service import ANSWER_CHARS, _clip

    long = '{"needs_reupload": false, "lrn": "' + "9" * 300 + '"}'
    assert len(_clip(long) or "") == ANSWER_CHARS and (_clip(long) or "").endswith("…")
    assert _clip("A") == "A" and _clip(None) is None
