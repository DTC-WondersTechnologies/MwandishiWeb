# Mwandishi Studio — OCR (Rule-Based)

OCR tools extract editable, searchable text from images and scanned PDFs without
an AI model. The right tool depends on the input format.

| Goal | Tool(s) to use |
|---|---|
| **OCR an image file** | **Tesseract** directly (PNG, JPG, TIFF, etc.) |
| **OCR a PDF** | **OCRmyPDF** (or rasterize with **Poppler** first, then **Tesseract**) |

## How the two paths differ

### Image files — Tesseract

- Accept PNG, JPG/JPEG, TIFF, BMP, and similar raster formats.
- Tesseract reads the image directly and returns plain text, hOCR, or a
  searchable PDF depending on the output flags.
- Best for single images, photos of documents, and screenshots.

### PDF files — OCRmyPDF

- OCRmyPDF keeps the original page images and adds an invisible text layer, so
  the output stays a PDF and becomes searchable/selectable.
- It handles multi-page files, deskewing, rotation, and page optimisation.
- If OCRmyPDF is not available, rasterize the PDF with **Poppler**
  (`pdftoppm`) and run **Tesseract** on each page, then rebuild the PDF.

## Suggested pipeline

```text
Image input  → Tesseract → text (or searchable PDF)
PDF input    → OCRmyPDF  → searchable PDF
PDF fallback → Poppler (pdftoppm) → Tesseract per page → rebuild PDF
```

## Notes

- Language packs are required; install the ones needed (for example `eng` for
  English and `swa` for Kiswahili).
- Pre-processing (grayscale, thresholding, deskew) improves accuracy on scans.
- This category is rule-based OCR, not an AI vision model.
