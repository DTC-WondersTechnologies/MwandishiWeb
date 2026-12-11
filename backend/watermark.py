"""PDF watermark scanning and removal with PyMuPDF.

The browser tool can only read the text/annotation layers, so it misses
watermarks baked into images and cannot truly delete anything. This module
works on the PDF object level:

* scan   — reads text spans, watermark annotations and image layers and scores
           watermark-like content (same shape the frontend already renders).
* remove — deletes annotations, redacts text spans and clears image layers.
* add    — stamps PNG files onto pages at normalised (0-1) placements.

All public functions take and return bytes, so the API layer stays thin.
"""
from __future__ import annotations

import io
import json
import math
import re
from typing import Any

import pymupdf as fitz
from PIL import Image

MAX_PAGES = 500
MAX_CANDIDATES = 500

WATERMARK_WORDS = (
    "draft", "sample", "specimen", "confidential", "watermark", "do not copy",
    "trial", "evaluation", "unregistered", "demo", "copy", "www.", "http",
)


class WatermarkError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _clamp01(n: float) -> float:
    return max(0.0, min(1.0, n))


def _open_pdf(data: bytes) -> fitz.Document:
    if not data:
        raise WatermarkError("Empty PDF")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise WatermarkError(f"Could not read PDF: {str(exc)[:160]}") from exc
    if doc.needs_pass:
        doc.close()
        raise WatermarkError("This PDF is password protected. Remove the password and try again.")
    if doc.page_count == 0:
        doc.close()
        raise WatermarkError("The PDF has no pages.")
    if doc.page_count > MAX_PAGES:
        doc.close()
        raise WatermarkError(f"PDF has more than {MAX_PAGES} pages.")
    return doc


# -- coordinate helpers ----------------------------------------------------
# PyMuPDF stores text/image/annotation coordinates in the unrotated page
# space, while the browser renders the rotated page. Convert both ways so the
# overlay boxes line up and redactions land on the right pixels.
def _display_rect(rect: fitz.Rect, page: fitz.Page) -> fitz.Rect:
    return fitz.Rect(rect) * page.rotation_matrix if page.rotation else fitz.Rect(rect)


def _page_rect(rect: fitz.Rect, page: fitz.Page) -> fitz.Rect:
    return fitz.Rect(rect) * page.derotation_matrix if page.rotation else fitz.Rect(rect)


def _norm_bbox(rect: fitz.Rect, page: fitz.Page) -> dict[str, float]:
    rect = _display_rect(rect, page)
    width = page.rect.width or 1
    height = page.rect.height or 1
    x0 = max(0.0, min(width, rect.x0))
    y0 = max(0.0, min(height, rect.y0))
    x1 = max(0.0, min(width, rect.x1))
    y1 = max(0.0, min(height, rect.y1))
    return {
        "x": round(x0 / width, 5),
        "y": round(y0 / height, 5),
        "w": round(max(0.0, x1 - x0) / width, 5),
        "h": round(max(0.0, y1 - y0) / height, 5),
    }


def _bbox_rect(bbox: dict[str, Any], page: fitz.Page, pad: float = 0.0) -> fitz.Rect:
    width = page.rect.width
    height = page.rect.height
    x = max(0.0, min(1.0, float(bbox.get("x", 0))))
    y = max(0.0, min(1.0, float(bbox.get("y", 0))))
    w = max(0.0, min(1.0 - x, float(bbox.get("w", 0))))
    h = max(0.0, min(1.0 - y, float(bbox.get("h", 0))))
    rect = fitz.Rect(x * width, y * height, (x + w) * width, (y + h) * height)
    if pad:
        dx = rect.width * pad
        dy = rect.height * pad
        rect = fitz.Rect(rect.x0 - dx, rect.y0 - dy, rect.x1 + dx, rect.y1 + dy)
        rect &= page.rect
    return _page_rect(rect, page)


