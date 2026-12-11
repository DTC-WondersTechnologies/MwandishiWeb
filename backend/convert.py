"""PDF ↔ image conversion with PyMuPDF and Pillow.

* pdf_to_images  — renders each page to PNG/JPG at a chosen DPI.
* images_to_pdf  — puts one image per page, either on A4 pages or at the
                   image's own aspect ratio.

The API layer turns the rendered pages into a ZIP when there is more than one.
"""
from __future__ import annotations

import io
import json

import pymupdf as fitz
from PIL import Image, ImageOps

MAX_PAGES = 100
MIN_DPI = 72
MAX_DPI = 600
MAX_EDGE_PX = 5000
MAX_IMAGE_POINTS = 2000
A4_WIDTH = 595
A4_HEIGHT = 842
A4_MARGIN = 24


class ConvertError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _open_pdf(data: bytes) -> fitz.Document:
    if not data:
        raise ConvertError("Empty PDF")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"Could not read PDF: {str(exc)[:160]}") from exc
    if doc.needs_pass:
        doc.close()
        raise ConvertError("This PDF is password protected. Remove the password and try again.")
    if doc.page_count == 0:
        doc.close()
        raise ConvertError("The PDF has no pages.")
    if doc.page_count > MAX_PAGES:
        doc.close()
        raise ConvertError(f"PDF has more than {MAX_PAGES} pages.")
    return doc


def normalise_format(fmt: str) -> tuple[str, str]:
    value = (fmt or "png").lower()
    if value in ("jpg", "jpeg"):
        return "jpg", "jpg"
    return "png", "png"


def parse_pages(raw: str, page_count: int) -> list[int]:
    """Accept an empty value (all pages) or a JSON list of 0-based indexes."""
    value = (raw or "").strip()
    if not value:
        return list(range(page_count))
    try:
        items = json.loads(value)
    except (TypeError, ValueError) as exc:
        raise ConvertError("Invalid page selection") from exc
    if not isinstance(items, list):
        raise ConvertError("Invalid page selection")
    selected: set[int] = set()
    for item in items:
        try:
            index = int(item)
        except (TypeError, ValueError):
            continue
        if 0 <= index < page_count:
            selected.add(index)
    if not selected:
        raise ConvertError("Select at least one page.")
    return sorted(selected)


def pdf_to_images(
    data: bytes,
    fmt: str = "png",
    dpi: int = 150,
    quality: int = 85,
    pages: str = "",
) -> list[tuple[str, bytes]]:
    doc = _open_pdf(data)
    try:
        ext, output = normalise_format(fmt)
        try:
            dpi = int(dpi)
        except (TypeError, ValueError) as exc:
            raise ConvertError("Invalid DPI") from exc
        if not (MIN_DPI <= dpi <= MAX_DPI):
            raise ConvertError(f"DPI must be between {MIN_DPI} and {MAX_DPI}.")
        quality = max(30, min(100, int(quality or 85)))
        indexes = parse_pages(pages, doc.page_count)
        matrix = fitz.Matrix(dpi / 72, dpi / 72)
        rendered: list[tuple[str, bytes]] = []
        for index in indexes:
            pix = doc[index].get_pixmap(matrix=matrix, alpha=False)
            if output == "jpg":
                blob = pix.tobytes("jpg", jpg_quality=quality)
            else:
                blob = pix.tobytes("png")
            rendered.append((f"page-{index + 1:03d}.{ext}", blob))
        return rendered
    finally:
        doc.close()


def _normalise_image(blob: bytes) -> tuple[Image.Image, bytes]:
    try:
        with Image.open(io.BytesIO(blob)) as source:
            image = ImageOps.exif_transpose(source)
            if image.mode in ("RGBA", "LA", "P"):
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, "white")
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            image.thumbnail((MAX_EDGE_PX, MAX_EDGE_PX), Image.LANCZOS)
            out = io.BytesIO()
            image.save(out, format="PNG")
            return image, out.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"Could not read image: {str(exc)[:140]}") from exc


def images_to_pdf(files: list[bytes], page_size: str = "a4") -> bytes:
    if not files:
        raise ConvertError("Add at least one image first")
    if len(files) > 50:
        raise ConvertError("Too many images (max 50)")
    mode = (page_size or "a4").lower()
    doc = fitz.open()
    try:
        for blob in files:
            image, png = _normalise_image(blob)
            width, height = image.size
            if mode == "image":
                # Treat pixels as 96 DPI, then cap very tall/wide pages.
                page_w = width * 72 / 96
                page_h = height * 72 / 96
                scale = min(1.0, MAX_IMAGE_POINTS / max(page_w, page_h))
                page = doc.new_page(width=page_w * scale, height=page_h * scale)
                page.insert_image(page.rect, stream=png, keep_proportion=True)
            else:
                landscape = width > height * 1.2
                page_w = A4_HEIGHT if landscape else A4_WIDTH
                page_h = A4_WIDTH if landscape else A4_HEIGHT
                page = doc.new_page(width=page_w, height=page_h)
                rect = fitz.Rect(A4_MARGIN, A4_MARGIN, page_w - A4_MARGIN, page_h - A4_MARGIN)
                page.insert_image(rect, stream=png, keep_proportion=True)
        return doc.tobytes(garbage=4, deflate=True)
    finally:
        doc.close()
