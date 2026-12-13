# File Encryption Utility — Requirements & Implementation Considerations

> **Scope:** PDF, images, Microsoft Office files, and arbitrary file types.
> **Related:** [decryption.md](decryption.md) separates password-based decryption from unsupported password forcing.
> **Model:** Password-based encryption as default; optional service-managed vault.
> **Principle:** Treat every feature as a *key-management system that scrambles files*, not a file-scrambler that happens to have keys.

## 0. Current Implementation (as built)

The Studio Encryption tool is now universal: it accepts any file up to 100 MB
(PDF-native encryption keeps the 25 MB PDF limit), detects the type, shows the
file and protection details, and offers only safe modes.

| File | Modes offered | Output |
|---|---|---|
| PDF, not encrypted | `pdf-aes256` (PDF-native, default) and `container-aes256-gcm` | `.pdf` or `.mwenc` |
| PDF, already encrypted | none (inspect + decrypt only) | decrypted `.pdf` |
| DOCX/XLSX/PPTX, not encrypted | `office-agile` (native Office password) and `container-aes256-gcm` | same Office extension or `.mwenc` |
| Office file, already encrypted | none (inspect + decrypt only) | decrypted Office file |
| Images, archives, text, any other file | `container-aes256-gcm` | `<name>.mwenc` |
| Mwandishi `.mwenc` | none (inspect + decrypt only) | original file restored |

**Engines**

- **PDF-native:** `backend/encryption.py` (PyMuPDF, AES-256, V5/R6). Files still
  open in normal PDF readers.
- **Office-native:** `backend/officecrypto.py` (`msoffcrypto-tool`): Agile
  encryption for OOXML, so DOCX/XLSX/PPTX still open in Word/Excel/PowerPoint
  with a password prompt. Encrypted Office files are OLE containers, which is
  why detection reports them as `ole` with `Office Agile (AES-256)`.
- **Universal container:** `backend/container.py` (`.mwenc`):
  - AES-256-GCM, 1 MB chunks, per-chunk nonce + chunk index + final flag bound
    as AEAD associated data (prevents truncation/reordering).
  - Argon2id password KDF (64 MiB, t=3, p=1); scrypt only when argon2 is absent.
  - Plaintext SHA-256 stored in the header and verified on decrypt.
  - Header holds the original name, MIME type and size so decrypt restores them.
- **Detection / inspection:** `backend/filetypes.py` (magic bytes first,
  extension fallback) returns `kind`, `method`, `keyBits`, `needsPassword`,
  `modes`, `canDecrypt`, plus container metadata when applicable.

**API** (`backend/main.py`)

- `POST /api/studio/encryption/info` — inspect any file.
- `POST /api/studio/encryption/encrypt` — `file`, `mode` (`auto|pdf-aes256|office-agile|container-aes256-gcm`), `user_password`, `owner_password`, `permissions`.
- `POST /api/studio/encryption/decrypt` — `file`, `password` (PDF or `.mwenc` auto-detected).

**Decryption support**

| Input | Method | Password |
|---|---|---|
| Encrypted PDF | PDF-native (AES-256/128, RC4-128/40, cert) | Required unless the PDF has no open password |
| `.mwenc` container | AES-256-GCM | Required |

- Decryption always verifies the password; a wrong password returns
  `{"ok": false, "error": "Incorrect password or damaged file."}` for
  containers or a PDF authentication error.
- The container restores the original filename and MIME type from its
  authenticated header.
- Inspect before decrypt so users see the method, key length and revision.

**Not yet implemented:** legacy Office (DOC/XLS/PPT) native encryption,
encrypted ZIP/certificate-based PDFs, folder/batch input, and age/GnuPG
interoperability.
The universal container is Mwandishi-specific, so it requires this tool to open.
Password-less decryption ("cracking"/"forcing") is intentionally not supported.

---

## 1. Architecture Principles (Non-Negotiable)

