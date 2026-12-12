"""OCR for images and PDFs.

Engine: RapidOCR (ONNX Runtime). This is an AI/deep-learning OCR engine
(PaddleOCR-family), not a rule-based one. It runs fully on-device: no files
leave the server and no network call is made during recognition.

Design goals:
- Efficient: digital-first for PDFs — extract embedded text per page and OCR
  only pages that actually need it. Deskdw/upscale are done with OpenCV.
- Safe: byte + pixel caps (decompression-bomb guard), PDF magic-byte sniffing,
  per-job timeouts, no document execution.
- Robust: thread-safe lazy engines, per-page error isolation, raw-image retry,
  orientation retry when a page looks empty, graceful truncation flag.
- Structured: per-page text and metadata for the UI.

Limits and tuning can be overridden with environment variables where noted.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from importlib import metadata as importlib_metadata
from typing import Any

import numpy as np
import pymupdf as fitz
from PIL import Image, ImageOps

log = logging.getLogger("mwandishi.ocr")

# ---------------------------------------------------------------- limits/const
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_PDF_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 40
MAX_OCR_PDF_PAGES = int(os.environ.get("OCR_MAX_PDF_PAGES", "12"))
MAX_PIXELS = int(os.environ.get("OCR_MAX_PIXELS", "50000000"))  # ~50 MP
MAX_OUTPUT_CHARS = int(os.environ.get("OCR_MAX_OUTPUT_CHARS", "200000"))
MAX_JOB_SECONDS = int(os.environ.get("OCR_MAX_JOB_SECONDS", "120"))
MIN_PAGE_TEXT_CHARS = 40
MODE_VALUES = ("auto", "raw")
DEFAULT_LANG = "default"
CACHE_SIZE = int(os.environ.get("OCR_CACHE_SIZE", "8"))

# Pillow's own bomb guard (warning at MAX_IMAGE_PIXELS, error at 2x).
Image.MAX_IMAGE_PIXELS = MAX_PIXELS * 2

try:  # OpenCV ships with RapidOCR; degrade gracefully if absent.
    import cv2  # type: ignore

    _HAVE_CV2 = True
except Exception:  # noqa: BLE001
    cv2 = None  # type: ignore
    _HAVE_CV2 = False

_CJK_RE = re.compile(r"[\u3000-\u9fff\uff00-\uffef]")
_BLANK_RUN_RE = re.compile(r"\n{3,}")


class OcrError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------- engine access
_ENGINES: dict[str, Any] = {}
_ENGINE_LOCKS: dict[str, threading.Lock] = {}
_REGISTRY_LOCK = threading.Lock()
_ENGINE_ERR: str | None = None
_ENGINE_VERSION: str | None = None


def _engine_version() -> str:
    global _ENGINE_VERSION
    if _ENGINE_VERSION is None:
        try:
            _ENGINE_VERSION = importlib_metadata.version("rapidocr-onnxruntime")
        except Exception:  # noqa: BLE001
            _ENGINE_VERSION = "unknown"
    return _ENGINE_VERSION


def _normalize_lang(lang: str | None) -> str:
    value = (lang or DEFAULT_LANG).strip().lower()
    if value in ("", "default", "auto", "en", "eng", "sw", "swa", "eng+swa", "sw+en"):
        # The bundled model is the multilingual Latin/Chinese model; it handles
        # English and Kiswahili well. Other scripts need a custom recognition
        # model configured through OCR_REC_MODEL_PATH / OCR_REC_KEYS_PATH.
        return DEFAULT_LANG
    if os.environ.get("OCR_REC_MODEL_PATH"):
        return value
    raise OcrError(
        "Unsupported OCR language. Set OCR_REC_MODEL_PATH/OCR_REC_KEYS_PATH "
        "for additional scripts.",
        400,
    )


def _validate_mode(mode: str | None) -> str:
    value = (mode or "auto").strip().lower()
    if value not in MODE_VALUES:
        raise OcrError("mode must be 'auto' or 'raw'.", 400)
    return value


def _engine_kwargs(lang: str) -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    model = os.environ.get("OCR_REC_MODEL_PATH")
    keys = os.environ.get("OCR_REC_KEYS_PATH")
    if lang != DEFAULT_LANG and model:
        kwargs["rec_model_path"] = model
    if keys:
        kwargs["rec_keys_path"] = keys
    return kwargs


def _get_engine(lang: str) -> tuple[Any, threading.Lock]:
    """Return (engine, inference lock), creating the engine lazily and safely."""
    global _ENGINE_ERR
    lang = _normalize_lang(lang)
    engine = _ENGINES.get(lang)
    if engine is not None:
        return engine, _ENGINE_LOCKS[lang]
    with _REGISTRY_LOCK:
        engine = _ENGINES.get(lang)  # double-checked
        if engine is not None:
            return engine, _ENGINE_LOCKS[lang]
        if _ENGINE_ERR is not None:
            raise OcrError(f"OCR engine unavailable: {_ENGINE_ERR}", 503)
        try:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore

            engine = RapidOCR(**_engine_kwargs(lang))
        except Exception as exc:  # noqa: BLE001
            _ENGINE_ERR = str(exc)[:200]
            log.exception("OCR engine init failed")
            raise OcrError(f"OCR engine unavailable: {_ENGINE_ERR}", 503) from exc
        # One lock per engine: RapidOCR instances are not safe for concurrent
        # inference. Throughput comes from multiple workers/processes instead.
        _ENGINES[lang] = engine
        _ENGINE_LOCKS[lang] = threading.Lock()
        log.info("ocr engine ready lang=%s version=%s", lang, _engine_version())
        return engine, _ENGINE_LOCKS[lang]


def warmup() -> None:
    """Run a tiny inference so the first real request does not pay setup cost."""
    try:
        engine, lock = _get_engine(DEFAULT_LANG)
        arr = np.full((64, 64, 3), 255, dtype=np.uint8)
        with lock:
            engine(arr)
        log.info("ocr warmup complete")
    except Exception as exc:  # noqa: BLE001
        log.warning("ocr warmup skipped: %s", exc)


# --------------------------------------------------------------- in-memory cache
_CACHE: "OrderedDict[str, dict]" = OrderedDict()
_CACHE_LOCK = threading.Lock()


def _cache_key(data: bytes, lang: str, mode: str) -> str:
    digest = hashlib.sha256()
    digest.update(data)
    digest.update(b"\x00")
    digest.update(lang.encode("utf-8", "ignore"))
    digest.update(b"\x00")
    digest.update(mode.encode("utf-8", "ignore"))
    return digest.hexdigest()


def _cache_get(key: str) -> dict | None:
    if CACHE_SIZE <= 0:
        return None
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is None:
            return None
        _CACHE.move_to_end(key)
        return dict(hit)


def _cache_put(key: str, value: dict) -> None:
    if CACHE_SIZE <= 0:
        return
    with _CACHE_LOCK:
        _CACHE[key] = dict(value)
        _CACHE.move_to_end(key)
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)


# ----------------------------------------------------------------------- images
def _load_image(data: bytes) -> Image.Image:
    if not data:
        raise OcrError("Empty image file.")
    if len(data) > MAX_IMAGE_BYTES:
        raise OcrError("Image is too large (max 15 MB).")
    try:
        with Image.open(io.BytesIO(data)) as src:
            width, height = src.size
            if width * height > MAX_PIXELS:
                raise OcrError("Image resolution is too large.")
            if width < 10 or height < 10:
                raise OcrError("Image is too small.")
            img = ImageOps.exif_transpose(src)
            if img.mode in ("RGBA", "LA", "P"):
                rgba = img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, "white")
                bg.paste(rgba, mask=rgba.getchannel("A"))
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            return img.copy()
    except OcrError:
        raise
    except Image.DecompressionBombError as exc:  # type: ignore[attr-defined]
        raise OcrError("Image resolution is too large.") from exc
    except Exception as exc:  # noqa: BLE001
        raise OcrError("Could not read this image.") from exc


def _resize_for_ocr(rgb: np.ndarray) -> np.ndarray:
    height, width = rgb.shape[:2]
    max_dim = 2600
    scale = 1.0
    if max(width, height) < 1200:
        scale = min(2.0, 1200 / max(width, height))
    if max(width, height) * scale > max_dim:
        scale = max_dim / max(width, height)
    if abs(scale - 1.0) <= 0.05:
        return np.ascontiguousarray(rgb)

    new_w = max(1, int(width * scale))
    new_h = max(1, int(height * scale))
    if _HAVE_CV2:
        interp = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
        return cv2.resize(np.ascontiguousarray(rgb), (new_w, new_h), interpolation=interp)
    img = Image.fromarray(rgb).resize((new_w, new_h), Image.LANCZOS)
    return np.array(img)


def _deskew(rgb: np.ndarray, max_angle: float = 15.0) -> np.ndarray:
    """Rotate small scan skews straight. The single biggest accuracy win on scans."""
    if not _HAVE_CV2:
        return rgb
    try:
        height, width = rgb.shape[:2]
        # Work on a thumbnail: angle finding does not need full resolution.
        if max(height, width) > 1000:
            scale = 1000 / max(height, width)
            small = cv2.resize(rgb, (int(width * scale), int(height * scale)),
                               interpolation=cv2.INTER_AREA)
        else:
            small = rgb
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        thresh = cv2.threshold(
            gray, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU
        )[1]
        coords = cv2.findNonZero(thresh)
        if coords is None:
            return rgb
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) < 0.3 or abs(angle) > max_angle:
            return rgb
        matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
        return cv2.warpAffine(
            rgb, matrix, (width, height),
            flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
        )
    except Exception:  # noqa: BLE001
        log.debug("deskew skipped", exc_info=True)
        return rgb


def _preprocess_array(rgb: np.ndarray, mode: str) -> np.ndarray:
    rgb = np.ascontiguousarray(rgb)
    if mode == "raw":
        return _resize_for_ocr(rgb)

    rgb = _resize_for_ocr(rgb)
    rgb = _deskew(rgb)

    # Gentle normalization helps photos/scans; avoid hard binarization which
    # turns decorative poster graphics into glyph-like noise.
    if _HAVE_CV2:
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
        gray = cv2.convertScaleAbs(gray, alpha=1.35, beta=0)
        if max(gray.shape[:2]) >= 1000:
            gray = cv2.medianBlur(gray, 3)
        return cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)

    gray = ImageOps.grayscale(Image.fromarray(rgb))
    gray = ImageOps.autocontrast(gray, cutoff=1)
    return np.array(Image.merge("RGB", (gray, gray, gray)))


# ------------------------------------------------------------------- recognition
def _lines_from_rapid(result: Any) -> list[dict]:
    """Convert RapidOCR output to line dicts with x/y/height metadata."""
    items: list[dict] = []
    if result is None:
        return items
    res = result[0] if isinstance(result, tuple) else result
    if not isinstance(res, list):
        return items
    for entry in res:
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        box, text = entry[0], str(entry[1] or "").strip()
        if not text:
            continue
        score = None
        if len(entry) > 2 and entry[2] is not None:
            try:
                score = float(entry[2])
            except (TypeError, ValueError):
                score = None
        x = y = height = 0.0
        if isinstance(box, (list, tuple)) and box:
            try:
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                x, y = min(xs), min(ys)
                height = max(ys) - min(ys)
            except (TypeError, ValueError, IndexError):
                pass
        items.append({"text": text, "confidence": score, "x": x, "y": y, "h": height, "box": box})
    items.sort(key=lambda it: (round(it["y"] / 12), it["x"]))
    return items


def _join_row(parts: list[str]) -> str:
    out = ""
    for token in parts:
        if not token:
            continue
        if not out:
            out = token
        elif _CJK_RE.search(token[:1]) or _CJK_RE.search(out[-1:]):
            out += token
        else:
            out += " " + token
    return out


def _group_lines_to_text(lines: list[dict], image_height: int = 0) -> str:
    if not lines:
        return ""
    heights = [float(it.get("h") or 0) for it in lines if float(it.get("h") or 0) > 0]
    if heights:
        median_h = float(np.median(heights))
        tol = max(6.0, median_h * 0.6)
    else:
        tol = max(8.0, image_height * 0.008)

    rows: list[list[dict]] = []
    current: list[dict] = []
    last_y: float | None = None
    for item in lines:
        y = float(item.get("y", 0))
        if last_y is None or abs(y - last_y) <= tol:
            current.append(item)
            last_y = y if last_y is None else (last_y * 0.7 + y * 0.3)
        else:
            rows.append(current)
            current = [item]
            last_y = y
    if current:
        rows.append(current)

    out: list[str] = []
    for row in rows:
        row.sort(key=lambda it: float(it.get("x", 0)))
        line = _join_row([str(it.get("text") or "").strip() for it in row]).strip()
        if line:
            out.append(line)
    return _normalize_text("\n".join(out))


def _normalize_text(text: str) -> str:
    lines: list[str] = []
    for raw in str(text or "").replace("\r", "").split("\n"):
        line = " ".join(raw.strip().split())
        if not line:
            if lines and lines[-1] != "":
                lines.append("")
            continue
        lines.append(line)
    return _BLANK_RUN_RE.sub("\n\n", "\n".join(lines)).strip()


def _average_confidence(lines: list[dict]) -> float | None:
    confs = [float(l["confidence"]) for l in lines if isinstance(l.get("confidence"), (int, float))]
    return sum(confs) / len(confs) if confs else None


def _recognize_array(rgb: np.ndarray, *, lang: str, mode: str) -> dict:
    started = time.time()
    lang = _normalize_lang(lang)
    mode = _validate_mode(mode)
    engine, lock = _get_engine(lang)
    arr = _preprocess_array(rgb, mode)

    try:
        with lock:
            result = engine(arr)
    except Exception as exc:  # noqa: BLE001
        raise OcrError("OCR engine failed on this image.", 500) from exc

    lines = _lines_from_rapid(result)
    text = _group_lines_to_text(lines, arr.shape[0])
    confidence = _average_confidence(lines)

    # If the enhanced pass found nothing, retry the original pixels.
    if not text.strip() and mode != "raw":
        log.debug("ocr enhanced pass empty; retrying raw image")
        try:
            with lock:
                result = engine(np.ascontiguousarray(rgb))
            alt_lines = _lines_from_rapid(result)
            alt_text = _group_lines_to_text(alt_lines, rgb.shape[0])
            if len(alt_text.strip()) > len(text.strip()):
                lines = alt_lines
                text = alt_text
                confidence = _average_confidence(alt_lines)
        except Exception:  # noqa: BLE001
            log.debug("ocr raw retry failed", exc_info=True)

    # Nearly-empty results often mean a rotated phone photo. Try 90/180/270
    # only in that case so the normal path stays fast.
    if len(text.strip()) < 12:
        best_score = (len(text.strip()), confidence or 0.0)
        best = (text, lines, confidence, arr.shape[0], arr)
        for quarter in (1, 2, 3):
            try:
                rotated = np.ascontiguousarray(np.rot90(rgb, k=quarter))
                candidate = _preprocess_array(rotated, mode)
                with lock:
                    out = engine(candidate)
                cand_lines = _lines_from_rapid(out)
                cand_text = _group_lines_to_text(cand_lines, candidate.shape[0])
                cand_conf = _average_confidence(cand_lines)
                score = (len(cand_text.strip()), cand_conf or 0.0)
                if score > best_score:
                    best_score = score
                    best = (cand_text, cand_lines, cand_conf, candidate.shape[0], candidate)
            except Exception:  # noqa: BLE001
                log.debug("ocr orientation retry failed", exc_info=True)
        text, lines, confidence, arr_h, arr = best
    else:
        arr_h = arr.shape[0]

    return {
        "text": text,
        "lines": lines,
        "line_count": len(lines),
        "confidence": confidence,
        "width": int(arr.shape[1]),
        "height": int(arr_h),
        "ms": int((time.time() - started) * 1000),
    }


def ocr_image_bytes(data: bytes, *, mode: str = "auto", lang: str = DEFAULT_LANG) -> dict:
    lang = _normalize_lang(lang)
    mode = _validate_mode(mode)
    key = _cache_key(data, lang, mode)
    cached = _cache_get(key)
    if cached is not None:
        cached["cached"] = True
        return cached

    img = _load_image(data)
    result = _recognize_array(np.array(img), lang=lang, mode=mode)
    payload = {
        "ok": True,
        "engine": f"rapidocr-onnxruntime/{_engine_version()}",
        "text": result["text"][:MAX_OUTPUT_CHARS],
        "truncated": len(result["text"]) > MAX_OUTPUT_CHARS,
        "lines": result["line_count"],
        "confidence": result["confidence"],
        "width": int(img.size[0]),
        "height": int(img.size[1]),
        "ms": result["ms"],
        "cached": False,
    }
    _cache_put(key, payload)
    return payload


# ------------------------------------------------------------------------ PDFs
def _open_pdf(data: bytes) -> fitz.Document:
    if not data:
        raise OcrError("Empty PDF.")
    if len(data) > MAX_PDF_BYTES:
        raise OcrError("PDF is too large (max 25 MB).")
    if b"%PDF-" not in data[:1024]:
        raise OcrError("This is not a PDF (missing %PDF- header).")
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise OcrError("Could not read this PDF.") from exc
    if doc.is_closed or doc.page_count == 0:
        doc.close()
        raise OcrError("This PDF has no pages.")
    if doc.page_count > MAX_PDF_PAGES:
        count = doc.page_count
        doc.close()
        raise OcrError(f"This PDF has too many pages ({count}). Max is {MAX_PDF_PAGES}.")
    return doc


def _extract_page_text(page: fitz.Page) -> str:
    try:
        # sort=True keeps multi-column text in reading order.
        return _normalize_text(page.get_text("text", sort=True) or "")
    except Exception:  # noqa: BLE001
        return ""


def _page_needs_ocr(page: fitz.Page, embedded_chars: int) -> bool:
    if embedded_chars < MIN_PAGE_TEXT_CHARS:
        return True
    try:
        page_area = page.rect.width * page.rect.height
        if page_area <= 0:
            return False
        for info in page.get_image_info():
            bbox = fitz.Rect(info["bbox"])
            if bbox.width * bbox.height > 0.5 * page_area:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _pix_to_rgb(pix: fitz.Pixmap) -> np.ndarray:
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 4:
        arr = arr[:, :, :3]
    elif pix.n == 1:
        arr = np.repeat(arr, 3, axis=2)
    return np.ascontiguousarray(arr)


def _render_page_array(page: fitz.Page, target_width: int = 2400) -> np.ndarray:
    """Render at roughly target_width px so small text is legible to OCR."""
    rect = page.rect
    zoom = min(
        target_width / max(rect.width, 1),
        3000 / max(rect.height, 1),
    )
    zoom = max(zoom, 1.0)
    # Guard the pixel budget for very large page sizes.
    est_pixels = (rect.width * zoom) * (rect.height * zoom)
    if est_pixels > MAX_PIXELS:
        zoom *= (MAX_PIXELS / est_pixels) ** 0.5
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    return _pix_to_rgb(pix)


def _dedup_repeated_lines(pages_out: list[dict], threshold: float = 0.6) -> None:
    """Drop page headers/footers that repeat across most pages (in place)."""
    if len(pages_out) < 2:
        return
    counts: dict[str, int] = {}
    for page in pages_out:
        seen: set[str] = set()
        for line in (page.get("text") or "").splitlines():
            key = re.sub(r"\d+", "#", line.strip().lower())
            if len(key) < 6 or key in seen:
                continue
            seen.add(key)
            counts[key] = counts.get(key, 0) + 1
    needed = max(2, int(len(pages_out) * threshold))
    common = {key for key, count in counts.items() if count >= needed}
    if not common:
        return
    for page in pages_out:
        kept: list[str] = []
        for line in (page.get("text") or "").splitlines():
            key = re.sub(r"\d+", "#", line.strip().lower())
            if key in common:
                continue
            kept.append(line)
        page["text"] = _normalize_text("\n".join(kept))
        page["chars"] = len(page["text"])


def _int_param(value: Any, name: str, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise OcrError(f"{name} must be an integer.", 400) from exc


def ocr_pdf_bytes(
    data: bytes,
    *,
    max_pages: Any = MAX_OCR_PDF_PAGES,
    start_page: Any = 1,
    end_page: Any = None,
    lang: str = DEFAULT_LANG,
    mode: str = "auto",
    dedup_headers: bool = False,
) -> dict:
    started = time.time()
    lang = _normalize_lang(lang)
    mode = _validate_mode(mode)
    doc = _open_pdf(data)
    try:
        total = doc.page_count
        start = max(1, _int_param(start_page, "start_page", 1))
        if start > total:
            raise OcrError(f"start_page is beyond the last page ({total}).", 400)
        end = total if end_page in (None, "", 0, "0") else min(
            total, _int_param(end_page, "end_page", total)
        )
        if end < start:
            raise OcrError("end_page must be >= start_page.", 400)
        allowed = max(1, min(_int_param(max_pages, "max_pages", MAX_OCR_PDF_PAGES),
                             MAX_OCR_PDF_PAGES))
        limit = min(end - start + 1, allowed)

        pages_out: list[dict] = []
        ocr_pages = 0
        text_pages = 0
        errors = 0
        timed_out = False

        for index in range(start - 1, start - 1 + limit):
            if time.time() - started > MAX_JOB_SECONDS:
                timed_out = True
                log.warning("ocr pdf timeout after %d pages", len(pages_out))
                break
            try:
                page = doc[index]
                embedded = _extract_page_text(page)
                if not _page_needs_ocr(page, len(embedded)):
                    text, source, confidence = embedded, "text", None
                    text_pages += 1
                else:
                    rgb = _render_page_array(page)
                    recognized = _recognize_array(rgb, lang=lang, mode=mode)
                    text = recognized["text"] or embedded
                    source = "ocr"
                    confidence = recognized["confidence"]
                    ocr_pages += 1
                pages_out.append({
                    "page": index + 1,
                    "text": text,
                    "source": source,
                    "confidence": confidence,
                    "chars": len(text),
                })
            except OcrError as exc:
                errors += 1
                pages_out.append({
                    "page": index + 1, "text": "", "source": "error",
                    "confidence": None, "chars": 0, "error": exc.message,
                })
                log.warning("ocr pdf page %d failed: %s", index + 1, exc.message)
            except Exception as exc:  # noqa: BLE001
                errors += 1
                pages_out.append({
                    "page": index + 1, "text": "", "source": "error",
                    "confidence": None, "chars": 0, "error": str(exc)[:200],
                })
                log.exception("ocr pdf page %d crashed", index + 1)

        if errors and errors == len(pages_out):
            raise OcrError("OCR failed for every page.", 500)

        if dedup_headers:
            _dedup_repeated_lines(pages_out)

        combined: list[str] = []
        for page in pages_out:
            text = page.get("text") or ""
            if text:
                if len(pages_out) > 1:
                    combined.append(f"--- Page {page['page']} ---\n{text}")
                else:
                    combined.append(text)
        full_text = "\n\n".join(combined).strip()

        last_page = pages_out[-1]["page"] if pages_out else start - 1
        if last_page < total:
            full_text = (
                full_text + ("\n\n" if full_text else "")
                + f"--- Page {last_page + 1}+ omitted (max {limit} pages) ---"
            ).strip()

        truncated = len(full_text) > MAX_OUTPUT_CHARS
        confidences = [
            p["confidence"] for p in pages_out if isinstance(p.get("confidence"), (int, float))
        ]
        avg_conf = sum(confidences) / len(confidences) if confidences else None

        return {
            "ok": True,
            "engine": f"rapidocr-onnxruntime/{_engine_version()}",
            "text": full_text[:MAX_OUTPUT_CHARS],
            "truncated": truncated,
            "pages": pages_out,
            "pageCount": total,
            "pagesProcessed": len([p for p in pages_out if p["source"] != "error"]),
            "ocrPages": ocr_pages,
            "textPages": text_pages,
            "errorPages": errors,
            "timedOut": timed_out,
            "confidence": avg_conf,
            "ms": int((time.time() - started) * 1000),
        }
    finally:
        doc.close()
