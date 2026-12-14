# Metadata Tools (Deep Viewer & The Editor)

Two Studio tools share one engine, `backend/metadata.py`:

- **Deep Viewer** (`/studio?cat=metadata&tool=metadata-deep-viewer`) reads every
  available metadata field and flags the privacy-sensitive ones.
- **The Editor** (`/studio?cat=metadata&tool=metadata-editor`) changes or
  removes those fields and returns a rewritten file.

Passwords are not involved, and metadata values are never logged.

## Supported formats

| Format | Read | Edit | Strip |
|---|---|---|---|
| PDF | `/Info` dict, XMP presence, page count, PDF version | title, author, subject, keywords, creator, producer | yes (`/Info` + XMP) |
| Images: JPEG, PNG, TIFF, WEBP | IFD0, Exif and GPS sub-IFDs, DPI, colour profile, XMP/IPTC presence | description, artist, copyright, software | yes (all EXIF) |
| OOXML: DOCX, XLSX, PPTX | `docProps/core.xml` and `app.xml` | title, creator, subject, keywords, description, lastModifiedBy | yes (core properties) |
| Video: MP4, MOV | `ftyp`, `mvhd`, `tkhd`, `hdlr`, `stsd`, `udta/meta/ilst` | no | no |
| Video: MKV, WebM | EBML Segment/Info and Tags | no | no |
| Text: CSV, TSV | dialect, header, counts, encoding, schema, date range, integrity, SHA-256 | no | no |
| Text: TXT, MD, JSON, XML, logs | lines, characters, encoding, line endings | no | no |
| Archive: ZIP, JAR, APK, EPUB | entries, folders, compression, sizes, entry dates, comment | no | no |
| Archive: TAR | entries, folders, sizes, dates | no | no |
| Archive: GZIP | original name, stream sizes, ratio, original mtime | no | no |
| Archive: RAR, 7-Zip | format and size only | no | no |
| Executable: ELF (Linux) | architecture, bitness, type, entry point, loader, build ID, libraries, hardening | no | no |
| Executable: PE (Windows .exe/.dll) | architecture, subsystem, sections, timestamp, .NET, signature, imports, overlay | no | no |
| Executable: Mach-O (macOS) | architecture, bitness, type, load commands | no | no |
| Scripts (.sh, .bat, .ps1, …) | interpreter, lines, encoding | no | no |
| Source code (.py, .js, .ts, .java, .go, .rs, .c, .cs, .php, …) | language, code/comment/blank lines, indentation, imports, definitions, license, markers, credential sniffing | no | no |
| Markup & data (.html, .css, .md, .json, .xml, .yaml, .toml) | language, structure, validity, counts | no | no |
| Anything else | name, size and detected MIME | no | no |

Limits: 25 MB per file. The Studio checks the size as soon as a file is
chosen or dropped, shows the file's actual size, and refuses to upload it;
direct API calls receive HTTP 413 (`{"detail": "This file is larger than
25 MB."}`) before any parsing happens.

## The Editor

The Editor loads the same report as the Deep Viewer but builds its form from
`editableFields`. That array always contains every editable property for the
format, even when the file has no value for it — so a photo with stripped
EXIF can still be given an artist or description, and a DOCX with no subject
still shows an empty Subject input.

- Only changed fields are sent to the write endpoint; untouched values are not
  rewritten.
- Changed fields are marked **Edited**, with a count and a **Reset changes**
  button.
- **Apply changes** stays disabled until something differs, unless **Remove
  all metadata** is ticked.
- After saving, the returned file is **read again** so the panel shows the
  verified result; the output file name is displayed and can be downloaded.
- Output is named `<stem>-metadata.<ext>`; re-editing that file does not
  stack a second `-metadata` suffix.
- Formats without editable metadata show the inspection-only notice, and
  their fields remain available under **Read-only details**.

## API

### `POST /api/studio/metadata/read`

