"""Prompt file import: text files as written, PDFs page by page, clear errors otherwise."""

from __future__ import annotations

import pytest

from frontierlm.core.errors import ValidationError
from frontierlm.modules.prompts.files import extract_text
from frontierlm.modules.prompts.renderer import template_variables
from frontierlm.modules.prompts.service import slugify


def tiny_pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of Helvetica text per page."""
    objs: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font = 3 + 2 * len(pages)
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        objs.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def test_text_file_keeps_template_and_tidies_line_endings() -> None:
    raw = "\ufeffAnswer the question.\r\n\r\n\r\n\r\nQ: {{ question }}  \r\nA:".encode()
    out = extract_text("prompt.txt", raw)
    assert out["text"] == "Answer the question.\n\nQ: {{ question }}\nA:"
    assert template_variables(str(out["text"])) == ["question"]
    assert out["pages"] is None and out["truncated"] is False


def test_pdf_text_by_page() -> None:
    out = extract_text("prompt.PDF", tiny_pdf("You are a careful grader.", "Answer with one letter."))
    assert out["pages"] == 2
    assert "careful grader" in str(out["text"]) and "one letter" in str(out["text"])


@pytest.mark.parametrize(
    ("name", "data", "message"),
    [
        ("p.txt", b"", "empty"),
        ("p.docx", b"PK\x03\x04", "use a .txt"),
        ("scan.pdf", tiny_pdf(""), "no text layer"),
    ],
)
def test_bad_files_explain_why(name: str, data: bytes, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        extract_text(name, data)


def test_long_text_is_truncated() -> None:
    out = extract_text("big.md", b"x" * 300_000)
    assert out["truncated"] is True and len(str(out["text"])) == 200_000


def test_slugify() -> None:
    assert slugify("  Gemini MCQ — strict!! ") == "gemini-mcq-strict"
    assert slugify("???") == "prompt"
