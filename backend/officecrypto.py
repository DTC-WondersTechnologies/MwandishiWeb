"""Native Microsoft Office password encryption (OOXML Agile / Standard).

Uses ``msoffcrypto-tool`` so encrypted DOCX/XLSX/PPTX still open in Word,
Excel and PowerPoint with a password prompt. The output of OOXML encryption is
an OLE compound file (``D0 CF 11 E0``) wrapping an ``EncryptedPackage`` stream,
which is why encrypted Office files are detected as OLE, not ZIP.

Passwords are never logged.
"""
from __future__ import annotations

import io

import msoffcrypto

MAX_BYTES = 100 * 1024 * 1024


class OfficeCryptoError(ValueError):
    """Raised for unreadable files, wrong passwords or unsupported input."""


def _office_file(raw: bytes):
    if not raw:
        raise OfficeCryptoError("Empty file.")
    if len(raw) > MAX_BYTES:
        raise OfficeCryptoError("File is too large (max 100 MB).")
    try:
        return msoffcrypto.OfficeFile(io.BytesIO(raw))
    except Exception as exc:  # noqa: BLE001
        raise OfficeCryptoError("Could not read this Office file.") from exc


def is_office_encrypted(raw: bytes) -> bool:
    """Best-effort check; returns False for anything msoffcrypto can't read."""
    try:
        return bool(_office_file(raw).is_encrypted())
    except OfficeCryptoError:
        return False


def inspect_office(raw: bytes) -> dict:
    """Describe native Office encryption without needing the password."""
    office = _office_file(raw)
    base = {
        "encrypted": False,
        "needsPassword": False,
        "method": "None",
        "keyBits": 0,
        "filter": None,
        "version": None,
        "revision": None,
        "kdf": None,
    }
    try:
        encrypted = bool(office.is_encrypted())
    except Exception:  # noqa: BLE001
        encrypted = False
    if not encrypted:
        return base

    try:
        info = office.info or {}
    except Exception:  # noqa: BLE001
        info = {}

    bits = info.get("passwordKeyBits")
    agile = "spinValue" in info
    if agile:
        method = f"Office Agile (AES-{bits or 128})"
    else:
        method = f"Office Standard (AES-{bits or 128})"

    return {
        "encrypted": True,
        "needsPassword": True,
        "method": method,
        "keyBits": bits or None,
        "filter": "Office OOXML",
        "version": None,
        "revision": None,
        "kdf": info.get("passwordHashAlgorithm"),
    }


def encrypt_office(raw: bytes, password: str) -> bytes:
    """Apply native Office password encryption (Agile for OOXML)."""
    if not password:
        raise OfficeCryptoError("A password is required to protect this Office file.")
    office = _office_file(raw)
    if office.is_encrypted():
        raise OfficeCryptoError("This Office file is already encrypted. Decrypt it first.")
    out = io.BytesIO()
    try:
        office.encrypt(password, out)
    except Exception as exc:  # noqa: BLE001
        raise OfficeCryptoError("Could not encrypt this Office file.") from exc
    return out.getvalue()


def decrypt_office(raw: bytes, password: str = "") -> bytes:
    """Remove native Office password encryption."""
    office = _office_file(raw)
    if not office.is_encrypted():
        return raw
    try:
        office.load_key(password=password or "")
    except Exception as exc:  # noqa: BLE001
        raise OfficeCryptoError("Incorrect password or damaged file.") from exc
    out = io.BytesIO()
    try:
        office.decrypt(out)
    except Exception as exc:  # noqa: BLE001
        raise OfficeCryptoError("Incorrect password or damaged file.") from exc
    return out.getvalue()