Multipart form: `file` and an optional `last_modified` (the file's system
modified time as epoch milliseconds; the browser sends `File.lastModified`).

Every response starts with a `File` group: file name, size, and — when
`last_modified` is supplied — "Last modified (system)". This baseline is
returned for every format, including unsupported ones. Create time is not
available to a browser upload; it lives with the operating system. Embedded
creation dates, when a format carries them, appear under
`Creation & History`.

```json
{
  "ok": true,
  "kind": "pdf",
  "mime": "application/pdf",
  "size": 600,
  "pdfVersion": "1.7",
  "fields": [
    { "group": "Document", "key": "author", "label": "Author",
      "value": "Alice", "editable": true, "sensitive": "identity" }
  ],
  "sensitive": { "identity": ["author"] },
  "warnings": ["Author or rights information found. It can be linked to a person or organisation."],
  "editable": ["title", "author", "subject", "keywords", "creator", "producer"],
  "editableFields": [
    { "group": "Document", "key": "title", "label": "Title",
      "value": "Report", "editable": true, "sensitive": null }
  ],
  "canEdit": true,
  "canStrip": true
}
```

`fields[].group` is one of `Document`, `Author & Identity`,
`Creation & History`, `Location`, `Device`, `Technical`, `Camera`,
`Structural`, `Hidden Content`, `Application` or `File`. `sensitive` may be
`gps`, `identity`, `device`, `device_serial`, `dates`, `hidden` or `network`.

### What each group covers

| Group | Contents |
|---|---|
| File | name, size (MB with GB in brackets, e.g. `3.1 MB (0.003 GB)`), and the system modified time of the uploaded file |
| Creation & History | created/modified timestamps, producer, encoder, muxer |
| Author & Identity | author, artist, creator, copyright, last modified by |
| Location | GPS coordinates and location tags (photos, videos) |
| Device | camera make/model/lens, software, serial numbers |
| Structural | XMP presence, document IDs, embedded files and URLs |
| Hidden Content | bytes appended after the logical end of a PDF/JPEG/PNG or MP4 |

`kind` is one of `pdf`, `image`, `video`, `audio`, `archive`, `document` or
`file`; the MIME type is detected from magic bytes, so an MP4 reports
`video/mp4` rather than `application/octet-stream`.

Times are reported in UTC by the API; the Deep Viewer converts them to the
viewer's local time and shows the zone, with the raw UTC value on hover.

Images are read in three layers: IFD0 (make, model, orientation, software),
the Exif sub-IFD (date taken, exposure time, aperture, ISO, focal length,
lens) and the GPS sub-IFD. GPS coordinates are converted from
degrees/minutes/seconds to decimal degrees, adjusted for the N/S/E/W
reference, and shown with altitude. Values are humanised (`1/120 s`,
`f/1.8`, `4.3 mm`, `ISO 400`) and orientation is spelled out.

CSV and TSV files are parsed with the standard `csv` module in a single
streaming pass, so a 25 MB file is counted without loading every row into
memory.

**Dialect and structure** — delimiter (comma, semicolon, tab, pipe), quote
character, whether quoting is used, escape character, Excel `sep=;`
directive, blank lines, final newline, total/empty cells, longest cell and
control characters.

**Encoding and line endings** — UTF-8, UTF-8 with BOM, UTF-16 or
Windows-1252; LF, CRLF, CR, or mixed with per-style counts.

**Schema** — per column, the inferred type (integer, decimal, date, boolean
or text), inferred from the first 2,000 data rows, plus the date range of
date columns (`Period: 2026-07 to 2026-12`) and unit hints from headers
(`Revenue (TSH): TSH`, `Margin (%): %`).

**Integrity and safety**
- Ragged rows (field count differs from the header) produce a warning.
- Cells beginning with `=`, `+`, `-` or `@` are counted and warned about,
  since spreadsheets may execute them (CSV injection).
- Replacement characters (U+FFFD) warn that the encoding may be wrong.
- Excel limits are checked: 1,048,576 rows, 16,384 columns, 32,767
  characters per cell.
