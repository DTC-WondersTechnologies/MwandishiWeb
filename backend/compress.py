"""PDF compression with PyMuPDF and Pillow.

The strategy is image-first: most oversized PDFs are big because of embedded
photos and scans, so each unique large image is downsampled and re-encoded as
JPEG, then the document is rewritten with object streams, deflate and garbage
collection. Text and vectors are never rasterised, so the output stays
selectable and searchable.

* light    — keeps resolution, re-encodes only when it clearly saves space
* balanced — caps the long edge at 1600 px, JPEG quality 72
* strong   — caps the long edge at 1200 px, JPEG quality 55

If the rewritten file is not smaller than the input, the original bytes are
returned unchanged so a "compression" never inflates a file.
"""
from __future__ import annotations

import io

import pymupdf as fitz
from PIL import Image, ImageOps

MAX_PAGES = 500

LEVELS = {
    "light": {"max_edge": None, "quality": 85, "min_pixels": 250_000, "min_gain": 0.95},
    "balanced": {"max_edge": 1600, "quality": 72, "min_pixels": 150_000, "min_gain": 0.97},
    "strong": {"max_edge": 1200, "quality": 55, "min_pixels": 80_000, "min_gain": 0.97},
}


class CompressError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _open_pdf(data: bytes) -> fitz.Document:
    if not data:
        raise CompressError("Empty PDF")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise CompressError(f"Could not read PDF: {str(exc)[:160]}") from exc
    if doc.needs_pass:
        doc.close()
        raise CompressError("This PDF is password protected. Remove the password and try again.")
    if doc.page_count == 0:
        doc.close()
        raise CompressError("The PDF has no pages.")
    if doc.page_count > MAX_PAGES:
        doc.close()
        raise CompressError(f"PDF has more than {MAX_PAGES} pages.")
    return doc


def _encode_image(raw: bytes, profile: dict, grayscale: bool) -> bytes | None:
    try:
        with Image.open(io.BytesIO(raw)) as source:
            image = ImageOps.exif_transpose(source)

            # Flatten transparency onto white instead of dropping the alpha
            # channel silently.
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            elif image.mode not in ("RGB", "L"):
                image = image.convert("RGB")

            edge = profile["max_edge"]
            if edge and max(image.size) > edge:
                image.thumbnail((edge, edge), Image.LANCZOS)

            if grayscale:
                image = image.convert("L")

            out = io.BytesIO()
            image.save(out, format="JPEG", quality=profile["quality"], optimize=True)
            return out.getvalue()
    except Exception:  # noqa: BLE001
        # Exotic codecs (JPX, JBIG2, …) are left untouched.
        return None


def _replace_image(doc: fitz.Document, page: fitz.Page, xref: int, profile: dict, grayscale: bool) -> bool:
    try:
        info = doc.extract_image(xref)
    except Exception:  # noqa: BLE001
        return False

    width = info.get("width") or 0
    height = info.get("height") or 0
    if width * height < profile["min_pixels"]:
        return False

    raw = info.get("image") or b""
    if not raw:
        return False

    blob = _encode_image(raw, profile, grayscale)
    if not blob or len(blob) >= len(raw) * profile["min_gain"]:
        return False

    try:
        page.replace_image(xref, stream=blob)
    except Exception:  # noqa: BLE001
        return False
    return True


def compress_pdf(
    data: bytes,
    level: str = "balanced",
    grayscale: bool = False,
    strip_metadata: bool = False,
) -> tuple[bytes, dict]:
    """Return (blob, stats). The blob is never larger than the input."""
    doc = _open_pdf(data)
    try:
        key = (level or "balanced").lower()
        profile = LEVELS.get(key)
        if profile is None:
            key, profile = "balanced", LEVELS["balanced"]
        touched = 0
        seen: set[int] = set()
        for page in doc:
            for item in page.get_images(full=True):
                xref = item[0]
                if xref in seen:
                    continue
                seen.add(xref)
                if _replace_image(doc, page, xref, profile, grayscale):
                    touched += 1

        if strip_metadata:
            doc.set_metadata({})

        try:
            compressed = doc.tobytes(
                garbage=4,
                clean=True,
                deflate=True,
                deflate_images=True,
                deflate_fonts=True,
                use_objstms=1,
            )
        except Exception as exc:  # noqa: BLE001
            raise CompressError(f"Could not rewrite PDF: {str(exc)[:160]}") from exc
    finally:
        doc.close()

    if len(compressed) >= len(data):
        compressed = data

    stats = {
        "level": key,
        "images": touched,
        "originalBytes": len(data),
        "compressedBytes": len(compressed),
    }
    return compressed, stats
