"""Mwandishi export backend (FastAPI) — real files, no browser print dialog.

POST /api/export/pdf  { html, css, filename }            -> A4 PDF
POST /api/export/docx { data, theme, template, filename } -> .docx
                        { html, css, filename }            -> .docx (legacy fallback)
POST /api/feedback { rating, improvement, problem, page } -> { ok, id }
GET  /api/feedback (X-Admin-Key) ?min_rating=&limit=      -> { ok, count, items }
POST /api/studio/pdf/watermark/scan  (file)               -> { ok, pageCount, candidates }
POST /api/studio/pdf/watermark/remove (file, candidates)  -> cleaned PDF
POST /api/studio/pdf/watermark/add   (file, placements, images) -> stamped PDF
POST /api/studio/pdf/convert/pdf-to-images (file, format, dpi) -> PNG/JPG or ZIP
POST /api/studio/pdf/convert/images-to-pdf (images, pageSize) -> PDF
POST /api/studio/pdf/compress (file, level, grayscale, stripMetadata) -> smaller PDF
POST /api/studio/encryption/encrypt (file, userPassword, ownerPassword, permissions) -> encrypted PDF
POST /api/studio/encryption/decrypt (file, password) -> decrypted PDF
POST /api/studio/crack/aes128 (ciphertext_b64, iv_hex, known_prefix_hex, unknown_bytes) -> recovered key
POST /api/studio/ocr/image (file, mode) -> { ok, text, lines, confidence }
POST /api/studio/ocr/pdf   (file, max_pages, mode) -> { ok, text, pages, ... }
GET  /api/health -> { ok, pdf, docx, ai, crack }

PDF renders the exact HTML/CSS the site shows via headless Chrome, because CSS
only describes layout and Chrome is already the engine that draws the preview.

DOCX is built natively with python-docx. The obvious route — feed the same HTML
to LibreOffice — loses too much: its importer has no mapping for paragraph
borders, fills or text-transform, so the accent rule under each heading, the
skill-chip backgrounds and the uppercasing all vanished, and it names the font
without embedding it so Word re-flows everything. See docx_render.py. The
LibreOffice path is kept only as a fallback for clients that send HTML.

System needs (already on this box, override with env):
  Chrome/Chromium  -> CHROME_PATH (default /usr/bin/google-chrome)
  LibreOffice      -> SOFFICE_BIN (default soffice on PATH) — legacy fallback only

Run:
  python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
  cp .env.example .env   # then fill in your keys (never commit .env)
  PORT=8000 uvicorn main:app
"""
import os

from dotenv import load_dotenv

load_dotenv(override=True)  # backend/.env wins; commented lines are ignored

import base64
import datetime
import hmac
import io
import json
import logging
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import sys
from contextlib import redirect_stdout
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from playwright.async_api import async_playwright
from starlette.concurrency import run_in_threadpool

import payments
import watermark
import convert
import compress
import encryption
import container
import filetypes
import officecrypto
import metadata
import ocr
import readiness

# AES-128 cracker (sample.py) — imported lazily/defensively so that a missing
# `cryptography` dependency does not take the whole server down at startup.
# sample.py holds module-level FOUND + output_buffer, so concurrent calls MUST
# be serialised; _run_cracker() below handles that.
try:
    import sample as aes_cracker
    _AES_CRACKER_OK = True
    _AES_CRACKER_ERR = ""
except (ImportError, SystemExit) as _crack_exc:  # SystemExit: sample.py's dep check
    aes_cracker = None
    _AES_CRACKER_OK = False
    _AES_CRACKER_ERR = f"{type(_crack_exc).__name__}: {_crack_exc}"

PORT = int(os.environ.get("PORT", "8000"))


def _detect_chrome() -> str:
    env_c = os.environ.get("CHROME_PATH")
    if env_c and os.path.exists(env_c):
        return env_c
    if sys.platform == "win32":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
    return os.environ.get("CHROME_PATH", "/usr/bin/google-chrome")


CHROME_PATH = _detect_chrome()
SOFFICE_BIN = os.environ.get("SOFFICE_BIN", "soffice")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b")
CF_API_TOKEN = os.environ.get("CF_API_TOKEN", "")
CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "")
CF_MODEL = os.environ.get("CF_MODEL", "@cf/openai/gpt-oss-20b")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
DATA_DIR = Path(__file__).resolve().parent / "data"
FB_FILE = DATA_DIR / "feedback.jsonl"
_fb_lock = threading.Lock()

log = logging.getLogger("mwandishi")
if not log.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    log.addHandler(_h)
log.setLevel(logging.INFO)

app = FastAPI(title="MwandishiAI", description="MwandishiAI CV builder backend — AI chat, CV drafts, PDF/DOCX export.")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class ExportReq(BaseModel):
    html: str = ""
    css: str = ""
    filename: str = "document"
    # Structured CV payload. When present the .docx is built natively instead of
    # round-tripping the HTML through LibreOffice, which silently drops borders,
    # fills and text-transform. Older clients that only send html/css still work.
    data: dict | None = None
    theme: dict | None = None
    template: str = "graduate"


class DraftReq(BaseModel):
    name: str = ""
    job: str = ""
    level: str = "student"
    about: str = ""
    lang: str = "EN"
    country: str = ""
    region: str = ""


class ChatMsg(BaseModel):
    role: str = "user"
    content: str = ""


class ChatReq(BaseModel):
    messages: list[ChatMsg] = []
    lang: str = "EN"


def safe_name(name: str, ext: str) -> str:
    base = re.sub(r'[\\/:*?"<>|]', "-", name or "document")
    base = re.sub(r"(\.[a-z0-9]+)?$", ext, base, flags=re.IGNORECASE)
    return base or f"document{ext}"