- Duplicate or unnamed header columns and personal-looking column names
  (`email`, `phone`, `name`, `address`, `salary`, `passport`, `NIDA`, ...)
  produce notes.
- The file's SHA-256 fingerprint is shown under `Structural`.

Other plain-text formats report line and character counts, encoding, line
endings, control characters and the SHA-256 fingerprint.

## Archives

ZIP files are read from their central directory only — **nothing is ever
extracted**, so a compression bomb cannot expand during inspection.

Reported for ZIP/JAR/APK/EPUB:

- **Package type** (plain ZIP, Java archive, Android package, EPUB)
- **Entries and folders**, plus the first ten entry names
- **Compression methods** (Stored, Deflate, BZip2, LZMA, Zstandard, XZ, PPMd)
- **Compressed and uncompressed size**, compression ratio, largest entry
- **File types** counted by extension
- **Entry timestamps** (oldest and newest)
- **Archive comment**, if present
- **SHA-256** of the archive file (under `File`)

Safety findings:

- **Encrypted entries** are counted and flagged (contents cannot be inspected
  without the password).
- **Unsafe paths** — absolute names or `..` components (zip-slip) — are
  flagged; extracting them could write outside the target folder.
- **Duplicate entry names** are noted, since they can hide or shadow files.
- **Compression bombs** (very high ratio or a very large expansion) are
  flagged; never extract blindly.
- **Data after the end of the archive** is reported under `Hidden Content`,
  as is a preamble before the first entry (self-extracting stubs, appended
  payloads).

TAR archives report entries, folders, sizes and timestamps. GZIP reports the
original file name (when stored), stream sizes, ratio and original
modification time, but not the inner file list — that requires decompression.
RAR and 7-Zip are identified by format and size only, since no standard
reader is available.

## Executables and scripts

**ELF (Linux/Unix)** — class and endianness, architecture, ELF type
(executable, PIE, shared object, relocatable, core), OS ABI, entry point,
dynamic loader, section count, symbol table (present/stripped), debug
sections, toolchain string (`.comment`), GNU build ID, linked libraries
(`DT_NEEDED`), `SONAME`, and embedded RPATH/RUNPATH.

**PE (Windows `.exe`/`.dll`)** — PE32/PE32+, architecture, DLL vs executable,
subsystem (Console/GUI/driver), entry point, image base, linker version,
section count and names, linker timestamp, .NET assembly (CLR header),
Authenticode signature presence and size, debug directory, imported DLLs, and
data appended after the last section.

**Mach-O (macOS)** — 32/64-bit, architecture, file type and load-command
count. Older DOS-style `MZ` files without a PE header are labelled as such.

**Scripts** — a `#!` line reports the interpreter (for example `/bin/bash`),
and extensions such as `.sh`, `.bat`, `.cmd`, `.ps1`, `.py` are labelled even
without one.

### What the warnings mean

- **Executable stack** or an **RWX segment**: the binary asks for memory that
  is writable and executable, which weakens exploit protection.
- **RPATH/RUNPATH**: an embedded library search path can make the program load
  a different library than intended (a classic hijack vector).
- **Packed sections** (`UPX0`, `UPX1`): the code is compressed and hard to
  inspect.
- **Data after the last section**: appended payloads are flagged under
  `Hidden Content`.
- **PE timestamps** are written by the linker and can be forged, so they are
  not evidence of age.

These are structural observations, not a malware verdict. A present
signature is reported but **not verified**, and no antivirus scan is
performed.

## Source code and markup

Source files are read as text and analysed by language, detected from the
extension (`.py`, `.js`, `.ts`, `.jsx`, `.java`, `.kt`, `.go`, `.rs`, `.c`,
`.cpp`, `.cs`, `.php`, `.rb`, `.swift`, `.sh`, `.sql`, `.html`, `.css`,
`.json`, `.xml`, `.yaml`, `.toml`, `.md`, …) or the file name (`Dockerfile`,
`Makefile`, `CMakeLists.txt`, `Gemfile`, …). Shebang scripts report their
interpreter.

