"""File-type detection and universal inspection for Studio encryption.

The goal is simple: before the user encrypts or decrypts anything, tell them
what the file is and what protection it already has. Detection is
content-first (magic bytes) with an extension fallback.

The ``modes`` list tells the UI which *safe* actions to offer:

- ``pdf-aes256``          PDF-native AES-256 (opens in normal PDF readers)
- ``office-agile``        Native Office password encryption (OOXML)
- ``container-aes256-gcm`` Mwandishi ``.mwenc`` container (any file)
"""
from __future__ import annotations

import io
import mimetypes
import os
import zipfile

import container
import encryption
import officecrypto

_OOXML_PREFIXES = ("word/", "xl/", "ppt/", "docProps/", "_rels/")
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".heif", ".avif"}
_OFFICE_EXT = {".docx", ".xlsx", ".pptx", ".doc", ".xls", ".ppt", ".docm", ".xlsm", ".pptm"}
_ARCHIVE_EXT = {".zip", ".7z", ".rar", ".gz", ".bz2", ".xz", ".tar"}
_TEXT_EXT = {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".yml", ".yaml", ".log", ".rtf", ".odt", ".ods", ".odp"}

_MODE_PDF = "pdf-aes256"
_MODE_OFFICE = "office-agile"
_MODE_CONTAINER = "container-aes256-gcm"


