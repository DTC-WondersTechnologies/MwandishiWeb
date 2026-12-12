"""Mwandishi universal encrypted container (``.mwenc``).

This is the "strong encrypt" format for any file type. It is deliberately
format-agnostic: the original bytes are encrypted as-is, so the result is an
opaque ``.mwenc`` file that only this tool (or a compatible implementation)
can open. PDFs that need to keep opening in normal PDF readers should use the
PDF-native AES-256 path instead.

Format
------
::

    MAGIC (8 bytes) | header length (4 bytes, big-endian) | header JSON | chunks

The header is authenticated indirectly: every chunk's AEAD associated data
binds ``sha256(header)``, the chunk index and a final-chunk flag. This stops
header tampering and truncation attacks.

Security
--------
- AES-256-GCM (AEAD) with a fresh random key per file.
- Argon2id password KDF by default; scrypt is used only when argon2-cffi is
  unavailable.
- Per-chunk nonce = 4-byte random prefix + 8-byte chunk counter.
- Plaintext SHA-256 is stored in the header and re-checked on decrypt.
- Passwords are never logged.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import mimetypes
import os
import re

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

try:  # pragma: no cover - exercised indirectly
    from argon2.low_level import Type as Argon2Type
    from argon2.low_level import hash_secret_raw as argon2_hash
    _HAS_ARGON2 = True
except Exception:  # noqa: BLE001
    _HAS_ARGON2 = False

MAGIC = b"MWENC1\x00\x00"
ALGORITHM = "AES-256-GCM"
KDF_ARGON2ID = "argon2id"
KDF_SCRYPT = "scrypt"
VERSION = 1

CHUNK_SIZE = 1024 * 1024
MAX_BYTES = 100 * 1024 * 1024
MAX_PASSWORD_BYTES = 1024
MAX_HEADER_BYTES = 64 * 1024
_TAG_LEN = 16


class ContainerError(ValueError):
    """Raised for invalid input, wrong passwords or corrupted containers."""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def is_container(raw: bytes) -> bool:
    return bool(raw) and raw.startswith(MAGIC)


def _b64e(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _b64d(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ContainerError("This encrypted file is damaged (bad header).") from exc


def _canonical(header: dict) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _clean_name(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f]+", "", base)
    return base[:200] or "file"


def _derive_key(password: str, salt: bytes) -> tuple[bytes, dict]:
    """Return ``(key, kdf_header)`` for a new container."""
    secret = (password or "").encode("utf-8")
    if not secret:
        raise ContainerError("A password is required.")
    if len(secret) > MAX_PASSWORD_BYTES:
        raise ContainerError("This password is too long.")
    if _HAS_ARGON2:
        params = {"salt": _b64e(salt), "timeCost": 3, "memoryKiB": 64 * 1024, "parallelism": 1}
        key = argon2_hash(
            secret=secret,
            salt=salt,
            time_cost=params["timeCost"],
            memory_cost=params["memoryKiB"],
            parallelism=params["parallelism"],
            hash_len=32,
            type=Argon2Type.ID,
        )
        return key, {"name": KDF_ARGON2ID, **params}

    params = {"salt": _b64e(salt), "n": 2 ** 15, "r": 8, "p": 1}
    key = hashlib.scrypt(secret, salt=salt, n=params["n"], r=params["r"], p=params["p"], dklen=32)
    return key, {"name": KDF_SCRYPT, **params}


def _derive_key_from_header(password: str, kdf: dict) -> bytes:
    """Re-derive a key from header parameters, with strict bounds."""
    secret = (password or "").encode("utf-8")
    if not secret:
        raise ContainerError("A password is required.")
    if len(secret) > MAX_PASSWORD_BYTES:
        raise ContainerError("This password is too long.")

    name = kdf.get("name")
    salt = _b64d(str(kdf.get("salt", "")))
    if not (8 <= len(salt) <= 64):
        raise ContainerError("This encrypted file is damaged (bad salt).")

    if name == KDF_ARGON2ID:
        if not _HAS_ARGON2:
            raise ContainerError("This file needs argon2 support to open.")
        time_cost = int(kdf.get("timeCost", 0))
        memory_kib = int(kdf.get("memoryKiB", 0))
        parallelism = int(kdf.get("parallelism", 0))
        if not (1 <= time_cost <= 10 and 8 * 1024 <= memory_kib <= 256 * 1024 and 1 <= parallelism <= 4):
            raise ContainerError("This encrypted file has invalid KDF settings.")
        return argon2_hash(
            secret=secret,
            salt=salt,
            time_cost=time_cost,
            memory_cost=memory_kib,
            parallelism=parallelism,
            hash_len=32,
            type=Argon2Type.ID,
        )

    if name == KDF_SCRYPT:
        n = int(kdf.get("n", 0))
        r = int(kdf.get("r", 0))
        p = int(kdf.get("p", 0))
        if not (2 ** 12 <= n <= 2 ** 20 and n & (n - 1) == 0 and 1 <= r <= 32 and 1 <= p <= 4):
            raise ContainerError("This encrypted file has invalid KDF settings.")
        return hashlib.scrypt(secret, salt=salt, n=n, r=r, p=p, dklen=32)

    raise ContainerError("Unsupported key-derivation method.")


def _iter_plain_chunks(stream: io.BytesIO):
    current = stream.read(CHUNK_SIZE)
    while True:
        nxt = stream.read(CHUNK_SIZE)
        yield current, not nxt
        if not nxt:
            break
        current = nxt


def _aad(header_digest: bytes, index: int, final: bool) -> bytes:
    return header_digest + index.to_bytes(8, "big") + (b"\x01" if final else b"\x00")


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def encrypt_bytes(raw: bytes, filename: str, password: str, mime: str | None = None) -> bytes:
    """Encrypt raw bytes into the ``.mwenc`` container."""
    if not raw:
        raise ContainerError("This file is empty.")
    if len(raw) > MAX_BYTES:
        raise ContainerError("File is too large (max 100 MB).")

    name = _clean_name(filename)
    salt = os.urandom(16)
    key, kdf = _derive_key(password, salt)
    prefix = os.urandom(4)
    header = {
        "v": VERSION,
        "alg": ALGORITHM,
        "kdf": kdf,
        "nonce": _b64e(prefix),
        "chunkSize": CHUNK_SIZE,
        "name": name,
        "mime": mime or mimetypes.guess_type(name)[0] or "application/octet-stream",
        "size": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    header_bytes = _canonical(header)
    header_digest = hashlib.sha256(header_bytes).digest()

    out = bytearray(MAGIC)
    out += len(header_bytes).to_bytes(4, "big")
    out += header_bytes

    cipher = AESGCM(key)
    for index, (chunk, final) in enumerate(_iter_plain_chunks(io.BytesIO(raw))):
        nonce = prefix + index.to_bytes(8, "big")
        out += cipher.encrypt(nonce, chunk, _aad(header_digest, index, final))
    return bytes(out)


def _parse(raw: bytes) -> tuple[dict, bytes, bytes]:
    if not is_container(raw):
        raise ContainerError("This is not a Mwandishi encrypted file.")
    offset = len(MAGIC)
    if len(raw) < offset + 4:
        raise ContainerError("This encrypted file is damaged (missing header).")
    header_len = int.from_bytes(raw[offset:offset + 4], "big")
    offset += 4
    if not (1 <= header_len <= MAX_HEADER_BYTES):
        raise ContainerError("This encrypted file is damaged (bad header size).")
    if len(raw) < offset + header_len + _TAG_LEN:
        raise ContainerError("This encrypted file is damaged (truncated).")
    header_bytes = raw[offset:offset + header_len]
    offset += header_len
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ContainerError("This encrypted file is damaged (bad header).") from exc
    if not isinstance(header, dict):
        raise ContainerError("This encrypted file is damaged (bad header).")
    if header.get("v") != VERSION or header.get("alg") != ALGORITHM:
        raise ContainerError("This encrypted file uses an unsupported format.")
    return header, header_bytes, raw[offset:]


def inspect_container(raw: bytes) -> dict:
    """Describe a container without needing its password."""
    header, _header_bytes, _body = _parse(raw)
    kdf = header.get("kdf") if isinstance(header.get("kdf"), dict) else {}
    try:
        size = int(header.get("size", 0))
    except (TypeError, ValueError):
        size = 0
    return {
        "kind": "mwenc",
        "encrypted": True,
        "encryptionKnown": True,
        "needsPassword": True,
        "method": ALGORITHM,
        "keyBits": 256,
        "filter": "Mwandishi container",
        "version": VERSION,
        "revision": None,
        "kdf": kdf.get("name"),
        "originalName": _clean_name(str(header.get("name", ""))) if header.get("name") else None,
        "originalMime": header.get("mime"),
        "originalSize": size,
        "chunkSize": int(header.get("chunkSize", 0) or 0),
        "pdfVersion": None,
        "pageCount": None,
    }


def decrypt_bytes(raw: bytes, password: str = "") -> tuple[bytes, str, str]:
    """Decrypt a container and return ``(plaintext, original_name, mime)``."""
    header, header_bytes, body = _parse(raw)
    kdf = header.get("kdf")
    if not isinstance(kdf, dict):
        raise ContainerError("This encrypted file is damaged (bad KDF).")

    key = _derive_key_from_header(password, kdf)
    try:
        prefix = _b64d(str(header.get("nonce", "")))
    except ContainerError:
        raise
    if len(prefix) != 4:
        raise ContainerError("This encrypted file is damaged (bad nonce).")

    try:
        chunk_size = int(header.get("chunkSize", 0))
    except (TypeError, ValueError):
        chunk_size = 0
    if not (4 * 1024 <= chunk_size <= 8 * 1024 * 1024):
        raise ContainerError("This encrypted file has an invalid chunk size.")

    try:
        expected_size = int(header.get("size", -1))
    except (TypeError, ValueError):
        expected_size = -1
    expected_hash = str(header.get("sha256", ""))

    header_digest = hashlib.sha256(header_bytes).digest()
    cipher = AESGCM(key)
    parts: list[bytes] = []
    total = 0
    pos = 0
    index = 0
    body_len = len(body)

    while pos < body_len:
        remaining = body_len - pos
        if remaining > chunk_size + _TAG_LEN:
            length = chunk_size + _TAG_LEN
            final = False
        else:
            length = remaining
            final = True
        chunk = body[pos:pos + length]
        pos += length
        try:
            plain = cipher.decrypt(prefix + index.to_bytes(8, "big"), chunk, _aad(header_digest, index, final))
        except Exception as exc:  # noqa: BLE001
            raise ContainerError("Incorrect password or damaged file.") from exc
        parts.append(plain)
        total += len(plain)
        if total > MAX_BYTES:
            raise ContainerError("Decrypted data is too large.")
        index += 1

    if not parts:
        raise ContainerError("This encrypted file is damaged (no data).")

    plaintext = b"".join(parts)
    if expected_size >= 0 and total != expected_size:
        raise ContainerError("Incorrect password or damaged file.")
    if expected_hash and hashlib.sha256(plaintext).hexdigest() != expected_hash:
        raise ContainerError("Incorrect password or damaged file.")

    name = _clean_name(str(header.get("name", ""))) if header.get("name") else "file"
    mime = str(header.get("mime") or mimetypes.guess_type(name)[0] or "application/octet-stream")
    return plaintext, name, mime
