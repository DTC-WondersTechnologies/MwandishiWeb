"""Startup readiness checks for the Studio tools.

Each tool gets a small, fast smoke test at process start so the logs show
whether it is actually usable, not merely importable:

    INFO: watermark ready (scan ok, 1 page)
    INFO: encryption ready (AES-256 round-trip ok)
    WARNING: export-pdf unavailable: Chrome not found at ...

Checks run in a daemon thread and never block or abort startup. Failures are
warnings: the API stays up so a missing optional dependency (Chrome,
LibreOffice) only disables the affected tool.
"""
from __future__ import annotations

import importlib
import logging
import os
import shutil

import pymupdf as fitz

import compress
import convert
import encryption
import ocr
import watermark

log = logging.getLogger("mwandishi.readiness")


def _tiny_pdf() -> bytes:
    doc = fitz.open()
    page = doc.new_page(width=200, height=200)
    page.insert_text((20, 40), "Mwandishi readiness", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def _check_watermark() -> str:
    result = watermark.scan_pdf(_tiny_pdf())
    return f"scan ok, {result['pageCount']} page(s)"


def _check_convert() -> str:
    pages = convert.pdf_to_images(_tiny_pdf(), "png", 72, 85, "")
    if not pages:
        raise RuntimeError("no pages rendered")
    return f"render ok, {len(pages)} page(s)"


def _check_compress() -> str:
    blob, stats = compress.compress_pdf(_tiny_pdf(), "light", False, False)
    if not blob.startswith(b"%PDF-"):
        raise RuntimeError("invalid PDF output")
    return f"{stats['originalBytes']} -> {stats['compressedBytes']} bytes"


def _check_encryption() -> str:
    encrypted = encryption.encrypt_pdf(
        _tiny_pdf(), user_password="readiness", owner_password="readiness"
    )
    decrypted = encryption.decrypt_pdf(encrypted, password="readiness")
    if not decrypted.startswith(b"%PDF-"):
        raise RuntimeError("invalid round-trip output")
    return "AES-256 round-trip ok"


def _check_ocr() -> str:
    ocr.warmup()
    return "model warmup ok"


def _check_pdf_export(chrome_path: str) -> str:
    if not chrome_path or not os.path.exists(chrome_path):
        raise RuntimeError(f"Chrome not found at {chrome_path or 'CHROME_PATH'}")
    import subprocess

    importlib.import_module("playwright.async_api")
    try:
        proc = subprocess.run(
            [chrome_path, "--version"],
            capture_output=True, text=True, timeout=5,
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Chrome failed to start: {exc}") from exc
    if proc.returncode != 0:
        raise RuntimeError(f"Chrome exited with code {proc.returncode}")
    version = (proc.stdout or proc.stderr or "").strip().splitlines()
    return version[0][:80] if version else "Chrome launch ok"


def _check_docx_export(soffice_bin: str) -> str:
    importlib.import_module("docx_render")
    if shutil.which(soffice_bin):
        return "native render + LibreOffice fallback"
    return "native render (LibreOffice fallback missing)"


def _check_payments() -> str:
    importlib.import_module("payments")
    return "Snippe configured" if os.environ.get("SNIPPE_API_KEY") else "sandbox mode"


def run(chrome_path: str = "", soffice_bin: str = "soffice") -> None:
    steps = [
        ("watermark", _check_watermark),
        ("convert", _check_convert),
        ("compress", _check_compress),
        ("encryption", _check_encryption),
        ("ocr", _check_ocr),
        ("export-pdf", lambda: _check_pdf_export(chrome_path)),
        ("export-docx", lambda: _check_docx_export(soffice_bin)),
        ("payments", _check_payments),
    ]
    for name, check in steps:
        try:
            detail = check()
        except Exception as exc:  # noqa: BLE001
            log.warning("%s unavailable: %s", name, str(exc)[:200])
        else:
            log.info("%s ready%s", name, f" ({detail})" if detail else "")