# -- scan ------------------------------------------------------------------
def _score_text(text: str, font_size: float, page_height: float, angle: float,
                pages_with_text: int, alpha: int) -> int:
    score = 10
    lower = text.lower()
    if any(word in lower for word in WATERMARK_WORDS):
        score += 50
    if len(text) > 6:
        score += 5
    if len(text) < 3:
        score -= 15

    relative = font_size / (page_height or 1)
    if relative > 0.05:
        score += 30
    elif relative > 0.025:
        score += 18
    elif relative > 0.015:
        score += 8

    abs_angle = abs(angle) % 180
    if 8 < abs_angle < 82:
        score += 22
    if pages_with_text > 1:
        score += 20
    if text == text.upper() and re.search(r"[A-Z]", text):
        score += 5
    if 0 < alpha < 255:
        score += 10

    return max(0, min(100, score))


def _text_items(doc: fitz.Document) -> tuple[list[dict[str, Any]], dict[str, set[int]]]:
    items: list[dict[str, Any]] = []
    repeats: dict[str, set[int]] = {}
    for page_index, page in enumerate(doc):
        try:
            data = page.get_text("dict")
        except Exception:  # noqa: BLE001 - a broken page should not kill the scan
            continue
        page_height = page.rect.height
        span_index = 0
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                direction = line.get("dir", (1, 0))
                angle = math.degrees(math.atan2(direction[1], direction[0]))
                for span in line.get("spans", []):
                    text = (span.get("text") or "").strip()
                    if not text:
                        continue
                    raw_bbox = span.get("bbox")
                    if not raw_bbox:
                        continue
                    items.append({
                        "id": f"text-{page_index}-{span_index}",
                        "pageIndex": page_index,
                        "kind": "text",
                        "text": text,
                        "bbox": _norm_bbox(fitz.Rect(raw_bbox), page),
                        "fontSize": float(span.get("size") or 0),
                        "angle": angle,
                        "pageHeight": page_height,
                        "alpha": int(span.get("alpha", 255)),
                    })
                    span_index += 1
                    repeats.setdefault(text.lower(), set()).add(page_index)
    return items, repeats


def scan_pdf(data: bytes) -> dict[str, Any]:
    doc = _open_pdf(data)
    try:
        text_items, repeats = _text_items(doc)
        candidates: list[dict[str, Any]] = []

        for item in text_items:
            score = _score_text(
                item["text"], item["fontSize"], item["pageHeight"],
                item["angle"], len(repeats.get(item["text"].lower(), ())), item["alpha"],
            )
            if score >= 55:
                candidates.append({**item, "score": score})

        # Annotations: Watermark / Stamp / FreeText objects.
        # Pre-map image xrefs to the pages that use them, so the per-image check
        # below does not rescan every page.
        image_pages: dict[int, set[int]] = {}
        for page_index, page in enumerate(doc):
            try:
                infos = page.get_image_info(xrefs=True)
            except Exception:  # noqa: BLE001
                infos = []
            for info in infos:
                xref = int(info.get("xref") or 0)
                if xref:
                    image_pages.setdefault(xref, set()).add(page_index)

        for page_index, page in enumerate(doc):
            page_text = ""
            try:
                page_text = page.get_text().strip()
            except Exception:  # noqa: BLE001
                pass
            annotations = list(page.annots() or [])
            for annotation in annotations:
                type_name = str(annotation.type[1] if annotation.type else "")
                if type_name.lower() not in ("stamp", "watermark", "freetext"):
                    continue
                info = annotation.info or {}
                candidates.append({
                    "id": f"annot-{page_index}-{annotation.xref}",
                    "pageIndex": page_index,
                    "kind": "annotation",
                    "text": info.get("content") or info.get("title") or type_name or "Watermark annotation",
                    "bbox": _norm_bbox(annotation.rect, page),
                    "score": 100,
                    "xref": annotation.xref,
                })

            # Image layers: only flag pictures that repeat across pages or carry
            # transparency. A single opaque full-page image is a scan, not a
            # watermark, and must never be offered for deletion.
            image_infos = page.get_image_info(xrefs=True)
            for info in image_infos:
                xref = int(info.get("xref") or 0)
                if not xref:
                    continue
                rect = fitz.Rect(info.get("bbox") or (0, 0, 0, 0))
                if rect.is_empty:
                    continue
                page_area = page.rect.width * page.rect.height or 1
                area_ratio = (rect.width * rect.height) / page_area
                if area_ratio < 0.04 or area_ratio > 0.9:
                    continue
                pages_with_image = len(image_pages.get(xref, ()))
                has_mask = bool(info.get("has-mask"))
                if pages_with_image < 2 and not has_mask:
                    continue
                if not page_text and not has_mask:
                    continue
                score = 45 + min(25, int(area_ratio * 35))
                if pages_with_image > 1:
                    score += 20
                if has_mask:
                    score += 10
                if page_text:
                    score += 5
                score = min(100, score)
                if score < 55:
                    continue
                candidates.append({
                    "id": f"image-{page_index}-{xref}",
                    "pageIndex": page_index,
                    "kind": "image",
                    "text": "Image watermark",
                    "bbox": _norm_bbox(rect, page),
                    "score": score,
                    "xref": xref,
                })

        candidates.sort(key=lambda c: (-c["score"], c["pageIndex"]))
        return {
            "pageCount": doc.page_count,
            "candidates": candidates[:MAX_CANDIDATES],
        }
    finally:
        doc.close()