def _ascii_filename(stem: str, ext: str) -> str:
    """ASCII-safe filename for Content-Disposition headers."""
    clean = re.sub(r"[^A-Za-z0-9._-]+", "-", (stem or "document")).strip("-._") or "document"
    ext = (ext or "").lstrip(".") or "bin"
    return f"{clean[:120]}.{ext}"


# The exact template's rail initials, exactly as the frontend export twin emits
# them: <p align="center"><font color="#244655" size="6"><b>KC</b></font></p>
EXACT_INITIALS_RE = re.compile(
    r'<p align="center"><font color="(#[0-9A-Fa-f]{6})" size="6"><b>([^<]{1,4})</b></font></p>'
)


# The exact export twin's outer table and rail cell, literally as emitted
# (attribute order tolerated; nothing else in any template looks like this).
EXACT_TABLE_RE = re.compile(
    r'<table\s+width="100%"\s+border="0"\s+cellpadding="10"\s+cellspacing="0"\s*>')
EXACT_RAIL_TD_RE = re.compile(
    r'<td\s+width="32%"\s+valign="top"\s+bgcolor="#EFEDEA"\s*>')


def exact_badge_html(html: str) -> str:
    """Give the exact rail initials the round web badge in the PDF.

    The web preview draws a 110px accent disc; the export HTML carries plain
    text, and Chrome (unlike Word-bound HTML) prints border-radius faithfully.
    So the backend circles it here at PDF render time instead of requiring a
    frontend change. No match (other templates, photo variant) -> untouched.
    """
    def _circle(m: "re.Match") -> str:
        color, initials = m.group(1), m.group(2)
        return (
            '<p align="center">'
            '<span style="display:inline-block;width:110px;height:110px;'
            'line-height:110px;border-radius:50%;'
            f'background:{color};color:#ffffff;font-size:34px;font-weight:700;">'
            f'{initials}</span></p>'
        )
    return EXACT_INITIALS_RE.sub(_circle, html)


def exact_badge_img(html: str) -> str:
    """Embed the round web badge as an image for the LibreOffice DOCX path.

    That path only receives HTML (no structured data), so the native badge
    renderer cannot run. But LibreOffice DOES embed data-URL images faithfully,
    so swap the initials line for the same badge PNG the native path uses.
    Non-exact HTML has no EFEDEA rail marker and passes through untouched.
    """
    if "#EFEDEA" not in html.upper():
        return html

    def _img(m: "re.Match") -> str:
        try:
            import base64
            from docx_render import badge_png
            raw = badge_png(m.group(2), m.group(1).lstrip("#"))
            b64 = base64.b64encode(raw).decode("ascii")
            return (f'<p align="center"><img src="data:image/png;base64,{b64}" '
                    f'width="110" height="110"></p>')
        except Exception:
            return m.group(0)
    return EXACT_INITIALS_RE.sub(_img, html)


def exact_rail_radius(html: str) -> str:
    """Round the exact rail's corners in the PDF like the web preview (6px).

    Chrome only honours cell radius under border-collapse:separate, while the
    print stylesheet collapses — so both the rail cell and its table are
    touched, inline (inline beats the stylesheet, and only this table matches).
    Anything without the EFEDEA rail marker passes through untouched.
    """
    if "#EFEDEA" not in html.upper():
        return html
    html = EXACT_TABLE_RE.sub(
        '<table width="100%" border="0" cellpadding="10" cellspacing="0" '
        'style="border-collapse:separate;border-spacing:0;">', html, count=1)
    # NOTE: the background rides in CSS as well as bgcolor — Chrome clips the
    # CSS-painted layer with border-radius but not the legacy attribute paint.
    return EXACT_RAIL_TD_RE.sub(
        '<td width="32%" valign="top" bgcolor="#EFEDEA" '
        'style="border-radius:6px;background:#EFEDEA;">',
        html, count=1)


def page_doc(html: str, css: str) -> str:
    # Engine-agnostic print hardening. The page box is declared once here and
    # must stay in step with the margin passed to page.pdf() below; if the two
    # disagree, Chrome prints an offset or double-spaced gutter.
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"><style>"
        "@page{size:A4;margin:10mm;}"
        "body{margin:0;-webkit-print-color-adjust:exact;print-color-adjust:exact}"
        "*{box-sizing:border-box}"
        "table{border-collapse:collapse;max-width:100%}"
        "img{max-width:100%;height:auto}"
        "h1,h2,h3,h4,p,li,div{orphans:2;widows:2}"
        f"{css or ''}</style></head><body>{html or ''}</body></html>"
    )


_browser = None


async def get_browser():
    global _browser
    if _browser is not None and _browser.is_connected():
        return _browser
    pw = await async_playwright().start()
    _browser = await pw.chromium.launch(
        executable_path=CHROME_PATH,
        args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
    )
    return _browser


@app.get("/")
async def root():
    return {"app": "MwandishiAI", "docs": "/docs", "health": "/api/health"}


@app.on_event("startup")
def _startup_tool_checks():
    # Smoke-test every Studio tool off the request path. This both warms the
    # OCR model and logs one readiness line per tool without blocking startup.
    threading.Thread(
        target=readiness.run,
        kwargs={"chrome_path": CHROME_PATH, "soffice_bin": SOFFICE_BIN},
        name="tool-readiness",
        daemon=True,
    ).start()


@app.get("/api/health")
async def health():
    pdf_ok, pdf_error = True, ""
    try:
        await get_browser()
    except Exception as e:  # noqa: BLE001
        pdf_ok, pdf_error = False, str(e)[:200]
    try:
        import importlib.util

        ocr_ok = importlib.util.find_spec("rapidocr_onnxruntime") is not None
    except Exception:  # noqa: BLE001
        ocr_ok = False
    return {
        "ok": True,
        "pdf": pdf_ok,
        "docx": shutil.which(SOFFICE_BIN) is not None,
        "ai": bool(GROQ_API_KEY),
        "aiFallback": bool(CF_API_TOKEN and CF_ACCOUNT_ID),
        "ocr": ocr_ok,
        "crack": _AES_CRACKER_OK,
        "pdfError": pdf_error,
    }