| # | Principle | Rationale |
|---|---|---|
| 1 | **Password-based (user-held key) is the default** | A server breach must not expose user files. Zero-knowledge by default. |
| 2 | **Never invent cryptography** | Use audited libraries (libsodium, age, GnuPG, msoffcrypto-tool, qpdf). |
| 3 | **AEAD only** | AES-256-GCM or XChaCha20-Poly1305. Reject CBC/CTR-only modes for new data. |
| 4 | **Memory-hard KDF** | Argon2id preferred; PBKDF2 (high iteration) as fallback. Never raw passwords as keys. |
| 5 | **Stream in chunks** | Fixed-size chunks with per-chunk nonce + chunk index bound into AAD. Constant memory for GB-scale files. |
| 6 | **Sandbox every crypto job** | No network, minimal filesystem, restricted user. Crypto tools are high-value targets. |
| 7 | **Zeroize key material** | Clear keys from memory after use (`defer secure.Zero(key)`, `sodium_memzero`). |
| 8 | **Format-aware wrapping** | Match the tool to the file type — native format when it improves UX, generic AEAD when it improves security. |

---

## 2. Supported File Types & Per-Format Requirements

### 2.1 PDF Files

**Encryption (add protection)**
- **Tool:** `qpdf` (primary) or PyMuPDF (content-preserving fallback).
- **Cipher:** AES-256 (PDF 2.0). **Do NOT offer RC4-40, RC4-128, or AES-128** for new encryption.
- **Command reference:**
  ```bash
  qpdf --encrypt userpass ownerpass 256 \
       --modify=none --print=none --extract=n \
       input.pdf output.pdf
  ```
- **Permissions to expose in UI:** print, modify, copy/extract, annotate, form-fill, accessibility.
- **Owner password vs user password:** distinguish clearly. Owner = full control; user = open-only.

**Decryption (remove protection)**
- **Tool (reference):** `qpdf --decrypt --password=... input.pdf output.pdf`
- **Implemented here:** PyMuPDF `authenticate` + resave, exposed as `POST /api/studio/encryption/decrypt` (`backend/encryption.py::decrypt_pdf`).
- **Requirement:** the correct open password (or owner password). Decryption is a *password-verified* operation, not a bypass.
- **Inspect first:** `POST /api/studio/encryption/info` reports the detected method (AES-256, AES-128, RC4-128, RC4-40, certificate), key length, revision and whether a password is needed. The decrypt UI shows this before asking for the password.
- **Supported methods for decryption:** any PDF encryption the reader can authenticate against with a supplied password (AES-256/V5/R6, AES-128/V4/R4, RC4-128/V2, RC4-40/V1).
- **Reality check:** AES-256 PDFs cannot be bypassed without the correct password. Success rate for R=3 brute force is effectively <1%.
- **Framing:** Market as "Remove password from a PDF you own" — never as a password cracker.
- **Out of scope:** a password-less "force decrypt" (sometimes proposed as a "punching gun" tool). This is not possible for AES-256 and is deliberately not built: the security model depends on the password being the only key.
- **Legacy files:** RC4-40 / RC4-128 recovery is sometimes possible with external tools; it is a separate, clearly-labeled feature requiring ethical sign-off, not part of this tool.

**Pitfalls**
- **Ghostscript CVE-2025-48708:** cleartext password could leak into generated PDF arguments. Pin Ghostscript ≥ 10.05.1 and avoid passing passwords on the command line.
- **Ghostscript CVE-2026-101258:** `-dSAFER` sandbox escape via crafted PostScript/EPS. Reinforces the sandboxing rule for all pipelines that touch Ghostscript.

### 2.2 Images (JPG, PNG, TIFF, HEIC, WebP, RAW)

**Encryption**
- Treat as raw binary. No image-specific crypto library is needed.
- **Primary tools:** `age -p -o image.jpg.age image.jpg` or `gpg --symmetric image.jpg`.
- **Programmatic:** libsodium `crypto_secretstream_*` or PyCryptodome AEAD in chunked mode.

**Metadata is the real risk**
- Phone photos carry EXIF: GPS coordinates, camera serial, timestamps, sometimes owner name.
- Encryption hides contents but NOT the fact that metadata is inside the payload — if the file is ever decrypted and shared, that metadata leaks.
- **Requirement:** Offer a "Strip metadata before encryption" toggle (default: ON for photos).
- **Tool:** `exiftool -all= image.jpg` or `piexif` for programmatic use.
- Some tools (SafeShare) strip metadata client-side before the encryption step — mirror this pattern.

**Format notes**
- HEIC/AVIF/JPEG-XL: encrypt as raw binary (no format-specific handling needed), but if you ever preview/convert them, convert first, then encrypt the original.
- Animated GIF/WebP: encrypt the whole file; do not truncate to first frame.

