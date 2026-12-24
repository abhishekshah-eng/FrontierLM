"""Small WebP thumbnails for the review and explorer screens (Pillow, off the event loop)."""

from __future__ import annotations

import io

ALLOWED_WIDTHS = (96, 160, 320, 640)


def nearest_width(w: int) -> int:
    return min(ALLOWED_WIDTHS, key=lambda a: abs(a - w))


def make_thumbnail(data: bytes, width: int) -> bytes | None:
    """WebP thumbnail, or None when the bytes aren't a decodable image."""
    from PIL import Image, ImageOps

    try:
        with Image.open(io.BytesIO(data)) as src:
            src.draft("RGB", (width * 2, width * 2))  # fast JPEG downscale while decoding
            im: Image.Image = ImageOps.exif_transpose(src)
            im.thumbnail((width, width * 4))
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "WEBP", quality=78, method=4)
            return out.getvalue()
    except Exception:
        return None
