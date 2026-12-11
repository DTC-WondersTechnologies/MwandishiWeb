# Mwandishi AI Export Backend (FastAPI)

Real files generated server-side — no browser print dialog.

## Run

```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --port 8000
```

Needs system Chrome (PDF, via Playwright + `CHROME_PATH`, default
`/usr/bin/google-chrome`) and LibreOffice (DOCX, `SOFFICE_BIN`, default
`soffice` on PATH). No browser download needed.

## API

- `GET /api/health` → `{ ok, pdf, docx, ai }`
- `POST /api/export/pdf` `{ html, css, filename }` → `application/pdf` (A4)
- `POST /api/export/docx` `{ html, css, filename }` → `.docx`
- `POST /api/ai/draft` `{ name, job, level, about, lang }` → `{ ok, draft }`
  structured CV JSON (gpt-oss first on both providers: `openai/gpt-oss-20b`
  on Groq, `@cf/openai/gpt-oss-20b` on Cloudflare; override with `GROQ_MODEL`
  / `CF_MODEL` env vars)
- `POST /api/ai/chat` `{ messages:[{role, content}], lang }` →
  `{ reply, done, name, job, level, about }` — the CV interviewer; ask one
  short question at a time until all four slots are known
- `POST /api/feedback` `{ rating, improvement, problem, page }` → `{ ok, id }`
  — public inbox, one JSON object per line in `backend/data/feedback.jsonl`
- `GET /api/feedback?min_rating=&limit=` → `{ ok, count, items }` — needs the
  `ADMIN_KEY` env passcode as `X-Admin-Key` header; fails closed without it
- `POST /api/studio/pdf/watermark/scan` (multipart `file`) →
  `{ ok, pageCount, candidates:[{ id, pageIndex, kind, text, bbox, score, xref? }] }`
  — PyMuPDF reads text spans, watermark/stamp/free-text annotations and image
  layers; `bbox` is normalised 0–1 with a top-left origin, matching the viewer
- `POST /api/studio/pdf/watermark/remove` (multipart `file`, `candidates` JSON)
  → cleaned `application/pdf` — deletes annotations, redacts text spans and
  clears image layers without painting white boxes
- `POST /api/studio/pdf/watermark/add` (multipart `file`, `placements` JSON,
  repeated `images` PNG files named `<imageId>.png`) → stamped PDF
- `POST /api/studio/pdf/convert/pdf-to-images` (`file`, `format` png|jpg,
  `dpi`, `quality`, optional `pages` JSON list of 0-based indexes) → a single
  image, or a ZIP of `page-001.png…` for multi-page PDFs (PyMuPDF rendering)
- `POST /api/studio/pdf/convert/images-to-pdf` (repeated `images` files,
  `pageSize` a4|image) → PDF with one image per page (Pillow + PyMuPDF)
- `POST /api/studio/pdf/compress` (`file`, `level` light|balanced|strong,
  `grayscale`, `stripMetadata`) → smaller PDF (image re-encoding by PyMuPDF,
  text stays selectable; the original bytes are returned when nothing shrinks)

`html` = CV sheet inner HTML, `css` = export stylesheet. The frontend sends
exactly what it renders, so files match the website by construction.

## Frontend wiring

The builder posts to `window.MRCV_BACKEND_URL || :8000 on localhost, else
same-origin /api`. If the backend is unreachable (offline, static hosting),
export silently falls back to the local print dialog / styled `.doc` — the
app never breaks.

## AI key

Easiest: put it in `backend/.env` (gitignored, file mode 600):

```bash
cp backend/.env.example backend/.env
# then uncomment + paste your keys into .env
```

or export per shell:

```bash
export GROQ_API_KEY=gsk_...   # never commit it, never put it in frontend code
```

`.env` uncommented values override real environment variables.

The key lives only in the server environment. If a key was ever pasted in
chat or email, rotate it at console.groq.com first.

## AI fallback (Cloudflare Workers AI)

When Groq fails or hits token limits, the backend automatically falls back
to Cloudflare Workers AI — same JSON contract, no frontend changes needed:

```bash
export CF_API_TOKEN=... CF_ACCOUNT_ID=...   # env only, never commit
# optional: export CF_MODEL=@cf/openai/gpt-oss-20b
```

Order per call: Groq → Groq retry → Cloudflare → Cloudflare retry.
`GET /api/health` reports `ai` (Groq configured) and `aiFallback`
(Cloudflare configured).