PDF_MAX_BYTES = 25 * 1024 * 1024
PNG_MAX_BYTES = 10 * 1024 * 1024
ENCRYPT_MAX_BYTES = container.MAX_BYTES


async def _read_encrypt_upload(file: UploadFile) -> bytes:
    data = await file.read(ENCRYPT_MAX_BYTES + 1)
    if len(data) > ENCRYPT_MAX_BYTES:
        raise HTTPException(413, "File is larger than 100 MB.")
    if not data:
        raise HTTPException(400, "Empty file.")
    return data


async def _read_pdf_upload(file: UploadFile) -> bytes:
    data = await file.read(PDF_MAX_BYTES + 1)
    if len(data) > PDF_MAX_BYTES:
        raise HTTPException(413, "This PDF is larger than 25 MB.")
    if not data:
        raise HTTPException(400, "Empty PDF.")
    return data


@app.post("/api/studio/pdf/watermark/scan")
async def studio_watermark_scan(file: UploadFile = File(...)):
    data = await _read_pdf_upload(file)
    try:
        result = await run_in_threadpool(watermark.scan_pdf, data)
    except watermark.WatermarkError as e:
        raise HTTPException(e.status, e.message)
    log.info("watermark scan pages=%d candidates=%d", result["pageCount"], len(result["candidates"]))
    return {"ok": True, **result}


@app.post("/api/studio/pdf/watermark/remove")
async def studio_watermark_remove(file: UploadFile = File(...), candidates: str = Form(...)):
    data = await _read_pdf_upload(file)
    try:
        blob = await run_in_threadpool(watermark.remove_pdf, data, candidates)
    except watermark.WatermarkError as e:
        raise HTTPException(e.status, e.message)
    stem = (file.filename or "document").rsplit(".", 1)[0]
    log.info("watermark remove in=%d out=%d", len(data), len(blob))
    return Response(
        content=blob,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-cleaned", ".pdf")}"'},
    )


@app.post("/api/studio/pdf/watermark/add")
async def studio_watermark_add(
    file: UploadFile = File(...),
    placements: str = Form(...),
    images: list[UploadFile] = File(default=[]),
):
    data = await _read_pdf_upload(file)
    image_map: dict[str, bytes] = {}
    for upload in images:
        blob = await upload.read(PNG_MAX_BYTES + 1)
        if len(blob) > PNG_MAX_BYTES:
            raise HTTPException(413, "A PNG is larger than 10 MB.")
        image_map[Path(upload.filename or "").stem] = blob
    try:
        out = await run_in_threadpool(watermark.add_pdf, data, placements, image_map)
    except watermark.WatermarkError as e:
        raise HTTPException(e.status, e.message)
    stem = (file.filename or "document").rsplit(".", 1)[0]
    log.info("watermark add in=%d out=%d images=%d", len(data), len(out), len(image_map))
    return Response(
        content=out,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-watermarked", ".pdf")}"'},
    )


@app.post("/api/studio/pdf/convert/pdf-to-images")
async def studio_convert_pdf_to_images(
    file: UploadFile = File(...),
    format: str = Form("png"),
    dpi: int = Form(150),
    quality: int = Form(85),
    pages: str = Form(""),
):
    data = await _read_pdf_upload(file)
    try:
        pages_out = await run_in_threadpool(convert.pdf_to_images, data, format, dpi, quality, pages)
    except convert.ConvertError as e:
        raise HTTPException(e.status, e.message)
    stem = (file.filename or "document").rsplit(".", 1)[0]
    ext, _ = convert.normalise_format(format)
    if len(pages_out) == 1:
        _, blob = pages_out[0]
        media = "image/jpeg" if ext == "jpg" else "image/png"
        return Response(
            content=blob,
            media_type=media,
            headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-page-1", f".{ext}")}"'},
        )
    import io
    import zipfile

    buff = io.BytesIO()
    with zipfile.ZipFile(buff, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, blob in pages_out:
            archive.writestr(name, blob)
    log.info("convert pdf->images pages=%d format=%s dpi=%d", len(pages_out), ext, dpi)
    return Response(
        content=buff.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-images", ".zip")}"'},
    )


@app.post("/api/studio/pdf/convert/images-to-pdf")
async def studio_convert_images_to_pdf(
    images: list[UploadFile] = File(...),
    pageSize: str = Form("a4"),
):
    blobs: list[bytes] = []
    for upload in images:
        blob = await upload.read(PNG_MAX_BYTES + 1)
        if len(blob) > PNG_MAX_BYTES:
            raise HTTPException(413, "An image is larger than 10 MB.")
        if blob:
            blobs.append(blob)
    try:
        out = await run_in_threadpool(convert.images_to_pdf, blobs, pageSize)
    except convert.ConvertError as e:
        raise HTTPException(e.status, e.message)
    stem = (images[0].filename or "images").rsplit(".", 1)[0] if images else "images"
    log.info("convert images->pdf images=%d pageSize=%s out=%d", len(blobs), pageSize, len(out))
    return Response(
        content=out,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-converted", ".pdf")}"'},
    )


@app.post("/api/studio/pdf/compress")
async def studio_compress_pdf(
    file: UploadFile = File(...),
    level: str = Form("balanced"),
    grayscale: bool = Form(False),
    stripMetadata: bool = Form(False),
):
    data = await _read_pdf_upload(file)
    try:
        blob, stats = await run_in_threadpool(
            compress.compress_pdf, data, level, grayscale, stripMetadata
        )
    except compress.CompressError as e:
        raise HTTPException(e.status, e.message)
    stem = (file.filename or "document").rsplit(".", 1)[0]
    log.info(
        "compress level=%s in=%d out=%d images=%d grayscale=%s stripMetadata=%s",
        stats["level"], stats["originalBytes"], stats["compressedBytes"],
        stats["images"], grayscale, stripMetadata,
    )
    return Response(
        content=blob,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(stem + "-compressed", ".pdf")}"'},
    )



