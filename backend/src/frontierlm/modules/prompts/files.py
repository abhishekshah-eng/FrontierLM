"""Text out of an uploaded prompt file (.txt/.md as is, .pdf page by page). Nothing is stored:
the text goes back to the editor to review before saving."""

from __future__ import annotations

import io
import re

from frontierlm.core.errors import ValidationError

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 200_000
TEXT_EXT = (".txt", ".md", ".prompt", ".jinja", ".j2")


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16") if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def extract_text(name: str, data: bytes) -> dict[str, object]:
    if not data:
        raise ValidationError("the file is empty")
    if len(data) > MAX_BYTES:
        raise ValidationError("the file is larger than 10 MB")
    lower = name.lower()
    pages: int | None = None
    if lower.endswith(".pdf") or data[:5] == b"%PDF-":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ValidationError("the PDF is password-protected")
            parts = [page.extract_text() or "" for page in reader.pages]
        except PdfReadError as exc:
            raise ValidationError(f"couldn't read the PDF: {exc}") from exc
        pages = len(parts)
        text = _tidy("\n\n".join(p.strip() for p in parts))
        if not text:
            raise ValidationError("the PDF has no text layer (it may be a scanned image)")
    elif lower.endswith(TEXT_EXT) or "." not in lower.rsplit("/", 1)[-1]:
        text = _tidy(_decode(data))
    else:
        raise ValidationError("use a .txt, .md or .pdf file")
    truncated = len(text) > MAX_CHARS
    return {"name": name, "text": text[:MAX_CHARS], "pages": pages, "truncated": truncated}