Reported for every recognised source file:

- **Format** — language label (for example `TypeScript source`,
  `Python source`, `JSON data`)
- **Lines** split into **code**, **comment** and **blank** counts, using the
  language's own comment syntax (`#`, `//`, `/* */`, `<!-- -->`, `--`, `%`)
- **Indentation** — tabs, N spaces, mixed, or none
- **Longest line**, characters, encoding, line endings, final newline,
  control characters
- **Imports / dependencies** — the first 15 imported modules or files
- **Definitions (approx.)** — pattern-based function and class/type counts
- **License header** — SPDX identifier when present, otherwise whether a
  licence/copyright line exists
- **TODO / FIXME markers** — counts by marker type
- **Generated file** — detects `@generated`, `DO NOT EDIT`, "automatically
  generated" and similar headers
- **Minified / bundled** — detected for very long lines with little structure
- **SHA-256 fingerprint**

Markup and data formats get light structural checks:

- **JSON** — valid object/array (with top-level count) or the line of the
  error; only for files up to 5 MB
- **XML** — well-formedness and root element name; documents containing a
  DTD are not parsed, so entity-expansion attacks are avoided

### Credential sniffing

The reader counts credential-looking patterns and **never shows the values**:
private key blocks, AWS access keys, GitHub/Slack/Google tokens, and
`api_key`/`password`/`secret`/`token` assignments with quoted values.

- A private key block produces a **warning** telling you to remove it.
- Other credential matches produce a warning with the number of lines; the
  matching text is never included in the report.
- Counts only — the fingerprint is of the whole file, and no cell or line
  contents are logged.

The scan is pattern-based and can produce false positives (for example a
placeholder such as `"YOUR_API_KEY"`). It is a prompt to check, not proof.

When a JPEG/TIFF/WEBP has no EXIF at all, the response adds
`{"key": "exif", "value": "none found"}` and a `notes` entry explaining that
messaging apps such as WhatsApp and many editors strip EXIF before sharing.
`notes` is a neutral explanation list rendered under the warnings.

Video metadata is read-only. MP4/MOV fields include container brand, duration,
track layout and dimensions, codecs, creation times, and `ilst` tags such as
title, artist, encoder, and GPS. Matroska/WebM files report duration, muxer,
encoder, creation date and Tags.

### `POST /api/studio/metadata/write`

Multipart form: `file`, `updates` (JSON object), `strip` (`true`/`false`).

```bash
curl -X POST "$API/api/studio/metadata/write" \
  -F "file=@report.pdf;type=application/pdf" \
  -F 'updates={"title":"Q4 report","author":""}' \
  -F 'strip=false' -o report-metadata.pdf
```

- `strip=true` removes all editable metadata and ignores `updates`.
- Send only the fields you changed; values absent from `updates` are left
  untouched (the UI already does this).
- An empty string clears a field.
- The response is the rewritten file with
  `Content-Disposition: attachment; filename="<stem>-metadata.<ext>"`.
- Errors return `{"ok": false, "error": "..."}` with HTTP 422.

## Privacy flagging

| Category | Examples |
|---|---|
| GPS | GPSInfo, latitude/longitude, location |
| Identity | author, artist, creator, copyright, owner, email |
| Device | make, model, lens, software, host computer |
| Serial | serial numbers |
| Dates | creation/modification timestamps |

Warnings are generated from these categories and shown above the fields.

## Notes and limits

- Encrypted Office files (OLE) must be decrypted first; their properties are
  not readable without the password.
- PDF XMP is detected and can be removed, but individual XMP fields are not
  edited.
- Image editing preserves the pixel data but re-encodes JPEG/WEBP at quality 95.
- Metadata is a privacy risk, not a secrecy mechanism: it can identify people,
  devices and locations even when the content is harmless.