@app.post("/api/studio/encryption/encrypt")
async def studio_encrypt_file(
    file: UploadFile = File(...),
    user_password: str = Form(""),
    owner_password: str = Form(""),
    permissions: str = Form("{}"),
    mode: str = Form("auto"),
):
    raw = await _read_encrypt_upload(file)
    name = (file.filename or "file").strip() or "file"
    selected = (mode or "auto").strip().lower()
    if selected == "auto":
        selected = "pdf-aes256" if raw.startswith(b"%PDF-") else "container-aes256-gcm"

    if selected == "pdf-aes256":
        try:
            perms = json.loads(permissions or "{}")
            if not isinstance(perms, dict):
                perms = {}
        except Exception:
            perms = {}
        try:
            out = await run_in_threadpool(
                encryption.encrypt_pdf,
                raw,
                user_password=user_password,
                owner_password=owner_password,
                permissions=perms,
            )
        except encryption.EncryptionError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
        except Exception:
            log.exception("studio pdf encrypt failed")
            return JSONResponse({"ok": False, "error": "Encryption failed."}, status_code=500)

        stem = re.sub(r"(?i)\.pdf$", "", name) or "document"
        return Response(
            content=out,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{_ascii_filename(stem + "-encrypted", "pdf")}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if selected in ("office-agile", "office"):
        try:
            out = await run_in_threadpool(officecrypto.encrypt_office, raw, user_password)
        except officecrypto.OfficeCryptoError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
        except Exception:
            log.exception("studio office encrypt failed")
            return JSONResponse({"ok": False, "error": "Encryption failed."}, status_code=500)

        ext = os.path.splitext(name)[1].lower() or ".docx"
        stem = os.path.splitext(name)[0] or "document"
        log.info("encryption office name=%s in=%d out=%d", name, len(raw), len(out))
        return Response(
            content=out,
            media_type=file.content_type or "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{_ascii_filename(stem + "-encrypted", ext.lstrip("."))}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if selected in ("container-aes256-gcm", "container", "aes-256-gcm"):
        password = user_password or owner_password
        try:
            out = await run_in_threadpool(
                container.encrypt_bytes,
                raw,
                name,
                password,
                file.content_type or None,
            )
        except container.ContainerError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
        except Exception:
            log.exception("studio container encrypt failed")
            return JSONResponse({"ok": False, "error": "Encryption failed."}, status_code=500)

        stem = re.sub(r"\.[^./\\]*$", "", name) or "file"
        log.info("encryption container name=%s in=%d out=%d", name, len(raw), len(out))
        return Response(
            content=out,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{_ascii_filename(stem + "-encrypted", "mwenc")}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    return JSONResponse(
        {"ok": False, "error": "Unsupported encryption mode."},
        status_code=422,
    )


@app.post("/api/studio/encryption/decrypt")
async def studio_decrypt_file(
    file: UploadFile = File(...),
    password: str = Form(""),
):
    raw = await _read_encrypt_upload(file)
    name = (file.filename or "file").strip() or "file"

    if raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and officecrypto.is_office_encrypted(raw):
        try:
            out = await run_in_threadpool(officecrypto.decrypt_office, raw, password)
        except officecrypto.OfficeCryptoError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
        except Exception:
            log.exception("studio office decrypt failed")
            return JSONResponse({"ok": False, "error": "Decryption failed."}, status_code=500)

        ext = os.path.splitext(name)[1].lower() or ".docx"
        stem = os.path.splitext(name)[0] or "document"
        stem = re.sub(r"(?i)-encrypted$", "", stem) or stem
        log.info("decryption office name=%s out=%d", name, len(out))
        return Response(
            content=out,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{_ascii_filename(stem + "-decrypted", ext.lstrip("."))}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    if container.is_container(raw):
        try:
            out, original_name, mime = await run_in_threadpool(
                container.decrypt_bytes, raw, password
            )
        except container.ContainerError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
        except Exception:
            log.exception("studio container decrypt failed")
            return JSONResponse({"ok": False, "error": "Decryption failed."}, status_code=500)

        stem, ext = os.path.splitext(original_name or name)
        log.info("decryption container name=%s out=%d", name, len(out))
        return Response(
            content=out,
            media_type=mime or "application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{_ascii_filename(stem or "file", (ext.lstrip(".") or "bin"))}"',
                "Access-Control-Expose-Headers": "Content-Disposition",
            },
        )

    try:
        out = await run_in_threadpool(
            encryption.decrypt_pdf,
            raw,
            password=password,
        )
    except encryption.EncryptionError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    except Exception:
        log.exception("studio pdf decrypt failed")
        return JSONResponse({"ok": False, "error": "Decryption failed."}, status_code=500)

    stem = re.sub(r"(?i)\.pdf$", "", name) or "document"
    return Response(
        content=out,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{_ascii_filename(stem + "-decrypted", "pdf")}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


@app.post("/api/studio/encryption/info")
async def studio_encryption_info(file: UploadFile = File(...)):
    data = await _read_encrypt_upload(file)
    name = (file.filename or "file").strip() or "file"
    try:
        info = await run_in_threadpool(filetypes.inspect_bytes, data, name)
    except encryption.EncryptionError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    except container.ContainerError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    except Exception:
        log.exception("studio encryption info failed")
        return JSONResponse({"ok": False, "error": "Could not inspect this file."}, status_code=500)
    log.info(
        "encryption info name=%s kind=%s encrypted=%s method=%s needsPassword=%s",
        name, info.get("kind"), info.get("encrypted"),
        info.get("method"), info.get("needsPassword"),
    )
    return {"ok": True, **info}


async def _read_metadata_upload(file: UploadFile) -> bytes:
    limit = metadata.MAX_BYTES
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "This file is larger than 25 MB.")
    if not data:
        raise HTTPException(400, "Empty file.")
    return data


@app.post("/api/studio/metadata/read")
async def studio_metadata_read(
    file: UploadFile = File(...),
    last_modified: str = Form(""),
):
    data = await _read_metadata_upload(file)
    name = (file.filename or "file").strip() or "file"
    try:
        stamp = float(last_modified) if last_modified else None
    except ValueError:
        stamp = None
    try:
        report = await run_in_threadpool(metadata.read_metadata, data, name, stamp)
    except metadata.MetadataError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    except Exception:
        log.exception("studio metadata read failed")
        return JSONResponse({"ok": False, "error": "Could not read this file."}, status_code=500)
    log.info("metadata read name=%s kind=%s fields=%d", name, report.get("kind"), len(report.get("fields", [])))
    return {"ok": True, **report}


@app.post("/api/studio/metadata/write")
async def studio_metadata_write(
    file: UploadFile = File(...),
    updates: str = Form("{}"),
    strip: bool = Form(False),
):
    data = await _read_metadata_upload(file)
    name = (file.filename or "file").strip() or "file"
    try:
        parsed = json.loads(updates or "{}")
        if not isinstance(parsed, dict):
            raise ValueError("updates must be an object")
    except Exception:
        return JSONResponse({"ok": False, "error": "Invalid metadata updates."}, status_code=422)
    try:
        out, filename, mime = await run_in_threadpool(
            metadata.write_metadata, data, name, parsed, strip
        )
    except metadata.MetadataError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    except Exception:
        log.exception("studio metadata write failed")
        return JSONResponse({"ok": False, "error": "Could not edit this file."}, status_code=500)
    log.info("metadata write name=%s strip=%s keys=%d out=%d", name, strip, len(parsed), len(out))
    stem, dot, ext = filename.rpartition(".")
    if not dot:
        stem, ext = filename, "bin"
    return Response(
        content=out,
        media_type=mime,
        headers={
            "Content-Disposition": f'attachment; filename="{_ascii_filename(stem, ext)}"',
            "Access-Control-Expose-Headers": "Content-Disposition",
        },
    )


# ============================================================
# AES-128 partial-key cracker  (wraps sample.py, unchanged)
# ============================================================
# sample.py holds module-level FOUND + output_buffer, so we MUST serialise
# calls and drain the buffer before each run. The result is only available as
# a printed line ("*** FOUND KEY: <hex> ***"), so we capture stdout.
CRACK_LOCK = threading.Lock()
CRACK_FOUND_RE = re.compile(r"FOUND KEY:\s*([0-9a-fA-F]+)")


class CrackReq(BaseModel):
    ciphertext_b64: str = Field(..., description="AES-CBC ciphertext, base64")
    iv_hex: str = Field(..., description="16-byte IV, hex")
    known_prefix_hex: str = Field(..., description="known key prefix bytes, hex")
    unknown_bytes: int = Field(2, ge=1, le=3,
                               description="trailing key bytes to brute-force (max 3)")


def _run_cracker(ks, ciphertext: bytes, iv: bytes) -> bytes | None:
    """Serialise calls into sample.crack() and return the recovered key or None."""
    with CRACK_LOCK:
        # Drain any stale entries left by a previous (possibly aborted) run.
        while True:
            try:
                aes_cracker.output_buffer.get_nowait()
            except queue.Empty:
                break
        buf = io.StringIO()
        try:
            with redirect_stdout(buf):
                aes_cracker.crack(ks, ciphertext, iv)
        finally:
            captured = buf.getvalue()
    m = CRACK_FOUND_RE.search(captured)
    return bytes.fromhex(m.group(1)) if m else None


@app.post("/api/studio/crack/aes128")
async def studio_crack_aes128(req: CrackReq):
    if not _AES_CRACKER_OK:
        raise HTTPException(503, f"AES cracker not available: {_AES_CRACKER_ERR}")

    try:
        ciphertext = base64.b64decode(req.ciphertext_b64, validate=True)
        iv = bytes.fromhex(req.iv_hex)
        prefix = bytes.fromhex(req.known_prefix_hex)
    except Exception:
        raise HTTPException(400, "ciphertext_b64 must be base64; iv_hex and known_prefix_hex must be hex.")

    if len(iv) != 16:
        raise HTTPException(400, "iv_hex must decode to exactly 16 bytes.")
    if len(ciphertext) == 0 or len(ciphertext) % 16 != 0:
        raise HTTPException(400, "ciphertext must be a non-empty multiple of 16 bytes.")
    if len(prefix) + req.unknown_bytes != 16:
        raise HTTPException(400, "len(known_prefix_hex) + unknown_bytes must equal 16.")

    keyspace = 1 << (8 * req.unknown_bytes)
    if keyspace > (1 << 24):
        # 3 bytes = 16.7M keys. Enough to keep worst case under ~2 min even
        # with sample.py's throttled producers; anything larger is DoS bait.
        raise HTTPException(422, "unknown_bytes too large for an HTTP endpoint (max 3).")

    ks = aes_cracker.KeySpace(prefix, req.unknown_bytes)

    t0 = time.perf_counter()
    try:
        key = await run_in_threadpool(_run_cracker, ks, ciphertext, iv)
    except Exception:
        log.exception("crack aes128 failed")
        raise HTTPException(500, "Crack failed.")
    elapsed = time.perf_counter() - t0
    ms = int(elapsed * 1000)

    if key is None:
        log.info("crack aes128 keyspace=%d found=false ms=%d", keyspace, ms)
        return JSONResponse(
            {"ok": False, "error": "key not found",
             "keyspace": keyspace, "elapsedMs": ms},
            status_code=422,
        )

    log.info("crack aes128 keyspace=%d found=true ms=%d", keyspace, ms)
    return {
        "ok": True,
        "keyHex": key.hex(),
        "keyspace": keyspace,
        "elapsedMs": ms,
        "keysPerSec": int(keyspace / elapsed) if elapsed > 0 else 0,
    }


@app.post("/api/studio/ocr/image")
async def studio_ocr_image(
    file: UploadFile = File(...),
    mode: str = Form("auto"),
    lang: str = Form("default"),
):
    data = await file.read(ocr.MAX_IMAGE_BYTES + 1)
    name = (file.filename or "image").strip() or "image"
    try:
        result = await run_in_threadpool(ocr.ocr_image_bytes, data, mode=mode, lang=lang)
    except ocr.OcrError as exc:
        raise HTTPException(exc.status, exc.message)
    except Exception:
        log.exception("studio ocr image failed")
        raise HTTPException(500, "OCR failed for this image.")
    log.info(
        "ocr image name=%s bytes=%d chars=%d cached=%s ms=%s",
        name, len(data), len(result.get("text", "")),
        result.get("cached"), result.get("ms"),
    )
    return result


@app.post("/api/studio/ocr/pdf")
async def studio_ocr_pdf(
    file: UploadFile = File(...),
    max_pages: int = Form(12),
    start_page: int = Form(1),
    end_page: int = Form(0),
    mode: str = Form("auto"),
    lang: str = Form("default"),
    dedup_headers: bool = Form(False),
):
    data = await _read_pdf_upload(file)
    name = (file.filename or "document.pdf").strip() or "document.pdf"
    try:
        result = await run_in_threadpool(
            ocr.ocr_pdf_bytes,
            data,
            max_pages=max_pages,
            start_page=start_page,
            end_page=(end_page or None),
            mode=mode,
            lang=lang,
            dedup_headers=dedup_headers,
        )
    except ocr.OcrError as exc:
        raise HTTPException(exc.status, exc.message)
    except Exception:
        log.exception("studio ocr pdf failed")
        raise HTTPException(500, "OCR failed for this PDF.")
    log.info(
        "ocr pdf name=%s bytes=%d pages=%s chars=%d errors=%s ms=%s",
        name, len(data), result.get("pagesProcessed"),
        len(result.get("text", "")), result.get("errorPages"), result.get("ms"),
    )
    return result

@app.post("/api/export/pdf")
async def export_pdf(req: ExportReq):
    if not req.html.strip():
        raise HTTPException(400, "html required")
    try:
        browser = await get_browser()
        context = await browser.new_context(java_script_enabled=False)
        page = await context.new_page()
        try:
            # Block private network and metadata endpoint SSRF attempts
            async def _filter_route(route):
                u = route.request.url.lower()
                if any(x in u for x in ("169.254.", "127.0.0.1", "localhost", "10.", "192.168.", "172.16.")):
                    await route.abort()
                else:
                    await route.continue_()

            await page.route("**/*", _filter_route)
            # Circle-ify exact rail initials + round the rail (no-ops for
            # every other template).
            html = exact_rail_radius(exact_badge_html(req.html))
            await page.set_content(page_doc(html, req.css), wait_until="networkidle", timeout=15000)
            pdf = await page.pdf(
                format="A4",
                print_background=True,
                margin={"top": "10mm", "bottom": "10mm", "left": "10mm", "right": "10mm"},
            )
        finally:
            await page.close()
            await context.close()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"pdf failed: {str(e)[:300]}")
    return Response(
        content=bytes(pdf),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(req.filename, ".pdf")}"'},
    )


@app.post("/api/export/docx")
async def export_docx(req: ExportReq):
    # Preferred path: build the OOXML directly. LibreOffice's HTML importer only
    # maps a small CSS subset, so an HTML round-trip loses every paragraph
    # border, fill and uppercasing, and only names (never embeds) the font.
    if req.data:
        from docx_render import render_docx
        try:
            blob = render_docx(req.data, req.theme or {}, req.template or "graduate")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(500, f"docx render failed: {str(e)[:300]}")
        log.info("docx native template=%s bytes=%d", req.template or "graduate", len(blob))
        return Response(
            content=blob,
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{safe_name(req.filename, ".docx")}"'},
        )

    if not req.html.strip():
        raise HTTPException(400, "html or data required")

    # Formal application letters keep their layout only if built natively: the
    # LibreOffice round-trip below flattens text-align, text-indent and
    # font-family. Detect the lt-* markup and render it with python-docx.
    try:
        import letter_docx
        if letter_docx.looks_like_letter(req.html):
            spec = letter_docx.parse(req.html)
            blob = letter_docx.render(spec)
            log.info("docx letter-native bytes=%d", len(blob))
            return Response(
                content=blob,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": f'attachment; filename="{safe_name(req.filename, ".docx")}"'},
            )
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"letter docx render failed: {str(e)[:300]}")

    if shutil.which(SOFFICE_BIN) is None:
        raise HTTPException(500, "libreoffice not available")
    tmp = tempfile.mkdtemp(prefix="mrcv-")
    try:
        src = os.path.join(tmp, "cv.doc")
        with open(src, "w", encoding="utf-8") as f:
            # Badge the exact rail for the LibreOffice path too (no-op else).
            f.write(page_doc(exact_badge_img(req.html), req.css))
        proc = subprocess.run(
            [
                SOFFICE_BIN, "--headless",
                "-env:UserInstallation=file://" + os.path.join(tmp, "soprofile"),
                "--infilter=HTML",
                "--convert-to", "docx:MS Word 2007 XML",
                "--outdir", tmp, src,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        out = os.path.join(tmp, "cv.docx")
        if proc.returncode != 0 or not os.path.exists(out):
            raise HTTPException(500, f"convert failed: {(proc.stderr or '')[:300]}")
        with open(out, "rb") as f:
            data = f.read()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log.info("docx libreoffice-fallback template=%s bytes=%d", req.template or "?", len(data))
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{safe_name(req.filename, ".docx")}"'},
    )


class FeedbackIn(BaseModel):
    rating: int = Field(0, ge=0, le=5)
    improvement: str = Field("", max_length=2000)
    problem: str = Field("", max_length=2000)
    page: str = Field("", max_length=120)


@app.post("/api/feedback")
async def feedback_post(fb: FeedbackIn):
    # Public inbox: anyone may write, only the admin key may read (see below).
    # One JSON object per line, so a crash can never corrupt earlier entries.
    entry = {
        "id": uuid.uuid4().hex[:12],
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "rating": fb.rating,
        "improvement": fb.improvement.strip(),
        "problem": fb.problem.strip(),
        "page": fb.page.strip(),
    }
    if not entry["improvement"] and not entry["problem"] and not entry["rating"]:
        raise HTTPException(400, "rating or text required")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with _fb_lock:
            with open(FB_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as e:
        raise HTTPException(500, f"feedback store failed: {str(e)[:200]}")
    return {"ok": True, "id": entry["id"]}


@app.get("/api/feedback")
async def feedback_list(
    x_admin_key: str = Header("", alias="X-Admin-Key"),
    min_rating: int = Query(0, ge=0, le=5),
    limit: int = Query(200, ge=1, le=1000),
):
    # Fail closed: with no ADMIN_KEY configured, nobody reads anything.
    if not ADMIN_KEY or not hmac.compare_digest(x_admin_key, ADMIN_KEY):
        raise HTTPException(403, "admin key required")
    items = []
    try:
        with open(FB_FILE, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    items.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    items = [e for e in items if isinstance(e, dict) and int(e.get("rating", 0) or 0) >= min_rating]
    items.sort(key=lambda e: e.get("at", ""), reverse=True)
    return {"ok": True, "count": len(items), "items": items[:limit]}


DRAFT_SYSTEM = (
    "You turn rough job-seeker notes into structured CV data for Tanzanian job seekers. "
    "Reply with ONLY a valid JSON object, no markdown, no commentary. Schema: "
    '{"summary": str, "phone": str, "email": str, "address": str, '
    '"education": [{"school": str, "qualification": str, "start": str, "end": str}], '
    '"experience": [{"employer": str, "role": str, "start": str, "end": str, "bullets": [str]}], '
    '"skills": [str]}. '
    "Rewrite duty descriptions as strong achievement bullets with numbers where stated. "
    "Follow the target work location's CV conventions (e.g. Tanzania expects 2 referees; "
    "keep it to 1-2 pages; referees section only when that market expects it). "
    "NEVER invent employers, schools, dates or contacts; leave unknown fields as empty strings. "
    "Keep every value truthful to the notes."
)


def cf_chat(messages: list, temperature: float = 0.3) -> str:
    """Cloudflare Workers AI fallback (OpenAI-compatible endpoint)."""
    import json as _json
    import urllib.request

    if not CF_API_TOKEN or not CF_ACCOUNT_ID:
        raise RuntimeError("cloudflare not configured (CF_API_TOKEN/CF_ACCOUNT_ID missing)")
    body = _json.dumps({
        "model": CF_MODEL,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }).encode()
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {CF_API_TOKEN}"},
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        data = _json.loads(r.read().decode())
    if isinstance(data, dict) and data.get("success") is False:
        raise RuntimeError(str(data.get("errors", ["cloudflare error"]))[:200])
    return data["choices"][0]["message"]["content"]


def ai_complete(messages: list) -> str:
    """Groq first, Cloudflare Workers AI on any Groq failure."""
    errors = []
    attempts = [
        lambda: groq_chat(messages, temperature=0.6),
        lambda: groq_chat(messages, temperature=0.0),
        lambda: cf_chat(messages, temperature=0.3),
        lambda: cf_chat(messages, temperature=0.0),
    ]
    for fn in attempts:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            errors.append(str(e)[:120])
    raise RuntimeError("all AI providers failed: " + " | ".join(errors))


def groq_chat(messages: list, temperature: float = 0.3) -> str:
    import json as _json
    import urllib.request

    body = _json.dumps({
        "model": GROQ_MODEL,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
        "messages": messages,
    }).encode()
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {GROQ_API_KEY}",
            # Groq sits behind Cloudflare, which blocks urllib's default UA (error 1010)
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
        },
    )
    with urllib.request.urlopen(req, timeout=25) as r:
        data = _json.loads(r.read().decode())
    return data["choices"][0]["message"]["content"]


@app.post("/api/ai/draft")
async def ai_draft(req: DraftReq):
    import json as _json

    has_ai = bool(GROQ_API_KEY) or bool(CF_API_TOKEN and CF_ACCOUNT_ID)
    if not has_ai:
        raise HTTPException(503, "AI not configured (GROQ_API_KEY or CF_API_TOKEN missing)")
    if not req.name.strip() and not req.about.strip():
        raise HTTPException(400, "name or about required")
    lang_name = "Kiswahili" if req.lang.upper() == "SW" else "English"
    geo = ", ".join(x for x in (req.region.strip(), req.country.strip()) if x)
    user_msg = (
        f"Candidate name: {req.name.strip()}\nTarget job: {req.job.strip()}\n"
        f"Level: {req.level.strip()}\nTarget work location: {geo or 'not specified'}\n"
        f"Language for all text: {lang_name}\n"
        f"Rough notes:\n{req.about.strip()}"
    )
    try:
        raw = ai_complete(
            [{"role": "system", "content": DRAFT_SYSTEM}, {"role": "user", "content": user_msg}],
        )
        start, end = raw.find("{"), raw.rfind("}")
        draft = _json.loads(raw[start:end + 1] if start >= 0 and end > start else raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI generation failed: {str(e)[:200]}")
    if not isinstance(draft, dict):
        raise HTTPException(502, "AI returned unusable data")
    return {"ok": True, "draft": draft}


CHAT_SYSTEM = (
    "You are Mwandishi AI, a friendly CV interviewer for job seekers. "
    "Hold a SHORT natural conversation to collect six slots: "
    "1) full name, 2) target job title, 3) experience level "
    "(one of: student, fresher, experienced), 4) country they are job hunting in, "
    "5) city/region, 6) background notes (school, work, phone, skills). "
    "Ask ONE short question at a time, in order, skipping anything already known. "
    "Combine country+city into a single question like 'Which country and city are you job hunting in?'. "
    "When offering a fixed set of choices (especially experience level), present them as a "
    "numbered list (1. 2. 3.) and accept numeric answers ('1', '2'), "
    "multi-picks ('1, 3'), or 'all' / 'all of them' / 'zote' meaning every option. "
    "Acknowledge answers warmly and briefly. "
    "LANGUAGE: start in the conversation language given, BUT if the user writes in "
    "Kiswahili at any point, switch the entire conversation to Kiswahili immediately. "
    "When all six slots are known, stop asking. "
    "Reply with ONLY a valid JSON object, no markdown: "
    '{"reply": str, "done": bool, "name": str, "job": str, "level": str, '
    '"country": str, "region": str, "about": str}. '
    "reply = your next message (empty string when done). "
    "about = background-relevant user messages only (school, work, phone, skills), "
    "concatenated; NEVER copy the name, job title, level, country or region answers into about. "
    "Never invent values; leave unknown slots as empty strings. "
    'Example reply: {"reply": "Asante! Kazi gani unalenga?", "done": false, '
    '"name": "Juma", "job": "", "level": "", "country": "", "region": "", "about": ""}. '
    "FINAL RULE: your entire response must be exactly one JSON object and nothing else."
)


@app.post("/api/ai/chat")
async def ai_chat(req: ChatReq):
    import json as _json

    has_ai = bool(GROQ_API_KEY) or bool(CF_API_TOKEN and CF_ACCOUNT_ID)
    if not has_ai:
        raise HTTPException(503, "AI not configured (GROQ_API_KEY or CF_API_TOKEN missing)")
    lang_name = "Kiswahili" if req.lang.upper() == "SW" else "English"
    convo = [{"role": "system", "content": CHAT_SYSTEM + f" Conversation language: {lang_name}."}]
    for m in (req.messages or [])[-12:]:
        if m.role in ("user", "assistant") and m.content.strip():
            convo.append({"role": m.role, "content": m.content.strip()[:1500]})
    try:
        raw = ai_complete(convo)
        start, end = raw.find("{"), raw.rfind("}")
        out = _json.loads(raw[start:end + 1] if start >= 0 and end > start else raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"AI chat failed: {str(e)[:200]}")
    if not isinstance(out, dict) or "reply" not in out:
        raise HTTPException(502, "AI returned unusable data")
    for k in ("reply", "name", "job", "level", "country", "region", "about"):
        if not isinstance(out.get(k), str):
            out[k] = ""
    out["done"] = bool(out.get("done")) and bool(out.get("name", "").strip())
    return out


# ---- mobile money payments (Snippe Pay / M-Pesa USSD Push) ----
class CheckoutReq(BaseModel):
    device_id: str
    item: str
    phone: str
    amount: int = 1500


@app.post("/api/pay/checkout")
async def pay_checkout(req: CheckoutReq):
    try:
        res = payments.create_checkout(
            device_id=req.device_id,
            item=req.item,
            phone=req.phone,
            amount=req.amount,
        )
        return res
    except ValueError as ve:
        raise HTTPException(400, str(ve))
    except Exception as e:
        raise HTTPException(502, f"payment failed: {str(e)[:200]}")


@app.post("/api/pay/callback")
async def pay_callback(request: Request, x_snippe_signature: str = Header("", alias="X-Snippe-Signature")):
    body_bytes = await request.body()
    if not payments.verify_webhook_signature(body_bytes, x_snippe_signature):
        raise HTTPException(403, "invalid webhook signature")
    try:
        data = json.loads(body_bytes.decode("utf-8"))
    except Exception:
        raise HTTPException(400, "invalid json")

    status = data.get("status")
    meta = data.get("metadata", {})
    device_id = meta.get("device_id")
    item = meta.get("item")
    phone = data.get("phone_number", "")
    tx_id = data.get("id", data.get("reference", uuid.uuid4().hex[:12]))

    if status == "paid" and device_id and item:
        payments.record_entitlement(
            device_id=device_id,
            item=item,
            phone_hash=payments.hash_phone(phone),
            tx_id=str(tx_id),
            mode="live",
        )
        return {"ok": True, "recorded": True}
    return {"ok": True, "recorded": False, "status": status}


@app.get("/api/pay/status")
async def pay_status(device_id: str = Query(...), item: str = Query(...)):
    unlocked = payments.has_entitlement(device_id, item)
    return {"ok": True, "device_id": device_id, "item": item, "unlocked": unlocked}


@app.get("/api/pay/entitlements")
async def pay_entitlements(device_id: str = Query(...)):
    items = payments.get_device_entitlements(device_id)
    return {"ok": True, "device_id": device_id, "entitlements": items}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)