# -- remove ----------------------------------------------------------------
def _parse_candidates(raw: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise WatermarkError("Invalid candidate list") from exc
    if not isinstance(parsed, list) or not parsed:
        raise WatermarkError("Select at least one watermark first")
    if len(parsed) > MAX_CANDIDATES:
        raise WatermarkError(f"Too many candidates (max {MAX_CANDIDATES})")
    out = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        bbox = item.get("bbox") or {}
        if not isinstance(bbox, dict):
            continue
        out.append({
            "pageIndex": int(item.get("pageIndex", 0)),
            "kind": str(item.get("kind") or "text"),
            "xref": int(item.get("xref") or 0),
            "bbox": {
                "x": float(bbox.get("x", 0)),
                "y": float(bbox.get("y", 0)),
                "w": float(bbox.get("w", 0)),
                "h": float(bbox.get("h", 0)),
            },
        })
    if not out:
        raise WatermarkError("Select at least one watermark first")
    return out


def remove_pdf(data: bytes, candidates_raw: str) -> bytes:
    doc = _open_pdf(data)
    try:
        candidates = _parse_candidates(candidates_raw)

        # Delete annotations first. Server-scanned candidates carry an xref;
        # browser-scanned ones only have a box, so fall back to matching it.
        annot_xrefs: dict[int, set[int]] = {}
        annot_rects: dict[int, list[fitz.Rect]] = {}
        for candidate in candidates:
            if candidate["kind"] != "annotation":
                continue
            page_index = candidate["pageIndex"]
            if not (0 <= page_index < doc.page_count):
                continue
            if candidate["xref"]:
                annot_xrefs.setdefault(page_index, set()).add(candidate["xref"])
            else:
                target = _bbox_rect(candidate["bbox"], doc[page_index])
                if not target.is_empty:
                    annot_rects.setdefault(page_index, []).append(target)
        for page_index in set(annot_xrefs) | set(annot_rects):
            page = doc[page_index]
            xrefs = annot_xrefs.get(page_index, set())
            targets = annot_rects.get(page_index, [])
            for annotation in list(page.annots() or []):
                if annotation.xref in xrefs:
                    page.delete_annot(annotation)
                    continue
                for target in targets:
                    overlap = fitz.Rect(annotation.rect) & target
                    if not overlap.is_empty and overlap.get_area() >= 0.5 * max(1.0, annotation.rect.get_area()):
                        page.delete_annot(annotation)
                        break

        # Text spans: redact with no fill, so nothing is painted over. Graphics
        # and images are left alone — only the glyphs inside the box go.
        for candidate in candidates:
            if candidate["kind"] != "text":
                continue
            page_index = candidate["pageIndex"]
            if page_index < 0 or page_index >= doc.page_count:
                continue
            rect = _bbox_rect(candidate["bbox"], doc[page_index], pad=0.03)
            if rect.is_empty:
                continue
            doc[page_index].add_redact_annot(rect, fill=None)
        for page_index in {c["pageIndex"] for c in candidates if c["kind"] == "text"}:
            if 0 <= page_index < doc.page_count:
                doc[page_index].apply_redactions(images=0, graphics=0, text=0)

        # Image layers: remove the picture but keep any text drawn on top of it.
        for candidate in candidates:
            if candidate["kind"] != "image":
                continue
            page_index = candidate["pageIndex"]
            if page_index < 0 or page_index >= doc.page_count:
                continue
            rect = _bbox_rect(candidate["bbox"], doc[page_index], pad=0.02)
            if rect.is_empty:
                continue
            doc[page_index].add_redact_annot(rect, fill=None)
        for page_index in {c["pageIndex"] for c in candidates if c["kind"] == "image"}:
            if 0 <= page_index < doc.page_count:
                doc[page_index].apply_redactions(
                    images=fitz.PDF_REDACT_IMAGE_REMOVE,
                    graphics=0,
                    text=1,
                )

        return doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()


# -- add -------------------------------------------------------------------
def _parse_placements(raw: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise WatermarkError("Invalid placement list") from exc
    if not isinstance(parsed, list) or not parsed:
        raise WatermarkError("Add at least one watermark first")
    if len(parsed) > 100:
        raise WatermarkError("Too many watermark placements (max 100)")
    out = []
    for item in parsed:
        if not isinstance(item, dict):
            continue
        out.append({
            "pageIndex": int(item.get("pageIndex", 0)),
            "imageId": str(item.get("imageId") or ""),
            "bbox": {
                "x": float((item.get("bbox") or {}).get("x", 0)),
                "y": float((item.get("bbox") or {}).get("y", 0)),
                "w": float((item.get("bbox") or {}).get("w", 0)),
                "h": float((item.get("bbox") or {}).get("h", 0)),
            },
            "opacity": max(0.0, min(1.0, float(item.get("opacity", 0.4)))),
        })
    if not out:
        raise WatermarkError("Add at least one watermark first")
    return out


def _apply_opacity(png: bytes, opacity: float) -> bytes:
    if opacity >= 0.999:
        return png
    try:
        image = Image.open(io.BytesIO(png)).convert("RGBA")
        alpha = image.getchannel("A").point(lambda a: int(a * opacity))
        image.putalpha(alpha)
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()
    except Exception as exc:  # noqa: BLE001
        raise WatermarkError(f"Could not read watermark image: {str(exc)[:120]}") from exc


def add_pdf(data: bytes, placements_raw: str, images: dict[str, bytes]) -> bytes:
    doc = _open_pdf(data)
    try:
        placements = _parse_placements(placements_raw)
        cache: dict[str, bytes] = {}
        for placement in placements:
            page_index = placement["pageIndex"]
            if page_index < 0 or page_index >= doc.page_count:
                continue
            image_id = placement["imageId"]
            if image_id not in images:
                raise WatermarkError(f"Missing image for placement on page {page_index + 1}")
            if image_id not in cache:
                cache[image_id] = _apply_opacity(images[image_id], placement["opacity"])
            rect = _bbox_rect(placement["bbox"], doc[page_index])
            if rect.is_empty:
                continue
            doc[page_index].insert_image(rect, stream=cache[image_id], overlay=True)
        return doc.tobytes(garbage=4, deflate=True, clean=True)
    finally:
        doc.close()
