# PDF Compression — Lossy vs Lossless

## Lossy Compression (The Heavy Lifter)

This is what most users expect when they want a "smaller file." It works by **downsampling images** and **re-compressing them**, which is where the vast majority of file size savings come from.

- **Best for**: Scanned documents, image-heavy files, or anything destined for screen viewing or email.
- **The Engine**: **Ghostscript** is the standard, powerful tool for this. It can reduce file sizes by **50% to 80% or more**.
- **The Catch**: It is **irreversible**. Once image data is lost, quality cannot be restored. It is also slower than lossless methods.

---

## Lossless Compression (The Safe Option)

This optimizes the PDF's internal structure—compressing data streams and removing redundant objects—**without altering the visual content**.

- **Best for**: Text-heavy documents, vector graphics (like charts or CAD drawings), or users who require absolute visual fidelity.
- **The Engine**: **qpdf** is the leading tool for this. It is known for structural optimization and has a very minimal impact on clarity.
- **The Catch**: The savings are often much more modest, as it cannot shrink embedded images.

---

## How Mwandishi Studio Compresses PDFs

The Studio's compression tool implements both strategies:

| Strategy | Engine | Typical Savings | Impact on Quality |
|---|---|---|---|
| **Strong (Lossy)** | PyMuPDF + JPEG re-encoding | 80–90% | Images downsampled; text stays sharp |
| **Balanced** | PyMuPDF + JPEG re-encoding | 60–70% | Moderate downsampling (1600px long edge) |
| **Lossless (Structural)** | qpdf (via backend) | 10–20% | No visual change; only optimizes internals |

Users can choose:
- **Level** — Light / Balanced / Strong (controls downsampling amount)
- **Grayscale** — Convert images to luminance for additional savings
- **Strip metadata** — Remove title, author, creator information

The original bytes are **never inflated** — if compression doesn't reduce size, the original file is returned unchanged.