### 2.3 Microsoft Office (DOCX, XLSX, PPTX, and legacy DOC/XLS/PPT)

Two strategies — expose both:

**Strategy A — Native Office encryption (better UX)**
- Output remains a `.docx`/`.xlsx`/`.pptx` that opens in Word/Excel with a password prompt.
- **Primary tool:** `msoffcrypto-tool` (Python).
- **Decryption:** stable, supports doc97/xls97/ppt97 and OOXML.
- **Encryption:** marked experimental but works for OOXML via `OOXMLFile.encrypt()` (OLE container + AES-encrypted stream).
- **Node.js alternative:** `office-crypto` (TypeScript, OOXML Agile, AES-256/SHA-512).
- **Simple CLI alternative:** `Lockix` (AES-256-CBC on DOCX/PPTX).
- **Caveat:** Native Office encryption strength varies; not sufficient for highly sensitive data on its own.

**Strategy B — Strong wrap (better security)**
- Encrypt the finished `.docx` with `age` or GnuPG.
- Output is an opaque blob; only your tool (or age/GPG) can decrypt.
- **Use for:** legal, financial, HR, medical, anything that leaves an org boundary.
- **UI requirement:** two clear buttons — "Password-protect (opens in Office)" and "Strong encrypt (requires this tool to open)" — with a short explanation of the trade-off.

**Pitfalls**
- `docProps/` contains author names, revision history, comments, tracked changes. Strip before encrypting (or offer as a toggle).
- Macro-enabled files (`.docm`, `.xlsm`) may lose macro signatures when re-wrapped. Warn the user.
- Legacy `.doc`/`.xls`/`.ppt` have weaker native crypto; prefer Strategy B for these.

### 2.4 Arbitrary Files (archives, code, video, datasets, "anything else")

**Two-layer pattern (recommended)**
- Wrap in an encrypted archive with **header encryption** so filenames are hidden too:
  ```bash
  # -mhe=on hides filenames; -p prompts for password
  7z a -p -mhe=on vault.7z file1 file2 dir/
  ```
  - Cipher: AES-256.
  - Header encryption is critical — without it, filenames are visible even when contents are encrypted.
- Encrypt the archive again with `age` or GnuPG for defense-in-depth.

**Tool options**
- `age`: modern standard for single-file encryption; passphrase or public-key workflows.
- `pakket`: bundles 7-Zip AES-256 + age in one CLI; passes secrets via stdin, not argv.
- `Kryptor`: multi-file/directory encryption with passphrase, symmetric, or asymmetric keys.

**Batch handling**
- If a user encrypts a folder, produce one encrypted archive, not N separate files — reduces metadata leakage and simplifies delivery.
- Offer a manifest (filename list) that is *inside* the encrypted container, never alongside it.

---

## 3. Cross-Cutting Concerns

### 3.1 Metadata Scrubbing (all file types)

| File type | Metadata risk | Tool |
|---|---|---|
| Images | EXIF GPS, device, timestamps | `exiftool -all=` |
| Office | `docProps/`, author, revisions | ZIP/XML filter, or exiftool |
| PDF | `/Info` dict, XMP, attachments | `qpdf --empty --pages` rewrite, or PyMuPDF metadata scrub |
| Archives | Filenames, timestamps | Header encryption (`-mhe=on`) or strip via `--exclude` |

**Rule:** strip before encrypting. Once encrypted, metadata is frozen in place.

### 3.2 Key Derivation

- Argon2id parameters: at least `m=64MB, t=3, p=1` (tune to server capability).
- Salt: 16 bytes random per file/operation, stored alongside ciphertext.
- Never reuse the same derived key across files — derive a per-file subkey via HKDF from a master key, or salt per operation.

### 3.3 Streaming Design

- Chunk size: 64 KB – 1 MB (1 MB is a good balance).
- Per-chunk nonce: unique; bind chunk index into the AEAD associated data.
- Final chunk flag in AAD prevents truncation attacks.
- Reject any chunk whose AEAD tag fails — abort the whole operation.

### 3.4 Verification

- Hash plaintext with BLAKE3 or SHA-256 before encryption; store the hash in the file header (or return it to the user).
- After decryption, recompute and compare. Show a "Verified ✓" indicator.
- If hashes differ: refuse to serve the file, report corruption.

