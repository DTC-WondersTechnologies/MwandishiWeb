# Mwandishi Studio — OCR

OCR tools extract editable, searchable text from images and scanned PDFs.

| Goal | Path |
|---|---|
| **OCR an image file** | RapidOCR (ONNX Runtime, on-server) |
| **OCR a PDF** | PyMuPDF text extraction first; RapidOCR only on pages that need it |

## Engine

The backend uses **RapidOCR** (`rapidocr-onnxruntime`), an on-device
PaddleOCR-family recognition model running through ONNX Runtime.

- It is an AI/deep-learning OCR engine, not a rule-based one.
- It runs entirely on our server. No file is sent to a third-party AI API.
- The model is loaded once per process and warmed at startup.
- One recognition lock per language instance keeps inference thread-safe.

The browser still keeps a `tesseract.js` fallback for when the backend is
unreachable, so the tool degrades instead of failing.

## Image pipeline

1. Validate bytes (max 15 MB) and pixels (max 50 MP decompression-bomb guard).
2. EXIF-transpose phone photos and flatten transparency onto white.
3. Upscale small images and cap the long edge at 2600 px.
4. Deskew small rotations with OpenCV (`minAreaRect` + `warpAffine`).
5. Normalize grayscale, lift contrast, apply a light median denoise.
6. Recognize; if the enhanced pass finds no text, retry the original pixels.
7. If the result is nearly empty, retry 90°/180°/270° rotations and keep the
   best result.

## PDF pipeline

1. Check the `%PDF-` magic bytes, size (max 25 MB) and page count (max 40).
2. For each page in range, try `get_text("text", sort=True)` first.
3. OCR only pages with fewer than 40 embedded characters, or pages that are
   mostly covered by one large image.
4. Render at a target width (~2400 px) instead of a fixed scale, so small text
   stays legible.
5. Isolate per-page failures: a bad page is returned with an `error` field and
   the rest of the document still succeeds.
6. Optional header/footer de-duplication drops lines repeated across most pages.

## Limits and configuration

| Env var | Default | Purpose |
|---|---|---|
| `OCR_MAX_PDF_PAGES` | `12` | Max PDF pages OCR'd per job |
| `OCR_MAX_PIXELS` | `50000000` | Max decoded image pixels |
| `OCR_MAX_OUTPUT_CHARS` | `200000` | Response text cap (sets `truncated`) |
| `OCR_MAX_JOB_SECONDS` | `120` | Per-job timeout |
| `OCR_CACHE_SIZE` | `8` | In-process image-result cache entries |
| `OCR_REC_MODEL_PATH` | — | Custom recognition model for other scripts |

The bundled model handles Latin scripts including English and Kiswahili.
Other scripts need a custom recognition model (`OCR_REC_MODEL_PATH` and
`OCR_REC_KEYS_PATH`).

## API

- `POST /api/studio/ocr/image` — `file`, `mode=auto|raw`, `lang=default`
- `POST /api/studio/ocr/pdf` — `file`, `max_pages`, `start_page`, `end_page`,
  `mode`, `lang`, `dedup_headers`

Both return JSON with text, per-page/source metadata, confidence, timing and a
`truncated` flag.
