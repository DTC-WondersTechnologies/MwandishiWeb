# Encryption Algorithms Reference

> Companion to [encryption.md](../tools/encryption.md). This page catalogues the
> algorithms Mwandishi Studio may use, grouped by role, with guidance on which
> ones are safe for new work and which exist only for compatibility.

## Contents

1. [Symmetric encryption](#1-symmetric-encryption)
2. [Asymmetric encryption](#2-asymmetric-encryption)
3. [PDF-native encryption](#3-pdf-native-encryption)
4. [Office-native encryption](#4-office-native-encryption)
5. [Key derivation functions](#5-key-derivation-functions)
6. [Hashing algorithms](#6-hashing-algorithms)
7. [Algorithms to avoid](#7-algorithms-to-avoid)
8. [Quick selection guide](#8-quick-selection-guide)
9. [How Mwandishi Studio applies this](#9-how-mwandishi-studio-applies-this)

---

## 1. Symmetric encryption

Symmetric ciphers encrypt the actual file data with a single secret key.

| Algorithm | Variants / modes | Notes | Guidance |
|---|---|---|---|
| **AES** | 128-, 192-, 256-bit keys; GCM or CBC mode | The standard bulk cipher. GCM is authenticated (AEAD); CBC alone is not. | **AES-256-GCM** preferred for new data. Avoid CBC-only designs. |
| **ChaCha20** | ChaCha20-Poly1305, XChaCha20-Poly1305 | Fast stream cipher; the Poly1305 variants are AEAD. XChaCha20 has a larger nonce for random use. | **Recommended**, especially on devices without AES hardware acceleration. |
| **Blowfish** | CBC and other legacy modes | 64-bit block cipher; vulnerable to birthday/Sweet32-style attacks on large inputs. | Legacy compatibility only. Do not choose for new designs. |
| **Twofish** | 128-bit block, up to 256-bit keys | AES finalist; strong but less common in tooling. | Acceptable alternative; not a default. |
| **Serpent** | 128-bit block, 128/192/256-bit keys | AES finalist; conservative design, slower in software. | Acceptable alternative; not a default. |
| **Camellia** | 128-bit block, 128/192/256-bit keys | ISO/IEC and Japanese standard; AES-like performance. | Acceptable alternative where required for interoperability. |

**Rule of thumb:** use an AEAD construction (AES-256-GCM or
XChaCha20-Poly1305) so confidentiality and integrity are handled together.

---

## 2. Asymmetric encryption

Asymmetric keys encrypt *keys*, not bulk data. They are normally combined with
a symmetric cipher in a hybrid scheme: asymmetric encryption protects the
per-file symmetric key, and the symmetric cipher protects the file.

| Algorithm | Typical role | Notes | Guidance |
|---|---|---|---|
| **RSA** | Key transport and signatures; e.g. RSA-OAEP | Widely supported, but keys and ciphertexts are large. Use at least 2048-bit keys (3072+ preferred). | Use **RSA-OAEP** only where compatibility requires it. |
| **ECC** | Elliptic-curve cryptography family | Smaller keys and signatures than RSA at equivalent strength. | Preferred modern choice. |
| **X25519** | Curve25519 key exchange | Fast, misuse-resistant Diffie-Hellman on Curve25519. | **Recommended** for key agreement. |
| **ECDH** | Elliptic Curve Diffie-Hellman | General family for deriving a shared secret. X25519 is a concrete instantiation. | Use via audited libraries; do not hand-roll. |
| **Ed25519** | Digital signatures | Often paired with X25519 for signed key exchange. | **Recommended** for signatures. |

**Rule of thumb:** X25519 + Ed25519 for new designs; RSA-OAEP for legacy
interoperability. Never use asymmetric encryption directly on large files.

---

## 3. PDF-native encryption

These are the encryption schemes defined by the PDF specification (ISO 32000).
They are selected through the PDF `/Encrypt` dictionary, not through a generic
cipher API.

| Method | PDF version | Dictionary | Status | Mwandishi Studio |
|---|---|---|---|---|
| **AES-256** | PDF 2.0 | V5 / R5–R6, `AESV3` | Current standard. | **Produced by the Encrypt tool.** |
| **AES-128** | PDF 1.6+ | V4 / R4, `AESV2` | Legacy but not broken. | Recognised on decrypt; not offered for new encryption. |
| **RC4-128** | Older PDFs | V2 / R3 | Deprecated and insecure. | Recognised on decrypt only. |
| **RC4-40** | Very old PDFs | V1 / R2 | Legacy and insecure. | Recognised on decrypt only. |

**Notes**

- The product only creates **AES-256 (V5/R6)** files. This matches the
  "no RC4/AES-128 for new encryption" rule in
  [encryption.md](../tools/encryption.md).
- The decrypt tool can *identify* older methods so users understand what they
  are opening; identification is not the same as offering them for creation.
- AES-256 PDFs cannot be opened without the correct password. Do not market the
  decrypt tool as a password cracker.

---

## 4. Office-native encryption

Office documents (DOCX, XLSX, PPTX and legacy DOC/XLS/PPT) use their own
container-level encryption schemes.

| Scheme | Office version | Cipher / mode | Notes | Guidance |
|---|---|---|---|---|
| **Agile Encryption** | Office 2010+ | AES in CBC mode; hash algorithm configurable | The modern OOXML scheme. AES-128 is a common default; AES-256 is available. | **Preferred** for native Office encryption. |
| **Standard Encryption** | Office 2007 | AES in ECB mode; SHA-1 | Older OOXML scheme. ECB and SHA-1 are weak by modern standards. | Legacy compatibility only. |
| **DES / DESX / 3DES / RC2** | Legacy Office | Legacy ciphers | Kept for opening very old files. | **Not recommended**; never use for new encryption. |

**Notes**

- Native Office encryption is convenient because the file still opens in Word,
  Excel, or PowerPoint with a password prompt.
- For strong protection outside an organisation, wrap the finished Office file
  with `age` or GnuPG instead (see
  [encryption.md §2.3](../tools/encryption.md#23-microsoft-office-docx-xlsx-pptx-and-legacy-docxlsppt)).
- AES-128 vs AES-256 in Agile is a compatibility/strength trade-off; prefer
  AES-256 when the target Office versions support it.

---

## 5. Key derivation functions

KDFs turn a user password into an encryption key. They are not ciphers, but the
overall security of password-based encryption depends on them.

| KDF | Properties | Guidance |
|---|---|---|
| **Argon2** | Memory-hard; **Argon2id** is the recommended variant | **Preferred** for new password-based encryption. Baseline from [encryption.md](../tools/encryption.md): `m=64 MB, t=3, p=1`, tuned to server capacity. |
| **scrypt** | Memory-hard; older but still sound | Acceptable alternative when Argon2id is unavailable. |
| **PBKDF2** | CPU-hard only; widely supported | Fallback with a high iteration count. Weaker against GPU/ASIC attackers than Argon2id or scrypt. |
| **HKDF** | Not password-hardening; derives subkeys from an existing master key | Use to derive per-file or per-purpose subkeys. Not a replacement for a password KDF. |

**Requirements**

- Generate a fresh random salt per file/operation (16 bytes recommended).
- Never use a raw password as a key.
- Never reuse one derived key across unrelated files; derive per-file subkeys
  with HKDF where a master key exists.

> PDF-native encryption uses its own key-derivation procedure defined by the PDF
> specification (revision-dependent). It is not user-selectable in the PDF
> Encrypt tool.

---

## 6. Hashing algorithms

Hashes provide integrity checks and are often paired with encryption.

| Algorithm | Use | Guidance |
|---|---|---|
| **SHA-256** | Integrity, fingerprints, verification | **Recommended** default. |
| **SHA-512** | Integrity, higher security margin | **Recommended** where output size is not a concern. |
| **SHA-1** | Legacy Office Standard Encryption and old protocols | Legacy compatibility only; collisions are practical. |
| **BLAKE3** | Fast integrity/verification (optional) | Good modern choice for file verification when supported by the stack. |

**Verification pattern:** hash the plaintext before encryption, store or return
the hash, recompute it after decryption, and refuse to serve a file whose hash
does not match.

---

## 7. Algorithms to avoid

| Algorithm | Why |
|---|---|
| **RC4** (all key sizes) | Biased keystream and practical attacks; deprecated in PDF and TLS. |
| **DES** | 56-bit key; brute-forceable. |
| **3DES** | 64-bit block; Sweet32-style attacks; deprecated. |
| **MD5** | Broken collision resistance; unsuitable for integrity or signatures. |
| **RC2** | Legacy and weak; retained only for old Office files. |

Blowfish is also legacy (64-bit block) and should not be selected for new
designs even though it is not as broken as RC4.

---

## 8. Quick selection guide

| Need | Choose |
|---|---|
| Encrypt a PDF for a user password | **AES-256 (PDF 2.0, V5/R6)** |
| Encrypt arbitrary files or images | **XChaCha20-Poly1305** or **AES-256-GCM** (e.g. via `age` or libsodium) |
| Derive a key from a password | **Argon2id**; scrypt or high-iteration PBKDF2 as fallback |
| Derive subkeys from a master key | **HKDF** |
| Verify file integrity | **SHA-256** (or BLAKE3 where available) |
| Exchange keys / sign metadata | **X25519 + Ed25519**; RSA-OAEP only for compatibility |
| Open a legacy PDF or Office file | Recognise AES-128 / RC4 / 3DES, but do not create new files with them |

---

## 9. How Mwandishi Studio applies this

| Area | Current behaviour | Source |
|---|---|---|
| PDF encryption | AES-256 only (V5/R6, `AESV3`), with user and optional owner passwords plus permission flags. | `backend/encryption.py`, [encryption.md](../tools/encryption.md) |
| PDF decryption | Removes protection when the correct password is supplied; reports the detected method without cracking it. | `backend/encryption.py`, `inspect_pdf()` |
| PDF method detection | Recognises AES-256, AES-128, RC4-128, RC4-40 and certificate-based (`Adobe.PubSec`) encryption. | `backend/encryption.py`, `_method_from_dict()` |
| Universal file encryption | Any non-PDF file is encrypted into a Mwandishi `.mwenc` container: AES-256-GCM (1 MB chunks) with an Argon2id password KDF and a verified plaintext SHA-256. | `backend/container.py`, `backend/filetypes.py` |
| Office / images / arbitrary files | Currently via the `.mwenc` container; native Office (Agile) encryption and `age`/GnuPG interoperability remain roadmap items. | [encryption.md](../tools/encryption.md) |

**Non-negotiable for new work:** AEAD only, memory-hard password KDF, audited
libraries, and no user-selectable legacy ciphers in the UI.