### 3.5 Zeroization

- Clear keys, plaintext buffers, and derived secrets after use.
- Go: `defer secure.Zero(key)`.
- C/libsodium: `sodium_memzero(buf, len)`.
- Python: `ctypes` + `memset`, or keep secrets in `bytearray` and overwrite.
- JS/Node: best-effort (no guaranteed zeroization); keep key lifetime minimal.

---

## 4. Security Requirements

| # | Requirement | Detail |
|---|---|---|
| S1 | AEAD only | AES-256-GCM or XChaCha20-Poly1305. No raw CBC/CTR for new data. |
| S2 | Argon2id KDF | Or PBKDF2 ≥ 600k iterations. Never raw password as key. |
| S3 | Chunked streaming | Constant memory; per-chunk nonce + index in AAD. |
| S4 | Truncation protection | Final-chunk flag in AAD; abort on missing terminator. |
| S5 | Sandboxed jobs | Docker / bubblewrap / jail; no network; read-only inputs; tmpfs for outputs. |
| S6 | Pin vulnerable tools | Ghostscript ≥ 10.05.1 (CVE-2025-48708, CVE-2026-101258). |
| S7 | No secrets in argv | Passwords via stdin, env, or file descriptor — never `--password=...` on the command line (visible in `ps`). |
| S8 | Rate-limit decrypt attempts | Per-IP and per-file; exponential backoff; lockout after N failures. |
| S9 | Audit log | Log operations (hash of file, action, timestamp, result) — never log keys or passwords. |
| S10 | Zeroize secrets | Clear key material and plaintext buffers after use. |
| S11 | Integrity-first | If AEAD tag fails, abort and report — do not serve partial output. |
| S12 | TLS everywhere | Encrypt in transit too; HSTS; no mixed content. |

---

## 5. Legal & Compliance

| Area | What you must know |
|---|---|
| **Export controls (US BIS, EU dual-use)** | Cryptographic software may trigger export notification. Determine your jurisdiction and whether a license exception applies. This is not optional for a paid product. |
| **Key disclosure laws** | Some jurisdictions can compel key disclosure. A zero-knowledge model (you never hold keys) is the cleanest defense. |
| **GDPR / CCPA** | Encrypted personal data may be treated differently after a breach — but only if keys are truly separate. Document your key custody model. |
| **HIPAA / financial** | If marketed to healthcare/finance, expect audits of key management, rotation, and access logs. |
| **Terms of service** | Explicitly state: "We cannot recover files if you lose your password." For the decryption tool: "You must own the file or have authorization." |

---

## 6. UX Requirements

| # | Requirement | Detail |
|---|---|---|
| U1 | Two obvious paths | "Encrypt" and "Decrypt" as separate top-level actions. |
| U2 | No algorithm choices | Default AES-256-GCM + Argon2id. Advanced params hidden behind "Advanced." |
| U3 | Password-loss warning | Modal + explicit checkbox: "I understand that if I lose this password, the file cannot be recovered." |
| U4 | Strength meter + generator | Encourage strong passphrases; do not enforce predictable complexity rules. |
| U5 | Progress + cancel | Streaming progress bar for GB-scale files; allow cancellation. |
| U6 | Verified ✓ | Show plaintext-hash verification after decrypt. |
| U7 | Format-aware labels | Office: "Password-protect (opens in Office)" vs "Strong encrypt (requires this tool)." |
| U8 | Metadata toggle | "Strip metadata before encrypting" — default ON for images, OFF for Office (or warn). |
| U9 | Batch behavior | Multi-file → single encrypted archive (unless the user opts for per-file). |
| U10 | Honest decryption framing | "Remove password from a file you own" — never "crack" or "break." |

---

## 7. Tooling Matrix