def detect_kind(raw: bytes, filename: str = "") -> str:
    ext = os.path.splitext(filename or "")[1].lower()

    if raw.startswith(b"%PDF-"):
        return "pdf"
    if container.is_container(raw):
        return "mwenc"
    if raw.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                names = archive.namelist()
            if "[Content_Types].xml" in names and any(n.startswith(_OOXML_PREFIXES) for n in names):
                return "ooxml"
        except Exception:  # noqa: BLE001
            pass
        return "zip"
    if raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image"
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "image"
    if raw.startswith(b"BM"):
        return "image"
    if raw[:4] in (b"II*\x00", b"MM\x00*"):
        return "image"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image"
    if raw[4:8] == b"ftyp":
        brand = raw[8:12]
        if brand in (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis"):
            return "image"
    if raw.startswith(b"7z\xbc\xaf\x27\x1c"):
        return "archive"
    if raw.startswith(b"Rar!\x1a\x07"):
        return "archive"
    if raw.startswith(b"\x1f\x8b"):
        return "archive"
    if raw.startswith(b"BZh"):
        return "archive"
    if raw.startswith(b"\xfd7zXZ\x00"):
        return "archive"
    if raw.startswith(b"ustar") or filename.lower().endswith(".tar"):
        return "archive"

    if ext in _OFFICE_EXT:
        return "office"
    if ext in _IMAGE_EXT:
        return "image"
    if ext in _ARCHIVE_EXT:
        return "archive"
    if ext in _TEXT_EXT:
        return "text"
    return "file"


def _mime_for(raw: bytes, kind: str, filename: str) -> str:
    if kind == "pdf":
        return "application/pdf"
    if kind == "mwenc":
        return "application/octet-stream"
    if kind == "image":
        if raw.startswith(b"\xff\xd8\xff"):
            return "image/jpeg"
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            return "image/png"
        if raw[:6] in (b"GIF87a", b"GIF89a"):
            return "image/gif"
        if raw.startswith(b"BM"):
            return "image/bmp"
        if raw[:4] in (b"II*\x00", b"MM\x00*"):
            return "image/tiff"
        if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
            return "image/webp"
        if raw[4:8] == b"ftyp":
            return "image/heic" if raw[8:12] in (b"heic", b"heix", b"hevc", b"heim", b"heis") else "image/avif"
    guessed = mimetypes.guess_type(filename or "")[0]
    return guessed or "application/octet-stream"


def _zip_encrypted(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            return any(info.flag_bits & 0x1 for info in archive.infolist())
    except Exception:  # noqa: BLE001
        return False


def _base(raw: bytes, filename: str, kind: str) -> dict:
    return {
        "kind": kind,
        "fileName": filename or None,
        "extension": (os.path.splitext(filename or "")[1].lower() or None),
        "mime": _mime_for(raw, kind, filename),
        "size": len(raw),
        "encrypted": False,
        "encryptionKnown": True,
        "needsPassword": False,
        "method": "None",
        "keyBits": 0,
        "filter": None,
        "version": None,
        "revision": None,
        "kdf": None,
        "pageCount": None,
        "pdfVersion": None,
        "originalName": None,
        "originalMime": None,
        "originalSize": None,
        "chunkSize": None,
        "modes": [],
        "canEncrypt": True,
        "canDecrypt": False,
        "decryptMode": None,
    }


def inspect_bytes(raw: bytes, filename: str = "") -> dict:
    """Return one normalized description for any uploaded file."""
    filename = filename or "file"
    kind = detect_kind(raw, filename)
    info = _base(raw, filename, kind)

    if kind == "pdf":
        pdf = encryption.inspect_pdf(raw)
        info.update({
            "encrypted": bool(pdf.get("encrypted")),
            "encryptionKnown": True,
            "needsPassword": bool(pdf.get("needsPassword")),
            "method": pdf.get("method"),
            "keyBits": pdf.get("keyBits") or 0,
            "filter": pdf.get("filter"),
            "version": pdf.get("version"),
            "revision": pdf.get("revision"),
            "pageCount": pdf.get("pageCount"),
            "pdfVersion": pdf.get("pdfVersion"),
        })
        if info["encrypted"]:
            info.update({
                "modes": [],
                "canEncrypt": False,
                "canDecrypt": True,
                "decryptMode": "pdf-password",
            })
        else:
            info.update({
                "modes": [_MODE_PDF, _MODE_CONTAINER],
                "canEncrypt": True,
                "canDecrypt": False,
                "decryptMode": None,
            })
        return info

    if kind == "mwenc":
        mw = container.inspect_container(raw)
        info.update({
            "encrypted": True,
            "encryptionKnown": True,
            "needsPassword": True,
            "method": mw.get("method"),
            "keyBits": mw.get("keyBits") or 256,
            "filter": mw.get("filter"),
            "version": mw.get("version"),
            "kdf": mw.get("kdf"),
            "originalName": mw.get("originalName"),
            "originalMime": mw.get("originalMime"),
            "originalSize": mw.get("originalSize"),
            "chunkSize": mw.get("chunkSize"),
            "modes": [],
            "canEncrypt": False,
            "canDecrypt": True,
            "decryptMode": "container-password",
        })
        return info

    if kind == "ooxml":
        info.update({
            "modes": [_MODE_OFFICE, _MODE_CONTAINER],
            "canEncrypt": True,
        })
        return info

    if kind == "ole":
        # Legacy Office files and OOXML files protected by Office are both OLE
        # containers. Ask msoffcrypto whether this one carries Office encryption.
        office = officecrypto.inspect_office(raw)
        if office["encrypted"]:
            info.update({
                **office,
                "encryptionKnown": True,
                "modes": [],
                "canEncrypt": False,
                "canDecrypt": True,
                "decryptMode": "office-password",
            })
        else:
            info.update({
                "encryptionKnown": False,
                "method": "Unknown",
                "modes": [_MODE_CONTAINER],
                "canEncrypt": True,
            })
        return info

    if kind == "zip":
        if _zip_encrypted(raw):
            info.update({
                "encrypted": True,
                "needsPassword": True,
                "method": "ZIP encryption",
                "modes": [],
                "canEncrypt": False,
                "canDecrypt": False,
            })
        else:
            info["modes"] = [_MODE_CONTAINER]
        return info

    if kind in ("image", "archive", "text", "office", "file"):
        info["modes"] = [_MODE_CONTAINER]
        info["canEncrypt"] = True
        if kind == "file":
            info["encryptionKnown"] = False
        return info

    info["modes"] = [_MODE_CONTAINER]
    return info
