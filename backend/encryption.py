"""PDF encryption/decryption with PyMuPDF (AES-256).

This is the current PDF-only implementation for Studio's Encryption tools.
The broader multi-format roadmap (age/GnuPG, msoffcrypto-tool, 7z, sandboxing)
is documented in docs/mwandishi-studio-docs/encryption.md.

Security notes:
- AES-256 only (PDF 2.0). No RC4/AES-128 for new encryption.
- Passwords are never logged.
- Owner password controls permissions; user password controls opening.
"""
from __future__ import annotations

import pymupdf as fitz

MAX_PAGES = 500
MAX_BYTES = 25 * 1024 * 1024

# PyMuPDF permission bits. A missing/false permission is withheld.
_PERMISSION_BITS = {
    "print": fitz.PDF_PERM_PRINT,
    "modify": fitz.PDF_PERM_MODIFY,
    "copy": fitz.PDF_PERM_COPY,
    "annotate": fitz.PDF_PERM_ANNOTATE,
    "form": fitz.PDF_PERM_FORM,
    "accessibility": fitz.PDF_PERM_ACCESSIBILITY,
    # assemble is a modify-class permission in PDF spec; keep off unless modify.
    "assemble": fitz.PDF_PERM_ASSEMBLE,
    "print_hq": fitz.PDF_PERM_PRINT_HQ,
}


class EncryptionError(ValueError):
    pass


def _open_pdf(raw: bytes) -> fitz.Document:
    if not raw:
        raise EncryptionError("Empty file.")
    if len(raw) > MAX_BYTES:
        raise EncryptionError("File is too large (max 25 MB).")
    try:
        doc = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise EncryptionError("Could not read this PDF.") from exc
    if doc.is_closed or doc.page_count == 0:
        doc.close()
        raise EncryptionError("This PDF has no pages.")
    if doc.page_count > MAX_PAGES:
        count = doc.page_count
        doc.close()
        raise EncryptionError(f"This PDF has too many pages ({count}). Max is {MAX_PAGES}.")
    return doc


def _perm_value(permissions: dict | None) -> int:
    # Default: no permissions granted beyond opening (most restrictive).
    # UI passes explicit booleans for the permissions it exposes.
    permissions = permissions or {}
    perm = 0
    for name, bit in _PERMISSION_BITS.items():
        if permissions.get(name):
            perm |= bit
    return int(perm)


def encrypt_pdf(
    raw: bytes,
    *,
    user_password: str = "",
    owner_password: str = "",
    permissions: dict | None = None,
) -> bytes:
    """Return an AES-256 encrypted PDF."""
    if not user_password and not owner_password:
        raise EncryptionError("Provide at least one password.")
    # Keep the user password non-empty for actual protection; owner password
    # falls back to user password so permissions are still enforced.
    user_pw = str(user_password or "")
    owner_pw = str(owner_password or "") or user_pw
    if not user_pw:
        raise EncryptionError("An open (user) password is required to protect this PDF.")

    doc = _open_pdf(raw)
    try:
        if doc.is_encrypted:
            raise EncryptionError("This PDF is already encrypted. Decrypt it first.")
        out = doc.tobytes(
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_pw,
            owner_pw=owner_pw,
            permissions=_perm_value(permissions),
            garbage=4,
            deflate=True,
        )
        return out
    finally:
        doc.close()


def decrypt_pdf(raw: bytes, *, password: str = "") -> bytes:
    """Remove encryption from a PDF the caller is authorized to open."""
    doc = _open_pdf(raw)
    try:
        if not doc.is_encrypted:
            # Nothing to do; return the original bytes unchanged.
            return raw

        pw = str(password or "")
        ok = doc.authenticate(pw)
        if not ok:
            # Some PDFs use an empty user password.
            ok = doc.authenticate("")
        if not ok:
            raise EncryptionError("Incorrect password.")

        # Save a clean, unencrypted copy.
        out = doc.tobytes(
            encryption=fitz.PDF_ENCRYPT_NONE,
            garbage=4,
            deflate=True,
        )
        return out
    finally:
        doc.close()