| File type | Encryption | Decryption | Notes |
|---|---|---|---|
| PDF | `qpdf --encrypt … 256` | `qpdf --decrypt --password=…` | AES-256 only; pin Ghostscript ≥ 10.05.1 if used elsewhere. |
| Images | `age -p`, `gpg --symmetric`, libsodium stream | `age -d`, `gpg -d` | Strip EXIF first (`exiftool -all=`). |
| Office (native) | `msoffcrypto-tool` / `office-crypto` / Lockix | `msoffcrypto-tool -d` | Encryption marked experimental — test thoroughly. |
| Office (strong) | `age` / `gpg` wrap of `.docx` | `age -d` / `gpg -d` | Recommended for sensitive docs. |
| Arbitrary / folders | `7z a -p -mhe=on` → `age` | `age -d` → `7z x` | Header encryption hides filenames. |
| Multi-file CLI | `pakket`, `kryptor` | same | Secrets via stdin, not argv. |
| KDF | libsodium Argon2id, or PBKDF2 | — | Salt 16 bytes, tune params. |
| Hashing | BLAKE3 or SHA-256 | — | Verify post-decrypt. |
| Metadata | `exiftool`, PyMuPDF, ZIP/XML filter | — | Strip before encrypting. |
| Key storage (optional vault) | HashiCorp Vault / AWS KMS / HSM | — | Never in DB or config. |

---

## 8. Pricing & Monetization

Encryption is a *trust* feature — it supports higher willingness-to-pay than compression.

| Model | Structure | Notes |
|---|---|---|
| **Freemium** | Free: files ≤ 10–25 MB, 2–3 tasks/day. Paid: unlimited. | Free tier proves the tool; limit hits exactly when user protects something real. |
| **Pay-as-you-go** | $0.10–$0.25 per file, or $0.05 per 100 MB. | Occasional users. |
| **Credit packs** | $5 → 1,000 credits. Encrypt = 5 credits; decrypt = 2 credits. | Decrypt cheaper: it's often a one-time recovery action. |
| **Pro subscription** | $8–$12/month: unlimited, batch, zero-knowledge vault. | The vault is the high-value feature: "cloud convenience without cloud exposure." |
| **Team / Enterprise** | Custom; KMS/HSM integration, SSO, audit export. | Compliance-driven buyers. |

**Positioning:** lead with the *zero-knowledge vault* for businesses; lead with the *speed + simplicity* for consumers.

---

## 9. Implementation Checklist

### Phase 1 — Core (MVP)
- [ ] Generic streaming AEAD encryptor (libsodium / PyCryptodome)
- [ ] Argon2id KDF with per-operation salt
- [ ] Plaintext-hash verification (BLAKE3)
- [ ] PDF encrypt/decrypt via `qpdf` (AES-256 only)
- [ ] Image encrypt/decrypt (raw binary; EXIF scrub toggle)
- [ ] Sandbox every job (Docker/bubblewrap, no network)
- [ ] Password-loss warning modal + checkbox
- [ ] No secrets in argv (stdin / fd)

### Phase 2 — Format Expansion
- [ ] Office native via `msoffcrypto-tool` (DOCX/XLSX/PPTX)
- [ ] Office strong wrap via `age` / `gpg`
- [ ] Archive path: `7z -mhe=on` → `age`
- [ ] Metadata scrubbing (exiftool, docProps filter, PDF /Info)
- [ ] Batch → single archive

### Phase 3 — Hardening
- [ ] Rate-limit decrypt attempts; exponential backoff; lockout
- [ ] Audit log (no keys, no passwords)
- [ ] Pin Ghostscript ≥ 10.05.1; scan for CVEs on all bundled tools
- [ ] Zeroization audit (Go/Python/C paths)
- [ ] Truncation + reorder attack tests (chunked AEAD)
- [ ] Fuzz encrypted inputs (all formats) in sandbox

### Phase 4 — Monetization & Compliance
- [ ] Freemium limits wired to pricing tiers
- [ ] Credit ledger + pay-as-you-go billing
- [ ] Zero-knowledge vault (KMS/HSM-backed)
- [ ] Export-control assessment (jurisdiction-specific)
- [ ] ToS: password-loss clause + ownership/authorization clause
- [ ] GDPR/CCPA data-flow documentation

---

## 10. One-Paragraph Summary

Build password-based encryption first (AES-256-GCM + Argon2id, chunked streaming, plaintext-hash verification) with `qpdf` for PDFs, `age`/GnuPG for images and arbitrary files, `msoffcrypto-tool` for Office-native compatibility, and 7-Zip header-encrypted archives for multi-file batches. Strip metadata before encrypting, sandbox every job, pin Ghostscript ≥ 10.05.1, never pass secrets on the command line, zeroize keys, and never market PDF decryption as password cracking. Charge via freemium limits + a premium zero-knowledge vault, and understand your export-control obligations before shipping. Encryption is not a feature — it is a trust contract with your users.
