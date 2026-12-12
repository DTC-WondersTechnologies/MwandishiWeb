# Mwandishi Studio — PDF Tools

Planned and existing tools under the **PDFs** category, in priority order.

| # | Tool | Why it matters | Suggested stack |
|---|---|---|---|
| 1 | **PDF Reader / Viewer** | The entry point for every other tool. Lets users open, zoom, search, and select text. | PDF.js |
| 2 | **Page organizer** — merge, split, extract, delete, reorder, rotate | High demand, simple to build, low server cost. Good free-tier tools. | pdf-lib, PyMuPDF, qpdf |
| 3 | **Watermark add/remove** | Your requested differentiator. "Remove watermark" is high-intent search traffic. | PyMuPDF, pdf-lib, image-layer cleanup |
| 4 | **Signature/stamp removal + flattening** | Very requested, but needs careful positioning. See caveat below. | PyMuPDF, pdf-lib |
| 5 | **True redaction** | Higher-value than watermark removal. Users need to permanently remove sensitive content, not just draw a black box. | PyMuPDF, Ghostscript |
| 6 | **PDF ↔ image conversion** | Simple, reliable, useful for previews and scans. | Poppler, Ghostscript, ImageMagick |
| 7 | **Compress / optimize PDF** | Easy to charge for because users hit file-size limits. | Ghostscript, qpdf |
| 8 | **OCR — searchable PDF** | Strong paid feature for scanned documents. Digital-first text extraction with OCR fallback. | RapidOCR (ONNX), PyMuPDF |
| 9 | **PDF ↔ Office conversion** | High demand, but heavier server cost. Add after MVP. | LibreOffice headless |
| 10 | **Encrypt / unlock / permissions** | Useful and simple, but only offer unlock for authorized files. | qpdf, PyMuPDF |

## Caveat: signature/stamp removal

Signature and stamp removal requires careful positioning: removal must target the
stamp or signature region without damaging overlapping body text, borders, or
form fields. Preview the detected area before applying the change, and keep the
original file available for rollback.

## Status in the app

| Tool | Route | Status |
|---|---|---|
| Watermark add/remove | `/studio/pdf/watermark` | Live |
| PDF ↔ image conversion | `/studio/pdf/convert` | Live |
| Compress / optimize PDF | `/studio/pdf/compress` | Live |
