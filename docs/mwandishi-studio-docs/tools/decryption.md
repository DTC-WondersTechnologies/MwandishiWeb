# Decryption vs. Password Recovery

> Companion to [encryption.md](encryption.md) and
> [../encryption-algorithms/algorithms.md](../encryption-algorithms/algorithms.md).
>
> Two ideas are often mixed together. This page keeps them separate:
>
> 1. **Decryption** — removing protection *with* the key (password). Supported.
> 2. **Password recovery / forcing** — trying to open a file *without* the key.
>    Not supported, and not something this tool will do.

---

## 1. Decryption (supported)

**Definition:** the file owner supplies the password; the tool verifies it and
rewrites the file without encryption.

### 1.1 What the tool does

| Input | Engine | Password |
|---|---|---|
| Encrypted PDF | PyMuPDF authenticate + resave (`backend/encryption.py::decrypt_pdf`) | Required unless the PDF has no open password |
| Mwandishi `.mwenc` | AES-256-GCM (`backend/container.py::decrypt_bytes`) | Required |
| Encrypted Office (DOCX/XLSX/PPTX, legacy DOC/XLS/PPT) | `msoffcrypto-tool` (`backend/officecrypto.py::decrypt_office`) | Required |

- `POST /api/studio/encryption/info` inspects first: method, key length,
  revision/version, whether a password is needed, page count, PDF version.
- `POST /api/studio/encryption/decrypt` performs the decryption.
- A wrong password fails cleanly: containers return
  `Incorrect password or damaged file.`; PDFs return an authentication error.
- The container restores the original filename and MIME type from its
  authenticated header.

### 1.2 PDF methods the inspector recognises

| Method | Dictionary | Can be decrypted with the password |
|---|---|---|
| AES-256 | V5 / R5–R6, `AESV3` | Yes |
| AES-128 | V4 / R4, `AESV2` | Yes |
| RC4-128 | V2 / R3 | Yes |
| RC4-40 | V1 / R2 | Yes |
| Certificate (`Adobe.PubSec`) | Public-key encryption | Only with the matching certificate/key |

### 1.3 UX rules

- Frame it as **"Remove password from a file you own"**.
- Show the inspected details before asking for the password.
- Never store, log or display the password.
- Password loss is permanent; the warning is shown before encrypting.

---

## 2. Password recovery / forcing (not supported)

**Definition:** attempting to open or remove encryption *without* the correct
password, e.g. brute force, dictionary guesses, or exploiting a weakness.

### 2.1 Why it is not built

- **AES-256 / AES-128 (PDF V5/R6, V4/R4) and `.mwenc`** use keys derived from
  the password. There is no master key, back door or shortcut. Guessing has to
  go through the same expensive key derivation as a legitimate attempt.
- **Argon2id** (container) and the PDF revision-specific KDF are deliberately
  slow and memory-hard, which is exactly what makes guessing impractical.
- **The product's security claim depends on this.** "A server breach must not
  expose user files" only holds if the password is the *only* key.
- **Legal/ethical risk.** Removing protection from files you do not own can
  violate copyright, privacy and computer-misuse laws.

### 2.2 What is realistically possible (for context, not offered here)

| Case | Reality |
|---|---|
| AES-256 PDFs | Effectively impossible to force; the project docs put R=3 brute-force success below 1%. |
| AES-128 / RC4-128 | Theoretically guessable if the password is weak; expensive and slow. |
| RC4-40 | Known cryptographic weaknesses make old files more recoverable with specialised external tools. |
| `.mwenc` | Argon2id + AES-256-GCM; no known practical attack without the password. |

If these are ever offered, they belong to a separate, clearly-labelled feature
with ethical sign-off and user-owned-file attestation — not to the Studio
Encryption tool.

### 2.3 If a password is lost

- The file cannot be opened by this tool.
- External specialised recovery services exist, but they rely on weak
  passwords or legacy algorithms and are outside this project's scope.
- The honest answer in the UI is: *"Password lost means the file cannot be
  recovered."*

---

## 3. Summary

| | Decryption | Forcing / recovery |
|---|---|---|
| Key available | Yes (user supplies it) | No |
| Supported | **Yes** | **No** |
| Endpoint | `/api/studio/encryption/decrypt` | none |
| Applies to | PDF, `.mwenc` | n/a |
| Security posture | Intended behaviour | Would break the security model |

**Scope:** password forcing is out of scope. This document describes
decryption (removing protection with the key) as the only supported operation.
